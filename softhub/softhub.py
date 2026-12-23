#!/usr/bin/env python3
"""SoftHub entry point and three-mode launcher."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _select_mode():
    print("SoftHub")
    print("Choose a mode:")
    print("  1 - CLI")
    print("  2 - Simple Mode")
    print("  3 - GUI (full mode)")
    while True:
        try:
            choice = input("Mode [1-3]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return "gui"
        if choice == "1":
            return "cli"
        if choice == "2":
            return "simple"
        if choice in ("3", ""):
            return "gui"
        print("Choose 1, 2 or 3.")


def _run_cli(arguments):
    from core.cli import SoftHubCLI

    return SoftHubCLI(ROOT).run(arguments)


def _run_graphical(mode, workspace, category):
    from core import bootstrap

    bootstrap.silence_missing_accessibility()
    if not bootstrap.ensure_ready():
        return 1

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gio, Gtk

    def load_theme():
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.set_property("gtk-application-prefer-dark-theme", True)
        provider = Gtk.CssProvider()
        provider.load_from_path(str(ROOT / "ui" / "styles.css"))
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    class Application(Gtk.Application):
        def __init__(self):
            super().__init__(
                application_id="io.github.softhub",
            )
            self.start_mode = mode
            self.start_workspace = workspace
            self.start_category = category
            self.window = None

        def _create_window(self, selected_mode):
            load_theme()
            if selected_mode == "simple":
                from ui.simple_window import SimpleWindow

                return SimpleWindow(self, ROOT / "data", ROOT / "assets" / "images")
            if selected_mode == "chooser":
                from ui.mode_chooser import ModeChooserWindow

                return ModeChooserWindow(self, ROOT, self.show_mode)
            from ui.main_window import MainWindow

            window = MainWindow(self, ROOT / "data", ROOT / "assets" / "images")
            if self.start_workspace == "program":
                if not window.open_program_category(self.start_category or "all"):
                    window.open_program_category("all")
            else:
                window.open_package_installer()
            return window

        def do_activate(self):
            if self.window is None:
                self.window = self._create_window(self.start_mode)
            self.window.present()

        def show_mode(self, selected_mode):
            old_window = self.window
            self.start_mode = selected_mode
            self.window = self._create_window(selected_mode)
            self.window.present()
            if old_window is not None:
                old_window.close()

        def show_full_gui(self):
            self.show_mode("gui")

        def show_simple_mode(self):
            self.show_mode("simple")

    app = Application()
    return app.run([sys.argv[0]])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog="softhub",
        description="Software catalogue, installer and desktop program manager.",
    )
    parser.add_argument("--mode", choices=("cli", "simple", "gui", "packages", "program"), default=None)
    parser.add_argument("--workspace", choices=("packages", "program"), default="packages")
    parser.add_argument("--category", default="all")
    options, remaining = parser.parse_known_args(argv)

    selected_mode = options.mode
    if selected_mode in ("packages", "program"):
        options.workspace = selected_mode
        selected_mode = "gui"
    if selected_mode is None:
        if remaining:
            selected_mode = "cli"
        elif sys.stdin.isatty():
            selected_mode = _select_mode()
        else:
            selected_mode = "chooser"

    if selected_mode == "cli":
        return _run_cli(remaining)
    return _run_graphical(selected_mode, options.workspace, options.category)


if __name__ == "__main__":
    sys.exit(main())
