import shlex
import shutil
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk

from core.desktop_applications import discover_applications, load_favorites, recommended_applications_for_file, save_favorites
from core.program_preferences import load_program_preferences, remove_legacy_section_launchers, save_program_preferences
from shortcuts import backend_name, create_shortcut, detect_backend, display_accelerator, load_registry, remove_shortcut
from shortcuts.manager import command_requires_authentication
from shortcuts.backends import kde
from ui.dialogs import ask_order_position, show_message
from ui.helpers import clear, make_label, margins


class ProgramManagerView(Gtk.Box):
    def __init__(self, parent_window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.parent_window = parent_window
        self.apps = []
        self.favorites = load_favorites()
        self.current_category = "all"
        self.query = ""
        self.category_rows = {}
        self.preferences = load_program_preferences()
        remove_legacy_section_launchers()
        self.shortcuts = load_registry()
        self._building_sidebar = False
        self._build_ui()

    def _build_ui(self):
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        margins(toolbar, 12, 4, 14, 14)
        self.search = Gtk.SearchEntry()
        self.search.set_hexpand(True)
        self.search.set_placeholder_text("Search installed applications")
        self.search.connect("search-changed", self._on_search_changed)
        toolbar.append(self.search)
        self.count_label = make_label("Applications", ["dim"])
        toolbar.append(self.count_label)
        shortcuts_button = Gtk.Button(label="Keyboard Shortcuts")
        shortcuts_button.connect("clicked", lambda *_args: self._manage_shortcuts())
        toolbar.append(shortcuts_button)
        self.append(toolbar)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        body.set_vexpand(True)

        sidebar_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar_panel.set_size_request(210, -1)
        sidebar_tools = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        margins(sidebar_tools, 8, 8, 8, 8)
        sidebar_tools.append(make_label("Categories", ["dim"]))
        create_category = Gtk.Button(icon_name="list-add-symbolic")
        create_category.add_css_class("flat")
        create_category.set_tooltip_text("Create Category")
        create_category.connect("clicked", lambda _button: self._prompt_category_name("Create Category", "", self._create_category))
        sidebar_tools.append(create_category)
        manage_categories = Gtk.Button(icon_name="view-list-symbolic")
        manage_categories.add_css_class("flat")
        manage_categories.set_tooltip_text("Manage Hidden Categories")
        manage_categories.connect("clicked", lambda _button: self._manage_categories())
        sidebar_tools.append(manage_categories)
        sidebar_panel.append(sidebar_tools)

        sidebar_scroller = Gtk.ScrolledWindow()
        sidebar_scroller.set_vexpand(True)
        sidebar_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sidebar = Gtk.ListBox()
        self.sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar.add_css_class("program-sidebar")
        self.sidebar.connect("row-selected", self._on_category_selected)
        sidebar_scroller.set_child(self.sidebar)
        sidebar_panel.append(sidebar_scroller)
        body.append(sidebar_panel)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_hexpand(True)
        margins(content, 12, 12, 14, 14)
        self.heading = make_label("All Applications", ["program-heading"])
        content.append(self.heading)
        self.description = make_label(
            "Open an application, add it to Favorites, or view its information.",
            ["dim"],
            wrap=True,
        )
        content.append(self.description)
        self.empty_label = make_label("No applications found.", ["dim"])
        self.empty_label.set_margin_top(24)
        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_max_children_per_line(6)
        self.flow.set_min_children_per_line(2)
        self.flow.set_homogeneous(True)
        self.flow.set_row_spacing(10)
        self.flow.set_column_spacing(10)
        self.flow.set_activate_on_single_click(False)
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(self.flow)
        content.append(self.empty_label)
        content.append(scroller)
        body.append(content)
        self.append(body)

    def refresh(self):
        self.apps = discover_applications()
        available_ids = {app.app_id for app in self.apps}
        retained = [app_id for app_id in self.favorites if app_id in available_ids]
        if retained != self.favorites:
            self.favorites = retained
            save_favorites(self.favorites)
        available_ids = {app.app_id for app in self.apps}
        old_mapping = dict(self.preferences.get("app_categories", {}))
        self.preferences["app_categories"] = {
            app_id: category_id for app_id, category_id in old_mapping.items()
            if app_id in available_ids and any(item["id"] == category_id for item in self.preferences.get("custom_categories", []))
        }
        old_pins = list(self.preferences.get("pinned_apps", []))
        self.preferences["pinned_apps"] = [app_id for app_id in old_pins if app_id in available_ids]
        old_orders = self.preferences.get("app_orders", {})
        self.preferences["app_orders"] = {
            scope: [app_id for app_id in order if app_id in available_ids]
            for scope, order in old_orders.items()
            if isinstance(scope, str) and isinstance(order, list)
        }
        if self.preferences["app_categories"] != old_mapping or self.preferences["pinned_apps"] != old_pins or self.preferences["app_orders"] != old_orders:
            self._save_preferences()
        self._rebuild_sidebar()
        self._render_apps()

    def _save_preferences(self):
        if not save_program_preferences(self.preferences):
            show_message(self.parent_window, "Preferences", "SoftHub could not save your category settings.")
            return False
        return True

    def _category_specs(self):
        hidden = set(self.preferences.get("hidden_categories", []))
        system = {app.category for app in self.apps}
        specs = [
            {"id": category.casefold(), "name": category, "custom": False}
            for category in system
            if category.casefold() not in hidden
        ]
        specs.extend({"id": item["id"], "name": item["name"], "custom": True}
                     for item in self.preferences.get("custom_categories", []))
        order = self.preferences.setdefault("category_order", [])
        known = {item["id"] for item in specs}
        order[:] = [item for item in order if item in known]
        for item in specs:
            if item["id"] not in order:
                order.append(item["id"])
        pinned = set(self.preferences.get("pinned_categories", []))
        rank = {category_id: index for index, category_id in enumerate(order)}
        specs.sort(key=lambda item: (item["id"] not in pinned, rank.get(item["id"], 10**6), item["name"].casefold()))
        return specs

    def _rebuild_sidebar(self):
        self._building_sidebar = True
        clear(self.sidebar)
        self.category_rows = {}
        self._add_sidebar_row("All Applications", "all")
        self._add_sidebar_row("Favorites", "favorites", "starred-symbolic")
        for item in self._category_specs():
            icon = "folder-symbolic" if item["custom"] else None
            self._add_sidebar_row(item["name"], item["id"], icon)
        if self.current_category not in self.category_rows:
            self.current_category = "all"
        selected = self.category_rows[self.current_category]
        self.sidebar.select_row(selected)
        self._building_sidebar = False

    def _add_sidebar_row(self, title, key, icon_name=None):
        row = Gtk.ListBoxRow()
        row.category_key = key
        label_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        margins(label_box, 7, 7, 10, 10)
        if icon_name:
            icon = Gtk.Image.new_from_icon_name(icon_name)
            label_box.append(icon)
        label_box.append(make_label(title, ["program-sidebar-item"]))
        row.set_child(label_box)
        gesture = Gtk.GestureClick()
        gesture.set_button(3)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        gesture.connect("pressed", lambda _gesture, _count, x, y, current=row: self._show_category_menu(current, x, y))
        row.add_controller(gesture)
        self.sidebar.append(row)
        self.category_rows[key] = row

    def _on_category_selected(self, _listbox, row):
        if self._building_sidebar or row is None:
            return
        self.current_category = getattr(row, "category_key", "all")
        self._render_apps()

    def select_category(self, category_id):
        if category_id not in self.category_rows:
            return False
        self.sidebar.select_row(self.category_rows[category_id])
        self.current_category = category_id
        self._render_apps()
        return True

    def _on_search_changed(self, entry):
        self.query = entry.get_text().strip().casefold()
        self._render_apps()

    def _visible_apps(self):
        if self.current_category == "favorites":
            favorite_order = {app_id: index for index, app_id in enumerate(self.favorites)}
            apps = [app for app in self.apps if app.app_id in favorite_order]
            apps.sort(key=lambda app: favorite_order[app.app_id])
        elif self.current_category == "all":
            apps = list(self.apps)
        elif self.current_category.startswith("custom:"):
            apps = [app for app in self.apps if self.preferences.get("app_categories", {}).get(app.app_id) == self.current_category]
        else:
            category = next((item["name"] for item in self._category_specs() if item["id"] == self.current_category), "")
            apps = [app for app in self.apps if app.category == category and app.app_id not in self.preferences.get("app_categories", {})]
        if self.query:
            apps = [
                app for app in apps
                if self.query in app.name.casefold()
                or self.query in app.description.casefold()
                or self.query in app.executable.casefold()
                or self.query in app.category.casefold()
            ]
        scoped_orders = self.preferences.get("app_orders", {})
        saved_order = scoped_orders.get(self.current_category, self.preferences.get("app_order", []))
        order = {app_id: index for index, app_id in enumerate(saved_order)}
        original_order = {app.app_id: index for index, app in enumerate(apps)}
        pinned = set(self.preferences.get("pinned_apps", []))
        if self.current_category == "favorites" and not saved_order:
            apps.sort(key=lambda app: (app.app_id not in pinned, original_order[app.app_id]))
        else:
            apps.sort(key=lambda app: (
                app.app_id not in pinned,
                order.get(app.app_id, 10**9),
                self._is_default_application(app),
                app.name.casefold(),
            ))
        return apps

    @staticmethod
    def _is_default_application(app):
        name = app.name.casefold().strip()
        return (
            name.startswith("about ")
            or name in {"help", "help viewer", "welcome", "welcome screen"}
            or name.endswith(" tour")
        )

    def _render_apps(self):
        clear(self.flow)
        apps = self._visible_apps()
        headings = {"all": "All Applications", "favorites": "Favorites"}
        custom = next((item["name"] for item in self.preferences.get("custom_categories", []) if item["id"] == self.current_category), None)
        system = next((item["name"] for item in self._category_specs() if item["id"] == self.current_category), None)
        heading = headings.get(self.current_category, custom or system or self.current_category)
        self.heading.set_text(heading)
        self.count_label.set_text("1 application" if len(apps) == 1 else f"{len(apps)} applications")
        if self.current_category == "favorites" and not apps and not self.query:
            self.empty_label.set_text("No Favorites yet. Use the star on an application to add it here.")
        elif self.query and not apps:
            self.empty_label.set_text("No applications match your search.")
        else:
            self.empty_label.set_text("No applications found.")
        self.empty_label.set_visible(not apps)
        for app in apps:
            self.flow.append(self._make_tile(app))

    def _make_tile(self, app):
        child = Gtk.FlowBoxChild()
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("program-card")

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        actions.set_halign(Gtk.Align.END)
        favorite = Gtk.Button(icon_name="starred-symbolic" if app.app_id in self.favorites else "non-starred-symbolic")
        favorite.add_css_class("flat")
        favorite.set_tooltip_text("Remove from Favorites" if app.app_id in self.favorites else "Add to Favorites")
        favorite.connect("clicked", lambda _button, current=app: self._toggle_favorite(current))
        info = Gtk.Button(icon_name="dialog-information-symbolic")
        info.add_css_class("flat")
        info.set_tooltip_text("Application information")
        info.connect("clicked", lambda _button, current=app: self._show_details(current))
        actions.append(favorite)
        actions.append(info)
        card.append(actions)

        open_button = Gtk.Button()
        open_button.add_css_class("program-open")
        open_button.set_hexpand(True)
        open_button.set_vexpand(True)
        open_button.connect("clicked", lambda _button, current=app: self._launch(current))
        app_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        app_box.set_halign(Gtk.Align.CENTER)
        app_box.set_valign(Gtk.Align.CENTER)
        if app.icon is not None:
            image = Gtk.Image.new_from_gicon(app.icon)
        else:
            image = Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
        image.set_pixel_size(48)
        app_box.append(image)
        name = make_label(app.name, ["program-name"], wrap=True)
        name.set_xalign(0.5)
        name.set_justify(Gtk.Justification.CENTER)
        app_box.append(name)
        open_button.set_child(app_box)
        card.append(open_button)
        card.set_size_request(150, 145)
        child.set_child(card)
        gesture = Gtk.GestureClick()
        gesture.set_button(3)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        gesture.connect("pressed", lambda _gesture, _count, x, y, current=app, tile=child: self._show_app_menu(current, tile, x, y))
        child.add_controller(gesture)
        return child

    def _prompt_category_name(self, title, initial, callback, editing_id=None):
        window = Gtk.Window()
        window.set_title(title)
        window.set_default_size(380, -1)
        window.set_resizable(False)
        window.set_modal(True)
        window.set_transient_for(self.parent_window)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        margins(root, 18, 18, 18, 18)
        entry = Gtk.Entry()
        entry.set_placeholder_text("Category name")
        entry.set_text(initial)
        entry.set_activates_default(True)
        root.append(entry)
        error = make_label("", ["dim"], wrap=True)
        root.append(error)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _button: window.close())
        apply_button = Gtk.Button(label="Save")
        apply_button.add_css_class("suggested-action")

        def submit(_button=None):
            name = entry.get_text().strip()
            if not name:
                error.set_text("Enter a category name.")
                return
            existing = {item["name"].casefold() for item in self.preferences.get("custom_categories", [])}
            existing.update(item.casefold() for item in {app.category for app in self.apps})
            existing.update({
                "all applications", "favorites", "accessories", "development", "education",
                "games", "graphics", "internet", "multimedia", "office", "science", "system", "other",
            })
            if name.casefold() in existing and not any(item["id"] == editing_id and item["name"].casefold() == name.casefold() for item in self.preferences.get("custom_categories", [])):
                error.set_text("A category with this name already exists.")
                return
            window.close()
            callback(name)

        apply_button.connect("clicked", submit)
        entry.connect("activate", submit)
        buttons.append(cancel)
        buttons.append(apply_button)
        root.append(buttons)
        window.set_child(root)
        entry.grab_focus()
        window.present()

    def _create_category(self, name):
        import uuid
        category_id = "custom:" + uuid.uuid4().hex
        self.preferences.setdefault("custom_categories", []).append({"id": category_id, "name": name})
        self.preferences.setdefault("category_order", []).append(category_id)
        if self._save_preferences():
            self.current_category = category_id
            self._rebuild_sidebar()
            self._render_apps()

    def _rename_category(self, category_id, name):
        item = next((item for item in self.preferences.get("custom_categories", []) if item["id"] == category_id), None)
        if item is None:
            return
        item["name"] = name
        if self._save_preferences():
            self._rebuild_sidebar()
            self._render_apps()

    def _delete_category(self, category_id):
        self.preferences["custom_categories"] = [item for item in self.preferences.get("custom_categories", []) if item["id"] != category_id]
        self.preferences["app_categories"] = {app_id: value for app_id, value in self.preferences.get("app_categories", {}).items() if value != category_id}
        self.preferences["category_order"] = [value for value in self.preferences.get("category_order", []) if value != category_id]
        self.preferences["pinned_categories"] = [value for value in self.preferences.get("pinned_categories", []) if value != category_id]
        if self.current_category == category_id:
            self.current_category = "all"
        if self._save_preferences():
            self._rebuild_sidebar()
            self._render_apps()

    def _hide_system_category(self, category_id):
        hidden = set(self.preferences.get("hidden_categories", []))
        hidden.add(category_id)
        self.preferences["hidden_categories"] = sorted(hidden)
        self.preferences["pinned_categories"] = [value for value in self.preferences.get("pinned_categories", []) if value != category_id]
        if self.current_category == category_id:
            self.current_category = "all"
        if self._save_preferences():
            self._rebuild_sidebar()
            self._render_apps()

    def _move_category(self, category_id, delta):
        order = self.preferences.setdefault("category_order", [])
        if category_id not in order:
            order.append(category_id)
        index = order.index(category_id)
        target = index + delta
        if 0 <= target < len(order):
            order[index], order[target] = order[target], order[index]
            if self._save_preferences():
                self._rebuild_sidebar()
                self._render_apps()

    def _toggle_category_pin(self, category_id):
        pinned = self.preferences.setdefault("pinned_categories", [])
        if category_id in pinned:
            pinned.remove(category_id)
        else:
            pinned.append(category_id)
        if self._save_preferences():
            self._rebuild_sidebar()
            self._render_apps()

    def _manage_categories(self):
        hidden = list(self.preferences.get("hidden_categories", []))
        window = Gtk.Window()
        window.set_title("Manage Categories")
        window.set_default_size(420, 360)
        window.set_modal(True)
        window.set_transient_for(self.parent_window)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(root, 16, 16, 16, 16)
        root.append(make_label("Hidden system categories", ["details-title"]))
        root.append(make_label("Restore a category to show it in the sidebar again.", ["dim"], wrap=True))
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        listing.set_vexpand(True)
        for category_id in hidden:
            category_name = next((app.category for app in self.apps if app.category.casefold() == category_id), category_id.title())
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.append(make_label(category_name, ["program-sidebar-item"]))
            restore = Gtk.Button(label="Restore")
            restore.set_halign(Gtk.Align.END)
            restore.connect("clicked", lambda _button, value=category_id: self._restore_category(value, window))
            row.append(restore)
            listing.append(row)
        if not hidden:
            listing.append(make_label("No hidden categories.", ["dim"]))
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_child(listing)
        root.append(scroller)
        close = Gtk.Button(label="Close")
        close.set_halign(Gtk.Align.END)
        close.connect("clicked", lambda _button: window.close())
        root.append(close)
        window.set_child(root)
        window.present()

    def _restore_category(self, category_id, window):
        self.preferences["hidden_categories"] = [value for value in self.preferences.get("hidden_categories", []) if value != category_id]
        if self._save_preferences():
            self._rebuild_sidebar()
            self._render_apps()
            window.close()
            self._manage_categories()

    def _show_category_menu(self, row, _x, _y):
        self.sidebar.select_row(row)
        category_id = row.category_key
        custom = next((item for item in self.preferences.get("custom_categories", []) if item["id"] == category_id), None)
        menu = Gtk.Popover()
        menu.set_parent(row)
        menu.set_autohide(True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        margins(box, 6, 6, 6, 6)

        def add_action(label, callback):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda *_args: (menu.popdown(), callback()))
            box.append(button)

        if category_id not in ("all", "favorites"):
            pinned = category_id in self.preferences.get("pinned_categories", [])
            add_action("Unpin Category" if pinned else "Pin Category", lambda: self._toggle_category_pin(category_id))
            add_action("Raise", lambda: self._move_category(category_id, -1))
            add_action("Lower", lambda: self._move_category(category_id, 1))
            if custom:
                add_action("Rename Category", lambda: self._prompt_category_name("Rename Category", custom["name"], lambda name: self._rename_category(category_id, name), category_id))
                add_action("Delete Category", lambda: self._delete_category(category_id))
            else:
                add_action("Hide Category", lambda: self._hide_system_category(category_id))
        menu.set_child(box)
        menu.popup()

    def _section_name(self, category_id):
        if category_id == "all":
            return "All Applications"
        if category_id == "favorites":
            return "Favorites"
        custom = next((item for item in self.preferences.get("custom_categories", []) if item["id"] == category_id), None)
        if custom:
            return custom["name"]
        system = next((item["name"] for item in self._category_specs() if item["id"] == category_id), None)
        return system or category_id.replace("_", " ").title()

    def _show_app_menu(self, app, widget, _x, _y):
        menu = Gtk.Popover()
        menu.set_parent(widget)
        menu.set_autohide(True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        margins(box, 6, 6, 6, 6)
        current = self.preferences.get("app_categories", {}).get(app.app_id)
        for category in self.preferences.get("custom_categories", []):
            if category["id"] == current:
                continue
            button = Gtk.Button(label=f"Move to {category['name']}")
            button.connect("clicked", lambda _button, target=category["id"]: (menu.popdown(), self._assign_app_category(app, target)))
            box.append(button)
        if current:
            remove = Gtk.Button(label="Remove from Custom Category")
            remove.connect("clicked", lambda _button: (menu.popdown(), self._assign_app_category(app, None)))
            box.append(remove)
        pinned = app.app_id in self.preferences.get("pinned_apps", [])

        def add_action(label, callback):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda *_args: (menu.popdown(), callback()))
            box.append(button)

        add_action("Unpin Application" if pinned else "Pin Application", lambda: self._toggle_app_pin(app))
        add_action("Move Up", lambda: self._move_app(app, -1))
        add_action("Move Down", lambda: self._move_app(app, 1))
        add_action("Change Order...", lambda: self._change_app_order(app))
        shortcut = next((item for item in self.shortcuts if item.get("app_id") == app.app_id), None)
        add_action("Edit Keyboard Shortcut..." if shortcut else "Set Keyboard Shortcut...", lambda: self._prompt_keyboard_shortcut(app, shortcut))
        if shortcut:
            add_action("Remove Keyboard Shortcut", lambda: self._remove_keyboard_shortcut(shortcut))
        create = Gtk.Button(label="Create Category")
        create.connect("clicked", lambda _button: (menu.popdown(), self._prompt_category_name("Create Category", "", lambda name: self._create_category_for_app(name, app))))
        box.append(create)
        menu.set_child(box)
        menu.popup()

    def _text_view(self, initial="", height=116):
        view = Gtk.TextView()
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_monospace(True)
        view.get_buffer().set_text(initial)
        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(height)
        scroller.set_child(view)
        return view, scroller

    @staticmethod
    def _text_view_value(view):
        buffer = view.get_buffer()
        start, end = buffer.get_bounds()
        return buffer.get_text(start, end, True).strip()

    def _prompt_keyboard_shortcut(self, app, existing=None):
        if existing is None:
            self._prompt_new_shortcut(initial_app=app)
            return
        backend = detect_backend()
        if not backend:
            show_message(self.parent_window, "Keyboard Shortcuts", "SoftHub could not detect a supported desktop shortcut system.")
            return
        window = Gtk.Window()
        window.set_title("Edit Keyboard Shortcut")
        window.set_transient_for(self.parent_window)
        window.set_modal(True)
        window.set_default_size(500, -1)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(root, 18, 18, 18, 18)
        root.append(make_label("Edit keyboard shortcut", ["details-title"]))
        root.append(make_label(f"Desktop system: {backend_name(backend)}", ["dim"]))
        target_types = ["Application", "File", "Folder", "Program", "Command"]
        target_dropdown = Gtk.DropDown.new_from_strings(target_types)
        stored_type = existing.get("type", "application")
        type_names = ["application", "file", "folder", "program", "command"]
        target_dropdown.set_selected(type_names.index(stored_type) if stored_type in type_names else 0)
        root.append(make_label("Target", ["dim"]))
        root.append(target_dropdown)

        target_entry = Gtk.Entry()
        target_entry.set_hexpand(True)
        target_entry.set_text(existing.get("target", app.app_id) if stored_type != "application" else app.app_id)
        root.append(target_entry)

        command_view, command_scroller = self._text_view(existing.get("target", "") if stored_type == "command" else "")
        command_scroller.set_visible(stored_type == "command")
        root.append(command_scroller)

        open_with = Gtk.Entry()
        open_with.set_placeholder_text("Optional .desktop file or application executable")
        open_with.set_text(existing.get("open_with", ""))
        root.append(open_with)

        mode_dropdown = Gtk.DropDown.new_from_strings(["Run in background", "Launch terminal and run"])
        mode_dropdown.set_selected(1 if existing.get("mode") == "terminal" else 0)
        mode_note = make_label("Authentication command detected. This shortcut will run in a terminal.", ["dim"], wrap=True)
        root.append(mode_dropdown)
        root.append(mode_note)

        root.append(make_label("Shortcut key", ["dim"]))
        accelerator = Gtk.Entry()
        accelerator.set_placeholder_text("Ctrl+Alt+F")
        accelerator.set_text(existing.get("accelerator", ""))
        root.append(accelerator)
        error = make_label("", ["dim"], wrap=True)
        root.append(error)

        def update_fields(*_args):
            index = int(target_dropdown.get_selected())
            command_mode = index == 4
            target_entry.set_visible(not command_mode)
            command_scroller.set_visible(command_mode)
            open_with.set_visible(index in (1, 2, 3))
            mode = self._text_view_value(command_view) if command_mode else ""
            privileged = command_requires_authentication(mode) if mode else False
            mode_dropdown.set_visible(command_mode and not privileged)
            mode_note.set_visible(command_mode and privileged)

        target_dropdown.connect("notify::selected", update_fields)
        command_view.get_buffer().connect("changed", update_fields)
        update_fields()

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_args: window.close())
        save = Gtk.Button(label="Save Shortcut")
        save.add_css_class("suggested-action")

        def submit(_button=None):
            removed_existing = False
            try:
                index = int(target_dropdown.get_selected())
                target_type = type_names[index]
                command_mode = target_type == "command"
                target = self._text_view_value(command_view) if command_mode else target_entry.get_text().strip()
                if target_type == "application":
                    target = app
                elif not target:
                    raise ValueError("Choose a file, folder, program, or enter a command.")
                if existing:
                    self.shortcuts = remove_shortcut(existing, self.shortcuts)
                    removed_existing = True
                selected_mode = "terminal" if command_mode and (command_requires_authentication(target) or int(mode_dropdown.get_selected()) == 1) else "background"
                created = create_shortcut(
                    target_type,
                    target,
                    accelerator.get_text(),
                    name=app.name if target_type == "application" else str(target),
                    mode=selected_mode,
                    open_with=open_with.get_text().strip() or None,
                    registry=self.shortcuts,
                    backend=backend,
                )
                self.shortcuts.append(created)
            except (ValueError, RuntimeError, OSError, IndexError) as exc:
                if removed_existing:
                    try:
                        old_type = existing.get("type", "application")
                        old_target = app if old_type == "application" else existing.get("target", "")
                        restored = create_shortcut(
                            old_type,
                            old_target,
                            existing.get("accelerator", ""),
                            name=existing.get("app_name", app.name),
                            mode=existing.get("mode", "background"),
                            open_with=existing.get("open_with") or None,
                            registry=self.shortcuts,
                            backend=existing.get("backend") or backend,
                        )
                        self.shortcuts.append(restored)
                        error.set_text(f"{exc} The previous shortcut was restored.")
                    except Exception:
                        error.set_text(f"{exc} The previous shortcut could not be restored. Please check your desktop keyboard settings.")
                else:
                    error.set_text(str(exc))
                return
            window.close()
            self._manage_shortcuts()

        save.connect("clicked", submit)
        accelerator.connect("activate", submit)
        buttons.append(cancel)
        buttons.append(save)
        root.append(buttons)
        window.set_child(root)
        window.present()

    def _remove_keyboard_shortcut(self, item):
        try:
            self.shortcuts = remove_shortcut(item, self.shortcuts)
        except (RuntimeError, OSError) as exc:
            show_message(self.parent_window, "Remove Keyboard Shortcut", str(exc))
            return
        self._manage_shortcuts()

    def _prompt_new_shortcut(self, initial_app=None):
        backend = detect_backend()
        if not backend:
            show_message(self.parent_window, "Create Shortcut", "SoftHub could not detect a supported desktop shortcut system.")
            return
        window = Gtk.Window()
        window.set_title("Create Keyboard Shortcut")
        window.set_transient_for(self.parent_window)
        window.set_modal(True)
        window.set_default_size(560, -1)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(root, 18, 18, 18, 18)
        root.append(make_label("Create a keyboard shortcut", ["details-title"]))
        root.append(make_label(f"Desktop system: {backend_name(backend)}", ["dim"]))

        if initial_app is not None:
            accelerator = Gtk.Entry()
            accelerator.set_hexpand(True)
            accelerator.set_placeholder_text("Ctrl+Alt+U")
            root.append(make_label("Keyboard shortcut", ["dim"]))
            root.append(accelerator)
            root.append(make_label(f"This shortcut will launch {initial_app.name}.", ["dim"], wrap=True))
            error = make_label("", ["dim"], wrap=True)
            root.append(error)
            buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            buttons.set_halign(Gtk.Align.END)
            cancel = Gtk.Button(label="Cancel")
            cancel.connect("clicked", lambda *_args: window.close())
            create = Gtk.Button(label="Create Shortcut")
            create.add_css_class("suggested-action")

            def create_application_shortcut(_button=None):
                try:
                    item = create_shortcut(
                        "application",
                        initial_app,
                        accelerator.get_text(),
                        name=initial_app.name,
                        registry=self.shortcuts,
                        backend=backend,
                    )
                    self.shortcuts.append(item)
                except (ValueError, RuntimeError, OSError, IndexError) as exc:
                    error.set_text(str(exc))
                    return
                window.close()
                self._manage_shortcuts()

            create.connect("clicked", create_application_shortcut)
            accelerator.connect("activate", create_application_shortcut)
            buttons.append(cancel)
            buttons.append(create)
            root.append(buttons)
            window.set_child(root)
            window.present()
            return

        kind_options = ["Program", "Command"]
        kind_dropdown = Gtk.DropDown.new_from_strings(kind_options)
        root.append(make_label("Type", ["dim"]))
        root.append(kind_dropdown)

        target_entry = Gtk.Entry()
        target_entry.set_hexpand(True)
        target_entry.set_placeholder_text("Choose a file or folder with Browse…")
        if initial_app is not None:
            target_entry.set_text(initial_app.desktop_file or initial_app.app_id)
        target_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        target_row.append(target_entry)
        browse = Gtk.Button(label="Browse…")
        target_row.append(browse)
        root.append(target_row)

        opener_label = make_label("Recommended applications", ["dim"])
        root.append(opener_label)
        opener_dropdown = Gtk.DropDown.new_from_strings(["System default", "Use custom command…"])
        root.append(opener_dropdown)
        recommended_apps = []

        command_label = make_label("Command", ["dim"])
        root.append(command_label)
        command_view, command_scroller = self._text_view("", 132)
        root.append(command_scroller)
        mode_label = make_label("Command mode", ["dim"])
        root.append(mode_label)
        mode_dropdown = Gtk.DropDown.new_from_strings(["Run in background", "Launch terminal and run"])
        root.append(mode_dropdown)
        mode_note = make_label("Authentication command detected. This shortcut will run in a terminal so it can request your password.", ["dim"], wrap=True)
        root.append(mode_note)
        accelerator = Gtk.Entry()
        accelerator.set_placeholder_text("Ctrl+Alt+U")
        if initial_app is not None:
            accelerator.set_placeholder_text("Enter the shortcut for " + initial_app.name)
        root.append(make_label("Keyboard shortcut", ["dim"]))
        root.append(accelerator)
        hint = make_label("System default opens the selected item with its default application. Recommended applications are based on the file type. Use {file} in a custom command to refer to the selected item.", ["dim"], wrap=True)
        root.append(hint)
        error = make_label("", ["dim"], wrap=True)
        root.append(error)

        def update_mode_controls(*_args):
            selected_type = int(kind_dropdown.get_selected())
            if initial_app is not None:
                application_mode = selected_type == 0
                program_mode = selected_type == 1
                command_mode = selected_type == 2
            else:
                application_mode = False
                program_mode = selected_type == 0
                command_mode = selected_type == 1
            custom_program = program_mode and int(opener_dropdown.get_selected()) == len(recommended_apps) + 1
            needs_command = command_mode or custom_program
            privileged = bool(command_text := self._text_view_value(command_view)) and needs_command and command_requires_authentication(command_text)
            target_entry.set_visible(program_mode)
            browse.set_visible(program_mode)
            opener_label.set_visible(program_mode)
            opener_dropdown.set_visible(program_mode)
            command_label.set_visible(needs_command)
            command_scroller.set_visible(needs_command)
            mode_label.set_visible(needs_command and not privileged)
            mode_dropdown.set_visible(needs_command and not privileged)
            mode_note.set_visible(needs_command and privileged)
            if command_mode:
                hint.set_text("Enter one or more commands. Each line runs in order; execution stops if a command fails.")
            elif program_mode and not recommended_apps:
                hint.set_text("No recommended applications were found. Choose System default or enter a command using {file} for the selected item.")
            else:
                hint.set_text("System default opens the item with its associated application. Use {file} in a custom command for the selected path.")

        def refresh_recommended(path, select_default=True):
            nonlocal recommended_apps
            recommended_apps = recommended_applications_for_file(path) if path else []
            labels = ["System default"]
            labels.extend(f"{item.name} — {item.app_id}" for item in recommended_apps)
            labels.append("Use custom command…")
            opener_dropdown.set_model(Gtk.StringList.new(labels))
            if select_default:
                opener_dropdown.set_selected(0)
            update_mode_controls()

        def update_fields(*_args):
            update_mode_controls()

        def on_opener_changed(*_args):
            update_mode_controls()

        kind_dropdown.connect("notify::selected", update_fields)
        opener_dropdown.connect("notify::selected", on_opener_changed)
        command_view.get_buffer().connect("changed", update_mode_controls)

        def finish_browse(dialog, result, _data=None):
            try:
                selected = dialog.open_finish(result)
                target = selected.get_path() or selected.get_uri()
                target_entry.set_text(target)
                refresh_recommended(target)
            except Exception:
                return

        def open_browser(_button):
            dialog = Gtk.FileDialog.new()
            dialog.open(window, None, finish_browse, None)

        browse.connect("clicked", open_browser)

        if initial_app is not None:
            kind_dropdown.set_selected(0)
            target_entry.set_text("")
            recommended_apps = []
            opener_dropdown.set_model(Gtk.StringList.new(["System default", "Use custom command…"]))
            opener_dropdown.set_selected(0)
        update_fields()

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_args: window.close())
        create = Gtk.Button(label="Create Shortcut")
        create.add_css_class("suggested-action")

        def submit(_button=None):
            try:
                selected_type = int(kind_dropdown.get_selected())
                if initial_app is not None:
                    application_mode = selected_type == 0
                    program_mode = selected_type == 1
                    command_mode = selected_type == 2
                else:
                    application_mode = False
                    program_mode = selected_type == 0
                    command_mode = selected_type == 1
                target = target_entry.get_text().strip()
                open_with = None
                command_text = self._text_view_value(command_view)
                if application_mode:
                    target_type = "application"
                    target_value = initial_app
                    shortcut_name = initial_app.name
                elif command_mode:
                    if not command_text:
                        raise ValueError("Enter at least one command.")
                    target_type = "command"
                    target_value = command_text
                    shortcut_name = "Custom command"
                elif program_mode:
                    if not target:
                        raise ValueError("Choose a file or folder with Browse.")
                    selected = int(opener_dropdown.get_selected())
                    custom_index = len(recommended_apps) + 1
                    if selected == custom_index:
                        if not command_text:
                            raise ValueError("Enter a command to open the selected item.")
                        target_type = "command"
                        target_value = command_text.replace("{file}", shlex.quote(str(Path(target).expanduser())))
                        shortcut_name = Path(target).name or target
                    else:
                        target_type = "program"
                        target_value = target
                        if selected > 0:
                            chosen = recommended_apps[selected - 1]
                            open_with = chosen.desktop_file or None
                            if not open_with:
                                raise ValueError("The recommended application does not provide a launchable desktop file.")
                        shortcut_name = Path(target).name or target
                else:
                    raise ValueError("Choose a shortcut type.")
                privileged = target_type == "command" and command_requires_authentication(target_value)
                selected_mode = "terminal" if privileged or (target_type == "command" and int(mode_dropdown.get_selected()) == 1) else "background"
                item = create_shortcut(
                    target_type,
                    target_value,
                    accelerator.get_text(),
                    name=shortcut_name,
                    mode=selected_mode,
                    open_with=open_with,
                    registry=self.shortcuts,
                    backend=backend,
                )
                self.shortcuts.append(item)
            except (ValueError, RuntimeError, OSError, IndexError) as exc:
                error.set_text(str(exc))
                return
            window.close()
            self._manage_shortcuts()

        create.connect("clicked", submit)
        accelerator.connect("activate", submit)
        buttons.append(cancel)
        buttons.append(create)
        root.append(buttons)
        window.set_child(root)
        window.present()

    def _manage_shortcuts(self):
        self.shortcuts = load_registry()
        window = Gtk.Window()
        window.set_title("Keyboard Shortcuts")
        window.set_transient_for(self.parent_window)
        window.set_modal(True)
        window.set_default_size(560, 460)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(root, 16, 16, 16, 16)
        heading = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        heading.append(make_label("Keyboard shortcuts", ["details-title"]))
        new_button = Gtk.Button(label="New Shortcut")
        new_button.add_css_class("suggested-action")
        new_button.set_halign(Gtk.Align.END)
        new_button.connect("clicked", lambda *_args: (window.close(), self._prompt_new_shortcut()))
        heading.append(new_button)
        root.append(heading)
        root.append(make_label("These shortcuts are registered with the detected desktop environment.", ["dim"], wrap=True))
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        listing.set_vexpand(True)
        if not self.shortcuts:
            listing.append(make_label("No SoftHub keyboard shortcuts have been created.", ["dim"], wrap=True))
        for item in self.shortcuts:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            details.set_hexpand(True)
            details.append(make_label(item.get("app_name", item.get("app_id", "Application")), ["app-name"]))
            details.append(make_label(f"{display_accelerator(item.get('accelerator', ''))}  ·  {backend_name(item.get('backend'))}", ["dim"]))
            row.append(details)
            remove = Gtk.Button(label="Remove")
            remove.connect("clicked", lambda _button, value=item: (window.close(), self._remove_keyboard_shortcut(value)))
            row.append(remove)
            listing.append(row)
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_child(listing)
        root.append(scroller)
        close = Gtk.Button(label="Close")
        close.set_halign(Gtk.Align.END)
        close.connect("clicked", lambda *_args: window.close())
        root.append(close)
        window.set_child(root)
        window.present()

    def _save_app_order(self, apps):
        self.preferences.setdefault("app_orders", {})[self.current_category] = [app.app_id for app in apps]
        self._save_preferences()

    def _move_app(self, app, amount):
        apps = self._visible_apps()
        index = next((i for i, item in enumerate(apps) if item.app_id == app.app_id), -1)
        target = index + amount
        if index < 0 or not 0 <= target < len(apps):
            return
        apps[index], apps[target] = apps[target], apps[index]
        self._save_app_order(apps)
        self._render_apps()

    def _toggle_app_pin(self, app):
        pinned = self.preferences.setdefault("pinned_apps", [])
        if app.app_id in pinned:
            pinned.remove(app.app_id)
        else:
            pinned.append(app.app_id)
        self._save_preferences()
        self._render_apps()

    def _change_app_order(self, app):
        apps = self._visible_apps()
        current = next((i for i, item in enumerate(apps) if item.app_id == app.app_id), -1)
        if current < 0 or not apps:
            return

        def apply(position):
            moved = apps.pop(current)
            apps.insert(position, moved)
            self._save_app_order(apps)
            self._render_apps()

        ask_order_position(
            self.parent_window,
            "Change Application Order",
            f"Choose the position for {app.name} in this list.",
            current + 1,
            len(apps),
            apply,
        )

    def _create_category_for_app(self, name, app):
        import uuid
        category_id = "custom:" + uuid.uuid4().hex
        self.preferences.setdefault("custom_categories", []).append({"id": category_id, "name": name})
        self.preferences.setdefault("category_order", []).append(category_id)
        self.preferences.setdefault("app_categories", {})[app.app_id] = category_id
        if self._save_preferences():
            self.current_category = category_id
            self._rebuild_sidebar()
            self._render_apps()

    def _assign_app_category(self, app, category_id):
        mapping = self.preferences.setdefault("app_categories", {})
        if category_id is None:
            mapping.pop(app.app_id, None)
        else:
            mapping[app.app_id] = category_id
        self._save_preferences()
        self._render_apps()

    def _toggle_favorite(self, app):
        previous = list(self.favorites)
        if app.app_id in self.favorites:
            self.favorites.remove(app.app_id)
        else:
            self.favorites.append(app.app_id)
        if not save_favorites(self.favorites):
            self.favorites = previous
            show_message(self.parent_window, "Favorites", "The Favorites list could not be saved.")
            return
        self._render_apps()

    def _launch(self, app):
        try:
            context = self.parent_window.get_display().get_app_launch_context()
            launched = app.app_info.launch([], context)
            if launched is False:
                raise RuntimeError("The desktop environment did not start the application.")
        except Exception as exc:
            show_message(self.parent_window, "Could Not Open Application", str(exc))

    def _open_location(self, app):
        target = ""
        if app.executable:
            target = shutil.which(app.executable) or ""
            if not target and Path(app.executable).is_absolute() and Path(app.executable).is_file():
                target = app.executable
        if not target and app.desktop_file:
            target = app.desktop_file
        if not target:
            show_message(self.parent_window, "File Location", "The system did not provide a file location for this application.")
            return
        folder = Path(target).parent
        try:
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(str(folder)).get_uri(), None)
        except Exception as exc:
            show_message(self.parent_window, "File Location", str(exc))

    def _show_details(self, app):
        window = Gtk.Window()
        window.set_title(app.name)
        window.set_default_size(560, 380)
        window.set_resizable(False)
        window.set_modal(True)
        window.set_transient_for(self.parent_window)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        margins(root, 20, 20, 20, 20)
        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        if app.icon is not None:
            image = Gtk.Image.new_from_gicon(app.icon)
        else:
            image = Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
        image.set_pixel_size(48)
        title_row.append(image)
        title_row.append(make_label(app.name, ["details-title"]))
        root.append(title_row)
        if app.description:
            root.append(make_label(app.description, ["dim"], wrap=True))
        root.append(make_label(f"Category: {app.category}", wrap=True))
        root.append(make_label(f"Executable: {app.executable or 'Not provided'}", wrap=True))
        root.append(make_label(f"Desktop entry: {app.desktop_file or 'Not provided'}", wrap=True))
        root.append(make_label(
            "This opens the folder containing the executable when its location is available. Otherwise, it opens the folder containing the desktop shortcut. Linux applications may store files in several system folders.",
            ["dim"],
            wrap=True,
        ))

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        location = Gtk.Button(label="Open File Location")
        location.connect("clicked", lambda _button: self._open_location(app))
        launch = Gtk.Button(label="Open")
        launch.add_css_class("suggested-action")
        launch.connect("clicked", lambda _button: self._launch(app))
        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda _button: window.close())
        buttons.append(location)
        buttons.append(launch)
        buttons.append(close)
        root.append(buttons)
        window.set_child(root)
        window.present()
