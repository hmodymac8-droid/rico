"""Switching: plan → stage → apply (at login, or now when no desktop runs) → finish (in the new session).

A switch is a transaction kept in ~/.local/state/rico/pending/:
    txn.json        what is going on (stage: staged → applying → applied → finished, or failed)
    rice/           the new rice, unpacked and checked (rice.toml, files/, hooks/)
    aside/          everything the switch moved out of the way, at its original relative path
Applying only renames files (fast, nothing to download, nothing to unpack), so it is safe to do before Plasma starts.
If applying fails halfway, it is rolled back from aside/. A full backup rice of the old setup is saved before any of this,
so even a lost aside/ folder never loses anything."""
from __future__ import annotations

import filecmp
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import library, manifest, snapshots
from .archive import extract
from .desktops import Desktop, by_id, detect
from .util import (RicoError, home, move, now_text, read_json, remove, run, signature, state_dir, stamp,
                   write_json)

DONE_KEEP = 5


# ---------------------------------------------------------------------------------------------------------- state
def pending_dir() -> Path:
    return state_dir() / "pending"


def state() -> dict:
    return read_json(state_dir() / "state.json", {}) or {}


def set_current(rice_id: str | None) -> None:
    s = state()
    s["current"] = rice_id
    write_json(state_dir() / "state.json", s)


def current() -> library.Rice | None:
    cid = state().get("current")
    if not cid:
        return None
    try:
        return library.find(cid)
    except RicoError:
        return None


def history() -> list[dict]:
    return read_json(state_dir() / "history.json", []) or []


def add_history(entry: dict) -> None:
    h = history()
    h.append({"time": now_text(), **entry})
    write_json(state_dir() / "history.json", h[-200:])


def pending() -> dict | None:
    return read_json(pending_dir() / "txn.json")


# ---------------------------------------------------------------------------------------------------------- plan
@dataclass
class Plan:
    rice: library.Rice
    desk: Desktop
    cur: library.Rice | None
    staged: Path                                    # pending/rice
    changed: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    same: list[str] = field(default_factory=list)           # already identical: left alone
    aside: list[str] = field(default_factory=list)          # existing items moved aside without a replacement
    startup_off: list[str] = field(default_factory=list)
    startup_on: list[str] = field(default_factory=list)
    services_off: list[str] = field(default_factory=list)
    services_on: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)
    flatpaks: list[str] = field(default_factory=list)
    system_missing: list[str] = field(default_factory=list)
    hooks: dict = field(default_factory=dict)       # which -> script text (new rice's enter, old rice's exit)
    relogin: bool = True


def plan(ref: str | library.Rice, *, check_packages: bool = True) -> Plan:
    """Unpack the rice into the staging folder and work out what the switch will do. Changes nothing in the home
    folder. A previous unfinished switch is replaced (after the user confirmed, see cli)."""
    rice = ref if isinstance(ref, library.Rice) else library.find(ref)
    desk = detect()
    if desk.id not in rice.m["target"]["desktops"]:
        names = ", ".join(rice.m["target"]["desktops"])
        raise RicoError(f"{rice.name!r} is made for {names}, and you are using {desk.name}. Switching between "
                        f"different desktops comes in a later version of Rico.")
    p = pending()
    if p and p.get("stage") in ("applied", "failed", "finished"):
        finish(notify=False)                                # a done switch whose session never started: tidy it up
        p = pending()
    if p and p.get("stage") in ("applying",):
        raise RicoError("A switch was interrupted while it was being applied. Run 'rico status' to see what to do.")
    discard_pending(desk)
    staged = pending_dir() / "rice"
    h = home()
    new_units = rice.units
    sigs = rice.m.get("sigs") or {}
    quick_same = {u for u in new_units if sigs.get(u) and sigs[u] == signature(h, u, desk.skip)}
    extract(rice.path, staged, units=set(new_units) - quick_same)       # unchanged parts aren't unpacked at all
    unmark_home(staged / "files", h)
    m = manifest.loads((staged / "rice.toml").read_text())
    if m["rice"]["id"] != rice.id:
        raise RicoError("The rice changed while it was being read; try again.")

    cur = current()
    pl = Plan(rice, desk, cur, staged, relogin=desk.running())
    for u in new_units:
        src, dst = staged / "files" / u, h / u
        if u in quick_same:
            pl.same.append(u)
        elif not os.path.lexists(dst):
            pl.added.append(u)
        elif not _same(src, dst):
            pl.changed.append(u)
        else:
            pl.same.append(u)
    for u in aside_candidates(desk, cur, rice):
        if u not in new_units and os.path.lexists(h / u):
            pl.aside.append(u)

    def startup(root: Path) -> set[str]:
        d = root / ".config/autostart"
        return {p.name for p in d.glob("*.desktop") if not p.name.startswith("rico-")} if d.is_dir() else set()
    if ".config/autostart" in new_units or ".config/autostart" in pl.aside:
        now, then = startup(h), startup(staged / "files")
        pl.startup_off, pl.startup_on = sorted(now - then), sorted(then - now)

    old_s = set(cur.m["services"]["user"]) if cur else set(library.detect_services(desk))
    new_s = set(rice.m["services"]["user"])
    pl.services_off, pl.services_on = sorted(old_s - new_s), sorted(new_s - old_s)
    if check_packages:
        from . import packages
        pl.packages, pl.unavailable = packages.missing(rice.m["needs"]["packages"])
        pl.flatpaks = packages.missing_flatpaks(rice.m["needs"]["flatpaks"])
    pl.system_missing = [p for p in rice.m["system"]["requires"] if not os.path.exists(p)]
    if m["hooks"]["enter"]:
        pl.hooks["enter"] = (staged / m["hooks"]["enter"]).read_text(errors="replace")
    if cur and cur.m["hooks"]["exit"]:
        pl.hooks["exit"] = _read_member(cur, cur.m["hooks"]["exit"])
    return pl


