"""Lightweight SoftHub interface for common software-management tasks."""

import os
import shutil
import threading

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from core.data_loader import load_all
from core.desktop_applications import discover_applications, load_favorites, save_favorites
from core.images import resolve_image
from core.installer_manager import (
    InstallTask,
    SudoSession,
    apply_recommends,
    check_data_permissions,
    privileged_argv,
    run_batch,
)
from core.models import display_name
from core.search_engine import SearchEngine
from core.size_cache import SizeCache
from core.size_service import SizeService
from core.system_detector import detect
from core.versions import DEFAULT_VERSION, resolve
from package_managers import get_manager
from ui.dialogs import ask_confirm, ask_password, show_message
from ui.helpers import call_later, clear, make_label, margins
from ui.progress_view import ProgressWindow


class SimpleWindow(Gtk.ApplicationWindow):
    """Simple Mode: compact catalogue and installed-app browser."""

    def __init__(self, application, data_dir, assets_dir=None):
        super().__init__(application=application)
        self.application_ref = application
        self.data_dir = data_dir
        self.assets_dir = assets_dir
        self.system = detect()
        self.pm = get_manager(self.system.manager) if self.system.manager else None
        self.result = load_all(data_dir)
        self.engine = SearchEngine(self.result)
        self.size_service = SizeService(self.pm, self.system, SizeCache())
        self.view = "catalogue"
        self.query = ""
        self.category = "all"
        self._updating_categories = False
        self.selected_record = None
        self.selected_program = None
        self.records = list(self.result.records)
        self.programs = []
        self.favorites = load_favorites()
        self._installing = False

        self.set_title("SoftHub - Simple Mode")
        self.set_default_size(780, 600)
        self.set_size_request(560, 420)
        self._build_ui()
        self._set_categories()
        self._render_catalogue()

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(root, 14, 14, 16, 16)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = make_label("SoftHub", ["section-title"])
        title.set_hexpand(True)
        header.append(title)

        self.catalogue_button = Gtk.ToggleButton(label="Get Software")
        self.catalogue_button.set_active(True)
        self.catalogue_button.connect("clicked", lambda *_args: self._set_view("catalogue"))
        header.append(self.catalogue_button)
        self.programs_button = Gtk.ToggleButton(label="Installed Apps")
        self.programs_button.set_group(self.catalogue_button)
        self.programs_button.connect("clicked", lambda *_args: self._set_view("programs"))
        header.append(self.programs_button)
        full_button = Gtk.Button(label="Full GUI")
        full_button.connect("clicked", lambda *_args: self._open_full_gui())
        header.append(full_button)
        root.append(header)

        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search applications...")
        self.search.connect("search-changed", self._on_search_changed)
        root.append(self.search)

        filter_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        filter_row.append(make_label("Category"))
        self.category_model = Gtk.StringList.new(["All categories"])
        self.category_dropdown = Gtk.DropDown.new(self.category_model, None)
        self.category_dropdown.set_hexpand(True)
        self.category_dropdown.connect("notify::selected", self._on_category_changed)
        filter_row.append(self.category_dropdown)
        refresh_button = Gtk.Button(label="Refresh")
        refresh_button.connect("clicked", lambda *_args: self._refresh_data())
        filter_row.append(refresh_button)
        root.append(filter_row)

        self.count_label = make_label("Applications", ["dim"])
        root.append(self.count_label)

        separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        root.append(separator)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-selected", self._on_row_selected)
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(self.listbox)
        root.append(scroller)

        self.status = make_label("Choose an application to see its actions.", ["dim"], wrap=True)
        root.append(self.status)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.details_button = Gtk.Button(label="Details")
        self.details_button.set_sensitive(False)
        self.details_button.connect("clicked", lambda *_args: self._show_selected_details())
        action_row.append(self.details_button)
        self.favorite_button = Gtk.Button(label="Add to Favorites")
        self.favorite_button.set_sensitive(False)
        self.favorite_button.connect("clicked", lambda *_args: self._toggle_favorite())
        action_row.append(self.favorite_button)
        self.action_button = Gtk.Button(label="Install")
        self.action_button.add_css_class("suggested-action")
        self.action_button.set_sensitive(False)
        self.action_button.connect("clicked", lambda *_args: self._run_primary_action())
        action_row.append(self.action_button)
        root.append(action_row)

        self.set_child(root)

    def _open_full_gui(self):
        callback = getattr(self.application_ref, "show_full_gui", None)
        if callable(callback):
            callback()

    def _set_view(self, view):
        self.view = view
        self.query = self.search.get_text().strip().casefold()
        self.selected_record = None
        self.selected_program = None
        self.category = "all"
        if view == "programs":
            self._load_programs()
        else:
            self._set_categories()
        self._refresh_current()

    def _refresh_data(self):
        if self.view == "catalogue":
            self._refresh_catalogue()
        else:
            self._refresh_programs()

    def _refresh_current(self):
        if self.view == "catalogue":
            self._render_catalogue()
        else:
            self._render_programs()

    def _set_categories(self):
        if self.view == "catalogue":
            values = ["All categories"] + [display_name(item) for item in self.result.categories]
        else:
            values = ["All categories"] + sorted({app.category for app in self.programs})
        model = Gtk.StringList.new(values)
        previous = self.category
        self._updating_categories = True
        try:
            self.category_model = model
            self.category_dropdown.set_model(model)
            selected_index = values.index(previous) if previous in values else 0
            self.category_dropdown.set_selected(selected_index)
            self.category = "all" if selected_index == 0 else values[selected_index]
        finally:
            self._updating_categories = False

    def _on_category_changed(self, dropdown, _parameter):
        if self._updating_categories:
            return
        selected = dropdown.get_selected()
        if selected == Gtk.INVALID_LIST_POSITION:
            return
        model = dropdown.get_model()
        selected_value = model.get_string(selected)
        self.category = "all" if selected == 0 else selected_value
        self._refresh_current()

    def _on_search_changed(self, entry):
        self.query = entry.get_text().strip().casefold()
        self._refresh_current()

    def _refresh_catalogue(self):
        self.result = load_all(self.data_dir)
        self.engine = SearchEngine(self.result)
        self.records = list(self.result.records)
        self._set_categories()
        self._render_catalogue()

    def _refresh_programs(self):
        self._load_programs()
        self._set_categories()
        self._render_programs()

    def _load_programs(self):
        try:
            self.programs = discover_applications()
        except Exception as exc:
            self.programs = []
            self.status.set_text(f"Desktop applications could not be loaded: {exc}")
        self.favorites = load_favorites()

    def _render_catalogue(self):
        clear(self.listbox)
        self.selected_record = None
        if self.query:
            matching_ids = {record.id for record in self.engine.search(self.query).apps}
        else:
            matching_ids = {record.id for record in self.result.records}
        values = [
            record for record in self.result.records
            if record.id in matching_ids
            and (self.category == "all" or display_name(record.category) == self.category)
        ]
        values.sort(key=lambda item: item.name.casefold())
        self._visible_records = values
        for record in values:
            row = Gtk.ListBoxRow()
            row.set_child(self._catalogue_row(record))
            self.listbox.append(row)
        self.count_label.set_text(f"{len(values)} applications")
        self.status.set_text("Select an application, then choose Details or Install.")
        self._update_actions()

    def _catalogue_row(self, record):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        margins(box, 8, 8, 10, 10)
        image_path = resolve_image(self.assets_dir, record.data.get("image")) if self.assets_dir else None
        if image_path:
            image = Gtk.Image.new_from_file(str(image_path))
            image.set_pixel_size(40)
            box.append(image)
        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        text_box.set_hexpand(True)
        text_box.append(make_label(record.name, ["app-name"]))
        description = record.data.get("description") or ""
        text_box.append(make_label(description, ["app-desc"], wrap=True))
        box.append(text_box)
        availability = "Available" if self.pm and self._is_available(record) else "Info only"
        box.append(make_label(availability, ["dim"]))
        return box

    def _render_programs(self):
        clear(self.listbox)
        self.selected_program = None
        values = []
        for app in self.programs:
            if self.category != "all" and app.category != self.category:
                continue
            searchable = f"{app.name} {app.description} {app.executable}".casefold()
            if self.query and self.query not in searchable:
                continue
            values.append(app)
        self._visible_programs = values
        for app in values:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            margins(box, 8, 8, 10, 10)
            if app.icon is not None:
                image = Gtk.Image.new_from_gicon(app.icon)
            else:
                image = Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
            image.set_pixel_size(36)
            box.append(image)
            text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            text_box.set_hexpand(True)
            text_box.append(make_label(app.name, ["app-name"]))
            text_box.append(make_label(app.description or app.category, ["app-desc"], wrap=True))
            box.append(text_box)
            box.append(make_label("★" if app.app_id in self.favorites else "", ["dim"]))
            row.set_child(box)
            self.listbox.append(row)
        self.count_label.set_text(f"{len(values)} installed applications")
        self.status.set_text("Select an application, then choose Launch, Details or Favorites.")
        self._update_actions()

    def _on_row_selected(self, _listbox, row):
        self.selected_record = None
        self.selected_program = None
        if row is not None:
            index = row.get_index()
            if self.view == "catalogue" and 0 <= index < len(getattr(self, "_visible_records", [])):
                self.selected_record = self._visible_records[index]
            elif self.view == "programs" and 0 <= index < len(getattr(self, "_visible_programs", [])):
                self.selected_program = self._visible_programs[index]
        self._update_actions()

    def _update_actions(self):
        catalogue = self.view == "catalogue"
        has_item = self.selected_record is not None if catalogue else self.selected_program is not None
        self.details_button.set_sensitive(has_item)
        self.favorite_button.set_visible(not catalogue)
        if self.selected_program is not None:
            is_favorite = self.selected_program.app_id in self.favorites
            self.favorite_button.set_label("Remove from Favorites" if is_favorite else "Add to Favorites")
        if catalogue:
            available = bool(self.selected_record and self.pm and self._is_available(self.selected_record))
            self.action_button.set_label("Install")
            self.action_button.set_sensitive(available and not self._installing)
        else:
            self.action_button.set_label("Launch")
            self.action_button.set_sensitive(has_item)
        self.favorite_button.set_sensitive(not catalogue and has_item)

    def _is_available(self, record):
        return bool(self.pm and resolve(record.data, DEFAULT_VERSION, self.pm.name).sources)

    def _show_selected_details(self):
        if self.view == "catalogue" and self.selected_record is not None:
            self._show_catalogue_details(self.selected_record)
        elif self.selected_program is not None:
            self._show_program_details(self.selected_program)

    def _show_details_window(self, title, lines):
        window = Gtk.Window()
        window.set_title(title)
        window.set_default_size(500, 360)
        window.set_transient_for(self)
        window.set_modal(True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(box, 18, 18, 18, 18)
        for line in lines:
            label = make_label(line, wrap=True)
            box.append(label)
        close = Gtk.Button(label="Close")
        close.set_halign(Gtk.Align.END)
        close.connect("clicked", lambda *_args: window.close())
        box.append(close)
        window.set_child(box)
        window.present()

    def _show_catalogue_details(self, record):
        data = record.data
        details = data.get("details") if isinstance(data.get("details"), dict) else {}
        lines = [
            f"Category: {display_name(record.category)}",
            f"Interface: {data.get('interface') or 'Not specified'}",
            f"License: {data.get('license') or 'Not specified'}",
            f"Description: {data.get('description') or 'Not specified'}",
        ]
        if details.get("long_description"):
            lines.append(details["long_description"])
        sources = resolve(data, DEFAULT_VERSION, self.system.manager).sources if self.pm else []
        lines.append("Installation sources: " + (", ".join(item.label for item in sources) if sources else "Not available on this system"))
        if data.get("website"):
            lines.append(f"Website: {data['website']}")
        self._show_details_window(record.name, lines)

    def _show_program_details(self, app):
        self._show_details_window(app.name, [
            f"Category: {app.category}",
            f"Description: {app.description or 'Not provided'}",
            f"Executable: {app.executable or 'Not provided'}",
            f"Desktop entry: {app.desktop_file or 'Not provided'}",
        ])

    def _run_primary_action(self):
        if self.view == "catalogue" and self.selected_record is not None:
            self._install_record(self.selected_record)
        elif self.view == "programs" and self.selected_program is not None:
            self._launch_program(self.selected_program)

    def _install_record(self, record):
        if self.pm is None:
            show_message(self, "Install", "No supported package manager was detected.")
            return
        problems = check_data_permissions(self.data_dir)
        if problems:
            show_message(self, "Installation blocked", "The catalogue is not safe to run commands from:\n" + "\n".join(problems))
            return
        resolved = resolve(record.data, DEFAULT_VERSION, self.pm.name)
        if not resolved.sources:
            show_message(self, "Install", "No supported installation source is available for this system.")
            return
        source = resolved.sources[0]
        commands = apply_recommends(source.commands, self.pm.name, True)
        size = self.size_service.get(source, True)
        size_mb = size.download_mb if size.download_mb is not None else size.space_mb
        task = InstallTask(
            record.id,
            record.name,
            source.label,
            commands,
            size_mb,
            size.depends_count,
            size.recommends_count,
            size.suggests_count,
        )
        suffix = f"\nEstimated download/space: {size_mb:g} MB" if size_mb is not None else ""
        ask_confirm(self, "Confirm installation", f"Install {record.name} using {source.label}?{suffix}\n\nThe system package manager will show its transaction details.", lambda confirmed: self._authorize_install(task) if confirmed else None)

    def _authorize_install(self, task):
        def got_password(password):
            if password is None:
                return
            session = None
            wrapper = privileged_argv
            if os.geteuid() != 0 and shutil.which("sudo"):
                session = SudoSession(lambda: password)
                if not session.authenticate():
                    show_message(self, "Install", "Authentication failed. Installation cancelled.")
                    return
                wrapper = session.privileged_argv
            self._begin_install(task, session, wrapper)
        if os.geteuid() == 0 or not shutil.which("sudo"):
            self._begin_install(task, None, privileged_argv)
        else:
            ask_password(self, "Password required", got_password)

    def _begin_install(self, task, session, wrapper):
        self._installing = True
        self._update_actions()
        progress = ProgressWindow(self, "Installing", on_cancel=__import__("core.installer_manager", fromlist=["cancel_current"]).cancel_current)
        progress.present()
        progress.begin(f"Installing {task.name}")

        def worker():
            def output(line):
                call_later(progress.append, line)
            results = run_batch([task], output, wrap=wrapper)
            call_later(self._finish_install, progress, results, session)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_install(self, progress, results, session):
        if session is not None:
            session.close()
        self._installing = False
        success = bool(results and results[0].success)
        if success:
            self.size_service.forget_installed()
            progress.finish("Installation complete", [results[0].message])
            self._refresh_catalogue()
        else:
            message = results[0].message if results else "Installation did not finish."
            progress.finish("Installation failed", [message])
        self._update_actions()

    def _launch_program(self, app):
        try:
            context = self.get_display().get_app_launch_context()
            result = app.app_info.launch([], context)
            if result is False:
                raise RuntimeError("The desktop environment did not start the application.")
        except Exception as exc:
            show_message(self, "Could Not Open Application", str(exc))

    def _toggle_favorite(self):
        if self.selected_program is None:
            return
        app_id = self.selected_program.app_id
        favorites = list(self.favorites)
        if app_id in favorites:
            favorites.remove(app_id)
        else:
            favorites.append(app_id)
        if not save_favorites(favorites):
            show_message(self, "Favorites", "The Favorites list could not be saved.")
            return
        self.favorites = favorites
        self._render_programs()
