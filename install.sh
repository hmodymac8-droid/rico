#!/bin/sh
# Install Rico for your user only (no admin password needed):
#   ./install.sh              install or update
#   ./install.sh --uninstall  remove Rico itself (your saved rices in ~/.local/share/rico/rices are kept)
set -eu
APP="${XDG_DATA_HOME:-$HOME/.local/share}/rico/app"
BIN="$HOME/.local/bin/rico"
DESKTOP="${XDG_DATA_HOME:-$HOME/.local/share}/applications/rico.desktop"
cd "$(dirname "$0")"

if [ "$(id -u)" = 0 ]; then echo "Run this as yourself, not with sudo."; exit 1; fi

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf "$APP" "$BIN" "$DESKTOP"
    echo "Rico removed. Your rices are still in ${XDG_DATA_HOME:-$HOME/.local/share}/rico/rices."
    exit 0
fi

PY="$(command -v python3 || true)"
[ -n "$PY" ] || { echo "Rico needs Python 3.11 or newer (package: python3)."; exit 1; }
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Rico needs Python 3.11 or newer; you have $("$PY" --version)."; exit 1; }
"$PY" -c 'import compression.zstd' 2>/dev/null || command -v zstd >/dev/null || { echo "Rico needs zstd (package: zstd)."; exit 1; }

rm -rf "$APP.new"; mkdir -p "$APP.new"
cp -r rico "$APP.new/"
find "$APP.new" -name __pycache__ -prune -exec rm -rf {} +
rm -rf "$APP"; mv "$APP.new" "$APP"
mkdir -p "$(dirname "$BIN")"
cat > "$BIN" <<LAUNCH
#!/bin/sh
PYTHONPATH="$APP" exec "$PY" -P -m rico "\$@"
LAUNCH
chmod 755 "$BIN"
mkdir -p "$(dirname "$DESKTOP")"
cat > "$DESKTOP" <<ENTRY
[Desktop Entry]
Type=Application
Name=Rico
GenericName=Desktop Setups
Comment=Save, switch and undo whole desktop setups (rices)
Exec=$BIN gui
Icon=preferences-desktop-theme-global
Categories=Settings;DesktopSettings;Qt;
Keywords=rice;theme;dotfiles;setup;look;
ENTRY
"$PY" -c 'import PySide6' 2>/dev/null || echo "Note: the Rico window needs PySide6 (Fedora: python3-pyside6, Debian/Ubuntu: python3-pyside6.qtquick, Arch: pyside6). The rico command works without it."
echo "Rico $("$BIN" --version | cut -d' ' -f2) installed: $BIN"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Add ~/.local/bin to your PATH to use the 'rico' command.";; esac
echo "Start with:  rico save \"My setup\""
