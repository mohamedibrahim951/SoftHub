# SoftHub

SoftHub is a Linux software catalogue, installer and desktop Program Manager. It has three ways to use the same application:

- **Simple Mode** is a lightweight program-manager style interface for everyday browsing, details, installation and launching.
- **GUI** is the full graphical application, with advanced catalogue filters, multi-select installation, source selection, exports, organization and keyboard shortcut management.
- **CLI** provides the full feature set through commands in an interactive terminal or one-shot command calls.

All three modes share the same catalogue, core services, package-manager integrations, user preferences and safety checks. They are interfaces to one tool, not separate implementations.

Read the shared product contract in [`../MODE_DEFINITIONS.md`](../MODE_DEFINITIONS.md) before adding or changing modes.

## Choose a mode

Run SoftHub from a terminal or from the repository root:

```bash
./run.sh
```

The startup selector offers Simple Mode, GUI (Full Mode) and CLI. When SoftHub is opened from the desktop applications menu, the graphical selector is shown. If a terminal is attached, the text selector is shown. The desktop launcher does not force users into a terminal.

You can also open a mode directly:

```bash
./run.sh --mode simple
./run.sh --mode gui
./run.sh --mode cli
```

The full GUI has a **Simple Mode** button. Simple Mode has a **Full GUI** button.

## Simple Mode

Simple Mode is intentionally compact. It is designed as a small application manager with a search field, category filter and short application list.

For catalogue applications it provides:

- Search and category filtering.
- Basic application information and available installation sources.
- Installation through the current supported package manager.
- Confirmation and system authentication before package changes.

For installed desktop applications it provides:

- Search and category filtering.
- Application details.
- Launching through the desktop application database.
- Per-user Favorites.

Advanced filters, multi-select installation, detailed source selection, exports, custom organization and shortcut management remain in the full GUI or CLI. Simple Mode uses the same core install and discovery services, not a separate package manager.

## GUI (Full Mode)

The full GUI has two workspaces in one window:

- **Package Installer / My Packages** browses the SoftHub software catalogue, shows installation methods for documented sources and installs through the active supported package manager.
- **Program Manager** discovers desktop applications registered with the desktop environment, launches them, organizes Favorites and custom categories, and manages keyboard shortcuts on supported desktops.

The full GUI includes catalogue search, Hardware Class/RAM/Interface/License filters, application details, optional dependency controls, multi-select installs, source selection, install ordering, progress output, Markdown/TXT exports, Program Manager categories and shortcut tools.

## CLI

The CLI does not require GTK or a graphical display. It supports an interactive shell and one-shot commands. It uses the same catalogue, source resolution, package-manager backends, export functions, desktop application database, Favorites and shortcut registry as the graphical modes.

Start the interactive CLI:

```bash
./run.sh --mode cli
```

Examples of one-shot commands:

```bash
./run.sh --mode cli categories
./run.sh --mode cli list browsers
./run.sh --mode cli search chromium
./run.sh chromium details
./run.sh chromium install
./run.sh --mode cli programs
./run.sh --mode cli program "Firefox ESR" launch
./run.sh --mode cli favorites
```

The item-first form is supported, so you can request details or an installation from the item's name:

```bash
softhub chromium details
softhub chromium install
```

### CLI commands

| Command | Purpose |
|---|---|
| `categories` | List catalogue categories |
| `list [category]` | List catalogue applications |
| `search <words>` | Search the catalogue |
| `<application> details` | Show catalogue application details and documented sources |
| `<application> install` | Prepare and confirm installation |
| `install <application> [--no-recommends]` | Install using the active package manager |
| `export --query <words> --format md|txt --output <path>` | Export matching records |
| `export --category <category> --format md|txt --output <path>` | Export a category |
| `programs [words]` | List or search installed desktop applications |
| `program <name> details` | Show installed application information |
| `program <name> launch` | Launch an application through GIO |
| `program <name> location` | Show executable and desktop-entry locations |
| `favorite add|remove <name>` | Change Favorites |
| `category list|create|rename|delete|assign|unassign` | Manage custom Program Manager categories |
| `pin` / `unpin` | Pin or unpin an app or category |
| `hide` / `show category <id>` | Change built-in category visibility |
| `shortcuts list|add|remove` | Manage supported desktop shortcuts |
| `issues` | Report catalogue loading/validation issues |
| `help` | Show all CLI commands |

