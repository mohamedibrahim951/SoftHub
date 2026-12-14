import argparse
import copy
import difflib
import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import data_loader
from core import data_validator as validator
from core.models import Issue, LoadResult

MANAGERS = validator.PACKAGE_MANAGERS
SOURCE_KEYS = validator.SUPPORTED_SOURCES
BACKUP_DIR = ".backups"
BACKUP_KEEP = 20
FIELD_ORDER = (
    "schema_version",
    "id",
    "name",
    "category",
    "subcategory",
    "description",
    "weight",
    "license",
    "interface",
    "install_sources",
    "details",
    "alt_versions",
)
TEMPLATES = {
    "apt": "sudo apt update && sudo apt install -y {package}",
    "dnf": "sudo dnf install -y {package}",
    "pacman": "sudo pacman -S --noconfirm {package}",
}
PACKAGE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+._-]*$")
OVERLAP = re.compile(r"^same (\w+) identity '(.*)' used by: (.*)$")
FIRST_DEFINED = re.compile(r"^duplicate id, first defined at (.+):(\d+)$")
PATH_PREFIX = re.compile(r"^((?:[A-Za-z_][A-Za-z0-9_]*|\[\d+\])(?:\.[A-Za-z_][A-Za-z0-9_]*|\[\d+\])*)\s+(?:must|is)\b")
PATH_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\[\d+\]")
NO_COMMANDS = "install_sources has no source with commands"
NO_SOURCE_WARNING = "No supported install source has usable commands; the record will be visible but unavailable for installation."
GITHUB_LAYOUT = (
    '"github": {"repository": "owner/repo", '
    '"apt": {"commands": ["<install command for Debian>"]}, '
    '"dnf": {"commands": ["<install command for Fedora>"]}, '
    '"pacman": {"commands": ["<install command for Arch>"]}}'
)


@dataclass
class Related:
    file: str
    line: int
    record_id: str
    summary: str
    removable: bool


@dataclass
class Finding:
    level: str
    text: str
    detail: str = ""


@dataclass
class Diagnosis:
    issue: Issue
    kind: str
    cause: str
    where: str = ""
    current: str = ""
    fix: str = ""
    hint: str = ""
    changes: List[str] = field(default_factory=list)
    related: List[Related] = field(default_factory=list)
    raw: str = ""
    record: Optional[dict] = None
    new_line: Optional[str] = None
    title: str = ""
    where_label: str = ""


@dataclass
class FixReport:
    fixed: List[Tuple[str, int, str, List[str]]] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    backups: List[str] = field(default_factory=list)


@dataclass
class Context:
    stem: str
    taken: Set[str]
    reference: str = ""


def scan(data_dir) -> LoadResult:
    return data_loader.load_all(data_dir)


def lookup(record, path):
    value = record
    for token in PATH_TOKEN.findall(path):
        if token.startswith("["):
            index = int(token[1:-1])
            if not isinstance(value, list) or index >= len(value):
                return None, False
            value = value[index]
        else:
            if not isinstance(value, dict) or token not in value:
                return None, False
            value = value[token]
    return value, True


def short(value, limit=220):
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def usable_commands(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value) and any(item.strip() for item in value)


def to_commands(value):
    if isinstance(value, str):
        return [part.strip() for part in value.replace("\n", ";;").split(";;") if part.strip()]
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return []


def norm_slug(value):
    text = str(value).strip().lower().replace(" ", "_").replace("-", "_")
    return re.sub(r"[^a-z0-9_]", "", text).lstrip("_")


def norm_id(value):
    text = str(value).strip().lower().replace(" ", "_")
    text = re.sub(r"[^a-z0-9_-]", "_", text)
    return re.sub(r"_+", "_", text).strip("_-")


def reorder(record):
    items = list(record.items())
    items.sort(key=lambda pair: FIELD_ORDER.index(pair[0]) if pair[0] in FIELD_ORDER else len(FIELD_ORDER))
    record.clear()
    record.update(items)


def rename_key(container, old, new):
    items = list(container.items())
    container.clear()
    for key, value in items:
        container[new if key == old else key] = value


def source_blocks(record):
    sources = record.get("install_sources")
    if isinstance(sources, dict):
        yield "install_sources", sources, True
    alternatives = record.get("alt_versions")
    if isinstance(alternatives, list):
        for index, alternative in enumerate(alternatives):
            if isinstance(alternative, dict) and isinstance(alternative.get("install_sources"), dict):
                yield f"alt_versions[{index}].install_sources", alternative["install_sources"], False


def entries_of(sources, prefix):
    for manager in MANAGERS:
        if isinstance(sources.get(manager), dict):
            yield f"{prefix}.{manager}", sources[manager], manager, False
    github = sources.get("github")
    if isinstance(github, dict):
        for manager in MANAGERS:
            if isinstance(github.get(manager), dict):
                yield f"{prefix}.github.{manager}", github[manager], manager, True


def fix_schema_version(record, ctx):
    if "schema_version" not in record:
        record["schema_version"] = 1
        reorder(record)
        return ["added schema_version = 1"]
    value = record["schema_version"]
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= validator.SCHEMA_VERSION:
        return []
    if str(value).strip().lower() in ("1", "1.0", "true"):
        record["schema_version"] = 1
        return [f"schema_version {short(value)} changed to 1"]
    return []


