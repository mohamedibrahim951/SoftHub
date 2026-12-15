import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from ui.helpers import make_label, margins


class ProgressWindow(Gtk.Window):
    def __init__(self, parent, title, on_cancel=None):
        super().__init__()
        self.set_title(title)
        self.set_transient_for(parent)
        # Not modal on purpose: the main window stays usable while the
        # installation runs in the background.
        self.set_default_size(760, 520)
        self._running = True
        self._on_cancel = on_cancel
        self._download_total = None

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        margins(box, 18, 18, 18, 18)

        self.status = make_label("Starting", ["section-title"])
        self.bar = Gtk.ProgressBar()
        self.buffer = Gtk.TextBuffer()
        self.view = Gtk.TextView.new_with_buffer(self.buffer)
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.view.add_css_class("log-view")

        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_child(self.view)

        self.summary = make_label("", wrap=True)
        self.close_button = Gtk.Button(label="Close")
        self.close_button.set_sensitive(False)
        self.close_button.connect("clicked", lambda _b: self.close())
        self.cancel_button = Gtk.Button(label="Cancel")
        self.cancel_button.add_css_class("destructive-action")
        self.cancel_button.connect("clicked", self._on_cancel_clicked)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        buttons.set_halign(Gtk.Align.END)
        buttons.append(self.cancel_button)
        buttons.append(self.close_button)

        box.append(self.status)
        box.append(self.bar)
        box.append(scroller)
        box.append(self.summary)
        box.append(buttons)
        self.set_child(box)

        self.connect("close-request", self._on_close_request)
        self._pulse_id = GLib.timeout_add(120, self._pulse)

    def _on_cancel_clicked(self, _button):
        self.append("\n[Cancel requested, stopping...]\n")
        self.cancel_button.set_sensitive(False)
        if self._on_cancel:
            self._on_cancel()

    def _on_close_request(self, _window):
        # While the installation runs, use Cancel to stop it.
        return self._running

    def _pulse(self):
        if not self._running:
            return False
        self.bar.pulse()
        return True

    def set_hint(self, text):
        self.summary.set_text(text)

    def begin(self, text):
        self.status.set_text(text)

    def begin_download(self, total_mb):
        self._download_total = total_mb if total_mb and total_mb > 0 else None
        self.bar.set_fraction(0.0)

    def update_download(self, downloaded_mb, current_package=""):
        if self._download_total:
            self.bar.set_fraction(min(1.0, max(0.0, downloaded_mb / self._download_total)))
            text = f"Downloading packages: {downloaded_mb:.1f} MB / {self._download_total:.1f} MB"
            if current_package:
                text += f"\nCurrent package: {current_package}"
            self.summary.set_text(text)

    def append(self, text):
        self.buffer.insert(self.buffer.get_end_iter(), text)
        mark = self.buffer.create_mark(None, self.buffer.get_end_iter(), False)
        self.view.scroll_to_mark(mark, 0.0, False, 0.0, 0.0)
        self.buffer.delete_mark(mark)

    def finish(self, status, summary_lines):
        self._running = False
        self.bar.set_fraction(1.0)
        self.status.set_text(status)
        self.summary.set_text("\n".join(summary_lines))
        self.cancel_button.set_sensitive(False)
        self.close_button.set_sensitive(True)
