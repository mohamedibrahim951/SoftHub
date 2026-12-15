# SoftHub — AI Project Context

Read this file before changing SoftHub. The source code is authoritative; if this guide is outdated, follow the code and update this document.

## What the project is

SoftHub is a Python + GTK 4 desktop application with two workspaces in one window:

- **Package Installer / My Packages:** browses a local software catalogue, shows documented installation methods, and installs through supported package-manager backends.
- **Program Manager:** discovers desktop applications, launches them, organizes Favorites and custom categories, shows application locations, and manages keyboard shortcuts where desktop integration is available.

## Architecture at a glance

```text
softhub.py
  └─ core/bootstrap.py
      └─ ui/main_window.py
          ├─ Package Installer
          │   ├─ core/data_loader.py + data_validator.py
          │   ├─ core/search_engine.py
          │   ├─ core/source_details.py + package_export.py
          │   └─ package_managers/ (APT, DNF, Pacman)
          └─ Program Manager
              ├─ core/desktop_applications.py (GIO)
              ├─ core/program_preferences.py
              └─ shortcuts/ (storage, command runners, DE adapters)
```

Main code areas:

| Path | Responsibility |
|---|---|
| `core/` | Catalogue, validation, search, install orchestration, preferences and export logic |
| `ui/` | GTK windows, views, dialogs and styling |
| `package_managers/` | APT, DNF and Pacman backends |
| `shortcuts/` | Shortcut storage, target opening and desktop adapters |
| `data/*.jsonl` | Runtime catalogue records; only files directly in this folder are loaded |
| `data/builder.py` | Separate GTK catalogue editor |
| `share/` | Desktop entry and installed icon assets |
| `assets/` | Application artwork and runtime assets |
| `packaging/` | System-wide install and uninstall scripts |
| `tests/` | Automated tests and GTK test stubs |

## Important behavior and limits

- Automatic package installation is supported through **APT, DNF and Pacman**. Other catalogue sources can be displayed/exported but are not automatically installed by those backends.
- GitHub release entries are installable only when they contain a usable manager-specific command block.
- Program Manager discovers visible desktop applications through GIO/desktop entries. It is not a complete inventory of every installed package or command-line tool.
- **Open File Location** opens the folder containing the desktop entry, not a single unified folder containing every application file.
- No package-aware uninstall workflow is currently provided. Never delete package files manually.
- Hardware Class and RAM filters use catalogue metadata; they are not live benchmarks or hardware compatibility tests.
- Automatic keyboard shortcut registration/removal is implemented for **Xfce and GNOME**. KDE currently opens its shortcut settings; automatic KDE editing is not implemented.
- Category launcher creation was removed. Do not re-add it without a new product decision.
- Favorites, category organization, pins, ordering and shortcut data are user preferences. Keep them in the user's configuration directory, not in the source tree or `/opt/softhub`.

## Data and command safety

- Runtime catalogue format is JSONL. One non-empty line is one record. IDs must be unique across all category files.
- Do not execute a source command merely because it is displayed in More Details. Only supported backend paths may perform installation, after the user confirms and authenticates.
- Do not treat `.desktop` files as ordinary executable documents. Use GIO/desktop integration to launch or open files.
- Do not use `chmod` as a way to open a document or desktop entry.
- Do not manually remove files owned by packages. Package changes belong to the system package manager and must show its transaction plan.
- `core/size_cache.py` is application source code, not a generated cache; never delete it as cleanup.

## Working rules for AI-assisted changes

1. Inspect the relevant implementation before editing; do not infer behavior from UI labels alone.
2. Keep UI (`ui/`), application logic (`core/`), package backends (`package_managers/`) and desktop integration (`shortcuts/`) separated.
3. Preserve existing user data and preferences during upgrades. Avoid destructive migrations.
4. Add/update tests for logic changes. Stub-based tests do not prove real GTK/desktop integration works.
5. Run the checks listed in `../DEV_DOCS/DEVELOPMENT.md`.
6. Update this file when architecture, supported behavior or safety boundaries change. Update `README.md` when user-visible behavior changes.

## Where to read next

- Developer workflow and tests: [`../DEV_DOCS/DEVELOPMENT.md`](../DEV_DOCS/DEVELOPMENT.md)
- Catalogue format: [`../DEV_DOCS/CATALOGUE.md`](../DEV_DOCS/CATALOGUE.md)
- User-facing setup and features: [`../softhub/README.md`](../softhub/README.md)