def fix_category(record, ctx):
    if record.get("category") == ctx.stem:
        return []
    old = record.get("category")
    present = "category" in record
    record["category"] = ctx.stem
    if not present:
        reorder(record)
        return [f"added category = {ctx.stem}"]
    return [f"category {short(old)} changed to \"{ctx.stem}\" (the file name)"]


def fix_id(record, ctx):
    if "id" not in record:
        source = record.get("name")
        if not isinstance(source, str) or not source.strip():
            return []
    else:
        value = record["id"]
        if not isinstance(value, str) or validator.ID_PATTERN.match(value):
            return []
        source = value
    candidate = norm_id(source)
    if not validator.ID_PATTERN.match(candidate) or candidate in ctx.taken:
        return []
    present = "id" in record
    old = record.get("id")
    record["id"] = candidate
    if not present:
        reorder(record)
        return [f"added id \"{candidate}\" built from the name"]
    return [f"id {short(old)} changed to \"{candidate}\""]


def fix_subcategory(record, ctx):
    value = record.get("subcategory")
    if value in (None, "") or not isinstance(value, str) or validator.SLUG_PATTERN.match(value):
        return []
    candidate = norm_slug(value)
    if not candidate or not validator.SLUG_PATTERN.match(candidate):
        return []
    record["subcategory"] = candidate
    return [f"subcategory {short(value)} changed to \"{candidate}\""]


def fix_weight(record, ctx):
    value = record.get("weight")
    if not isinstance(value, str) or value in validator.WEIGHTS:
        return []
    candidate = value.strip().lower().replace(" ", "_").replace("-", "_")
    if candidate not in validator.WEIGHTS:
        return []
    record["weight"] = candidate
    return [f"weight {short(value)} changed to \"{candidate}\""]


def fix_interface(record, ctx):
    if "interface" not in record:
        return []
    value = record["interface"]
    if value == "":
        del record["interface"]
        return ["removed the empty interface field (softhub rejects an empty string)"]
    if not isinstance(value, str):
        return []
    candidate = value.strip().lower()
    if candidate in validator.INTERFACE_TYPES and candidate != value:
        record["interface"] = candidate
        return [f"interface {short(value)} changed to \"{candidate}\""]
    return []


def fix_source_keys(record, ctx):
    changes = []
    for prefix, sources, _top in source_blocks(record):
        for key in list(sources.keys()):
            target = key.strip().lower() if isinstance(key, str) else key
            if key not in SOURCE_KEYS and target in SOURCE_KEYS and target not in sources:
                rename_key(sources, key, target)
                changes.append(f"{prefix}.{key} renamed to {prefix}.{target}")
        github = sources.get("github")
        if isinstance(github, dict):
            for key in list(github.keys()):
                target = key.strip().lower() if isinstance(key, str) else key
                if key not in MANAGERS and target in MANAGERS and target not in github:
                    rename_key(github, key, target)
                    changes.append(f"{prefix}.github.{key} renamed to {prefix}.github.{target}")
    return changes


def fix_native_strings(record, ctx):
    changes = []
    sources = record.get("install_sources")
    if not isinstance(sources, dict):
        return changes
    for manager in MANAGERS:
        value = sources.get(manager)
        if isinstance(value, str) and PACKAGE_TOKEN.match(value.strip()):
            package = value.strip()
            sources[manager] = {"package": package, "commands": [TEMPLATES[manager].format(package=package)]}
            changes.append(f"install_sources.{manager} was the text \"{package}\": rebuilt as package + standard command")
    return changes


def fix_commands_shape(record, ctx):
    changes = []
    for prefix, sources, _top in source_blocks(record):
        for path, entry, _manager, _github in entries_of(sources, prefix):
            if "command" in entry and not usable_commands(entry.get("commands")):
                commands = to_commands(entry["command"])
                if commands:
                    del entry["command"]
                    entry["commands"] = commands
                    changes.append(f"{path}.command renamed to commands and turned into a list")
                    continue
            if isinstance(entry.get("commands"), str):
                commands = to_commands(entry["commands"])
                if commands:
                    entry["commands"] = commands
                    changes.append(f"{path}.commands was a text: turned into a list")
    return changes


def fix_missing_commands(record, ctx):
    changes = []
    sources = record.get("install_sources")
    if not isinstance(sources, dict):
        return changes
    for manager in MANAGERS:
        entry = sources.get(manager)
        if not isinstance(entry, dict):
            continue
        package = entry.get("package")
        if not isinstance(package, str) or not PACKAGE_TOKEN.match(package.strip()):
            continue
        commands = entry.get("commands")
        empty = commands is None or (isinstance(commands, list) and not any(isinstance(item, str) and item.strip() for item in commands))
        if empty:
            entry["commands"] = [TEMPLATES[manager].format(package=package.strip())]
            changes.append(f"install_sources.{manager}.commands was empty: generated \"{entry['commands'][0]}\" from the package name")
    return changes


FIXERS: Tuple[Callable, ...] = (
    fix_schema_version,
    fix_category,
    fix_id,
    fix_subcategory,
    fix_weight,
    fix_interface,
    fix_source_keys,
    fix_native_strings,
    fix_commands_shape,
    fix_missing_commands,
)


def messages_of(record, stem):
    errors, warnings = validator.validate_record(record, stem)
    return set(errors) | set(warnings)


@dataclass
class Plan:
    record: dict
    changes: List[str]
    resolved: Set[str]


