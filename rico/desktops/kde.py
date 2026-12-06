"""KDE Plasma 6 (Wayland and X11).

Plasma writes its settings when it closes, so a switch can't be applied while Plasma runs: Rico stages it and
applies it at the next login from a Plasma "env" script, which startplasma runs before KWin and plasmashell start."""
from __future__ import annotations

import configparser
import os
import re
from pathlib import Path

from ..util import home, run, have, user_process_running, tree_size
from .base import Desktop

# Settings: each rice decides these. Paths relative to the home folder.
REPLACE = [
    ".config/kdeglobals", ".config/kwinrc", ".config/kwinrulesrc", ".config/kwinscriptsrc",
    ".config/plasma-org.kde.plasma.desktop-appletsrc", ".config/plasmashellrc", ".config/plasmarc",
    ".config/kcminputrc", ".config/kscreenlockerrc", ".config/ksplashrc", ".config/klaunchrc",
    ".config/kglobalshortcutsrc", ".config/khotkeysrc", ".config/kdedefaults",
    ".config/breezerc", ".config/darklyrc", ".config/lightlyrc", ".config/klassy", ".config/oxygenrc",
    ".config/Kvantum", ".config/qt5ct", ".config/qt6ct", ".config/konsolerc",
    ".config/gtk-3.0/settings.ini", ".config/gtk-3.0/gtk.css", ".config/gtk-3.0/colors.css",
    ".config/gtk-4.0/settings.ini", ".config/gtk-4.0/gtk.css", ".config/gtk-4.0/colors.css",
    ".config/gtkrc", ".config/gtkrc-2.0", ".gtkrc-2.0", ".config/xsettingsd/xsettingsd.conf",
    ".config/autostart", ".config/plasma-workspace/env", ".config/plasma-workspace/shutdown",
]
# Asset folders: their entries (at the given depth) are added, never removed when another rice is applied.
ADD_DIRS = {
    ".local/share/plasma": 2,           # plasmoids/<id>, desktoptheme/<name>, look-and-feel/<name>, wallpapers/<id>
    ".local/share/color-schemes": 1,
    ".local/share/aurorae": 2,          # aurorae/themes/<name>
    ".local/share/konsole": 1,
    ".local/share/kwin": 2,             # kwin/scripts/<id>, kwin/effects/<id>
    ".local/share/wallpapers": 1,
    ".local/share/fonts": 1,
    ".fonts": 1,
}
ICON_ROOTS = [".local/share/icons", ".icons"]
THEME_ROOTS = [".local/share/themes", ".themes"]
MEDIA = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".jxl", ".bmp", ".gif", ".svg", ".svgz", ".mp4", ".webm", ".mkv", ".mov"}
MAX_REFERENCED = 300 * 1024 * 1024      # a referenced wallpaper file or folder bigger than this is left out
HOOK_NAME = "rico-apply.sh"

# Plain-language names, so people who never opened ~/.config understand what a switch changes.
NAMES = {
    ".config/kdeglobals": "Colours, fonts and icon theme",
    ".config/kwinrc": "Window manager and effects",
    ".config/kwinrulesrc": "Window rules",
    ".config/kwinscriptsrc": "Window manager scripts",
    ".config/plasma-org.kde.plasma.desktop-appletsrc": "Panels, widgets and wallpaper",
    ".config/plasmashellrc": "Panel sizes and positions",
    ".config/plasmarc": "Plasma style",
    ".config/kcminputrc": "Mouse cursor",
    ".config/kscreenlockerrc": "Lock screen",
    ".config/ksplashrc": "Splash screen",
    ".config/klaunchrc": "App launch feedback",
    ".config/kglobalshortcutsrc": "Keyboard shortcuts",
    ".config/khotkeysrc": "Custom shortcuts",
    ".config/kdedefaults": "Global theme defaults",
    ".config/Kvantum": "Kvantum app style",
    ".config/qt5ct": "Qt app style (qt5ct)",
    ".config/qt6ct": "Qt app style (qt6ct)",
    ".config/konsolerc": "Terminal (Konsole) settings",
    ".config/autostart": "Programs that start at login",
    ".config/plasma-workspace/env": "Startup scripts",
    ".config/plasma-workspace/shutdown": "Logout scripts",
    ".config/xsettingsd/xsettingsd.conf": "Look of GTK apps",
    ".config/gtkrc": "Look of GTK apps", ".config/gtkrc-2.0": "Look of GTK apps", ".gtkrc-2.0": "Look of GTK apps",
}
PREFIXES = [
    (".local/share/icons/", "Icon or cursor theme"), (".icons/", "Icon or cursor theme"),
    (".local/share/themes/", "GTK theme"), (".themes/", "GTK theme"),
    (".local/share/color-schemes/", "Colour scheme"),
    (".local/share/plasma/desktoptheme/", "Plasma style"),
    (".local/share/plasma/look-and-feel/", "Global theme"),
    (".local/share/plasma/plasmoids/", "Widget"),
    (".local/share/plasma/wallpapers/", "Wallpaper plugin"),
    (".local/share/plasma/shells/", "Plasma shell"),
    (".local/share/aurorae/themes/", "Window decoration"),
    (".local/share/konsole/", "Terminal profile"),
    (".local/share/kwin/scripts/", "Window manager script"),
    (".local/share/kwin/effects/", "Window effect"),
    (".local/share/wallpapers/", "Wallpaper"),
    (".local/share/fonts/", "Font"), (".fonts/", "Font"),
]


