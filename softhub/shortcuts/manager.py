import json
import os
import re
import shlex
import shutil
import uuid
from pathlib import Path

from shortcuts.backends import gnome, kde, xfce


# User-owned shortcut storage. No passwords or root state are stored.
def shortcuts_dir(config_home=None):
    if config_home is None:
        value = os.environ.get("XDG_CONFIG_HOME")
        config_home = Path(value) if value else Path.home() / ".config"
    return Path(config_home) / "softhub" / "shortcuts"


def config_path(config_home=None):
    """Return the JSONL registry path (kept as the public compatibility API)."""
    return shortcuts_dir(config_home) / "shortcuts.jsonl"


def legacy_config_path(config_home=None):
    if config_home is None:
        value = os.environ.get("XDG_CONFIG_HOME")
        config_home = Path(value) if value else Path.home() / ".config"
    return Path(config_home) / "softhub" / "keyboard-shortcuts.json"


def runners_dir(config_home=None):
    return shortcuts_dir(config_home) / "runners"


def _valid_item(item):
    if not isinstance(item, dict):
        return None
    required = ("id", "accelerator", "backend", "backend_id", "command")
    if not all(isinstance(item.get(key), str) and item[key] for key in required):
        return None
    result = dict(item)
    result.setdefault("type", "application")
    result.setdefault("mode", "background")
    result.setdefault("enabled", True)
    return result


