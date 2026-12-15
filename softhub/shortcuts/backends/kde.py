import shutil
import subprocess


def available():
    return bool(shutil.which("systemsettings") or shutil.which("kcmshell6"))


def open_settings():
    command = shutil.which("kcmshell6") or shutil.which("systemsettings")
    if not command:
        raise RuntimeError("KDE System Settings was not found.")
    args = [command, "kcm_keys"] if PathLike(command) else [command]
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def PathLike(value):
    return value.endswith("kcmshell6")


def add(name, command, accelerator):
    raise RuntimeError("Automatic KDE shortcut editing is not enabled yet. Open KDE System Settings → Shortcuts to assign it.")


def remove(backend_id):
    raise RuntimeError("Remove this shortcut from KDE System Settings → Shortcuts.")
