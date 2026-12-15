import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core.desktop_applications import recommended_applications_for_file
from shortcuts.manager import (
    _target_command,
    _write_runner,
    command_requires_authentication,
)
from shortcuts.open_target import _content_type, open_default, open_with_application, launch_desktop_file


class RecommendedApplicationsTests(unittest.TestCase):
    def test_returns_only_apps_recommended_for_detected_file_type(self):
        calls = []

        class App:
            def __init__(self, app_id, name, filename):
                self.app_id = app_id
                self.name = name
                self.filename = filename

            def get_id(self):
                return self.app_id

            def get_display_name(self):
                return self.name

            def get_name(self):
                return self.name

            def get_description(self):
                return ""

            def get_icon(self):
                return None

            def should_show(self):
                return True

        class DesktopInfo:
            def __init__(self, app):
                self.app = app

            def get_filename(self):
                return self.app.filename

            def get_categories(self):
                return "Utility;"

            def get_executable(self):
                return self.app.app_id

        apps = [
            App("archive.desktop", "Archive Manager", "/usr/share/applications/archive.desktop"),
            App("other.desktop", "Other Viewer", "/usr/share/applications/other.desktop"),
        ]

        class AppInfoAPI:
            @staticmethod
            def get_recommended_for_type(content_type):
                calls.append(content_type)
                return apps

        class DesktopAppInfoAPI:
            @staticmethod
            def new(app_id):
                return DesktopInfo(next(item for item in apps if item.app_id == app_id))

        gio = SimpleNamespace(
            content_type_guess=lambda path, data: ("application/x-7z-compressed", False),
            AppInfo=AppInfoAPI,
            DesktopAppInfo=DesktopAppInfoAPI,
        )
        result = recommended_applications_for_file("/tmp/archive.7z", gio)
        self.assertEqual(calls, ["application/x-7z-compressed"])
        self.assertEqual([item.name for item in result], ["Archive Manager", "Other Viewer"])
        self.assertEqual(result[0].desktop_file, "/usr/share/applications/archive.desktop")

    def test_no_recommended_apps_returns_empty(self):
        class AppInfoAPI:
            @staticmethod
            def get_recommended_for_type(content_type):
                return []

        gio = SimpleNamespace(content_type_guess=lambda path, data: ("application/octet-stream", False), AppInfo=AppInfoAPI)
        self.assertEqual(recommended_applications_for_file("/tmp/file.unknown", gio), [])