def plan_fix(record, stem, taken):
    working = copy.deepcopy(record)
    before = messages_of(working, stem)
    current = set(before)
    changes: List[str] = []
    ctx = Context(stem, set(taken))
    for fixer in FIXERS:
        trial = copy.deepcopy(working)
        done = fixer(trial, ctx)
        if not done:
            continue
        after = messages_of(trial, stem)
        if after < current:
            working = trial
            current = after
            changes.extend(done)
    return Plan(working, changes, before - current)


def repair_json_text(text):
    cleaned = text.lstrip("\ufeff")
    output = []
    in_string = False
    escaped = False
    index = 0
    while index < len(cleaned):
        char = cleaned[index]
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
            output.append(char)
        elif char == ",":
            probe = index + 1
            while probe < len(cleaned) and cleaned[probe] in " \t\r\n":
                probe += 1
            if probe < len(cleaned) and cleaned[probe] in "}]":
                index += 1
                continue
            output.append(char)
        else:
            output.append(char)
        index += 1
    candidate = "".join(output)
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


JSON_HINTS = (
    ("Expecting property name enclosed in double quotes", "Usually a comma left before a closing brace, or single quotes used instead of double quotes."),
    ("Expecting ',' delimiter", "Usually a missing comma, or a double quote inside a text that is not escaped as \\\"."),
    ("Unterminated string", "A text is missing its closing quote, or a double quote inside it is not escaped as \\\"."),
    ("Extra data", "There is something after the end of the record: two records on one line, or stray text."),
    ("Expecting value", "A value is missing, for example a comma followed by nothing, or an empty field."),
    ("Invalid control character", "A real tab or line break sits inside a text. Use \\t or \\n instead."),
    ("Unexpected UTF-8 BOM", "The file starts with a hidden BOM character."),
    ("Invalid \\escape", "A backslash inside a text is not a valid escape. Write it as \\\\."),
)


def explain_invalid_json(raw, message):
    try:
        json.loads(raw)
        return "The line parses on its own, so the problem may be hidden characters.", ""
    except json.JSONDecodeError as exc:
        start = max(0, exc.pos - 40)
        snippet = raw[start : exc.pos + 40].replace("\n", " ")
        marker = " " * (exc.pos - start) + "^"
        where = f"column {exc.colno}"
        hint = ""
        for key, text in JSON_HINTS:
            if message.endswith(key) or key in message:
                hint = text
                break
        return f"The line cannot be read: {exc.msg} (near column {exc.colno}).\n{snippet}\n{marker}\n{hint}".rstrip(), where


MANAGER_NAMES = {"apt": "APT", "dnf": "DNF", "pacman": "Pacman"}
FIELD_NAMES = {
    "id": "ID",
    "name": "Name",
    "category": "Category",
    "subcategory": "Subcategory",
    "description": "Description",
    "weight": "Weight",
    "license": "License",
    "image": "Image",
    "interface": "Interface",
    "schema_version": "Schema version",
    "alt_versions": "Alternative versions",
    "install_sources": "Install sources",
    "details": "Details",
}
LEVEL_NAMES = {"min": "Minimum", "recommended": "Recommended"}
PATH_IN_TEXT = re.compile(r"(?:alt_versions\[\d+\]\.)?(?:install_sources|details)(?:\.[A-Za-z_]+)*")


def label_for(path, record=None):
    if not path:
        return ""
    prefix = ""
    match = re.match(r"^alt_versions\[(\d+)\]\.?(.*)$", path)
    if match:
        index = int(match.group(1))
        name = ""
        if isinstance(record, dict) and isinstance(record.get("alt_versions"), list) and index < len(record["alt_versions"]):
            item = record["alt_versions"][index]
            if isinstance(item, dict):
                name = str(item.get("version") or "").strip()
        title = f"Version {name or index + 1}"
        if not match.group(2):
            return title
        prefix = title + ": "
        path = match.group(2)
    tokens = path.split(".")
    head = tokens[0]
    if head == "install_sources":
        if len(tokens) == 1:
            return prefix + "Install sources"
        key = tokens[1]
        if key == "github":
            if len(tokens) == 2:
                return prefix + "GitHub"
            if tokens[2] == "repository":
                return prefix + "GitHub repository"
            if tokens[2] == "download_url":
                return prefix + "GitHub download URL"
            if tokens[2] in MANAGERS:
                base = f"GitHub {MANAGER_NAMES[tokens[2]]}"
                tail = {"commands": " install commands", "download_url": " download URL", "download_mb": " download size", "size_mb": " size"}
                return prefix + base + (tail.get(tokens[3], "") if len(tokens) > 3 else "")
            return prefix + f"GitHub {tokens[2]}"
        if key in MANAGERS:
            base = MANAGER_NAMES[key]
            if len(tokens) == 2:
                return prefix + base
            tail = {"commands": " install commands", "package": " package", "size_mb": " size", "download_mb": " download size"}
            return prefix + base + tail.get(tokens[2], f" {tokens[2]}")
        return prefix + f"'{key}' source"
    if head == "details":
        if len(tokens) == 1:
            return prefix + "Details"
        if tokens[1] == "long_description":
            return prefix + "Long description"
        if tokens[1] in LEVEL_NAMES and len(tokens) == 3:
            return prefix + f"{LEVEL_NAMES[tokens[1]]} {tokens[2].upper() if tokens[2] != 'disk' else 'disk'}"
        return prefix + "Details"
    return prefix + FIELD_NAMES.get(head, path)


