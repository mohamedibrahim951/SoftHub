import json
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from core import installer_manager
from core.data_loader import load_all
from core.dependencies import query as query_dependencies
from core.images import resolve_image
from core.installer_manager import InstallTask, apply_recommends
from core.models import display_name
from core.search_engine import (
    SearchEngine,
    collect_licenses,
    filter_interface,
    filter_license,
    filter_ram,
    filter_weight,
    normalize_license_selection,
)
from core.size_cache import SizeCache
from core.size_service import SizeService
from core.system_detector import detect
from core.size_parser import parse_mb
from core.versions import DEFAULT_VERSION, is_available, resolve
from package_managers import get_manager
from ui.application_view import ApplicationList
from ui.details_view import CustomDependenciesWindow, RECOMMENDS_CHOICES, DetailsContext, DetailsWindow
from ui.export_dialog import ExportDialog
from ui.dialogs import ask_confirm, ask_install_order, ask_order_position, ask_password, show_message
from ui.helpers import call_later, clear, make_label, margins
from ui.progress_view import ProgressWindow
from ui.program_manager import ProgramManagerView
from ui.source_selector import ask_source

WEIGHT_CHOICES = [None, "low", "mid", "heavy", "very_heavy"]
WEIGHT_TITLES = ["All", "Lightweight", "Mid", "Heavy", "Very Heavy"]
INTERFACE_VALUES = [None, "gui", "tui", "cli", "web"]
UNSET = object()

