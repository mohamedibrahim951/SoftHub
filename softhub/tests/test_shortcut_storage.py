import tempfile
import unittest
from unittest import mock
from pathlib import Path

from shortcuts.manager import _target_command, _write_runner, create_shortcut, load_registry, normalize_accelerator, save_registry


class ShortcutStorageTests(unittest.TestCase):
    def test_registry_is_jsonl_and_round_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shortcuts.jsonl"
            item = {"id": "one", "accelerator": "<Control><Alt>i", "backend": "xfce", "backend_id": "one", "command": "echo ok", "type": "command"}
            self.assertTrue(save_registry([item], path))
            self.assertEqual(load_registry(path)[0]["type"], "command")
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 1)

    def test_runner_is_user_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            item = {"id": "runner", "accelerator": "<Control><Alt>i", "backend": "xfce", "backend_id": "runner", "command": "echo ok"}
            runner = Path(_write_runner(item, "echo ok", config_home=directory))
            self.assertTrue(runner.is_file())
            self.assertTrue(runner.stat().st_mode & 0o100)

    def test_symbol_accelerators_are_supported(self):
        self.assertEqual(normalize_accelerator("Ctrl+Alt+["), "<Control><Alt>[")

    def test_program_file_uses_system_default_without_changing_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "archive.7z"
            program.write_bytes(b"archive")
            before = program.stat().st_mode
            with mock.patch("shortcuts.manager.shutil.which", side_effect=lambda name: "/usr/bin/python3" if name == "python3" else None):
                command = _target_command("program", str(program))
            self.assertIn("open_target.py default", command)
            self.assertIn(str(program), command)
            self.assertEqual(program.stat().st_mode, before)

    def test_privileged_command_is_registered_as_terminal_mode(self):
        from shortcuts import manager

        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(manager.xfce, "available", return_value=True), \
             mock.patch.object(manager.xfce, "add", return_value="/commands/custom/<Control><Alt>u"), \
             mock.patch.object(manager, "save_registry", return_value=True), \
             mock.patch("shortcuts.manager.shutil.which", side_effect=lambda name: "/usr/bin/xfce4-terminal" if name == "x-terminal-emulator" else None):
            item = create_shortcut(
                "command",
                "sudo apt update\necho done",
                "Ctrl+Alt+U",
                backend="xfce",
                registry=[],
                config_home=directory,
            )
            self.assertEqual(item["mode"], "terminal")
            self.assertIn("sudo apt update", Path(item["runner"]).read_text())


if __name__ == "__main__":
    unittest.main()
