import copy
import sys
import threading
from pathlib import Path
from string import Template

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    import issues_core
except Exception:
    issues_core = None

from builder_core import (
    MANAGERS,
    REQUIREMENT_KEYS,
    commands_from_text,
    duplicate_id,
    load_catalog,
    load_layout,
    normalize_category,
    normalize_id,
    requirement_values,
    requirements_are_empty,
    save_layout,
    visible_order,
    write_category,
)

_font_provider = None
_theme_provider = None

MANAGED_KEYS = {
    "schema_version",
    "id",
    "name",
    "category",
    "subcategory",
    "description",
    "weight",
    "license",
    "install_sources",
    "details",
    "alt_versions",
    "image",
}
DISPLAY_NAMES = {"apt": "APT", "dnf": "DNF", "pacman": "Pacman"}
REQUIREMENT_TITLES = {"ram": "RAM", "cpu": "CPU", "gpu": "GPU", "disk": "Disk"}


def make_label(text, classes=None, wrap=False):
    label = Gtk.Label(label=text, xalign=0)
    if classes:
        for name in classes:
            label.add_css_class(name)
    label.set_wrap(wrap)
    if wrap:
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return label


def margins(widget, top, bottom, start, end):
    widget.set_margin_top(top)
    widget.set_margin_bottom(bottom)
    widget.set_margin_start(start)
    widget.set_margin_end(end)


def clear(widget):
    while child := widget.get_first_child():
        widget.remove(child)


def show_message(parent, title, message):
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK, text=title)
    dialog.format_secondary_text(message)
    dialog.connect("response", lambda dialog, _response: dialog.close())
    dialog.present()


def ask_confirm(parent, title, message, callback, destructive=False):
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.NONE, text=title)
    dialog.format_secondary_text(message)
    dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
    confirm = dialog.add_button("Confirm", Gtk.ResponseType.OK)
    confirm.add_css_class("destructive-action" if destructive else "suggested-action")
    dialog.connect("response", lambda dialog, response: (dialog.close(), callback(response == Gtk.ResponseType.OK)))
    dialog.present()


CSS_TEMPLATE = Template("""
window { background: $bg; color: $text; }

headerbar {
  background: $header_bg;
  color: $header_text;
  border: none;
  box-shadow: 0 1px 6px $shadow;
  min-height: 52px;
  padding: 0 10px;
}
headerbar .builder-title { color: $header_text; font-weight: 700; font-size: 1.1em; }
headerbar .header-hint { color: $header_hint; font-size: 0.9em; }
headerbar windowcontrols button {
  background: transparent;
  border: 1px solid transparent;
  box-shadow: none;
  color: $header_text;
  min-height: 0;
  min-width: 0;
  padding: 4px;
  border-radius: 999px;
}
headerbar windowcontrols button:hover { background: $header_ctrl_hover; }
headerbar dropdown > button {
  background: $header_ctrl;
  color: $header_text;
  border: 1px solid $header_ctrl_edge;
  border-radius: 8px;
  min-height: 30px;
  padding: 2px 12px;
  box-shadow: none;
}
headerbar dropdown > button:hover { background: $header_ctrl_hover; }
headerbar dropdown > button:focus-visible { outline: 2px solid $header_text; outline-offset: 2px; }
headerbar button.header-action {
  background: $header_ctrl;
  color: $header_text;
  border: 1px solid $header_ctrl_edge;
  border-radius: 8px;
  min-height: 30px;
  padding: 2px 14px;
  box-shadow: none;
}
headerbar button.header-action:hover { background: $header_ctrl_hover; }

.builder-shell { background: transparent; }

.builder-sidebar,
.builder-editor {
  background: $surface;
  border: 1px solid $border;
  border-radius: 14px;
  box-shadow: 0 2px 10px $shadow;
}
.builder-sidebar { padding: 16px; }
.builder-editor { padding: 0; overflow: hidden; }
.builder-actions {
  background: $surface;
  border-top: 1px solid $border;
  padding: 12px 20px;
}

.builder-section { color: $title; font-size: 1.12em; font-weight: 700; }
.field-label { color: $text; font-weight: 600; font-size: 0.95em; }
.dim { color: $muted; }
.builder-alt { border: 1px solid $border; border-radius: 12px; padding: 14px; }
.builder-status {
  color: $muted;
  background: $status_bg;
  border: 1px solid $border;
  border-radius: 10px;
  padding: 10px 12px;
}
.live-ok { color: $title; font-weight: 600; }
.live-bad { color: $danger_text; font-weight: 600; }

separator { background: $border; min-height: 1px; }

entry {
  background: $field_bg;
  color: $text;
  border: 1px solid $field_border;
  border-radius: 8px;
  min-height: 34px;
  padding: 2px 10px;
  box-shadow: none;
  caret-color: $accent;
}
entry:hover { border-color: $field_hover; }
entry:focus-within { border-color: $accent; box-shadow: 0 0 0 3px $ring; }

.builder-textwrap {
  background: $field_bg;
  border: 1px solid $field_border;
  border-radius: 8px;
  overflow: hidden;
}
.builder-textwrap:hover { border-color: $field_hover; }
.builder-textwrap:focus-within { border-color: $accent; box-shadow: 0 0 0 3px $ring; }
textview, textview text, textview border { background: transparent; color: $text; }
selection { background: $accent; color: $accent_text; }

dropdown > button {
  background: $field_bg;
  color: $text;
  border: 1px solid $field_border;
  border-radius: 8px;
  min-height: 34px;
  padding: 2px 10px;
  box-shadow: none;
}
dropdown > button:hover { background: $field_bg; border-color: $field_hover; }
dropdown > button:focus-visible { border-color: $accent; box-shadow: 0 0 0 3px $ring; outline: none; }

popover > contents {
  background: $surface;
  color: $text;
  border: 1px solid $border;
  border-radius: 10px;
  box-shadow: 0 6px 20px $shadow;
  padding: 4px;
}
popover listview { background: transparent; }
popover listview > row { border-radius: 6px; padding: 6px 10px; min-height: 30px; color: $text; }
popover listview > row:hover { background: $row_hover; }
popover listview > row:selected { background: $row_sel_bg; color: $row_sel_text; }
popover modelbutton { color: $text; border-radius: 6px; padding: 4px 10px; }
popover modelbutton:hover { background: $row_hover; }

listbox { background: transparent; }
listbox > row {
  border-radius: 8px;
  margin: 2px 0;
  padding: 0;
  color: $text;
}
listbox > row:hover { background: $row_hover; }
listbox > row:selected { background: $row_sel_bg; color: $row_sel_text; }
listbox > row:focus-visible { outline: 2px solid $accent; outline-offset: -2px; }

button {
  background: $btn_bg;
  color: $text;
  border: 1px solid $field_border;
  border-radius: 8px;
  min-height: 34px;
  padding: 4px 14px;
  box-shadow: none;
  text-shadow: none;
}
button:hover { background: $btn_hover; border-color: $field_hover; }
button:active { background: $btn_active; }
button:disabled { opacity: 0.5; }
button:focus-visible { outline: 2px solid $accent; outline-offset: 2px; }

button.suggested-action {
  background: $accent;
  color: $accent_text;
  border: 1px solid $accent_dark;
  font-weight: 600;
}
button.suggested-action:hover { background: $accent_hover; }
button.suggested-action:active { background: $accent_dark; }
button.builder-primary { min-height: 40px; padding: 6px 28px; }

button.destructive-action {
  background: $danger_bg;
  color: $danger_text;
  border: 1px solid $danger_border;
  font-weight: 600;
}
button.destructive-action:hover { background: $danger_hover; }
button.destructive-action:active { background: $danger_border; }

scrollbar { background: transparent; }
scrollbar slider { background: $scroll; border-radius: 999px; min-width: 6px; min-height: 6px; }
scrollbar slider:hover { background: $scroll_hover; }

tooltip.background { background: $header_bg; color: $header_text; border-radius: 6px; }
tooltip label { color: $header_text; }
""")