The complete command syntax is available from the CLI with `help`.

### CLI installation safety

Package installation requires an interactive terminal so SoftHub can ask for confirmation and authorization. When running as a regular user, SoftHub uses an authenticated `sudo` session when available, or the system's supported privileged command path. It checks the catalogue directory and JSONL files before executing catalogue commands. Installation is never started from a non-interactive command with no opportunity to confirm.

## Supported package managers

Package Installer can execute installations through:

- APT - Debian, Ubuntu and compatible systems.
- DNF - Fedora and compatible systems.
- Pacman - Arch Linux and compatible systems.

SoftHub detects the current distribution and selects the matching package manager. Other package managers are not supported for automatic installation in this version. Documented sources such as DEB, RPM, Flatpak, Snap, AppImage, AUR, Git repositories and direct URLs can still be displayed in More Details and included in exports, but those commands are documentation only and are not run automatically.

Program Manager uses the FreeDesktop application database through GIO. It displays visible desktop applications and launches them through their registered desktop entries. It does not assume that every application is an APT, DNF or Pacman package.

## Requirements

- Python 3.9 or newer.
- GTK 4 and PyGObject for Simple Mode and GUI.
- A supported package manager (APT, DNF or Pacman) for automatic installation.
- `sudo` or PolicyKit/`pkexec` for privileged actions when SoftHub is not started as root.

Catalogue, package, search, details, dependency-query and export commands do not require GTK, PyGObject or a graphical display. Program Manager commands (`programs`, `program`, Favorites and shortcut operations) use the desktop session services; on systems where these services are exposed through GIO, PyGObject/GIO must also be installed. These commands still do not require GTK or opening a GUI.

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

SoftHub checks required graphical dependencies when Simple Mode or GUI starts. The CLI avoids GTK checks.

## Run from source

From the repository root:

```bash
./run.sh
```

Or from the `softhub/` application folder:

```bash
./run.sh
```

The catalogue editor is a separate tool:

```bash
python3 data/builder.py
```

## Install the desktop launcher

From the repository root:

```bash
sudo ./softhub/packaging/install.sh
```

This installs SoftHub under `/opt/softhub`, adds the `softhub` command, and registers its desktop entry and application icon. The desktop launcher opens the mode selector. To remove the system-wide files later, run:

```bash
sudo ./softhub/packaging/uninstall.sh
```

Per-user preferences are kept in `~/.config/softhub/` and are not removed by the uninstall script. This includes Favorites, custom categories, hidden-category choices, pins, saved ordering and keyboard shortcut records.

## Full GUI: Package Installer / My Packages

1. Choose a category from the left side.
2. Choose a subcategory when one is shown.
3. Search by application name or description when needed.
4. Open **More Details** to read the description, license, requirements and every documented installation source. The current distribution's source label is highlighted, and commands can be copied.
5. Select the applications you want to install.
6. Press **Install Selected**, review the list and confirm.
7. Authorize the installation when asked.

Right-click a catalogue item to pin it, move it up or down, or choose **Change Order...** and enter its position in the current category or subcategory list. Package order and pins are personal display preferences; they do not change the package manager's database or install order. Desktop information and welcome-style entries are placed near the bottom by default, unless the user pins or manually orders them.

## Full GUI: Program Manager

1. Switch to **Program Manager**.
2. Choose **All Applications** or **Favorites** from the left side.
3. Search for an installed application.
4. Select an application tile to open it.
5. Use the star button to add or remove it from Favorites.
6. Open **Application information** to see its executable and desktop-entry path.
7. Choose **Open File Location** to open the folder containing the desktop entry.
8. Right-click an application to pin it, move it up or down, change its position, or move it into a custom category.

