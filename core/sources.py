from dataclasses import dataclass, field
from typing import List, Optional

from core.size_parser import parse_mb

LABELS = {
    "apt": "From APT",
    "dnf": "From DNF",
    "pacman": "From Pacman",
    "github": "From GitHub",
}

SUPPORTED_KEYS = ("apt", "dnf", "pacman", "github")


@dataclass
class Source:
    key: str
    label: str
    commands: List[str] = field(default_factory=list)
    package: str = ""
    size_mb: Optional[float] = None
    download_mb: Optional[float] = None
    download_url: str = ""
    repository: str = ""


def _commands(entry):
    if not isinstance(entry, dict):
        return []
    commands = entry.get("commands")
    if not isinstance(commands, list):
        return []
    return [item.strip() for item in commands if isinstance(item, str) and item.strip()]


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def available_sources(install_sources, manager) -> List[Source]:
    if not manager or not isinstance(install_sources, dict):
        return []
    found = []
    native = install_sources.get(manager)
    commands = _commands(native)
    if commands:
        found.append(
            Source(
                manager,
                LABELS[manager],
                commands,
                _text(native.get("package")),
                parse_mb(native.get("size_mb")),
                parse_mb(native.get("download_mb")),
            )
        )
    block = install_sources.get("github")
    entry = block.get(manager) if isinstance(block, dict) else None
    commands = _commands(entry)
    if commands:
        found.append(
            Source(
                "github",
                LABELS["github"],
                commands,
                "",
                parse_mb(entry.get("size_mb")),
                parse_mb(entry.get("download_mb")),
                _text(entry.get("download_url")) or _text(block.get("download_url")),
                _text(block.get("repository")),
            )
        )
    return found