ELEGANT_PALETTE = {
    "bg": "#e8edf1",
    "surface": "#f5f7f9",
    "border": "#c5d0d9",
    "shadow": "rgba(31,42,51,0.10)",
    "text": "#1f2a33",
    "muted": "#566673",
    "title": "#315876",
    "accent": "#315876",
    "accent_hover": "#3a6a8e",
    "accent_dark": "#274760",
    "accent_text": "#ffffff",
    "ring": "rgba(49,88,118,0.30)",
    "row_hover": "#e3eaf0",
    "row_sel_bg": "#315876",
    "row_sel_text": "#ffffff",
    "field_bg": "#ffffff",
    "field_border": "#b3c1cc",
    "field_hover": "#8ea2b2",
    "btn_bg": "#ffffff",
    "btn_hover": "#edf2f6",
    "btn_active": "#dfe7ee",
    "danger_bg": "#f6e4e4",
    "danger_hover": "#f0d4d4",
    "danger_text": "#8f2f2f",
    "danger_border": "#e3b9b9",
    "status_bg": "#ecf0f4",
    "header_bg": "#315876",
    "header_text": "#f1f5f8",
    "header_hint": "#c6d6e2",
    "header_ctrl": "rgba(255,255,255,0.12)",
    "header_ctrl_hover": "rgba(255,255,255,0.22)",
    "header_ctrl_edge": "rgba(255,255,255,0.20)",
    "scroll": "rgba(31,42,51,0.28)",
    "scroll_hover": "rgba(31,42,51,0.45)",
}

COMFORT_LIGHT_PALETTE = {
    "bg": "#e6eeee",
    "surface": "#f2f6f6",
    "border": "#c5d6d6",
    "shadow": "rgba(30,60,62,0.10)",
    "text": "#1f3032",
    "muted": "#526869",
    "title": "#2f6366",
    "accent": "#3f7a7d",
    "accent_hover": "#356a6d",
    "accent_dark": "#2b5759",
    "accent_text": "#ffffff",
    "ring": "rgba(63,122,125,0.30)",
    "row_hover": "#dbe8e8",
    "row_sel_bg": "#3f7a7d",
    "row_sel_text": "#ffffff",
    "field_bg": "#fbfdfd",
    "field_border": "#b4c8c8",
    "field_hover": "#8fadad",
    "btn_bg": "#fbfdfd",
    "btn_hover": "#e8f0f0",
    "btn_active": "#d9e6e6",
    "danger_bg": "#f5e4e2",
    "danger_hover": "#eed5d2",
    "danger_text": "#8a3a33",
    "danger_border": "#deb9b5",
    "status_bg": "#e9f1f1",
    "header_bg": "#3a6f72",
    "header_text": "#f1f7f7",
    "header_hint": "#c3dada",
    "header_ctrl": "rgba(255,255,255,0.12)",
    "header_ctrl_hover": "rgba(255,255,255,0.22)",
    "header_ctrl_edge": "rgba(255,255,255,0.20)",
    "scroll": "rgba(30,60,62,0.28)",
    "scroll_hover": "rgba(30,60,62,0.45)",
}

COMFORT_DARK_PALETTE = {
    "bg": "#1b2224",
    "surface": "#243032",
    "border": "#394a4c",
    "shadow": "rgba(0,0,0,0.35)",
    "text": "#d6e2e2",
    "muted": "#98adae",
    "title": "#8cc0c2",
    "accent": "#79b3b5",
    "accent_hover": "#8bc0c2",
    "accent_dark": "#5f9b9d",
    "accent_text": "#0f1b1c",
    "ring": "rgba(121,179,181,0.32)",
    "row_hover": "#2d3d3f",
    "row_sel_bg": "#34585a",
    "row_sel_text": "#eaf5f5",
    "field_bg": "#1e2829",
    "field_border": "#46595b",
    "field_hover": "#6b8c8e",
    "btn_bg": "#2f3f41",
    "btn_hover": "#384b4d",
    "btn_active": "#283536",
    "danger_bg": "#3a2928",
    "danger_hover": "#473230",
    "danger_text": "#eba59d",
    "danger_border": "#5a3d3a",
    "status_bg": "#202a2c",
    "header_bg": "#141b1c",
    "header_text": "#dbe8e8",
    "header_hint": "#93a9aa",
    "header_ctrl": "rgba(200,235,235,0.08)",
    "header_ctrl_hover": "rgba(200,235,235,0.16)",
    "header_ctrl_edge": "rgba(200,235,235,0.14)",
    "scroll": "rgba(214,226,226,0.25)",
    "scroll_hover": "rgba(214,226,226,0.42)",
}

ELEGANT_CSS = CSS_TEMPLATE.substitute(ELEGANT_PALETTE)
COMFORT_LIGHT_CSS = CSS_TEMPLATE.substitute(COMFORT_LIGHT_PALETTE)
COMFORT_DARK_CSS = CSS_TEMPLATE.substitute(COMFORT_DARK_PALETTE)

THEMES = [
    ("Elegant", ELEGANT_CSS),
    ("Comfort light", COMFORT_LIGHT_CSS),
    ("Comfort dark", COMFORT_DARK_CSS),
]


def install_builder_css():
    global _theme_provider
    _theme_provider = Gtk.CssProvider()
    _theme_provider.load_from_data(ELEGANT_CSS.encode())
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), _theme_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    return _theme_provider


WEIGHT_CHOICES = [
    ("", "Unspecified"),
    ("low", "Low"),
    ("mid", "Mid"),
    ("heavy", "Heavy"),
    ("very_heavy", "Very heavy"),
]
FONT_CHOICES = [("Small", 13), ("Normal", 15), ("Large", 19), ("Extra large", 24)]


def set_app_font_size(size):
    global _font_provider
    if _font_provider is None:
        _font_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            _font_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
    _font_provider.load_from_data(
        f"window {{ font-size: {size}px; }}\n".encode()
    )


def _entry():
    return Gtk.Entry()


def _text_view(height=64):
    view = Gtk.TextView()
    view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    view.set_size_request(-1, height)
    view.set_left_margin(10)
    view.set_right_margin(10)
    view.set_top_margin(8)
    view.set_bottom_margin(8)
    return view


def _text_box(view):
    wrapper = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    wrapper.add_css_class("builder-textwrap")
    view.set_hexpand(True)
    wrapper.append(view)
    return wrapper


def _text_view_text(view):
    buffer = view.get_buffer()
    return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)


def _field(label, widget):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    box.append(make_label(label, ["field-label"]))
    widget.set_hexpand(True)
    box.append(widget)
    return box


def _combo_with_entry(options):
    return Gtk.Entry()


def _combo_text(combo):
    return combo.get_text().strip()


def _source_block(manager, title, with_package=True):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    package = _entry()
    if with_package:
        box.append(_field(f"{title} package", package))
    commands = _text_view(72)
    box.append(_field(f"{title} install commands", _text_box(commands)))
    return box, {"package": package, "commands": commands}


