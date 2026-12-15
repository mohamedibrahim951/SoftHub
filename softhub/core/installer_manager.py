import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

PKEXEC_CANCELLED = (126, 127)

_APT_INSTALL = re.compile(r"(\bapt(?:-get)?(?:\s+-{1,2}[\w-]+(?:=\S+)?)*\s+install\b)")
_DNF_INSTALL = re.compile(r"(\bdnf(?:\s+-{1,2}[\w-]+(?:=\S+)?)*\s+install\b)")
_APT_GET_SIZE = re.compile(r"^\s*Get:\d+ .*?\[\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(B|kB|MB|GB)\s*\]", re.IGNORECASE)
_APT_GET_PACKAGE = re.compile(
    r"\b(?:amd64|arm64|armhf|i386|all|ppc64el|riscv64|s390x)\s+(\S+)(?:\s+\S+){1,3}\s+\[",
    re.IGNORECASE,
)


@dataclass
class InstallTask:
    app_id: str
    name: str
    label: str
    commands: List[str]
    size_mb: Optional[float] = None
    depends_count: Optional[int] = None
    recommends_count: Optional[int] = None
    suggests_count: Optional[int] = None


@dataclass
class InstallResult:
    app_id: str
    name: str
    label: str
    success: bool
    returncode: Optional[int]
    message: str


def parse_download_progress(line):
    """Return the downloaded amount in decimal MB from an APT Get line."""
    result = parse_download_line(line)
    return result[0] if result else None


def parse_download_line(line):
    """Return ``(decimal_mb, package_name)`` for an APT Get line."""
    match = _APT_GET_SIZE.search(line or "")
    if not match:
        return None
    value = float(match.group(1).replace(",", ""))
    unit = match.group(2).lower()
    factors = {"b": 1 / 1_000_000, "kb": 1 / 1_000, "mb": 1, "gb": 1_000}
    package = _APT_GET_PACKAGE.search(line or "")
    return value * factors[unit], package.group(1) if package else ""


def check_data_permissions(data_dir) -> List[str]:
    directory = Path(data_dir)
    me = os.getuid()
    group = os.getgid()
    problems = []
    targets = [directory] + sorted(directory.glob("*.jsonl"))
    for path in targets:
        try:
            info = path.stat()
        except OSError as exc:
            problems.append(f"{path.name}: cannot be inspected ({exc})")
            continue
        if info.st_uid not in (0, me):
            problems.append(f"{path.name or path}: owned by another user")
        if info.st_mode & stat.S_IWOTH:
            problems.append(f"{path.name or path}: writable by everyone")
        if info.st_mode & stat.S_IWGRP and info.st_gid not in (0, group):
            problems.append(f"{path.name or path}: writable by another group")
    return problems


def apply_recommends(commands, manager, with_recommends):
    if with_recommends:
        return list(commands)
    adjusted = []
    for command in commands:
        if manager == "apt" and "install-recommends" not in command:
            command = _APT_INSTALL.sub(r"\1 --no-install-recommends", command)
        elif manager == "dnf" and "install_weak_deps" not in command and "--no-weak-deps" not in command:
            command = _DNF_INSTALL.sub(r"\1 --setopt=install_weak_deps=False", command)
        adjusted.append(command)
    return adjusted


def apply_custom_packages(commands, manager, packages):
    """Disable automatic weak packages and append the user's checked optional packages."""
    selected = []
    for package in packages or []:
        if isinstance(package, str) and re.match(r"^[A-Za-z0-9][A-Za-z0-9+._@:-]*$", package) and package not in selected:
            selected.append(package)
    adjusted = apply_recommends(commands, manager, False)
    if not selected:
        return adjusted
    suffix = " " + " ".join(shlex.quote(package) for package in selected)
    result = []
    for command in adjusted:
        is_install = (
            (manager == "apt" and _APT_INSTALL.search(command))
            or (manager == "dnf" and _DNF_INSTALL.search(command))
            or (manager == "pacman" and "pacman" in command and " -S" in command)
        )
        result.append(command + suffix if is_install else command)
    return result


