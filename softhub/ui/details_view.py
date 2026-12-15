from dataclasses import dataclass
import html
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from core import disk_checker
from core.size_parser import format_mb
from core.versions import DEFAULT_VERSION, resolve, version_names
from core.source_details import collect_source_details
from ui.application_view import interface_badge, interface_note, interface_of
from ui.helpers import clear, make_label, make_lamp, margins, run_async

RECOMMENDS_CHOICES = ["With recommends", "Without recommends", "Custom"]


@dataclass
class DetailsContext:
    distro_name: str
    manager: Any
    size_service: Any
    get_version: Callable
    set_version: Callable
    get_recommends: Callable
    set_recommends: Callable
    image_path: Callable
    get_recommend_mode: Callable = None
    open_custom: Callable = None
    distro_id: str = ""


def _dash(value):
    return value if isinstance(value, str) and value.strip() else "-"


class DetailsWindow(Gtk.Window):
    def __init__(self, parent, record, context):
        super().__init__()
        self.record = record
        self.ctx = context
        self.version = context.get_version(record.id)
        self._token = 0
        self._rows = {}
        self._notes = {}
        self._free = None

        self.set_title(record.name)
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_default_size(640, 700)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        margins(root, 20, 20, 22, 22)

        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title_row.append(make_label(record.name, ["details-title"]))
        badge = interface_badge(record.data)
        if badge is not None:
            title_row.append(badge)
        root.append(title_row)

        path = context.image_path(record)
        if path is not None:
            picture = Gtk.Picture.new_for_filename(str(path))
            picture.set_can_shrink(True)
            picture.set_size_request(-1, 300)
            if hasattr(picture, "set_content_fit"):
                picture.set_content_fit(Gtk.ContentFit.CONTAIN)
            root.append(picture)
            preview_button = Gtk.Button(label="View full screen")
            preview_button.set_halign(Gtk.Align.CENTER)
            preview_button.connect("clicked", lambda _button, image_path=path: self._show_fullscreen_image(image_path))
            root.append(preview_button)

        names = version_names(record.data)
        if len(names) > 1:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.append(make_label("Version", ["section-title"]))
            self.version_dropdown = Gtk.DropDown.new_from_strings(names)
            if self.version in names:
                self.version_dropdown.set_selected(names.index(self.version))
            self.version_dropdown.connect("notify::selected", lambda *_: self._on_version_changed(names))
            row.append(self.version_dropdown)
            root.append(row)

        manager_name = context.manager.name if context.manager else None
        if manager_name in ("apt", "dnf"):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.append(make_label("Packages", ["section-title"]))
            self.recommends_dropdown = Gtk.DropDown.new_from_strings(RECOMMENDS_CHOICES)
            mode = context.get_recommend_mode() if context.get_recommend_mode else ("with" if context.get_recommends() else "without")
            self.recommends_dropdown.set_selected({"with": 0, "without": 1, "custom": 2}.get(mode, 0))
            self.recommends_dropdown.connect("notify::selected", lambda *_: self._on_recommends_changed())
            row.append(self.recommends_dropdown)
            root.append(row)

        self.dynamic = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.append(self.dynamic)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        buttons.set_halign(Gtk.Align.END)
        close = Gtk.Button(label="Close")
        close.add_css_class("suggested-action")
        close.connect("clicked", lambda _b: self.close())
        buttons.append(close)
        root.append(buttons)

        scroller = Gtk.ScrolledWindow()
        scroller.set_child(root)
        self.set_child(scroller)
        self.render()

    def _show_fullscreen_image(self, path):
        window = Gtk.Window()
        window.set_title(f"{self.record.name} preview")
        window.set_transient_for(self)
        window.set_modal(True)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        picture = Gtk.Picture.new_for_filename(str(path))
        picture.set_can_shrink(True)
        picture.set_hexpand(True)
        picture.set_vexpand(True)
        if hasattr(picture, "set_content_fit"):
            picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        root.append(picture)

        close = Gtk.Button(label="Close full screen")
        close.set_halign(Gtk.Align.CENTER)
        close.connect("clicked", lambda _button: window.close())
        root.append(close)
        window.set_child(root)
        window.set_default_size(1100, 760)
        window.present()
        if hasattr(window, "fullscreen"):
            window.fullscreen()

    def _on_version_changed(self, names):
        index = self.version_dropdown.get_selected()
        if index < 0 or index >= len(names):
            return
        self.version = names[index]
        self.ctx.set_version(self.record.id, self.version)
        self.render()

    def _on_recommends_changed(self):
        selected = self.recommends_dropdown.get_selected()
        if selected == 2 and self.ctx.open_custom is not None:
            self.ctx.open_custom(self.record)
            return
        self.ctx.set_recommends(selected == 0)
        self.render()

    def _resolved(self):
        return resolve(self.record.data, self.version, self.ctx.manager.name if self.ctx.manager else None)

    def render(self):
        clear(self.dynamic)
        self._rows = {}
        self._notes = {}
        self._free = disk_checker.free_mb()
        resolved = self._resolved()
        details = resolved.details
        data = self.record.data

        text = details.get("long_description") or data.get("description") or ""
        if text:
            self.dynamic.append(make_label(text, wrap=True))

        info = Gtk.Grid(column_spacing=16, row_spacing=8)
        info.attach(make_label("License", ["dim"]), 0, 0, 1, 1)
        info.attach(make_label(_dash(data.get("license"))), 1, 0, 1, 1)
        info.attach(make_label("Interface", ["dim"]), 0, 1, 1, 1)
        interface_label = make_label(interface_note(interface_of(data)))
        interface_value = interface_of(data)
        if interface_value is not None:
            interface_label.set_tooltip_text(interface_note(interface_value))
        info.attach(interface_label, 1, 1, 1, 1)
        self.dynamic.append(info)

        self.dynamic.append(make_label("Size", ["section-title"]))
        if not resolved.sources:
            self.dynamic.append(make_label(f"Not available on {self.ctx.distro_name}", ["dim"]))
        for source in resolved.sources:
            section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            section.append(make_label(source.label, ["source-title"]))
            grid = Gtk.Grid(column_spacing=14, row_spacing=8)
            for index, (kind, title) in enumerate((("download", "Download size"), ("space", "Space needed"))):
                holder = Gtk.Box()
                value = make_label("")
                grid.attach(make_label(title, ["dim"]), 0, index, 1, 1)
                grid.attach(holder, 1, index, 1, 1)
                grid.attach(value, 2, index, 1, 1)
                self._rows[(source.key, kind)] = (holder, value)
            note = make_label("", ["dim"], wrap=True)
            self._notes[source.key] = note
            section.append(grid)
            section.append(note)
            self.dynamic.append(section)
        if self._free is not None:
            self.dynamic.append(make_label(f"Free space: {format_mb(self._free)}", ["dim"]))

        self.dynamic.append(make_label("Requirements", ["section-title"]))
        grid = Gtk.Grid(column_spacing=18, row_spacing=8)
        grid.attach(make_label("", ["dim"]), 0, 0, 1, 1)
        grid.attach(make_label("Minimum", ["dim"]), 1, 0, 1, 1)
        grid.attach(make_label("Recommended", ["dim"]), 2, 0, 1, 1)
        minimum = details.get("min") if isinstance(details.get("min"), dict) else {}
        recommended = details.get("recommended") if isinstance(details.get("recommended"), dict) else {}
        for index, (key, title) in enumerate((("ram", "RAM"), ("cpu", "CPU"), ("gpu", "GPU"), ("disk", "Disk")), 1):
            grid.attach(make_label(title, ["dim"]), 0, index, 1, 1)
            grid.attach(make_label(_dash(minimum.get(key)), wrap=True), 1, index, 1, 1)
            grid.attach(make_label(_dash(recommended.get(key)), wrap=True), 2, index, 1, 1)
        self.dynamic.append(grid)

        self._render_source_commands()
        self._load_sizes(resolved)

    def _source_data_for_version(self):
        data = self.record.data
        if self.version and self.version != DEFAULT_VERSION:
            alternatives = data.get("alt_versions", [])
            for item in alternatives if isinstance(alternatives, list) else []:
                if isinstance(item, dict) and item.get("version") == self.version:
                    sources = item.get("install_sources")
                    if isinstance(sources, dict) and sources:
                        return sources
        sources = data.get("install_sources", {})
        return sources if isinstance(sources, dict) else {}

    def _render_source_commands(self):
        methods = collect_source_details(
            self._source_data_for_version(),
            self.ctx.manager.name if self.ctx.manager else None,
            self.ctx.distro_id,
        )
        if not methods:
            return
        self.dynamic.append(make_label("Installation Commands", ["section-title"]))
        self.dynamic.append(make_label(
            "Commands from every available source are shown here. The bold source matches this system. Only the current package manager is used by the installer.",
            ["dim"], wrap=True
        ))
        for method in methods:
            section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            heading = Gtk.Label()
            heading.set_xalign(0)
            if method.highlighted and ":" in method.label:
                prefix, suffix = method.label.split(":", 1)
                heading.set_markup(f"<b>{html.escape(prefix)}:</b>{html.escape(suffix)}")
            elif method.highlighted:
                heading.set_markup(f"<b>{html.escape(method.label)}</b>")
            else:
                heading.set_text(method.label)
            section.append(heading)
            if method.repository:
                section.append(make_label(f"Repository: {method.repository}", ["dim"], wrap=True))
            if method.download_url:
                section.append(make_label(f"Download: {method.download_url}", ["dim"], wrap=True))
            if method.package:
                section.append(make_label(f"Package: {method.package}", ["dim"], wrap=True))
            if method.commands:
                code = "\n".join(method.commands)
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                copy = Gtk.Button(label="Copy Code")
                copy.set_halign(Gtk.Align.END)
                copy.connect("clicked", lambda _button, value=code: self._copy_source_code(value))
                row.append(copy)
                section.append(row)
                view = Gtk.TextView()
                view.set_editable(False)
                view.set_cursor_visible(False)
                view.set_monospace(True)
                view.set_wrap_mode(Gtk.WrapMode.NONE)
                view.get_buffer().set_text(code)
                code_scroll = Gtk.ScrolledWindow()
                if hasattr(code_scroll, "set_min_content_height"):
                    code_scroll.set_min_content_height(58)
                if hasattr(code_scroll, "set_max_content_height"):
                    code_scroll.set_max_content_height(150)
                code_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
                code_scroll.set_child(view)
                section.append(code_scroll)
            self.dynamic.append(section)

    def _copy_source_code(self, value):
        try:
            self.get_display().get_clipboard().set(value)
        except Exception:
            show_message(self, "Copy Code", "The command could not be copied to the clipboard.")

    def _set_size(self, source_key, kind, size_mb, already=False, with_percent=False):
        holder, value = self._rows[(source_key, kind)]
        clear(holder)
        if already:
            holder.append(make_lamp(disk_checker.UNKNOWN))
            value.set_text("Already installed")
            return
        status = disk_checker.evaluate(size_mb, self._free)
        holder.append(make_lamp(status.state))
        text = format_mb(size_mb)
        if with_percent and status.percent is not None:
            text = f"{text} ({disk_checker.format_percent(status.percent)} of free space)"
        value.set_text(text)

    def _apply(self, source, info):
        self._set_size(source.key, "download", info.download_mb, info.already_installed)
        self._set_size(source.key, "space", info.space_mb, info.already_installed, True)
        self._notes[source.key].set_text(info.note)

    def _load_sizes(self, resolved):
        self._token += 1
        token = self._token
        recommends = self.ctx.get_recommends()
        for source in resolved.sources:
            for kind in ("download", "space"):
                holder, value = self._rows[(source.key, kind)]
                clear(holder)
                holder.append(make_lamp(disk_checker.UNKNOWN))
                value.set_text("Reading")

            def work(source=source):
                return self.ctx.size_service.get(source, recommends)

            def done(result, error, source=source):
                if token != self._token:
                    return
                if error is not None or result is None:
                    self._set_size(source.key, "download", None)
                    self._set_size(source.key, "space", None)
                    return
                self._apply(source, result)

            run_async(work, done)


