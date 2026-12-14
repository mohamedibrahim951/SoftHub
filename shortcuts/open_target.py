import sys
from pathlib import Path


def _file_uri(path, gio_module):
    return gio_module.File.new_for_path(str(Path(path).expanduser().absolute())).get_uri()


def _launch(app_info, uri, context=None):
    if app_info is None:
        return False
    return bool(app_info.launch_uris([uri], context))


def _content_type(path, gio_module):
    target = Path(path).expanduser()
    if target.is_dir():
        return "inode/directory"
    sample = None
    try:
        with target.open("rb") as stream:
            sample = stream.read(8192)
    except OSError:
        pass
    try:
        guessed = gio_module.content_type_guess(str(target), sample)
        content_type = guessed[0] if isinstance(guessed, tuple) else guessed
    except Exception:
        content_type = None
    if not content_type or content_type == "application/octet-stream":
        return "text/plain"
    return content_type


def open_default(path, gio_module=None):
    if gio_module is None:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        gio_module = Gio
    uri = _file_uri(path, gio_module)
    content_type = _content_type(path, gio_module)
    app_info = gio_module.AppInfo.get_default_for_type(content_type, True)
    if app_info is None and content_type != "text/plain":
        app_info = gio_module.AppInfo.get_default_for_type("text/plain", True)
    if _launch(app_info, uri):
        return True
    if gio_module.AppInfo.launch_default_for_uri(uri, None):
        return True
    raise RuntimeError(f"No application could open: {path}")


def open_with_application(desktop_file, path, gio_module=None):
    if gio_module is None:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        gio_module = Gio
    app_info = None
    desktop_api = getattr(gio_module, "DesktopAppInfo", None)
    if desktop_api is not None:
        constructor = getattr(desktop_api, "new_from_filename", None)
        if constructor:
            app_info = constructor(str(Path(desktop_file).expanduser()))
        if app_info is None:
            app_id = Path(desktop_file).name
            app_info = desktop_api.new(app_id)
    if app_info is None:
        raise RuntimeError(f"Could not load desktop application: {desktop_file}")
    uri = _file_uri(path, gio_module)
    if not _launch(app_info, uri):
        raise RuntimeError(f"The selected application could not open: {path}")
    return True


def launch_desktop_file(desktop_file, gio_module=None):
    if gio_module is None:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        gio_module = Gio
    desktop_api = getattr(gio_module, "DesktopAppInfo", None)
    app_info = None
    if desktop_api is not None:
        constructor = getattr(desktop_api, "new_from_filename", None)
        if constructor:
            app_info = constructor(str(Path(desktop_file).expanduser()))
        if app_info is None:
            app_info = desktop_api.new(Path(desktop_file).name)
    if app_info is None or not app_info.launch([], None):
        raise RuntimeError(f"Could not launch desktop application: {desktop_file}")
    return True


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        raise SystemExit("Usage: open_target.py default PATH | app DESKTOP_FILE PATH | desktop DESKTOP_FILE")
    mode = args.pop(0)
    if mode == "default" and len(args) == 1:
        open_default(args[0])
    elif mode == "app" and len(args) == 2:
        open_with_application(args[0], args[1])
    elif mode == "desktop" and len(args) == 1:
        launch_desktop_file(args[0])
    else:
        raise SystemExit("Invalid arguments")


if __name__ == "__main__":
    main()
