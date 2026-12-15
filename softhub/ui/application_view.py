import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from core.search_engine import interface_of
from ui.helpers import clear, make_label, margins

INTERFACE_LABELS = {"gui": "GUI", "tui": "TUI", "cli": "CLI", "web": "Web"}
INTERFACE_TOOLTIPS = {
    "gui": "GUI: normal windows and mouse, easy for everyone",
    "tui": "TUI: runs inside the terminal, keyboard only",
    "cli": "CLI: commands you type in a terminal",
    "web": "Web: open it in your browser",
}
INTERFACE_NOTES = {
    "gui": "GUI - normal windows and mouse, easy for everyone",
    "tui": "TUI - runs inside the terminal, keyboard only",
    "cli": "CLI - commands you type in a terminal",
    "web": "Web - open it in your browser",
}


def interface_badge(data):
    value = interface_of(data)
    if value is None:
        return None
    badge = make_label(INTERFACE_LABELS[value], ["badge", f"badge-{value}"])
    badge.set_tooltip_text(INTERFACE_TOOLTIPS[value])
    badge.set_valign(Gtk.Align.CENTER)
    return badge


def interface_note(value):
    return INTERFACE_NOTES.get(value, "-")


class ApplicationList(Gtk.ScrolledWindow):
    def __init__(self):
        super().__init__()
        self.set_vexpand(True)
        self.set_hexpand(True)
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("app-list")
        self.set_child(self.listbox)

    def populate(self, records, selected, is_available, unavailable_note, on_toggle, on_details, on_context=None):
        clear(self.listbox)
        for record in records:
            row = self._row(record, record.id in selected, is_available(record), unavailable_note, on_toggle, on_details)
            if on_context is not None:
                gesture = Gtk.GestureClick()
                gesture.set_button(3)
                gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
                gesture.connect("pressed", lambda _gesture, _count, x, y, current=record, target=row: on_context(current, target, x, y))
                row.add_controller(gesture)
            self.listbox.append(row)

    def _row(self, record, checked, available, note, on_toggle, on_details):
        row = Gtk.ListBoxRow()
        row.set_activatable(False)

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        margins(box, 10, 10, 14, 14)

        check = Gtk.CheckButton()
        check.set_active(checked and available)
        check.set_sensitive(available)
        check.set_valign(Gtk.Align.CENTER)
        check.connect("toggled", lambda button: on_toggle(record.id, button.get_active()))

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)
        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = record.name if available else f"{record.name} ({note})"
        title_row.append(make_label(title, ["app-name"]))
        badge = interface_badge(record.data)
        if badge is not None:
            title_row.append(badge)
        text.append(title_row)
        description = record.data.get("description") or ""
        if description:
            text.append(make_label(description, ["app-desc"], wrap=True))

        details = Gtk.Button(label="More Details")
        details.set_valign(Gtk.Align.CENTER)
        details.connect("clicked", lambda _button: on_details(record))

        box.append(check)
        box.append(text)
        box.append(details)
        if not available:
            row.add_css_class("unavailable")
        row.set_child(box)
        return row
