"""Startup selector for SoftHub's three operating modes."""

import shutil
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from ui.helpers import make_label, margins
from ui.dialogs import show_message


class ModeChooserWindow(Gtk.ApplicationWindow):
    def __init__(self, application, project_root, on_select):
        super().__init__(application=application)
        self.application_ref = application
        self.project_root = Path(project_root)
        self.on_select = on_select
        self.set_title("SoftHub")
        self.set_default_size(560, 470)
        self.set_resizable(False)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        margins(root, 24, 24, 26, 26)
        heading = make_label("Welcome to SoftHub", ["section-title"])
        heading.set_xalign(0.5)
        root.append(heading)
        subtitle = make_label("Choose how you want to use SoftHub.", ["dim"], wrap=True)
        subtitle.set_xalign(0.5)
        root.append(subtitle)

        root.append(self._mode_card(
            "Simple Mode",
            "A lightweight application manager for everyday browsing, details, installation and launching.",
            lambda: self.on_select("simple"),
        ))
        root.append(self._mode_card(
            "GUI - Full Mode",
            "The complete graphical workspace with advanced catalogue, package and Program Manager controls.",
            lambda: self.on_select("gui"),
            suggested=True,
        ))
        root.append(self._mode_card(
            "CLI",
            "Use the full feature set through commands in a terminal.",
            self._launch_cli,
        ))
        footer = make_label("All modes share the same catalogue, core services and safety checks.", ["dim"], wrap=True)
        footer.set_xalign(0.5)
        root.append(footer)
        self.set_child(root)

    def _mode_card(self, title, description, callback, suggested=False):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        card.add_css_class("card")
        card.set_margin_bottom(2)
        heading = Gtk.Label(label=title)
        heading.set_xalign(0.0)
        heading.add_css_class("heading")
        card.append(heading)
        details = make_label(description, ["dim"], wrap=True)
        card.append(details)
        button = Gtk.Button(label=f"Open {title}")
        if suggested:
            button.add_css_class("suggested-action")
        button.connect("clicked", lambda *_args: callback())
        button.set_halign(Gtk.Align.END)
        card.append(button)
        return card

    def _launch_cli(self):
        script = self.project_root / "softhub.py"
        command = [sys.executable, str(script), "--mode", "cli"]
        terminal = shutil.which("x-terminal-emulator")
        if terminal:
            argv = [terminal, "-e", *command]
        else:
            terminal = shutil.which("xfce4-terminal")
            if terminal:
                argv = [terminal, "--execute", *command]
            else:
                terminal = shutil.which("gnome-terminal")
                if terminal:
                    argv = [terminal, "--", *command]
                else:
                    terminal = shutil.which("konsole")
                    if terminal:
                        argv = [terminal, "-e", *command]
                    else:
                        terminal = shutil.which("xterm")
                        if terminal:
                            argv = [terminal, "-e", *command]
                        else:
                            show_message(self, "CLI", "No supported terminal emulator was found. Open a terminal and run: softhub --mode cli")
                            return
        try:
            subprocess.Popen(argv, cwd=str(self.project_root))
        except OSError as exc:
            show_message(self, "CLI", f"Could not open the CLI terminal: {exc}")
            return
        self.application_ref.quit()