def _requirements_block(title="Requirements"):
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    outer.append(make_label(title, ["builder-section"]))
    entries = {"min": {}, "recommended": {}}
    grid = Gtk.Grid(column_spacing=8, row_spacing=6)
    for column, key in enumerate(REQUIREMENT_KEYS, 1):
        heading = make_label(REQUIREMENT_TITLES.get(key, key.upper()), ["field-label"])
        heading.set_hexpand(True)
        grid.attach(heading, column, 0, 1, 1)
    for row_index, (level, level_title) in enumerate((("min", "Minimum"), ("recommended", "Recommended")), 1):
        level_label = make_label(level_title, ["field-label"])
        level_label.set_valign(Gtk.Align.CENTER)
        level_label.set_margin_end(8)
        grid.attach(level_label, 0, row_index, 1, 1)
        for column, key in enumerate(REQUIREMENT_KEYS, 1):
            entry = _entry()
            entry.set_hexpand(True)
            entry.set_width_chars(6)
            entries[level][key] = entry
            grid.attach(entry, column, row_index, 1, 1)
    outer.append(grid)
    return outer, entries


def _requirements_from(entries):
    result = {}
    for level in ("min", "recommended"):
        values = {key: entries[level][key].get_text() for key in REQUIREMENT_KEYS}
        result[level] = requirement_values(values)
    return result


def _fill_requirements(entries, details):
    details = details if isinstance(details, dict) else {}
    for level in ("min", "recommended"):
        values = details.get(level) if isinstance(details.get(level), dict) else {}
        for key in REQUIREMENT_KEYS:
            value = values.get(key, "")
            entries[level][key].set_text("" if value in (None, "", "any") else str(value))


def _alt_version_block(on_remove):
    container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    container.add_css_class("builder-alt")
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    version = _entry()
    version_field = _field("Version", version)
    version_field.set_hexpand(True)
    header.append(version_field)
    remove = Gtk.Button(label="Remove")
    remove.add_css_class("destructive-action")
    remove.set_valign(Gtk.Align.END)
    remove.connect("clicked", lambda _button: on_remove(container))
    header.append(remove)
    container.append(header)
    sources = {}
    for manager in MANAGERS:
        block, widgets = _source_block(manager, DISPLAY_NAMES.get(manager, manager.upper()))
        container.append(block)
        sources[manager] = widgets
    requirement_box, requirement_entries = _requirements_block()
    container.append(requirement_box)
    return {
        "container": container,
        "version": version,
        "sources": sources,
        "requirements": requirement_entries,
    }


class IssuesDialog(Gtk.Window):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.diagnoses = []
        self.set_title("Issues")
        self.set_transient_for(owner)
        self.set_modal(True)
        self.set_default_size(1040, 660)
        self.connect("close-request", self._on_close)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.add_css_class("builder-shell")
        margins(root, 14, 14, 14, 14)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.summary = make_label("", ["builder-section"])
        self.summary.set_hexpand(True)
        top.append(self.summary)
        self.fix_all_button = Gtk.Button(label="Fix all automatic")
        self.fix_all_button.add_css_class("suggested-action")
        self.fix_all_button.connect("clicked", lambda _button: self._fix_all())
        top.append(self.fix_all_button)
        root.append(top)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        body.set_vexpand(True)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        left.add_css_class("builder-sidebar")
        left.set_size_request(380, -1)
        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.list.connect("row-selected", self._on_selected)
        list_scroller = Gtk.ScrolledWindow()
        list_scroller.set_vexpand(True)
        list_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scroller.set_child(self.list)
        left.append(list_scroller)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        right.add_css_class("builder-editor")
        right.set_hexpand(True)
        self.detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        margins(self.detail, 20, 20, 20, 24)
        detail_scroller = Gtk.ScrolledWindow()
        detail_scroller.set_vexpand(True)
        detail_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        detail_scroller.set_child(self.detail)
        right.append(detail_scroller)
        self.actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.actions.add_css_class("builder-actions")
        right.append(self.actions)

        body.append(left)
        body.append(right)
        root.append(body)

        self.status = make_label("", ["dim"], wrap=True)
        self.status.add_css_class("builder-status")
        root.append(self.status)
        self.set_child(root)
        self.reload("")

    def _on_close(self, _window):
        self.owner._update_issues_button()
        return False

    def reload(self, message):
        _result, self.diagnoses = issues_core.analyze(self.owner.data_dir)
        total = len(self.diagnoses)
        automatic = len({(item.issue.file, item.issue.line) for item in self.diagnoses if item.new_line is not None})
        if total:
            self.summary.set_text(f"{total} problem(s) found, {automatic} can be fixed automatically")
        else:
            self.summary.set_text("No problems found")
        self.fix_all_button.set_label(f"Fix all automatic ({automatic})")
        self.fix_all_button.set_sensitive(automatic > 0)
        clear(self.list)
        for item in self.diagnoses:
            self.list.append(self._row(item))
        first = self.list.get_row_at_index(0)
        if first is not None:
            self.list.select_row(first)
        else:
            self._show(None)
        self.status.set_text(message)
        self.status.set_visible(bool(message))

    def _row(self, item):
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        margins(box, 8, 8, 10, 10)
        title = make_label(item.title, ["field-label"], wrap=True)
        title.set_max_width_chars(34)
        box.append(title)
        place = f"{item.issue.file}:{item.issue.line}" if item.issue.line else item.issue.file
        if item.issue.record_id:
            place += f"   {item.issue.record_id}"
        place_label = make_label(place, ["dim"])
        place_label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(place_label)
        state = "Can be fixed automatically" if item.new_line is not None else "Needs you"
        box.append(make_label(state, ["dim"]))
        row.set_child(box)
        return row

    def _on_selected(self, _listbox, row):
        if row is None:
            self._show(None)
            return
        index = row.get_index()
        if 0 <= index < len(self.diagnoses):
            self._show(self.diagnoses[index])

    def _section(self, title, text):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.append(make_label(title, ["field-label"]))
        label = make_label(text, wrap=True)
        label.set_max_width_chars(80)
        label.set_selectable(True)
        label.set_focusable(False)
        box.append(label)
        self.detail.append(box)

    def _show(self, item):
        clear(self.detail)
        clear(self.actions)
        if item is None:
            self.detail.append(make_label("Nothing to fix. Every app passes the checks softhub makes.", ["builder-section"]))
            return
        self.detail.append(make_label(item.title, ["builder-section"]))
        self._section("What is wrong", item.cause)
        place = f"{item.issue.file}, line {item.issue.line}" if item.issue.line else item.issue.file
        if item.where_label:
            place += f"  -  {item.where_label}"
            if item.current:
                place += f" (now: {item.current})"
        self._section("Where", place)
        if item.fix:
            self._section("How to fix", item.fix)
        if item.hint:
            self._section("Note", item.hint)
        if item.related:
            lines = [f"{related.file}:{related.line}  {related.record_id}  -  {related.summary}" for related in item.related]
            self._section("Apps involved", "\n".join(lines))
        self._section("As softhub shows it", str(item.issue))

        if item.new_line is not None:
            button = Gtk.Button(label="Fix this")
            button.add_css_class("suggested-action")
            button.connect("clicked", lambda _button, current=item: self._fix_one(current))
            self.actions.append(button)
        elif item.record is not None and item.issue.record_id and item.issue.line and not item.related:
            button = Gtk.Button(label="Open in editor")
            button.connect("clicked", lambda _button, current=item: self._open(current))
            self.actions.append(button)
        for related in item.related:
            if related.removable:
                button = Gtk.Button(label=f"Remove \"{related.record_id}\"")
                button.add_css_class("destructive-action")
                button.set_tooltip_text(f"{related.file}, line {related.line}")
                button.connect("clicked", lambda _button, current=related: self._remove(current))
                self.actions.append(button)

    def _open(self, item):
        self.close()
        self.owner.open_record(item.issue.file, item.issue.record_id)

    def _fix_one(self, item):
        key = (item.issue.file, item.issue.line)
        report = issues_core.apply_fixes(self.owner.data_dir, self.diagnoses, only={key})
        self.owner.reload_from_disk({entry[0] for entry in report.fixed})
        if report.fixed:
            self.reload(f"Fixed {item.issue.record_id or item.issue.file}.")
        else:
            self.reload("; ".join(report.skipped) or "Nothing was changed.")

    def _fix_all(self):
        count = len({(item.issue.file, item.issue.line) for item in self.diagnoses if item.new_line is not None})
        if not count:
            return
        ask_confirm(
            self,
            "Fix all automatic",
            f"Fix {count} app(s) automatically?\nA backup of each changed file is kept in the .backups folder.",
            self._do_fix_all,
        )

    def _do_fix_all(self, confirmed):
        if not confirmed:
            return
        report = issues_core.apply_fixes(self.owner.data_dir, self.diagnoses)
        self.owner.reload_from_disk({entry[0] for entry in report.fixed})
        message = f"Fixed {len(report.fixed)} app(s)."
        if report.skipped:
            message += " Skipped: " + "; ".join(report.skipped)
        self.reload(message)

    def _remove(self, related):
        ask_confirm(
            self,
            "Remove app",
            f"Remove \"{related.record_id}\" from {related.file}?\nA backup of the file is kept in the .backups folder.",
            lambda confirmed, current=related: self._do_remove(current, confirmed),
            destructive=True,
        )

    def _do_remove(self, related, confirmed):
        if not confirmed:
            return
        _ok, message = issues_core.remove_record(self.owner.data_dir, related.file, related.line, related.record_id)
        self.owner.reload_from_disk({related.file})
        self.reload(message)