def humanize(text, record=None):
    return PATH_IN_TEXT.sub(lambda match: label_for(match.group(0), record), text)


def native_problem(path, value, record, native=True):
    label = label_for(path, record)
    if not isinstance(value, dict):
        return f"{label} is not filled in correctly."
    commands = value.get("commands")
    if commands is None:
        return f"{label} has no install commands."
    if not isinstance(commands, list):
        return f"{label} install commands are in the wrong format."
    if not usable_commands(commands):
        return f"{label} install commands are empty."
    return ""


def explain_no_commands(record, ctx):
    sources = record.get("install_sources") if isinstance(record, dict) else None
    if not isinstance(sources, dict) or not sources:
        return (
            "No install source is filled in, so softhub has nothing to install this app with.",
            "Fill the install commands of APT, DNF or Pacman, or the GitHub ones.",
            "install_sources",
        )
    problems = []
    where = ""
    for key, value in sources.items():
        path = f"install_sources.{key}"
        if key in MANAGERS:
            text = native_problem(path, value, record)
            if text:
                problems.append(text)
                where = where or path
        elif key == "github":
            if not isinstance(value, dict):
                problems.append("GitHub is not filled in correctly.")
                where = where or path
                continue
            present = [manager for manager in MANAGERS if manager in value]
            if not present:
                extra = " Commands placed directly under GitHub are ignored." if "commands" in value else ""
                problems.append(
                    "GitHub is filled in but has no install commands. "
                    "Write them in GitHub APT, GitHub DNF or GitHub Pacman install commands." + extra
                )
                where = where or path
            for manager in present:
                text = native_problem(f"{path}.{manager}", value[manager], record, False)
                if text:
                    problems.append(text)
                    where = where or f"{path}.{manager}"
        else:
            problems.append(f"'{key}' is not a source softhub can use. Only APT, DNF, Pacman and GitHub work.")
            where = where or path
    if not problems:
        problems.append("None of the sources has a usable install command.")
    fix = "Write the install command by hand for each system you support."
    if ctx.reference:
        fix += f" For an example, look at {ctx.reference}."
    return "\n".join(problems), fix, where or "install_sources"


def explain(message, record, stem, ctx):
    if message == NO_COMMANDS:
        return explain_no_commands(record, ctx)
    if message.startswith("missing field: "):
        name = message.split(": ", 1)[1]
        label = FIELD_NAMES.get(name, name)
        extra = {
            "weight": " Use one of: " + ", ".join(validator.WEIGHTS) + ".",
            "install_sources": " Fill at least one install command.",
        }
        return f"The {label.lower()} is missing.", f"Fill in the {label.lower()}.{extra.get(name, '')}", name
    if message.startswith("schema_version"):
        return "The schema version is wrong.", "It must be the number 1.", "schema_version"
    if message.startswith("id must match"):
        value = record.get("id") if isinstance(record, dict) else None
        suggestion = norm_id(value) if isinstance(value, str) else ""
        text = "The ID can only use lowercase letters, numbers, _ and -, and must start with a letter or number."
        if suggestion and suggestion in ctx.taken:
            return text, f"\"{suggestion}\" is already used by another app: choose a different ID.", "id"
        return text, (f"Suggested ID: \"{suggestion}\"." if suggestion else "Write a new ID."), "id"
    if message.startswith("name must"):
        return "The name is empty.", "Write the display name.", "name"
    if message.startswith("category must equal"):
        return f"The category does not match the file name ({stem}).", f"Use \"{stem}\" as the category, or move the app to the right file.", "category"
    if message.startswith("subcategory must"):
        return "The subcategory can only use lowercase letters, numbers and _ (no spaces or dashes).", "For example: \"editors\" or \"game_engines\".", "subcategory"
    if message.startswith("weight must"):
        return "The weight is not valid.", "Use one of: " + ", ".join(validator.WEIGHTS) + ". Pick by how heavy the app is.", "weight"
    if message.startswith("interface must"):
        return (
            "The interface value is not valid. An empty value is rejected too.",
            "Use gui, tui, cli or web in lowercase, or remove the field.",
            "interface",
        )
    if message == "license is empty":
        return "The license is empty.", "Write it by hand, for example GPL-3.0-or-later or MIT.", "license"
    if message.startswith("image must"):
        return "The image must be just a file name inside assets/images.", "For example: \"gimp.png\".", "image"
    if message.endswith("is empty: size lookup is unavailable"):
        path = message.split(" ", 1)[0]
        label = label_for(path, record)
        return f"{label} is empty, so softhub cannot show the download size.", "Write the real package name.", path
    if message.endswith("is not a supported source and is ignored"):
        path = message.split(" ", 1)[0]
        key = path.rsplit(".", 1)[-1]
        return (
            f"'{key}' is not a source softhub can use, so its commands never run. Only APT, DNF, Pacman and GitHub work.",
            "Move its commands into the matching APT, DNF, Pacman or GitHub fields, then remove it.",
            path,
        )
    if "must be a non-negative number or a size string" in message:
        path = message.split(" ", 1)[0]
        return f"{label_for(path, record)} is not a valid size.", "Use a number such as 120.5, or a text such as \"120 MB\".", path
    match = PATH_PREFIX.match(message)
    path = match.group(1) if match else ""
    label = label_for(path, record) if path else ""
    if "must be a list of strings" in message:
        return f"{label} install commands are in the wrong format.", "Write one command per line.", path
    if path and label:
        return f"{label} is not filled in correctly.", f"Check the {label.lower()} field.", path
    return "softhub cannot accept this value.", "Check the record.", path


