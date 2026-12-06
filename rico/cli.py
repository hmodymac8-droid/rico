"""The rico command."""
from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
from pathlib import Path

from . import __version__, engine, library, packages, snapshots
from .desktops import detect
from .util import RicoError, have, home, human_size, read_json, state_dir

BOLD, DIM, GREEN, YELLOW, RED, RESET = ("\033[1m", "\033[2m", "\033[32m", "\033[33m", "\033[31m", "\033[0m") \
    if sys.stdout.isatty() and not os.environ.get("NO_COLOR") else ("",) * 6


def say(msg: str = "") -> None:
    print(msg, flush=True)


def ask(question: str, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        raise RicoError("Rico needs a confirmation here; run it in a terminal, or add --yes.")
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def _list(title: str, items: list[str], limit: int = 8, color: str = "") -> None:
    if not items:
        return
    say(f"  {title}")
    for i in items[:limit]:
        say(f"    {color}{i}{RESET}")
    if len(items) > limit:
        say(f"    {DIM}... and {len(items) - limit} more{RESET}")


# ---------------------------------------------------------------------------------------------------------- commands
def cmd_save(a) -> int:
    desk = detect()
    cur = engine.current()
    if a.name:
        rid = library.slugify(a.name)
        target = library.rices_dir() / f"{rid}.rice"
        base = None
        if target.exists():
            old = library.load(target)
            if not a.yes and not ask(f"You already have a rice called {old.name!r}. Replace it with your current setup?", a.yes):
                return 1
            base = old.m
        name = a.name
    elif cur and not cur.auto:
        rid, name, base = cur.id, cur.name, cur.m
        say(f"Updating your rice {BOLD}{name}{RESET} with your current setup.")
    else:
        raise RicoError("Give your setup a name, for example:  rico save \"My setup\"")
    hooks = {}
    if a.enter_hook is not None:
        hooks["enter"] = a.enter_hook
    if a.exit_hook is not None:
        hooks["exit"] = a.exit_hook
    say("Saving... (themes and icons can take a minute)")
    r = library.capture(desk, name, rice_id=rid, extras=a.add or [], base=base,
                        services=a.service if a.service else None, hooks=hooks,
                        screenshot=not a.no_screenshot, description=a.description or "", author=a.author or "")
    if not engine.pending():
        engine.set_current(r.id)                        # what you just saved is what you are running now
    say(f"{GREEN}Saved{RESET} {BOLD}{r.name}{RESET} ({library.describe_size(r)}).")
    say(f"  {len(r.m['files']['replace'])} settings, {len(r.m['files']['add'])} themes / assets"
        + (f", services: {', '.join(r.m['services']['user'])}" if r.m['services']['user'] else ""))
    say(f"  Come back to it any time with:  rico switch {r.id}")
    return 0


def cmd_list(a) -> int:
    rices = library.all_rices(include_auto=a.all)
    cur = engine.state().get("current")
    if not rices:
        say("You have no saved rices yet. Save your current setup with:  rico save \"My setup\"")
        return 0
    for r in rices:
        mark = f"{GREEN}●{RESET}" if r.id == cur else " "
        auto = f" {DIM}(automatic backup){RESET}" if r.auto else ""
        say(f"{mark} {BOLD}{r.name}{RESET}{auto}  {DIM}{r.id} · {r.m['rice'].get('created', '')} · "
            f"{library.describe_size(r)}{RESET}")
        if r.m["rice"].get("description"):
            say(f"    {r.m['rice']['description']}")
    if not a.all:
        n = sum(1 for r in library.all_rices() if r.auto)
        if n:
            say(f"{DIM}+ {n} automatic backups (rico list --all){RESET}")
    p = engine.pending()
    if p and p.get("stage") == "staged":
        say(f"{YELLOW}Switch to {p['to_name']} waiting: log out and back in to finish it.{RESET}")
    return 0


def cmd_show(a) -> int:
    r = library.find(a.rice)
    m = r.m
    say(f"{BOLD}{r.name}{RESET}  {DIM}({r.id}){RESET}")
    for k, label in (("description", "About"), ("author", "By"), ("created", "Saved")):
        if m["rice"].get(k):
            say(f"  {label}: {m['rice'][k]}")
    say(f"  For: {', '.join(m['target']['desktops'])}  {DIM}{m['target'].get('made_with', '')}{RESET}")
    say(f"  Size: {library.describe_size(r)}")
    _list("Settings it decides:", [u for u in m["files"]["replace"]], 12)
    _list("Themes and assets it brings:", [u for u in m["files"]["add"]], 12)
    _list("Background services:", m["services"]["user"])
    _list("Packages it needs:", m["needs"]["packages"] + m["needs"]["flatpaks"])
    _list("System files it relies on:", m["system"]["requires"])
    if m["system"]["note"]:
        say(f"    {m['system']['note']}")
    for h in ("enter", "exit"):
        if m["hooks"][h]:
            say(f"  Has a {h} script ({m['hooks'][h]}): shown before it runs.")
    return 0


def _preview(pl: engine.Plan) -> bool:
    """Print what the switch will do; returns True when it needs something the user must know about."""
    if pl.cur and pl.cur.id == pl.rice.id:
        say(f"\n{BOLD}Re-applying {pl.rice.name}{RESET}  {DIM}(puts back anything that changed since you saved it){RESET}")
    else:
        say(f"\n{BOLD}Switching to {pl.rice.name}{RESET}" + (f"  {DIM}(from {pl.cur.name}){RESET}" if pl.cur else ""))
    if not (pl.changed or pl.added or pl.aside or pl.services_on or pl.services_off):
        say("  It matches your current setup already: nothing would change.")
    changed, added, aside = (pl.desk.describe_all(x) for x in (pl.changed, pl.added, pl.aside))
    _list(f"{len(changed)} settings / themes will change:", changed)
    _list(f"{len(added)} will be added:", added)
    _list(f"{len(aside)} will be put aside (they come back when you switch back or undo):", aside)
    _list("Programs that will no longer start at login:", pl.startup_off, color=YELLOW)
    _list("Programs that will start at login:", pl.startup_on)
    _list("Background services turned off:", pl.services_off)
    _list("Background services turned on:", pl.services_on)
    warn = False
    if pl.packages or pl.flatpaks:
        _list("Missing software it needs (Rico can install it; needs your password):", pl.packages + pl.flatpaks, 20, YELLOW)
        warn = True
    if pl.unavailable:
        _list("Software it needs that your distribution doesn't have (parts may look different):", pl.unavailable, 20, RED)
        warn = True
    if pl.system_missing:
        _list("System files it relies on are missing (parts may not work):", pl.system_missing, 20, RED)
        if pl.rice.m["system"]["note"]:
            say(f"    {pl.rice.m['system']['note']}")
        warn = True
    for which, text in pl.hooks.items():
        who = "the new rice" if which == "enter" else "your current rice"
        say(f"  {YELLOW}{who.capitalize()} runs a script ({which}):{RESET}")
        for line in text.strip().splitlines()[:30]:
            say(f"    {DIM}│{RESET} {line}")
        warn = True
    say("")
    say("  Before anything changes, Rico saves your current setup" +
        (" and takes a system snapshot." if snapshots.available() else "."))
    if pl.relogin:
        say("  Your desktop is running, so the switch finishes when you log out and back in.")
    return warn


def cmd_switch(a, kind: str = "switch", target=None) -> int:
    pl = engine.plan(target or a.rice, check_packages=not a.no_packages)
    try:
        _preview(pl)
        if a.dry_run:
            say(f"{DIM}(dry run: nothing was changed){RESET}")
            engine.discard_pending(pl.desk)
            return 0
        if not ask("Go ahead?", a.yes):
            engine.discard_pending(pl.desk)
            say("Nothing was changed.")
            return 1
        if pl.packages or pl.flatpaks:
            _install(pl, a)
        engine.stage(pl, kind=kind, snapshot_password=a.snapshot, say=say)
    except BaseException:
        p = engine.pending()
        if not p:
            engine.discard_pending(pl.desk)
        raise
    if not pl.relogin:
        say("Applying now (no desktop is running)...")
        res = engine.apply_pending(log=say)
        if res == "applied":
            say(f"{GREEN}Done.{RESET} Start your desktop (log in) to see {pl.rice.name}.")
            return 0
        say(f"{RED}The switch failed; your previous setup was kept.{RESET}")
        return 1
    say(f"\n{GREEN}Ready.{RESET} {BOLD}Log out and back in{RESET} to switch to {pl.rice.name}.")
    say(f"  Changed your mind before logging out?  rico cancel")
    if a.logout and (a.yes or ask("Log out now?", False)):
        _logout()
    return 0


def _install(pl: engine.Plan, a) -> None:
    pm = packages.detect()
    if pl.packages and pm:
        cmd = pm.install_command(pl.packages)
        say(f"Installing: {' '.join(pl.packages)}")
        say(f"  {DIM}$ {' '.join(cmd)}{RESET}")
        if subprocess.run(cmd).returncode != 0:
            raise RicoError("Installing the software failed, so nothing was changed. You can try again, or switch "
                            "without it: rico switch --no-packages ...")
    for f in pl.flatpaks:
        say(f"Installing the Flatpak app {f}...")
        if subprocess.run(["flatpak", "install", "-y", "--user", "flathub", f]).returncode != 0:
            raise RicoError(f"Installing {f} failed, so nothing was changed.")


def _logout() -> None:
    for cmd in (["qdbus6", "org.kde.Shutdown", "/Shutdown", "logout"],
                ["qdbus-qt6", "org.kde.Shutdown", "/Shutdown", "logout"],
                ["qdbus", "org.kde.Shutdown", "/Shutdown", "logout"]):
        if have(cmd[0]) and subprocess.run(cmd).returncode == 0:
            return
    say("Could not log out automatically; please log out from the menu.")


def cmd_undo(a) -> int:
    backup, entry = engine.undo_target()
    say(f"This goes back to how your desktop was before you switched to {BOLD}{entry.get('to')}{RESET} "
        f"({entry.get('time')}).")
    try:
        target = library.find(backup)
    except RicoError:
        raise RicoError(f"The backup '{backup}' is gone (only the {library.KEEP_AUTO} newest are kept). "
                        f"Older states: rico list --all, or your system snapshots.") from None
    return cmd_switch(a, kind="undo", target=target)


def cmd_cancel(a) -> int:
    if engine.cancel(say=say):
        say("The waiting switch was cancelled. Nothing was changed.")
    else:
        say("There is no switch waiting.")
    return 0


def cmd_status(a) -> int:
    cur = engine.current()
    say(f"Current rice: {BOLD}{cur.name if cur else 'not saved yet'}{RESET}"
        + ("" if cur else "   (save it with: rico save \"My setup\")"))
    p = engine.pending()
    if not p:
        say("No switch in progress.")
    elif p["stage"] == "staged":
        say(f"{YELLOW}Switch to {p['to_name']} is waiting:{RESET} log out and back in to finish it, or: rico cancel")
    elif p["stage"] == "applied":
        say(f"Switched to {p['to_name']}; finishing touches run when the desktop starts.")
    elif p["stage"] == "failed":
        say(f"{RED}{p.get('message')}{RESET}")
    elif p["stage"] == "applying":
        say(f"{RED}A switch was interrupted while it was being applied.{RESET} Run 'rico repair' to put the previous "
            f"setup back.")
    return 0


def cmd_repair(a) -> int:
    p = engine.pending()
    if not p or p.get("stage") not in ("applying", "failed"):
        say("Nothing to repair.")
        return 0
    if p["stage"] == "applying":
        engine.apply_pending(log=say)
    msg = engine.finish(notify=False)
    say(msg)
    return 0


def cmd_history(a) -> int:
    h = engine.history()
    if not h:
        say("No switches yet.")
    for e in h[-a.n:]:
        res = {"applied": f"{GREEN}done{RESET}", "failed": f"{RED}failed{RESET}",
               "cancelled": f"{DIM}cancelled{RESET}"}.get(e.get("result"), e.get("result", ""))
        say(f"{e['time']}  {e['action']:7} {e.get('from') or '-'} → {e.get('to')}  {res}"
            + (f"  {DIM}backup: {e['backup']}{RESET}" if e.get("backup") else ""))
    return 0


def cmd_export(a) -> int:
    r = library.find(a.rice)
    dest = library.export(r, Path(a.dest).expanduser())
    say(f"Exported to {dest}. Share this one file; others add it with:  rico import {dest.name}")
    return 0


def cmd_import(a) -> int:
    r = library.import_file(Path(a.file).expanduser(), replace=a.replace)
    say(f"{GREEN}Added{RESET} {BOLD}{r.name}{RESET}. See what it contains: rico show {r.id}   Switch: rico switch {r.id}")
    return 0


def cmd_delete(a) -> int:
    r = library.find(a.rice)
    if engine.state().get("current") == r.id:
        say(f"{YELLOW}This is your current rice: your desktop stays as it is, but you can't switch back to it.{RESET}")
    if not ask(f"Delete {r.name!r}? This can't be undone.", a.yes):
        return 1
    r.path.unlink()
    say("Deleted.")
    return 0


def cmd_doctor(a) -> int:
    ok, bad = f"{GREEN}✓{RESET}", f"{RED}✗{RESET}"
    try:
        desk = detect()
        say(f"{ok} Desktop: {desk.version() or desk.name}  (running now: {'yes' if desk.running() else 'no'})")
    except RicoError as e:
        say(f"{bad} {e}")
        desk = None
    say(f"  Session: {os.environ.get('XDG_SESSION_TYPE', 'unknown')}  ·  Python {platform.python_version()}")
    pm = packages.detect()
    say(f"{ok if pm else bad} Package manager: {pm.id + ' (' + pm.family + ')' if pm else 'none found'}")
    snap = snapshots.available()
    say(f"{ok if snap else YELLOW + '!' + RESET} Snapshots: {snap or 'none (Rico still keeps its own backups)'}")
    say(f"  Rices: {len(library.all_rices(False))} saved, {sum(r.auto for r in library.all_rices())} backups in "
        f"{library.rices_dir()}")
    cmd_status(a)
    if desk and desk.login_hook_path() and desk.login_hook_path().exists() and not engine.pending():
        say(f"{YELLOW}!{RESET} A leftover login hook was found and removed.")
        desk.remove_login_hook()
    return 0


def cmd_gui(a) -> int:
    try:
        from .gui.app import main as gui_main
    except ImportError:
        raise RicoError("The Rico window needs PySide6 (Qt for Python). Install it: on Fedora 'python3-pyside6', "
                        "on Debian / Ubuntu 'python3-pyside6.qtquick', on Arch 'pyside6'.") from None
    return gui_main()


# ---------------------------------------------------------------------------------------------------------- internal
def cmd_login_apply(a) -> int:
    log = state_dir() / "login.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a") as f:
        res = engine.apply_pending(log=lambda m: f.write(m + "\n"))
        f.write(f"login-apply: {res}\n")
    return 0


