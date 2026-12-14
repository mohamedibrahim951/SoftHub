import re
from typing import Any, Dict, List, Tuple

from core.models import AppRecord, Issue
from core.size_parser import parse_mb

SCHEMA_VERSION = 1
WEIGHTS = ("low", "mid", "heavy", "very_heavy")
INTERFACE_TYPES = ("gui", "tui", "cli", "web")
PACKAGE_MANAGERS = ("apt", "dnf", "pacman")
EXTERNAL_SOURCES = ("github",)
SUPPORTED_SOURCES = PACKAGE_MANAGERS + EXTERNAL_SOURCES
DISPLAY_ONLY_SOURCES = ("deb", "rpm", "flatpak", "snap", "appimage", "aur", "git", "source", "url", "manual", "archive")
KNOWN_DATA_SOURCES = SUPPORTED_SOURCES + DISPLAY_ONLY_SOURCES
REQUIRED_FIELDS = ("schema_version", "id", "name", "category", "weight", "install_sources")
REQUIREMENT_KEYS = ("ram", "cpu", "gpu", "disk")
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_]*$")


def _check_text(container, key, errors, prefix=""):
    value = container.get(key)
    if value is not None and not isinstance(value, str):
        errors.append(f"{prefix}{key} must be a string")


def _check_commands(entry, path, errors):
    commands = entry.get("commands")
    if commands is None:
        return False
    if not isinstance(commands, list) or any(not isinstance(item, str) for item in commands):
        errors.append(f"{path}.commands must be a list of strings")
        return False
    return any(item.strip() for item in commands)


def _check_entry(entry, path, errors, warnings, expects_package):
    if not isinstance(entry, dict):
        errors.append(f"{path} must be an object")
        return False
    usable = _check_commands(entry, path, errors)
    if expects_package:
        _check_text(entry, "package", errors, f"{path}.")
        package = entry.get("package")
        if usable and isinstance(package, str) and not package.strip():
            warnings.append(f"{path}.package is empty: size lookup is unavailable")
    else:
        _check_text(entry, "download_url", errors, f"{path}.")
    for key in ("size_mb", "download_mb"):
        size = entry.get(key)
        if size is not None and parse_mb(size) is None:
            errors.append(f"{path}.{key} must be a non-negative number or a size string")
    return usable


def validate_install_sources(sources, errors, warnings, prefix="install_sources"):
    if not isinstance(sources, dict):
        errors.append(f"{prefix} must be an object")
        return False
    for key in sources:
        if key not in KNOWN_DATA_SOURCES:
            warnings.append(f"{prefix}.{key} is not a recognized source type and is ignored")
    usable = False
    for key in PACKAGE_MANAGERS:
        if key in sources and _check_entry(sources[key], f"{prefix}.{key}", errors, warnings, True):
            usable = True
    for key in EXTERNAL_SOURCES:
        if key not in sources:
            continue
        block = sources[key]
        path = f"{prefix}.{key}"
        if not isinstance(block, dict):
            errors.append(f"{path} must be an object")
            continue
        _check_text(block, "repository", errors, f"{path}.")
        _check_text(block, "download_url", errors, f"{path}.")
        _check_text(block, "package", errors, f"{path}.")
        _check_commands(block, path, errors)
        for size_key in ("size_mb", "download_mb"):
            size = block.get(size_key)
            if size is not None and parse_mb(size) is None:
                errors.append(f"{path}.{size_key} must be a non-negative number or a size string")
        for manager in PACKAGE_MANAGERS:
            if manager in block and _check_entry(block[manager], f"{path}.{manager}", errors, warnings, False):
                usable = True
    for key in DISPLAY_ONLY_SOURCES:
        if key not in sources:
            continue
        path = f"{prefix}.{key}"
        entry = sources[key]
        if isinstance(entry, str):
            if not entry.strip():
                warnings.append(f"{path} is empty")
            continue
        if not isinstance(entry, dict):
            errors.append(f"{path} must be an object or URL string")
            continue
        _check_commands(entry, path, errors)
        _check_text(entry, "package", errors, f"{path}.")
        _check_text(entry, "download_url", errors, f"{path}.")
        _check_text(entry, "url", errors, f"{path}.")
        _check_text(entry, "repository", errors, f"{path}.")
        for size_key in ("size_mb", "download_mb"):
            size = entry.get(size_key)
            if size is not None and parse_mb(size) is None:
                errors.append(f"{path}.{size_key} must be a non-negative number or a size string")
    return usable


def _check_image(value, errors):
    if value is None or value == "":
        return
    if not isinstance(value, str):
        errors.append("image must be a string")
        return
    normalized = value.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized) or ".." in normalized.split("/"):
        errors.append("image must be a relative file name inside assets/images")


