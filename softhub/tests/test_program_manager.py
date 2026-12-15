import tempfile
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests import gtk_stub

gtk_stub.install()

from core.program_preferences import load_program_preferences, save_program_preferences
from core.desktop_applications import (
    discover_applications,
    display_category,
    load_favorites,
    save_favorites,
)
from ui.program_manager import ProgramManagerView


class FakeAppInfo:
    def __init__(self, app_id, name, description="", visible=True, icon=None):
        self.app_id = app_id
        self.name = name
        self.description = description
        self.visible = visible
        self.icon = icon

    def should_show(self):
        return self.visible

    def get_id(self):
        return self.app_id

    def get_display_name(self):
        return self.name

    def get_name(self):
        return self.name

    def get_description(self):
        return self.description

    def get_icon(self):
        return self.icon

    def launch(self, files, context):
        return True


class FakeDesktopInfo:
    def __init__(self, categories, executable, filename):
        self.categories = categories
        self.executable = executable
        self.filename = filename

    def should_show(self):
        return True

    def get_categories(self):
        return self.categories

    def get_executable(self):
        return self.executable

    def get_filename(self):
        return self.filename


class DesktopApplicationTests(unittest.TestCase):
    def test_favorites_round_trip_and_deduplicate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings" / "favorites.json"
            self.assertTrue(save_favorites(["browser.desktop", "editor.desktop", "browser.desktop"], path))
            self.assertEqual(load_favorites(path), ["browser.desktop", "editor.desktop"])

    def test_invalid_favorites_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "favorites.json"
            path.write_text("{not valid", encoding="utf-8")
            self.assertEqual(load_favorites(path), [])

    def test_favorites_reject_non_string_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "favorites.json"
            path.write_text('["one.desktop", 3, null, "two.desktop"]', encoding="utf-8")
            self.assertEqual(load_favorites(path), ["one.desktop", "two.desktop"])

    def test_category_mapping(self):
        self.assertEqual(display_category(("WebBrowser", "Network")), "Internet")
        self.assertEqual(display_category(("AudioVideo",)), "Multimedia")
        self.assertEqual(display_category(("Development", "IDE")), "Development")
        self.assertEqual(display_category(("UnknownCategory",)), "Other")

    def test_discovery_filters_hidden_entries_and_sorts_results(self):
        visible = FakeAppInfo("zeta.desktop", "Zeta")
        hidden = FakeAppInfo("hidden.desktop", "Hidden", visible=False)
        alpha = FakeAppInfo("alpha.desktop", "Alpha", "Text editor")
        desktop = {
            "zeta.desktop": FakeDesktopInfo("Game;", "zeta", "/usr/share/applications/zeta.desktop"),
            "alpha.desktop": FakeDesktopInfo("Utility;TextEditor;", "alpha", "/usr/share/applications/alpha.desktop"),
        }

        class AppInfoAPI:
            @staticmethod
            def get_all():
                return [visible, hidden, alpha]

        class DesktopInfoAPI:
            @staticmethod
            def new(app_id):
                return desktop.get(app_id)

        gio = SimpleNamespace(AppInfo=AppInfoAPI, DesktopAppInfo=DesktopInfoAPI)
        result = discover_applications(gio)
        self.assertEqual([app.app_id for app in result], ["alpha.desktop", "zeta.desktop"])
        self.assertEqual(result[0].category, "Accessories")
        self.assertEqual(result[1].category, "Games")
        self.assertEqual(result[0].executable, "alpha")

    def test_discovery_returns_empty_when_gio_lookup_fails(self):
        class BrokenAppInfoAPI:
            @staticmethod
            def get_all():
                raise RuntimeError("GIO unavailable")

        gio = SimpleNamespace(AppInfo=BrokenAppInfoAPI, DesktopAppInfo=SimpleNamespace())
        self.assertEqual(discover_applications(gio), [])

    def test_program_manager_filters_favorites_and_categories(self):
        view = ProgramManagerView(None)
        browser = SimpleNamespace(app_id="browser.desktop", name="Browser", description="Web browsing", executable="browser", category="Internet")
        editor = SimpleNamespace(app_id="editor.desktop", name="Editor", description="Text editor", executable="editor", category="Accessories")
        view.apps = [browser, editor]
        view.favorites = ["editor.desktop"]
        view.current_category = "favorites"
        self.assertEqual([app.app_id for app in view._visible_apps()], ["editor.desktop"])
        view.current_category = "internet"
        view.query = "web"
        self.assertEqual([app.app_id for app in view._visible_apps()], ["browser.desktop"])

    def test_program_preferences_round_trip_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "program-preferences.json"
            preferences = {
                "custom_categories": [{"id": "custom:one", "name": "My Tools"}, {"id": "bad", "name": "Invalid"}],
                "hidden_categories": ["internet", "internet", 4],
                "category_order": ["custom:one", "internet"],
                "pinned_categories": ["custom:one"],
                "app_categories": {"browser.desktop": "custom:one", "invalid.desktop": "wrong"},
                "app_orders": {"all": ["browser.desktop", "editor.desktop"]},
                "pinned_apps": ["editor.desktop"],
            }
            self.assertTrue(save_program_preferences(preferences, path))
            loaded = load_program_preferences(path)
            self.assertEqual(loaded["custom_categories"], [{"id": "custom:one", "name": "My Tools"}])
            self.assertEqual(loaded["hidden_categories"], ["internet"])
            self.assertEqual(loaded["app_categories"], {"browser.desktop": "custom:one"})
            self.assertEqual(loaded["app_orders"]["all"], ["browser.desktop", "editor.desktop"])
            self.assertEqual(loaded["pinned_apps"], ["editor.desktop"])

    def test_custom_category_deletion_keeps_applications_and_restores_system_grouping(self):
        view = ProgramManagerView(None)
        browser = SimpleNamespace(app_id="browser.desktop", name="Browser", description="Web browsing", executable="browser", category="Internet", icon=None)
        category_id = "custom:tools"
        view.apps = [browser]
        view.preferences = {
            "custom_categories": [{"id": category_id, "name": "My Tools"}],
            "hidden_categories": [],
            "category_order": [category_id, "internet"],
            "pinned_categories": [],
            "app_categories": {"browser.desktop": category_id},
            "app_order": [],
            "app_orders": {},
            "pinned_apps": [],
        }
        view.current_category = category_id
        with mock.patch("ui.program_manager.save_program_preferences", return_value=True):
            view._delete_category(category_id)
        self.assertEqual(view.apps, [browser])
        self.assertEqual(view.preferences["app_categories"], {})
        self.assertEqual(view.current_category, "all")
        self.assertEqual([app.app_id for app in view._visible_apps()], ["browser.desktop"])

    def test_favorites_keep_the_users_added_order_until_manually_reordered(self):
        view = ProgramManagerView(None)
        browser = SimpleNamespace(app_id="browser.desktop", name="Browser", description="Web browsing", executable="browser", category="Internet", icon=None)
        editor = SimpleNamespace(app_id="editor.desktop", name="Editor", description="Text editor", executable="editor", category="Accessories", icon=None)
        about = SimpleNamespace(app_id="about.desktop", name="About Xfce", description="Desktop information", executable="xfce4-about", category="System", icon=None)
        view.apps = [browser, editor, about]
        view.favorites = ["editor.desktop", "browser.desktop", "about.desktop"]
        view.current_category = "favorites"
        self.assertEqual([app.app_id for app in view._visible_apps()], view.favorites)
        view.preferences["app_orders"] = {"favorites": ["about.desktop", "browser.desktop", "editor.desktop"]}
        self.assertEqual([app.app_id for app in view._visible_apps()], ["about.desktop", "browser.desktop", "editor.desktop"])

    def test_builtin_category_hide_is_reversible(self):
        view = ProgramManagerView(None)
        browser = SimpleNamespace(app_id="browser.desktop", name="Browser", description="Web browsing", executable="browser", category="Internet", icon=None)
        view.apps = [browser]
        view.preferences = {
            "custom_categories": [],
            "hidden_categories": [],
            "category_order": ["internet"],
            "pinned_categories": [],
            "app_categories": {},
            "app_order": [],
            "app_orders": {},
            "pinned_apps": [],
        }
        with mock.patch("ui.program_manager.save_program_preferences", return_value=True):
            view._hide_system_category("internet")
        self.assertNotIn("internet", [item["id"] for item in view._category_specs()])
        view.preferences["hidden_categories"] = []
        self.assertIn("internet", [item["id"] for item in view._category_specs()])

    def test_program_manager_custom_categories_pin_order_and_default_items(self):
        view = ProgramManagerView(None)
        browser = SimpleNamespace(app_id="browser.desktop", name="Browser", description="Web browsing", executable="browser", category="Internet")
        editor = SimpleNamespace(app_id="editor.desktop", name="Editor", description="Text editor", executable="editor", category="Accessories")
        about = SimpleNamespace(app_id="xfce-about.desktop", name="About Xfce", description="Desktop information", executable="xfce4-about", category="System")
        custom_id = "custom:tools"
        view.apps = [about, editor, browser]
        view.preferences = {
            "custom_categories": [{"id": custom_id, "name": "My Tools"}],
            "hidden_categories": [],
            "category_order": ["system", custom_id, "internet", "accessories"],
            "pinned_categories": [custom_id],
            "app_categories": {"editor.desktop": custom_id},
            "app_order": [],
            "app_orders": {},
            "pinned_apps": ["browser.desktop"],
        }
        view.current_category = "all"
        self.assertEqual([app.app_id for app in view._visible_apps()], ["browser.desktop", "editor.desktop", "xfce-about.desktop"])
        view.current_category = custom_id
        self.assertEqual([app.app_id for app in view._visible_apps()], ["editor.desktop"])
        view.current_category = "accessories"
        self.assertEqual(view._visible_apps(), [])
        specs = view._category_specs()
        self.assertEqual(specs[0]["id"], custom_id)
        self.assertTrue(ProgramManagerView._is_default_application(about))


    def test_shortcut_dialogs_build_with_program_and_command_modes(self):
        view = ProgramManagerView(None)
        with mock.patch("ui.program_manager.detect_backend", return_value="xfce"):
            view._prompt_new_shortcut()
            app = SimpleNamespace(app_id="browser.desktop", name="Browser", desktop_file="/usr/share/applications/browser.desktop")
            view._prompt_new_shortcut(initial_app=app)


if __name__ == "__main__":
    unittest.main()
