"""The Light plugins window. Needs tkinter and a display."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skyrimdl import lightplugins, mo2addon
from skyrimdl.plugincount import read_header
from tests import test_connect_window as connect
from tests.test_lightplugins import esp
from tests.test_run_all import HAVE_TK

if HAVE_TK:
    from tkinter import messagebox

    from skyrimdl.gui import light as gui


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class LightWindowTests(unittest.TestCase):
    setUp, app, pump = connect.ConnectTests.setUp, connect.ConnectTests.app, connect.ConnectTests.pump
    start, install = connect.ConnectTests.start, connect.ConnectTests.install

    def open(self, mo2=False):
        app, root = self.start()
        mods = app._target().mods_dir()
        self.sky = esp(mods / "SkyUI" / "SkyUI_SE.esp", [("WEAP", 0x01000800)])
        self.far = esp(mods / "My Fences" / "Fences.esp", [("WEAP", 0x01005000)])
        profile = mods.parent / "profiles" / "Main"
        (mods.parent / "ModOrganizer.exe").write_text("")
        (profile / "plugins.txt").write_text("*SkyUI_SE.esp\n*Fences.esp\n")
        (profile / "loadorder.txt").write_text("SkyUI_SE.esp\nFences.esp\n")
        running = mock.patch.object(gui, "process_running", lambda image: mo2 and image == "ModOrganizer.exe")
        running.start()
        self.addCleanup(running.stop)
        kept = Path(tempfile.mkdtemp()) / "light.json"
        for name in ("_Kept",):
            real = getattr(lightplugins, name)
            patch = mock.patch.object(lightplugins, name, lambda path=None: real(path or kept))
            patch.start()
            self.addCleanup(patch.stop)
        app.check_menu.invoke("Light plugins")
        self.assertTrue(self.pump(root, lambda: getattr(app, "_light_window", None) is not None and not app.busy))
        root.update()
        return app, root, app._light_window

    def kinds(self, window):
        return {r.plugin: r.kind for r in window.rows.values()}

    def test_all_that_can_be_and_back(self):
        app, root, window = self.open()
        self.assertEqual(self.kinds(window), {"SkyUI_SE.esp": "ready", "Fences.esp": "xedit"})
        self.assertIn("2 regular plugins", window.head.cget("text"))
        with mock.patch.object(messagebox, "askokcancel", return_value=False):
            window.all_btn.invoke()
        self.assertEqual(read_header(self.sky), (False, False))         # you said no
        with mock.patch.object(messagebox, "askokcancel", return_value=True) as ask:
            window.all_btn.invoke()
            self.assertIn("save", ask.call_args[0][1])
            self.assertTrue(self.pump(root, lambda: self.kinds(window).get("SkyUI_SE.esp") == "made"))
        self.assertEqual((read_header(self.sky), read_header(self.far)), ((True, False), (False, False)))
        self.assertEqual(str(window.all_btn.cget("state")), "disabled")
        row = next(r for r, x in window.rows.items() if x.kind == "made")
        window.tree.selection_set(row)
        root.update()
        window.back_btn.invoke()
        self.assertTrue(self.pump(root, lambda: self.kinds(window).get("SkyUI_SE.esp") == "ready"))
        self.assertEqual(read_header(self.sky), (False, False))

    def test_an_open_mo2_is_asked_to_read_them_again(self):
        app, root, window = self.open(mo2=True)
        asked = []
        with mock.patch.object(messagebox, "askokcancel", return_value=True), \
                mock.patch.object(mo2addon, "addon_installed", lambda exe: True), \
                mock.patch.object(mo2addon, "ask_addon", lambda downloads, do: asked.append(do) or "1"), \
                mock.patch.object(mo2addon, "addon_did", lambda asked: {"done": 1, "failed": []}):
            window.all_btn.invoke()
            self.assertTrue(self.pump(root, lambda: "MO2 shows" in window.said.cget("text")))
        self.assertEqual(asked, [[("refresh", "")]])

    def test_an_mo2_without_the_add_on(self):
        app, root, window = self.open(mo2=True)
        with mock.patch.object(messagebox, "askokcancel", return_value=True), \
                mock.patch.object(mo2addon, "addon_installed", lambda exe: False):
            window.all_btn.invoke()
            self.assertTrue(self.pump(root, lambda: "F5" in window.said.cget("text")))

    def test_not_while_the_game_runs(self):
        app, root, window = self.open()
        with mock.patch.object(gui, "process_running", lambda image: image == "SkyrimSE.exe"):
            window.all_btn.invoke()
        self.assertIn("Close the game", window.said.cget("text"))
        self.assertEqual(read_header(self.sky), (False, False))

    def test_from_ready_to_play(self):
        app, root, window = self.open()
        window.destroy()
        from skyrimdl import setupcheck
        report = setupcheck.Report("Main", [setupcheck.Problem("limit", "300 regular plugins", "", "too many")])
        app._setup_checked(report, "")
        ready = app._ready_window
        ready.tree.selection_set(next(iter(ready.rows)))
        root.update()
        ready.fix_btn.invoke()
        self.assertTrue(self.pump(root, lambda: app._light_window.winfo_exists()))


if __name__ == "__main__":
    unittest.main()
