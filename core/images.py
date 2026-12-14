from pathlib import Path
from typing import Optional

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif"}


def resolve_image(assets_dir, name) -> Optional[Path]:
    if not isinstance(name, str) or not name.strip():
        return None
    try:
        base = Path(assets_dir).resolve()
        path = (base / name.strip()).resolve()
    except (OSError, ValueError):
        return None
    if base not in path.parents:
        return None
    if path.suffix.lower() not in IMAGE_SUFFIXES or not path.is_file():
        return None
    return path
