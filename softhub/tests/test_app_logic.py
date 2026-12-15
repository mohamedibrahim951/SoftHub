import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import disk_checker
from core.data_loader import load_all
from core.installer_manager import InstallTask, build_script, check_data_permissions, order_tasks, run_task
from core.search_engine import SearchEngine, filter_ram, filter_weight, minimum_ram_mb
from core.sources import available_sources
from core.system_detector import detect, parse_os_release
from core.versions import DEFAULT_VERSION, is_available, resolve, version_names
from package_managers import get_manager
from package_managers import apt, dnf, pacman
from tests.test_phase2 import make, write


def os_release(tmp, text):
    path = Path(tmp) / "os-release"
    path.write_text(text, encoding="utf-8")
    return str(path)


class DetectorTests(unittest.TestCase):
    def check(self, text, manager, name):
        with tempfile.TemporaryDirectory() as tmp:
            info = detect(os_release(tmp, text))
        self.assertEqual(info.manager, manager)
        self.assertEqual(info.name, name)

    def test_debian(self):
        self.check('NAME="Debian GNU/Linux"\nID=debian\n', "apt", "Debian GNU/Linux")

    def test_ubuntu_like(self):
        self.check('NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\n', "apt", "Ubuntu")

    def test_mint(self):
        self.check('NAME="Linux Mint"\nID=linuxmint\nID_LIKE="ubuntu debian"\n', "apt", "Linux Mint")

    def test_fedora(self):
        self.check('NAME="Fedora Linux"\nID=fedora\n', "dnf", "Fedora Linux")

    def test_arch_derivative(self):
        self.check('NAME="Manjaro Linux"\nID=manjaro\nID_LIKE=arch\n', "pacman", "Manjaro Linux")

    def test_id_like_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            info = detect(os_release(tmp, 'NAME="Linux Mint"\nID=linuxmint\nID_LIKE="ubuntu debian"\n'))
        self.assertEqual(info.id_like, ("ubuntu", "debian"))
        self.assertEqual(info.distro_id, "linuxmint")

    def test_unsupported(self):
        self.check('NAME="Alpine Linux"\nID=alpine\n', None, "Alpine Linux")

    def test_missing_file(self):
        self.assertIsNone(detect("/nonexistent/os-release").manager)


class InstallOrderTests(unittest.TestCase):
    def tasks(self):
        return [
            InstallTask("large", "Large", "x", ["true"], 900),
            InstallTask("small", "Small", "x", ["true"], 10),
            InstallTask("unknown", "Unknown", "x", ["true"]),
        ]

    def test_size_orders_keep_unknown_last(self):
        self.assertEqual([task.app_id for task in order_tasks(self.tasks(), "small_first")], ["small", "large", "unknown"])
        self.assertEqual([task.app_id for task in order_tasks(self.tasks(), "large_first")], ["large", "small", "unknown"])

    def test_custom_order(self):
        self.assertEqual(
            [task.app_id for task in order_tasks(self.tasks(), "custom", ["unknown", "small", "large"])],
            ["unknown", "small", "large"],
        )

    def test_parse_quotes(self):
        self.assertEqual(parse_os_release('ID="x"\n# c\nNAME=\'y\'\n'), {"ID": "x", "NAME": "y"})


SOURCES = {
    "apt": {"package": "codium", "commands": ["sudo apt install -y codium"]},
    "dnf": {"package": "", "commands": []},
    "pacman": {"package": "", "commands": []},
    "github": {
        "repository": "a/b",
        "apt": {"commands": ["wget x", "sudo apt install ./x.deb"], "size_mb": "300 MB"},
        "dnf": {"commands": []},
    },
}