def unmark_home(root: Path, h: Path) -> None:
    """Put this home folder's path where the rice has the placeholder (see library.mark_home). Keeps file times, so
    an unchanged file still compares equal."""
    hb = str(h).encode()
    for dirpath, _dirs, files in os.walk(root):
        for n in files:
            p = os.path.join(dirpath, n)
            try:
                st = os.lstat(p)
                if not os.path.isfile(p) or os.path.islink(p) or st.st_size > library.TEXT_MAX:
                    continue
                with open(p, "rb") as f:
                    data = f.read()
                if library.HOME_MARK not in data:
                    continue
                with open(p, "wb") as f:
                    f.write(data.replace(library.HOME_MARK, hb))
                os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                continue


def aside_candidates(desk: Desktop, cur: library.Rice | None, new: library.Rice) -> list[str]:
    """Everything that must make room for the new rice: the desktop's own settings, the old rice's extra settings
    (e.g. ~/.config/<its bar>), and whatever the new rice brings."""
    units = set(desk.replace_units()) | set(new.units)
    if cur:
        units |= set(cur.m["files"]["replace"])
    return sorted(units)


def _same(a: Path, b: Path) -> bool:
    if a.is_symlink() or b.is_symlink():
        return a.is_symlink() and b.is_symlink() and os.readlink(a) == os.readlink(b)
    if a.is_file() and b.is_file():
        return filecmp.cmp(a, b, shallow=True)      # same size + time: same file; otherwise compares bytes
    if a.is_dir() and b.is_dir():
        c = filecmp.dircmp(a, b)
        return _dirs_same(c)
    return False


def _dirs_same(c: filecmp.dircmp) -> bool:
    if c.left_only or c.right_only or c.funny_files:
        return False
    _, mismatch, errors = filecmp.cmpfiles(c.left, c.right, c.common_files, shallow=True)
    return not mismatch and not errors and all(_dirs_same(s) for s in c.subdirs.values())


def _read_member(r: library.Rice, name: str) -> str:
    from .archive import open_read
    with open_read(r.path) as tf:
        for mem in tf:
            if mem.name == name and mem.isfile():
                return tf.extractfile(mem).read().decode(errors="replace")
    return ""