def cmd_finish(a) -> int:
    engine.finish(notify=True)
    return 0


# ---------------------------------------------------------------------------------------------------------- main
def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rico", description="Save, try, switch and undo whole desktop setups (rices).")
    p.add_argument("--version", action="version", version=f"rico {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="command")

    s = sub.add_parser("save", help="save your current setup as a rice (no name: update the current rice)")
    s.add_argument("name", nargs="?")
    s.add_argument("--add", action="append", metavar="PATH",
                   help="also keep this file or folder with the rice, e.g. ~/.config/waybar (repeatable)")
    s.add_argument("--service", action="append", metavar="UNIT", help="user service that belongs to the rice")
    s.add_argument("--enter-hook", metavar="COMMAND", help="command to run after switching to this rice")
    s.add_argument("--exit-hook", metavar="COMMAND", help="command to run before switching away from it")
    s.add_argument("--description")
    s.add_argument("--author")
    s.add_argument("--no-screenshot", action="store_true")
    s.add_argument("-y", "--yes", action="store_true")
    s.set_defaults(fn=cmd_save)

    s = sub.add_parser("list", help="show your rices")
    s.add_argument("-a", "--all", action="store_true", help="include automatic backups")
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("show", help="what a rice contains")
    s.add_argument("rice")
    s.set_defaults(fn=cmd_show)

    for name, fn, hlp in (("switch", cmd_switch, "switch to a rice (shows what will change first)"),
                          ("undo", cmd_undo, "go back to how things were before the last switch")):
        s = sub.add_parser(name, help=hlp)
        if name == "switch":
            s.add_argument("rice")
        s.add_argument("-n", "--dry-run", action="store_true", help="only show what would change")
        s.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
        s.add_argument("--no-packages", action="store_true", help="don't check or install software the rice needs")
        s.add_argument("--snapshot", action="store_true", help="also make a Timeshift snapshot (asks for a password)")
        s.add_argument("--logout", action="store_true", help="offer to log out right away")
        s.set_defaults(fn=fn)

    sub.add_parser("cancel", help="cancel a switch that waits for the next login").set_defaults(fn=cmd_cancel)
    sub.add_parser("status", help="current rice and any switch in progress").set_defaults(fn=cmd_status)
    sub.add_parser("repair", help="put things back after an interrupted switch").set_defaults(fn=cmd_repair)
    s = sub.add_parser("history", help="past switches")
    s.add_argument("-n", type=int, default=20)
    s.set_defaults(fn=cmd_history)
    s = sub.add_parser("export", help="copy a rice to a file you can share")
    s.add_argument("rice")
    s.add_argument("dest", nargs="?", default=".")
    s.set_defaults(fn=cmd_export)
    s = sub.add_parser("import", help="add a .rice file to your rices")
    s.add_argument("file")
    s.add_argument("--replace", action="store_true")
    s.set_defaults(fn=cmd_import)
    s = sub.add_parser("delete", help="delete a saved rice")
    s.add_argument("rice")
    s.add_argument("-y", "--yes", action="store_true")
    s.set_defaults(fn=cmd_delete)
    sub.add_parser("doctor", help="check your system and explain problems").set_defaults(fn=cmd_doctor)
    sub.add_parser("gui", help="open the Rico window").set_defaults(fn=cmd_gui)
    sub.add_parser("login-apply", help=argparse.SUPPRESS).set_defaults(fn=cmd_login_apply)
    sub.add_parser("finish", help=argparse.SUPPRESS).set_defaults(fn=cmd_finish)
    return p


def main(argv: list[str] | None = None) -> int:
    p = parser()
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        p.print_help()
        return 0
    if os.geteuid() == 0 and a.cmd not in ("doctor",) and not os.environ.get("RICO_ALLOW_ROOT"):
        say("Run rico as yourself, not with sudo: rices live in your own home folder. Rico asks for a password "
            "itself when it needs one.")
        return 2
    try:
        return a.fn(a) or 0
    except RicoError as e:
        say(f"{RED}{e}{RESET}")
        return 1
    except KeyboardInterrupt:
        say("\nStopped.")
        return 130
    except BrokenPipeError:                             # output piped into e.g. head, which stopped reading
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
