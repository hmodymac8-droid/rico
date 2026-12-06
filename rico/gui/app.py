"""Rico's window: a small Qt Quick app on top of the same engine the rico command uses.

Neutral on purpose: standard Qt Quick Controls, in KDE's own style when it is available, so it follows whatever theme
the current rice has. Everything slow (unpacking, saving, snapshots) runs in a worker thread; the window only shows
progress and asks questions."""
from __future__ import annotations

import os
import shutil
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from PySide6.QtQml import QQmlApplicationEngine

from .. import __version__, engine, library, packages, snapshots
from ..cli import _logout
from ..desktops import detect
from ..util import RicoError, home, human_size, run

QML = Path(__file__).resolve().parent / "qml"


def _cache() -> Path:
    v = os.environ.get("XDG_CACHE_HOME")
    return (Path(v) if v and os.path.isabs(v) else home() / ".cache") / "rico"


def screenshot_file(r: library.Rice) -> str:
    """The rice's screenshot as a cached file (unpacked once per rice version); '' when it has none."""
    rel = r.m["rice"].get("screenshot") or ""
    if not rel:
        return ""
    st = r.path.stat()
    out = _cache() / "shots" / f"{r.id}-{st.st_mtime_ns}.png"
    if out.is_file():
        return str(out)
    from ..archive import open_read
    try:
        with open_read(r.path) as tf:
            for mem in tf:
                if mem.name == rel and mem.isfile():
                    out.parent.mkdir(parents=True, exist_ok=True)
                    for old in out.parent.glob(f"{r.id}-*.png"):
                        old.unlink(missing_ok=True)
                    out.write_bytes(tf.extractfile(mem).read())
                    return str(out)
                if mem.name.startswith("files/"):
                    break                       # screenshots come before files/
    except RicoError:
        pass
    return ""


