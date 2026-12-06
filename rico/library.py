"""The library of saved rices (~/.local/share/rico/rices/<id>.rice): saving the current setup, listing, finding,
importing, exporting and deleting rices."""
from __future__ import annotations

import io
import os
import re
import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path

from . import manifest
from .archive import add_bytes, open_write, read_manifest_text
from .desktops import Desktop
from .util import (RicoError, drop_nested, home, human_size, now_text, rel_unit, rices_dir, run, signature, slugify,
                   stamp, tree_size)

KEEP_AUTO = 5           # automatic backups kept; older ones are deleted (snapshots keep their own history)


@dataclass
class Rice:
    path: Path
    m: dict

    @property
    def id(self) -> str:
        return self.m["rice"]["id"]

    @property
    def name(self) -> str:
        return self.m["rice"]["name"]

    @property
    def auto(self) -> bool:
        return bool(self.m["rice"].get("auto"))

    @property
    def units(self) -> list[str]:
        return list(self.m["files"]["replace"]) + list(self.m["files"]["add"])


def load(path: Path) -> Rice:
    return Rice(path, manifest.loads(read_manifest_text(path)))


def all_rices(include_auto: bool = True) -> list[Rice]:
    out = []
    d = rices_dir()
    if d.is_dir():
        for p in sorted(d.glob("*.rice")):
            try:
                r = load(p)
            except RicoError:
                continue
            if include_auto or not r.auto:
                out.append(r)
    return sorted(out, key=lambda r: (r.auto, r.m["rice"].get("created", "") if r.auto else r.name.lower()),
                  reverse=False)


