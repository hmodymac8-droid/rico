"""The rice.toml manifest: what a rice is, what it needs, and which parts of the home folder it holds.

Reading uses tomllib (standard library). Writing uses a tiny writer for exactly this schema, so Rico needs no
third-party packages."""
from __future__ import annotations

import copy
import json
import re
import tomllib

from . import FORMAT
from .util import RicoError, safe_rel

# Every key a manifest can have, with its default. Unknown keys are kept (newer Rico versions may add some).
DEFAULTS: dict = {
    "rico": {"format": FORMAT},
    "rice": {
        "name": "", "id": "", "version": "1", "author": "", "description": "",
        "created": "",
        "auto": False,              # an automatic backup ("Before switching to ..."), not a rice the user made
        "screenshot": "",           # path inside the archive, e.g. screenshots/desktop.png
    },
    "target": {
        "desktops": ["kde"],        # kde | gnome | hyprland | sway | i3 | xfce | cinnamon | mate | generic
        "session": ["wayland", "x11"],
        "made_with": "",            # e.g. "KDE Plasma 6.8.4": informational
    },
    "files": {
        # Units are paths relative to the home folder; each one is a file or folder that is swapped as a whole.
        "replace": [],              # settings that belong to the rice: moved aside when switching to a rice without them
        "add": [],                  # assets (themes, icons, fonts, wallpapers): added, never removed by other rices
        "size": 0,                  # bytes before compression
    },
    "needs": {"packages": [], "flatpaks": []},
    "system": {
        "requires": [],             # absolute paths outside home the rice relies on (e.g. a KWin plugin): checked, not installed
        "note": "",                 # how to get them, in plain words
    },
    "hooks": {"enter": "", "exit": ""},       # shell scripts inside the archive (hooks/enter.sh), shown before they run
    "services": {"user": []},       # user systemd units turned on with this rice and off when leaving it
    "sigs": {},                     # unit -> quick fingerprint (util.signature): unchanged units aren't unpacked
}

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
UNIT_RE = re.compile(r"^[A-Za-z0-9@._:\\-]+\.(service|timer|socket|path|target)$")
PKG_RE = re.compile(r"^[A-Za-z0-9@._+:\-]+$")


def new() -> dict:
    return copy.deepcopy(DEFAULTS)


def normalize(d: dict) -> dict:
    """Fill in defaults and check every value; raises RicoError with a plain explanation for a broken manifest."""
    m = new()
    for table, values in d.items():
        if isinstance(values, dict):
            m.setdefault(table, {}).update(values)
        else:
            m[table] = values
    fmt = m["rico"].get("format", 1)
    if not isinstance(fmt, int) or fmt > FORMAT:
        raise RicoError(f"This rice was made by a newer version of Rico (format {fmt}). Update Rico to use it.")
    r = m["rice"]
    if not ID_RE.match(str(r.get("id", ""))):
        raise RicoError(f"The rice has an invalid id {r.get('id')!r} (only a-z, 0-9 and '-' are allowed).")
    if not str(r.get("name", "")).strip():
        r["name"] = r["id"]
    for key in ("replace", "add"):
        units = m["files"].get(key) or []
        if not isinstance(units, list) or not all(isinstance(u, str) and safe_rel(u) for u in units):
            raise RicoError(f"The rice lists unsafe file paths in files.{key}: it may try to write outside your "
                            f"home folder. Rico refuses to use it.")
    for u in m["services"].get("user") or []:
        if not UNIT_RE.match(u):
            raise RicoError(f"The rice lists an invalid service name: {u!r}.")
    for p in m["needs"].get("packages") or []:
        if not PKG_RE.match(p):
            raise RicoError(f"The rice lists an invalid package name: {p!r}.")
    for p in m["needs"].get("flatpaks") or []:
        if not PKG_RE.match(p):
            raise RicoError(f"The rice lists an invalid Flatpak id: {p!r}.")
    if not isinstance(m.get("sigs"), dict) or not all(isinstance(v, str) for v in m["sigs"].values()):
        m["sigs"] = {}
    for h in ("enter", "exit"):
        v = m["hooks"].get(h) or ""
        if v and not (safe_rel(v) and v.startswith("hooks/")):
            raise RicoError(f"The rice's {h} hook has an invalid path: {v!r}.")
    return m


def loads(text: str) -> dict:
    try:
        return normalize(tomllib.loads(text))
    except tomllib.TOMLDecodeError as e:
        raise RicoError(f"The rice's manifest (rice.toml) is broken: {e}") from None


# ---------------------------------------------------------------------------------------------------------- writing
def _value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)     # JSON string escapes are valid TOML basic-string escapes
    if isinstance(v, list):
        if not v:
            return "[]"
        items = [_value(x) for x in v]
        one_line = "[" + ", ".join(items) + "]"
        return one_line if len(one_line) <= 100 else "[\n" + "".join(f"    {i},\n" for i in items) + "]"
    raise TypeError(f"cannot write {type(v).__name__} to rice.toml")


def dumps(m: dict) -> str:
    out = []
    for table, values in m.items():
        out.append(f"[{table}]")
        for k, v in values.items():
            key = k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k, ensure_ascii=False)
            out.append(f"{key} = {_value(v)}")
        out.append("")
    return "\n".join(out)