class LayoutManager(Gtk.Window):
    def __init__(self, owner, initial=False):
        super().__init__()
        self.owner = owner
        self.layout = copy.deepcopy(owner.layout)
        self.set_title("Builder - Catalogue layout")
        self.set_transient_for(owner)
        self.set_modal(True)
        self.set_default_size(760, 620)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        margins(root, 16, 16, 16, 16)
        intro = "Choose which categories are shown and arrange them."
        if initial:
            intro = "Welcome to Builder. All categories are listed below; choose what is visible and how it is ordered."
        root.append(make_label(intro, ["builder-section"], wrap=True))

        self.stack = Gtk.Stack()
        self.stack.set_vexpand(True)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack_switcher = Gtk.StackSwitcher(stack=self.stack)
        self.stack_switcher.set_halign(Gtk.Align.START)
        root.append(self.stack_switcher)

        self.category_list = Gtk.ListBox()
        self.category_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.stack.add_titled(self._scrolled(self.category_list), "categories", "Categories")

        self.subcategory_category = _combo_with_entry(None)
        self.subcategory_category.connect("changed", lambda *_args: self._refresh_subcategories())
        self.subcategory_list = Gtk.ListBox()
        self.subcategory_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.stack.add_titled(self._page_with_selector(self.subcategory_category, self.subcategory_list), "subcategories", "Subcategories")

        self.package_category = _combo_with_entry(None)
        self.package_category.connect("changed", lambda *_args: self._refresh_packages())
        self.package_list = Gtk.ListBox()
        self.package_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.stack.add_titled(self._page_with_selector(self.package_category, self.package_list), "packages", "Packages")

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_args: self.close())
        save = Gtk.Button(label="Save layout")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_args: self._save())
        actions.append(cancel)
        actions.append(save)
        root.append(actions)
        self.set_child(root)

        categories = [item["name"] for item in self.layout.get("categories", [])]
        if categories:
            self.subcategory_category.set_text(categories[0])
            self.package_category.set_text(categories[0])
        self._refresh_categories()
        self._refresh_subcategories()
        self._refresh_packages()

    def _scrolled(self, child):
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(child)
        return scroller

    def _page_with_selector(self, selector, child):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.append(_field("Category", selector))
        page.append(self._scrolled(child))
        return page

    def _items(self, section, category=None):
        return self.layout.get(section, []) if category is None else self.layout.get(section, {}).get(category, [])

    def _row(self, item, section, category=None):
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        margins(box, 7, 7, 8, 8)
        check = Gtk.CheckButton()
        check.set_active(bool(item.get("visible", True)))
        check.set_tooltip_text("Show this item in Builder")
        check.connect("toggled", lambda button, current=item: current.__setitem__("visible", button.get_active()))
        box.append(check)
        if section == "categories":
            label = Gtk.Button(label=str(item.get("name", "")))
            label.set_tooltip_text("Open this category for editing")
            label.connect("clicked", lambda *_args: self._open_category(item))
        else:
            label = make_label(str(item.get("name", "")), ["field-label"])
        label.set_hexpand(True)
        if hasattr(label, "set_ellipsize"):
            label.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(label)
        up = Gtk.Button(label="Raise")
        down = Gtk.Button(label="Lower")
        up.connect("clicked", lambda *_args: self._move(section, category, item, -1))
        down.connect("clicked", lambda *_args: self._move(section, category, item, 1))
        box.append(up)
        box.append(down)
        row.set_child(box)
        return row

    def _rebuild(self, widget, section, category=None):
        clear(widget)
        for item in self._items(section, category):
            widget.append(self._row(item, section, category))

    def _refresh_categories(self):
        self._rebuild(self.category_list, "categories")

    def _refresh_subcategories(self):
        self._rebuild(self.subcategory_list, "subcategories", self.subcategory_category.get_text().strip())

    def _refresh_packages(self):
        self._rebuild(self.package_list, "packages", self.package_category.get_text().strip())

    def _move(self, section, category, item, amount):
        items = self._items(section, category)
        index = items.index(item)
        target = index + amount
        if not 0 <= target < len(items):
            return
        items[index], items[target] = items[target], items[index]
        for order, current in enumerate(items):
            current["order"] = order
            current["raise"] = len(items) - order
        if section == "categories":
            self._refresh_categories()
        elif section == "subcategories":
            self._refresh_subcategories()
        else:
            self._refresh_packages()

    def _open_category(self, item):
        self.owner._select_category(item["name"])
        self.close()

    def _save(self):
        path = save_layout(self.owner.data_dir, self.layout)
        self.owner.layout = self.layout
        self.owner._apply_layout()
        self.owner.status_label.set_text(f"Layout saved to {path.name}.")
        self.close()