class RunProgramTests(unittest.TestCase):
    def test_program_uses_gio_helper_for_system_default(self):
        with mock.patch("shortcuts.manager.shutil.which", return_value="/usr/bin/python3"):
            command = _target_command("program", "/home/user/Downloads/archive file.7z")
        self.assertIn("open_target.py default", command)
        self.assertIn("/home/user/Downloads/archive file.7z", command)

    def test_program_desktop_entry_is_launched_as_an_application(self):
        with mock.patch("shortcuts.manager.shutil.which", return_value="/usr/bin/python3"):
            command = _target_command("program", "/usr/share/applications/browser.desktop")
        self.assertIn("open_target.py desktop", command)
        self.assertIn("browser.desktop", command)

    def test_program_uses_selected_recommended_desktop_application(self):
        with mock.patch("shortcuts.manager.shutil.which", return_value="/usr/bin/python3"):
            command = _target_command("program", "/tmp/image file.png", "/usr/share/applications/image-viewer.desktop")
        self.assertIn("open_target.py app", command)
        self.assertIn("image-viewer.desktop", command)
        self.assertIn("image file.png", command)

    def test_extensionless_unknown_file_falls_back_to_text_plain(self):
        with tempfile.NamedTemporaryFile() as stream:
            stream.write(b"plain text without an extension\n")
            stream.flush()
            fake_gio = SimpleNamespace(content_type_guess=lambda path, data: ("application/octet-stream", True))
            self.assertEqual(_content_type(stream.name, fake_gio), "text/plain")

    def test_system_default_launches_the_default_handler_for_the_detected_type(self):
        calls = []
        class File:
            @staticmethod
            def new_for_path(path):
                return SimpleNamespace(get_uri=lambda: "file:///tmp/image.png")
        class App:
            @staticmethod
            def launch_uris(uris, context):
                calls.append((uris, context))
                return True
        class AppInfo:
            @staticmethod
            def get_default_for_type(content_type, must_support_uris):
                calls.append((content_type, must_support_uris))
                return App()
            @staticmethod
            def launch_default_for_uri(uri, context):
                return False
        fake_gio = SimpleNamespace(File=File, AppInfo=AppInfo, content_type_guess=lambda path, data: ("image/png", False))
        self.assertTrue(open_default("/tmp/image.png", fake_gio))
        self.assertEqual(calls[0], ("image/png", True))
        self.assertEqual(calls[1], (["file:///tmp/image.png"], None))

    def test_selected_recommended_application_receives_the_file_uri(self):
        calls = []
        class File:
            @staticmethod
            def new_for_path(path):
                return SimpleNamespace(get_uri=lambda: "file:///tmp/photo.png")
        class App:
            def launch_uris(self, uris, context):
                calls.append(uris)
                return True
        class DesktopAppInfo:
            @staticmethod
            def new_from_filename(path):
                self.assertEqual(path, "/usr/share/applications/viewer.desktop")
                return App()
        fake_gio = SimpleNamespace(File=File, DesktopAppInfo=DesktopAppInfo)
        self.assertTrue(open_with_application("/usr/share/applications/viewer.desktop", "/tmp/photo.png", fake_gio))
        self.assertEqual(calls, [["file:///tmp/photo.png"]])

    def test_desktop_entry_launches_without_treating_it_as_a_regular_file(self):
        calls = []
        class App:
            def launch(self, files, context):
                calls.append(files)
                return True
        class DesktopAppInfo:
            @staticmethod
            def new_from_filename(path):
                return App()
        fake_gio = SimpleNamespace(DesktopAppInfo=DesktopAppInfo)
        self.assertTrue(launch_desktop_file("/usr/share/applications/browser.desktop", fake_gio))
        self.assertEqual(calls, [[]])

    def test_command_detection_handles_auth_tools_and_multiple_commands(self):
        self.assertTrue(command_requires_authentication("echo ready\nsudo apt update\ndoas reboot"))
        self.assertTrue(command_requires_authentication("printf ready && pkexec synaptic"))
        self.assertTrue(command_requires_authentication("bash -c 'sudo apt update'"))
        self.assertFalse(command_requires_authentication("echo 'sudo is a command name'\nprintf done"))

    def test_multiple_commands_run_in_order(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "order.txt"
            command = f"printf first > {output}\nprintf second >> {output}"
            runner = _write_runner({"id": "multi"}, command, "background", directory)
            subprocess.run([runner], check=True)
            self.assertEqual(output.read_text(), "firstsecond")

    def test_multiple_commands_stop_after_the_first_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "order.txt"
            command = f"printf first > {output}\nfalse\nprintf second >> {output}"
            runner = _write_runner({"id": "stop"}, command, "background", directory)
            result = subprocess.run([runner], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_text(), "first")

    def test_xfce_terminal_runner_uses_single_command_argument(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch(
            "shortcuts.manager.shutil.which",
            side_effect=lambda name: "/usr/bin/xfce4-terminal" if name == "xfce4-terminal" else None,
        ):
            runner = _write_runner({"id": "xfce-auth"}, "sudo apt update", "background", directory)
            content = Path(runner).read_text()
            self.assertIn("--command=", content)
            syntax = subprocess.run(["sh", "-n", runner], capture_output=True, text=True)
            self.assertEqual(syntax.returncode, 0, syntax.stderr)

    def test_privileged_commands_cannot_be_written_as_background_runners(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch("shortcuts.manager.shutil.which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "terminal emulator is required"):
                _write_runner({"id": "needs-auth"}, "sudo apt update", "background", directory)
            self.assertFalse((Path(directory) / "softhub" / "shortcuts" / "runners" / "needs-auth").exists())


if __name__ == "__main__":
    unittest.main()
