import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from ui.helpers import make_label, margins


def ask_source(parent, app_name, sources, callback):
    window = Gtk.Window()
    window.set_title("Installation Source")
    window.set_transient_for(parent)
    window.set_modal(True)
    window.set_default_size(420, -1)
    window.set_resizable(False)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    margins(box, 20, 20, 20, 20)
    box.append(make_label(f"Choose how to install {app_name}", ["section-title"], wrap=True))

    group_leader = None
    buttons = []
    for index, source in enumerate(sources):
        button = Gtk.CheckButton(label=source.label)
        if group_leader is None:
            group_leader = button
            button.set_active(True)
        else:
            button.set_group(group_leader)
        buttons.append((button, source))
        box.append(button)

    state = {"done": False}

    def finish(source):
        if state["done"]:
            return
        state["done"] = True
        window.close()
        callback(source)

    def on_ok(_button):
        chosen = next((source for button, source in buttons if button.get_active()), None)
        finish(chosen)

    def on_skip(_button):
        finish(None)

    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    row.set_halign(Gtk.Align.END)
    skip = Gtk.Button(label="Skip")
    skip.connect("clicked", on_skip)
    ok = Gtk.Button(label="Install")
    ok.add_css_class("suggested-action")
    ok.connect("clicked", on_ok)
    row.append(skip)
    row.append(ok)
    box.append(row)

    window.connect("close-request", lambda _w: (finish(None), False)[1])
    window.set_child(box)
    window.present()
