import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import issues_core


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


class Workspace:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def write(self, name, records, raw_lines=()):
        lines = [json.dumps(item) for item in records] + list(raw_lines)
        (self.root / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def close(self):
        self.tmp.cleanup()

    def messages(self):
        return [item.message for item in issues_core.scan(self.root).issues]


class DiagnoseTests(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace()
        self.addCleanup(self.ws.close)

    def only(self):
        result, diagnoses = issues_core.analyze(self.ws.root)
        self.assertEqual(len(diagnoses), len(result.issues))
        return diagnoses

    def test_clean_data_has_no_issues(self):
        self.ws.write("games.jsonl", [make("a", "games")])
        self.assertEqual(self.only(), [])

    def test_issues_match_softhub_loader(self):
        self.ws.write("games.jsonl", [make("a", "games", weight="x")])
        result, diagnoses = issues_core.analyze(self.ws.root)
        self.assertEqual([str(item.issue) for item in diagnoses], [str(item) for item in issues_core.scan(self.ws.root).issues])

    def test_empty_commands_with_package_is_auto(self):
        record = make("a", "games", install_sources={"apt": {"package": "a", "commands": []}})
        self.ws.write("games.jsonl", [record])
        found = self.only()[0]
        self.assertIsNotNone(found.new_line)
        fixed = json.loads(found.new_line)
        self.assertEqual(fixed["install_sources"]["apt"]["commands"], ["sudo apt update && sudo apt install -y a"])

    def test_command_key_is_renamed(self):
        record = make("a", "games", install_sources={"apt": {"package": "a", "command": "sudo apt install a"}})
        self.ws.write("games.jsonl", [record])
        found = self.only()[0]
        fixed = json.loads(found.new_line)
        self.assertEqual(fixed["install_sources"]["apt"]["commands"], ["sudo apt install a"])
        self.assertNotIn("command", fixed["install_sources"]["apt"])

    def test_uppercase_source_key_is_renamed(self):
        record = make("a", "games", install_sources={"APT": {"package": "a", "commands": ["sudo apt install a"]}})
        self.ws.write("games.jsonl", [record])
        for found in self.only():
            self.assertIsNotNone(found.new_line)

    def test_source_given_as_plain_text_is_rebuilt(self):
        self.ws.write("games.jsonl", [make("a", "games", install_sources={"apt": "flare-game"})])
        found = self.only()[0]
        fixed = json.loads(found.new_line)
        self.assertEqual(fixed["install_sources"]["apt"]["package"], "flare-game")

    def test_github_without_manager_entry_is_manual_and_explained(self):
        record = make("a", "games", install_sources={"github": {"repository": "o/r", "commands": ["echo"]}})
        self.ws.write("games.jsonl", [record])
        found = self.only()[0]
        self.assertIsNone(found.new_line)
        self.assertEqual(found.kind, "manual")
        self.assertIn("GitHub APT, GitHub DNF or GitHub Pacman install commands", found.cause)
        self.assertIn("directly under GitHub", found.cause)

    def test_github_empty_commands_does_not_mention_package(self):
        record = make("a", "games", install_sources={"github": {"repository": "o/r", "apt": {"commands": []}}})
        self.ws.write("games.jsonl", [record])
        found = self.only()[0]
        self.assertIn("GitHub APT install commands are empty", found.cause)
        self.assertNotIn("package name", found.cause)

    def test_empty_install_sources_is_manual(self):
        self.ws.write("games.jsonl", [make("a", "games", install_sources={})])
        found = self.only()[0]
        self.assertIsNone(found.new_line)
        self.assertIn("No install source is filled in", found.cause)

    def test_unsupported_source_key_is_pointed_out(self):
        record = make("a", "games", install_sources={"flatpak": {"commands": ["flatpak install x"]}})
        self.ws.write("games.jsonl", [record])
        for found in self.only():
            self.assertIsNone(found.new_line)
            self.assertIn("flatpak", found.cause)

    def test_reference_record_is_named_when_a_github_layout_exists(self):
        good = make("good", "games", install_sources={"github": {"repository": "o/r", "apt": {"commands": ["x"]}}})
        bad = make("bad", "games", install_sources={"github": {"repository": "o/r"}})
        self.ws.write("games.jsonl", [good, bad])
        found = self.only()[0]
        self.assertIn("\"good\"", found.fix)

    def test_category_id_weight_interface_fixed_together(self):
        record = make("Bad Id!", "other", weight="Very Heavy", interface="")
        self.ws.write("games.jsonl", [record])
        diagnoses = self.only()
        self.assertTrue(all(item.new_line is not None for item in diagnoses))
        fixed = json.loads(diagnoses[0].new_line)
        self.assertEqual((fixed["id"], fixed["category"], fixed["weight"]), ("bad_id", "games", "very_heavy"))
        self.assertNotIn("interface", fixed)

    def test_id_collision_is_not_auto_fixed(self):
        self.ws.write("games.jsonl", [make("bad_id", "games"), make("Bad Id", "games", install_sources={"apt": {"package": "zz", "commands": ["x"]}})])
        found = [item for item in self.only() if item.issue.message.startswith("id must match")][0]
        self.assertIsNone(found.new_line)
        self.assertIn("already used", found.fix)

    def test_missing_schema_version_and_category_added_in_order(self):
        record = make("a", "games")
        del record["schema_version"]
        del record["category"]
        self.ws.write("games.jsonl", [record])
        diagnoses = self.only()
        fixed = json.loads(diagnoses[0].new_line)
        self.assertEqual(list(fixed)[:4], ["schema_version", "id", "name", "category"])

    def test_hyphenated_subcategory_is_fixed(self):
        self.ws.write("games.jsonl", [make("a", "games", subcategory="build-tools")])
        fixed = json.loads(self.only()[0].new_line)
        self.assertEqual(fixed["subcategory"], "build_tools")

    def test_weight_that_cannot_be_guessed_is_manual(self):
        self.ws.write("games.jsonl", [make("a", "games", weight="medium")])
        found = self.only()[0]
        self.assertIsNone(found.new_line)
        self.assertIn("one of", found.fix)

    def test_empty_license_is_manual_warning(self):
        self.ws.write("games.jsonl", [make("a", "games", license="")])
        found = self.only()[0]
        self.assertEqual(found.issue.level, "warning")
        self.assertIsNone(found.new_line)

    def test_trailing_comma_json_is_repaired(self):
        line = json.dumps(make("a", "games"))[:-1] + ",}"
        self.ws.write("games.jsonl", [], [line])
        found = self.only()[0]
        self.assertIsNotNone(found.new_line)
        self.assertEqual(json.loads(found.new_line)["id"], "a")

    def test_comma_inside_text_is_not_touched(self):
        line = json.dumps(make("a", "games", description="x,}"))[:-1] + ",}"
        self.ws.write("games.jsonl", [], [line])
        fixed = json.loads(self.only()[0].new_line)
        self.assertEqual(fixed["description"], "x,}")

    def test_unrepairable_json_points_at_the_column(self):
        self.ws.write("games.jsonl", [], ['{"id": "a", "name": "Broken "quote" here"}'])
        found = self.only()[0]
        self.assertIsNone(found.new_line)
        self.assertIn("column", found.cause)
        self.assertIn("^", found.cause)

    def test_bom_is_repaired(self):
        line = "\ufeff" + json.dumps(make("a", "games"))
        (self.ws.root / "games.jsonl").write_text(line + "\n", encoding="utf-8")
        found = self.only()[0]
        self.assertIsNotNone(found.new_line)

    def test_same_package_in_two_records_is_a_decision_with_both_removable(self):
        self.ws.write("a_first.jsonl", [make("x", "a_first", install_sources={"apt": {"package": "pkg", "commands": ["c"]}})])
        self.ws.write("b_second.jsonl", [make("foss_x", "b_second", install_sources={"apt": {"package": "pkg", "commands": ["c"]}})])
        found = self.only()[0]
        self.assertEqual(found.kind, "decision")
        self.assertEqual([(item.file, item.record_id, item.removable) for item in found.related], [("a_first.jsonl", "x", True), ("b_second.jsonl", "foss_x", True)])

    def test_duplicate_id_is_a_decision(self):
        self.ws.write("games.jsonl", [make("a", "games"), make("a", "games")])
        found = self.only()[0]
        self.assertEqual(found.kind, "decision")
        self.assertEqual(len(found.related), 2)


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace()
        self.addCleanup(self.ws.close)

    def test_fix_changes_only_the_broken_lines_and_makes_a_backup(self):
        good = make("good", "games")
        bad = make("bad", "games", install_sources={"apt": {"package": "bad", "commands": []}})
        self.ws.write("games.jsonl", [good, bad, make("also", "games")])
        before = (self.ws.root / "games.jsonl").read_text().split("\n")
        result, diagnoses = issues_core.analyze(self.ws.root)
        report = issues_core.apply_fixes(self.ws.root, diagnoses)
        after = (self.ws.root / "games.jsonl").read_text().split("\n")
        self.assertEqual(before[0], after[0])
        self.assertEqual(before[2], after[2])
        self.assertNotEqual(before[1], after[1])
        self.assertEqual(len(report.backups), 1)
        self.assertEqual(Path(report.backups[0]).read_text().split("\n"), before)
        self.assertEqual(self.ws.messages(), [])

    def test_fix_keeps_crlf_line_endings(self):
        bad = make("bad", "games", subcategory="a-b")
        (self.ws.root / "games.jsonl").write_bytes((json.dumps(bad) + "\r\n" + json.dumps(make("ok", "games")) + "\r\n").encode())
        result, diagnoses = issues_core.analyze(self.ws.root)
        issues_core.apply_fixes(self.ws.root, diagnoses)
        raw = (self.ws.root / "games.jsonl").read_bytes()
        self.assertEqual(raw.count(b"\r\n"), 2)
        self.assertEqual(issues_core.scan(self.ws.root).issues, [])

    def test_only_restricts_to_one_record(self):
        one = make("one", "games", subcategory="a-b")
        two = make("two", "games", subcategory="c-d")
        self.ws.write("games.jsonl", [one, two])
        result, diagnoses = issues_core.analyze(self.ws.root)
        issues_core.apply_fixes(self.ws.root, diagnoses, only={("games.jsonl", 1)})
        remaining = issues_core.scan(self.ws.root).issues
        self.assertEqual([item.line for item in remaining], [2])

    def test_stale_scan_is_refused(self):
        self.ws.write("games.jsonl", [make("one", "games", subcategory="a-b")])
        result, diagnoses = issues_core.analyze(self.ws.root)
        self.ws.write("games.jsonl", [make("one", "games", subcategory="x-y")])
        report = issues_core.apply_fixes(self.ws.root, diagnoses)
        self.assertEqual(report.fixed, [])
        self.assertEqual(len(report.skipped), 1)

    def test_two_backups_in_the_same_second_do_not_overwrite(self):
        self.ws.write("games.jsonl", [make("a", "games")])
        first = issues_core.make_backup(self.ws.root, "games.jsonl")
        second = issues_core.make_backup(self.ws.root, "games.jsonl")
        self.assertNotEqual(first, second)

    def test_remove_record(self):
        self.ws.write("games.jsonl", [make("a", "games"), make("b", "games")])
        ok, message = issues_core.remove_record(self.ws.root, "games.jsonl", 1, "a")
        self.assertTrue(ok)
        lines = [line for line in (self.ws.root / "games.jsonl").read_text().split("\n") if line]
        self.assertEqual([json.loads(line)["id"] for line in lines], ["b"])

    def test_remove_refuses_when_line_changed(self):
        self.ws.write("games.jsonl", [make("a", "games"), make("b", "games")])
        ok, message = issues_core.remove_record(self.ws.root, "games.jsonl", 1, "b")
        self.assertFalse(ok)
        self.assertEqual(len([line for line in (self.ws.root / "games.jsonl").read_text().split("\n") if line]), 2)

    def test_removing_the_duplicate_clears_the_warning(self):
        self.ws.write("a_first.jsonl", [make("x", "a_first")])
        self.ws.write("b_second.jsonl", [make("foss_x", "b_second", install_sources={"apt": {"package": "x", "commands": ["c"]}})])
        result, diagnoses = issues_core.analyze(self.ws.root)
        related = diagnoses[0].related[1]
        issues_core.remove_record(self.ws.root, related.file, related.line, related.record_id)
        self.assertEqual(self.ws.messages(), [])

    def test_fixes_never_introduce_new_softhub_messages(self):
        records = [
            make("a", "games", install_sources={"APT": {"package": "a", "commands": ["x"]}}),
            make("Bad Id", "zz", weight="Mid"),
            make("c", "games", install_sources={"apt": {"package": "c", "command": ["one", "two"]}}),
        ]
        self.ws.write("games.jsonl", records)
        before = set(self.ws.messages())
        result, diagnoses = issues_core.analyze(self.ws.root)
        issues_core.apply_fixes(self.ws.root, diagnoses)
        self.assertTrue(set(self.ws.messages()) <= before)
        self.assertEqual(self.ws.messages(), [])


class WordingTests(unittest.TestCase):
    def test_labels_use_builder_field_names(self):
        record = {"alt_versions": [{"version": "3.6 LTS"}]}
        self.assertEqual(issues_core.label_for("install_sources.apt.commands"), "APT install commands")
        self.assertEqual(issues_core.label_for("install_sources.github.pacman.commands"), "GitHub Pacman install commands")
        self.assertEqual(issues_core.label_for("install_sources.github.repository"), "GitHub repository")
        self.assertEqual(issues_core.label_for("alt_versions[0].install_sources.dnf.package", record), "Version 3.6 LTS: DNF package")
        self.assertEqual(issues_core.label_for("alt_versions[1]", record), "Version 2")
        self.assertEqual(issues_core.label_for("subcategory"), "Subcategory")

    def test_every_diagnosis_has_a_title_and_a_label(self):
        ws = Workspace()
        self.addCleanup(ws.close)
        ws.write("a_first.jsonl", [make("x", "a_first")])
        ws.write(
            "b_second.jsonl",
            [
                make("foss_x", "b_second"),
                make("g", "b_second", install_sources={"github": {"repository": "o/r"}}),
                make("w", "b_second", weight="medium"),
            ],
            ['{"id": "a",}'],
        )
        result, diagnoses = issues_core.analyze(ws.root)
        self.assertTrue(diagnoses)
        for item in diagnoses:
            self.assertTrue(item.title, item.issue)
            self.assertNotIn("install_sources", item.cause)
            self.assertNotIn("install_sources", item.fix)
        titles = {item.issue.message: item.title for item in diagnoses}
        self.assertEqual(titles[issues_core.NO_COMMANDS], "Nothing to install this app with")


class LiveCheckTests(unittest.TestCase):
    def entry(self, **extra):
        data = make("blender", "graphics")
        data.update(extra)
        return data

    def texts(self, findings, level=None):
        return [item.text for item in findings if level is None or item.level == level]

    def test_valid_entry_has_no_findings(self):
        self.assertEqual(issues_core.check_entry(self.entry(), "graphics"), [])

    def test_empty_form_reports_what_is_missing(self):
        entry = make("x", "graphics", name="", license="", install_sources={})
        found = issues_core.check_entry(entry, "graphics")
        self.assertEqual(self.texts(found, "missing"), ["Name", "License", "Install commands (APT, DNF, Pacman or GitHub)"])

    def test_blank_weight_is_missing_not_invalid(self):
        found = issues_core.check_entry(self.entry(weight=""), "graphics")
        self.assertEqual(self.texts(found, "missing"), ["Weight"])
        self.assertEqual(self.texts(found, "problem"), [])

    def test_github_without_commands_is_a_problem_in_plain_words(self):
        entry = self.entry(install_sources={"github": {"repository": "o/r"}})
        found = issues_core.check_entry(entry, "graphics")
        problems = self.texts(found, "problem")
        self.assertEqual(len(problems), 1)
        self.assertIn("GitHub is filled in but has no install commands", problems[0])

    def test_alt_version_without_commands_is_reported(self):
        entry = self.entry(alt_versions=[{"version": "3.6", "install_sources": {"official": {"apt": {"commands": ["x"]}}}}])
        found = issues_core.check_entry(entry, "graphics")
        self.assertIn("Version 3.6 has no install commands, so it cannot be installed.", self.texts(found, "problem"))

    def test_alt_version_with_commands_is_fine(self):
        entry = self.entry(alt_versions=[{"version": "3.6", "install_sources": {"apt": {"package": "", "commands": ["x"]}}}])
        self.assertEqual([item for item in issues_core.check_entry(entry, "graphics") if "Version" in item.text], [])

    def test_empty_main_package_is_a_note_but_alt_versions_are_left_alone(self):
        entry = self.entry(install_sources={"apt": {"package": "", "commands": ["sudo apt install x"]}})
        found = issues_core.check_entry(entry, "graphics")
        self.assertEqual(self.texts(found, "note"), ["APT package is empty, so softhub cannot show the download size."])

    def test_wrong_subcategory_is_reported_plainly(self):
        found = issues_core.check_entry(self.entry(subcategory="3d-creation"), "graphics")
        self.assertIn("The subcategory can only use lowercase letters, numbers and _ (no spaces or dashes).", self.texts(found, "problem"))

    def test_same_package_in_another_app_is_a_note(self):
        catalog = {"gaming": [make("0ad", "gaming", install_sources={"apt": {"package": "blender", "commands": ["x"]}})]}
        found = issues_core.check_entry(self.entry(), "graphics", catalog)
        self.assertEqual(len(self.texts(found, "note")), 1)
        self.assertIn("\"0ad\" (gaming.jsonl)", self.texts(found, "note")[0])

    def test_editing_the_same_app_is_not_a_duplicate(self):
        catalog = {"graphics": [self.entry()]}
        self.assertEqual(issues_core.check_entry(self.entry(), "graphics", catalog, ("graphics", "blender")), [])

    def test_apt_packages_of_lists_main_and_alt_packages_once(self):
        entry = self.entry(alt_versions=[{"version": "a", "install_sources": {"apt": {"package": "blender", "commands": ["x"]}}}, {"version": "b", "install_sources": {"apt": {"package": "blender-data", "commands": ["x"]}}}])
        self.assertEqual(issues_core.apt_packages_of(entry), ["blender", "blender-data"])


class AptLookupTests(unittest.TestCase):
    def setUp(self):
        issues_core.APT_CACHE.clear()
        self.addCleanup(issues_core.APT_CACHE.clear)

    def run_with(self, outputs):
        calls = []

        class Done:
            def __init__(self, stdout):
                self.stdout = stdout
                self.returncode = 0

        def fake(command, **kwargs):
            calls.append(command)
            return Done(outputs[command[1]])

        original_run, original_which = issues_core.subprocess.run, issues_core.shutil.which
        issues_core.subprocess.run = fake
        issues_core.shutil.which = lambda name: "/usr/bin/apt-cache"
        self.addCleanup(setattr, issues_core.subprocess, "run", original_run)
        self.addCleanup(setattr, issues_core.shutil, "which", original_which)
        return calls

    def test_found_package_reports_the_candidate_version(self):
        self.run_with({"policy": "blender:\n  Installed: (none)\n  Candidate: 4.2.3\n"})
        self.assertEqual(issues_core.apt_lookup("blender"), {"state": "found", "version": "4.2.3", "similar": []})

    def test_missing_package_suggests_similar_names(self):
        self.run_with({"policy": "", "search": "blender - 3D suite\nblender-data - data\n"})
        found = issues_core.apt_lookup("blendr")
        self.assertEqual(found["state"], "missing")
        self.assertEqual(found["similar"], ["blender", "blender-data"])

    def test_result_is_cached(self):
        calls = self.run_with({"policy": "x:\n  Candidate: 1\n"})
        issues_core.apt_lookup("x")
        issues_core.apt_lookup("x")
        self.assertEqual(len(calls), 1)

    def test_odd_names_are_never_sent_to_apt(self):
        calls = self.run_with({"policy": ""})
        self.assertIsNone(issues_core.apt_lookup("-o Dir=/tmp"))
        self.assertIsNone(issues_core.apt_lookup(""))
        self.assertEqual(calls, [])

    def test_no_apt_cache_means_unknown(self):
        original = issues_core.shutil.which
        issues_core.shutil.which = lambda name: None
        self.addCleanup(setattr, issues_core.shutil, "which", original)
        self.assertIsNone(issues_core.apt_lookup("blender"))
        self.assertIsNone(issues_core.apt_knows("blender"))


class CliTests(unittest.TestCase):
    def test_wants_cli_flags(self):
        self.assertTrue(issues_core.wants_cli(["--check"]))
        self.assertTrue(issues_core.wants_cli(["--fix", "--data", "x"]))
        self.assertFalse(issues_core.wants_cli(["--data", "x"]))

    def test_check_exit_code_follows_errors(self):
        ws = Workspace()
        self.addCleanup(ws.close)
        ws.write("games.jsonl", [make("a", "games")])
        self.assertEqual(issues_core.run_cli(["--check", "--data", str(ws.root)]), 0)
        ws.write("games.jsonl", [make("a", "games", weight="x")])
        self.assertEqual(issues_core.run_cli(["--check", "--data", str(ws.root)]), 1)


if __name__ == "__main__":
    unittest.main()
