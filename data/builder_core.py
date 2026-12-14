import json
import re
from pathlib import Path

MANAGERS = ("apt", "dnf", "pacman")
REQUIREMENT_KEYS = ("ram", "cpu", "gpu", "disk")


def normalize_category(value):
    text = str(value or "").strip().lower().replace(" ", "_")
    return re.sub(r"[^a-z0-9_-]", "", text)


def normalize_id(value):
    text = str(value or "").strip().lower().replace(" ", "_")
    return re.sub(r"[^a-z0-9_-]", "_", text)


def commands_from_text(value):
    commands = []
    for chunk in str(value or "").replace("\n", ";;").split(";;"):
        command = chunk.strip()
        if command:
            commands.append(command)
    return commands


def requirement_values(values):
    values = values if isinstance(values, dict) else {}
    return {key: str(values.get(key, "")).strip() or "any" for key in REQUIREMENT_KEYS}


def requirements_are_empty(values):
    return all(value == "any" for value in values.values())


def load_catalog(data_dir):
    root = Path(data_dir)
    catalog = {}
    issues = []
    if not root.exists() or not root.is_dir():
        return catalog, issues
    for path in sorted(root.glob("*.jsonl")):
        records = []
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                issues.append(f"{path.name}:{number}: {exc}")
                continue
            if isinstance(record, dict):
                records.append(record)
        catalog[path.stem] = records
    return catalog, issues


def write_category(data_dir, category, catalog):
    root = Path(data_dir)
    if not root.exists() or not root.is_dir():
        return False, f"Folder does not exist: {root}"
    path = root / f"{category}.jsonl"
    content = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in catalog.get(category, []))
    path.write_text(content, encoding="utf-8")
    return True, str(path)


def duplicate_id(catalog, app_id, original=None):
    for category, records in catalog.items():
        for record in records:
            current = (category, str(record.get("id", "")))
            if current == original:
                continue
            if str(record.get("id", "")) == app_id:
                return category
    return None


def validate_required(category, app_id, name, license_name, sources):
    errors = []
    if not category:
        errors.append("Category is required.")
    if not name:
        errors.append("Name is required.")
    if not app_id:
        errors.append("ID is required.")
    if not license_name:
        errors.append("License is required.")
    if not sources:
        errors.append("At least one install source needs commands.")
    return errors


LAYOUT_FILE = "builder_layout.jsonl"


def layout_path(data_dir):
    return Path(data_dir).resolve().parent / LAYOUT_FILE


def _layout_items(names, old_items):
    old_items = old_items if isinstance(old_items, list) else []
    known = {str(item.get("name", "")): item for item in old_items if isinstance(item, dict)}
    result = []
    for index, name in enumerate(names):
        old = known.get(str(name), {})
        result.append({
            "name": str(name),
            "visible": bool(old.get("visible", True)),
            "pin": bool(old.get("pin", False)),
            "order": index,
            "raise": int(old.get("raise", len(names) - index)) if isinstance(old, dict) else len(names) - index,
        })
    return result


def _sort_layout_items(items, old_items):
    old_items = old_items if isinstance(old_items, list) else []
    has_raise = any(isinstance(item, dict) and "raise" in item for item in old_items)
    old_order = {
        str(item.get("name")): int(item.get("order", index))
        for index, item in enumerate(old_items)
        if isinstance(item, dict)
    }
    if has_raise:
        items.sort(key=lambda item: (-int(bool(item.get("pin", False))), -int(item.get("raise", 0)), old_order.get(item["name"], item.get("order", 10**6)), item["name"]))
    else:
        items.sort(key=lambda item: (-int(bool(item.get("pin", False))), old_order.get(item["name"], item.get("order", 10**6)), item["name"]))
    for index, item in enumerate(items):
        item["order"] = index
        item["raise"] = len(items) - index
    return items


def load_layout(data_dir, catalog):
    """Load Builder-only display preferences and merge in newly discovered items."""
    path = layout_path(data_dir)
    raw = {}
    if path.exists():
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                loaded = json.loads(line)
                raw = loaded if isinstance(loaded, dict) else {}
                break
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raw = {}

    old_categories = raw.get("categories", [])
    category_names = sorted(str(name) for name in catalog)
    categories = _layout_items(category_names, old_categories)
    _sort_layout_items(categories, old_categories)

    old_subcategories = raw.get("subcategories", {})
    old_packages = raw.get("packages", {})
    subcategories = {}
    packages = {}
    for category, records in catalog.items():
        sub_names = sorted({
            str(record.get("subcategory"))
            for record in records
            if isinstance(record, dict) and str(record.get("subcategory", "")).strip()
        })
        subcategories[category] = _layout_items(sub_names, old_subcategories.get(category, []))
        package_names = [
            str(record.get("id", ""))
            for record in records
            if isinstance(record, dict) and str(record.get("id", "")).strip()
        ]
        packages[category] = _layout_items(package_names, old_packages.get(category, []))
        _sort_layout_items(subcategories[category], old_subcategories.get(category, []))
        _sort_layout_items(packages[category], old_packages.get(category, []))
    return {"version": 1, "categories": categories, "subcategories": subcategories, "packages": packages}


def save_layout(data_dir, layout):
    path = layout_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(layout, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return path


def visible_order(layout, section, category=None):
    items = layout.get(section, []) if category is None else layout.get(section, {}).get(category, [])
    return [item["name"] for item in sorted(items, key=lambda item: item.get("order", 10**6)) if item.get("visible", True)]
