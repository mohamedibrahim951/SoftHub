import importlib
import os
import shlex
import shutil
import subprocess
import sys

from core.installer_manager import privileged_argv
from core.size_cache import SizeCache
from core.system_detector import detect

MIN_PYTHON = (3, 9)
RESTART_FLAG = "SOFTHUB_BOOTSTRAPPED"
OPTIONAL_KEY = "bootstrap|python-apt"
ACCESSIBILITY_LAUNCHERS = (
    "/usr/libexec/at-spi-bus-launcher",
    "/usr/lib/at-spi2-core/at-spi-bus-launcher",
    "/usr/lib/at-spi-bus-launcher",
    "/usr/lib64/at-spi-bus-launcher",
)

PACKAGES = {
    "gtk": {
        "apt": ["python3-gi", "gir1.2-gtk-4.0"],
        "dnf": ["python3-gobject", "gtk4"],
        "pacman": ["python-gobject", "gtk4"],
    },
    "polkit": {
        "apt": ["policykit-1"],
        "dnf": ["polkit"],
        "pacman": ["polkit"],
    },
    "python-apt": {
        "apt": ["python3-apt"],
    },
}

TITLES = {
    "gtk": "GTK 4 for Python",
    "polkit": "PolicyKit (pkexec)",
    "python-apt": "python-apt (exact size reading)",
}


def gtk_available():
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk
    except (ImportError, ValueError):
        return False
    return True


def polkit_available():
    return os.geteuid() == 0 or shutil.which("pkexec") is not None


def python_apt_available():
    try:
        import apt
        import apt_pkg
    except ImportError:
        return False
    return True


def default_checks():
    return {"gtk": gtk_available, "polkit": polkit_available, "python-apt": python_apt_available}


def find_missing(system, checks=None):
    checks = checks or default_checks()
    required = [name for name in ("gtk", "polkit") if not checks[name]()]
    optional = []
    if system.manager == "apt" and not checks["python-apt"]():
        optional.append("python-apt")
    return required, optional


def packages_for(names, manager):
    found = []
    for name in names:
        for package in PACKAGES.get(name, {}).get(manager, []):
            if package not in found:
                found.append(package)
    return found


def install_commands(manager, packages):
    if manager == "apt":
        return [["apt-get", "update"], ["apt-get", "install", "-y"] + list(packages)]
    if manager == "dnf":
        return [["dnf", "install", "-y"] + list(packages)]
    if manager == "pacman":
        return [["pacman", "-S", "--noconfirm", "--needed"] + list(packages)]
    return []


def install_script(manager, packages):
    return " && ".join(shlex.join(command) for command in install_commands(manager, packages))


def run_install(manager, packages):
    script = install_script(manager, packages)
    if not script:
        return False
    try:
        argv = privileged_argv(["/bin/sh", "-c", script])
        return subprocess.run(argv).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def restart():
    os.environ[RESTART_FLAG] = "1"
    os.execv(sys.executable, [sys.executable] + sys.argv)


def silence_missing_accessibility(environ=None, launchers=ACCESSIBILITY_LAUNCHERS):
    environ = os.environ if environ is None else environ
    if "GTK_A11Y" in environ:
        return False
    if any(os.path.exists(path) for path in launchers):
        return False
    environ["GTK_A11Y"] = "none"
    return True


def _titles(names):
    return ", ".join(TITLES[name] for name in names)


def ensure_ready(
    system=None,
    checks=None,
    ask=input,
    run=run_install,
    restart_program=restart,
    interactive=None,
    cache=None,
    out=print,
    environ=None,
    version=None,
):
    environ = os.environ if environ is None else environ
    interactive = sys.stdin.isatty() if interactive is None else interactive
    version = sys.version_info if version is None else version
    if tuple(version[:2]) < MIN_PYTHON:
        out(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer is required.")
        return False

    system = system or detect()
    required, optional = find_missing(system, checks)

    if required:
        manager = system.manager
        packages = packages_for(required, manager)
        if not manager or not packages:
            out(f"Missing: {_titles(required)}. Install them with your package manager and start again.")
            return False
        if environ.get(RESTART_FLAG):
            out(f"Still missing after installation: {_titles(required)}.")
            return False
        if interactive:
            answer = ask(f"Required tools are missing: {_titles(required)}. Install them now with {manager}? [Y/n] ")
            if answer.strip().lower() not in ("", "y", "yes"):
                out("The application cannot start without them.")
                return False
        out(f"Installing: {' '.join(packages)}")
        if not run(manager, packages):
            out("Installation failed. Install the packages manually and start again:")
            out("  " + install_script(manager, packages))
            return False
        importlib.invalidate_caches()
        restart_program()
        return True

    if optional and interactive:
        cache = cache if cache is not None else SizeCache()
        if cache.get(OPTIONAL_KEY, 10 ** 9) is None:
            cache.put(OPTIONAL_KEY, True)
            packages = packages_for(optional, system.manager)
            answer = ask(f"Optional: {_titles(optional)} gives exact sizes for apt. Install it now? [Y/n] ")
            if packages and answer.strip().lower() in ("", "y", "yes"):
                out(f"Installing: {' '.join(packages)}")
                if run(system.manager, packages):
                    importlib.invalidate_caches()
                else:
                    out("Optional installation failed. The application will use the slower method.")
    return True
