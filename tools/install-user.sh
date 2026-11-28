#!/usr/bin/env bash
# Install Open8BitDo for the current user from this checkout (no root needed):
#   ~/.local/bin/open8bitdo, open8bitdo-gui                    commands (running the code in this checkout)
#   ~/.local/share/applications/open8bitdo.desktop             app-menu entry
#   ~/.local/share/icons/hicolor/scalable/apps/open8bitdo.svg  icon
#
#   tools/install-user.sh            install
#   tools/install-user.sh --remove   undo (your backups in ~/.local/state/open8bitdo stay)
#
# Device access: Steam's udev rules (package steam-devices / steam) already cover 8BitDo controllers. Without them,
# add packaging/70-open8bitdo.rules once (needs sudo, see the README).
# (For a system-wide install use the PKGBUILD in packaging/ instead; don't use both.)
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
BIN=${XDG_BIN_HOME:-$HOME/.local/bin}
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
APPS=$DATA/applications
ICONS=$DATA/icons/hicolor/scalable/apps

if [[ ${1:-} == --remove ]]; then
    pkill -u "$USER" -f "python3 -m open8bitdo.gui" 2>/dev/null || true
    rm -f "$BIN"/open8bitdo{,-gui} "$APPS/open8bitdo.desktop" "$ICONS/open8bitdo.svg"
    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
    echo "removed. Kept: your backups in ~/.local/state/open8bitdo. Device access rule, if you added it:"
    echo "    sudo rm /etc/udev/rules.d/70-open8bitdo.rules"
    exit 0
fi

missing=()
python3 -c "import hid" 2>/dev/null || missing+=(python-hidapi)
python3 -c "import PySide6" 2>/dev/null || missing+=(pyside6)
if (( ${#missing[@]} )); then
    echo "missing packages: ${missing[*]}"
    echo "    sudo pacman -S --needed ${missing[*]}"
    exit 1
fi

mkdir -p "$BIN" "$APPS" "$ICONS"
for name in open8bitdo open8bitdo-gui; do
    module=open8bitdo
    [[ $name == open8bitdo-gui ]] && module=open8bitdo.gui
    printf '#!/bin/sh\nPYTHONPATH=%q exec python3 -m %s "$@"\n' "$REPO" "$module" > "$BIN/$name"
    chmod +x "$BIN/$name"
done
install -m644 "$REPO/open8bitdo/gui/open8bitdo.svg" "$ICONS/open8bitdo.svg"
# Icon by file path: Plasma's icon cache may not know an icon newly added to ~/.local/share/icons
sed -e "s|^Exec=open8bitdo-gui|Exec=$BIN/open8bitdo-gui|" -e "s|^Icon=open8bitdo$|Icon=$ICONS/open8bitdo.svg|" \
    "$REPO/packaging/open8bitdo.desktop" > "$APPS/open8bitdo.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
echo "installed: $BIN/open8bitdo, $BIN/open8bitdo-gui, app-menu entry \"Open8BitDo\""
case ":$PATH:" in *":$BIN:"*) ;; *) echo "note: $BIN is not on your PATH" ;; esac

if ! grep -qsi '2dc8' /etc/udev/rules.d/*.rules /usr/lib/udev/rules.d/*.rules; then
    echo "next: give your user access to the controller (once, needs sudo), then replug it:"
    echo "    sudo install -Dm644 $REPO/packaging/70-open8bitdo.rules /etc/udev/rules.d/70-open8bitdo.rules"
    echo "    sudo udevadm control --reload && sudo udevadm trigger"
fi
