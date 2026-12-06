"""A throw-away home folder with a small KDE setup, and fake system commands, so tests never touch the real desktop."""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

FAKE_BIN = {
    # "is a desktop running?" is answered by the RICO_TEST_RUNNING variable
    "pgrep": '[ "$RICO_TEST_RUNNING" = 1 ]',
    "systemctl": 'echo "$@" >> "$HOME/systemctl.log"',
    "snapper": "exit 1",
    "timeshift": "exit 1",
    "notify-send": 'echo "$@" >> "$HOME/notify.log"',
    "spectacle": "exit 1",
    "plasmashell": 'echo "plasmashell 6.8.4"',
}


class FakeHome(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rico-test-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        bindir = self.tmp / "bin"
        bindir.mkdir()
        for name, body in FAKE_BIN.items():
            p = bindir / name
            p.write_text(f"#!/bin/sh\n{body}\n")
            p.chmod(0o755)
        self._env = dict(os.environ)
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
            os.environ.pop(k, None)
        os.environ.update(HOME=str(self.home), XDG_CURRENT_DESKTOP="KDE", RICO_NO_SCREENSHOT="1",
                          RICO_TEST_RUNNING="0", PATH=f"{bindir}:/usr/bin:/bin")
        from rico import packages
        packages._TABLE = None

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------------ building setups
    def write(self, rel: str, text: str) -> Path:
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def read(self, rel: str) -> str:
        return (self.home / rel).read_text()

    def exists(self, rel: str) -> bool:
        return os.path.lexists(self.home / rel)

    def kde_setup(self, colors: str, icons: str = "MyIcons"):
        self.write(".config/kdeglobals", f"[General]\nColorScheme={colors}\n\n[Icons]\nTheme={icons}\n")
        self.write(".config/kwinrc", f"[Plugins]\nblurEnabled={'true' if colors == 'Dark' else 'false'}\n")
        self.write(f".local/share/color-schemes/{colors}.colors", f"[General]\nName={colors}\n")
        self.write(f".local/share/icons/{icons}/index.theme", "[Icon Theme]\nName=x\nInherits=BaseIcons,hicolor\n")
        self.write(f".local/share/icons/{icons}/scalable/apps/a.svg", "<svg/>")
        self.write(".local/share/icons/BaseIcons/index.theme", "[Icon Theme]\nName=base\n")
        self.write(".local/share/icons/BaseIcons/scalable/apps/b.svg", "<svg/>")
        self.write(".local/share/icons/Unused/index.theme", "[Icon Theme]\nName=unused\n")
