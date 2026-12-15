# SoftHub

## Quick start

Install the requirements for your Linux distribution listed below. From the repository root, start SoftHub with:

```bash
cd softhub
python3 softhub.py
```

Use **Package Installer** to browse the catalogue, review an application's details, select packages, and install them. Use **Program Manager** to find and launch applications already registered with your desktop, and organize Favorites or custom categories.

The source archive does not include the image and icon files. Download `Softhub_assets_and_icons.zip` separately when it is available. From the repository root, extract it and copy its files into the project:

```bash
unzip Softhub_assets_and_icons.zip -d Softhub_assets_and_icons
cp -a Softhub_assets_and_icons/assets/. softhub/assets/
cp -a Softhub_assets_and_icons/share/icons/. softhub/share/icons/
```

These files provide the full screenshots, thumbnails, and desktop launcher icons.

## About SoftHub

SoftHub is a GTK 4 desktop application with two workspaces:

- **Package Installer** searches the SoftHub software catalogue, shows installation methods for all documented sources, and installs through the active supported package manager.
- **Program Manager** discovers applications registered with the desktop environment, launches them, organizes Favorites and custom categories, manages keyboard shortcuts on supported desktops.

The two workspaces share one application window and one visual identity.

## Documentation

- [AI project context](AI_DOCS/PROJECT_CONTEXT.md) — architecture, current limits and safe change rules.
- [Development guide](DEV_DOCS/DEVELOPMENT.md) — setup, tests, installation scripts and release checklist.
- [Catalogue guide](DEV_DOCS/CATALOGUE.md) — JSONL format and how to maintain package records.
- [Contributing](CONTRIBUTING.md)
- [Changelog](softhub/CHANGELOG.md)
- [Research references](softhub/data/RESEARCH_REFERENCES.md)

## Supported package managers

Package Installer can execute installations through:

- APT — Debian, Ubuntu and compatible systems
- DNF — Fedora and compatible systems
- Pacman — Arch Linux and compatible systems

SoftHub detects the current distribution and selects the matching package manager. Other package managers are not supported for automatic installation in this version. Documented sources such as DEB, RPM, Flatpak, Snap, AppImage, AUR, Git repositories and direct URLs can still be displayed in More Details and included in exports, but those commands are documentation only and are not run automatically.

Program Manager uses the FreeDesktop application database through GIO. It displays visible desktop applications and launches them through their registered desktop entries. It does not assume that every application is an APT, DNF or Pacman package.

## Requirements

- Python 3.9 or newer
- GTK 4 and PyGObject
- PolicyKit support (`pkexec`) when the application is not started as root
- A supported package manager: APT, DNF or Pacman

On APT systems, `python3-apt` is optional. It can improve package-size estimates.

## Install the requirements

### Debian and Ubuntu

```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 policykit-1
```

Optional size support:

```bash
sudo apt install python3-apt
```

### Fedora

```bash
sudo dnf install python3 python3-gobject gtk4 polkit
```

### Arch Linux

```bash
sudo pacman -S python python-gobject gtk4 polkit
```

SoftHub checks required dependencies when it starts. On supported systems, it can offer to install missing dependencies.

## Run from the source folder

From the extracted archive folder, run:

```bash
cd softhub
python3 softhub.py
```

## Install the desktop launcher

From the repository root, run:

```bash
cd softhub
sudo ./packaging/install.sh
```

This installs SoftHub under `/opt/softhub`, adds the `softhub` command, and registers its desktop entry and application icon. To remove the system-wide files later, run this from the same extracted archive folder:

```bash
sudo ./packaging/uninstall.sh
```

Per-user preferences are kept in `~/.config/softhub/` and are not removed by the uninstall script. This includes Favorites, custom categories, hidden-category choices, pins and saved ordering.

## My Packages and Package Installer

1. Choose a category from the left side.
2. Choose a subcategory when one is shown.
3. Search by application name or description when needed.
4. Open **More Details** to read the description, license, requirements and every documented installation source. The current distribution's source label is highlighted in bold, and commands can be copied.
5. Select the applications you want to install.
6. Press **Install Selected**, review the list and confirm.
7. Authorize the installation when asked.

Right-click a catalogue item to **Pin Package**, move it up or down, or choose **Change Order...** and enter its position in the current category or subcategory list. Package order and pins are personal display preferences; they do not change the package manager's own package database or install order. Desktop information and welcome-style entries such as About applications are placed near the bottom by default, unless the user pins or manually orders them.

## Program Manager

1. Switch to **Program Manager**.
2. Choose **All Applications** or **Favorites** from the left side.
3. Search for an installed application.
4. Select an application tile to open it.
5. Use the star button to add or remove it from Favorites.
6. Open **Application information** to see its executable and desktop-entry path.
7. Choose **Open File Location** to open the folder containing the desktop entry.
8. Right-click an application to pin it, move it up or down, change its position, or move it into a custom category.

