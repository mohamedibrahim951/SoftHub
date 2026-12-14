import re

from core.size_parser import parse_mb
from package_managers.base import PackageManager, SizeInfo, run_text

_NUMBER = r"([\d.]+)\s*([A-Za-z]+)"
_DOWNLOAD = [
    re.compile(r"Total download size:\s*" + _NUMBER),
    re.compile(r"Need to download\s*" + _NUMBER),
]
_SPACE = [
    re.compile(r"Installed size:\s*" + _NUMBER),
    re.compile(r"After this operation,\s*" + _NUMBER + r"\s+extra will be used"),
]
_INSTALLED = re.compile(r"is already installed|Nothing to do", re.IGNORECASE)


def _first(patterns, text):
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            value = parse_mb(f"{match.group(1)} {match.group(2)}")
            if value is not None:
                return value
    return None


def parse_download(text):
    return _first(_DOWNLOAD, text)


def parse_space(text):
    return _first(_SPACE, text)


def parse_already_installed(text):
    return bool(_INSTALLED.search(text))


class Dnf(PackageManager):
    name = "dnf"

    def size_info(self, package, recommends=True):
        if not self.valid_package(package):
            return SizeInfo()
        command = ["dnf", "install", "--assumeno"]
        if not recommends:
            command.append("--setopt=install_weak_deps=False")
        text = run_text(command + [package])
        download = parse_download(text)
        space = parse_space(text)
        if download is not None or space is not None:
            return SizeInfo(download, space)
        if parse_already_installed(text):
            return SizeInfo(already_installed=True)
        return SizeInfo()
