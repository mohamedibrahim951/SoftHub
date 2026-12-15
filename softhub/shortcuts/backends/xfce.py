import subprocess

CHANNEL = "xfce4-keyboard-shortcuts"


def _path(accelerator):
    value = accelerator.replace("<Control>", "<Ctrl>")
    return "/commands/custom/" + value


def add(name, command, accelerator):
    path = _path(accelerator)
    check = subprocess.run(
        ["xfconf-query", "-c", CHANNEL, "-p", path],
        capture_output=True,
        text=True,
    )
    if check.returncode == 0:
        raise RuntimeError("This keyboard shortcut is already assigned in Xfce.")
    result = subprocess.run(
        ["xfconf-query", "-c", CHANNEL, "--create", "-t", "string", "-p", path, "-s", command],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "Xfce could not save the shortcut.").strip())
    return path


def remove(backend_id):
    result = subprocess.run(
        ["xfconf-query", "-c", CHANNEL, "-p", backend_id, "-r"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 and "Property does not exist" not in (result.stderr or ""):
        raise RuntimeError((result.stderr or result.stdout or "Xfce could not remove the shortcut.").strip())


def available():
    result = subprocess.run(["xfconf-query", "-c", CHANNEL, "-l"], capture_output=True, text=True)
    return result.returncode == 0
