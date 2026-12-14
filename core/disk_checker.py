import shutil
from dataclasses import dataclass
from typing import Optional

GREEN = "green"
YELLOW = "yellow"
RED = "red"
UNKNOWN = "unknown"

YELLOW_CAP_MB = 40 * 1000


@dataclass
class DiskStatus:
    state: str
    percent: Optional[float]


def free_mb(path="/") -> Optional[float]:
    try:
        return shutil.disk_usage(path).free / 1_000_000
    except OSError:
        return None


def evaluate(size_mb, free) -> DiskStatus:
    if size_mb is None or free is None or free <= 0:
        return DiskStatus(UNKNOWN, None)
    percent = size_mb / free * 100
    if size_mb >= free:
        return DiskStatus(RED, percent)
    if size_mb >= min(free * 0.9, YELLOW_CAP_MB):
        return DiskStatus(YELLOW, percent)
    return DiskStatus(GREEN, percent)


def format_percent(percent) -> str:
    if percent is None:
        return ""
    if percent < 0.1:
        return "<0.1%"
    return f"{percent:.1f}%"
