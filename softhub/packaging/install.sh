#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    printf '%s\n' "Please run this installer with sudo: sudo ./packaging/install.sh" >&2
    exit 1
fi

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="/opt/softhub"
ICON_SOURCE="${SOURCE_DIR}/share/icons/hicolor/256x256/apps/softhub.png"
DESKTOP_SOURCE="${SOURCE_DIR}/share/applications/io.github.softhub.desktop"

for required in softhub.py core data package_managers shortcuts ui assets; do
    if [[ ! -e "${SOURCE_DIR}/${required}" ]]; then
        printf 'Missing required project item: %s\n' "${required}" >&2
        exit 1
    fi
done

if [[ ! -f "${ICON_SOURCE}" || ! -f "${DESKTOP_SOURCE}" ]]; then
    printf '%s\n' "The desktop icon or desktop entry is missing." >&2
    exit 1
fi

install -d -m 0755 "${APP_DIR}"
for item in softhub.py core data package_managers shortcuts ui assets; do
    rm -rf "${APP_DIR:?}/${item}"
    cp -a "${SOURCE_DIR}/${item}" "${APP_DIR}/${item}"
done

find "${APP_DIR}" -type d -name __pycache__ -prune -exec rm -rf {} +
find "${APP_DIR}" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete

cat > /usr/local/bin/softhub <<'RUNNER'
#!/usr/bin/env bash
set -euo pipefail
cd /opt/softhub
exec /usr/bin/python3 /opt/softhub/softhub.py "$@"
RUNNER
chmod 0755 /usr/local/bin/softhub

install -Dm644 "${DESKTOP_SOURCE}" /usr/share/applications/io.github.softhub.desktop
install -Dm644 "${ICON_SOURCE}" /usr/share/icons/hicolor/256x256/apps/softhub.png

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor || true
fi

printf '%s\n' "SoftHub was installed. Launch it from the applications menu or run: softhub"
