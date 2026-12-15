import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from core import bootstrap

bootstrap.silence_missing_accessibility()
if not bootstrap.ensure_ready():
    sys.exit(1)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, Gtk

from ui.main_window import MainWindow


def load_theme():
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)
    provider = Gtk.CssProvider()
    provider.load_from_path(str(ROOT / "ui" / "styles.css"))
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class Application(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id="io.github.softhub",
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.start_mode = "packages"
        self.start_category = "all"

    def do_command_line(self, command_line):
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--mode", choices=("packages", "program"), default="packages")
        parser.add_argument("--category", default="all")
        arguments = command_line.get_arguments()
        options, _unknown = parser.parse_known_args(arguments[1:])
        self.start_mode = options.mode
        self.start_category = options.category
        self.activate()
        return 0

    def do_activate(self):
        window = self.props.active_window
        if window is None:
            load_theme()
            window = MainWindow(self, ROOT / "data", ROOT / "assets" / "images")
        if self.start_mode == "program":
            if not window.open_program_category(self.start_category or "all"):
                window.open_program_category("all")
        else:
            window.open_package_installer()
        window.present()


def main():
    return Application().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