def title_for(message, cause):
    if message == NO_COMMANDS:
        return "Nothing to install this app with"
    if message.startswith("missing field"):
        return "A required field is missing"
    if message.startswith("id must"):
        return "The ID is not valid"
    if message.startswith("category must"):
        return "Category does not match the file"
    if message.startswith("subcategory must"):
        return "The subcategory is not valid"
    if message.startswith("weight must"):
        return "The weight is not valid"
    if message.startswith("interface must"):
        return "The interface value is not valid"
    if message == "license is empty":
        return "The license is empty"
    if message.startswith("invalid JSON"):
        return "This line is broken and cannot be read"
    if message.endswith("is not a supported source and is ignored"):
        return "A source softhub cannot use"
    if message.endswith("size lookup is unavailable"):
        return "A package name is empty"
    if message.startswith("same "):
        return "The same package is listed twice"
    if message.startswith("duplicate id"):
        return "The same ID is used twice"
    return cause.split("\n")[0].split(". ")[0].rstrip(".")


def describe(record):
    if not isinstance(record, dict):
        return "unreadable record"
    name = record.get("name", "?")
    sub = record.get("subcategory") or ""
    category = record.get("category", "?")
    found = []
    sources = record.get("install_sources")
    if isinstance(sources, dict):
        for manager in MANAGERS:
            if isinstance(sources.get(manager), dict) and usable_commands(sources[manager].get("commands")):
                found.append(manager)
        github = sources.get("github")
        if isinstance(github, dict):
            inner = [m for m in MANAGERS if isinstance(github.get(m), dict) and usable_commands(github[m].get("commands"))]
            if inner:
                found.append("github(" + ", ".join(inner) + ")")
    place = f"{category}/{sub}" if sub else str(category)
    return f"{name} | {place} | sources with commands: {', '.join(found) if found else 'none'}"


def find_reference(result):
    for record in result.records:
        sources = record.data.get("install_sources") or {}
        github = sources.get("github")
        if isinstance(github, dict):
            for manager in MANAGERS:
                if isinstance(github.get(manager), dict) and usable_commands(github[manager].get("commands")):
                    return f"the \"{record.id}\" record ({record.file}:{record.line})"
    return ""


APT_CACHE: Dict[str, dict] = {}