# ---------------------------------------------------------------------------------------------------------- stage
def stage(pl: Plan, *, kind: str = "switch", snapshot_password: bool = False, say=print) -> dict:
    """Everything that can happen while the desktop runs: backup, snapshot, packages are the caller's job before this;
    here: save the current setup, run the old rice's exit hook, and queue the switch."""
    desk = pl.desk
    say("Saving your current setup first (so you can always come back)...")
    base = pl.cur.m if pl.cur else None
    label = f"Before {pl.rice.name}" if kind == "switch" else f"Before undo to {pl.rice.name}"
    backup = library.capture(desk, label, rice_id=library.auto_id(pl.rice.id), base=base, auto=True,
                             screenshot=False, services=None if base else library.detect_services(desk))
    say(f"  saved as '{backup.id}'")
    library.prune_auto()
    snap = snapshots.take(f"Rico: before switching to {pl.rice.name}", allow_password_prompt=snapshot_password)
    say("  " + snap.note)

    txn = {"id": stamp(), "kind": kind, "stage": "staged", "desktop": desk.id,
           "from": pl.cur.id if pl.cur else None, "to": pl.rice.id, "to_name": pl.rice.name,
           "backup": backup.id, "snapshot": snap.made,
           "aside_candidates": aside_candidates(desk, pl.cur, pl.rice), "same": pl.same,
           "services_off": pl.services_off, "services_on": pl.services_on,
           "exit_hook_ran": False, "message": ""}
    if "exit" in pl.hooks:
        say("Running the current rice's exit script...")
        r = _run_hook_text(pl.hooks["exit"])
        txn["exit_hook_ran"] = True
        if r.returncode != 0:
            say(f"  (it reported a problem, continuing: {r.stderr.strip()[-200:]})")
    write_json(pending_dir() / "txn.json", txn)
    if desk.running():
        desk.install_login_hook(launcher_command() + ["login-apply"])
    return txn


def launcher_command() -> list[str]:
    """How the login hook and the autostart entry call this Rico: the same Python and the same package location."""
    pkg_parent = str(Path(__file__).resolve().parent.parent)
    return ["env", f"PYTHONPATH={pkg_parent}", sys.executable, "-P", "-m", "rico"]


def discard_pending(desk: Desktop | None = None) -> None:
    p = pending()
    if p and p.get("stage") in ("applying", "applied"):
        return                                              # never throw away a half-done or done switch's aside/
    if desk:
        desk.remove_login_hook()
    if pending_dir().exists():
        shutil.rmtree(pending_dir())


# ---------------------------------------------------------------------------------------------------------- apply
def apply_pending(log=print) -> str:
    """Apply a staged switch. Runs at login before the desktop starts (or right away from a text login).
    Returns 'applied', 'nothing', or 'failed' (then everything was put back)."""
    txn = pending()
    if not txn or txn.get("stage") != "staged":
        if txn and txn.get("stage") == "applying":
            _rollback(txn, log)
            return "failed"
        return "nothing"
    desk = by_id(txn["desktop"])
    h, pdir = home(), pending_dir()
    staged, aside = pdir / "rice", pdir / "aside"
    m = manifest.loads((staged / "rice.toml").read_text())
    same = set(txn.get("same", []))
    new_units = [u for u in list(m["files"]["replace"]) + list(m["files"]["add"]) if u not in same]
    txn["stage"], txn["moved"], txn["placed"] = "applying", [], []
    write_json(pdir / "txn.json", txn)
    try:
        for u in sorted((set(txn["aside_candidates"]) | set(new_units)) - same):
            if os.path.lexists(h / u):
                move(h / u, aside / u)
                txn["moved"].append(u)
        write_json(pdir / "txn.json", txn)
        for u in new_units:
            src = staged / "files" / u
            if os.path.lexists(src):
                move(src, h / u)
                txn["placed"].append(u)
        if os.environ.get("RICO_TEST_FAIL_APPLY"):
            raise OSError("simulated failure (test)")
        _services(txn, log)
        txn["stage"] = "applied"
        write_json(pdir / "txn.json", txn)
    except Exception as e:                      # noqa: BLE001 - anything at all: put the old setup back
        txn["message"] = f"The switch to {txn['to_name']} failed ({e}); your previous setup was kept."
        write_json(pdir / "txn.json", txn)
        _rollback(txn, log)
        _finish_entry()
        return "failed"
    set_current(txn["to"])
    add_history({"action": txn["kind"], "from": txn["from"], "to": txn["to"], "backup": txn["backup"],
                 "snapshot": txn["snapshot"], "result": "applied"})
    desk.remove_login_hook()
    _finish_entry()
    return "applied"


