from core.github_sizes import GithubSizes
from core.size_cache import SizeCache
from package_managers.base import SizeInfo

MANAGER_TTL = 12 * 3600


class SizeService:
    def __init__(self, manager, system=None, cache=None, github=None):
        self.manager = manager
        self.system = system
        self.cache = cache if cache is not None else SizeCache()
        self.github = github if github is not None else GithubSizes(self.cache)

    def get(self, source, recommends=True) -> SizeInfo:
        if source.download_mb is not None or source.size_mb is not None:
            return SizeInfo(source.download_mb, source.size_mb, note="Stored in the catalog")
        if source.key == "github":
            return self.github.lookup(source, self.system)
        if self.manager is None or not source.package:
            return SizeInfo()
        key = f"pm|{self.manager.name}|{source.package}|{int(bool(recommends))}"
        stored = self.cache.get(key, MANAGER_TTL)
        if isinstance(stored, dict) and all(
            field in stored for field in ("depends_count", "recommends_count", "suggests_count")
        ):
            return SizeInfo(
                stored.get("download_mb"),
                stored.get("space_mb"),
                depends_count=stored.get("depends_count"),
                recommends_count=stored.get("recommends_count"),
                suggests_count=stored.get("suggests_count"),
            )
        info = self.manager.size_info(source.package, recommends)
        if not info.already_installed and (info.download_mb is not None or info.space_mb is not None):
            self.cache.put(key, {
                "download_mb": info.download_mb,
                "space_mb": info.space_mb,
                "depends_count": info.depends_count,
                "recommends_count": info.recommends_count,
                "suggests_count": info.suggests_count,
            })
        return info

    def forget_installed(self):
        self.cache.remove_prefix("pm|")

    def clear(self):
        self.cache.clear()
