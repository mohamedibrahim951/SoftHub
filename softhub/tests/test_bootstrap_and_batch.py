import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import bootstrap
from core.installer_manager import InstallTask, run_batch
from core.size_cache import SizeCache
from core.system_detector import SystemInfo

DEBIAN = SystemInfo("debian", "Debian GNU/Linux", "apt")
FEDORA = SystemInfo("fedora", "Fedora Linux", "dnf")
ARCH = SystemInfo("arch", "Arch Linux", "pacman")
ALPINE = SystemInfo("alpine", "Alpine Linux", None)


def checks(gtk=True, polkit=True, python_apt=True):
    return {"gtk": lambda: gtk, "polkit": lambda: polkit, "python-apt": lambda: python_apt}


class Recorder:
    def __init__(self, run_result=True, answer="y"):
        self.run_result = run_result
        self.answer = answer
        self.runs = []
        self.questions = []
        self.restarts = 0
        self.messages = []

    def ask(self, question):
        self.questions.append(question)
        return self.answer

    def run(self, manager, packages):
        self.runs.append((manager, list(packages)))
        return self.run_result

    def restart(self):
        self.restarts += 1

    def out(self, message):
        self.messages.append(message)


class FindMissingTests(unittest.TestCase):
    def test_everything_present(self):
        self.assertEqual(bootstrap.find_missing(DEBIAN, checks()), ([], []))

    def test_required_items(self):
        self.assertEqual(bootstrap.find_missing(DEBIAN, checks(gtk=False)), (["gtk"], []))
        self.assertEqual(bootstrap.find_missing(DEBIAN, checks(gtk=False, polkit=False)), (["gtk", "polkit"], []))

    def test_python_apt_is_optional_and_only_on_apt(self):
        self.assertEqual(bootstrap.find_missing(DEBIAN, checks(python_apt=False)), ([], ["python-apt"]))
        self.assertEqual(bootstrap.find_missing(FEDORA, checks(python_apt=False)), ([], []))
        self.assertEqual(bootstrap.find_missing(ARCH, checks(python_apt=False)), ([], []))

    def test_package_names(self):
        self.assertEqual(bootstrap.packages_for(["gtk", "polkit"], "apt"), ["python3-gi", "gir1.2-gtk-4.0", "policykit-1"])
        self.assertEqual(bootstrap.packages_for(["gtk", "polkit"], "dnf"), ["python3-gobject", "gtk4", "polkit"])
        self.assertEqual(bootstrap.packages_for(["gtk", "polkit"], "pacman"), ["python-gobject", "gtk4", "polkit"])
        self.assertEqual(bootstrap.packages_for(["python-apt"], "dnf"), [])
        self.assertEqual(bootstrap.packages_for(["gtk"], None), [])

    def test_install_scripts(self):
        self.assertEqual(
            bootstrap.install_script("apt", ["python3-gi", "gir1.2-gtk-4.0"]),
            "apt-get update && apt-get install -y python3-gi gir1.2-gtk-4.0",
        )
        self.assertEqual(bootstrap.install_script("dnf", ["gtk4"]), "dnf install -y gtk4")
        self.assertEqual(bootstrap.install_script("pacman", ["gtk4"]), "pacman -S --noconfirm --needed gtk4")
        self.assertEqual(bootstrap.install_script(None, ["gtk4"]), "")
        self.assertFalse(bootstrap.run_install(None, ["gtk4"]))


