import re
from typing import Dict, List

from package_managers.base import PACKAGE_NAME, run_text


_FIELDS = {"depends": "dependencies", "predepends": "dependencies", "recommends": "recommends", "suggests": "suggests"}


def _clean(value):
    value = value.strip()
    if not value or value.startswith("<"):
        return ""
    value = value.split("|", 1)[0].strip()
    value = re.split(r"\s+", value, 1)[0]
    value = re.sub(r"\[[^]]+\]$", "", value)
    return value if PACKAGE_NAME.match(value) else ""


def _empty() -> Dict[str, List[str]]:
    return {"dependencies": [], "recommends": [], "suggests": []}


def _add(result, group, value):
    value = _clean(value)
    if value and value not in result[group]:
        result[group].append(value)


def _apt(package):
    result = _empty()
    text = run_text(["apt-cache", "depends", package])
    for line in text.splitlines():
        match = re.match(r"^\s*(PreDepends|Depends|Recommends|Suggests):\s*(\S+)", line)
        if match:
            _add(result, _FIELDS[match.group(1).lower()], match.group(2))
    return result


def _dnf(package):
    result = _empty()
    for option, group in (("--requires", "dependencies"), ("--recommends", "recommends"), ("--suggests", "suggests")):
        text = run_text(["dnf", "repoquery", option, package])
        for line in text.splitlines():
            _add(result, group, line)
    return result


def _pacman(package):
    result = _empty()
    text = run_text(["pacman", "-Si", package])
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, values = line.split(":", 1)
        key = key.strip().lower()
        values = values.strip()
        if key == "depends on":
            for value in values.split():
                _add(result, "dependencies", value)
        elif key == "optional deps":
            for value in values.split():
                _add(result, "suggests", value.split(":", 1)[0])
    return result


def query(manager, package) -> Dict[str, List[str]]:
    """Return direct package relationships grouped for the Custom installer UI."""
    if not isinstance(package, str) or not PACKAGE_NAME.match(package):
        return _empty()
    if manager == "apt":
        return _apt(package)
    if manager == "dnf":
        return _dnf(package)
    if manager == "pacman":
        return _pacman(package)
    return _empty()
