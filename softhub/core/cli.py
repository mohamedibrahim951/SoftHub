"""Command-line interface for SoftHub.

The CLI calls the same catalogue, source resolution, package-manager,
export, desktop-application and shortcut services used by the GTK UI.
"""

from __future__ import annotations

import getpass
import os
import shlex
import shutil
import sys
from pathlib import Path
from typing import Iterable, Optional

from core.data_loader import load_all
from core.desktop_applications import (
    discover_applications,
    favorites_file,
    load_favorites,
    save_favorites,
)
from core.installer_manager import (
    InstallTask,
    SudoSession,
    apply_custom_packages,
    apply_recommends,
    check_data_permissions,
    order_tasks,
    privileged_argv,
    run_batch,
)
from core.models import display_name
from core.package_export import FIELD_OPTIONS, save_export
from core.program_preferences import load_program_preferences, save_program_preferences
from core.search_engine import (
    SearchEngine,
    filter_interface,
    filter_license,
    filter_ram,
    filter_weight,
)
from core.dependencies import query as query_dependencies
from core.size_parser import parse_mb
from core.source_details import collect_source_details
from core.size_cache import SizeCache
from core.size_service import SizeService
from core.system_detector import detect
from core.versions import DEFAULT_VERSION, resolve, version_names
from package_managers import get_manager
from shortcuts import (
    add_shortcut,
    backend_name,
    detect_backend,
    display_accelerator,
    load_registry,
    remove_shortcut,
)


APP_ACTIONS = {"details", "detail", "info", "install", "launch", "open", "favorite", "unfavorite"}
ROOT_COMMANDS = {
    "help", "?", "categories", "list", "search", "details", "detail", "info",
    "install", "export", "programs", "program", "favorites", "favorite", "dependencies",
    "category", "shortcuts", "pin", "unpin", "hide", "show", "issues", "quit", "exit",
}