class EnsureReadyTests(unittest.TestCase):
    def call(self, recorder, system=DEBIAN, interactive=True, environ=None, cache=None, version=(3, 12), **check_args):
        self.cache = cache or SizeCache(Path(self.tmp.name) / "c.json")
        return bootstrap.ensure_ready(
            system=system,
            checks=checks(**check_args),
            ask=recorder.ask,
            run=recorder.run,
            restart_program=recorder.restart,
            interactive=interactive,
            cache=self.cache,
            out=recorder.out,
            environ={} if environ is None else environ,
            version=version,
        )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_nothing_missing_does_nothing(self):
        recorder = Recorder()
        self.assertTrue(self.call(recorder))
        self.assertEqual((recorder.runs, recorder.questions, recorder.restarts), ([], [], 0))

    def test_missing_gtk_is_installed_after_confirmation_and_restarts(self):
        recorder = Recorder()
        self.assertTrue(self.call(recorder, gtk=False))
        self.assertEqual(recorder.runs, [("apt", ["python3-gi", "gir1.2-gtk-4.0"])])
        self.assertEqual(recorder.restarts, 1)
        self.assertEqual(len(recorder.questions), 1)

    def test_declining_stops_the_start(self):
        recorder = Recorder(answer="n")
        self.assertFalse(self.call(recorder, gtk=False))
        self.assertEqual((recorder.runs, recorder.restarts), ([], 0))

    def test_default_answer_is_yes(self):
        recorder = Recorder(answer="")
        self.assertTrue(self.call(recorder, polkit=False))
        self.assertEqual(recorder.runs, [("apt", ["policykit-1"])])

    def test_without_a_terminal_it_installs_without_asking(self):
        recorder = Recorder()
        self.assertTrue(self.call(recorder, interactive=False, gtk=False))
        self.assertEqual(recorder.questions, [])
        self.assertEqual(len(recorder.runs), 1)
        self.assertEqual(recorder.restarts, 1)

    def test_failed_installation_prints_the_manual_command(self):
        recorder = Recorder(run_result=False)
        self.assertFalse(self.call(recorder, gtk=False))
        self.assertEqual(recorder.restarts, 0)
        self.assertTrue(any("apt-get install -y python3-gi" in message for message in recorder.messages))

    def test_still_missing_after_a_restart_does_not_loop(self):
        recorder = Recorder()
        self.assertFalse(self.call(recorder, environ={bootstrap.RESTART_FLAG: "1"}, gtk=False))
        self.assertEqual((recorder.runs, recorder.restarts), ([], 0))

    def test_unsupported_system_cannot_be_fixed_automatically(self):
        recorder = Recorder()
        self.assertFalse(self.call(recorder, system=ALPINE, gtk=False))
        self.assertEqual(recorder.runs, [])
        self.assertTrue(recorder.messages)

    def test_other_package_managers(self):
        recorder = Recorder()
        self.assertTrue(self.call(recorder, system=FEDORA, gtk=False))
        self.assertEqual(recorder.runs, [("dnf", ["python3-gobject", "gtk4"])])

    def test_old_python_is_rejected(self):
        recorder = Recorder()
        self.assertFalse(self.call(recorder, version=(3, 7)))
        self.assertTrue(recorder.messages)

    def test_optional_python_apt_is_offered_once(self):
        recorder = Recorder()
        self.assertTrue(self.call(recorder, python_apt=False))
        self.assertEqual(recorder.runs, [("apt", ["python3-apt"])])
        self.assertEqual(recorder.restarts, 0)
        self.assertTrue(self.call(recorder, cache=self.cache, python_apt=False))
        self.assertEqual(len(recorder.runs), 1)
        self.assertEqual(len(recorder.questions), 1)

    def test_optional_can_be_declined_and_is_not_asked_again(self):
        recorder = Recorder(answer="n")
        self.assertTrue(self.call(recorder, python_apt=False))
        self.assertEqual(recorder.runs, [])
        self.assertTrue(self.call(recorder, cache=self.cache, python_apt=False))
        self.assertEqual(len(recorder.questions), 1)

    def test_optional_failure_does_not_block(self):
        recorder = Recorder(run_result=False)
        self.assertTrue(self.call(recorder, python_apt=False))

    def test_optional_is_skipped_without_a_terminal(self):
        recorder = Recorder()
        self.assertTrue(self.call(recorder, interactive=False, python_apt=False))
        self.assertEqual((recorder.runs, recorder.questions), ([], []))


class AccessibilityTests(unittest.TestCase):
    def test_disabled_when_the_service_is_missing(self):
        environ = {}
        self.assertTrue(bootstrap.silence_missing_accessibility(environ, launchers=("/nonexistent/launcher",)))
        self.assertEqual(environ["GTK_A11Y"], "none")

    def test_untouched_when_the_service_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            launcher = Path(tmp) / "at-spi-bus-launcher"
            launcher.write_text("x", encoding="utf-8")
            environ = {}
            self.assertFalse(bootstrap.silence_missing_accessibility(environ, launchers=(str(launcher),)))
            self.assertNotIn("GTK_A11Y", environ)

    def test_user_choice_wins(self):
        environ = {"GTK_A11Y": "atspi"}
        self.assertFalse(bootstrap.silence_missing_accessibility(environ, launchers=()))
        self.assertEqual(environ["GTK_A11Y"], "atspi")