def _rollback(txn: dict, log) -> None:
    h, pdir = home(), pending_dir()
    for u in reversed(txn.get("placed", [])):
        if os.path.lexists(h / u):
            move(h / u, pdir / "rice/files" / u)
    for u in reversed(txn.get("moved", [])):
        src = pdir / "aside" / u
        if os.path.lexists(src):
            if os.path.lexists(h / u):
                remove(h / u)
            move(src, h / u)
    txn["stage"] = "failed"
    if not txn.get("message"):
        txn["message"] = "The switch was interrupted; your previous setup was kept."
    write_json(pdir / "txn.json", txn)
    add_history({"action": txn["kind"], "from": txn["from"], "to": txn["to"], "backup": txn["backup"],
                 "result": "failed", "message": txn["message"]})
    try:
        by_id(txn["desktop"]).remove_login_hook()
    except RicoError:
        pass
    log(txn["message"])


def _services(txn: dict, log) -> None:
    if not (txn["services_off"] or txn["services_on"]):
        return
    for unit in txn["services_off"]:
        run(["systemctl", "--user", "disable", unit], timeout=30)
    for unit in txn["services_on"]:
        r = run(["systemctl", "--user", "enable", unit], timeout=30)
        if r.returncode != 0:
            log(f"Could not turn on {unit}: {r.stderr.strip()}")


def _finish_entry() -> None:
    """An autostart entry that runs 'rico finish' once the new desktop is up (enter hook + a notification)."""
    cmd = " ".join(launcher_command() + ["finish"])
    p = home() / ".config/autostart/rico-finish.desktop"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("[Desktop Entry]\nType=Application\nName=Rico: finish switch\nNoDisplay=true\n"
                 f"Exec={cmd}\nX-KDE-autostart-phase=2\n")


# ---------------------------------------------------------------------------------------------------------- finish
def finish(notify: bool = True) -> str:
    """In the new session: run the new rice's enter hook, tell the user how it went, clean up."""
    (home() / ".config/autostart/rico-finish.desktop").unlink(missing_ok=True)
    txn = pending()
    if not txn:
        return "nothing"
    pdir = pending_dir()
    if txn["stage"] == "applied":
        enter = pdir / "rice/hooks/enter.sh"
        if enter.is_file():
            r = run(["sh", str(enter)], timeout=300, cwd=str(home()))
            if r.returncode != 0:
                txn["message"] = f"{txn['to_name']}'s start script reported a problem: {r.stderr.strip()[-300:]}"
        msg = txn["message"] or (f"Switched to {txn['to_name']}. Not happy? Run 'rico undo' (or use Undo in Rico) "
                                 f"to go back.")
        txn["stage"] = "finished"
    else:
        msg = txn.get("message") or "The last switch did not happen; your setup is unchanged."
    if notify:
        run(["notify-send", "-a", "Rico", "-i", "preferences-desktop-theme", "Rico", msg], timeout=10)
    _archive(txn)
    return msg


def _archive(txn: dict) -> None:
    """Keep the finished transaction (with aside/) for a while, for debugging and manual recovery."""
    done = state_dir() / "done"
    done.mkdir(parents=True, exist_ok=True)
    write_json(pending_dir() / "txn.json", txn)
    target = done / txn["id"]
    if target.exists():
        shutil.rmtree(target)
    shutil.rmtree(pending_dir() / "rice", ignore_errors=True)       # it is in the library; aside/ is what's unique
    move(pending_dir(), target)
    old = sorted(done.iterdir())
    for d in old[:-DONE_KEEP]:
        shutil.rmtree(d, ignore_errors=True)


def cancel(say=print) -> bool:
    txn = pending()
    if not txn:
        return False
    if txn["stage"] != "staged":
        raise RicoError("This switch is already applied; use 'rico undo' to go back.")
    desk = by_id(txn["desktop"])
    if txn.get("exit_hook_ran") and txn.get("from"):
        cur = current()
        if cur and cur.m["hooks"]["enter"]:
            say("Restarting the current rice (its start script)...")
            _run_hook_text(_read_member(cur, cur.m["hooks"]["enter"]))
    discard_pending(desk)
    add_history({"action": "cancel", "from": txn["from"], "to": txn["to"], "result": "cancelled"})
    return True


def undo_target() -> tuple[str, dict]:
    """The automatic backup taken before the last applied switch."""
    for e in reversed(history()):
        if e.get("action") in ("switch", "undo") and e.get("result") == "applied" and e.get("backup"):
            return e["backup"], e
    raise RicoError("There is no switch to undo yet.")


def _run_hook_text(text: str):
    return run(["sh", "-c", text], timeout=300, cwd=str(home()))
