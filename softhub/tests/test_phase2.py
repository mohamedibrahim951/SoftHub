import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.data_loader import load_all, read_lines
from core.data_validator import validate_record
from core.size_parser import format_mb, parse_mb


def make(app_id, category, **extra):
    data = {
        "schema_version": 1,
        "id": app_id,
        "name": app_id.title(),
        "category": category,
        "subcategory": "",
        "description": "",
        "weight": "low",
        "license": "MIT",
        "install_sources": {"apt": {"package": app_id, "commands": [f"sudo apt install -y {app_id}"]}},
        "details": {},
        "alt_versions": [],
    }
    data.update(extra)
    return data


def write(directory, name, items):
    lines = [item if isinstance(item, str) else json.dumps(item) for item in items]
    (Path(directory) / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class LoaderTests(Base):
    def test_corrupt_records_do_not_break_loading(self):
        missing_weight = make("c", "programming")
        del missing_weight["weight"]
        write(
            self.dir,
            "programming.jsonl",
            [
                make("a", "programming"),
                "{not json",
                missing_weight,
                make("d", "graphics"),
                make("a", "programming"),
                make("b", "programming", subcategory="web_development"),
            ],
        )
        result = load_all(self.dir)
        self.assertEqual({r.id for r in result.records}, {"a", "b"})
        self.assertEqual(len(result.errors), 4)

    def test_new_empty_file_is_a_category(self):
        write(self.dir, "newcat.jsonl", [])
        result = load_all(self.dir)
        self.assertEqual(result.categories, ["newcat"])
        self.assertEqual(result.records, [])

    def test_subcategories_and_unassigned(self):
        write(
            self.dir,
            "programming.jsonl",
            [
                make("a", "programming", subcategory="web_development"),
                make("b", "programming", subcategory="game_development"),
                make("c", "programming"),
            ],
        )
        result = load_all(self.dir)
        self.assertEqual(result.subcategories("programming"), ["game_development", "web_development"])
        self.assertEqual([r.id for r in result.apps_without_subcategory("programming")], ["c"])
        self.assertEqual([r.id for r in result.apps_in_subcategory("programming", "web_development")], ["a"])

    def test_package_overlap_is_warning_only(self):
        write(self.dir, "x.jsonl", [make("a", "x", install_sources={"apt": {"package": "same", "commands": ["c"]}}),
                                    make("b", "x", install_sources={"apt": {"package": "same", "commands": ["c"]}})])
        result = load_all(self.dir)
        self.assertEqual(len(result.records), 2)
        self.assertEqual(len(result.warnings), 1)

    def test_hidden_and_nested_files_are_not_scanned(self):
        write(self.dir, "x.jsonl", [make("a", "x")])
        nested = self.dir / ".backups"
        nested.mkdir()
        write(nested, "old.jsonl", [make("b", "old")])
        (self.dir / "note.txt").write_text("x", encoding="utf-8")
        result = load_all(self.dir)
        self.assertEqual(result.categories, ["x"])
        self.assertEqual([r.id for r in result.records], ["a"])


class ValidatorTests(unittest.TestCase):
    def test_no_usable_source_is_browse_only(self):
        errors, warnings = validate_record(make("a", "x", install_sources={}), "x")
        self.assertEqual(errors, [])
        self.assertTrue(any("visible but unavailable" in warning for warning in warnings))

    def test_github_only_is_valid(self):
        sources = {"github": {"repository": "a/b", "apt": {"commands": ["x"]}, "dnf": {"commands": []}}}
        errors, _ = validate_record(make("a", "x", install_sources=sources), "x")
        self.assertEqual(errors, [])

    def test_bad_size_mb_is_invalid(self):
        sources = {"github": {"apt": {"commands": ["x"], "size_mb": "huge"}}}
        errors, _ = validate_record(make("a", "x", install_sources=sources), "x")
        self.assertTrue(errors)

    def test_duplicate_alt_version_is_invalid(self):
        alternatives = [{"version": "3.6"}, {"version": "3.6"}]
        errors, _ = validate_record(make("a", "x", alt_versions=alternatives), "x")
        self.assertTrue(errors)

    def test_alt_versions_with_same_base_are_not_duplicates(self):
        alternatives = [{"version": "3.6"}, {"version": "5.1"}]
        errors, _ = validate_record(make("a", "x", alt_versions=alternatives), "x")
        self.assertEqual(errors, [])

    def test_invalid_weight(self):
        errors, _ = validate_record(make("a", "x", weight="huge"), "x")
        self.assertTrue(errors)


class SizeTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_mb("450 MB"), 450.0)
        self.assertEqual(parse_mb("1 GB"), 1000.0)
        self.assertAlmostEqual(parse_mb("2048 KiB"), 2.097152)
        self.assertAlmostEqual(parse_mb("5244 kB"), 5.244)
        self.assertAlmostEqual(parse_mb("1 MiB"), 1.048576)
        self.assertEqual(parse_mb(12), 12.0)
        self.assertIsNone(parse_mb(""))
        self.assertIsNone(parse_mb("abc"))
        self.assertIsNone(parse_mb(None))
        self.assertIsNone(parse_mb(-1))

    def test_format(self):
        self.assertEqual(format_mb(None), "Unknown")
        self.assertEqual(format_mb(1234.4), "1,234 MB")
        self.assertEqual(format_mb(2.34), "2.3 MB")


if __name__ == "__main__":
    unittest.main()
