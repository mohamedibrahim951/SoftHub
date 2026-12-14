import json
import os
from pathlib import Path


def preferences_path(config_home=None):
    if config_home is None:
        configured = os.environ.get("XDG_CONFIG_HOME")
        config_home = Path(configured) if configured else Path.home() / ".config"
    return Path(config_home) / "softhub" / "program-preferences.json"


def load_program_preferences(path=None):
    target = Path(path) if path else preferences_path()
    defaults = {
        "custom_categories": [],
        "hidden_categories": [],
        "category_order": [],
        "pinned_categories": [],
        "app_categories": {},
        "app_order": [],
        "app_orders": {},
        "pinned_apps": [],
    }
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return defaults
    if not isinstance(value, dict):
        return defaults
    categories = value.get("custom_categories", [])
    defaults["custom_categories"] = [
        {"id": item["id"], "name": item["name"]}
        for item in categories
        if isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and isinstance(item.get("name"), str)
        and item["id"].startswith("custom:")
        and item["name"].strip()
    ] if isinstance(categories, list) else []
    for key in ("hidden_categories", "category_order", "pinned_categories"):
        items = value.get(key, [])
        defaults[key] = list(dict.fromkeys(item for item in items if isinstance(item, str))) if isinstance(items, list) else []
    for key in ("app_order", "pinned_apps"):
        items = value.get(key, [])
        defaults[key] = list(dict.fromkeys(item for item in items if isinstance(item, str))) if isinstance(items, list) else []
    scoped_orders = value.get("app_orders", {})
    if isinstance(scoped_orders, dict):
        defaults["app_orders"] = {
            scope: list(dict.fromkeys(item for item in items if isinstance(item, str)))
            for scope, items in scoped_orders.items()
            if isinstance(scope, str) and isinstance(items, list)
        }
    mapping = value.get("app_categories", {})
    if isinstance(mapping, dict):
        defaults["app_categories"] = {
            app_id: category_id
            for app_id, category_id in mapping.items()
            if isinstance(app_id, str) and isinstance(category_id, str) and category_id.startswith("custom:")
        }
    return defaults


def save_program_preferences(preferences, path=None):
    target = Path(path) if path else preferences_path()
    temporary = target.with_name(target.name + ".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary.write_text(json.dumps(preferences, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(target)
        return True
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def remove_legacy_section_launchers(data_home=None):
    """Remove only legacy SoftHub-generated category launcher desktop files."""
    if data_home is None:
        configured = os.environ.get("XDG_DATA_HOME")
        data_home = Path(configured) if configured else Path.home() / ".local" / "share"
    applications = Path(data_home) / "applications"
    removed = []
    if not applications.is_dir():
        return removed
    for candidate in applications.glob("softhub-section-*.desktop"):
        try:
            content = candidate.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "X-SoftHub-Category=" not in content or "Comment=Open this SoftHub application group" not in content:
            continue
        try:
            candidate.unlink()
            removed.append(candidate)
        except OSError:
            continue
    return removed