def apt_lookup(package):
    package = (package or "").strip()
    if not package or not PACKAGE_TOKEN.match(package) or not shutil.which("apt-cache"):
        return None
    if package in APT_CACHE:
        return APT_CACHE[package]
    try:
        done = subprocess.run(["apt-cache", "policy", package], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    candidate = ""
    for line in done.stdout.splitlines():
        line = line.strip()
        if line.startswith("Candidate:"):
            candidate = line.split(":", 1)[1].strip()
    if candidate and candidate != "(none)":
        result = {"state": "found", "version": candidate, "similar": []}
    else:
        similar: List[str] = []
        try:
            found = subprocess.run(["apt-cache", "search", "--names-only", package[:4]], capture_output=True, text=True, timeout=10)
            names = [line.split(" - ", 1)[0] for line in found.stdout.splitlines() if " - " in line]
            similar = difflib.get_close_matches(package, names, n=3, cutoff=0.6)
        except (OSError, subprocess.SubprocessError):
            pass
        result = {"state": "missing", "version": "", "similar": similar}
    APT_CACHE[package] = result
    return result


def apt_knows(package):
    found = apt_lookup(package)
    if found is None:
        return None
    return found["state"] == "found"


def read_record(data_dir, issue):
    if not issue.line:
        return "", None
    try:
        lines = data_loader.read_lines(Path(data_dir) / issue.file)
    except (OSError, UnicodeDecodeError):
        return "", None
    if not 1 <= issue.line <= len(lines):
        return "", None
    raw = lines[issue.line - 1]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw, None
    return raw, data if isinstance(data, dict) else None


def related_for(result, ids, issue_file, issue_line, issue_id, data_dir):
    related = []
    for record_id in ids:
        found = result.get(record_id)
        if found is not None:
            related.append(Related(found.file, found.line, record_id, describe(found.data), True))
        elif record_id == issue_id and issue_line:
            raw, data = read_record(data_dir, Issue("", issue_file, issue_line, "", ""))
            related.append(Related(issue_file, issue_line, record_id, describe(data), data is not None and data.get("id") == record_id))
    return related


def diagnose_overlap(issue, match, result, data_dir):
    kind, value, joined = match.group(1), match.group(2), match.group(3)
    ids = [item.strip() for item in joined.split(",") if item.strip()]
    related = related_for(result, ids, issue.file, issue.line, issue.record_id, data_dir)
    where = "install_sources.github.repository" if kind == "github" else f"install_sources.{kind}.package"
    thing = "GitHub repository" if kind == "github" else f"{MANAGER_NAMES.get(kind, kind)} package"
    both = "both" if len(ids) == 2 else "all"
    cause = f"{', '.join(ids)} {both} use the same {thing} (\"{value}\"), so the app shows up more than once in softhub."
    fix = (
        f"Keep one and remove the other. softhub treats \"{ids[0]}\" as the original, so \"{issue.record_id}\" "
        "is usually the one to remove, unless it has better data. If they are really different apps, correct the package name instead."
    )
    return Diagnosis(issue, "decision", cause, where, value, fix, related=related)


def diagnose_duplicate_id(issue, match, result, data_dir):
    first_file, first_line = match.group(1), int(match.group(2))
    related = []
    first = result.get(issue.record_id)
    if first is not None:
        related.append(Related(first.file, first.line, issue.record_id, describe(first.data), True))
    raw, data = read_record(data_dir, issue)
    related.append(Related(issue.file, issue.line, issue.record_id, describe(data), data is not None and data.get("id") == issue.record_id))
    cause = f"The ID \"{issue.record_id}\" is already used at {first_file}:{first_line}, so softhub ignores this second one."
    fix = "If both are the same app, remove one. If they are different apps, give one a new ID."
    return Diagnosis(issue, "decision", cause, "id", issue.record_id, fix, related=related, raw=raw, record=data)


def diagnose_file_level(issue):
    message = issue.message
    if message == "data directory not found":
        return Diagnosis(issue, "manual", "The data folder does not exist.", "", issue.file, "Run the tool from the project root or pass the folder with --data.")
    if message.startswith("file name is not a valid category name"):
        stem = Path(issue.file).stem
        suggestion = norm_slug(stem)
        return Diagnosis(
            issue,
            "manual",
            "The category is the file name. It may only contain lowercase letters, digits and _, and must start with a letter or digit.",
            issue.file,
            stem,
            f"Rename the file to \"{suggestion}.jsonl\" and make every record's category field equal \"{suggestion}\"." if suggestion else "Rename the file.",
        )
    if message.startswith("cannot read file"):
        return Diagnosis(issue, "manual", message, issue.file, "", "Save the file as UTF-8 and check its permissions.")
    return Diagnosis(issue, "manual", message, issue.file, "", "Check the file.")


def finalize(item):
    item.cause = humanize(item.cause, item.record)
    item.fix = humanize(item.fix, item.record)
    item.title = item.title or title_for(item.issue.message, item.cause)
    item.where_label = label_for(item.where, item.record)


def analyze(data_dir) -> Tuple[LoadResult, List[Diagnosis]]:
    result = scan(data_dir)
    taken = {record.id for record in result.records}
    ctx_reference = find_reference(result)
    plans: Dict[Tuple[str, int], Optional[Plan]] = {}
    diagnoses: List[Diagnosis] = []
    for issue in result.issues:
        message = NO_COMMANDS if issue.message == NO_SOURCE_WARNING else issue.message
        if message != issue.message:
            issue = copy.copy(issue)
            issue.message = message
        if not issue.line:
            diagnoses.append(diagnose_file_level(issue))
            continue
        match = OVERLAP.match(message)
        if match:
            diagnoses.append(diagnose_overlap(issue, match, result, data_dir))
            continue
        match = FIRST_DEFINED.match(message)
        if match:
            diagnoses.append(diagnose_duplicate_id(issue, match, result, data_dir))
            continue
        raw, data = read_record(data_dir, issue)
        if message.startswith("invalid JSON"):
            repaired = repair_json_text(raw)
            cause, where = explain_invalid_json(raw, message)
            if repaired is not None:
                diagnoses.append(
                    Diagnosis(
                        issue,
                        "auto",
                        cause,
                        where,
                        "",
                        "This can be fixed automatically: the extra comma or hidden character is removed.",
                        changes=["fixed the JSON syntax of the line"],
                        raw=raw,
                        new_line=json.dumps(repaired, ensure_ascii=False),
                    )
                )
            else:
                diagnoses.append(Diagnosis(issue, "manual", cause, where, "", "Open the file at this line and correct it. Each app must be on one single line.", raw=raw))
            continue
        stem = Path(issue.file).stem
        ctx = Context(stem, taken, ctx_reference)
        if data is None:
            diagnoses.append(Diagnosis(issue, "manual", message, "", "", "This line could not be read as an app.", raw=raw))
            continue
        key = (issue.file, issue.line)
        if key not in plans:
            plan = plan_fix(data, stem, taken)
            plans[key] = plan if plan.changes else None
            if plan.changes:
                new_id = plan.record.get("id")
                if isinstance(new_id, str):
                    taken.add(new_id)
        plan = plans[key]
        cause, hint, where = explain(message, data, stem, ctx)
        current = ""
        if where:
            value, found = lookup(data, where)
            current = short(value) if found else "(missing)"
        resolved = plan is not None and message in plan.resolved
        if message == NO_COMMANDS and plan is not None:
            resolved = resolved or NO_SOURCE_WARNING in plan.resolved
        if resolved:
            diagnoses.append(
                Diagnosis(
                    issue,
                    "auto",
                    cause,
                    where,
                    current,
                    "This can be fixed automatically: " + "; ".join(plan.changes) + ".",
                    "",
                    list(plan.changes),
                    raw=raw,
                    record=data,
                    new_line=json.dumps(plan.record, ensure_ascii=False),
                )
            )
            continue
        notes = []
        if message == NO_COMMANDS:
            sources = data.get("install_sources")
            if isinstance(sources, dict):
                for manager in MANAGERS:
                    entry = sources.get(manager)
                    package = entry.get("package") if isinstance(entry, dict) else None
                    if manager == "apt" and isinstance(package, str) and package.strip() and apt_knows(package.strip()) is False:
                        notes.append(f"APT does not know a package called \"{package.strip()}\" on this computer.")
        diagnoses.append(Diagnosis(issue, "manual", cause, where, current, hint, "\n".join(notes), raw=raw, record=data))
    for item in diagnoses:
        finalize(item)
    return result, diagnoses


def has_usable_source(sources):
    if not isinstance(sources, dict):
        return False
    for manager in MANAGERS:
        entry = sources.get(manager)
        if isinstance(entry, dict) and usable_commands(entry.get("commands")):
            return True
    github = sources.get("github")
    if isinstance(github, dict):
        for manager in MANAGERS:
            entry = github.get(manager)
            if isinstance(entry, dict) and usable_commands(entry.get("commands")):
                return True
    return False


def identities_of(record):
    found = {}
    sources = record.get("install_sources") if isinstance(record, dict) else None
    if not isinstance(sources, dict):
        return found
    for manager in MANAGERS:
        entry = sources.get(manager)
        if isinstance(entry, dict) and isinstance(entry.get("package"), str) and entry["package"].strip():
            found[(manager, entry["package"].strip())] = f"{MANAGER_NAMES[manager]} package"
    github = sources.get("github")
    if isinstance(github, dict) and isinstance(github.get("repository"), str) and github["repository"].strip():
        found[("github", github["repository"].strip().lower())] = "GitHub repository"
    return found


def apt_packages_of(entry):
    packages = []
    sources = entry.get("install_sources") if isinstance(entry, dict) else None
    if isinstance(sources, dict) and isinstance(sources.get("apt"), dict):
        name = sources["apt"].get("package")
        if isinstance(name, str) and name.strip():
            packages.append(name.strip())
    alternatives = entry.get("alt_versions") if isinstance(entry, dict) else None
    if isinstance(alternatives, list):
        for alternative in alternatives:
            alt_sources = alternative.get("install_sources") if isinstance(alternative, dict) else None
            if isinstance(alt_sources, dict) and isinstance(alt_sources.get("apt"), dict):
                name = alt_sources["apt"].get("package")
                if isinstance(name, str) and name.strip() and name.strip() not in packages:
                    packages.append(name.strip())
    return packages


def check_entry(entry, stem, catalog=None, original=None):
    catalog = catalog or {}
    findings: List[Finding] = []
    taken = set()
    for records in catalog.values():
        for item in records:
            if isinstance(item, dict):
                taken.add(str(item.get("id", "")))
    if original:
        taken.discard(original[1])
    ctx = Context(stem, taken)
    errors, warnings = validator.validate_record(entry, stem)
    sources = entry.get("install_sources")
    if not str(entry.get("name", "")).strip():
        findings.append(Finding("missing", "Name"))
    if not str(entry.get("license", "")).strip():
        findings.append(Finding("missing", "License"))
    weight_blank = not str(entry.get("weight", "")).strip()
    if weight_blank:
        findings.append(Finding("missing", "Weight", "Pick Low, Mid, Heavy or Very heavy."))
    for raw_message in errors + warnings:
        message = NO_COMMANDS if raw_message == NO_SOURCE_WARNING else raw_message
        if message.startswith("missing field") or message == "license is empty" or message.startswith("name must"):
            continue
        if weight_blank and message.startswith("weight must"):
            continue
        level = "problem" if raw_message in errors or message == NO_COMMANDS else "note"
        if message.startswith("alt_versions") and message.endswith("size lookup is unavailable"):
            continue
        if message == NO_COMMANDS:
            if not isinstance(sources, dict) or not sources:
                findings.append(Finding("missing", "Install commands (APT, DNF, Pacman or GitHub)"))
                continue
            cause, fix, _where = explain(message, entry, stem, ctx)
            for line in humanize(cause, entry).split("\n"):
                findings.append(Finding(level, line, humanize(fix, entry)))
            continue
        cause, fix, _where = explain(message, entry, stem, ctx)
        findings.append(Finding(level, humanize(cause.split("\n")[0], entry), humanize(fix, entry)))
    alternatives = entry.get("alt_versions")
    if isinstance(alternatives, list):
        for index, alternative in enumerate(alternatives):
            if isinstance(alternative, dict) and not has_usable_source(alternative.get("install_sources")):
                name = label_for(f"alt_versions[{index}]", entry)
                findings.append(
                    Finding(
                        "problem",
                        f"{name} has no install commands, so it cannot be installed.",
                        "Fill the APT, DNF or Pacman install commands of this version.",
                    )
                )
    mine = identities_of(entry)
    reported = set()
    for category, records in catalog.items():
        for item in records:
            if not isinstance(item, dict):
                continue
            other_id = str(item.get("id", ""))
            if original and (category, other_id) == tuple(original):
                continue
            for key, label in identities_of(item).items():
                if key in mine and key not in reported:
                    reported.add(key)
                    findings.append(
                        Finding(
                            "note",
                            f"{label} \"{key[1]}\" is already used by \"{other_id}\" ({category}.jsonl), so the app would appear twice.",
                            "Keep only one of them.",
                        )
                    )
    return findings


def make_backup(data_dir, file):
    folder = Path(data_dir) / BACKUP_DIR
    folder.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = folder / f"{file}.{stamp}.bak"
    counter = 1
    while target.exists():
        target = folder / f"{file}.{stamp}-{counter}.bak"
        counter += 1
    shutil.copy2(Path(data_dir) / file, target)
    old = sorted(folder.glob(f"{file}.*.bak"), key=lambda item: item.stat().st_mtime)
    for stale in old[:-BACKUP_KEEP]:
        try:
            stale.unlink()
        except OSError:
            pass
    return str(target)


def apply_fixes(data_dir, diagnoses, only=None) -> FixReport:
    report = FixReport()
    plan: Dict[Tuple[str, int], Diagnosis] = {}
    for diagnosis in diagnoses:
        if diagnosis.new_line is None:
            continue
        key = (diagnosis.issue.file, diagnosis.issue.line)
        if only is not None and key not in only:
            continue
        plan.setdefault(key, diagnosis)
    by_file: Dict[str, List[Tuple[int, Diagnosis]]] = {}
    for (file, line), diagnosis in plan.items():
        by_file.setdefault(file, []).append((line, diagnosis))
    for file, items in by_file.items():
        path = Path(data_dir) / file
        try:
            lines = path.read_bytes().decode("utf-8").split("\n")
        except (OSError, UnicodeDecodeError) as exc:
            report.skipped.append(f"{file}: cannot read ({exc})")
            continue
        changed = []
        for line, diagnosis in sorted(items, key=lambda pair: pair[0]):
            index = line - 1
            if index >= len(lines) or lines[index].rstrip("\r") != diagnosis.raw:
                report.skipped.append(f"{file}:{line}: the line changed since the scan, rescan first")
                continue
            suffix = "\r" if lines[index].endswith("\r") else ""
            lines[index] = diagnosis.new_line + suffix
            changed.append((line, diagnosis))
        if not changed:
            continue
        report.backups.append(make_backup(data_dir, file))
        path.write_bytes("\n".join(lines).encode("utf-8"))
        for line, diagnosis in changed:
            report.fixed.append((file, line, diagnosis.issue.record_id, diagnosis.changes))
    return report


def remove_record(data_dir, file, line, record_id):
    path = Path(data_dir) / file
    try:
        lines = path.read_bytes().decode("utf-8").split("\n")
    except (OSError, UnicodeDecodeError) as exc:
        return False, f"Cannot read {file}: {exc}"
    index = line - 1
    if index < 0 or index >= len(lines):
        return False, f"{file}:{line} no longer exists, rescan first."
    try:
        data = json.loads(lines[index])
    except json.JSONDecodeError:
        return False, f"{file}:{line} no longer holds that record, rescan first."
    if not isinstance(data, dict) or data.get("id") != record_id:
        return False, f"{file}:{line} no longer holds \"{record_id}\", rescan first."
    backup = make_backup(data_dir, file)
    del lines[index]
    path.write_bytes("\n".join(lines).encode("utf-8"))
    return True, f"Removed \"{record_id}\" from {file}. Backup: {backup}"


def summarize(result, diagnoses):
    return {
        "total": len(result.issues),
        "errors": len(result.errors),
        "warnings": len(result.warnings),
        "auto": sum(1 for item in diagnoses if item.new_line is not None),
        "decision": sum(1 for item in diagnoses if item.kind == "decision"),
        "manual": sum(1 for item in diagnoses if item.kind == "manual"),
    }


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="issues_test.py",
        description="Shows the data issues exactly as softhub sees them, explains each one, and fixes the safe ones.",
    )
    parser.add_argument("--data", default=str(ROOT / "data"), help="folder with the .jsonl files (default: data next to this tool)")
    parser.add_argument("--check", action="store_true", help="print every issue with its cause and fix, no window")
    parser.add_argument("--fix", action="store_true", help="apply every safe fix (a backup of each file goes to data/.backups), then print what is left")
    return parser.parse_args(argv)


