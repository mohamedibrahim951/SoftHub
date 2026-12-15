import os
import re
import subprocess
from dataclasses import dataclass
from typing import Optional

PACKAGE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+._@:-]*$")


@dataclass
class SizeInfo:
    download_mb: Optional[float] = None
    space_mb: Optional[float] = None
    already_installed: bool = False
    note: str = ""
    depends_count: Optional[int] = None
    recommends_count: Optional[int] = None
    suggests_count: Optional[int] = None


def run_text(args, timeout=90) -> str:
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    try:
        completed = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return ""
    return completed.stdout or ""


class PackageManager:
    name = ""

    def size_info(self, package: str, recommends: bool = True) -> SizeInfo:
        raise NotImplementedError

    @staticmethod
    def valid_package(package) -> bool:
        return isinstance(package, str) and bool(PACKAGE_NAME.match(package))
