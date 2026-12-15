import shutil
from contextlib import contextmanager
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests import gtk_stub

gtk_stub.install()

from core.installer_manager import InstallResult
from core.data_loader import load_all
from core.size_service import SizeService
from core.system_detector import SystemInfo
from package_managers import get_manager
from package_managers.base import SizeInfo
from tests.test_phase2 import make, write
from core.images import resolve_image
from ui import main_window as mw
from ui.details_view import DetailsContext, DetailsWindow
from ui.export_dialog import ExportDialog


class FakeManager:
    name = "apt"

    def size_info(self, package, recommends=True):
        return SizeInfo(10.0, 50.0)

    def valid_package(self, package):
        return True


class FakeSudoSession:
    def __init__(self, ask_password):
        self.closed = False

    def authenticate(self):
        return True

    def privileged_argv(self, argv):
        return list(argv)

    def close(self):
        self.closed = True


class SmokeTests(unittest.TestCase):
    @contextmanager
    def _approved_install_dialogs(self):
        with mock.patch.object(
            mw,
            "ask_confirm",
            side_effect=lambda *args, **kwargs: args[3](True),
        ), mock.patch.object(
            mw,
            "ask_password",
            side_effect=lambda *args, **kwargs: args[2]("test-password"),
        ), mock.patch.object(
            mw.installer_manager,
            "SudoSession",
            FakeSudoSession,
        ):
            yield

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.aux_tmp = tempfile.TemporaryDirectory()
        self.aux = Path(self.aux_tmp.name)
        self.images = self.aux / "images"
        self.images.mkdir()
        (self.images / "pic.png").write_bytes(b"x")
        both = {
            "apt": {"package": "a", "commands": ["echo a"]},
            "github": {"apt": {"commands": ["echo gh"], "size_mb": 5}},
        }
        write(
            self.dir,
            "programming.jsonl",
            [
                make("one", "programming", subcategory="web_development", install_sources=both),
                make("two", "programming", weight="heavy", license="GPL-3.0-only"),
                make(
                    "blender",
                    "programming",
                    alt_versions=[{"version": "3.6", "install_sources": {"apt": {"package": "b36", "commands": ["echo 36"]}}}],
                ),
                make("fedora_only", "programming", license="", install_sources={"dnf": {"package": "x", "commands": ["echo x"]}}),
                make("recapp", "programming", install_sources={"apt": {"package": "recapp", "commands": ["sudo apt install -y recapp"]}}),
            ],
        )
        write(self.dir, "graphics.jsonl", [make("gimp", "graphics"), make("pic", "graphics", image="pic.png")])
        write(self.dir, "empty.jsonl", ["{broken"])
        with mock.patch.object(mw, "detect", return_value=SystemInfo("debian", "Debian GNU/Linux", "apt")):
            with mock.patch.object(mw, "get_manager", return_value=FakeManager()):
                self.win = mw.MainWindow(None, self.dir, self.images, self.aux / "sizes.json")

    def tearDown(self):
        self.tmp.cleanup()
        self.aux_tmp.cleanup()


    def test_package_manual_order_and_pin_are_scoped_to_the_current_list(self):
        from types import SimpleNamespace

        regular_a = SimpleNamespace(id="regular_a", name="Regular A")
        regular_b = SimpleNamespace(id="regular_b", name="Regular B")
        about = SimpleNamespace(id="about_xfce", name="About Xfce")
        self.win.category = "programming"
        self.win.sub = None
        self.win.query = ""
        scope = self.win._package_scope_key()
        self.win.layout.setdefault("packages", {})[scope] = ["regular_b", "regular_a", "about_xfce"]
        self.win.layout["package_pins"] = ["about_xfce"]
        ordered = self.win._ordered_package_records([regular_a, about, regular_b])
        self.assertEqual([record.id for record in ordered], ["about_xfce", "regular_b", "regular_a"])
        self.win.query = "xfce"
        self.assertIsNone(self.win._package_scope_key())

    def test_loaded_state(self):
        self.assertEqual(self.win.result.categories, ["empty", "graphics", "programming"])
        self.assertEqual(len(self.win.result.records), 7)
        self.assertTrue(self.win.result.issues)

    def test_full_catalog_categories_are_all_shown_in_sidebar(self):
        data_dir = ROOT / "data"
        result = load_all(data_dir)
        self.win.result = result
        self.win.category = None
        self.win.layout = {"categories": []}
        self.win._rebuild_sidebar()
        self.assertEqual(len(self.win.rows), 17)
        self.assertEqual(set(self.win.rows), set(result.categories))
        self.assertEqual(self.win.sidebar_title.get_text(), "My Packages (17)")

    def test_markdown_export_runs_in_background_and_writes_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "export.md"
            record = self.win.result.get("one")
            dialog = ExportDialog(self.win, [record], "Test export", manager="apt", size_service=self.win.sizes)
            dialog._start_export(target, ["name", "download_code"], "md")
            worker = dialog._export_thread
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            self.assertTrue(target.exists())
            self.assertIn("One", target.read_text(encoding="utf-8"))

    def test_availability(self):
        records = {r.id: r for r in self.win.result.records}
        self.assertTrue(self.win._is_available(records["one"]))
        self.assertFalse(self.win._is_available(records["fedora_only"]))

    def test_navigation_and_filters(self):
        row = self.win.rows["programming"]
        self.win._on_category_selected(None, row)
        self.assertEqual(self.win.category, "programming")
        button = mock.Mock()
        button.get_active.return_value = True
        self.win._on_chip_toggled(button, "web_development")
        self.assertEqual(self.win.sub, "web_development")
        self.win._on_chip_toggled(button, "")
        self.win._on_chip_toggled(button, None)
        self.win.weight_dropdown.get_selected = lambda: 3
        self.win._on_weight_changed()
        self.assertEqual(self.win.weight, "heavy")
        self.win.weight_dropdown.get_selected = lambda: 0
        self.win._on_weight_changed()
        self.assertIsNone(self.win.weight)

    def test_search_and_go_to(self):
        entry = mock.Mock()
        entry.get_text.return_value = "web"
        self.win._on_search_changed(entry)
        self.assertEqual(self.win.query, "web")
        self.win.go_to("programming", "web_development")
        self.assertEqual(self.win.query, "")
        self.assertEqual(self.win.sub, "web_development")
        self.win.go_to("graphics", None)
        entry.get_text.return_value = ""
        self.win._on_search_changed(entry)

    def test_selection_footer(self):
        self.win._on_toggle("one", True)
        self.assertEqual(self.win.selected, {"one"})
        self.win._on_toggle("one", False)
        self.assertEqual(self.win.selected, set())

    def test_ram_input_accepts_units_and_rejects_invalid_values(self):
        entry = mock.Mock()
        entry.get_text.return_value = "4GB"
        self.win._on_ram_changed(entry)
        self.assertEqual(self.win.ram_limit, 4000.0)
        entry.get_text.return_value = "512 MB"
        self.win._on_ram_changed(entry)
        self.assertEqual(self.win.ram_limit, 512.0)
        entry.get_text.return_value = "not a size"
        self.win._on_ram_changed(entry)
        self.assertIsNone(self.win.ram_limit)
        entry.add_css_class.assert_called_with("error")
        entry.get_text.return_value = ""
        self.win._on_ram_changed(entry)
        self.assertIsNone(self.win.ram_limit)
        entry.remove_css_class.assert_called_with("error")

    def test_install_flow_with_source_choice(self):
        done = threading.Event()
        calls = []

        def fake_run_batch(tasks, on_output, on_begin=None, on_result=None, wrap=None):
            results = []
            for task in tasks:
                calls.append((task.app_id, task.label, task.commands))
                if on_begin:
                    on_begin(task)
                on_output("line\n")
                result = InstallResult(task.app_id, task.name, task.label, task.app_id != "two", 0, "ok")
                if on_result:
                    on_result(result)
                results.append(result)
            return results

        original = self.win._on_install_finished

        def finished(progress, results, session):
            original(progress, results, session)
            self.finished_results = results
            done.set()

        self.win._on_install_finished = finished
        chosen = []

        def fake_ask(parent, name, sources, callback):
            chosen.append([s.key for s in sources])
            callback(sources[1])

        self.win._on_toggle("one", True)
        self.win._on_toggle("two", True)
        self.win._on_toggle("blender", True)
        self.win.versions["blender"] = "3.6"
        with self._approved_install_dialogs(), mock.patch.object(mw.installer_manager, "run_batch", fake_run_batch), mock.patch.object(mw, "ask_source", fake_ask):
            self.win.install_selected()
            self.assertTrue(done.wait(5))
        self.assertEqual(chosen, [["apt", "github"]])
        by_id = {c[0]: c for c in calls}
        self.assertEqual(by_id["one"][2], ["echo gh"])
        self.assertEqual(by_id["blender"][2], ["echo 36"])
        self.assertIn("(3.6)", by_id["blender"][1])
        self.assertEqual(self.win.selected, {"two"})

    def test_install_blocked_when_data_is_writable_by_everyone(self):
        import os

        os.chmod(self.dir / "graphics.jsonl", 0o666)
        shown = []
        self.win._on_toggle("gimp", True)
        with mock.patch.object(mw, "show_message", lambda *a: shown.append(a)):
            self.win.install_selected()
        self.assertTrue(shown)
        self.assertIn("not safe", shown[0][2])

    def test_details_window(self):
        record = self.win.result.get("blender")
        versions = {}
        context = DetailsContext(
            distro_name="Debian GNU/Linux",
            manager=FakeManager(),
            size_service=SizeService(FakeManager()),
            get_version=lambda app_id: versions.get(app_id, "Default"),
            set_version=versions.__setitem__,
            get_recommends=lambda: True,
            set_recommends=lambda value: None,
            image_path=lambda item: resolve_image(self.images, item.data.get("image")),
        )
        window = DetailsWindow(self.win, record, context)
        window.version_dropdown.get_selected = lambda: 1
        window._on_version_changed(["Default", "3.6"])
        self.assertEqual(versions["blender"], "3.6")
        unavailable = DetailsWindow(self.win, self.win.result.get("fedora_only"), context)
        self.assertIsNotNone(unavailable)

    def test_details_for_installed_and_unreadable_sizes(self):
        record = self.win.result.get("one")
        for info in (SizeInfo(already_installed=True), SizeInfo(), SizeInfo(20.9, 90.0)):

            class Reader(FakeManager):
                def size_info(self, package, info=info):
                    return info

            context = DetailsContext(
                distro_name="Debian GNU/Linux",
                manager=Reader(),
                size_service=SizeService(Reader()),
                get_version=lambda app_id: "Default",
                set_version=lambda app_id, version: None,
                get_recommends=lambda: True,
                set_recommends=lambda value: None,
                image_path=lambda item: resolve_image(self.images, item.data.get("image")),
            )
            self.assertIsNotNone(DetailsWindow(self.win, record, context))

    def test_license_filter(self):
        records = self.win.result.records
        self.assertEqual(len(self.win._apply_filters(records)), 7)
        self.win._on_license_toggled("GPL-3.0-only", True)
        self.assertEqual([r.id for r in self.win._apply_filters(records)], ["two"])
        self.win._on_license_toggled("Unknown", True)
        self.assertEqual(sorted(r.id for r in self.win._apply_filters(records)), ["fedora_only", "two"])
        self.win._on_license_toggled("Unknown", False)
        self.win._clear_licenses()
        self.assertEqual(self.win.licenses, set())
        self.assertEqual(len(self.win._apply_filters(records)), 7)

    def test_license_filter_survives_reload_only_for_existing_licenses(self):
        self.win._on_license_toggled("GPL-3.0-only", True)
        self.win._on_license_toggled("Nonexistent", True)
        self.win.reload()
        self.assertEqual(self.win.licenses, {"GPL"})

    def test_filters_combine(self):
        records = self.win.result.records
        self.win.weight = "heavy"
        self.win._on_license_toggled("MIT", True)
        self.assertEqual(self.win._apply_filters(records), [])
        self.win._clear_licenses()
        self.assertEqual([r.id for r in self.win._apply_filters(records)], ["two"])

    def test_install_without_recommends_rewrites_commands(self):
        done = threading.Event()
        calls = []

        def fake_run_batch(tasks, on_output, on_begin=None, on_result=None, wrap=None):
            for task in tasks:
                calls.append((task.app_id, task.label, task.commands))
            return [InstallResult(task.app_id, task.name, task.label, True, 0, "ok") for task in tasks]

        original = self.win._on_install_finished

        def finished(progress, results, session):
            original(progress, results, session)
            done.set()

        self.win._on_install_finished = finished
        self.win.set_recommends(False)
        self.win._on_toggle("recapp", True)
        with self._approved_install_dialogs(), mock.patch.object(mw.installer_manager, "run_batch", fake_run_batch):
            self.win.install_selected()
            self.assertTrue(done.wait(5))
        self.assertEqual(calls[0][2], ["sudo apt install --no-install-recommends -y recapp"])
        self.assertIn("no recommends", calls[0][1])

    def test_install_with_recommends_keeps_commands(self):
        done = threading.Event()
        calls = []

        def fake_run_batch(tasks, on_output, on_begin=None, on_result=None, wrap=None):
            for task in tasks:
                calls.append(task.commands)
            return [InstallResult(task.app_id, task.name, task.label, True, 0, "ok") for task in tasks]

        original = self.win._on_install_finished
        self.win._on_install_finished = lambda progress, results, session: (original(progress, results, session), done.set())
        self.win._on_toggle("recapp", True)
        with self._approved_install_dialogs(), mock.patch.object(mw.installer_manager, "run_batch", fake_run_batch):
            self.win.install_selected()
            self.assertTrue(done.wait(5))
        self.assertEqual(calls[0], ["sudo apt install -y recapp"])

    def test_successful_install_forgets_stored_package_sizes(self):
        self.win.sizes.cache.put("pm|apt|recapp|1", {"download_mb": 1.0, "space_mb": 2.0})
        self.win.sizes.cache.put("gh|o/r|latest", {"a": 1})
        self.win._on_install_finished(
            mock.Mock(),
            [InstallResult("recapp", "Recapp", "From APT", True, 0, "ok")],
            FakeSudoSession(lambda: "test-password"),
        )
        self.assertIsNone(self.win.sizes.cache.get("pm|apt|recapp|1", 100))
        self.assertEqual(self.win.sizes.cache.get("gh|o/r|latest", 100), {"a": 1})

    def test_reload_button_rereads_sizes(self):
        self.win.sizes.cache.put("pm|apt|x|1", {"download_mb": 1.0, "space_mb": 1.0})
        self.win.reload()
        self.assertIsNotNone(self.win.sizes.cache.get("pm|apt|x|1", 100))
        self.win.reload(True)
        self.assertIsNone(self.win.sizes.cache.get("pm|apt|x|1", 100))

    def test_recommends_choice_is_shared(self):
        self.assertTrue(self.win.recommends)
        self.win.set_recommends(False)
        self.assertFalse(self.win.recommends)
        self.win._on_recommends_changed()
        self.assertTrue(self.win.recommends)

    def test_details_with_and_without_image(self):
        with mock.patch(
            "ui.details_view.run_async",
            side_effect=lambda work, done: done(work(), None),
        ):
            for app_id, expected in (("pic", True), ("gimp", False)):
                record = self.win.result.get(app_id)
                context = DetailsContext(
                    distro_name="Debian GNU/Linux",
                    manager=FakeManager(),
                    size_service=SizeService(FakeManager(), None, self.win.sizes.cache),
                    get_version=lambda item: "Default",
                    set_version=lambda item, version: None,
                    get_recommends=lambda: True,
                    set_recommends=lambda value: None,
                    image_path=lambda item: resolve_image(self.images, item.data.get("image")),
                )
                self.assertEqual(context.image_path(record) is not None, expected)
                self.assertIsNotNone(DetailsWindow(self.win, record, context))

    def test_details_with_two_sources_reads_both(self):
        record = self.win.result.get("one")
        seen = []

        class Reader:
            def get(self, source, recommends=True):
                seen.append((source.key, recommends))
                return SizeInfo(1.0, 2.0, note=source.key)

        context = DetailsContext(
            distro_name="Debian GNU/Linux",
            manager=FakeManager(),
            size_service=Reader(),
            get_version=lambda item: "Default",
            set_version=lambda item, version: None,
            get_recommends=lambda: False,
            set_recommends=lambda value: None,
            image_path=lambda item: None,
        )
        DetailsWindow(self.win, record, context)
        self.assertEqual(sorted(seen), [("apt", False), ("github", False)])

    def test_all_selected_applications_go_to_one_batch(self):
        done = threading.Event()
        batches = []

        def fake_run_batch(tasks, on_output, on_begin=None, on_result=None, wrap=None):
            batches.append([task.app_id for task in tasks])
            return [InstallResult(task.app_id, task.name, task.label, True, 0, "ok") for task in tasks]

        original = self.win._on_install_finished
        self.win._on_install_finished = lambda progress, results, session: (original(progress, results, session), done.set())
        self.win._on_toggle("recapp", True)
        self.win._on_toggle("gimp", True)
        self.win._on_toggle("two", True)
        with self._approved_install_dialogs(), mock.patch.object(mw.installer_manager, "run_batch", fake_run_batch):
            self.win.install_selected()
            self.assertTrue(done.wait(5))
        self.assertEqual(len(batches), 1)
        self.assertEqual(sorted(batches[0]), ["gimp", "recapp", "two"])

    def test_issues_and_reload(self):
        self.win.show_issues()
        self.win.reload()
        self.assertEqual(len(self.win.result.records), 7)

    def test_open_program_category_switches_to_requested_section(self):
        self.win.program_manager.refresh = lambda: None
        selected = []
        self.win.program_manager.select_category = lambda category: selected.append(category) or True
        self.assertTrue(self.win.open_program_category("favorites"))
        self.assertEqual(selected, ["favorites"])
        self.assertEqual(self.win.mode, "programs")

    def test_workspace_switching_preserves_both_modes(self):
        with mock.patch.object(self.win.program_manager, "refresh") as refresh:
            self.win.program_tab.set_active(True)
            self.win._on_mode_toggled(self.win.program_tab)
            self.assertEqual(self.win.mode, "programs")
            refresh.assert_called_once()
            self.win.package_tab.set_active(True)
            self.win._on_mode_toggled(self.win.package_tab)
            self.assertEqual(self.win.mode, "packages")


if __name__ == "__main__":
    unittest.main()
