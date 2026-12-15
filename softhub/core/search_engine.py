from dataclasses import dataclass, field
import re
from typing import List, Optional, Tuple

from core.models import AppRecord, LoadResult, display_name
from core.size_parser import parse_mb


@dataclass
class SearchHits:
    apps: List[AppRecord] = field(default_factory=list)
    categories: List[str] = field(default_factory=list)
    subcategories: List[Tuple[str, str]] = field(default_factory=list)


UNKNOWN_LICENSE = "Unknown"

INTERFACE_TYPES = ("gui", "tui", "cli", "web")

_LICENSE_FAMILIES = (
    ("AGPL", re.compile(r"\bAGPL\b", re.IGNORECASE)),
    ("LGPL", re.compile(r"\bLGPL\b", re.IGNORECASE)),
    ("GPL", re.compile(r"(?<![AL])\bGPL\b", re.IGNORECASE)),
    ("Apache", re.compile(r"\bApache\b", re.IGNORECASE)),
    ("MIT", re.compile(r"\bMIT\b", re.IGNORECASE)),
    ("BSD", re.compile(r"\bBSD(?:[- ]\d+[- ]Clause)?\b", re.IGNORECASE)),
    ("MPL", re.compile(r"\bMPL\b", re.IGNORECASE)),
    ("ISC", re.compile(r"\bISC\b", re.IGNORECASE)),
    ("EPL", re.compile(r"\bEPL\b", re.IGNORECASE)),
    ("CC", re.compile(r"\bCC(?:[- ]BY|[- ]BY[- ]SA)?\b", re.IGNORECASE)),
    ("Public Domain", re.compile(r"\bPublic\s+domain\b", re.IGNORECASE)),
    ("PSF", re.compile(r"\bPSF\b", re.IGNORECASE)),
    ("PHP", re.compile(r"\bPHP\b", re.IGNORECASE)),
    ("Ruby", re.compile(r"\bRuby\b", re.IGNORECASE)),
    ("PostgreSQL", re.compile(r"\bPostgreSQL\b", re.IGNORECASE)),
    ("Vim", re.compile(r"\bVim\b", re.IGNORECASE)),
    ("Zlib", re.compile(r"\bZlib\b", re.IGNORECASE)),
    ("Unlicense", re.compile(r"\bUnlicense\b", re.IGNORECASE)),
)


def license_of(record):
    value = record.data.get("license")
    return value.strip() if isinstance(value, str) and value.strip() else UNKNOWN_LICENSE


def _families_from_text(value):
    if not isinstance(value, str) or not value.strip():
        return {UNKNOWN_LICENSE}
    value = value.strip()
    if value == UNKNOWN_LICENSE:
        return {UNKNOWN_LICENSE}
    families = {name for name, pattern in _LICENSE_FAMILIES if pattern.search(value)}
    return families or {value}


def license_families(record):
    """Return broad license families, ignoring version and exception suffixes."""
    value = license_of(record)
    return _families_from_text(value)


def normalize_license_selection(selected):
    """Accept both family names and older full-license selections."""
    families = set()
    for value in selected or ():
        families.update(_families_from_text(value))
    return families


def collect_licenses(records):
    families = set()
    for record in records:
        families.update(license_families(record))
    return sorted(families, key=lambda item: item.lower())


def filter_license(records, selected):
    if not selected:
        return list(records)
    selected = normalize_license_selection(selected)
    return [record for record in records if license_families(record) & selected]


def filter_weight(records, weight: Optional[str]):
    if not weight:
        return list(records)
    return [record for record in records if record.weight == weight]


def interface_of(data):
    """Return the interface type of an app dict, lowercase, or None when absent."""
    value = data.get("interface")
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip().lower()
    return value if value in INTERFACE_TYPES else value


def filter_interface(records, selected_set):
    """Keep records whose interface is in selected_set.
    Empty selection = show everything. Apps without an interface field
    only appear when nothing is selected."""
    if not selected_set:
        return list(records)
    return [record for record in records if interface_of(record.data) in selected_set]


_RAM_REQUIREMENT_PREFIX = re.compile(
    r"^\s*(?:(?:estimated|approx(?:imately)?\.?|about|around|roughly|"
    r"at\s+least|minimum(?:\s+of)?)\s+|~\s*)?"
    r"(?P<amount>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>bytes?|b|kib|kb|k|mib|mb|m|gib|gb|g|tib|tb|t)\b",
    re.IGNORECASE,
)


def _parse_requirement_ram(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return parse_mb(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text.lower() == "any":
        return None
    match = _RAM_REQUIREMENT_PREFIX.match(text)
    if match is None:
        return None
    return parse_mb(f"{match.group('amount')} {match.group('unit')}")


def minimum_ram_mb(record):
    """Return a readable minimum-RAM value in MB, or None when unknown."""
    details = record.data.get("details")
    if not isinstance(details, dict):
        return None
    minimum = details.get("min")
    if not isinstance(minimum, dict):
        return None
    return _parse_requirement_ram(minimum.get("ram"))


def filter_ram(records, limit_mb):
    """Keep records within the RAM limit. Unknown requirements stay visible."""
    if limit_mb is None or limit_mb < 0:
        return list(records)
    out = []
    for record in records:
        mb = minimum_ram_mb(record)
        if mb is None or mb <= limit_mb:
            out.append(record)
    return out


class SearchEngine:
    def __init__(self, result: LoadResult):
        self._apps = [
            (f"{record.name} {record.id} {record.data.get('description') or ''}".lower(), record)
            for record in result.records
        ]
        self._categories = [(category, f"{category} {display_name(category)}".lower()) for category in result.categories]
        pairs = sorted({(r.category, r.subcategory) for r in result.records if r.subcategory})
        self._subcategories = [(c, s, f"{s} {display_name(s)}".lower()) for c, s in pairs]

    def search(self, query: str) -> SearchHits:
        tokens = query.lower().split()
        if not tokens:
            return SearchHits()

        def matches(text):
            return all(token in text for token in tokens)

        apps = sorted((record for text, record in self._apps if matches(text)), key=lambda r: r.name.lower())
        categories = [category for category, text in self._categories if matches(text)]
        subcategories = [(category, sub) for category, sub, text in self._subcategories if matches(text)]
        return SearchHits(apps, categories, subcategories)
