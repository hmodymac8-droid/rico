"""Reading and writing .rice files (a zstd-compressed tar archive).

Layout inside the archive:
    rice.toml                 the manifest, always the first member (so listing rices reads only a few bytes)
    files/<unit>              the captured files, paths relative to the home folder
    hooks/enter.sh, exit.sh   optional
    screenshots/...           optional

Extraction is strict: only those top-level names, no absolute paths, no '..', no device files, no hard links that
point outside files/, and nothing may be written through a symlink to a place outside the destination."""
from __future__ import annotations

import io
import os
import subprocess
import tarfile
from contextlib import contextmanager
from pathlib import Path

from .util import RicoError, have, safe_rel

try:                                    # Python 3.14+ ships zstd; older versions use the zstd command
    from compression import zstd as _zstd  # noqa: F401
    _NATIVE = True
except ImportError:
    _NATIVE = False

TOP = ("rice.toml", "files/", "hooks/", "screenshots/")
LEVEL = 6                               # zstd level: good ratio, still fast


def _need_zstd():
    if not _NATIVE and not have("zstd"):
        raise RicoError("Rico needs zstd to read and write rice files. Install the 'zstd' package.")


@contextmanager
def open_write(path: Path):
    """Write a new archive. It appears at `path` only when complete (written to a .part file, then renamed)."""
    _need_zstd()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    try:
        if _NATIVE:
            with tarfile.open(tmp, "w:zst", level=LEVEL) as tf:
                yield tf
        else:
            with open(tmp, "wb") as out:
                proc = subprocess.Popen(["zstd", "-q", f"-{LEVEL}", "-T0", "-c"], stdin=subprocess.PIPE, stdout=out)
                try:
                    with tarfile.open(fileobj=proc.stdin, mode="w|") as tf:
                        yield tf
                finally:
                    proc.stdin.close()
                    if proc.wait() != 0:
                        raise RicoError("Compressing the rice failed (zstd).")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


@contextmanager
def open_read(path: Path):
    """Open an archive for one pass from start to end (streaming: works with the zstd command too)."""
    _need_zstd()
    try:
        if _NATIVE:
            with tarfile.open(path, "r|zst") as tf:
                yield tf
        else:
            with open(path, "rb") as src:
                proc = subprocess.Popen(["zstd", "-q", "-d", "-c"], stdin=src, stdout=subprocess.PIPE)
                try:
                    with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
                        yield tf
                finally:
                    proc.stdout.close()
                    proc.wait()
    except (tarfile.TarError, EOFError, OSError) as e:
        if isinstance(e, FileNotFoundError):
            raise RicoError(f"{path} does not exist.") from None
        raise RicoError(f"{path.name} is not a valid rice file, or it is damaged ({e}).") from None


def read_manifest_text(path: Path) -> str:
    with open_read(path) as tf:
        for m in tf:
            if m.name == "rice.toml" and m.isfile():
                f = tf.extractfile(m)
                return f.read().decode("utf-8")
            break           # rice.toml is always first: anything else means this is not a rice
    raise RicoError(f"{path.name} is not a rice file (it has no rice.toml at the start).")


def add_bytes(tf: tarfile.TarFile, name: str, data: bytes, mode: int = 0o644) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    info.mtime = int(__import__("time").time())
    tf.addfile(info, io.BytesIO(data))


# ---------------------------------------------------------------------------------------------------------- extract
def _checked(member: tarfile.TarInfo, dest: str, write: bool = True) -> tarfile.TarInfo | None:
    """Check one entry. Name and type checks always run; the real-path check (tar_filter) only for entries that
    will be written (`write`), since an entry that is skipped can't write anywhere."""
    name = member.name
    if not (name == "rice.toml" or any(name.startswith(t) for t in TOP[1:])
            or name.rstrip("/") in ("files", "hooks", "screenshots")):
        raise RicoError(f"The rice contains an unexpected entry {name!r}; Rico refuses to use it.")
    if not safe_rel(name.rstrip("/")):
        raise RicoError(f"The rice contains an unsafe path {name!r}; Rico refuses to use it.")
    if not (member.isreg() or member.isdir() or member.issym() or member.islnk()):
        return None                                                         # devices, fifos: silently skipped
    if member.islnk() and not (safe_rel(member.linkname) and member.linkname.startswith("files/")):
        raise RicoError(f"The rice contains an unsafe link {name!r}; Rico refuses to use it.")
    if not write:
        return member
    try:
        # tar_filter: strips set-uid bits and refuses anything whose real path (after following links already
        # extracted) would end up outside `dest`. Symlinks themselves may point anywhere: they are just links.
        return tarfile.tar_filter(member, dest)
    except tarfile.FilterError as e:
        raise RicoError(f"The rice contains an unsafe entry {name!r} ({e}); Rico refuses to use it.") from None


def extract(path: Path, dest: Path, units: set[str] | None = None) -> None:
    """Unpack a rice into `dest` (a new, empty folder), checking every entry.

    With `units`, only those parts of files/ are unpacked. Rico writes units in the manifest's order (settings first,
    big themes last) and hooks / screenshots before files/, so reading stops as soon as everything wanted is out."""
    from . import manifest as _manifest
    dest.mkdir(parents=True, exist_ok=True)
    order: dict[str, int] = {}
    last_needed, tail = -1, set()
    with open_read(path) as tf:
        first = True
        for member in tf:
            name = member.name
            if first:
                if name != "rice.toml" or not member.isfile():
                    raise RicoError(f"{path.name} is not a rice file (it has no rice.toml at the start).")
                first = False
                text = tf.extractfile(member).read()
                (dest / "rice.toml").write_bytes(text)
                if units is not None:
                    m = _manifest.loads(text.decode("utf-8"))
                    order = {u: i for i, u in enumerate(list(m["files"]["replace"]) + list(m["files"]["add"]))}
                    last_needed = max((order[u] for u in units if u in order), default=-1)
                    tail = {v for v in m["hooks"].values() if v} | ({m["rice"]["screenshot"]} - {""})
                continue
            unit_i = None
            if units is not None and name.startswith("files/"):
                parts = name[len("files/"):].rstrip("/").split("/")
                for i in range(1, len(parts) + 1):
                    u = "/".join(parts[:i])
                    if u in order:
                        unit_i = order[u]
                        break
                if unit_i is not None and unit_i > last_needed and not tail:
                    break                                       # past the last wanted unit, nothing else to come
                wanted = unit_i is not None and parts and "/".join(parts[:i]) in units
            else:
                wanted = True
            ok = _checked(member, str(dest), write=wanted)
            if ok is None or not wanted:
                continue
            tail.discard(name)
            tf.extract(ok, dest, set_attrs=True, filter="fully_trusted")    # already checked above
