import re

from core.size_parser import parse_mb
from package_managers.base import PACKAGE_NAME, PackageManager, SizeInfo, run_text

_INSTALLED = re.compile(r"^Installed Size\s*:\s*([\d.]+)\s*([A-Za-z]+)", re.MULTILINE)
_DOWNLOAD = re.compile(r"^Download Size\s*:\s*([\d.]+)\s*([A-Za-z]+)", re.MULTILINE)


def _values(pattern, text):
    found = []
    for match in pattern.finditer(text):
        value = parse_mb(f"{match.group(1)} {match.group(2)}")
        if value is not None:
            found.append(value)
    return found


def parse_installed_sizes(text):
    return _values(_INSTALLED, text)


def parse_download_sizes(text):
    return _values(_DOWNLOAD, text)


def parse_names(text):
    return [line.strip() for line in text.splitlines() if PACKAGE_NAME.match(line.strip())]


class Pacman(PackageManager):
    name = "pacman"

    def size_info(self, package, recommends=True):
        if not self.valid_package(package):
            return SizeInfo()
        names = parse_names(run_text(["pacman", "-Sp", "--needed", "--print-format", "%n", package]))
        if not names:
            known = parse_installed_sizes(run_text(["pacman", "-Si", package]))
            return SizeInfo(already_installed=True) if known else SizeInfo()
        text = run_text(["pacman", "-Si"] + names)
        spaces = parse_installed_sizes(text)
        downloads = parse_download_sizes(text)
        space = sum(spaces) if len(spaces) == len(names) else None
        download = sum(downloads) if len(downloads) == len(names) else None
        return SizeInfo(download, space)
