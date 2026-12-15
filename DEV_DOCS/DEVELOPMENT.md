# Development Guide

A short guide for setting up, understanding, testing and preparing SoftHub for release.

## Requirements and run

SoftHub uses Python 3.9+, GTK 4 and PyGObject. It also expects a supported package manager (APT, DNF or Pacman) for automatic package installation. PolicyKit/`pkexec` is used for privileged actions when available.

Run from the project root:

```bash
python3 softhub.py
```

The catalogue editor is separate:

```bash
python3 data/builder.py
```

## Project structure

- `softhub.py` — application entry point.
- `core/` — application logic and data services.
- `ui/` — GTK interface.
- `package_managers/` — APT, DNF and Pacman integrations.
- `shortcuts/` — keyboard shortcut storage, runners and Xfce/GNOME/KDE adapters.
- `data/` — JSONL catalogue and its editor.
- `share/` — desktop entry and icon files used by installation.
- `assets/` — application assets.
- `packaging/` — system-wide install and uninstall scripts.
- `tests/` — automated tests.

For a component map and important constraints, read [`../AI_DOCS/PROJECT_CONTEXT.md`](../AI_DOCS/PROJECT_CONTEXT.md).

## How the main parts work

**Package Installer:** loads and validates `data/*.jsonl`, searches and filters records, displays source details, then delegates supported installation to the selected package-manager backend. Export writes selected catalogue information to Markdown or TXT; it does not install packages or query repositories.

**Program Manager:** uses GIO to discover desktop applications. User organization settings are stored per-user. Shortcut handling is separated into a shared manager and desktop-environment adapters. Commands that need authentication must not be run in the background.

## Tests and checks

Run these commands from the project root:

```bash
python3 -m unittest discover -s tests -v
python3 issues_test.py --check
python3 -m compileall -q core data package_managers shortcuts ui softhub.py issues_core.py issues_test.py
```

A passing automated suite is not a substitute for testing in a real GTK desktop session. For UI or desktop integration changes, test on the target desktop (especially file opening, application launching, shortcut registration and authentication prompts).

## Installation scripts

From the project root:

```bash
sudo ./packaging/install.sh
```

To remove the system-wide installation:

```bash
sudo ./packaging/uninstall.sh
```

Review scripts before running them with administrator privileges. The installer places application files under `/opt/softhub` and registers the desktop launcher and icon. Per-user preferences are separate and are intentionally retained by uninstall.

## Release cleanup

Do not commit generated files such as `__pycache__/`, `*.pyc`, test caches, virtual environments, logs, temporary files or local build output. Keep source files, catalogue JSONL, tests, icons, desktop-entry assets and the license. Do not delete source modules that contain the word `cache` (for example `core/size_cache.py`).

Before publishing, check:

- README commands and links match the current project.
- `LICENSE.txt`, sibling `AI_DOCS/` and `DEV_DOCS/`, tests and packaging scripts are included.
- `.gitignore` excludes local/generated files without excluding catalogue data.
- Installation and removal have been tested on a real supported desktop.
- User-visible changes are recorded in `CHANGELOG.md`.

## Contributing

Keep changes focused, explain the behavior change, include reproduction/test steps, add tests for logic changes and update relevant documentation. Do not add unverified installation commands to the catalogue. See [`../softhub/CONTRIBUTING.md`](../softhub/CONTRIBUTING.md).
