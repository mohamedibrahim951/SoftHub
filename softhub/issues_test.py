import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import issues_core

if __name__ == "__main__" and issues_core.wants_cli(sys.argv[1:]):
    sys.exit(issues_core.run_cli(sys.argv[1:]))

from core import bootstrap

bootstrap.silence_missing_accessibility()

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, Gtk, Pango
except (ImportError, ValueError):
    print("GTK 4 for Python is missing. Install it with:")
    print("  sudo apt install python3-gi gir1.2-gtk-4.0")
    sys.exit(1)

from ui.helpers import clear, make_label, margins

FILTERS = ("All issues", "Errors", "Warnings", "Safe fixes", "Your decision", "Manual")
KIND_TITLES = {"auto": "safe fix", "decision": "your decision", "manual": "manual"}

EXTRA_CSS = """
.badge {
  border-radius: 10px;
  padding: 2px 10px;
  font-size: 11px;
  font-weight: bold;
  color: #FFFFFF;
}
.badge-error { background-color: #C62828; }
.badge-warning { background-color: #B26A00; }
.badge-auto { background-color: #2E7D32; }
.badge-decision { background-color: #1565C0; }
.badge-manual { background-color: #6A1B9A; }
.mono { font-family: monospace; }
.summary { padding: 8px 14px; }
"""


