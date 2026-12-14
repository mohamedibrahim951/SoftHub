from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

FAMILIES = {
    "debian": "apt",
    "ubuntu": "apt",
    "linuxmint": "apt",
    "raspbian": "apt",
    "pop": "apt",
    "zorin": "apt",
    "kali": "apt",
    "devuan": "apt",
    "elementary": "apt",
    "fedora": "dnf",
    "rhel": "dnf",
    "centos": "dnf",
    "rocky": "dnf",
    "almalinux": "dnf",
    "nobara": "dnf",
    "arch": "pacman",
    "manjaro": "pacman",
    "endeavouros": "pacman",
    "garuda": "pacman",
    "artix": "pacman",
    "cachyos": "pacman",
}


@dataclass(frozen=True)
class SystemInfo:
    distro_id: str
    name: str
    manager: Optional[str]
    id_like: Tuple[str, ...] = ()


def parse_os_release(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def detect(path="/etc/os-release") -> SystemInfo:
    try:
        values = parse_os_release(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return SystemInfo("unknown", "Linux", None)
    distro_id = values.get("ID", "").lower() or "unknown"
    candidates = [distro_id] + values.get("ID_LIKE", "").lower().split()
    manager = next((FAMILIES[item] for item in candidates if item in FAMILIES), None)
    name = values.get("NAME") or values.get("PRETTY_NAME") or distro_id
    return SystemInfo(distro_id, name, manager, tuple(values.get("ID_LIKE", "").lower().split()))
