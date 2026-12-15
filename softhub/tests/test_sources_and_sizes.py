import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.github_sizes import GithubSizes, choose_asset, find_target, target_for
from core.images import resolve_image
from core.dependencies import query
from core.installer_manager import apply_custom_packages, apply_recommends
from core.models import AppRecord
from core.search_engine import UNKNOWN_LICENSE, collect_licenses, filter_license
from core.size_cache import SizeCache
from core.size_service import SizeService
from core.sources import Source
from core.system_detector import SystemInfo
from package_managers import apt, dnf
from package_managers.base import SizeInfo
from tests.test_phase2 import make


def mib(value):
    return int(value * 1048576)


PENGUINS = {
    "penguins-eggs-alpine.zip": mib(37.71),
    "penguins-eggs-arch.zip": mib(31.59),
    "penguins-eggs-debian-arm64.zip": mib(20.56),
    "penguins-eggs-debian-riscv64.zip": mib(20.87),
    "penguins-eggs-debian.zip": mib(21.62),
    "penguins-eggs-fedora.zip": mib(22.62),
    "penguins-eggs-manjaro.zip": mib(31.59),
    "penguins-eggs-opensuse.zip": mib(22.09),
}

DEBIAN = SystemInfo("debian", "Debian GNU/Linux", "apt")
UBUNTU = SystemInfo("ubuntu", "Ubuntu", "apt", ("debian",))
MINT = SystemInfo("linuxmint", "Linux Mint", "apt", ("ubuntu", "debian"))
FEDORA = SystemInfo("fedora", "Fedora Linux", "dnf")
ARCH = SystemInfo("arch", "Arch Linux", "pacman")
MANJARO = SystemInfo("manjaro", "Manjaro Linux", "pacman", ("arch",))


class AssetChoiceTests(unittest.TestCase):
    def test_distro_specific_files_from_the_real_release(self):
        self.assertEqual(choose_asset(PENGUINS, DEBIAN), "penguins-eggs-debian.zip")
        self.assertEqual(choose_asset(PENGUINS, UBUNTU), "penguins-eggs-debian.zip")
        self.assertEqual(choose_asset(PENGUINS, MINT), "penguins-eggs-debian.zip")
        self.assertEqual(choose_asset(PENGUINS, FEDORA), "penguins-eggs-fedora.zip")
        self.assertEqual(choose_asset(PENGUINS, ARCH), "penguins-eggs-arch.zip")
        self.assertEqual(choose_asset(PENGUINS, MANJARO), "penguins-eggs-manjaro.zip")

    def test_other_architectures_are_never_chosen(self):
        only_arm = {"app-debian-arm64.deb": 1, "app-debian-riscv64.deb": 1}
        self.assertIsNone(choose_asset(only_arm, DEBIAN))

    def test_amd64_wins_among_architectures(self):
        assets = {"app-debian-arm64.deb": 1, "app-debian.deb": 2, "app-debian-amd64.deb": 3, "app-fedora-amd64.rpm": 4}
        self.assertEqual(choose_asset(assets, DEBIAN), "app-debian-amd64.deb")
        assets = {"app-debian-arm64.deb": 1, "app-debian-x86_64.deb": 2, "app-fedora-amd64.rpm": 4}
        self.assertEqual(choose_asset(assets, DEBIAN), "app-debian-x86_64.deb")

    def test_generic_file_for_the_distro_is_kept_when_other_distros_have_amd64(self):
        assets = {"tool-debian.deb": 1, "tool-fedora-amd64.rpm": 2}
        self.assertEqual(choose_asset(assets, DEBIAN), "tool-debian.deb")

    def test_native_extension_breaks_ties(self):
        assets = {"a-debian.deb": 1, "b-debian.tar.gz": 2}
        self.assertEqual(choose_asset(assets, DEBIAN), "a-debian.deb")

    def test_extension_is_used_when_no_distro_word_matches(self):
        assets = {"tool_1.0_amd64.deb": 1, "tool-1.0.x86_64.rpm": 2, "tool.AppImage": 3}
        self.assertEqual(choose_asset(assets, DEBIAN), "tool_1.0_amd64.deb")
        self.assertEqual(choose_asset(assets, FEDORA), "tool-1.0.x86_64.rpm")

    def test_ambiguous_choice_is_unknown(self):
        self.assertIsNone(choose_asset({"a-debian-1.zip": 1, "a-debian-2.zip": 2}, DEBIAN))

    def test_versioned_distro_words(self):
        self.assertEqual(choose_asset({"x-ubuntu24.zip": 1, "x-fedora.zip": 2}, UBUNTU), "x-ubuntu24.zip")

    def test_archive_is_not_arch(self):
        self.assertIsNone(choose_asset({"x-archive.zip": 1}, ARCH))