Use the plus button above the sidebar to create a custom category. Right-click a custom category to rename it, pin it, move it or delete it. Deleting a custom category only removes the organization group; it does not uninstall applications. Right-click a built-in category to pin it, move it or hide it. Hidden built-in categories can be restored from **Manage Hidden Categories**. **All Applications** and **Favorites** are permanent navigation sections.

Favorites are stored separately for each user. Entries that are no longer present in the desktop application database are removed from Favorites the next time Program Manager refreshes.

Linux applications often store their files in several directories. **Open File Location** opens the folder containing the application's desktop shortcut; it does not claim that all of the application's files are in that folder.

Program Manager supports launching, searching, Favorites, custom categories, pins, saved ordering, application details, opening the desktop-entry folder and keyboard shortcuts. Keyboard shortcut targets can be applications, files, folders or commands. Program targets use the system default application or the recommended applications registered for the file type; a custom command can be used when no recommended application is available. Command shortcuts accept multiple lines and run in sequence. Commands containing `sudo`, `doas` or `pkexec` are forced into a terminal so authentication is not attempted in the background. Automatic global keyboard-shortcut creation and removal are currently supported on Xfce and GNOME. KDE Plasma opens its shortcut settings because automatic KDE integration is not complete yet. A safe package-aware uninstall workflow is not included in this version.

## Filters

- **Hardware Class** filters the catalogue's `weight` value. It does not benchmark or detect your computer's hardware.
- **RAM** compares the number you enter with each application's minimum RAM requirement. You can enter values such as `512MB`, `2048MB` or `4GB`. A number without a unit means MB. Records with unknown RAM requirements remain visible.
- **Interface** filters GUI, TUI, CLI and web applications.
- **License** filters by the license text stored in the catalogue.

The hardware requirements are catalogue guidance. They are not a live compatibility test for your computer.

## Installation output

During installation, the full GUI opens a progress window. It shows the current application, live command output and a final result for each selected application. Standard output and error output are shown together. You can cancel a running batch from this window. A successful application is removed from the current selection; failed applications remain selected so you can review them.

Simple Mode shows a compact progress window for a single selected application. CLI prints the package-manager output directly in the terminal.

## Edit the application catalogue

The catalogue editor is a separate tool. Run it from the `softhub/` folder:

```bash
python3 data/builder.py
```

The catalogue uses JSONL files. Each non-empty line is one application record. The main application reads only `*.jsonl` files directly inside the `data/` folder. Ordinary `.json` files are not catalogue input.

The catalogue editor supports the fields shown in its form. It does not currently preserve every custom metadata field that may exist in a record. Read the catalogue guide before editing records that contain extra metadata.

## Documentation

- [Shared mode definitions](../MODE_DEFINITIONS.md)
- [AI project context](../AI_DOCS/PROJECT_CONTEXT.md)
- [Development guide](../DEV_DOCS/DEVELOPMENT.md)
- [Catalogue guide](../DEV_DOCS/CATALOGUE.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)
- [Research references](data/RESEARCH_REFERENCES.md)

AI-assisted maintainers should read the project context before editing. Run the database issue checker without opening GTK:

```bash
python3 issues_test.py --check
```

## Installation source records

The catalogue can document source methods including APT, DNF, Pacman, GitHub, DEB, RPM, Flatpak, Snap, AppImage, AUR, Git repositories, source builds and direct URLs. The More Details view can display documented commands for every source. Documentation-only source entries are not automatically executable: installation is allowed only through supported package-manager backend paths.

## Safety and current limits

- Never execute a displayed command just because it appears in More Details. Only the supported install path can execute catalogue commands after confirmation and authentication.
- Do not manually delete files owned by packages. Package removal is not included as a SoftHub feature.
- Program Manager discovers visible desktop applications, not every installed package or command-line utility.
- **Open File Location** opens the desktop-entry folder (or the executable's folder where the CLI location command is used), not a single unified application directory.
- Hardware Class and RAM filters use catalogue metadata; they are not live benchmarks or compatibility tests.
- Automatic shortcut registration/removal is implemented for Xfce and GNOME. KDE settings can be opened, but automatic KDE shortcut editing is not implemented.