class SourceTests(unittest.TestCase):
    def test_debian_gets_two_sources(self):
        found = available_sources(SOURCES, "apt")
        self.assertEqual([s.key for s in found], ["apt", "github"])
        self.assertEqual(found[0].package, "codium")
        self.assertEqual(found[1].size_mb, 300.0)
        self.assertEqual(found[1].repository, "a/b")
        self.assertEqual(found[1].package, "")

    def test_github_download_url_is_per_distro(self):
        sources = {"github": {"repository": "a/b", "download_url": "general", "apt": {"commands": ["x"], "download_url": "own"}, "dnf": {"commands": ["y"]}}}
        self.assertEqual(available_sources(sources, "apt")[0].download_url, "own")
        self.assertEqual(available_sources(sources, "dnf")[0].download_url, "general")

    def test_direct_download_is_not_a_source(self):
        sources = {"direct_download": {"apt": {"commands": ["x"]}}}
        self.assertEqual(available_sources(sources, "apt"), [])

    def test_stored_sizes_on_package_manager_sources(self):
        found = available_sources({"apt": {"package": "p", "commands": ["x"], "size_mb": "90 MB", "download_mb": 20}}, "apt")
        self.assertEqual((found[0].size_mb, found[0].download_mb), (90.0, 20.0))

    def test_fedora_gets_none(self):
        self.assertEqual(available_sources(SOURCES, "dnf"), [])

    def test_no_manager(self):
        self.assertEqual(available_sources(SOURCES, None), [])

    def test_github_only(self):
        found = available_sources({"github": {"apt": {"commands": ["x"]}}}, "apt")
        self.assertEqual([s.key for s in found], ["github"])
        self.assertIsNone(found[0].size_mb)


class VersionTests(unittest.TestCase):
    def data(self):
        return make(
            "blender",
            "graphics",
            details={"long_description": "base", "min": {"ram": "2GB", "cpu": ""}},
            alt_versions=[
                {
                    "version": "3.6",
                    "details": {"long_description": "old", "min": {"ram": "1GB"}},
                    "install_sources": {"apt": {"package": "blender36", "commands": ["install36"]}},
                },
                {"version": "5.1"},
            ],
        )

    def test_names(self):
        self.assertEqual(version_names(self.data()), [DEFAULT_VERSION, "3.6", "5.1"])

    def test_default(self):
        resolved = resolve(self.data(), DEFAULT_VERSION, "apt")
        self.assertEqual(resolved.sources[0].package, "blender")
        self.assertEqual(resolved.details["min"]["ram"], "2GB")

    def test_alt_overrides(self):
        resolved = resolve(self.data(), "3.6", "apt")
        self.assertEqual(resolved.sources[0].package, "blender36")
        self.assertEqual(resolved.details["long_description"], "old")
        self.assertEqual(resolved.details["min"]["ram"], "1GB")

    def test_alt_without_sources_uses_base(self):
        resolved = resolve(self.data(), "5.1", "apt")
        self.assertEqual(resolved.sources[0].package, "blender")
        self.assertEqual(resolved.details["long_description"], "base")

    def test_alt_with_other_manager_only_is_unavailable(self):
        resolved = resolve(self.data(), "3.6", "dnf")
        self.assertEqual(resolved.sources, [])

    def test_availability(self):
        self.assertTrue(is_available(self.data(), "apt"))
        self.assertFalse(is_available(self.data(), "pacman"))


class DiskTests(unittest.TestCase):
    def test_states(self):
        self.assertEqual(disk_checker.evaluate(None, 1000).state, "unknown")
        self.assertEqual(disk_checker.evaluate(10, None).state, "unknown")
        self.assertEqual(disk_checker.evaluate(10, 1000).state, "green")
        self.assertEqual(disk_checker.evaluate(900, 1000).state, "yellow")
        self.assertEqual(disk_checker.evaluate(1000, 1000).state, "red")
        self.assertEqual(disk_checker.evaluate(2000, 1000).state, "red")

    def test_yellow_cap(self):
        free = 500 * 1000
        self.assertEqual(disk_checker.evaluate(39 * 1000, free).state, "green")
        self.assertEqual(disk_checker.evaluate(41 * 1000, free).state, "yellow")

    def test_percent(self):
        self.assertAlmostEqual(disk_checker.evaluate(250, 1000).percent, 25.0)
        self.assertEqual(disk_checker.format_percent(0.01), "<0.1%")
        self.assertEqual(disk_checker.format_percent(12.34), "12.3%")

    def test_free_space_readable(self):
        self.assertGreater(disk_checker.free_mb("/"), 0)