MAX_PASSWORD_ATTEMPTS = 3


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, application, data_dir, assets_dir=None, cache_path=None):
        super().__init__(application=application)
        self.set_title("SoftHub")
        self.set_default_size(1120, 740)

        self.data_dir = Path(data_dir)
        self.assets_dir = Path(assets_dir) if assets_dir else self.data_dir.parent / "assets" / "images"
        self.system = detect()
        self.pm = get_manager(self.system.manager) if self.system.manager else None
        self.sizes = SizeService(self.pm, self.system, SizeCache(cache_path))

        self.result = None
        self.engine = None
        self.selected = set()
        self.versions = {}
        self.weight = None
        self.licenses = set()
        self.interfaces = set()
        self.ram_limit = None
        self.recommends = True
        self.recommend_mode = "with"
        self.custom_choices = {}
        self.install_order = "original"
        self._install_execution_mode = "sequential"
        self._suppress_recommend_callback = False
        self.query = ""
        self.category = None
        self.sub = None
        self.pending_sub = UNSET
        self.rows = {}
        self.current_display_records = []
        self.layout = self._load_layout_preferences()

        self.mode = "packages"
        self.package_header_controls = []
        self._build_header()
        self._build_body()
        self.reload()

    def _build_header(self):
        header = Gtk.HeaderBar()
        reload_button = Gtk.Button(icon_name="view-refresh-symbolic")
        reload_button.set_tooltip_text("Refresh the current view")
        reload_button.connect("clicked", lambda _b: self._reload_current_view())
        self.issues_button = Gtk.Button(label="Issues")
        self.issues_button.connect("clicked", lambda _b: self.show_issues())
        header.pack_start(reload_button)
        header.pack_start(self.issues_button)
        export_button = Gtk.MenuButton(label="Export")
        export_popover = Gtk.Popover()
        export_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        margins(export_box, 7, 7, 7, 7)
        export_selected = Gtk.Button(label="Export Selected Packages...")
        export_selected.connect("clicked", lambda *_args: (export_popover.popdown(), self.export_selected_packages()))
        export_categories = Gtk.Button(label="Export Categories...")
        export_categories.connect("clicked", lambda *_args: (export_popover.popdown(), self.export_multiple_categories()))
        export_box.append(export_selected)
        export_box.append(export_categories)
        export_popover.set_child(export_box)
        export_button.set_popover(export_popover)
        header.pack_start(export_button)
        self.export_selected_button = export_selected
        self.package_header_controls.append(export_button)

        simple_mode_button = Gtk.Button(label="Simple Mode")
        simple_mode_button.set_tooltip_text("Switch to the lightweight Simple Mode interface")
        simple_mode_button.connect(
            "clicked",
            lambda *_args: getattr(self.get_application(), "show_simple_mode", lambda: None)(),
        )
        header.pack_start(simple_mode_button)

        identity = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        logo_path = Path(__file__).resolve().parents[1] / "assets" / "softhub.png"
        logo = Gtk.Image.new_from_file(str(logo_path))
        logo.set_pixel_size(24)
        identity.append(logo)
        identity.append(Gtk.Label(label="SoftHub"))
        header.set_title_widget(identity)

        self.weight_dropdown = Gtk.DropDown.new_from_strings(WEIGHT_TITLES)
        self.weight_dropdown.connect("notify::selected", self._on_weight_changed)
        weight_label = make_label("Hardware Class", ["dim"])
        header.pack_end(self.weight_dropdown)
        header.pack_end(weight_label)
        self.package_header_controls.extend([self.weight_dropdown, weight_label])

        self.interface_button = Gtk.MenuButton(label="Interface")
        interface_popover = Gtk.Popover()
        interface_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        margins(interface_box, 10, 10, 10, 10)
        self.interface_checks = {}
        for value, title in (("gui", "GUI"), ("tui", "TUI"), ("cli", "CLI"), ("web", "Web")):
            check = Gtk.CheckButton(label=title)
            check.connect("toggled", self._on_interface_toggled)
            self.interface_checks[value] = check
            interface_box.append(check)
        interface_popover.set_child(interface_box)
        self.interface_button.set_popover(interface_popover)
        header.pack_end(self.interface_button)
        self.package_header_controls.append(self.interface_button)

        self.ram_entry = Gtk.Entry()
        self.ram_entry.set_placeholder_text("RAM <= 4GB")
        self.ram_entry.set_width_chars(12)
        self.ram_entry.set_tooltip_text(
            "Enter a limit such as 512MB, 2048MB or 4GB. A number without a unit means MB. "
            "Apps with unknown minimum RAM stay visible."
        )
        self.ram_entry.connect("changed", self._on_ram_changed)
        ram_label = make_label("RAM", ["dim"])
        header.pack_end(self.ram_entry)
        header.pack_end(ram_label)
        self.package_header_controls.extend([self.ram_entry, ram_label])

        self.license_button = Gtk.MenuButton(label="License")
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        margins(box, 10, 10, 10, 10)
        show_all = Gtk.Button(label="Show all licenses")
        show_all.connect("clicked", lambda _b: self._clear_licenses())
        self.license_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scroller = Gtk.ScrolledWindow()
        scroller.set_size_request(280, 300)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(self.license_list)
        box.append(show_all)
        box.append(scroller)
        popover.set_child(box)
        self.license_button.set_popover(popover)
        header.pack_end(self.license_button)
        self.package_header_controls.append(self.license_button)
        self.set_titlebar(header)

    def _build_body(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        mode_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        mode_bar.add_css_class("mode-bar")
        margins(mode_bar, 8, 4, 14, 14)
        self.package_tab = Gtk.ToggleButton(label="Package Installer")
        self.program_tab = Gtk.ToggleButton(label="Program Manager")
        self.program_tab.set_group(self.package_tab)
        self.package_tab.connect("toggled", self._on_mode_toggled)
        self.program_tab.connect("toggled", self._on_mode_toggled)
        mode_bar.append(self.package_tab)
        mode_bar.append(self.program_tab)
        mode_bar.append(make_label("Choose what you want to do", ["dim"]))
        root.append(mode_bar)

        package_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.search = Gtk.SearchEntry()
        if hasattr(self.search, "set_placeholder_text"):
            self.search.set_placeholder_text("Search packages, categories and subcategories")
        self.search.connect("search-changed", self._on_search_changed)
        margins(self.search, 12, 8, 14, 14)
        package_page.append(self.search)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        body.set_vexpand(True)

        sidebar_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar_panel.set_size_request(230, -1)
        sidebar_panel.set_vexpand(True)
        self.sidebar_title = make_label("My Packages", ["section-title"])
        self.sidebar_title.set_margin_start(12)
        self.sidebar_title.set_margin_top(8)
        sidebar_panel.append(self.sidebar_title)

        sidebar_scroller = Gtk.ScrolledWindow()
        sidebar_scroller.set_size_request(230, -1)
        sidebar_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sidebar_scroller.set_vexpand(True)
        self.sidebar = Gtk.ListBox()
        self.sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar.set_vexpand(True)
        self.sidebar.set_valign(Gtk.Align.START)
        self.sidebar.add_css_class("sidebar")
        self.sidebar.connect("row-selected", self._on_category_selected)
        sidebar_scroller.set_child(self.sidebar)
        sidebar_panel.append(sidebar_scroller)
        body.append(sidebar_panel)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right.set_hexpand(True)
        margins(right, 4, 4, 10, 10)
        self.chips = Gtk.FlowBox()
        self.chips.set_selection_mode(Gtk.SelectionMode.NONE)
        self.chips.set_max_children_per_line(12)
        self.chips.set_homogeneous(False)
        self.notice = make_label("", ["notice"], wrap=True)
        self.app_list = ApplicationList()
        right.append(self.chips)
        right.append(self.notice)
        right.append(self.app_list)
        body.append(right)
        package_page.append(body)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        margins(footer, 10, 10, 14, 14)
        footer.add_css_class("footer")
        manager_text = self.system.manager.upper() if self.system.manager else "unsupported"
        self.system_label = make_label(f"{self.system.name}  |  {manager_text}", ["dim"])
        self.system_label.set_hexpand(True)
        self.count_label = make_label("0 selected")
        self.recommends_dropdown = Gtk.DropDown.new_from_strings(RECOMMENDS_CHOICES)
        self.recommends_dropdown.connect("notify::selected", self._on_recommends_changed)
        self.recommends_dropdown.set_visible(self.system.manager in ("apt", "dnf"))
        self.order_dropdown = Gtk.DropDown.new_from_strings(
            ["Selected order", "Parallel", "Smallest first", "Largest first", "Choose order"]
        )
        self.order_dropdown.connect("notify::selected", self._on_install_order_changed)
        self.order_dropdown.set_tooltip_text("Choose how selected applications are installed")
        self.install_button = Gtk.Button(label="Install Selected")
        self.install_button.add_css_class("suggested-action")
        self.install_button.connect("clicked", lambda _b: self.install_selected())
        self.export_selected_button.set_sensitive(False)
        footer.append(self.system_label)
        footer.append(self.count_label)
        footer.append(self.recommends_dropdown)
        footer.append(self.order_dropdown)
        footer.append(self.install_button)
        package_page.append(footer)

        self.package_page = package_page
        self.program_manager = ProgramManagerView(self)
        self.mode_stack = Gtk.Stack()
        self.mode_stack.set_vexpand(True)
        self.mode_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.mode_stack.add_named(self.package_page, "packages")
        self.mode_stack.add_named(self.program_manager, "programs")
        self.mode_stack.set_visible_child_name("packages")
        root.append(self.mode_stack)
        self.set_child(root)
        self.package_tab.set_active(True)

    def open_program_category(self, category_id):
        self.program_tab.set_active(True)
        if self.mode != "programs":
            self._on_mode_toggled(self.program_tab)
        self.program_manager.refresh()
        selected = self.program_manager.select_category(category_id)
        if not selected and category_id != "all":
            selected = self.program_manager.select_category("all")
        return bool(selected)

    def open_package_installer(self):
        self.package_tab.set_active(True)
        if self.mode != "packages":
            self._on_mode_toggled(self.package_tab)

    def _reload_current_view(self):
        if self.mode == "programs":
            self.program_manager.refresh()
        else:
            self.reload(True)

    def _on_mode_toggled(self, button):
        if not button.get_active():
            return
        if button is self.program_tab:
            self.mode = "programs"
            self.mode_stack.set_visible_child_name("programs")
            for control in self.package_header_controls:
                control.set_visible(False)
            self.issues_button.set_visible(False)
            self.program_manager.refresh()
        else:
            self.mode = "packages"
            self.mode_stack.set_visible_child_name("packages")
            for control in self.package_header_controls:
                control.set_visible(True)
            self.issues_button.set_visible(bool(self.result and self.result.issues))

    def reload(self, refresh_sizes=False):
        if refresh_sizes:
            self.sizes.clear()
        self.result = load_all(self.data_dir)
        self.layout = self._load_layout_preferences()
        self.engine = SearchEngine(self.result)
        self.selected &= {record.id for record in self.result.records}
        self._rebuild_licenses()
        self._rebuild_sidebar()
        self.issues_button.set_visible(bool(self.result.issues))
        self.issues_button.set_label(f"Issues ({len(self.result.issues)})")
        self.refresh_content()

    def _rebuild_sidebar(self):
        previous = self.category
        categories = self._ordered_categories()
        clear(self.sidebar)
        self.rows = {}
        self.sidebar_title.set_text(f"My Packages ({len(categories)})")
        for category in categories:
            row = Gtk.ListBoxRow()
            row.set_child(make_label(display_name(category), ["sidebar-item"]))
            row.slug = category
            gesture = Gtk.GestureClick()
            gesture.set_button(3)
            gesture.connect("pressed", lambda _gesture, _n, x, y, current=row: self._show_category_menu(current, x, y))
            row.add_controller(gesture)
            self.sidebar.append(row)
            self.rows[category] = row
        self.pending_sub = UNSET
        target = previous if previous in self.rows else (categories[0] if categories else None)
        self.category = target
        self.sub = None
        if target:
            self.sidebar.select_row(self.rows[target])

    def _layout_path(self):
        return self.data_dir.resolve().parent / "builder_layout.jsonl"

    def _user_layout_path(self):
        import os
        configured = os.environ.get("XDG_CONFIG_HOME")
        config_home = Path(configured) if configured else Path.home() / ".config"
        return config_home / "softhub" / "package-layout.json"

    def _load_layout_preferences(self):
        defaults = {"version": 1, "categories": [], "subcategories": {}}
        path = self._layout_path()
        if path.exists():
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        loaded = json.loads(line)
                        if isinstance(loaded, dict):
                            defaults = loaded
                        break
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
        user_path = self._user_layout_path()
        if user_path.exists():
            try:
                user = json.loads(user_path.read_text(encoding="utf-8"))
                if isinstance(user, dict):
                    categories = user.get("categories")
                    if isinstance(categories, list):
                        defaults["categories"] = [
                            {
                                "name": item["name"],
                                "visible": item.get("visible") is not False,
                                "pin": item.get("pin") is True,
                                "order": item.get("order") if isinstance(item.get("order"), int) else index,
                                "raise": item.get("raise") if isinstance(item.get("raise"), int) else len(categories) - index,
                            }
                            for index, item in enumerate(categories)
                            if isinstance(item, dict) and isinstance(item.get("name"), str)
                        ]
                    packages = user.get("packages")
                    if isinstance(packages, dict):
                        defaults["packages"] = {
                            scope: list(dict.fromkeys(value for value in values if isinstance(value, str)))
                            for scope, values in packages.items()
                            if isinstance(scope, str) and isinstance(values, list)
                        }
                    pins = user.get("package_pins")
                    if isinstance(pins, list):
                        defaults["package_pins"] = list(dict.fromkeys(value for value in pins if isinstance(value, str)))
                    elif isinstance(pins, dict):
                        defaults["package_pins"] = list(dict.fromkeys(
                            value for values in pins.values() if isinstance(values, list)
                            for value in values if isinstance(value, str)
                        ))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
        defaults.setdefault("packages", {})
        defaults.setdefault("package_pins", {})
        return defaults

    def _ordered_categories(self):
        discovered = list(dict.fromkeys(self.result.categories))
        existing = {
            str(item.get("name")): item
            for item in self.layout.get("categories", [])
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        }
        for order, category in enumerate(discovered):
            existing.setdefault(category, {
                "name": category,
                "visible": True,
                "pin": False,
                "order": order,
                "raise": len(discovered) - order,
            })
        items = [existing[category] for category in discovered]
        items.sort(key=lambda item: (
            -int(bool(item.get("pin", False))),
            -int(item.get("raise", 0)) if isinstance(item.get("raise", 0), int) else 0,
            int(item.get("order", 10**6)) if isinstance(item.get("order", 10**6), int) else 10**6,
            str(item.get("name", "")),
        ))
        return [str(item["name"]) for item in items]

    def _save_layout_preferences(self):
        categories = self.layout.setdefault("categories", [])
        for order, item in enumerate(categories):
            item["order"] = order
            item["raise"] = len(categories) - order
            item["pin"] = bool(item.get("pin", False))
        path = self._user_layout_path()
        temporary = path.with_name(path.name + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary.write_text(json.dumps(self.layout, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
            import os
            os.chmod(temporary, 0o600)
            temporary.replace(path)
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            show_message(self, "Preferences", "SoftHub could not save the package layout settings.")

    def _on_category_selected(self, _listbox, row):
        if row is None:
            return
        self.category = row.slug
        if self.pending_sub is UNSET:
            self.sub = None
        else:
            self.sub = self.pending_sub
            self.pending_sub = UNSET
        self.refresh_content()

    def _show_category_menu(self, row, _x, _y):
        if row is None or not getattr(row, "slug", None):
            return
        self.sidebar.select_row(row)
        menu = Gtk.Popover()
        menu.set_parent(row)
        menu.set_autohide(True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        margins(box, 6, 6, 6, 6)
        category = row.slug
        item = next((entry for entry in self.layout.get("categories", []) if entry.get("name") == category), None)
        if item is None:
            item = {"name": category, "visible": True, "pin": False, "order": len(self.layout.get("categories", [])), "raise": 1}
            self.layout.setdefault("categories", []).append(item)

        def action(callback):
            callback(item)
            menu.popdown()

        raise_button = Gtk.Button(label="Raise")
        raise_button.connect("clicked", lambda *_args: action(lambda current: self._move_category(current, -1)))
        lower_button = Gtk.Button(label="Lower")
        lower_button.connect("clicked", lambda *_args: action(lambda current: self._move_category(current, 1)))
        pin_button = Gtk.Button(label="Unpin" if item.get("pin", False) else "Pin")
        pin_button.connect("clicked", lambda *_args: action(self._toggle_category_pin))
        box.append(raise_button)
        box.append(lower_button)
        box.append(pin_button)
        export_button = Gtk.Button(label="Export Category...")
        export_button.connect("clicked", lambda *_args: (menu.popdown(), self.export_category(category)))
        box.append(export_button)
        menu.set_child(box)
        menu.popup()

    def _move_category(self, item, amount):
        categories = self.layout.setdefault("categories", [])
        index = categories.index(item)
        target = index + amount
        if not 0 <= target < len(categories):
            return
        categories[index], categories[target] = categories[target], categories[index]
        self._save_layout_preferences()
        self._rebuild_sidebar()
        self.refresh_content()

    def _toggle_category_pin(self, item):
        item["pin"] = not bool(item.get("pin", False))
        self._save_layout_preferences()
        self._rebuild_sidebar()
        self.refresh_content()

    def _on_weight_changed(self, *_args):
        index = self.weight_dropdown.get_selected()
        self.weight = WEIGHT_CHOICES[index] if 0 <= index < len(WEIGHT_CHOICES) else None
        self.refresh_content()

    def _on_interface_toggled(self, check):
        value = next(v for v, widget in self.interface_checks.items() if widget is check)
        if check.get_active():
            self.interfaces.add(value)
        else:
            self.interfaces.discard(value)
        count = len(self.interfaces)
        self.interface_button.set_label("Interface" if not count else f"Interface ({count})")
        self.refresh_content()

    def _on_ram_changed(self, entry):
        text = entry.get_text().strip()
        if not text:
            self.ram_limit = None
            entry.remove_css_class("error")
        else:
            value = parse_mb(text)
            if value is None or value <= 0:
                self.ram_limit = None
                entry.add_css_class("error")
            else:
                self.ram_limit = value
                entry.remove_css_class("error")
        self.refresh_content()

    def _on_search_changed(self, entry):
        text = entry.get_text().strip()
        if text == self.query:
            return
        self.query = text
        self.refresh_content()

    def go_to(self, category, sub):
        if self.query:
            self.query = ""
            self.search.set_text("")
        row = self.rows.get(category)
        if row is None:
            return
        self.category = category
        self.sub = sub
        if self.sidebar.get_selected_row() is row:
            self.refresh_content()
        else:
            self.pending_sub = sub
            self.sidebar.select_row(row)

    def _apply_filters(self, records):
        records = filter_license(filter_weight(records, self.weight), self.licenses)
        records = filter_interface(records, self.interfaces)
        return filter_ram(records, self.ram_limit)

    def _rebuild_licenses(self):
        available = collect_licenses(self.result.records)
        self.licenses = normalize_license_selection(self.licenses) & set(available)
        clear(self.license_list)
        for name in available:
            check = Gtk.CheckButton(label=name)
            check.set_active(name in self.licenses)
            check.connect("toggled", lambda button, item=name: self._on_license_toggled(item, button.get_active()))
            self.license_list.append(check)
        self._update_license_label()

    def _update_license_label(self):
        count = len(self.licenses)
        self.license_button.set_label("License" if not count else f"License ({count})")

    def _on_license_toggled(self, name, active):
        if active:
            self.licenses.add(name)
        else:
            self.licenses.discard(name)
        self._update_license_label()
        self.refresh_content()

    def _clear_licenses(self):
        self.licenses = set()
        self._rebuild_licenses()
        self.refresh_content()

    def _on_recommends_changed(self, *_args):
        if self._suppress_recommend_callback:
            return
        selected = self.recommends_dropdown.get_selected()
        self.set_recommend_mode(("with", "without", "custom")[selected] if 0 <= selected < 3 else "with")

    def _on_install_order_changed(self, *_args):
        selected = self.order_dropdown.get_selected()
        modes = ("original", "parallel", "small_first", "large_first", "custom")
        self.install_order = modes[selected] if 0 <= selected < len(modes) else "original"

    def set_recommends(self, value):
        self.set_recommend_mode("with" if value else "without")

    def set_recommend_mode(self, mode):
        self.recommend_mode = mode if mode in ("with", "without", "custom") else "with"
        self.recommends = self.recommend_mode == "with"
        self._suppress_recommend_callback = True
        try:
            self.recommends_dropdown.set_selected({"with": 0, "without": 1, "custom": 2}[self.recommend_mode])
        finally:
            self._suppress_recommend_callback = False
        if self.recommend_mode == "custom" and self.selected:
            self._open_custom_dependencies([self.result.get(app_id) for app_id in sorted(self.selected) if self.result.get(app_id)])

    def _package_for_record(self, record):
        if record is None or self.pm is None:
            return ""
        version = self.versions.get(record.id, DEFAULT_VERSION)
        resolved = resolve(record.data, version, self.pm.name)
        for source in resolved.sources:
            if source.key == self.pm.name and source.package:
                return source.package
        return ""

    def _open_custom_dependencies(self, records, on_save=None):
        records = [record for record in records if record is not None]
        if not records or self.pm is None:
            if on_save:
                on_save()
            return

        def saved(values):
            self.custom_choices.update(values)
            if on_save:
                on_save()

        window = CustomDependenciesWindow(
            self,
            records,
            self._package_for_record,
            lambda package: query_dependencies(self.pm.name, package),
            self.custom_choices,
            saved,
        )
        window.present()

    def _open_custom_from_details(self, record):
        self.recommend_mode = "custom"
        self.recommends = False
        self._suppress_recommend_callback = True
        try:
            self.recommends_dropdown.set_selected(2)
        finally:
            self._suppress_recommend_callback = False
        self._open_custom_dependencies([record])

    def _is_available(self, record):
        return self.pm is not None and is_available(record.data, self.pm.name)

    def _unavailable_note(self):
        return f"Not available on {self.system.name}"

    def refresh_content(self):
        if self.query:
            self._show_search()
        else:
            self._show_category()
        self._update_footer()

    def _show_search(self):
        hits = self.engine.search(self.query)
        clear(self.chips)
        for category in hits.categories:
            button = Gtk.Button(label=f"Category: {display_name(category)}")
            button.connect("clicked", lambda _b, c=category: self.go_to(c, None))
            self.chips.append(button)
        for category, sub in hits.subcategories:
            button = Gtk.Button(label=f"{display_name(category)} / {display_name(sub)}")
            button.connect("clicked", lambda _b, c=category, s=sub: self.go_to(c, s))
            self.chips.append(button)
        records = self._apply_filters(hits.apps)
        self.notice.set_text("" if records or hits.categories or hits.subcategories else "No results.")
        self._fill_list(records)

    def _show_category(self):
        clear(self.chips)
        if not self.category:
            self.notice.set_text("No categories found. Add .jsonl files to the data folder.")
            self._fill_list([])
            return
        subs = self.result.subcategories(self.category)
        has_unassigned = bool(self.result.apps_without_subcategory(self.category))
        if subs:
            options = [("All", None)]
            options += [(display_name(s), s) for s in subs]
            if has_unassigned:
                options.append(("Other", ""))
            first = None
            for title, value in options:
                button = Gtk.ToggleButton(label=title)
                if first is None:
                    first = button
                else:
                    button.set_group(first)
                button.set_active(value == self.sub)
                button.connect("toggled", self._on_chip_toggled, value)
                self.chips.append(button)
        if self.sub is None:
            records = self.result.apps_in(self.category)
        elif self.sub == "":
            records = self.result.apps_without_subcategory(self.category)
        else:
            records = self.result.apps_in_subcategory(self.category, self.sub)
        records = self._apply_filters(records)
        if not records:
            self.notice.set_text("No applications in this selection.")
        elif not any(self._is_available(record) for record in records):
            self.notice.set_text(f"No applications available for {self.system.name}.")
        else:
            self.notice.set_text("")
        self._fill_list(records)

    def _on_chip_toggled(self, button, value):
        if not button.get_active():
            return
        self.sub = value
        self.refresh_content_list_only()

    def refresh_content_list_only(self):
        if self.query or not self.category:
            return
        if self.sub is None:
            records = self.result.apps_in(self.category)
        elif self.sub == "":
            records = self.result.apps_without_subcategory(self.category)
        else:
            records = self.result.apps_in_subcategory(self.category, self.sub)
        records = self._apply_filters(records)
        if not records:
            self.notice.set_text("No applications in this selection.")
        elif not any(self._is_available(record) for record in records):
            self.notice.set_text(f"No applications available for {self.system.name}.")
        else:
            self.notice.set_text("")
        self._fill_list(records)

    def _package_scope_key(self):
        if self.query:
            return None
        sub = "*" if self.sub is None else ("none" if self.sub == "" else self.sub)
        scope = {
            "category": self.category or "all",
            "subcategory": sub,
            "weight": self.weight,
            "interfaces": sorted(self.interfaces),
            "ram_limit": self.ram_limit,
            "licenses": sorted(self.licenses),
        }
        return json.dumps(scope, sort_keys=True, separators=(",", ":"))

    @staticmethod
    def _is_default_catalog_item(record):
        identity = f"{record.id} {record.name}".casefold().replace("_", " ").replace("-", " ")
        phrases = ("about xfce", "xfce about", "about gnome", "gnome tour", "welcome tour", "desktop tour", "welcome app")
        name = record.name.casefold().strip()
        return (
            name.startswith("about ")
            or name in {"help", "help viewer", "welcome", "welcome screen"}
            or name.endswith(" tour")
            or any(phrase in identity for phrase in phrases)
        )

    def _ordered_package_records(self, records):
        records = list(records)
        scope = self._package_scope_key()
        package_orders = self.layout.setdefault("packages", {})
        saved_order = package_orders.get(scope, []) if scope else []
        pinned_values = self.layout.setdefault("package_pins", [])
        if isinstance(pinned_values, dict):
            pinned_values = list(dict.fromkeys(app_id for values in pinned_values.values() if isinstance(values, list) for app_id in values if isinstance(app_id, str)))
            self.layout["package_pins"] = pinned_values
        pins = set(pinned_values)
        fallback = sorted(records, key=lambda record: (self._is_default_catalog_item(record), record.name.casefold()))
        positions = {app_id: index for index, app_id in enumerate(saved_order)}
        original = {record.id: index for index, record in enumerate(fallback)}
        fallback.sort(key=lambda record: (
            record.id not in pins,
            positions.get(record.id, len(positions) + original.get(record.id, 0)),
        ))
        return fallback

    def _fill_list(self, records):
        self.current_display_records = self._ordered_package_records(records)
        self.app_list.populate(
            self.current_display_records,
            self.selected,
            self._is_available,
            self._unavailable_note(),
            self._on_toggle,
            self.open_details,
            self._show_package_menu,
        )

    def _save_package_order(self, records):
        scope = self._package_scope_key()
        if scope is None:
            return
        self.layout.setdefault("packages", {})[scope] = [record.id for record in records]
        self._save_layout_preferences()

    def _move_package(self, record, amount):
        records = list(self.current_display_records)
        index = next((i for i, item in enumerate(records) if item.id == record.id), -1)
        target = index + amount
        if index < 0 or not 0 <= target < len(records):
            return
        records[index], records[target] = records[target], records[index]
        self._save_package_order(records)
        self.refresh_content()

    def _toggle_package_pin(self, record):
        scope = self._package_scope_key()
        if scope is None:
            return
        pins = self.layout.setdefault("package_pins", [])
        if isinstance(pins, dict):
            pins = list(dict.fromkeys(app_id for values in pins.values() if isinstance(values, list) for app_id in values if isinstance(app_id, str)))
            self.layout["package_pins"] = pins
        if record.id in pins:
            pins.remove(record.id)
        else:
            pins.append(record.id)
        self._save_layout_preferences()
        self.refresh_content()

    def _change_package_order(self, record):
        records = list(self.current_display_records)
        current = next((i for i, item in enumerate(records) if item.id == record.id), -1)
        if current < 0 or not records:
            return

        def apply(position):
            moved = records.pop(current)
            records.insert(position, moved)
            self._save_package_order(records)
            self.refresh_content()

        ask_order_position(
            self,
            "Change Package Order",
            f"Choose the position for {record.name} in this list.",
            current + 1,
            len(records),
            apply,
        )

    def _show_package_menu(self, record, row, _x, _y):
        scope = self._package_scope_key()
        menu = Gtk.Popover()
        menu.set_parent(row)
        menu.set_autohide(True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        margins(box, 6, 6, 6, 6)
        pins = self.layout.setdefault("package_pins", [])
        if isinstance(pins, dict):
            pins = list(dict.fromkeys(app_id for values in pins.values() if isinstance(values, list) for app_id in values if isinstance(app_id, str)))
            self.layout["package_pins"] = pins

        def add_action(label, callback):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda *_args: (menu.popdown(), callback()))
            box.append(button)

        if scope is not None:
            add_action("Unpin Package" if record.id in pins else "Pin Package", lambda: self._toggle_package_pin(record))
            add_action("Move Up", lambda: self._move_package(record, -1))
            add_action("Move Down", lambda: self._move_package(record, 1))
            add_action("Change Order...", lambda: self._change_package_order(record))
        add_action("Export Package...", lambda: self.export_package(record))
        if self.selected:
            add_action("Export Selected Packages...", self.export_selected_packages)
        menu.set_child(box)
        menu.popup()

    def _on_toggle(self, app_id, active):
        if active:
            self.selected.add(app_id)
        else:
            self.selected.discard(app_id)
        self._update_footer()

    def _update_footer(self):
        count = len(self.selected)
        self.count_label.set_text(f"{count} selected")
        self.install_button.set_sensitive(count > 0 and self.pm is not None)
        if hasattr(self, "export_selected_button"):
            self.export_selected_button.set_sensitive(count > 0)

    def show_issues(self):
        window = Gtk.Window()
        window.set_title("Data issues")
        window.set_transient_for(self)
        window.set_modal(True)
        window.set_default_size(760, 420)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_monospace(True)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text("\n".join(str(issue) for issue in self.result.issues))
        scroller = Gtk.ScrolledWindow()
        scroller.set_child(view)
        window.set_child(scroller)
        window.present()

    def open_details(self, record):
        context = DetailsContext(
            distro_name=self.system.name,
            manager=self.pm,
            size_service=self.sizes,
            get_version=lambda app_id: self.versions.get(app_id, DEFAULT_VERSION),
            set_version=lambda app_id, version: self.versions.__setitem__(app_id, version),
            get_recommends=lambda: self.recommends,
            set_recommends=self.set_recommends,
            get_recommend_mode=lambda: self.recommend_mode,
            open_custom=self._open_custom_from_details,
            image_path=lambda item: resolve_image(self.assets_dir, item.data.get("image")),
            distro_id=self.system.distro_id,
        )
        DetailsWindow(self, record, context).present()

    def export_package(self, record):
        ExportDialog(self, [record], f"{record.name} - SoftHub Export", manager=self.system.manager, size_service=self.sizes, recommends=self.recommends).present()

    def export_selected_packages(self):
        records = [self.result.get(app_id) for app_id in self.selected] if self.result else []
        records = [record for record in records if record is not None]
        if not records:
            show_message(self, "Export Packages", "Select one or more packages first.")
            return
        ExportDialog(self, records, "Selected Packages - SoftHub Export", manager=self.system.manager, size_service=self.sizes, recommends=self.recommends).present()

    def export_category(self, category):
        if not self.result:
            return
        records = self.result.apps_in(category)
        if not records:
            show_message(self, "Export Category", "This category does not contain any packages.")
            return
        ExportDialog(self, records, f"{display_name(category)} - SoftHub Export", manager=self.system.manager, size_service=self.sizes, recommends=self.recommends).present()

    def export_multiple_categories(self):
        if not self.result or not self.result.categories:
            show_message(self, "Export Categories", "No package categories are available.")
            return
        window = Gtk.Window()
        window.set_title("Choose Categories to Export")
        window.set_transient_for(self)
        window.set_modal(True)
        window.set_default_size(420, 520)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(root, 16, 16, 16, 16)
        root.append(make_label("Choose one or more categories", ["details-title"]))
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        checks = {}
        for category in self.result.categories:
            check = Gtk.CheckButton(label=display_name(category))
            check.set_active(False)
            checks[category] = check
            listing.append(check)
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_child(listing)
        root.append(scroller)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_args: window.close())
        export = Gtk.Button(label="Choose Export Fields")
        export.add_css_class("suggested-action")

        def submit(_button):
            categories = [category for category, check in checks.items() if check.get_active()]
            if not categories:
                show_message(window, "Export Categories", "Select at least one category.")
                return
            records = [record for category in categories for record in self.result.apps_in(category)]
            window.close()
            names = ", ".join(display_name(category) for category in categories)
            ExportDialog(self, records, f"{names} - SoftHub Export", manager=self.system.manager, size_service=self.sizes, recommends=self.recommends).present()

        export.connect("clicked", submit)
        actions.append(cancel)
        actions.append(export)
        root.append(actions)
        window.set_child(root)
        window.present()

    def install_selected(self):
        if not self.selected or self.pm is None:
            return
        queue = []
        for app_id in sorted(self.selected):
            record = self.result.get(app_id)
            if record is None:
                continue
            version = self.versions.get(app_id, DEFAULT_VERSION)
            resolved = resolve(record.data, version, self.pm.name)
            if resolved.sources:
                queue.append((record, resolved.name, resolved.sources))
        if not queue:
            show_message(self, "Install", "None of the selected applications can be installed on this system.")
            return
        problems = installer_manager.check_data_permissions(self.data_dir)
        if problems:
            show_message(
                self,
                "Installation blocked",
                "The catalog folder is not safe to run commands from:\n" + "\n".join(problems),
            )
            return
        if self.recommend_mode == "custom":
            self._open_custom_dependencies(
                [record for record, _version, _sources in queue],
                on_save=lambda: self._choose_sources(queue, 0, []),
            )
            return
        self._choose_sources(queue, 0, [])

    def _choose_sources(self, queue, index, tasks):
        if index >= len(queue):
            if tasks:
                self._run_tasks(tasks)
            return
        record, version, sources = queue[index]

        def accept(source):
            if source is not None:
                extras = []
                if version != DEFAULT_VERSION:
                    extras.append(version)
                if self.recommend_mode == "without" and self.pm.name in ("apt", "dnf"):
                    extras.append("no recommends")
                elif self.recommend_mode == "custom":
                    extras.append("custom packages")
                label = f"{source.label} ({', '.join(extras)})" if extras else source.label
                if self.recommend_mode == "custom":
                    commands = installer_manager.apply_custom_packages(
                        source.commands,
                        self.pm.name,
                        self.custom_choices.get(record.id, []),
                    )
                else:
                    commands = apply_recommends(source.commands, self.pm.name, self.recommends)
                size = self.sizes.get(source, self.recommends)
                size_mb = size.download_mb if size.download_mb is not None else size.space_mb
                tasks.append(
                    InstallTask(
                        record.id,
                        record.name,
                        label,
                        commands,
                        size_mb,
                        size.depends_count,
                        size.recommends_count,
                        size.suggests_count,
                    )
                )
            self._choose_sources(queue, index + 1, tasks)

        if len(sources) == 1:
            accept(sources[0])
        else:
            ask_source(self, record.name, sources, accept)

    def _run_tasks(self, tasks):
        if self.install_order == "custom":
            ask_install_order(self, tasks, lambda mode, ids: self._run_ordered_tasks(tasks, mode, ids))
            return
        self._run_ordered_tasks(tasks, self.install_order, [task.app_id for task in tasks])

    def _run_ordered_tasks(self, tasks, mode, custom_ids):
        self._install_execution_mode = "parallel" if mode == "parallel" else "sequential"
        tasks = installer_manager.order_tasks(tasks, mode, custom_ids)
        self._last_tasks = list(tasks)
        names = "\n".join(f"  •  {task.name}" for task in tasks)
        mode_text = {
            "parallel": "parallel",
            "small_first": "smallest packages first",
            "large_first": "largest packages first",
            "custom": "your chosen order",
        }.get(mode, "selected order")
        plan_lines = []
        for task in tasks:
            counts = []
            if task.depends_count is not None:
                counts.append(f"{task.depends_count} Depends")
            if task.recommends_count is not None:
                counts.append(f"{task.recommends_count} Recommends")
            if task.suggests_count is not None:
                counts.append(f"{task.suggests_count} Suggests")
            if task.size_mb is not None:
                counts.append(f"{task.size_mb:g} MB download")
            if counts:
                plan_lines.append(f"  {task.name}: " + ", ".join(counts))
        plan = "\n\nPackage plan:\n" + "\n".join(plan_lines) if plan_lines else ""
        warning = ""
        if mode == "parallel":
            warning = (
                "\n\nWarning: package managers allow only one database operation at a time. "
                "APT, DNF, or Pacman may serialize parallel commands or report a lock error."
            )
        ask_confirm(
            self,
            "Confirm installation",
            f"Install these {len(tasks)} applications in {mode_text}?{warning}{plan}\n\n{names}",
            self._on_install_confirmed,
        )

    def _on_install_confirmed(self, confirmed):
        if confirmed:
            self._ask_password(self._last_tasks, 1)

    def _ask_password(self, tasks, attempt):
        def got_password(password):
            if password is None:
                return  # user cancelled the password dialog: nothing runs
            session = installer_manager.SudoSession(lambda: password)
            if not session.authenticate():
                if attempt < MAX_PASSWORD_ATTEMPTS:
                    self._ask_password(tasks, attempt + 1)
                else:
                    show_message(
                        self,
                        "Install",
                        "Authentication failed. Installation cancelled.",
                    )
                return
            self._begin_install(tasks, session)

        ask_password(self, f"Password required (attempt {attempt} of {MAX_PASSWORD_ATTEMPTS})", got_password)

    def _begin_install(self, tasks, session):
        progress = ProgressWindow(self, "Installing", on_cancel=installer_manager.cancel_current)
        progress.present()
        progress.begin(f"Installing {len(tasks)} application(s)")
        self.install_button.set_sensitive(False)  # no second install at the same time

        def worker():
            download = {"active": False, "mb": 0.0}

            def begin(task):
                number = next(index for index, item in enumerate(tasks, 1) if item is task)
                download["active"] = False
                download["mb"] = 0.0
                call_later(progress.set_hint, "")
                call_later(progress.begin, f"Installing {task.name} ({number}/{len(tasks)})")
                call_later(progress.begin_download, task.size_mb)
                call_later(progress.append, f"=== {task.name} - {task.label} ===\n")

            def finished(result):
                call_later(progress.append, f"--- {result.message}\n")

            batch_kwargs = {"wrap": session.privileged_argv}
            if self._install_execution_mode == "parallel":
                batch_kwargs["mode"] = "parallel"

            def output(line):
                stripped = line.strip()
                if stripped.startswith("Installing:") or stripped.startswith("The following NEW packages"):
                    download["active"] = True
                if download["active"]:
                    parsed = installer_manager.parse_download_line(line)
                    if parsed is not None:
                        amount, package = parsed
                        download["mb"] += amount
                        call_later(progress.update_download, download["mb"], package)
                call_later(progress.append, line)

            results = installer_manager.run_batch(
                tasks,
                output,
                begin,
                finished,
                **batch_kwargs,
            )
            call_later(self._on_install_finished, progress, results, session)

        threading.Thread(target=worker, daemon=True).start()

    def _on_install_finished(self, progress, results, session):
        session.close()
        lines = []
        for result in results:
            mark = "OK" if result.success else "FAILED"
            lines.append(f"{mark}: {result.name} - {result.message}")
            if result.success:
                self.selected.discard(result.app_id)
        if any(result.success for result in results):
            self.sizes.forget_installed()
        failed = sum(1 for result in results if not result.success)
        progress.finish("Finished" if not failed else f"Finished with {failed} failure(s)", lines)
        self.refresh_content()