def load_theme():
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)
    display = Gdk.Display.get_default()
    if display is None:
        return
    base = ROOT / "ui" / "styles.css"
    if base.exists():
        provider = Gtk.CssProvider()
        provider.load_from_path(str(base))
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    extra = Gtk.CssProvider()
    if hasattr(extra, "load_from_string"):
        extra.load_from_string(EXTRA_CSS)
    else:
        extra.load_from_data(EXTRA_CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_display(display, extra, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)


def pretty(record, raw):
    if isinstance(record, dict):
        return json.dumps(record, indent=2, ensure_ascii=False)
    return raw


class IssuesWindow(Gtk.ApplicationWindow):
    def __init__(self, app, data_dir):
        super().__init__(application=app)
        self.data_dir = Path(data_dir)
        self.result = None
        self.diagnoses = []
        self.visible = []
        self.set_title("Issues Test")
        self.set_default_size(1280, 780)

        header = Gtk.HeaderBar()
        self.set_titlebar(header)
        self.rescan_button = Gtk.Button(label="Rescan")
        self.rescan_button.connect("clicked", lambda _b: self.reload("Rescanned."))
        header.pack_start(self.rescan_button)
        self.fix_all_button = Gtk.Button(label="Fix all safe")
        self.fix_all_button.add_css_class("suggested-action")
        self.fix_all_button.connect("clicked", lambda _b: self.fix_all())
        header.pack_end(self.fix_all_button)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_child(root)

        self.summary = make_label("", ["notice", "summary"])
        root.append(self.summary)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_vexpand(True)
        paned.set_position(520)
        paned.set_resize_start_child(False)
        paned.set_shrink_start_child(False)
        root.append(paned)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        margins(left, 4, 8, 12, 6)
        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.filter = Gtk.DropDown.new_from_strings(list(FILTERS))
        self.filter.connect("notify::selected", lambda *_args: self.refresh_list())
        controls.append(self.filter)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search file, id or message")
        self.search.set_hexpand(True)
        self.search.connect("search-changed", lambda *_args: self.refresh_list())
        controls.append(self.search)
        left.append(controls)
        self.list = Gtk.ListBox()
        self.list.add_css_class("app-list")
        self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.list.connect("row-selected", self.on_selected)
        list_scroller = Gtk.ScrolledWindow()
        list_scroller.set_vexpand(True)
        list_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scroller.set_child(self.list)
        left.append(list_scroller)
        paned.set_start_child(left)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right.set_hexpand(True)
        self.detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        margins(self.detail, 8, 8, 12, 16)
        detail_scroller = Gtk.ScrolledWindow()
        detail_scroller.set_hexpand(True)
        detail_scroller.set_vexpand(True)
        detail_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        detail_scroller.set_child(self.detail)
        right.append(detail_scroller)
        self.actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        margins(self.actions, 4, 10, 12, 16)
        right.append(self.actions)
        paned.set_end_child(right)

        self.status = make_label("", ["footer", "dim"])
        margins(self.status, 6, 8, 14, 14)
        root.append(self.status)

        self.reload("")

    def reload(self, message):
        self.result, self.diagnoses = issues_core.analyze(self.data_dir)
        counts = issues_core.summarize(self.result, self.diagnoses)
        records = len({(d.issue.file, d.issue.line) for d in self.diagnoses if d.new_line is not None})
        self.summary.set_text(
            f"Issues ({counts['total']})   |   {counts['errors']} errors   {counts['warnings']} warnings   |   "
            f"safe fixes {counts['auto']}   your decision {counts['decision']}   manual {counts['manual']}   |   {self.data_dir}"
        )
        self.fix_all_button.set_label(f"Fix all safe ({records})")
        self.fix_all_button.set_sensitive(records > 0)
        self.refresh_list()
        self.status.set_text(message)

    def matches(self, diagnosis):
        mode = self.filter.get_selected()
        issue = diagnosis.issue
        if mode == 1 and issue.level != "error":
            return False
        if mode == 2 and issue.level != "warning":
            return False
        if mode == 3 and diagnosis.new_line is None:
            return False
        if mode == 4 and diagnosis.kind != "decision":
            return False
        if mode == 5 and diagnosis.kind != "manual":
            return False
        needle = self.search.get_text().strip().lower()
        if needle and needle not in str(issue).lower():
            return False
        return True

    def refresh_list(self):
        clear(self.list)
        self.visible = [d for d in self.diagnoses if self.matches(d)]
        for diagnosis in self.visible:
            self.list.append(self.build_row(diagnosis))
        first = self.list.get_row_at_index(0)
        if first is not None:
            self.list.select_row(first)
        else:
            self.show_detail(None)

    def build_row(self, diagnosis):
        issue = diagnosis.issue
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        margins(box, 8, 8, 10, 10)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top.append(make_label(issue.level.upper(), ["badge", "badge-error" if issue.level == "error" else "badge-warning"]))
        location = f"{issue.file}:{issue.line}" if issue.line else issue.file
        top.append(make_label(location, ["app-name"]))
        if issue.record_id:
            top.append(make_label(f"[{issue.record_id}]", ["dim"]))
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        top.append(spacer)
        kind = "auto" if diagnosis.new_line is not None else diagnosis.kind
        top.append(make_label(KIND_TITLES[kind], ["badge", f"badge-{kind}"]))
        box.append(top)
        message = make_label(issue.message, ["app-desc"], wrap=True)
        message.set_max_width_chars(60)
        box.append(message)
        row.set_child(box)
        return row

    def on_selected(self, _listbox, row):
        if row is None:
            self.show_detail(None)
            return
        index = row.get_index()
        if 0 <= index < len(self.visible):
            self.show_detail(self.visible[index])

    def section(self, title, text, mono=False):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.append(make_label(title, ["section-title"]))
        label = Gtk.Label(label=text)
        label.set_xalign(0.0)
        label.set_wrap(True)
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_max_width_chars(110)
        label.set_selectable(True)
        label.set_focusable(False)
        if mono:
            label.add_css_class("mono")
        box.append(label)
        self.detail.append(box)

    def record_view(self, title, text, height=220):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_hexpand(True)
        box.append(make_label(title, ["section-title"]))
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_monospace(True)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(text)
        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(height)
        scroller.set_max_content_height(height)
        scroller.set_hexpand(True)
        scroller.set_child(view)
        box.append(scroller)
        return box

    def action_button(self, label, callback, css=None):
        button = Gtk.Button(label=label)
        if css:
            button.add_css_class(css)
        button.connect("clicked", lambda _b: callback())
        return button

    def show_detail(self, diagnosis):
        clear(self.detail)
        clear(self.actions)
        if diagnosis is None:
            self.detail.append(make_label("No issues match this filter.", ["notice"]))
            return
        issue = diagnosis.issue
        self.section("What softhub shows", str(issue), mono=True)
        self.section("Cause", diagnosis.cause, mono="\n" in diagnosis.cause)
        if diagnosis.where:
            where = diagnosis.where + (f" = {diagnosis.current}" if diagnosis.current else "")
            self.section("Where", where, mono=True)
        auto = diagnosis.new_line is not None
        if diagnosis.fix:
            self.section("Safe fix" if auto else "How to fix", diagnosis.fix)
        if diagnosis.hint:
            self.section("Note", diagnosis.hint)
        if diagnosis.related:
            lines = [f"{item.file}:{item.line}  [{item.record_id}]  {item.summary}" for item in diagnosis.related]
            self.section("Records involved", "\n".join(lines), mono=True)
        if auto:
            pair = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            pair.set_homogeneous(True)
            pair.append(self.record_view("Record before", pretty(diagnosis.record, diagnosis.raw), 300))
            after = json.loads(diagnosis.new_line)
            pair.append(self.record_view("Record after the fix", pretty(after, diagnosis.new_line), 300))
            self.detail.append(pair)
        elif diagnosis.record is not None or diagnosis.raw:
            self.detail.append(self.record_view("Record", pretty(diagnosis.record, diagnosis.raw), 260))

        buttons = self.actions
        if auto:
            buttons.append(self.action_button("Apply this fix", lambda d=diagnosis: self.apply_one(d), "suggested-action"))
        for item in diagnosis.related:
            if item.removable:
                label = f"Remove \"{item.record_id}\" ({item.file}:{item.line})"
                buttons.append(self.action_button(label, lambda i=item: self.confirm_remove(i), "destructive-action"))
        if issue.message == issues_core.NO_COMMANDS and not auto:
            buttons.append(self.action_button("Copy GitHub layout", lambda: self.copy(issues_core.GITHUB_LAYOUT)))

    def copy(self, text):
        clipboard = self.get_clipboard()
        clipboard.set_content(Gdk.ContentProvider.new_for_value(text))
        self.status.set_text("Copied to the clipboard.")

    def apply_one(self, diagnosis):
        key = (diagnosis.issue.file, diagnosis.issue.line)
        report = issues_core.apply_fixes(self.data_dir, self.diagnoses, only={key})
        if report.fixed:
            self.reload(f"Fixed {key[0]}:{key[1]}. Backup: {report.backups[0]}")
        else:
            self.reload("; ".join(report.skipped) or "Nothing was changed.")

    def fix_all(self):
        keys = {(d.issue.file, d.issue.line) for d in self.diagnoses if d.new_line is not None}
        files = {key[0] for key in keys}
        if not keys:
            return
        text = (
            f"Apply {len(keys)} safe fixes in {len(files)} file(s)?\n"
            f"A backup of each file is saved in {self.data_dir / issues_core.BACKUP_DIR} first."
        )
        self.confirm("Fix all safe", text, "Fix", self.do_fix_all)

    def do_fix_all(self):
        report = issues_core.apply_fixes(self.data_dir, self.diagnoses)
        message = f"Fixed {len(report.fixed)} records in {len(report.backups)} file(s)."
        if report.skipped:
            message += " Skipped: " + "; ".join(report.skipped)
        self.reload(message)

    def confirm_remove(self, item):
        text = f"Remove the record \"{item.record_id}\" at {item.file}:{item.line}?\nA backup of {item.file} is saved first."
        self.confirm("Remove record", text, "Remove", lambda: self.do_remove(item), destructive=True)

    def do_remove(self, item):
        ok, message = issues_core.remove_record(self.data_dir, item.file, item.line, item.record_id)
        self.reload(message)

    def confirm(self, title, text, label, callback, destructive=False):
        window = Gtk.Window()
        window.set_title(title)
        window.set_transient_for(self)
        window.set_modal(True)
        window.set_resizable(False)
        window.set_default_size(480, -1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        margins(box, 20, 20, 20, 20)
        body = make_label(text, wrap=True)
        body.set_max_width_chars(60)
        box.append(body)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: window.close())
        ok = Gtk.Button(label=label)
        ok.add_css_class("destructive-action" if destructive else "suggested-action")
        ok.connect("clicked", lambda _b: (window.close(), callback()))
        row.append(cancel)
        row.append(ok)
        box.append(row)
        window.set_child(box)
        window.present()


class Application(Gtk.Application):
    def __init__(self, data_dir):
        super().__init__(application_id="io.github.softhub.issues")
        self.data_dir = data_dir

    def do_activate(self):
        window = self.props.active_window
        if window is None:
            load_theme()
            window = IssuesWindow(self, self.data_dir)
        window.present()


def main():
    args = issues_core.parse_args(sys.argv[1:])
    return Application(Path(args.data)).run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
