import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from core import data_validator
from core.data_loader import load_all
from core.package_export import render_markdown, render_text, record_values, save_export
from core.source_details import collect_source_details
from core.program_preferences import remove_legacy_section_launchers
from shortcuts.manager import detect_backend, display_accelerator, normalize_accelerator


class SourceDetailTests(unittest.TestCase):
    def test_all_sources_are_shown_and_current_distro_is_highlighted(self):
        sources = {
            "apt": {"package": "demo", "commands": ["sudo apt install demo"]},
            "dnf": {"package": "demo", "commands": ["sudo dnf install demo"]},
            "github": {
                "repository": "owner/demo",
                "download_url": "https://example.test/demo.tar.gz",
                "apt": {"commands": ["curl -L example.test/demo.deb -o demo.deb"]},
            },
            "deb": {"download_url": "https://example.test/demo.deb", "commands": ["sudo dpkg -i demo.deb"]},
            "flatpak": {"package": "org.example.Demo", "commands": ["flatpak install flathub org.example.Demo"]},
            "rpm": {"fedora": {"commands": ["sudo dnf install demo.rpm"]}},
        }
        details = collect_source_details(sources, "apt", "debian")
        labels = [item.label for item in details]
        self.assertIn("Debian: APT package", labels)
        self.assertIn("Fedora: DNF package", labels)
        self.assertIn("Debian: GitHub release commands", labels)
        self.assertIn("Debian: DEB package", labels)
        self.assertIn("Flatpak", labels)
        self.assertIn("Fedora: RPM package", labels)
        self.assertTrue(next(item for item in details if item.label == "Debian: APT package").highlighted)
        self.assertFalse(next(item for item in details if item.label == "Fedora: DNF package").highlighted)

    def test_main_catalog_has_all_categories_and_records(self):
        data_dir = Path(__file__).resolve().parents[1] / "data"
        result = load_all(data_dir)
        self.assertEqual(len(result.categories), 17)
        self.assertEqual(len(result.records), 341)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.warnings, [])

    def test_root_level_github_commands_are_shown_and_exported(self):
        sources = {
            "github": {
                "repository": "owner/demo",
                "package": "demo-bin",
                "commands": ["curl -L https://example.test/demo -o demo"],
            }
        }
        details = collect_source_details(sources, "apt", "debian")
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0].label, "GitHub release")
        self.assertEqual(details[0].commands, ["curl -L https://example.test/demo -o demo"])
        self.assertEqual(details[0].repository, "owner/demo")

        record = {"id": "demo", "name": "Demo", "install_sources": sources}
        values = record_values(SimpleNamespace(data=record), {"package_names", "download_code"}, "apt")
        self.assertIn("demo-bin", values["package_names"])
        self.assertEqual(values["sources"][0]["commands"], details[0].commands)

    def test_root_level_github_commands_are_valid_but_not_used_as_install_backend(self):
        errors = []
        warnings = []
        usable = data_validator.validate_install_sources(
            {"github": {
                "repository": "owner/demo",
                "package": "demo-bin",
                "commands": ["curl -L https://example.test/demo -o demo"],
            }},
            errors,
            warnings,
        )
        self.assertFalse(usable)
        self.assertEqual(errors, [])

    def test_display_only_sources_are_valid_but_not_installable(self):
        errors = []
        warnings = []
        usable = data_validator.validate_install_sources(
            {"deb": {"download_url": "https://example.test/demo.deb", "commands": ["sudo dpkg -i demo.deb"]}},
            errors,
            warnings,
        )
        self.assertFalse(usable)
        self.assertEqual(errors, [])
        self.assertFalse(any("recognized source type" in warning for warning in warnings))


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "schema_version": 1,
            "id": "demo_app",
            "name": "Demo App",
            "category": "utilities",
            "description": "A test application",
            "install_sources": {
                "apt": {"package": "demo", "commands": ["sudo apt install demo"], "download_mb": 12},
                "github": {
                    "repository": "owner/demo",
                    "download_url": "https://example.test/demo.tar.gz",
                    "apt": {"commands": ["curl -L example.test/demo.deb -o demo.deb"], "package": "demo-git"},
                },
                "flatpak": {"package": "org.example.Demo", "commands": ["flatpak install flathub org.example.Demo"]},
                "deb": "https://example.test/demo.deb",
            },
            "details": {"dependencies": ["libexample1"]},
        }

    def test_record_values_collects_package_names_and_every_source_code(self):
        values = record_values(SimpleNamespace(data=self.record), {"schema", "name", "package_names", "download_code"}, "apt")
        self.assertEqual(values["schema"], 1)
        self.assertIn("demo", values["package_names"])
        self.assertIn("demo-git", values["package_names"])
        rendered = "\n".join(" ".join(item["commands"]) for item in values["sources"])
        self.assertIn("sudo apt install demo", rendered)
        self.assertIn("flatpak install flathub", rendered)
        self.assertIn("curl -L", rendered)

    def test_markdown_and_text_exports_use_selected_fields(self):
        fields = ["schema", "name", "package_names", "download_code"]
        markdown = render_markdown([self.record], fields, "Demo export", manager="apt")
        plain = render_text([self.record], fields, "Demo export", manager="apt")
        self.assertIn("# Demo export", markdown)
        self.assertIn("Schema version", markdown)
        self.assertIn("```bash", markdown)
        self.assertIn("### **Debian**: DEB package", markdown)
        self.assertIn("**Download URL:** https://example.test/demo.deb", markdown)
        self.assertIn("Demo export", plain)
        self.assertIn("Package names", plain)
        self.assertIn("flatpak install", plain)

    def test_markdown_current_distro_is_bold_and_sections_are_not_duplicated(self):
        markdown = render_markdown(
            [self.record], ["name", "dependencies", "download_code"], "Demo export", manager="apt"
        )
        self.assertIn("### **Debian**: APT package", markdown)
        self.assertEqual(markdown.count("**Dependencies:**"), 1)

    def test_export_never_queries_the_live_package_manager(self):
        class MustNotBeUsed:
            def get(self, *_args, **_kwargs):
                raise AssertionError("export called the live size service")

        values = record_values(
            SimpleNamespace(data=self.record),
            {"dependencies", "download_sizes", "installed_sizes"},
            manager="apt",
            size_service=MustNotBeUsed(),
        )
        self.assertEqual(values["dependencies"], ["libexample1"])
        self.assertIn("download_sizes", values)

    def test_save_export_writes_expected_extension_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "selected.md"
            saved = save_export([self.record], ["name", "package_names"], "md", path)
            self.assertEqual(saved, path)
            self.assertIn("Demo App", path.read_text(encoding="utf-8"))

    def test_category_export_creates_user_selected_nested_location(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chosen-folder" / "utilities-export.md"
            saved = save_export([self.record], ["name", "category", "download_code"], "md", path, "Utilities")
            self.assertEqual(saved, path)
            content = path.read_text(encoding="utf-8")
            self.assertIn("# Utilities", content)
            self.assertIn("Demo App", content)

    def test_export_uses_short_temporary_name_for_long_user_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ("category-" + "x" * 220 + ".md")
            saved = save_export([self.record], ["name"], "md", path)
            self.assertTrue(saved.is_file())


class ShortcutTests(unittest.TestCase):
    def test_accelerators_are_normalized_to_lowercase(self):
        value = normalize_accelerator("Ctrl+Alt+F")
        self.assertEqual(value, "<Control><Alt>f")
        self.assertEqual(display_accelerator(value), "Ctrl+Alt+f")

    def test_invalid_accelerator_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_accelerator("F")

    def test_backend_detection_uses_desktop_environment(self):
        env = {"XDG_CURRENT_DESKTOP": "XFCE"}
        backend = detect_backend(env, which=lambda name: name == "xfconf-query")
        self.assertEqual(backend, "xfce")



class LegacySectionLauncherCleanupTests(unittest.TestCase):
    def test_only_soft_hub_generated_category_launchers_are_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            applications = Path(directory) / "applications"
            applications.mkdir()
            legacy = applications / "softhub-section-favorites-deadbeef.desktop"
            legacy.write_text(
                "[Desktop Entry]\nComment=Open this SoftHub application group\nX-SoftHub-Category=favorites\n",
                encoding="utf-8",
            )
            unrelated = applications / "my-favorites.desktop"
            unrelated.write_text("[Desktop Entry]\nName=Favorites\n", encoding="utf-8")
            removed = remove_legacy_section_launchers(directory)
            self.assertEqual(removed, [legacy])
            self.assertFalse(legacy.exists())
            self.assertTrue(unrelated.exists())


if __name__ == "__main__":
    unittest.main()
