import json
import os
import tempfile
from pathlib import Path
from typing import Iterable

from core.source_details import collect_source_details

FIELD_OPTIONS = [
    ("schema", "Schema version"),
    ("id", "Package ID"),
    ("name", "Name"),
    ("category", "Category"),
    ("subcategory", "Subcategory"),
    ("description", "Description"),
    ("long_description", "Detailed description"),
    ("license", "License"),
    ("interface", "Interface"),
    ("hardware", "Hardware class and requirements"),
    ("website", "Website"),
    ("package_names", "Package names"),
    ("download_sizes", "Download sizes"),
    ("installed_sizes", "Installed sizes"),
    ("dependencies", "Dependencies"),
    ("recommends", "Recommends"),
    ("suggests", "Suggests"),
    ("download_code", "All installation and download commands"),
    ("alternative_versions", "Alternative versions"),
]

_SOURCE_VALUE_FIELDS = (
    "repository", "download_url", "url", "commands", "package",
    "download_mb", "download_size", "size_mb", "installed_size",
)


def _data(record):
    value = getattr(record, "data", record)
    return value if isinstance(value, dict) else {}


def _size_text(value):
    return "Not specified" if value in (None, "") else str(value)


def _all_source_entries(raw, manager=None, distro_id=""):
    if not isinstance(raw, dict):
        return
    for key, entry in raw.items():
        if not isinstance(key, str):
            continue
        if key.casefold() == "github" and isinstance(entry, dict):
            global_entry = {name: entry.get(name) for name in _SOURCE_VALUE_FIELDS if entry.get(name) not in (None, "")}
            if global_entry:
                for detail in collect_source_details({key: global_entry}, manager, distro_id):
                    yield detail, global_entry
            for child_key, child in entry.items():
                if child_key in _SOURCE_VALUE_FIELDS or not isinstance(child, dict):
                    continue
                merged = dict(child)
                for field in ("repository", "download_url", "url", "package"):
                    if not merged.get(field) and entry.get(field):
                        merged[field] = entry[field]
                for detail in collect_source_details({key: {child_key: merged}}, manager, distro_id):
                    yield detail, merged
            continue
        if isinstance(entry, dict):
            nested = [(child_key, child) for child_key, child in entry.items() if isinstance(child, dict)]
            if nested and not any(entry.get(field) for field in _SOURCE_VALUE_FIELDS):
                for child_key, child in nested:
                    for detail in collect_source_details({key: {child_key: child}}, manager, distro_id):
                        yield detail, child
                continue
            for detail in collect_source_details({key: entry}, manager, distro_id):
                yield detail, entry
        elif isinstance(entry, str):
            for detail in collect_source_details({key: entry}, manager, distro_id):
                yield detail, {"download_url": entry}


def record_values(record, fields: Iterable[str], manager=None, size_service=None, recommends=True):
    """Build export values from catalogue data only; never query the live package manager."""
    data = _data(record)
    details = data.get("details") if isinstance(data.get("details"), dict) else {}
    selected = set(fields)
    result = {}
    if "schema" in selected:
        result["schema"] = data.get("schema_version", "Not specified")
    for key in ("id", "name", "category", "subcategory", "description", "license", "interface", "website"):
        if key in selected:
            result[key] = data.get(key) or "Not specified"
    if "long_description" in selected:
        result["long_description"] = details.get("long_description") or data.get("description") or "Not specified"
    if "hardware" in selected:
        result["hardware"] = {
            "class": data.get("weight", "Not specified"),
            "minimum": details.get("min", {}),
            "recommended": details.get("recommended", {}),
        }
    sources = data.get("install_sources", {})
    if not isinstance(sources, dict):
        sources = {}
    if selected & {"package_names", "download_sizes", "installed_sizes", "download_code"}:
        result["sources"] = []
        for source_detail, entry in _all_source_entries(sources, manager, data.get("distro_id", "")):
            commands = entry.get("commands", [])
            if isinstance(commands, str):
                commands = [commands]
            result["sources"].append({
                "source": source_detail.label,
                "highlighted": bool(source_detail.highlighted),
                "package": entry.get("package", ""),
                "download_size": entry.get("download_mb", entry.get("download_size", "")),
                "installed_size": entry.get("size_mb", entry.get("installed_size", "")),
                "download_url": entry.get("download_url", entry.get("url", "")),
                "repository": entry.get("repository", ""),
                "commands": [item for item in commands if isinstance(item, str) and item.strip()] if isinstance(commands, list) else [],
            })
    if "dependencies" in selected:
        result["dependencies"] = details.get("dependencies", data.get("dependencies", [])) or "Not specified in catalogue"
    if "recommends" in selected:
        result["recommends"] = details.get("recommends", data.get("recommends", [])) or "Not specified in catalogue"
    if "suggests" in selected:
        result["suggests"] = details.get("suggests", data.get("suggests", [])) or "Not specified in catalogue"
    if "alternative_versions" in selected:
        result["alternative_versions"] = data.get("alt_versions", []) or "None"
    source_rows = result.get("sources", [])
    if "package_names" in selected:
        result["package_names"] = list(dict.fromkeys(
            str(item.get("package", "")).strip() for item in source_rows if str(item.get("package", "")).strip()
        )) or ["Not specified"]
    if "download_sizes" in selected:
        result["download_sizes"] = list(dict.fromkeys(
            f"{item['source']}: {_size_text(item['download_size'])}"
            for item in source_rows if item.get("download_size") not in (None, "")
        )) or ["Not specified"]
    if "installed_sizes" in selected:
        result["installed_sizes"] = list(dict.fromkeys(
            f"{item['source']}: {_size_text(item['installed_size'])}"
            for item in source_rows if item.get("installed_size") not in (None, "")
        )) or ["Not specified"]
    return result


