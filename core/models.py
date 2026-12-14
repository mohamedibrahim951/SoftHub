from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


def display_name(slug):
    return slug.replace("_", " ").strip().title()


def is_any_requirement(value):
    """Return True when a requirement explicitly means there is no fixed limit."""
    return isinstance(value, str) and value.strip().lower() == "any"


def has_only_any_minimums(data):
    details = data.get("details") if isinstance(data, dict) else None
    minimum = details.get("min") if isinstance(details, dict) else None
    if not isinstance(minimum, dict):
        return False
    return all(is_any_requirement(minimum.get(key)) for key in ("ram", "cpu", "gpu", "disk"))


@dataclass
class Issue:
    level: str
    file: str
    line: int
    record_id: str
    message: str

    def __str__(self):
        location = f"{self.file}:{self.line}" if self.line else self.file
        label = f" [{self.record_id}]" if self.record_id else ""
        return f"{self.level.upper()} {location}{label}: {self.message}"


@dataclass
class AppRecord:
    data: Dict[str, Any]
    file: str
    line: int

    @property
    def id(self):
        return self.data["id"]

    @property
    def name(self):
        return self.data["name"]

    @property
    def category(self):
        return self.data["category"]

    @property
    def subcategory(self):
        return self.data.get("subcategory") or ""

    @property
    def weight(self):
        if has_only_any_minimums(self.data):
            return "low"
        return self.data["weight"]


def _by_name(records):
    return sorted(records, key=lambda record: record.name.lower())


@dataclass
class LoadResult:
    records: List[AppRecord] = field(default_factory=list)
    issues: List[Issue] = field(default_factory=list)
    categories: List[str] = field(default_factory=list)

    @property
    def errors(self):
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self):
        return [issue for issue in self.issues if issue.level == "warning"]

    def get(self, app_id) -> Optional[AppRecord]:
        for record in self.records:
            if record.id == app_id:
                return record
        return None

    def subcategories(self, category):
        return sorted({r.subcategory for r in self.records if r.category == category and r.subcategory})

    def apps_in(self, category):
        return _by_name(r for r in self.records if r.category == category)

    def apps_in_subcategory(self, category, subcategory):
        return _by_name(r for r in self.records if r.category == category and r.subcategory == subcategory)

    def apps_without_subcategory(self, category):
        return _by_name(r for r in self.records if r.category == category and not r.subcategory)