class SoftHubCLI:
    def __init__(self, project_root: Path | str, input_fn=input, output=print):
        self.project_root = Path(project_root).resolve()
        self.data_dir = self.project_root / "data"
        self.input = input_fn
        self.output = output
        self.system = detect()
        self.pm = get_manager(self.system.manager) if self.system.manager else None
        self.cache = SizeCache()
        self.sizes = SizeService(self.pm, self.system, self.cache)
        self.result = load_all(self.data_dir)
        self.engine = SearchEngine(self.result)

    def print_help(self):
        self.output(
            """SoftHub CLI

Usage:
  softhub                         Open the mode selector
  softhub --mode cli              Start the interactive CLI
  softhub chromium details        Show application details
  softhub chromium install        Install an application

Catalogue:
  categories                      List catalogue categories
  list [category]                 List applications, optionally in a category
  search <words> [filters]        Search the catalogue
    --interface gui|tui|cli|web  Filter by interface
    --license <name>              Filter by licence family
    --hardware <class>            Filter by hardware class
    --ram <size>                  Maximum catalogue RAM requirement
  <application> details           Show full catalogue details
  <application> install           Install an application
  install <application>           Install an application
    --no-recommends               Disable recommended dependencies where supported
    --extra-packages <a,b>        Add selected optional packages
    --order <mode>                original|parallel|small_first|large_first|custom
    --version <name>              Select a catalogue alternative version
  dependencies <package>         Show Depends/Recommends/Suggests from the package manager
  export [options]                Export catalogue records as Markdown or TXT
    --query <words>               Export matching applications
    --category <name>             Export a category (repeatable)
    --format md|txt               Select export format
    --output <path>               Output file path

Installed applications:
  programs [words]                List or search desktop applications
  program <name> details          Show installed application information
  program <name> launch           Launch an installed application
  program <name> location         Show its desktop-entry/executable location
  favorites                       List Favorites
  favorite add|remove <name>      Add or remove an application from Favorites

Organization:
  category list                   List custom categories
  category create <name>          Create a custom category
  category rename <id> <name>     Rename a custom category
  category delete <id>            Delete a custom category
  category assign <app> <id>      Assign an installed app to a custom category
  category unassign <app>         Remove a custom category assignment
  pin app|category <name>         Pin an app or category
  unpin app|category <name>       Unpin an app or category
  hide category <id>              Hide a built-in category
  show category <id>              Restore a hidden built-in category

Keyboard shortcuts:
  shortcuts list                  List SoftHub shortcuts
  shortcuts add <app> <key>       Add a shortcut for an installed app
  shortcuts remove <id>           Remove a SoftHub shortcut

Other:
  issues                          Run the catalogue issue checker
  help                            Show this help
  quit                            Exit interactive mode"""
        )

    def run(self, argv: Optional[Iterable[str]] = None) -> int:
        tokens = list(argv or [])
        if not tokens:
            return self.interactive()
        return self.execute(tokens)

    def interactive(self) -> int:
        self.output(f"SoftHub CLI | {self.system.name} | {self.system.manager or 'no supported package manager'}")
        self.output("Type 'help' for commands. Use 'quit' to exit.")
        while True:
            try:
                line = self.input("softhub> ")
            except (EOFError, KeyboardInterrupt):
                self.output("")
                return 0
            try:
                tokens = shlex.split(line)
            except ValueError as exc:
                self.output(f"Input error: {exc}")
                continue
            if not tokens:
                continue
            result = self.execute(tokens)
            if result == 99:
                return 0

    def execute(self, tokens: Iterable[str]) -> int:
        args = [str(item) for item in tokens]
        if not args:
            return 0
        command = args[0].casefold()

        if command not in ROOT_COMMANDS and len(args) >= 2 and args[-1].casefold() in APP_ACTIONS:
            name = " ".join(args[:-1])
            return self._app_action(name, args[-1].casefold())
        if command not in ROOT_COMMANDS:
            return self._search(" ".join(args))

        handlers = {
            "help": lambda values: self.print_help() or 0,
            "?": lambda values: self.print_help() or 0,
            "categories": lambda values: self._categories(),
            "list": self._list,
            "search": self._search_command,
            "dependencies": lambda values: self._dependencies(" ".join(values)),
            "details": lambda values: self._details(" ".join(values)),
            "detail": lambda values: self._details(" ".join(values)),
            "info": lambda values: self._details(" ".join(values)),
            "install": self._install,
            "export": self._export,
            "programs": lambda values: self._programs(" ".join(values)),
            "program": self._program,
            "favorites": lambda values: self._favorites_list(),
            "favorite": self._favorite,
            "category": self._category,
            "shortcuts": self._shortcuts,
            "pin": lambda values: self._pin(values, True),
            "unpin": lambda values: self._pin(values, False),
            "hide": lambda values: self._visibility(values, False),
            "show": lambda values: self._visibility(values, True),
            "issues": lambda values: self._issues(),
            "quit": lambda values: 99,
            "exit": lambda values: 99,
        }
        handler = handlers.get(command)
        if handler is None:
            self.output(f"Unknown command: {args[0]}")
            self.output("Type 'help' to see available commands.")
            return 2
        return handler(args[1:])

    def _record_matches(self, query: str):
        query = query.strip()
        if not query:
            return []
        exact = [
            record for record in self.result.records
            if record.id.casefold() == query.casefold() or record.name.casefold() == query.casefold()
        ]
        if exact:
            return exact
        return self.engine.search(query).apps

    def _resolve_record(self, query: str):
        matches = self._record_matches(query)
        if not matches:
            self.output(f"No catalogue application found for: {query}")
            return None
        if len(matches) > 1:
            self.output(f"More than one application matched '{query}':")
            for record in matches[:30]:
                self.output(f"  {record.id:<28} {record.name}")
            self.output("Use the exact application name or catalogue ID.")
            return None
        return matches[0]

    def _categories(self):
        self.output("Catalogue categories:")
        for category in self.result.categories:
            count = len(self.result.apps_in(category))
            self.output(f"  {category:<24} {display_name(category)} ({count})")
        return 0

    def _list(self, values):
        category = " ".join(values).strip()
        records = self.result.records if not category else [
            record for record in self.result.records
            if record.category.casefold() == category.casefold()
            or display_name(record.category).casefold() == category.casefold()
        ]
        if category and not records:
            self.output(f"No applications found in category: {category}")
            return 1
        self.output(f"{len(records)} catalogue application(s):")
        for record in sorted(records, key=lambda item: item.name.casefold()):
            available = "available" if self.pm and self._available(record) else "catalogue only"
            self.output(f"  {record.name:<32} [{record.id}]  {available}")
        return 0

    def _search_command(self, values):
        import argparse

        parser = argparse.ArgumentParser(prog="search", add_help=False)
        parser.add_argument("--interface", choices=("gui", "tui", "cli", "web"))
        parser.add_argument("--license", default="")
        parser.add_argument("--hardware", choices=("low", "mid", "heavy", "very_heavy"))
        parser.add_argument("--ram", default="")
        parser.add_argument("query", nargs="*")
        try:
            options = parser.parse_args(values)
        except SystemExit:
            self.output("Usage: search [filters] <words>")
            return 2
        query = " ".join(options.query).strip()
        matches = self.engine.search(query).apps if query else list(self.result.records)
        if options.interface:
            matches = filter_interface(matches, {options.interface})
        if options.license:
            matches = filter_license(matches, [options.license])
        if options.hardware:
            matches = filter_weight(matches, options.hardware)
        if options.ram:
            ram_mb = parse_mb(options.ram)
            if ram_mb is None:
                self.output("Invalid RAM value. Use values such as 512MB or 4GB.")
                return 2
            matches = filter_ram(matches, ram_mb)
        if not matches:
            self.output("No catalogue results matched those terms and filters.")
            return 1
        self.output(f"Found {len(matches)} result(s):")
        for record in matches[:50]:
            status = "available" if self.pm and self._available(record) else "catalogue only"
            self.output(f"  {record.name:<32} [{record.id}]  {status}")
        if len(matches) > 50:
            self.output(f"Showing 50 of {len(matches)} results.")
        self.output("Use '<application> details' or '<application> install'.")
        return 0

    def _dependencies(self, package):
        if not package:
            self.output("Usage: dependencies <package-name>")
            return 2
        if not self.pm:
            self.output("No supported package manager was detected.")
            return 1
        groups = query_dependencies(self.pm.name, package)
        for label in ("depends", "recommends", "suggests"):
            self.output(f"{label.title()}:")
            values = groups.get(label, [])
            if values:
                for value in values:
                    self.output(f"  {value}")
            else:
                self.output("  None found or not available.")
        return 0

    def _search(self, query):
        matches = self.engine.search(query).apps
        if not matches:
            self.output(f"No catalogue results for: {query}")
            return 1
        self.output(f"Found {len(matches)} result(s):")
        for record in matches[:50]:
            status = "available" if self.pm and self._available(record) else "catalogue only"
            self.output(f"  {record.name:<32} [{record.id}]  {status}")
        if len(matches) > 50:
            self.output(f"Showing 50 of {len(matches)} results.")
        self.output("Use '<application> details' or '<application> install'.")
        return 0

    def _available(self, record):
        if self.pm is None:
            return False
        return bool(resolve(record.data, DEFAULT_VERSION, self.pm.name).sources)

    def _details(self, query):
        if not query:
            self.output("Usage: details <application>")
            return 2
        record = self._resolve_record(query)
        if record is None:
            return 1
        self._print_record_details(record)
        return 0

    def _print_record_details(self, record):
        data = record.data
        details = data.get("details") if isinstance(data.get("details"), dict) else {}
        self.output(f"\n{record.name}")
        self.output("=" * len(record.name))
        self.output(f"ID: {record.id}")
        self.output(f"Category: {display_name(record.category)}")
        if record.subcategory:
            self.output(f"Subcategory: {display_name(record.subcategory)}")
        self.output(f"Interface: {data.get('interface') or 'Not specified'}")
        self.output(f"Hardware class: {record.weight}")
        self.output(f"License: {data.get('license') or 'Not specified'}")
        self.output(f"Description: {data.get('description') or 'Not specified'}")
        if details.get("long_description"):
            self.output(f"\nDetails: {details['long_description']}")
        for block_name in ("min", "recommended"):
            block = details.get(block_name)
            if isinstance(block, dict):
                formatted = ", ".join(f"{key.upper()}: {value}" for key, value in block.items() if value)
                if formatted:
                    self.output(f"{block_name.title()} requirements: {formatted}")
        if data.get("website"):
            self.output(f"Website: {data['website']}")

        self.output("\nInstallation sources:")
        source_details = collect_source_details(data.get("install_sources"), self.system.manager, self.system.distro_id)
        if not source_details:
            self.output("  No documented source information.")
        for source in source_details:
            marker = " (current package manager)" if source.highlighted else ""
            self.output(f"  {source.label}{marker}")
            if source.package:
                self.output(f"    Package: {source.package}")
            if source.download_url:
                self.output(f"    URL: {source.download_url}")
            if source.repository:
                self.output(f"    Repository: {source.repository}")
            for command in source.commands:
                self.output(f"    Command: {command}")
        self.output("")

    def _app_action(self, query, action):
        if action in ("details", "detail", "info"):
            record = self._resolve_record(query)
            if record is not None:
                self._print_record_details(record)
                return 0
            app = self._find_program(query, report=False)
            if app is not None:
                return self._print_program_details(app)
            return 1
        if action == "install":
            return self._install([query])
        app = self._find_program(query)
        if app is None:
            return 1
        if action in ("launch", "open"):
            return self._launch_program(app)
        if action in ("favorite", "unfavorite"):
            return self._set_favorite(app, action == "favorite")
        return 2

    def _install(self, values):
        import argparse

        parser = argparse.ArgumentParser(prog="install", add_help=False)
        parser.add_argument("--no-recommends", action="store_true")
        parser.add_argument("--extra-packages", default="")
        parser.add_argument("--order", choices=("original", "parallel", "small_first", "large_first", "custom"), default="original")
        parser.add_argument("--version", default=DEFAULT_VERSION)
        parser.add_argument("applications", nargs="+")
        try:
            options = parser.parse_args(values)
        except SystemExit:
            self.output("Usage: install [options] <application> [application ...]")
            return 2
        if self.pm is None:
            self.output("No supported package manager was detected on this system.")
            return 1
        records = []
        for name in options.applications:
            record = self._resolve_record(name)
            if record is not None:
                records.append(record)
        if not records:
            return 1

        problems = check_data_permissions(self.data_dir)
        if problems:
            self.output("Installation blocked. The catalogue is not safe to execute commands from:")
            for problem in problems:
                self.output(f"  - {problem}")
            return 1

        extra_packages = [item.strip() for item in options.extra_packages.split(",") if item.strip()]
        tasks = []
        for record in records:
            available_versions = version_names(record.data)
            selected_version = options.version if options.version in available_versions else DEFAULT_VERSION
            if selected_version != options.version:
                self.output(f"{record.name}: version '{options.version}' is unavailable; using Default. Available: {', '.join(available_versions)}")
            resolved = resolve(record.data, selected_version, self.pm.name)
            if not resolved.sources:
                self.output(f"{record.name}: no install source for {self.system.name}.")
                continue
            source = resolved.sources[0]
            if len(resolved.sources) > 1 and sys.stdin.isatty():
                self.output(f"Installation source for {record.name}:")
                for number, option in enumerate(resolved.sources, 1):
                    self.output(f"  {number}. {option.label}")
                try:
                    choice = self.input(f"Choose source [1-{len(resolved.sources)}] (default 1): ").strip()
                    index = int(choice) - 1 if choice else 0
                    if not 0 <= index < len(resolved.sources):
                        self.output("Invalid source selection. Skipped.")
                        continue
                    source = resolved.sources[index]
                except (ValueError, EOFError, KeyboardInterrupt):
                    self.output("Source selection cancelled.")
                    continue
            commands = apply_recommends(source.commands, self.pm.name, not options.no_recommends)
            if extra_packages:
                commands = apply_custom_packages(commands, self.pm.name, extra_packages)
            size = self.sizes.get(source, not options.no_recommends)
            size_mb = size.download_mb if size.download_mb is not None else size.space_mb
            tasks.append(InstallTask(
                record.id,
                record.name,
                source.label,
                commands,
                size_mb,
                size.depends_count,
                size.recommends_count,
                size.suggests_count,
            ))
        if not tasks:
            self.output("No installable tasks were selected.")
            return 1
        if options.order == "custom":
            if not sys.stdin.isatty():
                self.output("Custom installation order requires an interactive terminal.")
                return 2
            self.output("Enter the application IDs in the order you want, separated by commas:")
            for task in tasks:
                self.output(f"  {task.app_id} - {task.name}")
            try:
                raw_order = self.input("Order: ").strip()
            except (EOFError, KeyboardInterrupt):
                raw_order = ""
            identifiers = [item.strip() for item in raw_order.split(",") if item.strip()]
            tasks = order_tasks(tasks, "custom", identifiers)
        else:
            tasks = order_tasks(tasks, options.order)

        self.output("\nInstallation plan:")
        for task in tasks:
            extra = f" | estimated size: {task.size_mb:g} MB" if task.size_mb is not None else ""
            self.output(f"  {task.name} - {task.label}{extra}")
        if options.no_recommends:
            self.output("Recommends will be disabled where supported.")
        if extra_packages:
            self.output("Additional selected packages: " + ", ".join(extra_packages))
        if not sys.stdin.isatty():
            self.output("Installation requires an interactive terminal for confirmation and authentication.")
            return 2
        try:
            answer = self.input("Continue with installation? [y/N] ").strip().casefold()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer not in ("y", "yes"):
            self.output("Installation cancelled.")
            return 0

        session = None
        wrapper = privileged_argv
        if os.geteuid() != 0 and shutil.which("sudo"):
            session = SudoSession(lambda: None)
            try:
                password = getpass.getpass("Password for package installation: ")
            except (EOFError, KeyboardInterrupt):
                password = ""
            if not session.authenticate(password):
                self.output("Authentication failed. Installation cancelled.")
                return 1
            wrapper = session.privileged_argv

        try:
            results = run_batch(
                tasks,
                lambda line: self.output(line.rstrip("\n")),
                wrap=wrapper,
                mode="parallel" if options.order == "parallel" else "sequential",
            )
        finally:
            if session is not None:
                session.close()
        succeeded = 0
        for result in results:
            self.output(f"{'OK' if result.success else 'FAILED'}: {result.name} - {result.message}")
            succeeded += int(result.success)
        if succeeded:
            self.sizes.forget_installed()
        return 0 if succeeded == len(tasks) else 1

    def _export(self, values):
        import argparse

        parser = argparse.ArgumentParser(prog="export", add_help=False)
        parser.add_argument("--query", default="")
        parser.add_argument("--category", action="append", default=[])
        parser.add_argument("--format", choices=("md", "markdown", "txt", "text"), default="md")
        parser.add_argument("--output", default="")
        parser.add_argument("--fields", default="all")
        try:
            options = parser.parse_args(values)
        except SystemExit:
            self.output("Usage: export [--query WORDS] [--category CATEGORY] [--format md|txt] [--output FILE]")
            return 2
        records = list(self.result.records)
        if options.query:
            ids = {record.id for record in self.engine.search(options.query).apps}
            records = [record for record in records if record.id in ids]
        if options.category:
            categories = {value.casefold() for value in options.category}
            records = [record for record in records if record.category.casefold() in categories or display_name(record.category).casefold() in categories]
        if not records:
            self.output("There are no matching records to export.")
            return 1
        field_names = [name for name, _label in FIELD_OPTIONS]
        if options.fields.casefold() != "all":
            requested = {item.strip() for item in options.fields.split(",") if item.strip()}
            field_names = [name for name in field_names if name in requested]
        target = options.output
        if not target and sys.stdin.isatty():
            try:
                target = self.input(f"Output file path ({'md' if options.format in ('md', 'markdown') else 'txt'}): ").strip()
            except (EOFError, KeyboardInterrupt):
                target = ""
        if not target:
            self.output("Specify --output PATH.")
            return 2
        file_format = "md" if options.format in ("md", "markdown") else "txt"
        try:
            path = save_export(
                records,
                field_names,
                file_format,
                target,
                title="SoftHub Package Export",
                manager=self.system.manager,
            )
        except (OSError, ValueError) as exc:
            self.output(f"Export failed: {exc}")
            return 1
        self.output(f"Exported {len(records)} application(s) to {path}")
        return 0

    def _get_programs(self):
        try:
            return discover_applications()
        except (ImportError, RuntimeError) as exc:
            self.output(f"Desktop application discovery is unavailable: {exc}")
            return None

    def _find_program(self, query, report=True):
        apps = self._get_programs()
        if apps is None:
            return None
        cleaned = query.casefold().strip()
        exact = [app for app in apps if app.app_id.casefold() == cleaned or app.name.casefold() == cleaned]
        matches = exact or [
            app for app in apps
            if cleaned in app.name.casefold() or cleaned in app.description.casefold() or cleaned in app.executable.casefold()
        ]
        if not matches:
            if report:
                self.output(f"No installed desktop application found for: {query}")
            return None
        if len(matches) > 1:
            if report:
                self.output(f"More than one installed application matched '{query}':")
                for app in matches[:30]:
                    self.output(f"  {app.app_id:<36} {app.name}")
            return None
        return matches[0]

    def _programs(self, query=""):
        apps = self._get_programs()
        if apps is None:
            return 1
        if query:
            lowered = query.casefold()
            apps = [app for app in apps if lowered in app.name.casefold() or lowered in app.description.casefold() or lowered in app.executable.casefold()]
        favorites = set(load_favorites())
        self.output(f"{len(apps)} installed desktop application(s):")
        for app in apps:
            marker = " ★" if app.app_id in favorites else ""
            self.output(f"  {app.name:<34} [{app.app_id}]  {app.category}{marker}")
        return 0

    def _print_program_details(self, app):
        self.output(f"\n{app.name}")
        self.output("=" * len(app.name))
        self.output(f"ID: {app.app_id}")
        self.output(f"Category: {app.category}")
        self.output(f"Description: {app.description or 'Not provided'}")
        self.output(f"Executable: {app.executable or 'Not provided'}")
        self.output(f"Desktop entry: {app.desktop_file or 'Not provided'}")
        self.output("")
        return 0

    def _program(self, values):
        if len(values) < 2:
            self.output("Usage: program <name> details|launch|location|favorite|unfavorite")
            return 2
        action = values[-1].casefold()
        query = " ".join(values[:-1])
        if action not in {"details", "detail", "info", "launch", "open", "location", "favorite", "unfavorite"}:
            self.output("Unknown program action. Use details, launch, location, favorite or unfavorite.")
            return 2
        app = self._find_program(query)
        if app is None:
            return 1
        if action in ("details", "detail", "info"):
            return self._print_program_details(app)
        if action in ("launch", "open"):
            return self._launch_program(app)
        if action == "location":
            self.output(f"Executable: {app.executable or 'Not provided'}")
            self.output(f"Desktop entry: {app.desktop_file or 'Not provided'}")
            target = app.desktop_file or app.executable
            if target:
                self.output(f"Containing folder: {Path(target).expanduser().parent}")
            return 0
        return self._set_favorite(app, action == "favorite")

    def _launch_program(self, app):
        try:
            launched = app.app_info.launch([], None)
            if launched is False:
                raise RuntimeError("The desktop environment did not start the application.")
            self.output(f"Launched: {app.name}")
            return 0
        except Exception as exc:
            self.output(f"Could not launch {app.name}: {exc}")
            return 1

    def _set_favorite(self, app, enabled):
        favorites = load_favorites()
        if enabled and app.app_id not in favorites:
            favorites.append(app.app_id)
        if not enabled:
            favorites = [item for item in favorites if item != app.app_id]
        if not save_favorites(favorites):
            self.output("Could not save Favorites.")
            return 1
        self.output(f"{'Added to' if enabled else 'Removed from'} Favorites: {app.name}")
        return 0

    def _favorites_list(self):
        apps = self._get_programs()
        if apps is None:
            return 1
        by_id = {app.app_id: app for app in apps}
        favorites = [app_id for app_id in load_favorites() if app_id in by_id]
        self.output(f"Favorites ({len(favorites)}):")
        for app_id in favorites:
            self.output(f"  {by_id[app_id].name} [{app_id}]")
        return 0

    def _favorite(self, values):
        if len(values) < 2 or values[0].casefold() not in {"add", "remove"}:
            self.output("Usage: favorite add|remove <installed application>")
            return 2
        app = self._find_program(" ".join(values[1:]))
        return self._set_favorite(app, values[0].casefold() == "add") if app else 1

    def _category(self, values):
        if not values or values[0].casefold() == "list":
            prefs = load_program_preferences()
            self.output("Custom categories:")
            for item in prefs["custom_categories"]:
                self.output(f"  {item['id']:<36} {item['name']}")
            return 0
        action = values[0].casefold()
        prefs = load_program_preferences()
        if action == "create" and len(values) >= 2:
            import uuid
            name = " ".join(values[1:]).strip()
            if not name:
                self.output("A category name is required.")
                return 2
            category_id = "custom:" + uuid.uuid4().hex
            prefs["custom_categories"].append({"id": category_id, "name": name})
            if not save_program_preferences(prefs):
                self.output("Could not save the category.")
                return 1
            self.output(f"Created: {name} [{category_id}]")
            return 0
        if action == "rename" and len(values) >= 3:
            category_id, name = values[1], " ".join(values[2:]).strip()
            item = next((entry for entry in prefs["custom_categories"] if entry["id"] == category_id), None)
            if item is None:
                self.output("Custom category not found.")
                return 1
            item["name"] = name
        elif action == "delete" and len(values) == 2:
            category_id = values[1]
            before = len(prefs["custom_categories"])
            prefs["custom_categories"] = [entry for entry in prefs["custom_categories"] if entry["id"] != category_id]
            if len(prefs["custom_categories"]) == before:
                self.output("Custom category not found.")
                return 1
            prefs["app_categories"] = {app_id: value for app_id, value in prefs["app_categories"].items() if value != category_id}
        elif action == "assign" and len(values) >= 3:
            category_id = values[-1]
            app = self._find_program(" ".join(values[1:-1]))
            if app is None:
                return 1
            if not any(entry["id"] == category_id for entry in prefs["custom_categories"]):
                self.output("Custom category not found.")
                return 1
            prefs["app_categories"][app.app_id] = category_id
        elif action == "unassign" and len(values) >= 2:
            app = self._find_program(" ".join(values[1:]))
            if app is None:
                return 1
            prefs["app_categories"].pop(app.app_id, None)
        elif action not in {"rename", "delete", "assign", "unassign"}:
            self.output("Usage: category list|create|rename|delete|assign|unassign ...")
            return 2
        if not save_program_preferences(prefs):
            self.output("Could not save category changes.")
            return 1
        self.output("Category settings updated.")
        return 0

    def _pin(self, values, enabled):
        if len(values) < 2 or values[0].casefold() not in {"app", "category"}:
            self.output("Usage: pin|unpin app|category <name>")
            return 2
        target_type = values[0].casefold()
        query = " ".join(values[1:])
        prefs = load_program_preferences()
        key = "pinned_apps" if target_type == "app" else "pinned_categories"
        if target_type == "app":
            app = self._find_program(query)
            if app is None:
                return 1
            identity = app.app_id
        else:
            identity = query
        current = list(prefs[key])
        if enabled and identity not in current:
            current.append(identity)
        if not enabled:
            current = [value for value in current if value != identity]
        prefs[key] = current
        if not save_program_preferences(prefs):
            self.output("Could not save pin settings.")
            return 1
        self.output(f"{'Pinned' if enabled else 'Unpinned'} {target_type}: {query}")
        return 0

    def _visibility(self, values, visible):
        if len(values) < 2 or values[0].casefold() != "category":
            self.output("Usage: hide|show category <category-id>")
            return 2
        category_id = " ".join(values[1:])
        prefs = load_program_preferences()
        hidden = list(prefs["hidden_categories"])
        if visible:
            hidden = [item for item in hidden if item != category_id]
        elif category_id not in hidden:
            hidden.append(category_id)
        prefs["hidden_categories"] = hidden
        if not save_program_preferences(prefs):
            self.output("Could not save category visibility.")
            return 1
        self.output(f"Category {'shown' if visible else 'hidden'}: {category_id}")
        return 0

    def _shortcuts(self, values):
        if not values or values[0].casefold() == "list":
            entries = load_registry()
            self.output(f"SoftHub shortcuts ({len(entries)}):")
            for item in entries:
                self.output(f"  {item.get('id')}  {item.get('accelerator')}  {item.get('app_name') or item.get('target')}")
            self.output(f"Backend: {backend_name(detect_backend())}")
            return 0
        action = values[0].casefold()
        if action == "remove" and len(values) == 2:
            entries = load_registry()
            item = next((entry for entry in entries if entry.get("id") == values[1]), None)
            if item is None:
                self.output("Shortcut not found.")
                return 1
            try:
                remove_shortcut(item, entries)
            except Exception as exc:
                self.output(f"Could not remove shortcut: {exc}")
                return 1
            self.output("Shortcut removed.")
            return 0
        if action == "add" and len(values) >= 3:
            accelerator = values[-1]
            app = self._find_program(" ".join(values[1:-1]))
            if app is None:
                return 1
            try:
                item = add_shortcut(app, accelerator)
            except Exception as exc:
                self.output(f"Could not create shortcut: {exc}")
                return 1
            self.output(f"Shortcut created: {item['accelerator']} [{item['id']}]")
            return 0
        self.output("Usage: shortcuts list | shortcuts add <application> <accelerator> | shortcuts remove <id>")
        return 2

    def _issues(self):
        issues = self.result.issues
        self.output(f"Catalogue load: {len(issues)} issue(s), {len(self.result.errors)} error(s), {len(self.result.warnings)} warning(s)")
        for issue in issues:
            self.output(str(issue))
        return 1 if self.result.errors else 0