def _validate_details(details, errors, prefix):
    if details is None:
        return
    if not isinstance(details, dict):
        errors.append(f"{prefix} must be an object")
        return
    _check_text(details, "long_description", errors, f"{prefix}.")
    for level in ("min", "recommended"):
        block = details.get(level)
        if block is None:
            continue
        if not isinstance(block, dict):
            errors.append(f"{prefix}.{level} must be an object")
            continue
        for key in REQUIREMENT_KEYS:
            _check_text(block, key, errors, f"{prefix}.{level}.")


def validate_record(data: Any, stem: str) -> Tuple[List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    if not isinstance(data, dict):
        return ["record must be a JSON object"], warnings

    for key in REQUIRED_FIELDS:
        if key not in data:
            errors.append(f"missing field: {key}")

    if "schema_version" in data:
        version = data["schema_version"]
        if isinstance(version, bool) or not isinstance(version, int) or not 1 <= version <= SCHEMA_VERSION:
            errors.append(f"schema_version must be an integer between 1 and {SCHEMA_VERSION}")

    if "id" in data and (not isinstance(data["id"], str) or not ID_PATTERN.match(data["id"])):
        errors.append("id must match [a-z0-9][a-z0-9_-]*")

    if "name" in data and (not isinstance(data["name"], str) or not data["name"].strip()):
        errors.append("name must be a non-empty string")

    if "category" in data and data["category"] != stem:
        errors.append(f"category must equal the file name ({stem})")

    subcategory = data.get("subcategory")
    if subcategory not in (None, ""):
        if not isinstance(subcategory, str) or not SLUG_PATTERN.match(subcategory):
            errors.append("subcategory must be empty or match [a-z0-9][a-z0-9_]*")

    if "weight" in data and data["weight"] not in WEIGHTS:
        errors.append("weight must be one of: " + ", ".join(WEIGHTS))

    if "interface" in data:
        interface = data["interface"]
        if not isinstance(interface, str) or interface.strip() not in INTERFACE_TYPES or interface.strip() != interface.strip().lower():
            errors.append("interface must be empty or one of: " + ", ".join(INTERFACE_TYPES) + " (lowercase)")

    for key in ("description", "license"):
        _check_text(data, key, errors)
    license_text = data.get("license")
    if not isinstance(license_text, str) or not license_text.strip():
        warnings.append("license is empty")

    _check_image(data.get("image"), errors)

    if "install_sources" in data:
        if not validate_install_sources(data["install_sources"], errors, warnings):
            warnings.append(
                "No supported install source has usable commands; the record will be visible but unavailable for installation."
            )

    _validate_details(data.get("details"), errors, "details")

    alternatives = data.get("alt_versions")
    if alternatives is not None:
        if not isinstance(alternatives, list):
            errors.append("alt_versions must be a list")
        else:
            seen = set()
            for index, alternative in enumerate(alternatives):
                path = f"alt_versions[{index}]"
                if not isinstance(alternative, dict):
                    errors.append(f"{path} must be an object")
                    continue
                version = alternative.get("version")
                if not isinstance(version, str) or not version.strip():
                    errors.append(f"{path}.version must be a non-empty string")
                elif version in seen:
                    errors.append(f"{path}.version is duplicated: {version}")
                else:
                    seen.add(version)
                _validate_details(alternative.get("details"), errors, f"{path}.details")
                alt_sources = alternative.get("install_sources")
                if alt_sources:
                    validate_install_sources(alt_sources, errors, warnings, f"{path}.install_sources")

    return errors, warnings


def package_overlaps(records: List[AppRecord]) -> List[Issue]:
    index: Dict[tuple, List[AppRecord]] = {}
    for record in records:
        sources = record.data.get("install_sources") or {}
        for manager in PACKAGE_MANAGERS:
            entry = sources.get(manager)
            if isinstance(entry, dict):
                package = entry.get("package")
                if isinstance(package, str) and package.strip():
                    index.setdefault((manager, package.strip()), []).append(record)
        github = sources.get("github")
        if isinstance(github, dict):
            repository = github.get("repository")
            if isinstance(repository, str) and repository.strip():
                index.setdefault(("github", repository.strip().lower()), []).append(record)
    issues = []
    for (kind, value), group in index.items():
        if len(group) < 2:
            continue
        ids = ", ".join(record.id for record in group)
        for record in group[1:]:
            issues.append(Issue("warning", record.file, record.line, record.id, f"same {kind} identity '{value}' used by: {ids}"))
    return issues
