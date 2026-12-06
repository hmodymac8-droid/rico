import io
import os
import tarfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from helpers import FakeHome

from rico import archive, engine, library, manifest
from rico.cli import main
from rico.desktops import detect
from rico.util import RicoError, rel_unit


def rico(*args) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(list(args))
    return code, out.getvalue()


class TestManifest(unittest.TestCase):
    def test_roundtrip(self):
        m = manifest.new()
        m["rice"].update(id="my-rice", name='Quote " and ünïcode', auto=True)
        m["files"]["replace"] = [".config/kdeglobals"]
        self.assertEqual(manifest.loads(manifest.dumps(m)), manifest.normalize(m))

    def test_rejects_unsafe(self):
        for files in ([".config/../../etc/passwd"], ["/etc/passwd"], [""]):
            m = manifest.new()
            m["rice"]["id"] = "x"
            m["files"]["replace"] = files
            with self.assertRaises(RicoError):
                manifest.normalize(m)

    def test_rejects_newer_format(self):
        with self.assertRaises(RicoError):
            manifest.loads('[rico]\nformat = 99\n[rice]\nid = "x"\n')


class TestCaptureAndSwitch(FakeHome):
    def test_capture_takes_used_themes_only(self):
        self.kde_setup("Dark")
        code, out = rico("save", "Dark Setup")
        self.assertEqual(code, 0, out)
        r = library.find("dark-setup")
        self.assertIn(".config/kdeglobals", r.m["files"]["replace"])
        self.assertIn(".local/share/icons/MyIcons", r.m["files"]["add"])
        self.assertIn(".local/share/icons/BaseIcons", r.m["files"]["add"])     # inherited
        self.assertNotIn(".local/share/icons/Unused", r.m["files"]["add"])
        self.assertEqual(engine.state()["current"], "dark-setup")

    def test_switch_offline_and_undo(self):
        self.kde_setup("Dark")
        rico("save", "Dark")
        # change the setup and save it as a second rice
        self.kde_setup("Light", icons="LightIcons")
        self.write(".config/autostart/bar.desktop", "[Desktop Entry]\nExec=bar\n")
        rico("save", "Light")
        self.assertEqual(engine.state()["current"], "light")

        code, out = rico("switch", "dark", "--yes")             # no desktop running: applied right away
        self.assertEqual(code, 0, out)
        self.assertIn("ColorScheme=Dark", self.read(".config/kdeglobals"))
        self.assertFalse(self.exists(".config/autostart/bar.desktop"), "Light's startup item must be put aside")
        self.assertTrue(self.exists(".local/share/icons/LightIcons"), "assets are never removed")
        self.assertEqual(engine.state()["current"], "dark")
        self.assertTrue(self.exists(".config/autostart/rico-finish.desktop"))
        engine.finish(notify=False)
        self.assertFalse(self.exists(".config/autostart/rico-finish.desktop"))

        code, out = rico("undo", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("ColorScheme=Light", self.read(".config/kdeglobals"))
        self.assertTrue(self.exists(".config/autostart/bar.desktop"))

    def test_running_desktop_waits_for_login(self):
        self.kde_setup("Dark")
        rico("save", "Dark")
        self.kde_setup("Light")
        rico("save", "Light")
        os.environ["RICO_TEST_RUNNING"] = "1"
        code, out = rico("switch", "dark", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("Log out", out)
        self.assertIn("ColorScheme=Light", self.read(".config/kdeglobals"), "nothing changes while Plasma runs")
        hook = self.home / ".config/plasma-workspace/env/rico-apply.sh"
        self.assertTrue(hook.exists())
        # what startplasma does at the next login: source the env script, with Plasma not running yet
        os.environ["RICO_TEST_RUNNING"] = "0"
        import subprocess
        subprocess.run(["sh", "-c", f'. "{hook}"; echo still-running'], check=True, capture_output=True)
        self.assertIn("ColorScheme=Dark", self.read(".config/kdeglobals"))
        self.assertFalse(hook.exists(), "the hook removes itself")
        self.assertEqual(engine.pending()["stage"], "applied")

    def test_cancel(self):
        self.kde_setup("Dark")
        rico("save", "Dark")
        self.kde_setup("Light")
        rico("save", "Light")
        os.environ["RICO_TEST_RUNNING"] = "1"
        rico("switch", "dark", "--yes")
        code, out = rico("cancel")
        self.assertIn("cancelled", out)
        self.assertIsNone(engine.pending())
        self.assertFalse(self.exists(".config/plasma-workspace/env/rico-apply.sh"))

    def test_failed_apply_rolls_back(self):
        self.kde_setup("Dark")
        rico("save", "Dark")
        self.kde_setup("Light")
        self.write(".config/sirca/config.json", "{}")
        rico("save", "Light", "--add", "~/.config/sirca")
        before = self.read(".config/kdeglobals")
        os.environ["RICO_TEST_FAIL_APPLY"] = "1"
        try:
            code, out = rico("switch", "dark", "--yes")
        finally:
            del os.environ["RICO_TEST_FAIL_APPLY"]
        self.assertEqual(code, 1)
        self.assertEqual(self.read(".config/kdeglobals"), before)
        self.assertTrue(self.exists(".config/sirca/config.json"))
        self.assertEqual(engine.state()["current"], "light")
        self.assertEqual(engine.pending()["stage"], "failed")

    def test_extra_paths_and_services_follow_the_rice(self):
        self.kde_setup("Dark")
        self.write(".config/sirca/config.json", '{"a": 1}')
        self.write(".config/systemd/user/sirca.service", "[Service]\nExecStart=true\n")
        wants = self.home / ".config/systemd/user/graphical-session.target.wants"
        wants.mkdir(parents=True)
        os.symlink(self.home / ".config/systemd/user/sirca.service", wants / "sirca.service")
        rico("save", "Glass", "--add", "~/.config/sirca")
        self.assertEqual(library.find("glass").m["services"]["user"], ["sirca.service"])
        (wants / "sirca.service").unlink()
        self.kde_setup("Light")
        rico("save", "Plain")
        self.assertEqual(library.find("plain").m["services"]["user"], [])
        rico("switch", "glass", "--yes")
        self.assertIn("enable sirca.service", self.read("systemctl.log"))
        engine.finish(notify=False)
        rico("switch", "plain", "--yes")
        self.assertFalse(self.exists(".config/sirca"), "the old rice's own settings are put aside")
        self.assertIn("disable sirca.service", self.read("systemctl.log"))
        engine.finish(notify=False)
        rico("switch", "glass", "--yes")
        self.assertEqual(self.read(".config/sirca/config.json"), '{"a": 1}')

    def test_absolute_links_become_relative(self):
        self.kde_setup("Dark")
        target = self.home / ".local/share/icons/BaseIcons/scalable/apps"
        os.symlink(target, self.home / ".local/share/icons/MyIcons/apps-link")
        rico("save", "Dark")
        names = {}
        with archive.open_read(library.find("dark").path) as tf:
            for m in tf:
                if m.issym():
                    names[m.name] = m.linkname
        link = names["files/.local/share/icons/MyIcons/apps-link"]
        self.assertFalse(link.startswith("/"), link)
        self.assertEqual(link, "../BaseIcons/scalable/apps")

    def test_unchanged_parts_are_not_unpacked(self):
        self.kde_setup("Dark")
        rico("save", "Dark")
        self.write(".config/kwinrc", "[Plugins]\nchanged=true\n")
        pl = engine.plan("dark", check_packages=False)
        self.assertEqual(pl.changed, [".config/kwinrc"])
        self.assertIn(".local/share/icons/MyIcons", pl.same)
        self.assertFalse((pl.staged / "files/.local/share/icons/MyIcons").exists())
        self.assertTrue((pl.staged / "files/.config/kwinrc").exists())
        engine.discard_pending(pl.desk)

    def test_hooks_survive_partial_unpacking(self):
        self.kde_setup("Dark")
        rico("save", "Dark", "--enter-hook", "echo entered > \"$HOME/entered\"")
        self.kde_setup("Light")
        rico("save", "Light")
        code, out = rico("switch", "dark", "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("echo entered", out, "scripts are shown before they run")
        engine.finish(notify=False)
        self.assertTrue(self.exists("entered"))

    def test_home_path_follows_the_user(self):
        self.kde_setup("Dark")
        wall = self.write("Pictures/wall.jpg", "jpg")
        self.write(".config/mybar/config.json", f'{{"wallpaper": "{wall}", "other": "{self.home}2/x"}}')
        self.write(".config/mybar/run.log", "secret log")
        self.write(".config/mybar/config.json.bak-1", "old")
        rico("save", "Dark", "--add", "~/.config/mybar")
        with archive.open_read(library.find("dark").path) as tf:
            names, texts = [], {}
            for m in tf:
                names.append(m.name)
                if m.name.endswith("config.json"):
                    texts[m.name] = tf.extractfile(m).read().decode()
        self.assertNotIn(str(self.home) + "/", "".join(texts.values()), "the home path is not stored")
        self.assertIn(f"{self.home}2/x", "".join(texts.values()), "a different folder that only starts the same is kept")
        self.assertFalse([n for n in names if n.endswith(".log") or ".bak" in n], "logs and backups stay out")
        # same user: nothing to change
        pl = engine.plan("dark", check_packages=False)
        self.assertNotIn(".config/mybar", pl.changed)
        engine.discard_pending(pl.desk)
        # another user, another home folder
        export = self.tmp / "dark.rice"
        library.export(library.find("dark"), export)
        os.environ["HOME"] = str(self.tmp / "friend")
        (self.tmp / "friend").mkdir()
        rico("import", str(export))
        code, out = rico("switch", "dark", "--yes")
        self.assertEqual(code, 0, out)
        cfg = (self.tmp / "friend/.config/mybar/config.json").read_text()
        self.assertIn(str(self.tmp / "friend") + "/Pictures/wall.jpg", cfg)

    def test_dry_run_changes_nothing(self):
        self.kde_setup("Dark")
        rico("save", "Dark")
        self.kde_setup("Light")
        code, out = rico("switch", "dark", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("dry run", out)
        self.assertIn("ColorScheme=Light", self.read(".config/kdeglobals"))
        self.assertIsNone(engine.pending())

    def test_export_import(self):
        self.kde_setup("Dark")
        rico("save", "Dark")
        out_dir = self.tmp / "share"
        out_dir.mkdir()
        rico("export", "dark", str(out_dir))
        library.find("dark").path.unlink()
        code, out = rico("import", str(out_dir / "dark.rice"))
        self.assertEqual(code, 0, out)
        self.assertEqual(library.find("dark").name, "Dark")


class TestUnsafeArchives(FakeHome):
    def _bad_rice(self, name: str, **kw) -> Path:
        m = manifest.new()
        m["rice"]["id"] = "bad"
        p = self.tmp / "bad.rice"
        with archive.open_write(p) as tf:
            archive.add_bytes(tf, "rice.toml", manifest.dumps(m).encode())
            info = tarfile.TarInfo(name)
            for k, v in kw.items():
                setattr(info, k, v)
            if info.isreg():
                tf.addfile(info, io.BytesIO(b""))
            else:
                tf.addfile(info)
        return p

    def test_refuses_path_escape(self):
        for p in (self._bad_rice("files/../../evil"), self._bad_rice("/etc/evil"), self._bad_rice("other/x")):
            with self.assertRaises(RicoError):
                archive.extract(p, self.tmp / "out")

    def test_refuses_writing_through_symlink(self):
        p = self.tmp / "bad.rice"
        m = manifest.new()
        m["rice"]["id"] = "bad"
        with archive.open_write(p) as tf:
            archive.add_bytes(tf, "rice.toml", manifest.dumps(m).encode())
            link = tarfile.TarInfo("files/link")
            link.type, link.linkname = tarfile.SYMTYPE, "/tmp"
            tf.addfile(link)
            archive.add_bytes(tf, "files/link/evil", b"x")
        with self.assertRaises(RicoError):
            archive.extract(p, self.tmp / "out")
        self.assertFalse(Path("/tmp/evil").exists())

    def test_refuses_hardlink_outside(self):
        p = self._bad_rice("files/x", type=tarfile.LNKTYPE, linkname="/etc/passwd")
        with self.assertRaises(RicoError):
            archive.extract(p, self.tmp / "out")


class TestPaths(FakeHome):
    def test_rel_unit(self):
        self.assertEqual(rel_unit("~/.config/waybar"), ".config/waybar")
        self.assertEqual(rel_unit(str(self.home / ".config/x")), ".config/x")
        for bad in ("~/.config", "/etc/x", "~/../other", "~"):
            with self.assertRaises(RicoError):
                rel_unit(bad)

    def test_detect_kde(self):
        self.assertEqual(detect().id, "kde")


if __name__ == "__main__":
    unittest.main()
