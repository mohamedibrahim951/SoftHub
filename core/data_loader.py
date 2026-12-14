import json
from pathlib import Path

from core import data_validator as validator
from core.models import AppRecord, Issue, LoadResult


def read_lines(path):
    text = Path(path).read_text(encoding="utf-8")
    lines = [line.rstrip("\r") for line in text.split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def load_all(data_dir) -> LoadResult:
    result = LoadResult()
    directory = Path(data_dir)
    if not directory.is_dir():
        result.issues.append(Issue("error", str(directory), 0, "", "data directory not found"))
        return result

    seen = {}
    for path in sorted(directory.glob("*.jsonl")):
        stem = path.stem
        if not validator.SLUG_PATTERN.match(stem):
            result.issues.append(Issue("error", path.name, 0, "", "file name is not a valid category name"))
            continue
        result.categories.append(stem)
        try:
            lines = read_lines(path)
        except (OSError, UnicodeDecodeError) as exc:
            result.issues.append(Issue("error", path.name, 0, "", f"cannot read file: {exc}"))
            continue

        for number, raw in enumerate(lines, 1):
            if not raw.strip():
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                result.issues.append(Issue("error", path.name, number, "", f"invalid JSON: {exc.msg}"))
                continue

            record_id = data.get("id", "") if isinstance(data, dict) and isinstance(data.get("id"), str) else ""
            errors, warnings = validator.validate_record(data, stem)
            for message in warnings:
                result.issues.append(Issue("warning", path.name, number, record_id, message))
            if errors:
                for message in errors:
                    result.issues.append(Issue("error", path.name, number, record_id, message))
                continue
            if record_id in seen:
                first_file, first_line = seen[record_id]
                result.issues.append(
                    Issue("error", path.name, number, record_id, f"duplicate id, first defined at {first_file}:{first_line}")
                )
                continue
            seen[record_id] = (path.name, number)
            result.records.append(AppRecord(data, path.name, number))

    result.issues.extend(validator.package_overlaps(result.records))
    return result