class TargetTests(unittest.TestCase):
    def test_release_file_url_inside_a_command(self):
        command = "wget https://github.com/o/r/releases/download/v1.2/pkg_1.2_amd64.deb -O /tmp/x.deb && sudo apt install ./x.deb"
        self.assertEqual(find_target(command), ("o", "r", "v1.2", "pkg_1.2_amd64.deb"))

    def test_latest_download_url(self):
        self.assertEqual(find_target("curl -LO https://github.com/o/r/releases/latest/download/app.rpm"), ("o", "r", None, "app.rpm"))

    def test_repository_only(self):
        self.assertEqual(find_target("https://github.com/o/r"), ("o", "r", None, None))
        self.assertEqual(find_target("https://github.com/o/r.git"), ("o", "r", None, None))
        self.assertEqual(find_target("https://github.com/o/r/releases"), ("o", "r", None, None))

    def test_variables_fall_back_to_the_repository(self):
        url = "https://github.com/o/r/releases/download/v${V}/x_${V}.deb"
        self.assertEqual(find_target(url), ("o", "r", None, None))

    def test_percent_encoded_names(self):
        self.assertEqual(find_target("https://github.com/o/r/releases/download/v1/pkg%2Bgit.deb")[3], "pkg+git.deb")

    def test_other_domains_are_ignored(self):
        self.assertIsNone(find_target("wget https://example.org/file.deb"))
        self.assertIsNone(find_target("apt install foo"))

    def test_source_prefers_a_file_over_a_repository(self):
        source = Source("github", "From GitHub", ["git clone https://github.com/o/r", "wget https://github.com/o/r/releases/download/v1/a.deb"])
        self.assertEqual(target_for(source), ("o", "r", "v1", "a.deb"))

    def test_source_uses_download_url_then_repository_field(self):
        source = Source("github", "From GitHub", ["true"], download_url="https://github.com/o/r/releases/download/v1/b.deb")
        self.assertEqual(target_for(source)[3], "b.deb")
        source = Source("github", "From GitHub", ["true"], repository="o/r")
        self.assertEqual(target_for(source), ("o", "r", None, None))
        self.assertIsNone(target_for(Source("github", "From GitHub", ["true"])))


class Fetcher:
    def __init__(self, payload=None, error=""):
        self.payload = payload
        self.error = error
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        return self.payload, self.error


def release(assets):
    return {"assets": [{"name": name, "size": size} for name, size in assets.items()]}


class GithubLookupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = SizeCache(Path(self.tmp.name) / "sizes.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_exact_file_and_cache(self):
        fetch = Fetcher(release({"pkg.deb": 1500000}))
        reader = GithubSizes(self.cache, fetch)
        source = Source("github", "From GitHub", ["wget https://github.com/o/r/releases/download/v1.2/pkg.deb"])
        info = reader.lookup(source, DEBIAN)
        self.assertEqual((info.download_mb, info.space_mb, info.note), (1.5, None, "pkg.deb"))
        reader.lookup(source, DEBIAN)
        self.assertEqual(fetch.urls, ["https://api.github.com/repos/o/r/releases/tags/v1.2"])

    def test_latest_release_and_distro_choice_from_real_listing(self):
        fetch = Fetcher(release(PENGUINS))
        reader = GithubSizes(self.cache, fetch)
        source = Source("github", "From GitHub", ["true"], repository="pieroproietti/penguins-eggs")
        debian = reader.lookup(source, DEBIAN)
        fedora = reader.lookup(source, FEDORA)
        self.assertAlmostEqual(debian.download_mb, mib(21.62) / 1_000_000)
        self.assertEqual(debian.note, "penguins-eggs-debian.zip")
        self.assertAlmostEqual(fedora.download_mb, mib(22.62) / 1_000_000)
        self.assertEqual(fetch.urls, ["https://api.github.com/repos/pieroproietti/penguins-eggs/releases/latest"])

    def test_missing_file_and_errors_are_explained(self):
        reader = GithubSizes(self.cache, Fetcher(release({"other.deb": 1})))
        source = Source("github", "From GitHub", ["https://github.com/o/r/releases/download/v1/pkg.deb"])
        self.assertIn("not in the release", reader.lookup(source, DEBIAN).note)
        failing = GithubSizes(SizeCache(Path(self.tmp.name) / "other.json"), Fetcher(None, "GitHub is not reachable"))
        info = failing.lookup(source, DEBIAN)
        self.assertEqual((info.download_mb, info.note), (None, "GitHub is not reachable"))
        self.assertIsNone(failing.cache.get("gh|o/r|v1", 100))

    def test_no_link(self):
        info = GithubSizes(self.cache, Fetcher()).lookup(Source("github", "From GitHub", ["true"]), DEBIAN)
        self.assertIsNone(info.download_mb)
        self.assertIn("No GitHub link", info.note)

    def test_no_matching_file(self):
        reader = GithubSizes(self.cache, Fetcher(release({"a-1.zip": 1, "a-2.zip": 2})))
        info = reader.lookup(Source("github", "From GitHub", ["true"], repository="o/r"), DEBIAN)
        self.assertIsNone(info.download_mb)
        self.assertIn("matches this system", info.note)

    def test_release_without_files(self):
        reader = GithubSizes(self.cache, Fetcher({"assets": []}))
        info = reader.lookup(Source("github", "From GitHub", ["true"], repository="o/r"), DEBIAN)
        self.assertIsNone(info.download_mb)


class SizeCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "cache" / "sizes.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_values_survive_a_restart(self):
        SizeCache(self.path).put("k", {"a": 1})
        self.assertEqual(SizeCache(self.path).get("k", 100), {"a": 1})

    def test_expiry(self):
        cache = SizeCache(self.path)
        cache.put("k", 1)
        self.assertEqual(cache.get("k", 100), 1)
        self.assertIsNone(cache.get("k", -1))
        with mock.patch("core.size_cache.time.time", return_value=time.time() + 1000):
            self.assertIsNone(cache.get("k", 100))

    def test_corrupt_file_is_ignored(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{broken", encoding="utf-8")
        cache = SizeCache(self.path)
        self.assertIsNone(cache.get("k", 100))
        cache.put("k", 2)
        self.assertEqual(SizeCache(self.path).get("k", 100), 2)

    def test_remove_prefix_and_clear(self):
        cache = SizeCache(self.path)
        cache.put("pm|apt|a|1", 1)
        cache.put("gh|o/r|latest", 2)
        cache.remove_prefix("pm|")
        self.assertIsNone(cache.get("pm|apt|a|1", 100))
        self.assertEqual(cache.get("gh|o/r|latest", 100), 2)
        cache.clear()
        self.assertIsNone(cache.get("gh|o/r|latest", 100))
        self.assertFalse(self.path.exists())

    def test_unwritable_location_does_not_raise(self):
        blocker = Path(self.tmp.name) / "file"
        blocker.write_text("x", encoding="utf-8")
        cache = SizeCache(blocker / "sub" / "sizes.json")
        cache.put("k", 1)
        self.assertEqual(cache.get("k", 100), 1)


class ExplodingGithub:
    def lookup(self, source, system):
        raise AssertionError("GitHub must not be read")


class RecordingGithub:
    def __init__(self):
        self.calls = []

    def lookup(self, source, system):
        self.calls.append(source)
        return SizeInfo(3.0, None, note="file.deb")


class CountingManager:
    name = "apt"

    def __init__(self, info):
        self.info = info
        self.calls = []

    def size_info(self, package, recommends=True):
        self.calls.append((package, recommends))
        return self.info


class SizeServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "sizes.json"

    def tearDown(self):
        self.tmp.cleanup()

    def service(self, manager=None, github=None):
        return SizeService(manager, DEBIAN, SizeCache(self.path), github or ExplodingGithub())

    def test_catalog_values_are_used_without_reading_anything(self):
        info = self.service().get(Source("github", "From GitHub", ["x"], "", 300.0, 120.0))
        self.assertEqual((info.download_mb, info.space_mb), (120.0, 300.0))

    def test_github_sources_are_read_through_the_reader(self):
        github = RecordingGithub()
        info = self.service(github=github).get(Source("github", "From GitHub", ["x"]))
        self.assertEqual((info.download_mb, info.note), (3.0, "file.deb"))
        self.assertEqual(len(github.calls), 1)

    def test_package_manager_results_are_stored_and_reused(self):
        manager = CountingManager(SizeInfo(20.9, 90.0))
        source = Source("apt", "From APT", ["x"], "vlc")
        first = self.service(manager).get(source)
        second = self.service(CountingManager(SizeInfo(1.0, 1.0))).get(source)
        self.assertEqual((first.download_mb, first.space_mb), (20.9, 90.0))
        self.assertEqual((second.download_mb, second.space_mb), (20.9, 90.0))
        self.assertEqual(manager.calls, [("vlc", True)])

    def test_recommends_choice_is_a_separate_entry(self):
        manager = CountingManager(SizeInfo(1.0, 2.0))
        service = self.service(manager)
        source = Source("apt", "From APT", ["x"], "vlc")
        service.get(source, True)
        service.get(source, False)
        service.get(source, False)
        self.assertEqual(manager.calls, [("vlc", True), ("vlc", False)])

    def test_installed_and_unreadable_results_are_not_stored(self):
        for info in (SizeInfo(already_installed=True), SizeInfo()):
            manager = CountingManager(info)
            service = self.service(manager)
            source = Source("apt", "From APT", ["x"], "vlc")
            service.get(source)
            service.get(source)
            self.assertEqual(len(manager.calls), 2)

    def test_forget_installed_and_clear(self):
        manager = CountingManager(SizeInfo(1.0, 2.0))
        service = self.service(manager)
        source = Source("apt", "From APT", ["x"], "vlc")
        service.get(source)
        service.cache.put("gh|o/r|latest", {"a": 1})
        service.forget_installed()
        service.get(source)
        self.assertEqual(len(manager.calls), 2)
        self.assertEqual(service.cache.get("gh|o/r|latest", 100), {"a": 1})
        service.clear()
        self.assertIsNone(service.cache.get("gh|o/r|latest", 100))

    def test_no_package_or_manager_is_unknown(self):
        info = self.service(CountingManager(SizeInfo(1.0, 1.0))).get(Source("apt", "From APT", ["x"], ""))
        self.assertEqual((info.download_mb, info.space_mb), (None, None))
        info = self.service(None).get(Source("apt", "From APT", ["x"], "vlc"))
        self.assertEqual((info.download_mb, info.space_mb), (None, None))


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.assets = Path(self.tmp.name) / "images"
        (self.assets / "sub").mkdir(parents=True)
        (self.assets / "a.png").write_bytes(b"x")
        (self.assets / "sub" / "b.SVG").write_bytes(b"x")
        (self.assets / "notes.txt").write_bytes(b"x")
        (Path(self.tmp.name) / "secret.png").write_bytes(b"x")

    def tearDown(self):
        self.tmp.cleanup()

    def test_existing_images(self):
        self.assertEqual(resolve_image(self.assets, "a.png"), (self.assets / "a.png").resolve())
        self.assertIsNotNone(resolve_image(self.assets, "sub/b.SVG"))

    def test_missing_or_empty_means_nothing_is_shown(self):
        for value in (None, "", "   ", "missing.png", 5, [], "sub"):
            self.assertIsNone(resolve_image(self.assets, value))

    def test_unsafe_or_unsupported_names(self):
        for value in ("../secret.png", "/etc/passwd", str(Path(self.tmp.name) / "secret.png"), "notes.txt", "sub/../../secret.png"):
            self.assertIsNone(resolve_image(self.assets, value))

    def test_missing_folder(self):
        self.assertIsNone(resolve_image(Path(self.tmp.name) / "nope", "a.png"))


class LicenseTests(unittest.TestCase):
    def records(self):
        from core.models import AppRecord

        items = [
            make("a", "x", license="MIT"),
            make("b", "x", license="gpl-3.0-only"),
            make("c", "x", license=""),
            make("d", "x", license="MIT"),
        ]
        return [AppRecord(data, "x.jsonl", number) for number, data in enumerate(items, 1)]

    def test_collect(self):
        self.assertEqual(collect_licenses(self.records()), ["GPL", "MIT", UNKNOWN_LICENSE])

    def test_filter(self):
        records = self.records()
        self.assertEqual(len(filter_license(records, set())), 4)
        self.assertEqual([r.id for r in filter_license(records, {"MIT"})], ["a", "d"])
        self.assertEqual([r.id for r in filter_license(records, {"MIT", UNKNOWN_LICENSE})], ["a", "c", "d"])
        self.assertEqual(filter_license(records, {"Apache-2.0"}), [])

    def test_filter_ignores_license_version_and_keeps_families(self):
        records = self.records()
        records.append(
            AppRecord(make("e", "x", license="GPL-2.0-or-later / MIT"), "x.jsonl", 5)
        )
        self.assertEqual([r.id for r in filter_license(records, {"GPL"})], ["b", "e"])
        self.assertEqual([r.id for r in filter_license(records, {"MIT"})], ["a", "d", "e"])


class RecommendsTests(unittest.TestCase):
    def test_with_recommends_changes_nothing(self):
        commands = ["sudo apt install -y x", "sudo dnf install -y y"]
        self.assertEqual(apply_recommends(commands, "apt", True), commands)

    def test_custom_packages_disable_automatic_recommends_and_append_checked_items(self):
        commands = ["sudo apt install -y codium", "echo done"]
        self.assertEqual(
            apply_custom_packages(commands, "apt", ["spellcheck", "media-player"]),
            ["sudo apt install --no-install-recommends -y codium spellcheck media-player", "echo done"],
        )

    @mock.patch("core.dependencies.run_text")
    def test_apt_dependency_query_groups_relationships(self, run_text):
        run_text.return_value = """codium
  Depends: libc6
  PreDepends: libgcc-s1
  Recommends: libx
  Suggests: spellcheck
"""
        self.assertEqual(
            query("apt", "codium"),
            {"dependencies": ["libc6", "libgcc-s1"], "recommends": ["libx"], "suggests": ["spellcheck"]},
        )

    def test_apt(self):
        self.assertEqual(
            apply_recommends(["sudo apt update&&sudo apt install -y codium"], "apt", False),
            ["sudo apt update&&sudo apt install --no-install-recommends -y codium"],
        )
        self.assertEqual(apply_recommends(["apt-get -y install ./x.deb"], "apt", False), ["apt-get -y install --no-install-recommends ./x.deb"])

    def test_apt_flag_already_present(self):
        command = "apt install --install-recommends y"
        self.assertEqual(apply_recommends([command], "apt", False), [command])
        command = "apt install --no-install-recommends y"
        self.assertEqual(apply_recommends([command], "apt", False), [command])

    def test_dnf(self):
        self.assertEqual(
            apply_recommends(["sudo dnf install -y x"], "dnf", False),
            ["sudo dnf install --setopt=install_weak_deps=False -y x"],
        )
        command = "dnf install --setopt=install_weak_deps=False x"
        self.assertEqual(apply_recommends([command], "dnf", False), [command])

    def test_pacman_and_unrelated_commands_are_untouched(self):
        self.assertEqual(apply_recommends(["sudo pacman -S --noconfirm x"], "pacman", False), ["sudo pacman -S --noconfirm x"])
        self.assertEqual(apply_recommends(["wget https://github.com/o/r/releases/download/v1/x.deb"], "apt", False), ["wget https://github.com/o/r/releases/download/v1/x.deb"])

    def test_apt_simulation_flag(self):
        calls = []

        def run(args, timeout=90):
            calls.append(args)
            return ""

        with mock.patch.object(apt, "_load_python_apt", return_value=None), mock.patch.object(apt, "run_text", run):
            apt.Apt().size_info("vlc", False)
        self.assertEqual(calls[0], ["apt-get", "-s", "install", "--no-install-recommends", "vlc"])

    def test_dnf_flag(self):
        calls = []

        def run(args, timeout=90):
            calls.append(args)
            return ""

        with mock.patch.object(dnf, "run_text", run):
            dnf.Dnf().size_info("vlc", False)
            dnf.Dnf().size_info("vlc", True)
        self.assertIn("--setopt=install_weak_deps=False", calls[0])
        self.assertNotIn("--setopt=install_weak_deps=False", calls[1])


class FakeItem:
    def __init__(self, installed=False, upgradable=False, marks=True):
        self.is_installed = installed
        self.is_upgradable = upgradable
        self.marked_install = False
        self.marked_upgrade = False
        self._marks = marks

    def mark_install(self):
        self.marked_install = self._marks


def fake_python_apt(items, download=20_900_000, space=90_000_000, fail=False):
    settings = {}

    class Config:
        @staticmethod
        def set(key, value):
            settings[key] = value

    class AptPkg:
        config = Config()

        @staticmethod
        def init_config():
            return None

    class Cache(dict):
        required_download = download
        required_space = space

    class AptModule:
        @staticmethod
        def Cache():
            if fail:
                raise RuntimeError("cache failed")
            return Cache(items)

    return (AptModule, AptPkg), settings


class PythonAptTests(unittest.TestCase):
    def run_with(self, items, recommends=True, **kwargs):
        modules, settings = fake_python_apt(items, **kwargs)
        with mock.patch.object(apt, "_load_python_apt", return_value=modules):
            info = apt.Apt().size_info("vlc", recommends)
        return info, settings

    def test_sizes_of_the_whole_install(self):
        info, settings = self.run_with({"vlc": FakeItem()})
        self.assertEqual((info.download_mb, info.space_mb, info.already_installed), (20.9, 90.0, False))
        self.assertEqual(settings["APT::Install-Recommends"], "1")

    def test_without_recommends(self):
        _, settings = self.run_with({"vlc": FakeItem()}, recommends=False)
        self.assertEqual(settings["APT::Install-Recommends"], "0")

    def test_unknown_package(self):
        info, _ = self.run_with({})
        self.assertEqual((info.download_mb, info.space_mb, info.already_installed), (None, None, False))

    def test_already_installed(self):
        info, _ = self.run_with({"vlc": FakeItem(installed=True)})
        self.assertTrue(info.already_installed)
        info, _ = self.run_with({"vlc": FakeItem(installed=True, upgradable=True)})
        self.assertFalse(info.already_installed)

    def test_nothing_marked(self):
        info, _ = self.run_with({"vlc": FakeItem(marks=False)})
        self.assertEqual((info.download_mb, info.space_mb), (None, None))

    def test_freed_space_is_not_negative(self):
        info, _ = self.run_with({"vlc": FakeItem()}, space=-5000)
        self.assertEqual(info.space_mb, 0.0)

    def test_failure_falls_back_to_the_simulation(self):
        modules, _ = fake_python_apt({"vlc": FakeItem()}, fail=True)
        simulation = "Inst a (1 x [all])\nInst b (1 x [all])\n"
        show = "Package: a\nInstalled-Size: 1000\nSize: 500000\n\nPackage: b\nInstalled-Size: 24\nSize: 100000\n"

        def run(args, timeout=90):
            return simulation if args[0] == "apt-get" else show

        with mock.patch.object(apt, "_load_python_apt", return_value=modules), mock.patch.object(apt, "run_text", run):
            info = apt.Apt().size_info("vlc")
        self.assertAlmostEqual(info.download_mb, 0.6)
        self.assertAlmostEqual(info.space_mb, 1024 * 1024 / 1_000_000)


if __name__ == "__main__":
    unittest.main()
