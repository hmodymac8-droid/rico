"""Small helpers shared by every part of Rico: where things live, running commands, JSON state, sizes."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path


class RicoError(Exception):
    """An error meant for the user: the message is shown as-is, without a traceback, so it must be plain language."""


# ---------------------------------------------------------------------------------------------------------- locations
def home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def _xdg(var: str, default: str) -> Path:
    v = os.environ.get(var)
    return Path(v) if v and os.path.isabs(v) else home() / default


def data_dir() -> Path:
    """The library of saved rices lives here."""
    return _xdg("XDG_DATA_HOME", ".local/share") / "rico"


def state_dir() -> Path:
    """Current rice, history, and the switch in progress (if any)."""
    return _xdg("XDG_STATE_HOME", ".local/state") / "rico"


def rices_dir() -> Path:
    return data_dir() / "rices"


# ---------------------------------------------------------------------------------------------------------- paths
_TOO_BROAD = {"", ".", ".config", ".local", ".local/share", ".local/state", ".cache", ".var", ".var/app"}


def rel_unit(path: str | Path) -> str:
    """Turn a user-given path (absolute, ~/..., or relative to home) into a clean path relative to home.

    Refuses paths outside the home folder and folders so broad that taking them over would sweep up unrelated programs."""
    p = Path(os.path.expanduser(str(path)))
    if not p.is_absolute():
        p = home() / p
    p = Path(os.path.normpath(p))
    try:
        rel = p.relative_to(home())
    except ValueError:
        raise RicoError(f"{path} is outside your home folder. Rices can only hold files from your home folder.") from None
    s = rel.as_posix()
    if s in _TOO_BROAD or s.startswith(".."):
        raise RicoError(f"{path} is too broad: it holds settings of many unrelated programs. Pick the specific folder "
                        f"of the program, for example ~/.config/<program>.")
    return s


def safe_rel(s: str) -> bool:
    """True for a relative path that stays inside the folder it is relative to (no '..', not absolute, not empty)."""
    if not s or s.startswith("/") or "\\" in s:
        return False
    parts = s.split("/")
    return all(p not in ("", ".", "..") for p in parts)


def drop_nested(units: list[str]) -> list[str]:
    """Remove units that sit inside another unit of the list (the outer one already carries them); keeps order."""
    out = []
    for u in sorted(set(units), key=lambda x: (x.count("/"), x)):
        if not any(u == o or u.startswith(o + "/") for o in out):
            out.append(u)
    return sorted(out)


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:48].strip("-") or "rice"


def stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def tree_size(p: Path) -> int:
    """Bytes a file or folder takes; symlinks count as the link itself, never what they point to."""
    try:
        if p.is_symlink() or p.is_file():
            return p.lstat().st_size
    except OSError:
        return 0
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


# ---------------------------------------------------------------------------------------------------------- moving
def move(src: Path, dst: Path) -> None:
    """Move a file, folder or symlink (never follows the link), creating the destination's parent folders."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dst)
    except OSError:
        shutil.move(str(src), str(dst))     # different file system: copy + delete


def remove(p: Path) -> None:
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.exists():
        shutil.rmtree(p)


# ---------------------------------------------------------------------------------------------------------- state
def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def write_json(p: Path, obj) -> None:
    """Write JSON atomically: a crash or power loss leaves the old file or the new one, never half of one."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


# ---------------------------------------------------------------------------------------------------------- commands
def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def run(cmd: list[str], timeout: float | None = 60, **kw) -> subprocess.CompletedProcess:
    """Run a command and capture its output; never raises for a failing command (check .returncode)."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def user_process_running(*names: str) -> bool:
    uid = str(os.getuid())
    for n in names:
        if run(["pgrep", "-u", uid, "-x", n], timeout=5).returncode == 0:
            return True
    return False


def signature(h: Path, unit: str, skip=lambda rel: False) -> str:
    """A quick fingerprint of a file or folder in the home folder: names, types, sizes, modification times (whole
    seconds, as a .rice keeps them) and link targets; contents are not read. Equal fingerprints = nothing to unpack.
    Links into the home folder count in their relative form, the way a rice stores them."""
    import hashlib
    hs, d = str(h), hashlib.blake2b(digest_size=16)
    root = h / unit

    def entry(path: str, rel: str) -> None:
        if skip(rel):
            return
        st = os.lstat(path)
        if os.path.islink(path):
            t = os.readlink(path)
            if t.startswith(hs + "/"):
                t = os.path.relpath(t[len(hs) + 1:], os.path.dirname(rel) or ".")
            d.update(f"L {rel} {t}\n".encode())
        elif os.path.isdir(path):
            d.update(f"D {rel}\n".encode())
        elif os.path.isfile(path):
            d.update(f"F {rel} {st.st_size} {int(st.st_mtime)}\n".encode())
    if not os.path.lexists(root):
        return ""
    entry(str(root), unit)
    if root.is_dir() and not root.is_symlink():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            reldir = os.path.relpath(dirpath, hs)
            for n in sorted(dirnames + filenames):
                entry(os.path.join(dirpath, n), f"{reldir}/{n}")
    return d.hexdigest()