def wants_cli(argv):
    args = parse_args(argv)
    return args.check or args.fix


def format_diagnosis(index, total, item):
    issue = item.issue
    label = {"auto": "AUTO-FIXABLE", "decision": "YOUR DECISION", "manual": "MANUAL"}[item.kind]
    lines = [f"[{index}/{total}] {issue}", f"  status: {label}"]
    for number, part in enumerate(item.cause.split("\n")):
        lines.append(("  cause:  " if number == 0 else "          ") + part)
    if item.where:
        lines.append(f"  where:  {item.where}" + (f" = {item.current}" if item.current else ""))
    if item.fix:
        lines.append(f"  fix:    {item.fix}")
    if item.hint:
        for number, part in enumerate(item.hint.split("\n")):
            lines.append(("  hint:   " if number == 0 else "          ") + part)
    for related in item.related:
        lines.append(f"  record: {related.file}:{related.line} [{related.record_id}] {related.summary}")
    return "\n".join(lines)


def run_cli(argv):
    args = parse_args(argv)
    data_dir = Path(args.data)
    result, diagnoses = analyze(data_dir)
    if args.fix:
        report = apply_fixes(data_dir, diagnoses)
        for file, line, record_id, changes in report.fixed:
            print(f"FIXED {file}:{line} [{record_id}]")
            for change in changes:
                print(f"  - {change}")
        for text in report.skipped:
            print(f"SKIPPED {text}")
        for backup in report.backups:
            print(f"BACKUP {backup}")
        result, diagnoses = analyze(data_dir)
        print()
    counts = summarize(result, diagnoses)
    print(f"Issues ({counts['total']}): {counts['errors']} errors, {counts['warnings']} warnings")
    print(f"Safe fixes: {counts['auto']}   Need your decision: {counts['decision']}   Manual: {counts['manual']}")
    print()
    for index, item in enumerate(diagnoses, 1):
        print(format_diagnosis(index, len(diagnoses), item))
        print()
    return 1 if result.errors else 0