class Backend(QObject):
    ricesChanged = Signal()
    statusChanged = Signal()
    busyChanged = Signal()
    previewReady = Signal("QVariantMap")
    switchDone = Signal("QVariantMap")
    saved = Signal(str)
    info = Signal(str)
    error = Signal(str)
    importConflict = Signal(str, str)
    hideWindow = Signal()
    showWindow = Signal()
    _call = Signal(object)                      # run a function on the GUI thread

    def __init__(self):
        super().__init__()
        self._rices: list = []
        self._status: dict = {}
        self._busy = ""
        self._plan: engine.Plan | None = None
        self._plan_kind = "switch"
        self._show_auto = False
        self._call.connect(lambda fn: fn())
        self.refresh()

    # ------------------------------------------------------------------------------------------------ properties
    @Property("QVariantList", notify=ricesChanged)
    def rices(self):
        return self._rices

    @Property("QVariantMap", notify=statusChanged)
    def status(self):
        return self._status

    @Property(str, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(str, constant=True)
    def startAction(self):
        """For screenshots and testing: RICO_GUI_OPEN=help | save | preview:<id> | details:<id>."""
        return os.environ.get("RICO_GUI_OPEN", "")

    @Property(str, constant=True)
    def version(self):
        return __version__

    def _set_busy(self, text: str) -> None:
        self._busy = text
        self.busyChanged.emit()

    # ------------------------------------------------------------------------------------------------ helpers
    def _work(self, label: str, fn, done=None, always=None) -> None:
        """Run fn() in a worker thread while the window shows `label`; done(result) runs on the GUI thread."""
        if self._busy:
            self.error.emit("Rico is still busy with the last task.")
            return
        self._set_busy(label)

        def runner():
            try:
                result = fn()
                ok = True
            except RicoError as e:
                result, ok = str(e), False
            except Exception as e:                                  # noqa: BLE001
                result, ok = f"Something went wrong: {e}", False

            def finish():
                self._set_busy("")
                if always:
                    always()
                if ok:
                    if done:
                        done(result)
                else:
                    self.error.emit(result)
                self.refresh()
            self._call.emit(finish)
        threading.Thread(target=runner, daemon=True).start()

    def _progress(self, text: str) -> None:
        text = text.strip()
        if text:
            self._call.emit(lambda: self._set_busy(text))

    # ------------------------------------------------------------------------------------------------ reading
    @Slot()
    def refresh(self) -> None:
        cur = engine.state().get("current")
        out = []
        for r in library.all_rices(include_auto=self._show_auto):
            out.append({
                "id": r.id, "name": r.name, "description": r.m["rice"].get("description", ""),
                "created": r.m["rice"].get("created", ""), "auto": r.auto, "current": r.id == cur,
                "size": human_size(r.path.stat().st_size), "author": r.m["rice"].get("author", ""),
                "screenshot": "",
            })
        self._rices = out
        self.ricesChanged.emit()
        p = engine.pending() or {}
        try:
            undo = engine.undo_target()[1]
        except RicoError:
            undo = None
        try:
            desk = detect()
            desk_name = desk.version() or desk.name
        except RicoError as e:
            desk_name = ""
        current = next((r for r in out if r["current"]), None)
        self._status = {
            "current": current["name"] if current else "",
            "currentId": current["id"] if current else "",
            "saved": any(not r.auto for r in library.all_rices()),
            "stage": p.get("stage", ""), "pendingName": p.get("to_name", ""), "message": p.get("message", ""),
            "canUndo": bool(undo) and not p, "undoFrom": (undo or {}).get("to", ""),
            "undoTime": (undo or {}).get("time", ""),
            "desktop": desk_name, "showAuto": self._show_auto,
            "autoCount": sum(1 for r in library.all_rices() if r.auto),
        }
        self.statusChanged.emit()
        self._load_shots()

    def _load_shots(self) -> None:
        ids = [r["id"] for r in self._rices]

        def work():
            found = {}
            for rid in ids:
                try:
                    f = screenshot_file(library.find(rid))
                except RicoError:
                    f = ""
                if f:
                    found[rid] = QUrl.fromLocalFile(f).toString()

            def apply():
                changed = False
                for r in self._rices:
                    if found.get(r["id"]) and r["screenshot"] != found[r["id"]]:
                        r["screenshot"] = found[r["id"]]
                        changed = True
                if changed:
                    self._rices = [dict(r) for r in self._rices]
                    self.ricesChanged.emit()
            self._call.emit(apply)
        threading.Thread(target=work, daemon=True).start()

    @Slot(bool)
    def setShowAuto(self, v: bool) -> None:
        self._show_auto = v
        self.refresh()

    @Slot(str, result="QVariantMap")
    def details(self, rid: str):
        r = library.find(rid)
        m = r.m
        try:
            d = detect().describe_all
        except RicoError:
            d = lambda us: ["~/" + u for u in us]               # noqa: E731
        return {"name": r.name, "id": r.id, "description": m["rice"].get("description", ""),
                "author": m["rice"].get("author", ""), "created": m["rice"].get("created", ""),
                "madeWith": m["target"].get("made_with", ""), "size": library.describe_size(r),
                "settings": d(m["files"]["replace"]), "assets": d(m["files"]["add"]), "services": m["services"]["user"],
                "packages": m["needs"]["packages"] + m["needs"]["flatpaks"], "system": m["system"]["requires"],
                "systemNote": m["system"]["note"],
                "hooks": [h for h in ("enter", "exit") if m["hooks"][h]]}

    # ------------------------------------------------------------------------------------------------ switching
    def _preview(self, target, kind: str) -> None:
        def work():
            return engine.plan(target)

        def done(pl: engine.Plan):
            self._plan, self._plan_kind = pl, kind
            hooks = [{"who": "The new rice" if w == "enter" else "Your current rice", "which": w, "text": t.strip()}
                     for w, t in pl.hooks.items()]
            self.previewReady.emit({
                "kind": kind, "name": pl.rice.name, "from": pl.cur.name if pl.cur else "",
                "same": bool(pl.cur and pl.cur.id == pl.rice.id),
                "changed": pl.desk.describe_all(pl.changed), "added": pl.desk.describe_all(pl.added),
                "aside": pl.desk.describe_all(pl.aside),
                "startupOff": pl.startup_off, "startupOn": pl.startup_on,
                "servicesOff": pl.services_off, "servicesOn": pl.services_on,
                "packages": pl.packages + pl.flatpaks, "unavailable": pl.unavailable,
                "systemMissing": pl.system_missing, "systemNote": pl.rice.m["system"]["note"],
                "hooks": hooks, "relogin": pl.relogin, "snapshot": bool(snapshots.available()),
                "nothing": not (pl.changed or pl.added or pl.aside or pl.services_on or pl.services_off),
            })
        self._work("Looking at what would change…", work, done)

    @Slot(str)
    def previewSwitch(self, rid: str) -> None:
        self._preview(rid, "switch")

    @Slot()
    def previewUndo(self) -> None:
        try:
            backup, _ = engine.undo_target()
            target = library.find(backup)
        except RicoError as e:
            self.error.emit(str(e) if "no switch" in str(e) else
                            "The backup from before the last switch is gone (only the newest are kept).")
            return
        self._preview(target, "undo")

    @Slot()
    def dropPreview(self) -> None:
        if self._plan:
            engine.discard_pending(self._plan.desk)
            self._plan = None

    @Slot()
    def confirmSwitch(self) -> None:
        pl, kind = self._plan, self._plan_kind
        if not pl:
            return
        self._plan = None

        def work():
            try:
                if pl.packages:
                    pm = packages.detect()
                    if pm:
                        self._progress("Installing the software the rice needs (asks for your password)…")
                        cmd = pm.install_command(pl.packages)
                        cmd = ["pkexec"] + cmd[1:] if cmd[0] == "sudo" else cmd
                        if run(cmd, timeout=3600).returncode != 0:
                            raise RicoError("Installing the software failed (or was cancelled), so nothing was changed.")
                for f in pl.flatpaks:
                    self._progress(f"Installing {f}…")
                    if run(["flatpak", "install", "-y", "--user", "flathub", f], timeout=3600).returncode != 0:
                        raise RicoError(f"Installing {f} failed, so nothing was changed.")
                engine.stage(pl, kind=kind, say=self._progress)
            except BaseException:
                if not engine.pending():
                    engine.discard_pending(pl.desk)
                raise
            if not pl.relogin:
                return {"name": pl.rice.name, "relogin": False, "ok": engine.apply_pending(log=self._progress) == "applied"}
            return {"name": pl.rice.name, "relogin": True, "ok": True}

        self._work(f"Switching to {pl.rice.name}…", work, self.switchDone.emit)

    @Slot()
    def cancelPending(self) -> None:
        self._work("Cancelling…", lambda: engine.cancel(say=self._progress),
                   lambda _r: self.info.emit("The waiting switch was cancelled. Nothing was changed."))

    @Slot()
    def logout(self) -> None:
        _logout()

    # ------------------------------------------------------------------------------------------------ saving
    @Slot(str, str, "QVariantList", bool)
    def save(self, name: str, description: str, extras: list, update_current: bool) -> None:
        """Save the current setup: as a new rice (`name`), or update the current rice."""
        cur = engine.current()
        name = name.strip()
        if update_current and cur and not cur.auto:
            rid, base, name = cur.id, cur.m, cur.name
        elif not name:
            self.error.emit("Give your setup a name.")
            return
        else:
            rid = library.slugify(name)
            existing = library.rices_dir() / f"{rid}.rice"
            base = library.load(existing).m if existing.exists() else None
        extras = [QUrl(e).toLocalFile() if str(e).startswith("file:") else str(e) for e in extras]
        desk = detect()

        def work():
            shot = library.take_screenshot(desk)
            self._call.emit(self.showWindow.emit)              # the screenshot is taken: the window may come back
            r = library.capture(desk, name, rice_id=rid, extras=extras, base=base, description=description.strip(),
                                screenshot=shot or False)
            if not engine.pending():
                engine.set_current(r.id)
            return r.name

        # the screenshot should show the desktop, not this window
        self.hideWindow.emit()
        QTimer.singleShot(700, lambda: self._work(f"Saving {name}… (themes and icons can take a minute)", work,
                                                  self.saved.emit, always=self.showWindow.emit))

    @Slot(str, result=bool)
    def nameTaken(self, name: str) -> bool:
        return bool(name.strip()) and (library.rices_dir() / f"{library.slugify(name)}.rice").exists()

    # ------------------------------------------------------------------------------------------------ sharing
    @Slot(str, str)
    def exportRice(self, rid: str, url: str) -> None:
        try:
            dest = library.export(library.find(rid), Path(QUrl(url).toLocalFile()))
            self.info.emit(f"Saved to {dest}. Share this one file; others add it with Rico's Import button.")
        except (RicoError, OSError) as e:
            self.error.emit(str(e))

    @Slot(str, bool)
    def importRice(self, url: str, replace: bool = False) -> None:
        src = Path(QUrl(url).toLocalFile())
        if not replace:
            try:
                r = library.load(src)
                if (library.rices_dir() / f"{r.id}.rice").exists():
                    self.importConflict.emit(url, r.name)
                    return
            except RicoError as e:
                self.error.emit(str(e))
                return
        self._work("Checking the rice file…", lambda: library.import_file(src, replace=replace).name,
                   lambda n: self.info.emit(f"Added {n}. Look at its details before switching to it."))

    @Slot(str)
    def deleteRice(self, rid: str) -> None:
        try:
            library.find(rid).path.unlink()
        except (RicoError, OSError) as e:
            self.error.emit(str(e))
        self.refresh()


def _pick_style() -> None:
    """KDE's style where installed (follows the Plasma theme), Fusion elsewhere (follows the system colours)."""
    if os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        return
    from PySide6.QtCore import QLibraryInfo
    qml = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.QmlImportsPath))
    os.environ["QT_QUICK_CONTROLS_STYLE"] = "org.kde.desktop" if (qml / "org/kde/desktop").is_dir() else "Fusion"


def main() -> int:
    import signal
    signal.signal(signal.SIGINT, signal.SIG_DFL)            # Ctrl+C in a terminal closes the window
    _pick_style()
    app = QApplication(sys.argv)          # not QGuiApplication: KDE's control style draws with Qt Widgets
    app.setApplicationName("Rico")
    app.setOrganizationName("rico")
    app.setDesktopFileName("rico")
    app.setWindowIcon(QIcon.fromTheme("preferences-desktop-theme-global", QIcon.fromTheme("preferences-desktop-theme")))
    backend = Backend()
    qml = QQmlApplicationEngine()
    qml.rootContext().setContextProperty("rico", backend)
    qml.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    if not qml.rootObjects():
        return 1
    app.aboutToQuit.connect(backend.dropPreview)           # closed during a preview: remove the unpacked copy
    return app.exec()
