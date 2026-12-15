import threading

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk


def clear(container):
    child = container.get_first_child()
    while child is not None:
        following = child.get_next_sibling()
        container.remove(child)
        child = following


def margins(widget, top=0, bottom=0, start=0, end=0):
    widget.set_margin_top(top)
    widget.set_margin_bottom(bottom)
    widget.set_margin_start(start)
    widget.set_margin_end(end)


def make_label(text, classes=(), wrap=False):
    label = Gtk.Label(label=text)
    label.set_xalign(0.0)
    if wrap:
        label.set_wrap(True)
        label.set_max_width_chars(70)
    for name in classes:
        label.add_css_class(name)
    return label


def make_lamp(state):
    lamp = Gtk.Box()
    lamp.set_size_request(14, 14)
    lamp.set_valign(Gtk.Align.CENTER)
    lamp.set_halign(Gtk.Align.CENTER)
    lamp.add_css_class("lamp")
    lamp.add_css_class(f"lamp-{state}")
    return lamp


def call_later(func, *args):
    def runner():
        func(*args)
        return False

    GLib.idle_add(runner)


def run_async(work, done):
    def target():
        try:
            result = work()
            error = None
        except Exception as exc:
            result = None
            error = exc
        call_later(done, result, error)

    threading.Thread(target=target, daemon=True).start()
