import json
import os
import tempfile
import threading
import time
from pathlib import Path


def default_path():
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    current = base / "softhub" / "sizes.json"
    legacy = base / "linux-package-installer" / "sizes.json"
    if not current.exists() and legacy.is_file():
        try:
            current.parent.mkdir(parents=True, exist_ok=True)
            legacy.replace(current)
        except OSError:
            return legacy
    return current


class SizeCache:
    def __init__(self, path=None):
        self.path = Path(path) if path else default_path()
        self._lock = threading.Lock()
        self._data = None

    def _load(self):
        if self._data is None:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            self._data = data if isinstance(data, dict) else {}
        return self._data

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent, prefix=".sizes-", suffix=".tmp", delete=False)
            temp = Path(handle.name)
            try:
                with handle:
                    json.dump(self._data, handle)
                os.replace(temp, self.path)
            except BaseException:
                temp.unlink(missing_ok=True)
                raise
        except OSError:
            pass

    def get(self, key, ttl):
        with self._lock:
            entry = self._load().get(key)
        if not isinstance(entry, dict):
            return None
        stamp = entry.get("t")
        if not isinstance(stamp, (int, float)) or time.time() - stamp > ttl:
            return None
        return entry.get("v")

    def put(self, key, value):
        with self._lock:
            self._load()[key] = {"t": time.time(), "v": value}
            self._save()

    def remove_prefix(self, prefix):
        with self._lock:
            data = self._load()
            for key in [key for key in data if key.startswith(prefix)]:
                del data[key]
            self._save()

    def clear(self):
        with self._lock:
            self._data = {}
            try:
                self.path.unlink()
            except OSError:
                pass