def _clean(value):
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return str(value) if value not in (None, "") else "Not specified"


def _source_heading(source):
    label = source.get("source", "Source")
    if source.get("highlighted") and ":" in label:
        distro, rest = label.split(":", 1)
        return f"**{distro.strip()}**:{rest}"
    return label


def render_markdown(records, fields, title="SoftHub Package Export", manager=None, size_service=None, recommends=True):
    records = list(records)
    selected = set(fields)
    lines = [f"# {title}", "", f"- Packages: {len(records)}", "- Format: Markdown", ""]
    labels = dict(FIELD_OPTIONS)
    for index, record in enumerate(records, 1):
        data = _data(record)
        values = record_values(record, selected, manager)
        name = data.get("name") or data.get("id") or f"Package {index}"
        lines.extend([f"## {index}. {name}", ""])
        special = {"download_code", "package_names", "download_sizes", "installed_sizes", "dependencies", "recommends", "suggests"}
        for key, _label in FIELD_OPTIONS:
            if key not in selected or key in special:
                continue
            value = values.get(key, "Not specified")
            if key == "hardware":
                lines.extend([f"- **{labels[key]}:**", "```json", _clean(value), "```"])
            else:
                lines.append(f"- **{labels[key]}:** {_clean(value)}")
        for key, label in (("package_names", "Package names"), ("download_sizes", "Download sizes"), ("installed_sizes", "Installed sizes")):
            if key in selected:
                lines.append(f"- **{label}:** {'; '.join(str(item) for item in values.get(key, ['Not specified']))}")
        for key in ("dependencies", "recommends", "suggests", "alternative_versions"):
            if key in selected:
                lines.append(f"- **{labels[key]}:** {_clean(values.get(key))}")
        if "download_code" in selected:
            for source in values.get("sources", []):
                lines.extend(["", f"### {_source_heading(source)}"])
                if source.get("package"):
                    lines.append(f"- **Package:** {source['package']}")
                if source.get("repository"):
                    lines.append(f"- **Repository:** {source['repository']}")
                if source.get("download_url"):
                    lines.append(f"- **Download URL:** {source['download_url']}")
                commands = source.get("commands") or []
                if commands:
                    lines.extend(["", "```bash", "\n".join(commands), "```"])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_text(records, fields, title="SoftHub Package Export", manager=None, size_service=None, recommends=True):
    records = list(records)
    selected = set(fields)
    labels = dict(FIELD_OPTIONS)
    lines = [title, "=" * len(title), f"Packages: {len(records)}", "Format: Plain text", ""]
    for index, record in enumerate(records, 1):
        data = _data(record)
        values = record_values(record, selected, manager)
        name = data.get("name") or data.get("id") or f"Package {index}"
        lines.extend([f"[{index}] {name}", "-" * (len(str(name)) + len(str(index)) + 3)])
        for key, _label in FIELD_OPTIONS:
            if key not in selected or key in ("download_code", "package_names", "download_sizes", "installed_sizes"):
                continue
            lines.append(f"{labels[key]}: {_clean(values.get(key, 'Not specified'))}")
        for key, label in (("package_names", "Package names"), ("download_sizes", "Download sizes"), ("installed_sizes", "Installed sizes")):
            if key in selected:
                lines.append(f"{label}: {'; '.join(str(item) for item in values.get(key, ['Not specified']))}")
        if "download_code" in selected:
            for source in values.get("sources", []):
                lines.extend(["", f"{source['source']}:"])
                if source.get("package"):
                    lines.append(f"Package: {source['package']}")
                if source.get("repository"):
                    lines.append(f"Repository: {source['repository']}")
                if source.get("download_url"):
                    lines.append(f"Download URL: {source['download_url']}")
                lines.extend(source.get("commands") or [])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def save_export(records, fields, file_format, path, title="SoftHub Package Export", manager=None, size_service=None, recommends=True):
    if file_format not in ("md", "txt"):
        raise ValueError("Unsupported export format")
    selected = list(dict.fromkeys(field for field in fields if field in dict(FIELD_OPTIONS)))
    if not selected:
        raise ValueError("Choose at least one information field")
    content = render_markdown(records, selected, title, manager) if file_format == "md" else render_text(records, selected, title, manager)
    target = Path(path).expanduser()
    if not target.name or target.name in (".", ".."):
        raise ValueError("Choose a file name, not only a folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = None
    try:
        fd, temporary_name = tempfile.mkstemp(
            prefix=".softhub-export-",
            suffix=".tmp",
            dir=str(target.parent),
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, target)
    except OSError as exc:
        if temporary_name:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass
        raise OSError(f"Could not save export to '{target}': {exc.strerror or exc}") from exc
    return target
