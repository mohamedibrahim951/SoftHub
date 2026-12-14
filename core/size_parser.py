import re
from typing import Optional

BYTES_PER_MB = 1_000_000

_FACTORS = {
    "b": 1 / BYTES_PER_MB,
    "kb": 1000 / BYTES_PER_MB,
    "kib": 1024 / BYTES_PER_MB,
    "k": 1024 / BYTES_PER_MB,
    "mb": 1.0,
    "mib": 1048576 / BYTES_PER_MB,
    "m": 1048576 / BYTES_PER_MB,
    "gb": 1000.0,
    "gib": 1073741824 / BYTES_PER_MB,
    "g": 1073741824 / BYTES_PER_MB,
    "tb": 1000000.0,
    "tib": 1099511627776 / BYTES_PER_MB,
    "t": 1099511627776 / BYTES_PER_MB,
}

_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([A-Za-z]*)\s*$")


def parse_mb(value) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    if not isinstance(value, str):
        return None
    match = _PATTERN.match(value)
    if not match:
        return None
    factor = _FACTORS.get(match.group(2).lower() or "mb")
    if factor is None:
        return None
    return float(match.group(1)) * factor


def format_mb(value) -> str:
    if value is None:
        return "Unknown"
    if value >= 10:
        return f"{value:,.0f} MB"
    return f"{value:.1f} MB"


def bytes_to_mb(value) -> float:
    return value / BYTES_PER_MB


def kib_to_mb(value) -> float:
    return value * 1024 / BYTES_PER_MB
