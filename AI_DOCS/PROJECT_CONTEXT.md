# SoftHub — AI Project Context

Read this file before changing SoftHub. The source code is authoritative; if this guide is outdated, follow the code and update this document.

## What the project is

SoftHub is a Linux software catalogue, installer and desktop Program Manager. It has three user-facing modes that share one data model and one core implementation:

- **Simple Mode:** a lightweight application-manager interface for common browsing, details, installation and launching tasks.
- **GUI:** the complete GTK 4 graphical interface, including advanced catalogue filters, multi-select installation, source choices, export, Program Manager organization and shortcut management.
- **CLI:** command-line access to the same core functions, with an interactive shell and one-shot commands such as `softhub chromium details`.

The shared mode contract is documented in [`../MODE_DEFINITIONS.md`](../MODE_DEFINITIONS.md). Do not redefine the modes separately in SoftHub.

## Architecture at a glance

```text
softhub.py
  ├─ core/cli.py
  │   ├─ core/data_loader.py + data_validator.py
  │   ├─ core/search_engine.py
  │   ├─ core/installer_manager.py + package_managers/
  │   ├─ core/package_export.py
  │   ├─ core/desktop_applications.py + program_preferences.py
  │   └─ shortcuts/
  └─ GTK application
      ├─ ui/simple_window.py (Simple Mode)
      └─ ui/main_window.py (full GUI)
          ├─ Package Installer / My Packages
          └─ Program Manager
```

## Component map

| Path | Responsibility |
|---|---|
| `softhub.py` | Mode selection and application entry point |
| `core/` | Catalogue, validation, search, install orchestration, preferences and export logic; `core/cli.py` provides the CLI frontend |
| `ui/` | GTK windows, views, dialogs and styling; `ui/simple_window.py` is the lightweight interface |
| `package_managers/` | APT, DNF and Pacman integrations |
| `shortcuts/` | Shortcut storage, runners and Xfce/GNOME/KDE adapters |
| `data/*.jsonl` | Runtime catalogue; only files directly in this folder are loaded |
| `data/builder.py` | Separate GTK catalogue editor |
| `share/` | Desktop entry and installed icon files |
| `assets/` | Application artwork and runtime assets |
| `packaging/` | System-wide install and uninstall scripts |
| `tests/` | Automated tests |

## Mode behavior

### Simple Mode

- Keep the screen compact and focused on common tasks.
- The current implementation provides catalogue search/category filtering, application details, package installation, installed desktop-application search/launch, and Favorites.
- Do not duplicate package-manager or catalogue logic in this window.
- Provide a route to the full GUI.

### Full GUI

- `ui/main_window.py` remains the complete graphical workspace.
- It includes Package Installer / My Packages and Program Manager.
- Preserve advanced features such as source selection, install ordering, filters, exports, categories, pins, Favorites and keyboard shortcut management.

### CLI

- `core/cli.py` must not import GTK or require a display server.
- Support both interactive and one-shot usage.
- Item-first syntax such as `softhub chromium details` is supported in addition to verb-first commands.
- CLI operations must call the shared core functions, not reimplement catalogue parsing, source resolution, export formatting or package installation.
- Package installation requires an interactive confirmation and authentication step. Catalogue commands are not executed without checking catalogue file permissions.
- Program Manager commands use GIO desktop application discovery and the same user preferences, Favorites and shortcut registry as the GUI.

## Important behavior and limits

- Automatic package installation is supported through **APT, DNF and Pacman**. Other catalogue sources can be displayed/exported but are not automatically installed by those backends.
- GitHub release entries are installable only when they contain a usable manager-specific command block.
- Program Manager discovers visible desktop applications through GIO/desktop entries. It is not a complete inventory of every installed package or command-line tool.
- **Open File Location** opens the folder containing the application's desktop shortcut or executable; it does not claim that all application files are in that folder.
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
3. Keep Simple Mode, GUI and CLI connected to shared core services.
4. Preserve existing user data and preferences during upgrades. Avoid destructive migrations.
5. Add/update tests for logic changes. Stub-based tests do not prove real GTK/desktop integration works.
6. Run the checks listed in `../DEV_DOCS/DEVELOPMENT.md`.
7. Update this file when architecture, supported behavior or safety boundaries change. Update `README.md` when user-visible behavior changes.

## Where to read next

- Shared mode definitions: [`../MODE_DEFINITIONS.md`](../MODE_DEFINITIONS.md)
- Developer workflow and tests: [`../DEV_DOCS/DEVELOPMENT.md`](../DEV_DOCS/DEVELOPMENT.md)
- Catalogue format: [`../DEV_DOCS/CATALOGUE.md`](../DEV_DOCS/CATALOGUE.md)
- User setup and features: [`../softhub/README.md`](../softhub/README.md)