def build_script(commands) -> str:
    joined = " && ".join(item.strip() for item in commands if item.strip())
    return "export DEBIAN_FRONTEND=noninteractive; " + joined


def order_tasks(tasks, mode="original", custom_ids=None):
    """Return tasks in the requested display/install order.

    Unknown sizes stay after known sizes in both size-based modes.
    """
    tasks = list(tasks)
    if mode == "small_first":
        return sorted(tasks, key=lambda task: (task.size_mb is None, task.size_mb or 0, task.name.lower()))
    if mode == "large_first":
        return sorted(tasks, key=lambda task: (task.size_mb is None, -(task.size_mb or 0), task.name.lower()))
    if mode == "custom" and custom_ids:
        positions = {app_id: index for index, app_id in enumerate(custom_ids)}
        return sorted(tasks, key=lambda task: (positions.get(task.app_id, len(positions)), task.name.lower()))
    return tasks


def privileged_argv(argv) -> List[str]:
    if os.geteuid() == 0:
        return list(argv)
    pkexec = shutil.which("pkexec")
    if pkexec is None:
        raise FileNotFoundError("pkexec is not installed")
    return [pkexec] + list(argv)


class SudoSession:
    """Authenticates once with sudo, then runs privileged commands without
    asking for the password again, for as long as the session stays open."""

    AUTH_REFRESH_SECONDS = 240

    def __init__(self, ask_password: Callable[[], Optional[str]]):
        self.ask_password = ask_password
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._authenticated = False

    def authenticate(self, password: Optional[str] = None) -> bool:
        if self._authenticated:
            return True
        if password is None:
            password = self.ask_password()
        if not password:
            return False
        result = subprocess.run(
            ["sudo", "-S", "-p", "", "-v"],
            input=password + "\n",
            text=True,
            capture_output=True,
        )
        if result.returncode != 0:
            return False
        self._authenticated = True
        self._stop.clear()
        threading.Thread(target=self._keepalive, daemon=True).start()
        return True

    def _keepalive(self):
        # The sudo timestamp expires after ~15 minutes; refresh it silently
        # so long installations never get stuck waiting for a password.
        while not self._stop.wait(self.AUTH_REFRESH_SECONDS):
            with self._lock:
                subprocess.run(["sudo", "-n", "-v"], capture_output=True)

    def privileged_argv(self, argv) -> List[str]:
        if os.geteuid() == 0:
            return list(argv)
        return ["sudo", "-n"] + list(argv)

    def close(self):
        self._stop.set()
        self._authenticated = False
        with self._lock:
            subprocess.run(["sudo", "-K"], capture_output=True)


_active_process = None
_process_lock = threading.Lock()
_cancel_requested = False


def cancel_current():
    """Ask the currently running privileged command to stop."""
    global _cancel_requested
    _cancel_requested = True
    with _process_lock:
        process = _active_process
    if process is not None and process.poll() is None:
        try:
            process.terminate()
        except OSError:
            pass


def cancel_requested() -> bool:
    return _cancel_requested


def _stream(argv, on_output) -> int:
    global _active_process
    with subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        bufsize=1,
    ) as process:
        with _process_lock:
            _active_process = process
        try:
            for line in process.stdout:
                on_output(line)
            process.wait()
            return process.returncode
        finally:
            with _process_lock:
                if _active_process is process:
                    _active_process = None


def _failure_message(code) -> str:
    if code in PKEXEC_CANCELLED:
        return "Authentication was cancelled or not authorized"
    if _cancel_requested:
        return "Cancelled by user"
    return f"Failed with exit code {code}"


