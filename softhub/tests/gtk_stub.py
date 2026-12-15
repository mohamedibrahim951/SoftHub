import sys
import types


class _Member(str):
    def __call__(self, *args, **kwargs):
        return Widget()


class _Meta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Member(name)


class Widget(metaclass=_Meta):
    def __init__(self, *args, **kwargs):
        self._text = ""
        self._active = False
        self._buffer = None
        self._selected = 0

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def method(*args, **kwargs):
            return None

        return method

    def get_first_child(self):
        return None

    def get_next_sibling(self):
        return None

    def get_selected(self):
        return 0

    def set_selected(self, value):
        self._selected = int(value)

    def get_selected_row(self):
        return None

    def get_active(self):
        return self._active

    def set_active(self, value):
        self._active = bool(value)

    def get_text(self, *args):
        return self._text

    def set_text(self, text, *args):
        self._text = text

    def get_bounds(self):
        return (None, None)

    def set_label(self, text):
        self._text = text

    def get_buffer(self):
        if self._buffer is None:
            self._buffer = Widget()
        return self._buffer

    def get_end_iter(self):
        return None

    def connect(self, *args, **kwargs):
        return 0


class _GtkModule(types.ModuleType):
    def __init__(self, name):
        super().__init__(name)
        self._classes = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name not in self._classes:
            self._classes[name] = _Meta(name, (Widget,), {})
        return self._classes[name]


class _GLib(types.ModuleType):
    def idle_add(self, func, *args):
        func(*args)
        return 1

    def timeout_add(self, interval, func, *args):
        return 1


def install():
    gi = types.ModuleType("gi")
    gi.require_version = lambda *args, **kwargs: None
    repository = types.ModuleType("gi.repository")
    repository.Gtk = _GtkModule("Gtk")
    repository.Gio = _GtkModule("Gio")
    repository.Gdk = _GtkModule("Gdk")
    repository.Pango = _GtkModule("Pango")
    repository.GLib = _GLib("GLib")
    gi.repository = repository
    sys.modules["gi"] = gi
    sys.modules["gi.repository"] = repository
