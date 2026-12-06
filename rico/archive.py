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
def _checked(member: tarfile.TarInfo, dest: str) -> tarfile.TarInfo | None:
    name = member.name
    if name == "rice.toml" or any(name.startswith(t) for t in TOP[1:]) or name.rstrip("/") in ("files", "hooks", "screenshots"):
        pass
    else:
        raise RicoError(f"The rice contains an unexpected entry {name!r}; Rico refuses to use it.")
    if not safe_rel(name.rstrip("/")):
        raise RicoError(f"The rice contains an unsafe path {name!r}; Rico refuses to use it.")
    if not (member.isreg() or member.isdir() or member.issym() or member.islnk()):
        return None                                                         # devices, fifos: silently skipped
    if member.islnk() and not (safe_rel(member.linkname) and member.linkname.startswith("files/")):
        raise RicoError(f"The rice contains an unsafe link {name!r}; Rico refuses to use it.")
    try:
        # tar_filter: strips set-uid bits and refuses anything whose real path (after following links already
        # extracted) would end up outside `dest`. Symlinks themselves may point anywhere: they are just links.
        return tarfile.tar_filter(member, dest)
    except tarfile.FilterError as e:
        raise RicoError(f"The rice contains an unsafe entry {name!r} ({e}); Rico refuses to use it.") from None


def extract(path: Path, dest: Path) -> None:
    """Unpack a whole rice into `dest` (a new, empty folder), checking every entry."""
    dest.mkdir(parents=True, exist_ok=True)
    with open_read(path) as tf:
        first = True
        for member in tf:
            if first and member.name != "rice.toml":
                raise RicoError(f"{path.name} is not a rice file (it has no rice.toml at the start).")
            first = False
            ok = _checked(member, str(dest))
            if ok is not None:
                tf.extract(ok, dest, set_attrs=True, filter="fully_trusted")    # already checked above
