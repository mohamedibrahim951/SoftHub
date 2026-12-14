import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Tuple


@dataclass(frozen=True)
class DesktopApplication:
    app_id: str
    name: str
    description: str
    categories: Tuple[str, ...]
    category: str
    executable: str
    desktop_file: str
    app_info: Any
    icon: Any


def favorites_file(config_home: Optional[Path] = None) -> Path:
    if config_home is None:
        configured = os.environ.get("XDG_CONFIG_HOME")
        config_home = Path(configured) if configured else Path.home() / ".config"
    return Path(config_home) / "softhub" / "favorites.json"


def load_favorites(path: Optional[Path] = None) -> List[str]:
    target = Path(path) if path else favorites_file()
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(item for item in value if isinstance(item, str) and item.strip()))


def save_favorites(favorites: List[str], path: Optional[Path] = None) -> bool:
    target = Path(path) if path else favorites_file()
    values = list(dict.fromkeys(item for item in favorites if isinstance(item, str) and item.strip()))
    temporary = target.with_name(target.name + ".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary.write_text(json.dumps(values, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(target)
        return True
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def display_category(categories: Tuple[str, ...]) -> str:
    values = {value.strip().lower() for value in categories}
    groups = (
        ("Development", {"development", "ide", "debugger", "programming"}),
        ("Education", {"education"}),
        ("Games", {"game", "games"}),
        ("Graphics", {"graphics", "2dgraphics", "3dgraphics", "photography", "rastergraphics", "vectorgraphics"}),
        ("Internet", {"network", "webbrowser", "email", "chat", "instantmessaging"}),
        ("Multimedia", {"audiovideo", "audio", "video", "player", "midi"}),
        ("Office", {"office", "wordprocessor", "spreadsheet", "presentation"}),
        ("Science", {"science", "astronomy", "biology", "chemistry", "physics"}),
        ("System", {"system", "settings", "desktopsettings", "hardwaresettings"}),
        ("Accessories", {"utility", "accessories", "texteditor", "calculator", "filetools"}),
    )
    for title, keys in groups:
        if values & keys:
            return title
    return "Other"


def discover_applications(gio_module=None) -> List[DesktopApplication]:
    if gio_module is None:
        from gi.repository import Gio

        gio_module = Gio

    found = {}
    try:
        app_infos = gio_module.AppInfo.get_all()
    except Exception:
        return []

    for app_info in app_infos:
        try:
            if not app_info.should_show():
                continue
            app_id = app_info.get_id()
            if not app_id or app_id in found:
                continue
            desktop_info = gio_module.DesktopAppInfo.new(app_id) or app_info
            if hasattr(desktop_info, "should_show") and not desktop_info.should_show():
                continue
            name = app_info.get_display_name() or app_info.get_name()
            if not name:
                continue
            description = app_info.get_description() or ""
            raw_categories = desktop_info.get_categories() if hasattr(desktop_info, "get_categories") else ""
            categories = tuple(value for value in (raw_categories or "").split(";") if value)
            executable = desktop_info.get_executable() if hasattr(desktop_info, "get_executable") else ""
            filename = desktop_info.get_filename() if hasattr(desktop_info, "get_filename") else ""
            icon = app_info.get_icon()
            found[app_id] = DesktopApplication(
                app_id=app_id,
                name=name,
                description=description,
                categories=categories,
                category=display_category(categories),
                executable=executable or "",
                desktop_file=filename or "",
                app_info=app_info,
                icon=icon,
            )
        except Exception:
            continue

    return sorted(found.values(), key=lambda app: app.name.casefold())

def recommended_applications_for_file(path: str, gio_module=None) -> List[DesktopApplication]:
    if gio_module is None:
        from gi.repository import Gio

        gio_module = Gio
    target = Path(path).expanduser()
    if target.is_dir():
        content_type = "inode/directory"
    else:
        try:
            guessed = gio_module.content_type_guess(str(target), None)
            content_type = guessed[0] if isinstance(guessed, tuple) else guessed
        except Exception:
            content_type = None
    if not content_type:
        return []
    try:
        app_infos = gio_module.AppInfo.get_recommended_for_type(content_type) or []
    except Exception:
        return []
    found = []
    seen = set()
    for app_info in app_infos:
        try:
            app_id = app_info.get_id() or ""
            desktop_info = gio_module.DesktopAppInfo.new(app_id) if app_id and hasattr(gio_module, "DesktopAppInfo") else None
            desktop_info = desktop_info or app_info
            filename = desktop_info.get_filename() if hasattr(desktop_info, "get_filename") else ""
            name = app_info.get_display_name() or app_info.get_name()
            if not name or (app_id and app_id in seen):
                continue
            if hasattr(app_info, "should_show") and not app_info.should_show():
                continue
            categories_text = desktop_info.get_categories() if hasattr(desktop_info, "get_categories") else ""
            categories = tuple(value for value in (categories_text or "").split(";") if value)
            executable = desktop_info.get_executable() if hasattr(desktop_info, "get_executable") else ""
            found.append(DesktopApplication(
                app_id=app_id or filename or name,
                name=name,
                description=app_info.get_description() or "",
                categories=categories,
                category=display_category(categories),
                executable=executable or "",
                desktop_file=filename or "",
                app_info=app_info,
                icon=app_info.get_icon(),
            ))
            if app_id:
                seen.add(app_id)
        except Exception:
            continue
    return sorted(found, key=lambda app: app.name.casefold())