def _ini(path: Path, section: str, key: str) -> str:
    cp = configparser.ConfigParser(strict=False, interpolation=None, delimiters=("=",), comment_prefixes=("#", ";"))
    cp.optionxform = str
    try:
        cp.read(path, encoding="utf-8")
        return cp.get(section, key, fallback="").strip()
    except (configparser.Error, OSError, UnicodeDecodeError):
        return ""


class KDE(Desktop):
    id = "kde"
    name = "KDE Plasma"

    @classmethod
    def matches_session(cls, xdg_current_desktop: str) -> bool:
        return "KDE" in xdg_current_desktop.split(":")

    @classmethod
    def installed(cls) -> bool:
        return have("plasmashell") or have("startplasma-wayland") or have("startplasma-x11")

    def version(self) -> str:
        out = run(["plasmashell", "--version"], timeout=10).stdout.strip()
        m = re.search(r"(\d+\.\d+(?:\.\d+)?)", out)
        return f"KDE Plasma {m.group(1)}" if m else ""

    def running(self) -> bool:
        return user_process_running("plasmashell", "kwin_wayland", "kwin_x11", "ksmserver", "startplasma-wayland",
                                    "startplasma-x11", "plasma_session")

    def replace_units(self) -> list[str]:
        return list(REPLACE)

    def skip(self, rel: str) -> bool:
        name = rel.rsplit("/", 1)[-1]
        return super().skip(rel) or ((rel.startswith(".config/autostart/") or rel.startswith(".config/plasma-workspace/env/"))
                and name.startswith("rico-"))

    # ------------------------------------------------------------------------------------------------ capture
    def capture_units(self) -> tuple[list[str], list[str]]:
        h = home()
        replace = [u for u in REPLACE if os.path.lexists(h / u)]
        add: list[str] = []
        for d, depth in ADD_DIRS.items():
            add += _entries(h, d, depth)
        add += self._themes(h)
        add += self._referenced(h, replace)
        return replace, sorted(set(add))

    def _themes(self, h: Path) -> list[str]:
        """Icon, cursor and GTK themes the current setup uses, if they live in the home folder: only those, not every
        theme installed (icon themes are often 100+ MB each)."""
        cfg = h / ".config"
        icons = {_ini(cfg / "kdeglobals", "Icons", "Theme"), _ini(cfg / "kcminputrc", "Mouse", "cursorTheme"), "default"}
        gtk = set()
        for v in ("gtk-3.0", "gtk-4.0"):
            ini = cfg / v / "settings.ini"
            icons |= {_ini(ini, "Settings", "gtk-icon-theme-name"), _ini(ini, "Settings", "gtk-cursor-theme-name")}
            gtk.add(_ini(ini, "Settings", "gtk-theme-name"))
        found: list[str] = []
        todo = [i for i in icons if i]
        seen = set()
        while todo:
            name = todo.pop()
            if name in seen or "/" in name:
                continue
            seen.add(name)
            for root in ICON_ROOTS:
                t = h / root / name
                if not t.is_dir():
                    continue
                found.append(f"{root}/{name}")
                todo += [x.strip() for x in _ini(t / "index.theme", "Icon Theme", "Inherits").split(",") if x.strip()]
                todo += _link_targets(t, h, ICON_ROOTS)       # e.g. a recoloured theme made of links into Papirus
        for name in gtk:
            for root in THEME_ROOTS:
                if name and "/" not in name and (h / root / name).is_dir():
                    found.append(f"{root}/{name}")
        return found

    def _referenced(self, h: Path, replace: list[str]) -> list[str]:
        """Wallpapers and other pictures the settings point to anywhere in the home folder (e.g. ~/Pictures/x.jpg)."""
        pat = re.compile(r"(?:file://)?(" + re.escape(str(h)) + r"/[^\n\"',;=]+)")
        out = []
        for u in replace:
            p = h / u
            if not p.is_file() or p.stat().st_size > 2 * 1024 * 1024:
                continue
            try:
                text = p.read_text(errors="replace")
            except OSError:
                continue
            for m in pat.finditer(text):
                target = Path(m.group(1).strip().rstrip("/"))
                try:
                    rel = target.relative_to(h).as_posix()
                except ValueError:
                    continue
                if not target.exists() or rel.startswith(".local/state/rico") or rel.count("/") < 1:
                    continue
                if target.is_file() and target.suffix.lower() not in MEDIA:
                    continue
                if tree_size(target) <= MAX_REFERENCED:
                    out.append(rel)
        return out

    # ------------------------------------------------------------------------------------------------ login hook
    def login_hook_path(self) -> Path:
        return home() / ".config/plasma-workspace/env" / HOOK_NAME

    def install_login_hook(self, command: list[str]) -> Path:
        # startplasma *sources* this file (sh), so it must never call 'exit' and must not fail.
        cmd = " ".join("'" + c.replace("'", "'\\''") + "'" for c in command)
        p = self.login_hook_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            "# Rico: finishes a desktop switch at login, before Plasma starts. Removes itself when done.\n"
            "# Safe to delete: the switch then simply doesn't happen (see: rico status).\n"
            f"{cmd} >/dev/null 2>&1 || true\n"
            f"rm -f '{p}'\n")
        return p

    def remove_login_hook(self) -> None:
        self.login_hook_path().unlink(missing_ok=True)

    def service_targets(self) -> list[str]:
        return ["graphical-session.target", "plasma-workspace.target", "plasma-core.target"]

    def describe(self, unit: str) -> str:
        if unit in NAMES:
            return NAMES[unit]
        if unit.startswith(".config/gtk-"):
            return "Look of GTK apps (" + unit.split("/")[1] + ")"
        for rc in ("breezerc", "darklyrc", "lightlyrc", "oxygenrc", "klassy"):
            if unit == f".config/{rc}":
                return f"Window and app style details ({rc.removesuffix('rc').capitalize()})"
        for prefix, label in PREFIXES:
            if unit.startswith(prefix):
                name = unit[len(prefix):]
                for ext in (".colors", ".profile", ".colorscheme", ".ttf", ".otf"):
                    name = name.removesuffix(ext)
                return f"{label}: {name}"
        if unit.startswith(".config/") and unit.count("/") == 1:
            return f"Settings of {unit.split('/')[1]}"
        return "~/" + unit


def _entries(h: Path, d: str, depth: int) -> list[str]:
    base = h / d
    if not base.is_dir() or base.is_symlink():
        return []
    level = [base]
    for _ in range(depth - 1):
        level = [c for p in level for c in sorted(p.iterdir()) if c.is_dir() and not c.is_symlink()]
    out = []
    for p in level:
        for c in sorted(p.iterdir()):
            out.append(c.relative_to(h).as_posix())
    return out


def _link_targets(theme: Path, h: Path, roots: list[str]) -> list[str]:
    """Names of other themes (in the home folder) that this theme's symlinks point into."""
    names = set()
    root_dirs = [(h / r).resolve() for r in roots]
    for dirpath, dirnames, filenames in os.walk(theme):
        for n in dirnames + filenames:
            p = os.path.join(dirpath, n)
            if not os.path.islink(p):
                continue
            t = Path(os.path.normpath(os.path.join(dirpath, os.readlink(p))))
            for r in root_dirs:
                try:
                    first = t.relative_to(r).parts[0]
                except (ValueError, IndexError):
                    continue
                if first != theme.name:
                    names.add(first)
        if len(names) > 20:
            break
    return sorted(names)
