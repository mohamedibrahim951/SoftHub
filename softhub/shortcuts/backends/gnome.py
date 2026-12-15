import ast
import json
import subprocess
import uuid

PARENT_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"
CUSTOM_BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/softhub-"


def _run(args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "GNOME could not update the keyboard shortcut.").strip())
    return result.stdout.strip()


def _parse_variant(output, expected_type, label):
    value_text = output.strip()
    if value_text.startswith("@as ") or value_text.startswith("@s "):
        value_text = value_text.split(" ", 1)[1]
    try:
        value = ast.literal_eval(value_text)
    except (ValueError, SyntaxError) as exc:
        raise RuntimeError(f"GNOME returned an unreadable {label} setting.") from exc
    if not isinstance(value, expected_type):
        raise RuntimeError(f"GNOME returned an unexpected {label} setting.")
    return value


def _custom_paths():
    output = _run(["gsettings", "get", PARENT_SCHEMA, "custom-keybindings"])
    value = _parse_variant(output, list, "custom shortcut list")
    if any(not isinstance(item, str) for item in value):
        raise RuntimeError("GNOME returned an invalid custom shortcut path.")
    return value


def _binding(path):
    schema = CUSTOM_SCHEMA + ":" + path
    output = _run(["gsettings", "get", schema, "binding"])
    return _parse_variant(output, str, "shortcut binding")


def add(name, command, accelerator):
    paths = _custom_paths()
    for existing_path in paths:
        if _binding(existing_path) == accelerator:
            raise RuntimeError("This keyboard shortcut is already assigned in GNOME.")
    path = CUSTOM_BASE + uuid.uuid4().hex + "/"
    schema = CUSTOM_SCHEMA + ":" + path
    _run(["gsettings", "set", schema, "name", json.dumps(name, ensure_ascii=False)])
    _run(["gsettings", "set", schema, "command", json.dumps(command, ensure_ascii=False)])
    _run(["gsettings", "set", schema, "binding", json.dumps(accelerator, ensure_ascii=False)])
    try:
        paths.append(path)
        _run(["gsettings", "set", PARENT_SCHEMA, "custom-keybindings", json.dumps(paths)])
    except Exception:
        for key in ("name", "command", "binding"):
            subprocess.run(["gsettings", "reset", schema, key], capture_output=True, text=True)
        raise
    return path


def remove(backend_id):
    paths = [item for item in _custom_paths() if item != backend_id]
    _run(["gsettings", "set", PARENT_SCHEMA, "custom-keybindings", json.dumps(paths)])
    schema = CUSTOM_SCHEMA + ":" + backend_id
    for key in ("name", "command", "binding"):
        subprocess.run(["gsettings", "reset", schema, key], capture_output=True, text=True)


def available():
    result = subprocess.run(["gsettings", "list-schemas"], capture_output=True, text=True)
    schemas = result.stdout.splitlines()
    return result.returncode == 0 and PARENT_SCHEMA in schemas and CUSTOM_SCHEMA in schemas
