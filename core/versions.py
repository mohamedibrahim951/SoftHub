from dataclasses import dataclass
from typing import Any, Dict, List

from core.sources import Source, available_sources

DEFAULT_VERSION = "Default"


@dataclass
class ResolvedVersion:
    name: str
    details: Dict[str, Any]
    sources: List[Source]


def _alternatives(data):
    items = data.get("alt_versions")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict) and isinstance(item.get("version"), str) and item["version"].strip()]


def version_names(data):
    return [DEFAULT_VERSION] + [item["version"] for item in _alternatives(data)]


def _merge(base, extra):
    base = base if isinstance(base, dict) else {}
    extra = extra if isinstance(extra, dict) else {}
    merged = {}
    for key in set(base) | set(extra):
        first = base.get(key)
        second = extra.get(key)
        if isinstance(first, dict) or isinstance(second, dict):
            merged[key] = _merge(first, second)
        else:
            value = second if second not in (None, "") else first
            merged[key] = "" if value is None else value
    return merged


def resolve(data, version, manager) -> ResolvedVersion:
    base_details = data.get("details")
    base_sources = data.get("install_sources")
    if version and version != DEFAULT_VERSION:
        for item in _alternatives(data):
            if item["version"] == version:
                details = _merge(base_details, item.get("details"))
                own_sources = item.get("install_sources")
                sources = available_sources(own_sources if own_sources else base_sources, manager)
                return ResolvedVersion(version, details, sources)
    return ResolvedVersion(DEFAULT_VERSION, _merge(base_details, {}), available_sources(base_sources, manager))


def is_available(data, manager):
    return any(resolve(data, name, manager).sources for name in version_names(data))