Use the plus button above the sidebar to create a custom category. Right-click a custom category to rename it, pin it, move it, or delete it. Deleting a custom category only removes the organization group; it does not uninstall or delete its applications. Right-click a built-in category to pin it, move it, or hide it. Hidden built-in categories can be restored from **Manage Hidden Categories**. **All Applications** and **Favorites** are permanent navigation sections.

Favorites are stored separately for each user. Entries that are no longer present in the desktop application database are removed from Favorites the next time Program Manager refreshes.

Linux applications often store their files in several directories. **Open File Location** opens the folder containing the application's desktop shortcut; it does not claim that all of the application's files are in that folder.

Program Manager supports launching, searching, Favorites, custom categories, pins, saved ordering, application details, opening the desktop-entry folder, and keyboard shortcuts. Keyboard shortcut targets can be applications, files, folders, or commands. Program targets use the system default application or the recommended applications registered for the file type; a custom command can be used when no recommended application is available. Command shortcuts accept multiple lines and run in sequence. Commands containing `sudo`, `doas` or `pkexec` are forced into a terminal so authentication is not attempted in the background. Automatic global keyboard-shortcut creation and removal are currently supported on Xfce and GNOME. KDE Plasma opens its shortcut settings because automatic KDE integration is not complete yet. Its ordering and category preferences are stored per user and do not alter system package files. A safe package-aware uninstall workflow is not included in this version.

## Filters

- **Hardware Class** filters the catalogue's `weight` value. It does not benchmark or detect your computer's hardware.
- **RAM** compares the number you enter with each application's minimum RAM requirement. You can enter values such as `512MB`, `2048MB` or `4GB`. A number without a unit means MB. Records with unknown RAM requirements remain visible.
- **Interface** filters GUI, TUI, CLI and web applications.
- **License** filters by the license text stored in the catalogue.

The hardware requirements are catalogue guidance. They are not a live compatibility test for your computer.

## Installation output

During installation, SoftHub opens a progress window. It shows the current application, live command output and a final result for each selected application. Standard output and error output are shown together. You can cancel a running batch from this window.

A successful application is removed from the current selection. Failed applications remain selected so you can review them.

## Edit the application catalogue

The catalogue editor is a separate tool. To open it, run:

```bash
cd softhub
python3 data/builder.py
```

The catalogue uses JSONL files. Each non-empty line is one application record. The main application reads only `*.jsonl` files directly inside the `data/` folder. Ordinary `.json` files are not catalogue input.

The catalogue editor supports the fields shown in its form. It does not currently preserve every custom metadata field that may exist in a record. Read the database guide before editing records that contain extra metadata.

## Developer documentation

Maintainers should start with [`DEV_DOCS/DEVELOPMENT.md`](DEV_DOCS/DEVELOPMENT.md), [`DEV_DOCS/CATALOGUE.md`](DEV_DOCS/CATALOGUE.md) and [`CONTRIBUTING.md`](CONTRIBUTING.md). AI-assisted maintainers should read [`AI_DOCS/PROJECT_CONTEXT.md`](AI_DOCS/PROJECT_CONTEXT.md). User setup and feature instructions are summarized in this README. The database issue checker can be run without opening GTK:

```bash
cd softhub
python3 issues_test.py --check
```


## Current feature set

- **Package Installer**: browse the package catalogue, review installation commands, choose available supported package sources, and install with the current system package manager.
- **My Packages**: use the catalogue sidebar and its filters, pins, ordering, and export actions.
- **Program Manager**: discover desktop applications, launch them, organize Favorites and custom categories.
- **Keyboard shortcuts**: automatic shortcut creation and removal are available for Xfce and GNOME. KDE Plasma is detected and its shortcut settings can be opened, but automatic KDE shortcut management is not implemented yet.
- **Export**: export a package, selected packages, one category, or multiple categories as Markdown or plain text. Choose fields such as schema version, name, description, package names, sizes, dependencies, and available installation commands.

## Installation source records

The catalogue can document source methods including APT, DNF, Pacman, GitHub, DEB, RPM, Flatpak, Snap, AppImage, AUR, Git repositories, source builds, and direct URLs. The More Details view can display documented commands for every source. Documentation-only source entries are not automatically executable: installation is still limited to the package-manager backends supported by the current SoftHub build (APT, DNF, and Pacman, plus GitHub release resolution through those backends). Do not add untrusted commands to the catalogue.


## Export package information

Right-click a package or category to export its data. The Export menu can also export selected packages or multiple categories. Choose individual fields such as schema version, package name, category, description, package names for each source, catalogue sizes, dependencies, recommendations, alternative versions and all documented installation/download commands. Exports can be saved as Markdown (`.md`) or plain text (`.txt`). Export preparation runs in a background thread so the GTK interface remains responsive. Export uses saved catalogue data only; it does not run APT, DNF, Pacman or network queries. A value that is not stored in the catalogue is shown as not specified.

Category launcher creation has been removed. SoftHub cleans up only legacy category launchers it created in earlier versions; unrelated desktop launchers are left untouched.
