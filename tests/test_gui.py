"""The window's backend, without a screen (Qt offscreen). Skipped when PySide6 isn't installed."""
import io
import os
import unittest
from contextlib import redirect_stdout

from helpers import FakeHome

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False

from rico import engine
from rico.cli import main


def rico(*args):
    with redirect_stdout(io.StringIO()):
        return main(list(args))


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestBackend(FakeHome):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, signal, timeout=15000):
        loop, got = QEventLoop(), []
        signal.connect(lambda *a: (got.append(a), loop.quit()))
        QTimer.singleShot(timeout, loop.quit)
        loop.exec()
        self.assertTrue(got, "timed out")
        return got[0]

    def test_list_preview_and_switch(self):
        from rico.gui.app import Backend
        self.kde_setup("Dark")
        rico("save", "Dark")
        self.kde_setup("Light")
        rico("save", "Light")
        b = Backend()
        self.assertEqual({r["id"] for r in b.rices}, {"dark", "light"})
        self.assertEqual(b.status["current"], "Light")
        self.assertFalse(b.status["canUndo"])

        b.previewSwitch("dark")
        (p,) = self.wait_for(b.previewReady)
        self.assertIn("Colours, fonts and icon theme", p["changed"])
        self.assertFalse(p["relogin"])

        b.confirmSwitch()
        (r,) = self.wait_for(b.switchDone)
        self.assertTrue(r["ok"])
        self.assertIn("ColorScheme=Dark", self.read(".config/kdeglobals"))
        engine.finish(notify=False)
        b.refresh()
        self.assertEqual(b.status["current"], "Dark")
        self.assertTrue(b.status["canUndo"])

    def test_preview_dropped(self):
        from rico.gui.app import Backend
        self.kde_setup("Dark")
        rico("save", "Dark")
        b = Backend()
        b.previewSwitch("dark")
        self.wait_for(b.previewReady)
        b.dropPreview()
        self.assertFalse(engine.pending_dir().exists())

    def test_import_asks_before_replacing(self):
        from rico import library
        from PySide6.QtCore import QUrl
        from rico.gui.app import Backend
        self.kde_setup("Dark")
        rico("save", "Dark")
        f = self.tmp / "dark.rice"
        library.export(library.find("dark"), f)
        b = Backend()
        asked = []
        b.importConflict.connect(lambda url, name: asked.append(name))
        b.importRice(QUrl.fromLocalFile(str(f)).toString(), False)
        self.assertEqual(asked, ["Dark"])
        b.importRice(QUrl.fromLocalFile(str(f)).toString(), True)
        (msg,) = self.wait_for(b.info)
        self.assertIn("Added Dark", msg)

    def test_errors_are_plain(self):
        from rico.gui.app import Backend
        b = Backend()
        b.previewUndo()
        # no switch yet: an error message, not an exception
        self.assertEqual(b.busy, "")


if __name__ == "__main__":
    unittest.main()