class BuilderWindow(Gtk.Window):
    def __init__(self, parent, data_dir):
        super().__init__()
        self.data_dir = Path(data_dir)
        self.catalog = {}
        self.issues = []
        self._original = None
        self._loading = False
        self._alive = True
        self._check_id = 0
        self._live_findings = []
        self._live_entry = None
        self._apt_pending = set()
        self._apt_skip = set()
        self._load_catalog()

        self.set_title("Builder - JSONL editor")
        self._builder_css = install_builder_css()
        if parent is not None:
            self.set_transient_for(parent)
        self.set_default_size(1180, 780)
        set_app_font_size(FONT_CHOICES[1][1])

        header = Gtk.HeaderBar()
        header.set_title_widget(make_label("Builder", ["builder-title"]))
        self.issues_button = Gtk.Button(label="Issues")
        self.issues_button.add_css_class("header-action")
        self.issues_button.connect("clicked", lambda _button: self._open_issues())
        header.pack_start(self.issues_button)
        self.font_dropdown = Gtk.DropDown.new_from_strings([name for name, _ in FONT_CHOICES])
        self.font_dropdown.set_selected(1)
        self.font_dropdown.connect("notify::selected", self._on_font_changed)
        header.pack_end(self.font_dropdown)
        text_size_label = make_label("Text size", ["header-hint"])
        text_size_label.set_margin_start(12)
        header.pack_end(text_size_label)
        self.theme_dropdown = Gtk.DropDown.new_from_strings([name for name, _ in THEMES])
        self.theme_dropdown.connect("notify::selected", self._on_theme_changed)
        header.pack_end(self.theme_dropdown)
        header.pack_end(make_label("Theme", ["header-hint"]))
        self.set_titlebar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        body.add_css_class("builder-shell")
        margins(body, 14, 14, 14, 14)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        left.add_css_class("builder-sidebar")
        left.set_size_request(300, -1)
        left.append(make_label("Category", ["builder-section"]))
        self.category_combo = _combo_with_entry(sorted(self.catalog))
        if self.catalog:
            self.category_combo.set_text(sorted(self.catalog)[0])
        self.category_combo.connect("changed", self._on_category_changed)
        left.append(self.category_combo)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_homogeneous(True)
        new_button = Gtk.Button(label="New app")
        new_button.add_css_class("suggested-action")
        new_button.connect("clicked", lambda _button: self._clear_editor())
        self.delete_button = Gtk.Button(label="Delete")
        self.delete_button.add_css_class("destructive-action")
        self.delete_button.connect("clicked", lambda _button: self._delete_current())
        buttons.append(new_button)
        buttons.append(self.delete_button)
        left.append(buttons)

        self.count_label = make_label("Applications", ["builder-section"])
        self.count_label.set_margin_top(6)
        left.append(self.count_label)
        self.app_list = Gtk.ListBox()
        self.app_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.app_list.connect("row-selected", self._on_app_selected)
        list_scroller = Gtk.ScrolledWindow()
        list_scroller.set_vexpand(True)
        list_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scroller.set_child(self.app_list)
        left.append(list_scroller)

        self.status_label = make_label("", ["dim"], wrap=True)
        self.status_label.add_css_class("builder-status")
        self.status_label.set_max_width_chars(26)
        left.append(self.status_label)

        editor_scroller = Gtk.ScrolledWindow()
        editor_scroller.set_vexpand(True)
        editor_scroller.set_hexpand(True)
        editor_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        editor_scroller.set_child(self._build_editor())

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        right.add_css_class("builder-editor")
        right.set_hexpand(True)
        right.append(editor_scroller)
        right.append(self._build_actions())

        body.append(left)
        body.append(right)
        self.editor_body = body
        self.category_home = self._build_category_home()
        self.set_child(self.category_home)
        self.connect("destroy", lambda *_args: setattr(self, "_alive", False))

        self._apply_layout()
        self._refresh_category_home()
        self._refresh_app_list()
        self._clear_editor()
        self._wire_live()
        self._update_issues_button()

    def _load_catalog(self):
        self.catalog, self.issues = load_catalog(self.data_dir)
        self.layout = load_layout(self.data_dir, self.catalog)

    def _write_category(self, category):
        target = self.data_dir / f"{category}.jsonl"
        if issues_core is not None and target.exists():
            try:
                issues_core.make_backup(self.data_dir, target.name)
            except OSError:
                pass
        saved, message = write_category(self.data_dir, category, self.catalog)
        if not saved:
            self.status_label.set_text(message)
        return saved

    def _current_category(self):
        text = _combo_text(self.category_combo).lower().replace(" ", "_")
        return normalize_category(text)

    def _refresh_app_list(self):
        clear(self.app_list)
        category = self._current_category()
        entries = self.catalog.get(category, [])
        by_id = {str(entry.get("id", "")): entry for entry in entries}
        ordered_ids = visible_order(self.layout, "packages", category)
        ordered_entries = [by_id[app_id] for app_id in ordered_ids if app_id in by_id]
        for entry in ordered_entries:
            row = Gtk.ListBoxRow()
            label = make_label(f"{entry.get('name', '?')}   ({entry.get('id', '?')})")
            label.set_ellipsize(Pango.EllipsizeMode.END)
            margins(label, 8, 8, 10, 10)
            row.set_child(label)
            row.entry = entry
            row.category = category
            self.app_list.append(row)
        self.count_label.set_text(f"Applications ({len(ordered_entries)} shown / {len(entries)} total)")

    def _apply_layout(self):
        current = self._current_category() if hasattr(self, "category_combo") else ""
        categories = visible_order(self.layout, "categories")
        if current not in categories and categories and hasattr(self, "category_combo"):
            self._loading = True
            self.category_combo.set_text(categories[0])
            self._loading = False
        if hasattr(self, "category_combo"):
            self._refresh_app_list()

    def _open_layout_manager(self, initial=False):
        dialog = LayoutManager(self, initial=initial)
        dialog.present()

    def _build_category_home(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        margins(root, 24, 24, 24, 24)
        root.set_vexpand(True)
        root.set_hexpand(True)
        root.append(make_label("Categories", ["builder-section"]))
        root.append(make_label("Choose a category to edit it. Use Raise, Lower, or Pin to manage the display order.", ["dim"], wrap=True))
        self.category_home_list = Gtk.ListBox()
        self.category_home_list.set_selection_mode(Gtk.SelectionMode.NONE)
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_child(self.category_home_list)
        root.append(scroller)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        save = Gtk.Button(label="Save preferences")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_args: self._save_category_home_layout())
        actions.append(save)
        root.append(actions)
        return root

    def _refresh_category_home(self):
        if not hasattr(self, "category_home_list"):
            return
        clear(self.category_home_list)
        for item in self.layout.get("categories", []):
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            margins(box, 8, 8, 8, 8)
            visible = Gtk.CheckButton()
            visible.set_active(bool(item.get("visible", True)))
            visible.set_tooltip_text("Show this category in the catalogue")
            visible.connect("toggled", lambda button, current=item: current.__setitem__("visible", button.get_active()))
            box.append(visible)
            name = Gtk.Button(label=str(item["name"]))
            name.set_hexpand(True)
            name.set_halign(Gtk.Align.FILL)
            name.set_tooltip_text("Open this category for editing")
            name.connect("clicked", lambda *_args, current=item: self._select_category(current["name"]))
            box.append(name)
            raise_button = Gtk.Button(label="Raise")
            lower_button = Gtk.Button(label="Lower")
            pin_button = Gtk.Button(label="Unpin" if item.get("pin", False) else "Pin")
            raise_button.connect("clicked", lambda *_args, current=item: self._move_home_category(current, -1))
            lower_button.connect("clicked", lambda *_args, current=item: self._move_home_category(current, 1))
            pin_button.connect("clicked", lambda *_args, current=item: self._toggle_home_pin(current))
            box.append(raise_button)
            box.append(lower_button)
            box.append(pin_button)
            row.set_child(box)
            self.category_home_list.append(row)

    def _move_home_category(self, item, amount):
        items = self.layout.get("categories", [])
        index = items.index(item)
        target = index + amount
        if not 0 <= target < len(items):
            return
        items[index], items[target] = items[target], items[index]
        for order, current in enumerate(items):
            current["order"] = order
            current["raise"] = len(items) - order
        self._refresh_category_home()
        self._apply_layout()

    def _toggle_home_pin(self, item):
        item["pin"] = not bool(item.get("pin", False))
        items = self.layout.get("categories", [])
        for order, current in enumerate(items):
            current["order"] = order
            current["raise"] = len(items) - order
        self._refresh_category_home()
        self._apply_layout()

    def _save_category_home_layout(self):
        path = save_layout(self.data_dir, self.layout)
        self._apply_layout()
        self.status_label.set_text(f"Layout saved to {path.name}.")

    def _select_category(self, category):
        self.set_child(self.editor_body)
        self._loading = True
        self.category_combo.set_text(category)
        self._loading = False
        self._refresh_app_list()
        self._clear_editor()
        self.status_label.set_text(f"Category selected: {category}. Select a package or press New app.")
        self.present()

    def _on_category_changed(self, *_args):
        if self._loading:
            return
        self._refresh_app_list()
        self._clear_editor()

    def _on_app_selected(self, _listbox, row):
        if row is None or self._loading:
            return
        self._load_entry(row.category, row.entry)

    def _build_editor(self):
        editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        margins(editor, 20, 20, 20, 24)

        self.id_entry = _entry()
        editor.append(_field("ID", self.id_entry))
        self.name_entry = _entry()
        editor.append(_field("Name", self.name_entry))
        self.subcategory_entry = _entry()
        editor.append(_field("Subcategory", self.subcategory_entry))
        self.description_entry = _entry()
        editor.append(_field("Description", self.description_entry))
        self.weight_dropdown = Gtk.DropDown.new_from_strings([title for _, title in WEIGHT_CHOICES])
        self.weight_dropdown.set_halign(Gtk.Align.START)
        editor.append(_field("Weight", self.weight_dropdown))
        self.license_combo = _combo_with_entry(None)
        editor.append(_field("License", self.license_combo))
        self.image_entry = _entry()
        editor.append(_field("Image", self.image_entry))

        editor.append(Gtk.Separator())
        editor.append(make_label("Install sources", ["builder-section"]))
        self.sources = {}
        for manager in MANAGERS:
            block, widgets = _source_block(manager, DISPLAY_NAMES.get(manager, manager.upper()))
            editor.append(block)
            self.sources[manager] = widgets

        editor.append(Gtk.Separator())
        editor.append(make_label("GitHub", ["builder-section"]))
        self.github_repository = _entry()
        editor.append(_field("GitHub repository", self.github_repository))
        self.github_url = _entry()
        editor.append(_field("GitHub download URL", self.github_url))
        self.github_sources = {}
        for manager in MANAGERS:
            block, widgets = _source_block(manager, f"GitHub {DISPLAY_NAMES.get(manager, manager.upper())}", with_package=False)
            self.github_sources[manager] = widgets
            editor.append(block)

        editor.append(Gtk.Separator())
        editor.append(make_label("Details", ["builder-section"]))
        self.long_description = _text_view(96)
        editor.append(_field("Long description", _text_box(self.long_description)))
        requirement_box, self.requirements = _requirements_block()
        editor.append(requirement_box)

        editor.append(Gtk.Separator())
        editor.append(make_label("Alternative versions", ["builder-section"]))
        self.alt_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        editor.append(self.alt_container)
        self.alt_versions = []
        add_alt = Gtk.Button(label="Add alternative version")
        add_alt.set_halign(Gtk.Align.START)
        add_alt.connect("clicked", lambda _button: self._add_alt_version())
        editor.append(add_alt)
        return editor

    def _build_actions(self):
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.add_css_class("builder-actions")
        clear_button = Gtk.Button(label="Clear form")
        clear_button.connect("clicked", lambda _button: self._clear_editor())
        self.live_label = make_label("", ["dim"], wrap=True)
        self.live_label.set_hexpand(True)
        self.live_label.set_max_width_chars(80)
        self.live_label.set_margin_start(10)
        self.live_label.set_margin_end(10)
        spacer = self.live_label
        save_button = Gtk.Button(label="Save to jsonl")
        save_button.add_css_class("suggested-action")
        save_button.add_css_class("builder-primary")
        save_button.connect("clicked", lambda _button: self._save())
        actions.append(clear_button)
        actions.append(spacer)
        actions.append(save_button)
        return actions

    def _add_alt_version(self):
        block = _alt_version_block(self._remove_alt_version)
        self._watch_alt(block)
        self.alt_versions.append(block)
        self.alt_container.append(block["container"])

    def _remove_alt_version(self, container):
        self.alt_versions = [block for block in self.alt_versions if block["container"] is not container]
        self.alt_container.remove(container)
        self._schedule_check()

    def _clear_editor(self):
        self._loading = True
        self._original = None
        self.id_entry.set_text("")
        self.name_entry.set_text("")
        self.license_combo.set_text("")
        for manager in MANAGERS:
            self.sources[manager]["package"].set_text("")
            self.sources[manager]["commands"].get_buffer().set_text("")
        self.subcategory_entry.set_text("")
        self.description_entry.set_text("")
        self.weight_dropdown.set_selected(0)
        self.image_entry.set_text("")
        self.long_description.get_buffer().set_text("")
        self.github_repository.set_text("")
        self.github_url.set_text("")
        for manager in MANAGERS:
            self.github_sources[manager]["commands"].get_buffer().set_text("")
        for level in ("min", "recommended"):
            for key in REQUIREMENT_KEYS:
                self.requirements[level][key].set_text("")
        for block in list(self.alt_versions):
            self.alt_container.remove(block["container"])
        self.alt_versions = []
        self._loading = False
        self._cancel_check()
        self.live_label.set_text("")
        self.live_label.remove_css_class("live-ok")
        self.live_label.remove_css_class("live-bad")
        self.live_label.set_tooltip_text(None)
        self.status_label.set_text("New application: fill the required fields, then Save.")

    def _load_entry(self, category, entry):
        self._loading = True
        self._original = (category, str(entry.get("id", "")))
        if self.category_combo.get_text().strip() != category:
            self.category_combo.set_text(category)
        self.id_entry.set_text(str(entry.get("id", "")))
        self.name_entry.set_text(str(entry.get("name", "")))
        self.license_combo.set_text(str(entry.get("license", "")))

        install_sources = entry.get("install_sources")
        install_sources = install_sources if isinstance(install_sources, dict) else {}
        for manager in MANAGERS:
            block = install_sources.get(manager)
            block = block if isinstance(block, dict) else {}
            self.sources[manager]["package"].set_text(str(block.get("package", "")))
            self.sources[manager]["commands"].get_buffer().set_text("\n".join(block.get("commands", [])))

        self.subcategory_entry.set_text(str(entry.get("subcategory", "")))
        self.description_entry.set_text(str(entry.get("description", "")))
        weight = str(entry.get("weight", ""))
        index = next((i for i, (value, _) in enumerate(WEIGHT_CHOICES) if value == weight), 0)
        self.weight_dropdown.set_selected(index)
        self.image_entry.set_text(str(entry.get("image", "")))

        details = entry.get("details")
        details = details if isinstance(details, dict) else {}
        self.long_description.get_buffer().set_text(str(details.get("long_description", "")))
        _fill_requirements(self.requirements, details)

        github = install_sources.get("github")
        github = github if isinstance(github, dict) else {}
        self.github_repository.set_text(str(github.get("repository", "")))
        self.github_url.set_text(str(github.get("download_url", "")))
        for manager in MANAGERS:
            block = github.get(manager)
            block = block if isinstance(block, dict) else {}
            self.github_sources[manager]["commands"].get_buffer().set_text("\n".join(block.get("commands", [])))

        for block in list(self.alt_versions):
            self.alt_container.remove(block["container"])
        self.alt_versions = []
        for item in entry.get("alt_versions") or []:
            if not isinstance(item, dict):
                continue
            alt = _alt_version_block(self._remove_alt_version)
            self._watch_alt(alt)
            self.alt_versions.append(alt)
            self.alt_container.append(alt["container"])
            alt["version"].set_text(str(item.get("version", "")))
            version_sources = item.get("install_sources")
            version_sources = version_sources if isinstance(version_sources, dict) else {}
            for manager in MANAGERS:
                block = version_sources.get(manager)
                block = block if isinstance(block, dict) else {}
                alt["sources"][manager]["package"].set_text(str(block.get("package", "")))
                alt["sources"][manager]["commands"].get_buffer().set_text("\n".join(block.get("commands", [])))
            item_details = item.get("details")
            _fill_requirements(alt["requirements"], item_details if isinstance(item_details, dict) else {})

        self._loading = False
        self.status_label.set_text(f"Editing {entry.get('name')} ({entry.get('id')}) from {category}.jsonl")
        self._schedule_check()

    def _on_font_changed(self, *_args):
        index = self.font_dropdown.get_selected()
        if 0 <= index < len(FONT_CHOICES):
            set_app_font_size(FONT_CHOICES[index][1])

    def _on_theme_changed(self, *_args):
        index = self.theme_dropdown.get_selected()
        if 0 <= index < len(THEMES) and _theme_provider is not None:
            _theme_provider.load_from_data(THEMES[index][1].encode())

    def _delete_current(self):
        row = self.app_list.get_selected_row()
        if row is None:
            show_message(self, "Delete", "Select an application in the list first.")
            return
        name = row.entry.get("name", row.entry.get("id", "?"))
        ask_confirm(
            self,
            "Delete application",
            f"Delete '{name}' from {row.category}.jsonl?",
            lambda confirmed: self._do_delete(row.category, row.entry, confirmed),
            destructive=True,
        )

    def _do_delete(self, category, entry, confirmed):
        if not confirmed:
            return
        app_id = str(entry.get("id", ""))
        self.catalog[category] = [
            item for item in self.catalog.get(category, []) if str(item.get("id", "")) != app_id
        ]
        self._write_category(category)
        if self._original == (category, app_id):
            self._clear_editor()
        self._refresh_app_list()
        self.status_label.set_text(f"Deleted {app_id} from {category}.jsonl")
        self._update_issues_button()

    def _original_entry(self):
        if self._original is None:
            return None
        category, app_id = self._original
        for item in self.catalog.get(category, []):
            if str(item.get("id", "")) == app_id:
                return item
        return None

    def _build_entry(self):
        errors = []
        category = self._current_category()
        if not category:
            errors.append("Category is required: pick an existing one or type a new name.")
        name = self.name_entry.get_text().strip()
        if not name:
            errors.append("Name is required.")
        app_id = self.id_entry.get_text().strip() or name.lower().replace(" ", "_")
        app_id = normalize_id(app_id)
        if not app_id:
            errors.append("ID is required (or fill the name so it can be generated).")
        license_name = _combo_text(self.license_combo)
        if not license_name:
            errors.append("License is required, e.g. GPL-3.0-or-later.")

        sources = {}
        for manager in MANAGERS:
            commands = commands_from_text(_text_view_text(self.sources[manager]["commands"]))
            if commands:
                sources[manager] = {
                    "package": self.sources[manager]["package"].get_text().strip(),
                    "commands": commands,
                }

        github = {}
        repository = self.github_repository.get_text().strip()
        download_url = self.github_url.get_text().strip()
        for manager in MANAGERS:
            commands = commands_from_text(_text_view_text(self.github_sources[manager]["commands"]))
            if commands:
                github[manager] = {"package": "", "commands": commands}
        if repository:
            github["repository"] = repository
        if download_url:
            github["download_url"] = download_url
        if github:
            sources["github"] = github

        if not sources:
            errors.append("At least one install source needs commands (APT, DNF, Pacman or GitHub).")

        requirements = _requirements_from(self.requirements)
        details = {
            "long_description": _text_view_text(self.long_description).strip(),
            "min": requirements["min"],
            "recommended": requirements["recommended"],
        }

        original = self._original_entry()
        original_alts = {}
        if original is not None:
            for item in original.get("alt_versions") or []:
                if isinstance(item, dict):
                    original_alts[str(item.get("version", ""))] = item

        alt_versions = []
        for block in self.alt_versions:
            version_name = block["version"].get_text().strip()
            version_sources = {}
            for manager in MANAGERS:
                commands = commands_from_text(_text_view_text(block["sources"][manager]["commands"]))
                if commands:
                    version_sources[manager] = {
                        "package": block["sources"][manager]["package"].get_text().strip(),
                        "commands": commands,
                    }
            if not version_name:
                errors.append("An alternative version is missing its version name.")
                continue
            if not version_sources:
                errors.append(f"Version {version_name}: at least one install command is required.")
                continue
            alt = {"version": version_name, "install_sources": version_sources}
            version_requirements = _requirements_from(block["requirements"])
            version_has_requirements = not requirements_are_empty(
                version_requirements["min"]
            ) or not requirements_are_empty(version_requirements["recommended"])
            if version_has_requirements:
                alt["details"] = {
                    "long_description": "",
                    "min": version_requirements["min"],
                    "recommended": version_requirements["recommended"],
                }
            source_alt = original_alts.get(version_name)
            if source_alt is not None:
                old_details = source_alt.get("details") if isinstance(source_alt.get("details"), dict) else {}
                long_text = old_details.get("long_description", "")
                if long_text:
                    if "details" not in alt:
                        alt["details"] = {
                            "long_description": "",
                            "min": version_requirements["min"],
                            "recommended": version_requirements["recommended"],
                        }
                    alt["details"]["long_description"] = long_text
                for key, value in source_alt.items():
                    if key not in ("version", "install_sources", "details"):
                        alt[key] = value
            alt_versions.append(alt)

        duplicate_category = duplicate_id(self.catalog, app_id, self._original)
        if duplicate_category:
            errors.append(f"ID '{app_id}' already exists in {duplicate_category}.jsonl.")

        entry = {
            "schema_version": 1,
            "id": app_id,
            "name": name,
            "category": category,
            "subcategory": self.subcategory_entry.get_text().strip(),
            "description": self.description_entry.get_text().strip(),
            "weight": WEIGHT_CHOICES[self.weight_dropdown.get_selected()][0],
            "license": license_name,
            "install_sources": sources,
            "details": details,
            "alt_versions": alt_versions,
        }
        image = self.image_entry.get_text().strip()
        if image:
            entry["image"] = image


        if original is not None:
            for key, value in original.items():
                if key not in MANAGED_KEYS:
                    entry[key] = value
            if issues_core is not None:
                issues_core.reorder(entry)
        return entry, errors

    def _with_softhub_problems(self, entry, errors):
        if issues_core is None:
            return errors
        merged = list(errors)
        stem = entry["category"] or "category"
        covered = ("Name", "License", "Install commands (APT, DNF, Pacman or GitHub)")
        for finding in issues_core.check_entry(entry, stem, self.catalog, self._original):
            if finding.level == "problem":
                text = finding.text + (" " + finding.detail if finding.detail else "")
            elif finding.level == "missing" and finding.text not in covered:
                text = f"{finding.text} is required." + (" " + finding.detail if finding.detail else "")
            else:
                continue
            if text not in merged:
                merged.append(text)
        return merged

    def _save(self):
        entry, errors = self._build_entry()
        errors = self._with_softhub_problems(entry, errors)
        if errors:
            show_message(self, "Cannot save", "\n".join(f"\u2022  {error}" for error in errors))
            return
        category = entry["category"]
        app_id = entry["id"]
        name = entry["name"]
        old_category = self._original[0] if self._original else None
        if self._original is not None and old_category in self.catalog:
            self.catalog[old_category] = [
                item
                for item in self.catalog[old_category]
                if str(item.get("id", "")) != self._original[1]
            ]
        self.catalog.setdefault(category, []).append(entry)
        self._write_category(category)
        if old_category and old_category != category and old_category in self.catalog:
            self._write_category(old_category)

        self.layout = load_layout(self.data_dir, self.catalog)
        save_layout(self.data_dir, self.layout)

        self._original = (category, app_id)
        self._refresh_app_list()
        self.app_list.select_row(None)
        message = f"Saved {name} to {category}.jsonl ({len(self.catalog[category])} applications)."
        if self.issues:
            message += f"  Warning: {len(self.issues)} broken line(s) elsewhere."
        self.status_label.set_text(message)
        self._update_issues_button()



    def _watch(self, widget):
        if isinstance(widget, Gtk.TextView):
            widget.get_buffer().connect("changed", self._on_field_changed)
        elif isinstance(widget, Gtk.Editable):
            widget.connect("changed", self._on_field_changed)
        elif isinstance(widget, Gtk.DropDown):
            widget.connect("notify::selected", self._on_field_changed)

    def _watch_alt(self, block):
        self._watch(block["version"])
        for manager in MANAGERS:
            self._watch(block["sources"][manager]["package"])
            self._watch(block["sources"][manager]["commands"])

    def _wire_live(self):
        for widget in (
            self.id_entry,
            self.name_entry,
            self.subcategory_entry,
            self.description_entry,
            self.weight_dropdown,
            self.license_combo,
            self.image_entry,
            self.github_repository,
            self.github_url,
            self.category_combo,
        ):
            self._watch(widget)
        for manager in MANAGERS:
            self._watch(self.sources[manager]["package"])
            self._watch(self.sources[manager]["commands"])
            self._watch(self.github_sources[manager]["commands"])

    def _on_field_changed(self, *_args):
        if self._loading:
            return
        self._schedule_check()

    def _cancel_check(self):
        if self._check_id:
            GLib.source_remove(self._check_id)
            self._check_id = 0

    def _schedule_check(self):
        if issues_core is None:
            return
        self._cancel_check()
        self._check_id = GLib.timeout_add(450, self._run_check)

    def _run_check(self):
        self._check_id = 0
        if not self._alive or self._loading:
            return False
        if not self.name_entry.get_text().strip() and not self.id_entry.get_text().strip():
            self._live_findings = []
            self.live_label.set_text("")
            self.live_label.remove_css_class("live-ok")
            self.live_label.remove_css_class("live-bad")
            self.live_label.set_tooltip_text(None)
            return False
        entry, errors = self._build_entry()
        self._live_entry = entry
        findings = []
        for error in errors:
            if error.startswith(("Name is required", "ID is required", "License is required", "At least one install source")):
                continue
            if error.startswith("Category is required"):
                findings.append(issues_core.Finding("missing", "Category"))
            elif error.startswith("An alternative version is missing its version name"):
                findings.append(issues_core.Finding("missing", "Version name of an alternative version"))
            else:
                findings.append(issues_core.Finding("problem", error))
        stem = entry["category"] or "category"
        findings.extend(issues_core.check_entry(entry, stem, self.catalog, self._original))
        self._live_findings = findings
        self._start_apt_lookup(entry)
        self._render_live()
        return False

    def _start_apt_lookup(self, entry):
        if not issues_core.shutil.which("apt-cache"):
            return
        pending = [
            name
            for name in issues_core.apt_packages_of(entry)[:3]
            if name not in issues_core.APT_CACHE and name not in self._apt_pending and name not in self._apt_skip
        ]
        if not pending:
            return
        self._apt_pending.update(pending)

        def work():
            skipped = [name for name in pending if issues_core.apt_lookup(name) is None]
            GLib.idle_add(self._after_apt, pending, skipped)

        threading.Thread(target=work, daemon=True).start()

    def _after_apt(self, names, skipped):
        for name in names:
            self._apt_pending.discard(name)
        self._apt_skip.update(skipped)
        if self._alive and self._live_entry is not None:
            self._render_live()
        return False

    def _apt_lines(self):
        lines = []
        if self._live_entry is None:
            return lines
        for name in issues_core.apt_packages_of(self._live_entry)[:3]:
            found = issues_core.APT_CACHE.get(name)
            if not found:
                continue
            if found["state"] == "found":
                lines.append(f'APT: "{name}" found (version {found["version"]}).')
            else:
                text = f'APT: "{name}" was not found on this computer.'
                if found["similar"]:
                    text += " Similar: " + ", ".join(found["similar"]) + "."
                lines.append(text)
        return lines

    def _render_live(self):
        findings = self._live_findings
        missing = [item.text for item in findings if item.level == "missing"]
        problems = [item for item in findings if item.level == "problem"]
        notes = [item for item in findings if item.level == "note"]
        lines = []
        if missing:
            lines.append("Still needed: " + ", ".join(missing))
        for item in problems[:3]:
            lines.append(item.text)
        if len(problems) > 3:
            lines.append(f"(+{len(problems) - 3} more problems)")
        bad = bool(missing or problems)
        if not bad:
            lines.append("Looks good: softhub will accept this app.")
        for item in notes[:2]:
            lines.append(item.text)
        lines.extend(self._apt_lines())
        self.live_label.set_text("\n".join(lines))
        self.live_label.remove_css_class("live-ok")
        self.live_label.remove_css_class("live-bad")
        self.live_label.add_css_class("live-bad" if bad else "live-ok")
        details = []
        for item in findings:
            details.append(item.text + (f"\n    {item.detail}" if item.detail else ""))
        self.live_label.set_tooltip_text("\n".join(details) if details else None)

    def _update_issues_button(self):
        if issues_core is None:
            self.issues_button.set_visible(False)
            return
        try:
            count = len(issues_core.scan(self.data_dir).issues)
        except Exception:
            count = 0
        self.issues_button.set_label(f"Issues ({count})")

    def _open_issues(self):
        if issues_core is None:
            show_message(self, "Issues", "The issues checker is not available: issues_core.py was not found next to softhub.py.")
            return
        IssuesDialog(self).present()

    def reload_from_disk(self, files=None):
        self._load_catalog()
        self._refresh_app_list()
        if self._original and (files is None or f"{self._original[0]}.jsonl" in files):
            self._clear_editor()
        self._update_issues_button()

    def open_record(self, file, record_id):
        category = Path(file).stem
        self.category_combo.set_text(category)
        self._refresh_app_list()
        index = 0
        while True:
            row = self.app_list.get_row_at_index(index)
            if row is None:
                break
            if str(row.entry.get("id", "")) == record_id:
                self.app_list.select_row(row)
                break
            index += 1
        self.present()


def _run_standalone():
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
    application = Gtk.Application(application_id="org.mainmenu.builder")

    def on_activate(application):
        window = BuilderWindow(None, data_dir)
        window.set_application(application)
        window.present()

    application.connect("activate", on_activate)
    application.run(None)


if __name__ == "__main__":
    _run_standalone()