def plain(argv):
    return list(argv)


class BatchTests(unittest.TestCase):
    def run_batch(self, tasks, wrap=plain):
        self.lines = []
        self.begun = []
        self.finished = []
        return run_batch(tasks, self.lines.append, self.begun.append, self.finished.append, wrap=wrap)

    def test_results_come_back_per_application_in_order(self):
        tasks = [
            InstallTask("a", "A", "From APT", ["echo one", "echo two"]),
            InstallTask("b", "B", "From APT", ["echo before", "exit 3", "echo after"]),
            InstallTask("c", "C", "From APT", ["echo last"]),
        ]
        results = self.run_batch(tasks)
        self.assertEqual([(r.app_id, r.success, r.returncode) for r in results], [("a", True, 0), ("b", False, 3), ("c", True, 0)])
        self.assertEqual([t.app_id for t in self.begun], ["a", "b", "c"])
        self.assertEqual([r.app_id for r in self.finished], ["a", "b", "c"])
        self.assertEqual(self.lines, ["one\n", "two\n", "before\n", "last\n"])

    def test_a_broken_command_does_not_stop_the_others(self):
        tasks = [
            InstallTask("a", "A", "x", ["echo 'unterminated"]),
            InstallTask("b", "B", "x", ["echo fine"]),
        ]
        results = self.run_batch(tasks)
        self.assertFalse(results[0].success)
        self.assertTrue(results[1].success)

    def test_an_empty_task_fails_without_running(self):
        results = self.run_batch([InstallTask("a", "A", "x", []), InstallTask("b", "B", "x", ["true"])])
        self.assertEqual([r.success for r in results], [False, True])
        self.assertEqual(results[0].message, "No commands to run")
        self.assertEqual([t.app_id for t in self.begun], ["b"])

    def test_only_empty_tasks(self):
        results = self.run_batch([InstallTask("a", "A", "x", [" "])])
        self.assertFalse(results[0].success)

    def test_output_that_looks_like_a_marker_is_just_output(self):
        task = InstallTask("a", "A", "x", ["echo '@@SOFTHUB-fake-END 1 0'", "exit 4"])
        results = self.run_batch([task])
        self.assertFalse(results[0].success)
        self.assertEqual(results[0].returncode, 4)
        self.assertIn("@@SOFTHUB-fake-END 1 0\n", self.lines)

    def test_cancelled_authentication_fails_every_application(self):
        tasks = [InstallTask("a", "A", "x", ["true"]), InstallTask("b", "B", "x", ["true"])]
        results = self.run_batch(tasks, wrap=lambda argv: ["/bin/sh", "-c", "exit 126"])
        self.assertEqual([r.success for r in results], [False, False])
        self.assertIn("Authentication", results[0].message)
        self.assertEqual(self.begun, [])

    def test_a_process_that_dies_early_reports_it(self):
        tasks = [InstallTask("a", "A", "x", ["true"])]
        results = self.run_batch(tasks, wrap=lambda argv: ["/bin/sh", "-c", "exit 5"])
        self.assertFalse(results[0].success)
        self.assertEqual(results[0].message, "Did not finish")

    def test_missing_pkexec_is_reported(self):
        def broken(argv):
            raise FileNotFoundError("pkexec is not installed")

        results = self.run_batch([InstallTask("a", "A", "x", ["true"])], wrap=broken)
        self.assertFalse(results[0].success)
        self.assertIn("pkexec", results[0].message)

    def test_one_process_for_everything(self):
        calls = []

        def counting(argv):
            calls.append(argv)
            return list(argv)

        self.run_batch([InstallTask(str(i), str(i), "x", ["true"]) for i in range(4)], wrap=counting)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:2], ["/bin/sh", "-c"])
        self.assertEqual(len(calls[0]), 4 + 4)


if __name__ == "__main__":
    unittest.main()