def load_registry(path=None):
    target = Path(path) if path else config_path()
    items = []
    try:
        with target.open(encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if line:
                    item = _valid_item(json.loads(line))
                    if item:
                        items.append(item)
        return items
    except FileNotFoundError:
        # One-time migration from the former JSON array format.
        legacy = legacy_config_path() if path is None else None
        if legacy and legacy.is_file():
            try:
                old = json.loads(legacy.read_text(encoding="utf-8"))
                migrated = [_valid_item(item) for item in old if _valid_item(item)] if isinstance(old, list) else []
                if migrated:
                    save_registry(migrated)
                    return migrated
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
        return []
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []


def save_registry(items, path=None):
    target = Path(path) if path else config_path()
    temporary = target.with_name(target.name + ".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        lines = "".join(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n" for item in items)
        temporary.write_text(lines, encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(target)
        return True
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def normalize_command_script(value):
    if not isinstance(value, str):
        raise ValueError("Enter at least one command.")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError("Enter at least one command.")
    return text


def command_requires_authentication(value):
    text = normalize_command_script(value)
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
        lexer.whitespace_split = True
        lexer.whitespace = " \t\r"
        lexer.commenters = "#"
        tokens = list(lexer)
    except ValueError:
        tokens = text.split()
    separators = {";", "&", "&&", "|", "||", "(", ")", "\n"}
    segments = [[]]
    for token in tokens:
        if token in separators:
            if segments[-1]:
                segments.append([])
        else:
            segments[-1].append(token)
    skip_words = {"!", "if", "then", "else", "elif", "do", "command", "exec", "env", "nohup", "time"}
    for segment in segments:
        index = 0
        while index < len(segment) and segment[index] in skip_words:
            index += 1
        while index < len(segment) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", segment[index]):
            index += 1
        if index >= len(segment):
            continue
        executable = Path(segment[index]).name
        if executable in {"sudo", "doas", "pkexec"}:
            return True
        if executable in {"sh", "bash", "dash", "zsh"} and "-c" in segment[index + 1:]:
            command_index = segment.index("-c", index + 1) + 1
            if command_index < len(segment):
                try:
                    if command_requires_authentication(segment[command_index]):
                        return True
                except ValueError:
                    pass
    return False


def _write_runner(item, command, mode="background", config_home=None):
    script = normalize_command_script(command)
    requires_auth = command_requires_authentication(script)
    if requires_auth:
        mode = "terminal"
    directory = runners_dir(config_home)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / item["id"]
    shell_script = "set -e\n" + script
    if mode == "terminal":
        terminal_names = ("gnome-terminal", "konsole", "xfce4-terminal", "mate-terminal", "x-terminal-emulator")
        terminal = next((shutil.which(name) for name in terminal_names if shutil.which(name)), None)
        if not terminal:
            raise RuntimeError("A terminal emulator is required for this command, but none was found.")
        keep_open = (
            "set +e\n(\n" + shell_script + "\n)\n"
            + "status=$?\nprintf '\\nCommand finished with status %s. Press Enter to close...' \"$status\"\n"
            + "read -r\nexit \"$status\""
        )
        terminal_name = Path(terminal).name
        shell_command = f"bash -lc {shlex.quote(keep_open)}"
        if terminal_name == "gnome-terminal":
            body = f"{shlex.quote(terminal)} -- bash -lc {shlex.quote(keep_open)}"
        elif terminal_name == "konsole":
            body = f"{shlex.quote(terminal)} -e bash -lc {shlex.quote(keep_open)}"
        elif terminal_name in {"xfce4-terminal", "mate-terminal"}:
            body = f"{shlex.quote(terminal)} --command={shlex.quote(shell_command)}"
        else:
            body = f"{shlex.quote(terminal)} -e bash -lc {shlex.quote(keep_open)}"
    else:
        body = f"sh -c {shlex.quote(shell_script)}"
    path.write_text("#!/bin/sh\nset -u\n" + body + "\n", encoding="utf-8")
    os.chmod(path, 0o700)
    return str(path)


def normalize_accelerator(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Enter a keyboard shortcut such as Ctrl+Alt+F.")
    raw = value.strip()
    if raw.startswith("<"):
        tokens = re.findall(r"<([^>]+)>", raw)
        key = raw[raw.rfind(">") + 1:]
        if not tokens or not key:
            raise ValueError("Use modifier keys and one regular key.")
        modifiers = []
        for token in tokens:
            normalized = _modifier(token)
            if normalized not in modifiers:
                modifiers.append(normalized)
        if not modifiers:
            raise ValueError("A global shortcut must include at least one modifier key.")
        return "".join(f"<{modifier}>" for modifier in modifiers) + _key(key)
    parts = [item.strip() for item in raw.split("+") if item.strip()]
    if len(parts) < 2:
        raise ValueError("Include a modifier, for example Ctrl+Alt+F.")
    modifiers = []
    for item in parts[:-1]:
        normalized = _modifier(item)
        if normalized not in modifiers:
            modifiers.append(normalized)
    key = _key(parts[-1])
    if not modifiers:
        raise ValueError("A global shortcut must include at least one modifier key.")
    return "".join(f"<{modifier}>" for modifier in modifiers) + key


def display_accelerator(value):
    if not isinstance(value, str):
        return ""
    output = value
    for source, target in {"<Control>": "Ctrl+", "<Alt>": "Alt+", "<Shift>": "Shift+", "<Super>": "Super+", "<Mod4>": "Super+"}.items():
        output = output.replace(source, target)
    return output.rstrip("+")


def _modifier(value):
    mapping = {"ctrl": "Control", "control": "Control", "ctl": "Control", "alt": "Alt", "option": "Alt", "shift": "Shift", "super": "Super", "meta": "Super", "win": "Super", "windows": "Super", "mod4": "Mod4"}
    key = value.strip().casefold()
    if key not in mapping:
        raise ValueError(f"Unknown modifier key: {value}")
    return mapping[key]


def _key(value):
    key = value.strip()
    aliases = {"esc": "Escape", "escape": "Escape", "enter": "Return", "return": "Return", "spacebar": "space"}
    if key.casefold() in aliases:
        return aliases[key.casefold()]
    if re.fullmatch(r"F([1-9]|1[0-9]|2[0-4])", key, re.IGNORECASE):
        return key.upper()
    # Symbols are valid GTK accelerator keys too, including [ and ].
    if len(key) == 1 and key.isascii() and (key.isalnum() or key in "[]\\-=,./;'"):
        return key.lower()
    allowed = {"space", "Tab", "Return", "Escape", "BackSpace", "Delete", "Insert", "Home", "End", "Page_Up", "Page_Down", "Left", "Right", "Up", "Down"}
    for item in allowed:
        if key.casefold() == item.casefold():
            return item
    raise ValueError("Use one letter, number, symbol, function key or common navigation key.")


def detect_backend(environment=None, which=shutil.which):
    environment = environment or os.environ
    desktops = " ".join((environment.get("XDG_CURRENT_DESKTOP", ""), environment.get("XDG_SESSION_DESKTOP", ""), environment.get("DESKTOP_SESSION", ""))).casefold()
    if "xfce" in desktops and which("xfconf-query"):
        return "xfce"
    if ("gnome" in desktops or "ubuntu" in desktops) and which("gsettings"):
        return "gnome"
    if ("kde" in desktops or "plasma" in desktops) and (which("systemsettings") or which("kcmshell6")):
        return "kde"
    if which("xfconf-query") and not desktops:
        return "xfce"
    if which("gsettings"):
        return "gnome"
    return None


def backend_name(backend):
    return {"xfce": "Xfce", "gnome": "GNOME", "kde": "KDE Plasma"}.get(backend, "Unknown desktop")


def _application_command(app):
    command_name = Path(app.app_id).name
    if command_name.endswith(".desktop"):
        command_name = command_name[:-8]
    gtk_launch = shutil.which("gtk-launch")
    if gtk_launch:
        return f"{shlex.quote(gtk_launch)} {shlex.quote(command_name)}"
    if app.desktop_file and shutil.which("gio"):
        return f"{shlex.quote(shutil.which('gio'))} launch {shlex.quote(app.desktop_file)}"
    raise RuntimeError("Neither gtk-launch nor gio is available to start this application from a keyboard shortcut.")


def _open_target_helper_command(*arguments):
    helper = Path(__file__).with_name("open_target.py")
    python = shutil.which("python3") or "/usr/bin/python3"
    values = [python, str(helper), *[str(value) for value in arguments]]
    return " ".join(shlex.quote(value) for value in values)


def _open_with_system_default(target):
    return _open_target_helper_command("default", Path(target).expanduser())


def _target_command(target_type, target, open_with=None):
    target = str(target).strip()
    if target_type == "program":
        expanded = str(Path(target).expanduser())
        if Path(expanded).suffix.lower() == ".desktop":
            return _open_target_helper_command("desktop", expanded)
        if not open_with or open_with == "__system_default__":
            return _open_with_system_default(expanded)
        return _open_target_helper_command("app", Path(open_with).expanduser(), expanded)
    if target_type == "command":
        return normalize_command_script(target)
    expanded = str(Path(target).expanduser())
    if open_with:
        selected = str(Path(open_with).expanduser())
        if selected.endswith(".desktop"):
            return _open_target_helper_command("app", selected, expanded)
        return f"{shlex.quote(selected)} {shlex.quote(expanded)}"
    return _open_with_system_default(expanded)


def create_shortcut(target_type, target, accelerator, name=None, mode="background", open_with=None, registry=None, backend=None, config_home=None):
    """Create an independent system shortcut for an app, file, folder, or command."""
    normalized = normalize_accelerator(accelerator)
    if target_type not in {"application", "program", "file", "folder", "command"}:
        raise ValueError("Unsupported shortcut target type.")
    backend = backend or detect_backend()
    if backend not in ("xfce", "gnome", "kde"):
        raise RuntimeError("SoftHub could not detect a supported desktop shortcut system.")
    adapter = {"xfce": xfce, "gnome": gnome, "kde": kde}[backend]
    if not adapter.available():
        raise RuntimeError(f"The {backend_name(backend)} shortcut service is unavailable.")
    command = _application_command(target) if target_type == "application" else _target_command(target_type, target, open_with)
    if target_type == "command":
        command = normalize_command_script(command)
        if command_requires_authentication(command):
            mode = "terminal"
    elif target_type in {"program", "file", "folder", "application"}:
        mode = "background"
    entries = list(registry if registry is not None else load_registry())
    identity = str(getattr(target, "app_id", target)) if target_type == "application" else str(target)
    if any(item.get("target") == identity and item.get("type") == target_type for item in entries):
        raise RuntimeError("This target already has a SoftHub keyboard shortcut. Edit or remove it first.")
    item = {"id": uuid.uuid4().hex, "type": target_type, "target": identity, "app_id": getattr(target, "app_id", ""), "app_name": getattr(target, "name", name or identity), "accelerator": normalized, "backend": backend, "mode": mode, "open_with": open_with or "", "enabled": True}
    runner = _write_runner(item, command, mode, config_home)
    item["runner"] = runner
    item["command"] = command
    item["backend_id"] = adapter.add(item["app_name"], runner, normalized)
    entries.append(item)
    if not save_registry(entries, config_path(config_home) if config_home else None):
        try:
            adapter.remove(item["backend_id"])
            Path(runner).unlink(missing_ok=True)
        finally:
            raise RuntimeError("The shortcut was created, but SoftHub could not save its record. It was rolled back.")
    return item


def add_shortcut(app, accelerator, registry=None, backend=None):
    """Compatibility wrapper used by the existing application shortcut UI."""
    return create_shortcut("application", app, accelerator, registry=registry, backend=backend)


def remove_shortcut(item, registry=None):
    entries = list(registry if registry is not None else load_registry())
    adapter = {"xfce": xfce, "gnome": gnome, "kde": kde}.get(item.get("backend"))
    if adapter is not None:
        adapter.remove(item.get("backend_id", ""))
    runner = item.get("runner")
    if runner:
        try:
            Path(runner).unlink(missing_ok=True)
        except OSError:
            pass
    remaining = [entry for entry in entries if entry.get("id") != item.get("id")]
    if not save_registry(remaining):
        raise RuntimeError("The system shortcut was removed, but SoftHub could not update its shortcut list.")
    return remaining
