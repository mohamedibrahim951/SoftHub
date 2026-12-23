# Development Guide

A short guide for setting up, understanding, testing and preparing SoftHub for release.

## Requirements and run

SoftHub uses Python 3.9 or newer. The full GUI and Simple Mode use GTK 4 and PyGObject. Package installation uses the detected supported package manager and requires authorization when not running as root. The CLI does not require GTK or a display server. Catalogue, package, details, dependency and export commands can run without PyGObject; desktop Program Manager commands that query or launch installed applications use GIO through PyGObject.

From the repository root:

```bash
./run.sh
```

The mode selector offers CLI, Simple Mode and the full GUI. Explicit mode commands are also available:

```bash
./run.sh --mode cli
./run.sh --mode simple
./run.sh --mode gui
```

Run a one-shot CLI command:

```bash
./run.sh --mode cli search chromium
./run.sh chromium details
./run.sh chromium install
```

Run the catalogue editor separately from the application folder:

```bash
cd softhub
python3 data/builder.py
```

## Shared mode contract

Read [`../MODE_DEFINITIONS.md`](../MODE_DEFINITIONS.md) before creating or changing an interface mode. Simple Mode is a lightweight frontend, GUI is the full graphical frontend, and CLI provides the full feature coverage using commands. All modes must reuse the same core services and safety rules.

## Project structure

- `softhub.py` — mode selection and application entry point.
- `core/` — application logic and data services; `core/cli.py` is the CLI frontend.
- `ui/` — GTK interface; `ui/simple_window.py` is Simple Mode and `ui/main_window.py` is the full GUI.
- `package_managers/` — APT, DNF and Pacman integrations.
- `shortcuts/` — keyboard shortcut storage, runners and desktop adapters.
- `data/` — JSONL catalogue and its editor.
- `share/` — desktop entry and icon files used by installation.
- `assets/` — application assets.
- `packaging/` — system-wide install and uninstall scripts.
- `tests/` — automated tests.

For the complete component map and important constraints, read [`../AI_DOCS/PROJECT_CONTEXT.md`](../AI_DOCS/PROJECT_CONTEXT.md).

## Tests and checks

Run these commands from the repository root:

```bash
cd softhub
python3 -m unittest discover -s tests -v
python3 issues_test.py --check
python3 -m compileall -q core data package_managers shortcuts ui softhub.py issues_core.py issues_test.py
python3 softhub.py --mode cli search firefox
```

A passing automated suite is not a substitute for testing in a real GTK desktop session. Test Simple Mode and the full GUI separately on the target desktop, especially application launching, installation confirmation, authentication prompts, progress and mode switching.

## Installation scripts

From the repository root:

```bash
sudo ./softhub/packaging/install.sh
```

To remove the system-wide installation:

```bash
sudo ./softhub/packaging/uninstall.sh
```

Review scripts before running them with administrator privileges. The installer places application files under `/opt/softhub` and registers the desktop launcher and icon. Per-user preferences are separate and are intentionally retained by uninstall.

## Release cleanup

Do not commit generated files such as `__pycache__/`, `*.pyc`, test caches, virtual environments, logs, temporary files or local build output. Keep source files, catalogue JSONL, tests, icons, desktop-entry assets and the license. Do not delete source modules that contain the word `cache` (for example `core/size_cache.py`).

Before publishing, check:

- README commands and links match the current project.
- `MODE_DEFINITIONS.md`, `LICENSE.txt`, sibling `AI_DOCS/` and `DEV_DOCS/`, tests and packaging scripts are included.
- `.gitignore` excludes local/generated files without excluding catalogue data or assets.
- CLI catalogue/package commands work without GTK; desktop Program Manager commands have GIO/PyGObject available; both graphical modes work in a real GTK session.
- Installation and removal have been tested on a real supported desktop.
- User-visible changes are recorded in `CHANGELOG.md`.

## Contributing

Keep changes focused, explain the behavior change, include reproduction/test steps, add tests for logic changes and update relevant documentation. Do not add unverified installation commands to the catalogue. See [`../softhub/CONTRIBUTING.md`](../softhub/CONTRIBUTING.md).