class SearchTests(unittest.TestCase):
    def test_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "programming.jsonl", [make("vscodium", "programming", subcategory="web_development", description="code editor", weight="mid"), make("godot", "programming", subcategory="game_development", weight="heavy")])
            write(tmp, "graphics.jsonl", [make("gimp", "graphics")])
            engine = SearchEngine(load_all(tmp))
            self.assertEqual([r.id for r in engine.search("code").apps], ["vscodium"])
            self.assertEqual(engine.search("programming").categories, ["programming"])
            self.assertEqual(engine.search("web dev").subcategories, [("programming", "web_development")])
            self.assertEqual(engine.search("").apps, [])
            self.assertEqual(engine.search("zzz").apps, [])
            records = load_all(tmp).records
            self.assertEqual([r.id for r in filter_weight(records, "heavy")], ["godot"])
            self.assertEqual(len(filter_weight(records, None)), 3)

    def test_ram_filter_parses_human_readable_requirements(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(
                tmp,
                "tools.jsonl",
                [
                    make("small", "tools", details={"min": {"ram": "512MB available (estimated)"}}),
                    make("medium", "tools", details={"min": {"ram": "2GB available (estimate)"}}),
                    make("decimal", "tools", details={"min": {"ram": "1.5 GiB minimum"}}),
                    make("unknown", "tools", details={"min": {"ram": "Not formally published"}}),
                    make("any", "tools", details={"min": {"ram": "any"}}),
                ],
            )
            records = load_all(tmp).records
            by_id = {record.id: record for record in records}
            self.assertEqual(minimum_ram_mb(by_id["small"]), 512.0)
            self.assertEqual(minimum_ram_mb(by_id["medium"]), 2000.0)
            self.assertAlmostEqual(minimum_ram_mb(by_id["decimal"]), 1.5 * 1073.741824)
            self.assertIsNone(minimum_ram_mb(by_id["unknown"]))
            self.assertEqual(
                {record.id for record in filter_ram(records, 1024)},
                {"small", "unknown", "any"},
            )
            self.assertEqual(len(filter_ram(records, None)), 5)

    def test_any_minimums_are_lightweight(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(
                tmp,
                "tools.jsonl",
                [
                    make(
                        "any_tool",
                        "tools",
                        weight="heavy",
                        details={"min": {"ram": "Any", "cpu": "Any", "gpu": "Any", "disk": "Any"}},
                    )
                ],
            )
            records = load_all(tmp).records
            self.assertEqual([record.id for record in filter_weight(records, "low")], ["any_tool"])


SIMULATION = """Reading package lists...
Building dependency tree...
Reading state information...
The following NEW packages will be installed:
  dummydep dummyrec dummytest
0 upgraded, 3 newly installed, 0 to remove and 0 not upgraded.
Inst dummydep (1.0 localhost [all])
Inst dummyrec (1.0 localhost [all])
Inst dummytest (1.0 localhost [all])
Conf dummydep (1.0 localhost [all])
Conf dummyrec (1.0 localhost [all])
Conf dummytest (1.0 localhost [all])
"""

SHOW = """Package: dummytest
Version: 1.0
Installed-Size: 5120
Maintainer: t <t@x.y>
Depends: dummydep
Recommends: dummyrec
Size: 5243660
Description: d
 long description line

Package: dummydep
Version: 1.0
Installed-Size: 2048
Size: 2097834
Description: d

Package: dummyrec
Version: 1.0
Installed-Size: 1024
Size: 1049232
Description: d
"""

UPGRADE_SIMULATION = "Inst libfoo [1.0] (1.1 Debian:13/stable [amd64])\nInst bar (2 Debian:13/stable [all])\n"

DNF4 = """Transaction Summary
Install  43 Packages

Total download size: 20 M
Installed size: 90 M
Operation aborted.
"""

DNF5 = "Total size of inbound packages is 20 MiB. Need to download 20 MiB.\nAfter this operation, 90 MiB extra will be used (install 90 MiB, replace 0 B).\n"

PACMAN_INFO = (
    "Name            : vlc\nDownload Size   : 2.00 MiB\nInstalled Size  : 10.00 MiB\n\n"
    "Name            : libfoo\nDownload Size   : 512.00 KiB\nInstalled Size  : 1.50 MiB\n"
)

MIB = 1.048576
KIB = 0.001024


def fake_apt(simulation, show="", dpkg=""):
    def run(args, timeout=90):
        if args[0] == "apt-get":
            return simulation
        if args[0] == "apt-cache":
            return show
        if args[0] == "dpkg-query":
            return dpkg
        return ""

    return run


class ParserTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(apt, "_load_python_apt", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_apt_plan_from_real_output(self):
        self.assertEqual(
            apt.parse_plan(SIMULATION),
            [("dummydep", False), ("dummyrec", False), ("dummytest", False)],
        )

    def test_apt_plan_marks_upgrades(self):
        self.assertEqual(apt.parse_plan(UPGRADE_SIMULATION), [("libfoo", True), ("bar", False)])

    def test_apt_show_blocks(self):
        records = apt.parse_show(SHOW)
        self.assertEqual([r["Package"] for r in records], ["dummytest", "dummydep", "dummyrec"])
        self.assertEqual(records[0]["Installed-Size"], "5120")
        self.assertEqual(records[0]["Size"], "5243660")
        self.assertEqual(apt.parse_show(""), [])

    def test_apt_sizes_match_real_apt_output(self):
        with mock.patch.object(apt, "run_text", fake_apt(SIMULATION, SHOW)):
            info = apt.Apt().size_info("dummytest")
        self.assertAlmostEqual(info.download_mb, 8.390726)
        self.assertAlmostEqual(info.space_mb, 8.388608)
        self.assertFalse(info.already_installed)

    def test_apt_upgrade_subtracts_installed_size(self):
        show = "Package: libfoo\nInstalled-Size: 2000\nSize: 1000000\n\nPackage: bar\nInstalled-Size: 100\nSize: 50000\n"
        with mock.patch.object(apt, "run_text", fake_apt(UPGRADE_SIMULATION, show, "1500\n")):
            info = apt.Apt().size_info("libfoo")
        self.assertAlmostEqual(info.download_mb, 1.05)
        self.assertAlmostEqual(info.space_mb, 600 * 1024 / 1_000_000)

    def test_apt_unreadable_cases(self):
        with mock.patch.object(apt, "run_text", fake_apt("", "")):
            info = apt.Apt().size_info("x")
        self.assertEqual((info.download_mb, info.space_mb, info.already_installed), (None, None, False))
        with mock.patch.object(apt, "run_text", fake_apt(SIMULATION, "Package: only-one\nSize: 1\nInstalled-Size: 1\n")):
            self.assertIsNone(apt.Apt().size_info("x").space_mb)
        with mock.patch.object(apt, "run_text", fake_apt(SIMULATION, SHOW.replace("Installed-Size: 2048\n", ""))):
            self.assertIsNone(apt.Apt().size_info("x").space_mb)

    def test_apt_already_installed(self):
        text = "Reading package lists...\ncurl is already the newest version (8.5.0).\n0 upgraded, 0 newly installed"
        with mock.patch.object(apt, "run_text", fake_apt(text)):
            self.assertTrue(apt.Apt().size_info("curl").already_installed)
        self.assertTrue(apt.parse_already_installed(text))
        self.assertFalse(apt.parse_already_installed(SIMULATION))

    def test_apt_commands_never_install(self):
        calls = []

        def run(args, timeout=90):
            calls.append(args)
            return SIMULATION if args[0] == "apt-get" else SHOW

        with mock.patch.object(apt, "run_text", run):
            apt.Apt().size_info("dummytest")
        self.assertEqual(calls[0], ["apt-get", "-s", "install", "dummytest"])
        for args in calls:
            self.assertNotIn("--assume-no", args)
            self.assertNotIn("-y", args)

    def test_dnf(self):
        self.assertAlmostEqual(dnf.parse_download(DNF4), 20 * MIB)
        self.assertAlmostEqual(dnf.parse_space(DNF4), 90 * MIB)
        self.assertAlmostEqual(dnf.parse_download(DNF5), 20 * MIB)
        self.assertAlmostEqual(dnf.parse_space(DNF5), 90 * MIB)
        self.assertTrue(dnf.parse_already_installed("Nothing to do."))
        with mock.patch.object(dnf, "run_text", return_value=DNF4):
            info = dnf.Dnf().size_info("vlc")
        self.assertAlmostEqual(info.download_mb, 20 * MIB)
        self.assertAlmostEqual(info.space_mb, 90 * MIB)

    def test_pacman_parsers(self):
        self.assertEqual(pacman.parse_installed_sizes(PACMAN_INFO), [10 * MIB, 1.5 * MIB])
        self.assertEqual(pacman.parse_download_sizes(PACMAN_INFO), [2 * MIB, 512 * KIB])
        self.assertEqual(pacman.parse_names("vlc\nlibfoo\n\nwarning: x y\n"), ["vlc", "libfoo"])

    def test_pacman_size_info_sums_dependencies(self):
        def fake(args, timeout=90):
            return "vlc\nlibfoo\n" if "-Sp" in args else PACMAN_INFO

        with mock.patch.object(pacman, "run_text", side_effect=fake):
            info = pacman.Pacman().size_info("vlc")
        self.assertAlmostEqual(info.download_mb, 2 * MIB + 512 * KIB)
        self.assertAlmostEqual(info.space_mb, 11.5 * MIB)

    def test_pacman_incomplete_data_is_unknown(self):
        def fake(args, timeout=90):
            return "vlc\nlibfoo\nlibbar\n" if "-Sp" in args else PACMAN_INFO

        with mock.patch.object(pacman, "run_text", side_effect=fake):
            info = pacman.Pacman().size_info("vlc")
        self.assertEqual((info.download_mb, info.space_mb), (None, None))

    def test_pacman_already_installed(self):
        def fake(args, timeout=90):
            return "" if "-Sp" in args else PACMAN_INFO

        with mock.patch.object(pacman, "run_text", side_effect=fake):
            self.assertTrue(pacman.Pacman().size_info("vlc").already_installed)

    def test_registry(self):
        self.assertEqual(get_manager("apt").name, "apt")
        self.assertEqual(get_manager("dnf").name, "dnf")
        self.assertEqual(get_manager("pacman").name, "pacman")
        self.assertIsNone(get_manager("zypper"))

    def test_package_name_validation(self):
        manager = get_manager("apt")
        self.assertTrue(manager.valid_package("libstdc++6"))
        self.assertFalse(manager.valid_package("-rf"))
        self.assertFalse(manager.valid_package("a b"))
        self.assertFalse(manager.valid_package("a;b"))
        info = manager.size_info("a;b")
        self.assertEqual((info.download_mb, info.space_mb), (None, None))


def plain(argv):
    return list(argv)


class InstallerTests(unittest.TestCase):
    def test_script(self):
        script = build_script(["echo a", " ", "echo b"])
        self.assertTrue(script.endswith("echo a && echo b"))

    def test_success_streams_output(self):
        lines = []
        task = InstallTask("a", "A", "From APT", ["echo hello", "true"])
        result = run_task(task, lines.append, wrap=plain)
        self.assertTrue(result.success)
        self.assertIn("hello\n", lines)

    def test_failure_is_reported(self):
        task = InstallTask("a", "A", "From APT", ["echo before", "exit 3", "echo after"])
        lines = []
        result = run_task(task, lines.append, wrap=plain)
        self.assertFalse(result.success)
        self.assertEqual(result.returncode, 3)
        self.assertNotIn("after\n", lines)

    def test_stops_at_first_failing_command(self):
        task = InstallTask("a", "A", "x", ["false", "echo never"])
        lines = []
        self.assertFalse(run_task(task, lines.append, wrap=plain).success)
        self.assertEqual([l for l in lines if "never" in l], [])

    def test_cancelled_authentication(self):
        task = InstallTask("a", "A", "x", ["exit 126"])
        result = run_task(task, lambda line: None, wrap=plain)
        self.assertFalse(result.success)
        self.assertIn("Authentication", result.message)

    def test_empty_commands(self):
        self.assertFalse(run_task(InstallTask("a", "A", "x", []), lambda line: None, wrap=plain).success)

    def test_missing_pkexec_is_reported(self):
        def broken(argv):
            raise FileNotFoundError("pkexec is not installed")

        result = run_task(InstallTask("a", "A", "x", ["true"]), lambda line: None, wrap=broken)
        self.assertFalse(result.success)
        self.assertIn("pkexec", result.message)

    def test_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "x.jsonl"
            file.write_text("", encoding="utf-8")
            os.chmod(tmp, 0o755)
            os.chmod(file, 0o644)
            self.assertEqual(check_data_permissions(tmp), [])
            os.chmod(file, 0o666)
            self.assertTrue(check_data_permissions(tmp))
            os.chmod(file, 0o644)
            os.chmod(tmp, 0o777)
            self.assertTrue(check_data_permissions(tmp))
            os.chmod(tmp, 0o755)


if __name__ == "__main__":
    unittest.main()