def run_task(task: InstallTask, on_output: Callable[[str], None], wrap=privileged_argv) -> InstallResult:
    global _cancel_requested
    _cancel_requested = False
    script = build_script(task.commands)
    if not task.commands or not script.strip():
        return InstallResult(task.app_id, task.name, task.label, False, None, "No commands to run")
    try:
        code = _stream(wrap(["/bin/sh", "-c", script]), on_output)
    except (OSError, FileNotFoundError) as exc:
        return InstallResult(task.app_id, task.name, task.label, False, None, str(exc))
    if code == 0:
        return InstallResult(task.app_id, task.name, task.label, True, 0, "Installed")
    return InstallResult(task.app_id, task.name, task.label, False, code, _failure_message(code))


def run_batch(tasks, on_output, on_begin=None, on_result=None, wrap=privileged_argv, mode="sequential"):
    global _cancel_requested
    _cancel_requested = False
    tasks = list(tasks)
    results = {}
    runnable = []
    for index, task in enumerate(tasks):
        script = build_script(task.commands) if task.commands else ""
        if script.replace("export DEBIAN_FRONTEND=noninteractive;", "").strip():
            runnable.append((index, task, script))
        else:
            results[index] = InstallResult(task.app_id, task.name, task.label, False, None, "No commands to run")
            if on_result:
                on_result(results[index])
    if not runnable:
        return [results[index] for index in range(len(tasks))]

    if mode == "parallel":
        def run_one(item):
            index, task, _script = item
            if on_begin:
                on_begin(task)
            result = run_task(task, on_output, wrap=wrap)
            if on_result:
                on_result(result)
            return index, result

        with ThreadPoolExecutor(max_workers=len(runnable)) as executor:
            for index, result in executor.map(run_one, runnable):
                results[index] = result
        for position, (index, task, _script) in enumerate(runnable):
            if index not in results:
                results[index] = InstallResult(task.app_id, task.name, task.label, False, None, "Did not finish")
        return [results[index] for index in range(len(tasks))]

    prefix = f"@@SOFTHUB-{secrets.token_hex(6)}-"
    driver = (
        f"P='{prefix}'; i=0; for s in \"$@\"; do i=$((i+1)); "
        'printf "%sBEGIN %s\\n" "$P" "$i"; /bin/sh -c "$s"; '
        'printf "%sEND %s %s\\n" "$P" "$i" "$?"; done'
    )
    started = {"any": False}

    def finish(position, code):
        index, task, _ = runnable[position]
        if code == 0:
            result = InstallResult(task.app_id, task.name, task.label, True, 0, "Installed")
        else:
            result = InstallResult(task.app_id, task.name, task.label, False, code, _failure_message(code))
        results[index] = result
        if on_result:
            on_result(result)

    def handle(line):
        text = line.rstrip("\n")
        if text.startswith(prefix):
            parts = text[len(prefix):].split()
            try:
                position = int(parts[1]) - 1
                if parts[0] == "BEGIN" and 0 <= position < len(runnable):
                    started["any"] = True
                    if on_begin:
                        on_begin(runnable[position][1])
                    return
                if parts[0] == "END" and 0 <= position < len(runnable):
                    finish(position, int(parts[2]))
                    return
            except (IndexError, ValueError):
                pass
        on_output(line)

    try:
        code = _stream(wrap(["/bin/sh", "-c", driver, "softhub"] + [script for _, _, script in runnable]), handle)
    except (OSError, FileNotFoundError) as exc:
        code = None
        message = str(exc)
    else:
        message = ""
    if not message:
        if code in PKEXEC_CANCELLED and not started["any"]:
            message = "Authentication was cancelled or not authorized"
        elif _cancel_requested:
            message = "Cancelled by user"
        else:
            message = "Did not finish"
    for position, (index, task, _) in enumerate(runnable):
        if index not in results:
            results[index] = InstallResult(task.app_id, task.name, task.label, False, code, message)
            if on_result:
                on_result(results[index])
    return [results[index] for index in range(len(tasks))]
