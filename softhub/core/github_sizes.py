import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import quote, unquote

from core.size_parser import bytes_to_mb
from package_managers.base import SizeInfo

LATEST_TTL = 12 * 3600
TAG_TTL = 30 * 24 * 3600

_PART = r"[\w.-]+"
_DOWNLOAD = re.compile(rf"https://github\.com/({_PART})/({_PART})/releases/download/([^/\s'\"]+)/([^\s'\"?#]+)")
_LATEST = re.compile(rf"https://github\.com/({_PART})/({_PART})/releases/latest/download/([^\s'\"?#]+)")
_REPOSITORY = re.compile(rf"https://github\.com/({_PART})/({_PART})")

BAD_ARCH = frozenset(
    {
        "arm64", "aarch64", "armhf", "armv7", "armv7l", "armv6", "arm", "riscv64", "i386", "i686",
        "x86", "ppc64le", "ppc64", "s390x", "mips", "mipsel", "loong64", "386",
    }
)
GOOD_ARCH = frozenset({"amd64", "x64"})
FAMILY_WORDS = {"apt": ("debian", "ubuntu"), "dnf": ("fedora", "rhel", "centos"), "pacman": ("arch",)}
FAMILY_EXTENSIONS = {
    "apt": (".deb",),
    "dnf": (".rpm",),
    "pacman": (".pkg.tar.zst", ".pkg.tar.xz", ".pkg.tar.gz", ".pkg.tar"),
}


def _clean_repo(name):
    return name[:-4] if name.endswith(".git") else name


def find_target(text):
    match = _DOWNLOAD.search(text)
    if match:
        owner, repo, tag, filename = match.groups()
        tag, filename = unquote(tag), unquote(filename)
        if "$" in tag or "$" in filename or "{" in filename:
            return owner, _clean_repo(repo), None, None
        return owner, _clean_repo(repo), tag, filename
    match = _LATEST.search(text)
    if match:
        owner, repo, filename = match.groups()
        filename = unquote(filename)
        if "$" in filename or "{" in filename:
            filename = None
        return owner, _clean_repo(repo), None, filename
    match = _REPOSITORY.search(text)
    if match:
        return match.group(1), _clean_repo(match.group(2)), None, None
    return None


def target_for(source):
    texts = [text for text in [source.download_url] + list(source.commands) if text]
    found = [target for target in (find_target(text) for text in texts) if target]
    specific = [target for target in found if target[3]]
    if specific:
        return specific[0]
    if found:
        return found[0]
    if source.repository:
        return find_target("https://github.com/" + source.repository)
    return None


def _tokens(name):
    lowered = name.lower().replace("x86_64", "amd64").replace("x86-64", "amd64")
    return [token for token in re.split(r"[^a-z0-9]+", lowered) if token]


def _has_word(tokens, word):
    return any(token == word or (token.startswith(word) and token[len(word):].isdigit()) for token in tokens)


def choose_asset(assets, system):
    pool = [name for name in assets if not (set(_tokens(name)) & BAD_ARCH)]
    manager = system.manager if system else None
    levels = []
    if system and system.distro_id:
        levels.append((system.distro_id,))
    if system and system.id_like:
        levels.append(tuple(system.id_like))
    if manager in FAMILY_WORDS:
        levels.append(FAMILY_WORDS[manager])
    matches = []
    for words in levels:
        matches = [name for name in pool if any(_has_word(_tokens(name), word) for word in words)]
        if matches:
            break
    extensions = FAMILY_EXTENSIONS.get(manager, ())
    if not matches and extensions:
        matches = [name for name in pool if name.lower().endswith(extensions)]
    if len(matches) > 1:
        narrowed = [name for name in matches if set(_tokens(name)) & GOOD_ARCH]
        if narrowed:
            matches = narrowed
    if len(matches) > 1 and extensions:
        narrowed = [name for name in matches if name.lower().endswith(extensions)]
        if narrowed:
            matches = narrowed
    return matches[0] if len(matches) == 1 else None


def fetch_json(url, timeout=10):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "softhub"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8")), ""
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            return None, "GitHub rate limit reached, try again later"
        if exc.code == 404:
            return None, "Release not found on GitHub"
        return None, f"GitHub answered with error {exc.code}"
    except (OSError, TimeoutError):
        return None, "GitHub is not reachable"
    except ValueError:
        return None, "GitHub sent an unreadable answer"


class GithubSizes:
    def __init__(self, cache, fetch=None):
        self.cache = cache
        self._fetch = fetch or fetch_json

    def _assets(self, owner, repo, tag):
        key = f"gh|{owner}/{repo}|{tag or 'latest'}".lower() if not tag else f"gh|{owner}/{repo}|{tag}"
        cached = self.cache.get(key, TAG_TTL if tag else LATEST_TTL)
        if isinstance(cached, dict) and cached:
            return cached, ""
        path = f"tags/{quote(tag, safe='')}" if tag else "latest"
        data, error = self._fetch(f"https://api.github.com/repos/{owner}/{repo}/releases/{path}")
        if data is None:
            return None, error
        assets = {}
        items = data.get("assets", []) if isinstance(data, dict) else []
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("name"), str) and isinstance(item.get("size"), int):
                assets[item["name"]] = item["size"]
        if not assets:
            return None, "The release has no files"
        self.cache.put(key, assets)
        return assets, ""

    def lookup(self, source, system) -> SizeInfo:
        target = target_for(source)
        if target is None:
            return SizeInfo(note="No GitHub link found in this source")
        owner, repo, tag, filename = target
        assets, error = self._assets(owner, repo, tag)
        if assets is None:
            return SizeInfo(note=error)
        if filename:
            size = assets.get(filename)
            if size is None:
                return SizeInfo(note=f"{filename} is not in the release")
            return SizeInfo(bytes_to_mb(size), note=filename)
        name = choose_asset(assets, system)
        if name is None:
            return SizeInfo(note="No single file in the release matches this system")
        return SizeInfo(bytes_to_mb(assets[name]), note=name)