def find(ref: str) -> Rice:
    """A rice by id, by name (any case), or a path to a .rice file."""
    p = Path(os.path.expanduser(ref))
    if ref.endswith(".rice") and p.is_file():
        return load(p)
    direct = rices_dir() / f"{ref}.rice"
    if direct.is_file():
        return load(direct)
    matches = [r for r in all_rices() if r.name.lower() == ref.lower() or r.id == slugify(ref)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise RicoError(f"No rice called {ref!r}. See your rices with: rico list")
    raise RicoError(f"More than one rice matches {ref!r}: " + ", ".join(r.id for r in matches))


# ---------------------------------------------------------------------------------------------------------- saving
def capture(desk: Desktop, name: str, *, rice_id: str | None = None, extras: list[str] = (),
            services: list[str] | None = None, hooks: dict | None = None, base: dict | None = None,
            auto: bool = False, screenshot: bool | Path = True, description: str = "", author: str = "",
            dest: Path | None = None) -> Rice:
    """Save the current setup as a rice.

    base: the manifest of the rice being re-saved; its extra paths, services, hooks and needs are kept."""
    h = home()
    rice_id = rice_id or slugify(name)
    m = manifest.new()
    if base:
        for t in ("needs", "system", "services", "target"):
            m[t] = dict(base.get(t, m[t]))
        m["rice"].update({k: base["rice"].get(k, "") for k in ("description", "author", "version")})
    replace, add = desk.capture_units()
    base_extras = [u for u in (base or {}).get("files", {}).get("replace", []) if u not in desk.replace_units()]
    for e in list(extras) + base_extras:
        u = rel_unit(e)
        if os.path.lexists(h / u):
            replace.append(u)
    # a unit inside another one is carried by the outer one; an asset inside a settings folder belongs to the settings
    replace = drop_nested(replace)
    add = [u for u in drop_nested(add) if not any(u == r or u.startswith(r + "/") for r in replace)]
    if services is None:
        services = (base or {}).get("services", {}).get("user") or detect_services(desk)
    m["services"]["user"] = sorted(set(services))
    m["rice"].update({"name": name, "id": rice_id, "created": now_text(), "auto": auto})
    if description:
        m["rice"]["description"] = description
    if author:
        m["rice"]["author"] = author
    m["target"]["desktops"] = [desk.id]
    m["target"]["made_with"] = desk.version()
    m["files"]["replace"], m["files"]["add"] = replace, add
    m["files"]["size"] = sum(tree_size(h / u) for u in replace + add)
    m["sigs"] = {u: signature(h, u, desk.skip) for u in replace + add}

    hook_texts = {}
    for which in ("enter", "exit"):
        text = (hooks or {}).get(which)
        if text:
            hook_texts[which] = text if text.endswith("\n") else text + "\n"
            m["hooks"][which] = f"hooks/{which}.sh"
        elif base and base.get("hooks", {}).get(which) and (hooks or {}).get(which) is None:
            m["hooks"][which] = base["hooks"][which]        # copied from the old file below
    # screenshot: True = take one now, False = none, a Path = use this picture (taken earlier, deleted after saving)
    shot = screenshot if isinstance(screenshot, Path) else (take_screenshot(desk) if screenshot else None)
    if shot:
        m["rice"]["screenshot"] = "screenshots/desktop.png"
    manifest.normalize(m)

    dest = dest or rices_dir() / f"{rice_id}.rice"
    old_hooks = _old_hooks(base, dest) if base else {}
    try:
        with open_write(dest) as tf:
            add_bytes(tf, "rice.toml", manifest.dumps(m).encode())
            # order matters: small things first, then units in manifest order (see archive.extract)
            for which, rel in m["hooks"].items():
                if not rel:
                    continue
                data = hook_texts[which].encode() if which in hook_texts else old_hooks.get(rel)
                if data is None:
                    raise RicoError(f"The {which} hook of the rice could not be found; save it again with --{which}-hook.")
                add_bytes(tf, rel, data, 0o755)
            if shot:
                tf.add(str(shot), arcname="screenshots/desktop.png")
            for u in replace + add:
                tf.inodes = {}          # hard links only within one unit: units can be unpacked on their own
                _add_unit(tf, h, u, desk)
    finally:
        if shot:
            shot.unlink(missing_ok=True)
    return Rice(dest, m)


HOME_MARK = b"@RICO_HOME@"
TEXT_MAX = 4 * 1024 * 1024


def mark_home(data: bytes, hs: str) -> bytes:
    """Replace the home folder's path (/home/you) in a text file with a placeholder; put back by unmark_home when the
    rice is applied, as the home folder of whoever uses it. Binary files are left alone."""
    hb = hs.encode()
    if hb not in data:
        return data
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return re.sub(re.escape(hb) + rb"(?=[/\"'\s,;:)\]}<>]|$)", HOME_MARK, data)


def _add_unit(tf: tarfile.TarFile, h: Path, unit: str, desk: Desktop) -> None:
    hs = str(h)
    root = h / unit
    if desk.skip(unit):
        return
    paths = [root]
    if root.is_dir() and not root.is_symlink():
        for dirpath, dirnames, filenames in os.walk(root):
            reldir = os.path.relpath(dirpath, hs)
            dirnames[:] = sorted(d for d in dirnames if not desk.skip(f"{reldir}/{d}"))
            paths += [Path(dirpath) / n for n in sorted(dirnames + filenames)]
    for p in paths:
        rel = p.relative_to(h).as_posix()
        if desk.skip(rel):
            continue
        try:
            info = tf.gettarinfo(str(p), arcname=f"files/{rel}")
        except OSError:
            continue                                            # vanished while saving
        if info is None or not (info.isreg() or info.isdir() or info.issym() or info.islnk()):
            continue                                            # sockets, fifos, devices
        if info.issym() and info.linkname.startswith(hs + "/"):
            # Absolute links into the home folder (/home/you/...) would break for another user or on another machine:
            # store them relative to the link's own folder.
            info.linkname = os.path.relpath(info.linkname[len(hs) + 1:], os.path.dirname(rel) or ".")
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        if not info.isreg():
            tf.addfile(info)
            continue
        try:
            if info.size <= TEXT_MAX:
                data = p.read_bytes()
                marked = mark_home(data, hs)
                info.size = len(marked)
                tf.addfile(info, io.BytesIO(marked))
            else:
                with open(p, "rb") as f:
                    tf.addfile(info, f)
        except OSError:
            continue


def _old_hooks(base: dict, path: Path) -> dict:
    """Hook scripts of the rice file being replaced, so re-saving keeps them."""
    wanted = {v for v in base.get("hooks", {}).values() if v}
    if not wanted or not path.is_file():
        return {}
    from .archive import open_read
    out = {}
    with open_read(path) as tf:
        for mem in tf:
            if mem.name in wanted and mem.isfile():
                out[mem.name] = tf.extractfile(mem).read()
    return out


def detect_services(desk: Desktop) -> list[str]:
    """User services the desktop session starts from the home folder (e.g. a custom bar): they belong to the look."""
    base = home() / ".config/systemd/user"
    out = []
    for t in desk.service_targets():
        d = base / f"{t}.wants"
        if d.is_dir():
            out += [p.name for p in d.iterdir() if p.name.endswith(".service")]
    return sorted(set(out))


def take_screenshot(desk: Desktop) -> Path | None:
    if os.environ.get("RICO_NO_SCREENSHOT") or not desk.running() or not shutil.which("spectacle"):
        return None
    out = rices_dir() / f".shot-{os.getpid()}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    r = run(["spectacle", "-b", "-n", "-f", "-o", str(out)], timeout=20)
    return out if r.returncode == 0 and out.is_file() and out.stat().st_size > 0 else None


def prune_auto() -> list[str]:
    autos = sorted((r for r in all_rices() if r.auto), key=lambda r: r.path.stat().st_mtime, reverse=True)
    gone = []
    for r in autos[KEEP_AUTO:]:
        r.path.unlink(missing_ok=True)
        gone.append(r.id)
    return gone


def auto_id(reason: str) -> str:
    return f"auto-{stamp()}-{slugify(reason)[:24]}".strip("-")


# ---------------------------------------------------------------------------------------------------------- sharing
def import_file(src: Path, replace: bool = False) -> Rice:
    r = load(src)                                       # validates the manifest
    from .archive import extract
    import tempfile
    with tempfile.TemporaryDirectory(dir=rices_dir().parent if rices_dir().parent.exists() else None) as tmp:
        extract(src, Path(tmp))                         # validates every entry: refuse damaged / unsafe files now
    dest = rices_dir() / f"{r.id}.rice"
    if dest.exists() and not replace:
        raise RicoError(f"You already have a rice with the id {r.id!r}. Use --replace to overwrite it.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return load(dest)


def export(r: Rice, dest: Path) -> Path:
    if dest.is_dir():
        dest = dest / f"{r.id}.rice"
    shutil.copyfile(r.path, dest)
    return dest


def describe_size(r: Rice) -> str:
    return f"{human_size(r.path.stat().st_size)} (unpacked {human_size(r.m['files'].get('size', 0))})"
