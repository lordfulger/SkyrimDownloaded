"""The windows of Ready to play? and Light plugins. Needs tkinter and a display."""

import json
import unittest
from unittest import mock

from skyrimdl import lightplugins, mo2addon
from tests import test_light_window as light, test_ready_window as ready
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


if __name__ == "__main__":
    unittest.main()
