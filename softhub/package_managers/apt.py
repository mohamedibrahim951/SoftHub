import re
import threading

from core.size_parser import bytes_to_mb, kib_to_mb
from package_managers.base import PACKAGE_NAME, PackageManager, SizeInfo, run_text

_INST = re.compile(r"^Inst\s+(\S+)(\s+\[[^\]]+\])?\s+\(", re.MULTILINE)
_NEWEST = re.compile(r"is already the newest version")
_DEPENDENCY_LINE = re.compile(r"^\s+(Depends|Recommends|Suggests):\s*(\S+)", re.MULTILINE)
_LOCK = threading.Lock()


def parse_plan(text):
    return [(match.group(1), bool(match.group(2))) for match in _INST.finditer(text)]


def parse_show(text):
    records = []
    for chunk in re.split(r"\n\s*\n", text.strip()):
        fields = {}
        for line in chunk.splitlines():
            if not line or line[0] in " \t" or ":" not in line:
                continue
            key, value = line.split(":", 1)
            fields.setdefault(key.strip(), value.strip())
        if "Package" in fields:
            records.append(fields)
    return records


def parse_already_installed(text):
    return bool(_NEWEST.search(text))


def parse_dependency_counts(text):
    counts = {"Depends": 0, "Recommends": 0, "Suggests": 0}
    for relation, package in _DEPENDENCY_LINE.findall(text):
        if package and package != "<none>":
            counts[relation] += 1
    return counts


def dependency_counts(package):
    return parse_dependency_counts(run_text(["apt-cache", "depends", package]))


def _integers(text):
    return [int(line.strip()) for line in text.splitlines() if line.strip().isdigit()]


def _load_python_apt():
    try:
        import apt
        import apt_pkg
    except ImportError:
        return None
    return apt, apt_pkg


def _with_python_apt(package, recommends):
    modules = _load_python_apt()
    if modules is None:
        return None
    apt, apt_pkg = modules
    try:
        counts = dependency_counts(package)
        with _LOCK:
            apt_pkg.init_config()
            apt_pkg.config.set("APT::Install-Recommends", "1" if recommends else "0")
            cache = apt.Cache()
            if package not in cache:
                return SizeInfo()
            item = cache[package]
            if item.is_installed and not item.is_upgradable:
                return SizeInfo(
                    already_installed=True,
                    depends_count=counts["Depends"],
                    recommends_count=counts["Recommends"],
                    suggests_count=counts["Suggests"],
                )
            item.mark_install()
            if not (item.marked_install or item.marked_upgrade):
                return SizeInfo()
            return SizeInfo(
                bytes_to_mb(cache.required_download),
                bytes_to_mb(max(0, cache.required_space)),
                depends_count=counts["Depends"],
                recommends_count=counts["Recommends"],
                suggests_count=counts["Suggests"],
            )
    except Exception:
        return None


def _with_simulation(package, recommends):
    command = ["apt-get", "-s", "install"]
    if not recommends:
        command.append("--no-install-recommends")
    simulation = run_text(command + [package])
    counts = dependency_counts(package)
    plan = parse_plan(simulation)
    if not plan:
        if parse_already_installed(simulation):
            return SizeInfo(
                already_installed=True,
                depends_count=counts["Depends"],
                recommends_count=counts["Recommends"],
                suggests_count=counts["Suggests"],
            )
        return SizeInfo()
    names = [name for name, _ in plan]
    if not all(PACKAGE_NAME.match(name) for name in names):
        return SizeInfo()
    records = parse_show(run_text(["apt-cache", "show", "--no-all-versions"] + names))
    if len(records) != len(names):
        return SizeInfo()
    try:
        download_bytes = sum(int(record["Size"]) for record in records)
        new_kib = sum(int(record["Installed-Size"]) for record in records)
    except (KeyError, ValueError):
        return SizeInfo()
    upgrades = [name for name, upgrade in plan if upgrade]
    old_kib = 0
    if upgrades:
        values = _integers(run_text(["dpkg-query", "-W", "-f", "${Installed-Size}\n"] + upgrades))
        if len(values) != len(upgrades):
            return SizeInfo(
                bytes_to_mb(download_bytes), None,
                depends_count=counts["Depends"],
                recommends_count=counts["Recommends"],
                suggests_count=counts["Suggests"],
            )
        old_kib = sum(values)
    return SizeInfo(
        bytes_to_mb(download_bytes), kib_to_mb(max(0, new_kib - old_kib)),
        depends_count=counts["Depends"],
        recommends_count=counts["Recommends"],
        suggests_count=counts["Suggests"],
    )


class Apt(PackageManager):
    name = "apt"

    def size_info(self, package, recommends=True):
        if not self.valid_package(package):
            return SizeInfo()
        info = _with_python_apt(package, recommends)
        if info is not None:
            return info
        return _with_simulation(package, recommends)
