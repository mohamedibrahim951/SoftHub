#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    printf '%s\n' "Please run this uninstaller with sudo: sudo ./packaging/uninstall.sh" >&2
    exit 1
fi

rm -rf /opt/softhub
rm -f /usr/local/bin/softhub
rm -f /usr/share/applications/io.github.softhub.desktop
rm -f /usr/share/icons/hicolor/256x256/apps/softhub.png

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor || true
fi

printf '%s\n' "SoftHub was removed. User preferences in ~/.config/softhub were left untouched."
