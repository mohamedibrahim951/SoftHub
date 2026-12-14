from dataclasses import dataclass
from typing import Any, List, Optional

from core.system_detector import FAMILIES


MANAGER_LABELS = {
    "apt": "APT",
    "dnf": "DNF",
    "pacman": "Pacman",
}
DISTRO_LABELS = {
    "apt": "Debian",
    "dnf": "Fedora",
    "pacman": "Arch Linux",
}
DISTRO_IDS = {
    "debian": "Debian",
    "ubuntu": "Ubuntu",
    "linuxmint": "Linux Mint",
    "pop": "Pop!_OS",
    "zorin": "Zorin OS",
    "elementary": "elementary OS",
    "kali": "Kali Linux",
    "raspbian": "Raspberry Pi OS",
    "fedora": "Fedora",
    "rhel": "Red Hat Enterprise Linux",
    "centos": "CentOS",
    "rocky": "Rocky Linux",
    "almalinux": "AlmaLinux",
    "arch": "Arch Linux",
    "manjaro": "Manjaro",
    "endeavouros": "EndeavourOS",
    "garuda": "Garuda Linux",
}
SOURCE_LABELS = {
    "apt": "APT package",
    "dnf": "DNF package",
    "pacman": "Pacman package",
    "github": "GitHub release",
    "git": "Git repository",
    "deb": "DEB package",
    "rpm": "RPM package",
    "flatpak": "Flatpak",
    "snap": "Snap",
    "appimage": "AppImage",
    "aur": "AUR package",
    "source": "Source build",
    "url": "Download URL",
    "manual": "Manual installation",
    "archive": "Archive download",
}


@dataclass(frozen=True)
class SourceDetail:
    key: str
    label: str
    commands: List[str]
    package: str = ""
    download_url: str = ""
    repository: str = ""
    highlighted: bool = False


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _commands(entry):
    if not isinstance(entry, dict):
        return []
    values = entry.get("commands")
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    return [value.strip() for value in values if isinstance(value, str) and value.strip()]


def _manager_for_key(value):
    normalized = value.casefold() if isinstance(value, str) else ""
    return normalized if normalized in MANAGER_LABELS else FAMILIES.get(normalized)


def _distro_name(manager, distro_id="", active_manager=None, source_key=None):
    source_key = source_key.casefold() if isinstance(source_key, str) else ""
    source_manager = _manager_for_key(source_key) if source_key else manager
    if source_manager == active_manager and source_key in DISTRO_IDS:
        return DISTRO_IDS[source_key]
    if manager == active_manager and distro_id:
        return DISTRO_IDS.get(distro_id.casefold(), distro_id.replace("_", " ").title())
    if source_key in DISTRO_IDS:
        return DISTRO_IDS[source_key]
    return DISTRO_LABELS.get(source_manager or manager, (source_manager or manager or "source").upper())


def _entry_details(key, entry, label, highlighted=False):
    if isinstance(entry, str):
        value = entry.strip()
        if not value:
            return None
        return SourceDetail(key, label, [], "", value, "", highlighted)
    if not isinstance(entry, dict):
        return None
    commands = _commands(entry)
    package = _text(entry.get("package"))
    download_url = _text(entry.get("download_url")) or _text(entry.get("url"))
    repository = _text(entry.get("repository"))
    if not commands and not download_url and not repository and not package:
        return None
    return SourceDetail(key, label, commands, package, download_url, repository, highlighted)


def collect_source_details(install_sources: Any, manager: Optional[str], distro_id: str = "") -> List[SourceDetail]:
    if not isinstance(install_sources, dict):
        return []
    active_manager = (manager or "").casefold()
    details = []

    for key, entry in install_sources.items():
        if not isinstance(key, str):
            continue
        normalized = key.strip().casefold()
        base_label = SOURCE_LABELS.get(normalized, normalized.replace("_", " ").replace("-", " ").title())

        if normalized == "github" and isinstance(entry, dict):
            repository = _text(entry.get("repository"))
            download_url = _text(entry.get("download_url")) or _text(entry.get("url"))
            parent_commands = _commands(entry)
            parent_package = _text(entry.get("package"))
            if repository or download_url or parent_commands or parent_package:
                details.append(SourceDetail("github", "GitHub release", parent_commands, parent_package, download_url, repository, False))
            for child_key, child in entry.items():
                if child_key in ("repository", "download_url", "url", "commands", "package", "download_mb", "size_mb"):
                    continue
                child_manager = str(child_key).casefold()
                resolved_manager = _manager_for_key(child_manager)
                distro = _distro_name(resolved_manager, distro_id, active_manager, child_manager)
                if resolved_manager in MANAGER_LABELS:
                    label = f"{distro}: GitHub release commands"
                    highlighted = resolved_manager == active_manager
                else:
                    label = f"GitHub · {child_key}"
                    highlighted = False
                item = _entry_details("github", child, label, highlighted)
                if item:
                    details.append(SourceDetail(
                        item.key,
                        item.label,
                        item.commands,
                        item.package,
                        item.download_url or download_url,
                        item.repository or repository,
                        item.highlighted,
                    ))
            continue

        if isinstance(entry, dict):
            nested = [(child_key, child) for child_key, child in entry.items() if isinstance(child, dict)]
            if nested and not _commands(entry) and not any(entry.get(field) for field in ("package", "download_url", "url", "repository")):
                for child_key, child in nested:
                    child_manager = str(child_key).casefold()
                    resolved_manager = _manager_for_key(child_manager)
                    if resolved_manager in MANAGER_LABELS:
                        distro = _distro_name(resolved_manager, distro_id, active_manager, child_manager)
                        label = f"{distro}: {base_label}"
                        highlighted = resolved_manager == active_manager
                    else:
                        label = f"{base_label} · {child_key}"
                        highlighted = False
                    item = _entry_details(normalized, child, label, highlighted)
                    if item:
                        details.append(item)
                continue

        if normalized in MANAGER_LABELS:
            label = f"{_distro_name(normalized, distro_id, active_manager)}: {MANAGER_LABELS[normalized]} package"
            highlighted = normalized == active_manager
        elif normalized == "deb" and active_manager == "apt":
            label = f"{_distro_name(active_manager, distro_id, active_manager)}: {base_label}"
            highlighted = True
        elif normalized == "rpm" and active_manager == "dnf":
            label = f"{_distro_name(active_manager, distro_id, active_manager)}: {base_label}"
            highlighted = True
        else:
            label = base_label
            highlighted = False
        item = _entry_details(normalized, entry, label, highlighted)
        if item:
            details.append(item)

    return details
