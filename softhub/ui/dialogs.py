import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from ui.helpers import make_label, margins


def _window(parent, title, width=440):
    window = Gtk.Window()
    window.set_title(title)
    window.set_transient_for(parent)
    window.set_modal(True)
    window.set_default_size(width, -1)
    window.set_resizable(False)
    return window


def _buttons(window, entries):
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    row.set_halign(Gtk.Align.END)
    for label, callback, css in entries:
        button = Gtk.Button(label=label)
        if css:
            button.add_css_class(css)

        def clicked(_button, action=callback):
            window.close()
            if action:
                action()

        button.connect("clicked", clicked)
        row.append(button)
    return row


def show_message(parent, title, text):
    window = _window(parent, title)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
    margins(box, 20, 20, 20, 20)
    box.append(make_label(text, wrap=True))
    box.append(_buttons(window, [("OK", None, "suggested-action")]))
    window.set_child(box)
    window.present()


def ask_confirm(parent, title, text, callback):
    """Yes/No question. Calls callback(True) on confirm, callback(False) on cancel."""
    window = _window(parent, title, 480)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
    margins(box, 20, 20, 20, 20)
    label = make_label(text, wrap=True)
    label.set_max_width_chars(60)
    box.append(label)
    box.append(_buttons(window, [
        ("Cancel", lambda: callback(False), None),
        ("Install", lambda: callback(True), "suggested-action"),
    ]))
    window.set_child(box)
    window.present()


def ask_password(parent, title, callback):
    """Masked password prompt. Calls callback(password) on continue, callback(None) if cancelled."""
    window = _window(parent, title)

    def submit():
        text = entry.get_text()
        window.close()
        callback(text if text else None)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
    margins(box, 20, 20, 20, 20)
    box.append(make_label("Enter your password to authorize the installation:", wrap=True))
    entry = Gtk.PasswordEntry()
    entry.set_show_peek_icon(True)
    entry.set_hexpand(True)
    entry.connect("activate", lambda _entry: submit())
    box.append(entry)
    box.append(_buttons(window, [
        ("Cancel", lambda: callback(None), None),
        ("Continue", submit, "suggested-action"),
    ]))
    window.set_child(box)
    entry.grab_focus()
    window.present()


def ask_install_order(parent, tasks, callback):
    """Ask how selected installations should be scheduled.

    callback(mode, ordered_ids) is called with one of parallel, small_first,
    large_first or custom. The manual list can be moved with Raise/Lower.
    """
    window = _window(parent, "Installation order", 560)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    margins(box, 18, 18, 18, 18)
    box.append(make_label("Choose how selected applications should be installed:", wrap=True))

    choices = ["One by one (selected order)", "Parallel", "Smallest first", "Largest first", "Choose order"]
    dropdown = Gtk.DropDown.new_from_strings(choices)
    box.append(dropdown)

    ordered = list(tasks)
    listbox = Gtk.ListBox()
    listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
    listbox.set_vexpand(True)
    scroller = Gtk.ScrolledWindow()
    scroller.set_min_content_height(180)
    scroller.set_child(listbox)
    box.append(listbox)
    box.append(scroller)

    controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    raise_button = Gtk.Button(label="Raise")
    lower_button = Gtk.Button(label="Lower")
    controls.append(raise_button)
    controls.append(lower_button)
    box.append(controls)

    def rebuild(selected=0):
        child = listbox.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            listbox.remove(child)
            child = next_child
        for index, task in enumerate(ordered):
            row = Gtk.ListBoxRow()
            row.task_index = index
            row.set_child(make_label(f"{task.name}  ({task.size_mb:g} MB)" if task.size_mb is not None else task.name))
            listbox.append(row)
        rows = listbox.get_first_child()
        for _ in range(selected):
            if rows is not None:
                rows = rows.get_next_sibling()
        if rows is not None:
            listbox.select_row(rows)

    def move(delta):
        row = listbox.get_selected_row()
        if row is None:
            return
        index = getattr(row, "task_index", -1)
        target = index + delta
        if not 0 <= target < len(ordered):
            return
        ordered[index], ordered[target] = ordered[target], ordered[index]
        rebuild(target)

    raise_button.connect("clicked", lambda _button: move(-1))
    lower_button.connect("clicked", lambda _button: move(1))
    rebuild()

    def accept():
        mode = {0: "original", 1: "parallel", 2: "small_first", 3: "large_first", 4: "custom"}.get(dropdown.get_selected(), "original")
        callback(mode, [task.app_id for task in ordered])

    box.append(_buttons(window, [("Cancel", None, None), ("Continue", accept, "suggested-action")]))
    window.set_child(box)
    window.present()


def ask_order_position(parent, title, description, position, maximum, callback):
    window = _window(parent, title, 420)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    margins(box, 18, 18, 18, 18)
    box.append(make_label(description, wrap=True))
    entry = Gtk.Entry()
    entry.set_text(str(position))
    entry.set_placeholder_text(f"1 to {maximum}")
    if hasattr(entry, "set_input_purpose"):
        entry.set_input_purpose(Gtk.InputPurpose.DIGITS)
    box.append(entry)
    error = make_label("", ["dim"], wrap=True)
    box.append(error)

    def submit():
        raw = entry.get_text().strip()
        try:
            value = int(raw)
        except ValueError:
            error.set_text("Enter a whole number.")
            return
        if not 1 <= value <= maximum:
            error.set_text(f"Choose a position from 1 to {maximum}.")
            return
        window.close()
        callback(value - 1)

    buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    buttons.set_halign(Gtk.Align.END)
    cancel = Gtk.Button(label="Cancel")
    cancel.connect("clicked", lambda _button: window.close())
    apply_button = Gtk.Button(label="Apply")
    apply_button.add_css_class("suggested-action")
    apply_button.connect("clicked", submit)
    buttons.append(cancel)
    buttons.append(apply_button)
    box.append(buttons)
    entry.connect("activate", lambda _entry: submit())
    window.set_child(box)
    entry.grab_focus()
    window.present()