class CustomDependenciesWindow(Gtk.Window):
    """Choose optional package relationships for one or more applications."""

    GROUPS = (("dependencies", "Dependencies"), ("recommends", "Recommends"), ("suggests", "Suggests"))

    def __init__(self, parent, records, package_for, query, initial, on_save):
        super().__init__()
        self.set_title("Custom packages")
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_default_size(560, 620)
        self.records = records
        self.package_for = package_for
        self.query = query
        self.selected = {key: set(value) for key, value in (initial or {}).items()}
        self.on_save = on_save

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        margins(root, 18, 18, 18, 18)
        root.append(make_label("Select the packages to install", ["details-title"]))
        root.append(make_label("Dependencies are required. Recommends and Suggests are optional.", ["dim"], wrap=True))
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_child(content)
        root.append(scroller)

        for record in records:
            package = package_for(record)
            data = query(package) if package else {key: [] for key, _ in self.GROUPS}
            content.append(make_label(f"{record.name} ({package or 'package unavailable'})", ["section-title"]))
            for group, title in self.GROUPS:
                section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
                items = data.get(group, [])
                if not items:
                    section.append(make_label("None found", ["dim"]))
                for item in items:
                    check = Gtk.CheckButton(label=item)
                    required = group == "dependencies"
                    check.set_active(required or item in self.selected.get(record.id, set()))
                    check.set_sensitive(not required)
                    check.connect("toggled", lambda button, app_id=record.id, value=item: self._toggle(app_id, value, button.get_active()))
                    section.append(check)
                expander = Gtk.Expander(label=title)
                expander.set_child(section)
                expander.set_expanded(group == "dependencies")
                content.append(expander)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_args: self.close())
        save = Gtk.Button(label="Save selection")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_args: self._save())
        actions.append(cancel)
        actions.append(save)
        root.append(actions)
        self.set_child(root)

    def _toggle(self, app_id, package, active):
        values = self.selected.setdefault(app_id, set())
        if active:
            values.add(package)
        else:
            values.discard(package)

    def _save(self):
        self.on_save({key: sorted(values) for key, values in self.selected.items()})
        self.close()
