import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from core.package_export import FIELD_OPTIONS, save_export
from ui.dialogs import show_message
from ui.helpers import margins, make_label


class ExportDialog(Gtk.Window):
    def __init__(self, parent, records, title="SoftHub Package Export", on_saved=None, manager=None, size_service=None, recommends=True):
        super().__init__()
        self.parent = parent
        self.records = list(records)
        self.export_title = title
        self.on_saved = on_saved
        self.manager = manager
        self.size_service = size_service
        self.recommends = recommends
        self._export_thread = None
        self.set_title("Export Package Information")
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_default_size(560, 680)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        margins(root, 18, 18, 18, 18)
        root.append(make_label("Choose the information to include", ["details-title"]))
        root.append(make_label(
            "Choose the fields and output format. Exports use saved catalogue information and do not run package-manager commands.",
            ["dim"], wrap=True
        ))

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        select_all = Gtk.Button(label="Select All")
        clear_all = Gtk.Button(label="Clear All")
        controls.append(select_all)
        controls.append(clear_all)
        root.append(controls)

        fields_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        fields_box.set_margin_top(4)
        self.fields = {}
        default_fields = {"schema", "id", "name", "category", "package_names", "download_sizes", "download_code"}
        for key, label in FIELD_OPTIONS:
            check = Gtk.CheckButton(label=label)
            check.set_active(key in default_fields)
            self.fields[key] = check
            fields_box.append(check)
        select_all.connect("clicked", lambda *_args: [item.set_active(True) for item in self.fields.values()])
        clear_all.connect("clicked", lambda *_args: [item.set_active(False) for item in self.fields.values()])
        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_child(fields_box)
        root.append(scroller)

        format_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        format_row.append(make_label("Export format", ["dim"]))
        self.format_dropdown = Gtk.DropDown.new_from_strings(["Markdown (.md)", "Plain text (.txt)"])
        format_row.append(self.format_dropdown)
        root.append(format_row)

        self.progress_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.progress_spinner = Gtk.Spinner()
        self.progress_label = Gtk.Label(label="Preparing export...")
        self.progress_row.append(self.progress_spinner)
        self.progress_row.append(self.progress_label)
        self.progress_row.set_visible(False)
        root.append(self.progress_row)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_args: self.close() if self._export_thread is None else None)
        self.export_button = Gtk.Button(label="Choose Save Location")
        self.export_button.add_css_class("suggested-action")
        self.export_button.connect("clicked", self._choose_path)
        buttons.append(cancel)
        buttons.append(self.export_button)
        root.append(buttons)
        self.set_child(root)

    def _suggested_filename(self, extension):
        import re

        value = re.sub(r"[^A-Za-z0-9._-]+", "-", self.export_title.casefold()).strip("-._")
        value = re.sub(r"-+", "-", value)[:64] or "softhub-export"
        if not value.startswith("softhub-"):
            value = "softhub-" + value
        return value + extension

    def _choose_path(self, _button):
        selected_fields = [key for key, widget in self.fields.items() if widget.get_active()]
        if not selected_fields:
            show_message(self, "Export", "Select at least one information field.")
            return
        file_format = "md" if self.format_dropdown.get_selected() == 0 else "txt"
        extension = ".md" if file_format == "md" else ".txt"
        chooser = Gtk.FileChooserNative.new("Save Package Export", self, Gtk.FileChooserAction.SAVE, "Save", "Cancel")
        chooser.set_current_name(self._suggested_filename(extension))
        if hasattr(chooser, "set_do_overwrite_confirmation"):
            chooser.set_do_overwrite_confirmation(True)

        def response(dialog, response_id):
            target = None
            if response_id == Gtk.ResponseType.ACCEPT:
                file_obj = dialog.get_file()
                path = file_obj.get_path() if file_obj is not None else None
                if path:
                    target = Path(path).expanduser()
                    if target.exists() and target.is_dir():
                        show_message(self, "Export", "Choose a file name, not a folder.")
                        target = None
                    elif target.suffix.casefold() not in (".md", ".txt"):
                        target = target.with_suffix(extension)
            dialog.destroy()
            if target is not None:
                self._start_export(target, selected_fields, file_format)

        chooser.connect("response", response)
        chooser.show()

    def _start_export(self, target, fields, file_format):
        self.export_button.set_sensitive(False)
        self.export_button.set_label("Exporting...")
        self.progress_label.set_text(f"Exporting {len(self.records)} package(s)...")
        self.progress_row.set_visible(True)
        self.progress_spinner.start()
        self.set_deletable(False)

        def worker():
            error = None
            try:
                save_export(
                    self.records,
                    fields,
                    file_format,
                    target,
                    self.export_title,
                    manager=self.manager,
                    size_service=None,
                    recommends=self.recommends,
                )
            except Exception as exc:
                error = str(exc) or exc.__class__.__name__
            GLib.idle_add(self._finish_export, target, error)

        self._export_thread = threading.Thread(target=worker, name="softhub-export", daemon=True)
        self._export_thread.start()

    def _finish_export(self, target, error):
        self.progress_spinner.stop()
        self.progress_row.set_visible(False)
        self.set_deletable(True)
        self.export_button.set_sensitive(True)
        self.export_button.set_label("Choose Save Location")
        self._export_thread = None
        if error:
            show_message(self, "Export Failed", error)
            return False
        show_message(self.parent or self, "Export Complete", f"Package information was exported to:\n{target}")
        if self.on_saved:
            self.on_saved(target)
        self.close()
        return False
