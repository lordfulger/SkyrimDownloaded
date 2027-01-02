"""The windows of Ready to play? and Light plugins. Needs tkinter and a display."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from skyrimdl import lightplugins, listcheck, mo2addon
from tests import test_light_window as light, test_ready_window as ready
from tests.test_listcheck import opt, plan
from tests.test_run_all import HAVE_TK
from tests.test_setupcheck import plugin

if HAVE_TK:
    from tkinter import messagebox


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class ReadyTests(unittest.TestCase):
    setUp, app, pump = ready.ReadyTests.setUp, ready.ReadyTests.app, ready.ReadyTests.pump
    start, plugins, check = ready.ReadyTests.start, ready.ReadyTests.plugins, ready.ReadyTests.check

    def test_fix_all_leaves_off_what_the_game_has_no_room_for(self):
        app, root = self.start()
        mods = app._target().mods_dir()
        names = [f"P{i}.esp" for i in range(254)]
        for name in names + ["Extra.esp"]:
            plugin(mods / "MCM Helper" / name, flags=0)
        plugin(mods / "MCM Helper" / "MCMHelper.esp", ["Skyrim.esm"], flags=0)
        plugin(mods / "Patch" / "Patch.esp", ["MCMHelper.esp"])
        self.plugins(["*" + n for n in names] + ["MCMHelper.esp", "*Patch.esp", "Extra.esp"])
        window = self.check(app, root)
        self.assertEqual(window.head.cget("text"), "Not ready yet: 1 thing that would stop the game, 2 that quietly do nothing.")
        self.assertEqual(window.all_btn.cget("text"), "Fix all 1")
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.all_btn.invoke()
        asked = json.loads((self.downloads / mo2addon.TODO_FILE).read_text())
        self.assertEqual(asked["do"], [["plugin_on", "MCMHelper.esp"]])

    def test_no_game_folder(self):
        app, root = self.start()
        (app._target().instance_dir / "Skyrim" / "Data" / "Skyrim.esm").unlink()
        window = self.check(app, root)
        self.assertTrue(window.head.cget("text").startswith("Not ready yet: your game folder wasn't found, 1 thing"))


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class LightTests(unittest.TestCase):
    setUp, app, pump = light.LightWindowTests.setUp, light.LightWindowTests.app, light.LightWindowTests.pump
    start, install, open = light.LightWindowTests.start, light.LightWindowTests.install, light.LightWindowTests.open

    def test_it_goes_by_the_version_of_your_game(self):
        real, asked = lightplugins.check, []
        with mock.patch.object(lightplugins, "check", lambda *a, **k: asked.append(k.get("game")) or real(*a, **k)):
            self.open()
        self.assertEqual(asked, [(1, 6, 1170)])


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class SpaceTests(unittest.TestCase):
    def test_what_is_downloaded_still_has_to_be_installed(self):
        from skyrimdl.gui.app import App
        files, tmp = [opt(1, "Here", size=100), opt(2, "Done", size=1000), opt(3, "New", size=10000),
                      opt(4, "Noted by its archive only", size=5000)], Path(tempfile.mkdtemp())
        target = N(name="Mod Organizer 2", downloads_dir=lambda: tmp, mods_dir=lambda: tmp / "mods",
                   existing=lambda o: o.file_id in (1, 2, 4),
                   archive_of=lambda fid: tmp / f"{fid}.7z" if fid in (1, 2, 4) else None,
                   installed=lambda: {"files": {(1, 2): "1"}, "archives": {"4.7z"}})
        window = N(install_var=N(get=lambda: True), _installed_in_mo2=lambda t: App._installed_in_mo2(None, t))
        whole = plan(1, "A", files, [1, 2, 3, 4])
        space, = App._space_for(window, target, [N(plan=whole, option=o) for o in files])
        self.assertEqual(space.need, 10000 + int(10100 * listcheck.INSTALL_FACTOR))


if __name__ == "__main__":
    unittest.main()
