"""The Ready to play? window, over a real MO2 folder and the add-on's own code.
Needs tkinter and a display."""

import json
import unittest
from unittest import mock

from skyrimdl import mo2addon
from tests import test_run_all as base
from tests.test_run_all import HAVE_TK
from tests.test_setupcheck import dll, plugin, version_data

if HAVE_TK:
    from tkinter import messagebox


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class ReadyTests(unittest.TestCase):
    setUp, app = base.RunAllTests.setUp, base.RunAllTests.app
    pump = base.RunAllTests.pump

    def start(self):
        app, root, inst = self.app("automatic")
        game = inst / "Skyrim"
        plugin(game / "Data" / "Skyrim.esm")
        (game / "skse64_1_6_1170.dll").write_bytes(b"x")
        ini = inst / "ModOrganizer.ini"
        ini.write_text(f"[General]\nselected_profile=Main\ngamePath={game.as_posix()}\n" + ini.read_text())
        plugin(inst / "mods" / "MCM Helper" / "MCMHelper.esp", ["Skyrim.esm"])
        plugin(inst / "mods" / "Patch" / "Patch.esp", ["Gone.esp"])
        dll(inst / "mods" / "Voice" / "SKSE" / "Plugins" / "v.dll", {"SKSEPlugin_Version": version_data([(1, 7, 104)])})
        (inst / "mods" / "Voice" / "meta.ini").write_text("[General]\nmodid=1000\n")
        self.profile = inst / "profiles" / "Main"
        self.profile.mkdir(parents=True)
        (self.profile / "modlist.txt").write_text("+MCM Helper\n+Patch\n+Voice\n")
        self.plugins(["MCMHelper.esp", "*Patch.esp"])
        app._target_game().version or app.version_var.set("1.6.1170")
        app._mo2_addon_ready = lambda target: True
        self.downloads = app._target().downloads_dir()
        self.downloads.mkdir(exist_ok=True)
        return app, root

    def plugins(self, lines):
        (self.profile / "plugins.txt").write_text("\n".join(lines))
        (self.profile / "loadorder.txt").write_text("\n".join(n.lstrip("*") for n in lines))

    def check(self, app, root):
        app.check_menu.invoke("Ready to play?")
        self.assertTrue(self.pump(root, lambda: getattr(app, "_ready_window", None) is not None))
        return app._ready_window

    def test_it_says_what_is_wrong_and_has_mo2_fix_it(self):
        app, root = self.start()
        window = self.check(app, root)
        self.assertEqual(window.head.cget("text"), "Not ready yet: 1 thing that would stop the game, 2 that quietly "
                         "do nothing.")
        rows = {window.tree.item(r)["text"]: window.tree.item(r)["values"] for r in window.rows}
        self.assertEqual(rows["Patch.esp"][::2], ["Patch", "Switch this plugin off"])
        self.assertEqual(rows["MCMHelper.esp"][::2], ["MCM Helper", "Switch it on"])
        self.assertEqual(rows["v.dll"][0], "Voice")
        self.assertEqual(window.all_btn.cget("text"), "Fix all 2")
        # the whole reason of the row you click, however long
        window.tree.selection_set([r for r, p in window.rows.items() if p.what == "Patch.esp"])
        root.update()
        self.assertEqual(window.said.cget("text"), "Patch.esp needs Gone.esp, which isn't installed.")
        window.all_btn.invoke()
        self.assertIn("switch 1 plugin(s) on, switch 1 plugin(s) off", self.boxes[-1][1][1])
        self.assertFalse((self.downloads / mo2addon.TODO_FILE).exists())        # answered no
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.all_btn.invoke()
        asked = json.loads((self.downloads / mo2addon.TODO_FILE).read_text())
        self.assertEqual(sorted(asked["do"]), [["plugin_off", "Patch.esp"], ["plugin_on", "MCMHelper.esp"]])
        self.assertEqual(str(window.all_btn.cget("state")), "disabled")
        # MO2 does it
        self.plugins(["*MCMHelper.esp", "Patch.esp"])
        answer = mo2addon.status_path().with_name(mo2addon.DID_FILE)
        answer.parent.mkdir(parents=True, exist_ok=True)
        answer.write_text(json.dumps({"id": asked["id"], "done": 2, "failed": []}))
        self.assertTrue(self.pump(root, lambda: [p.kind for p in window.report.problems] == ["version"]))
        self.assertEqual(str(window.all_btn.cget("state")), "disabled")

    def test_skse_missing_is_said_first(self):
        app, root = self.start()
        (app._target().instance_dir / "Skyrim" / "skse64_1_6_1170.dll").unlink()
        window = self.check(app, root)
        self.assertTrue(window.head.cget("text").startswith("Not ready yet: SKSE not there for your game version, 1 "))

    def test_it_says_when_mo2_is_still_installing(self):
        app, root = self.start()
        mo2addon.write_plan(self.downloads, [], auto_install=True)
        plan = json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())
        for state, said in (("installing", True), ("done", False)):
            path = mo2addon.status_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"plan": plan["id"], "state": state, "installed": 2, "total": 9, "at": 9e9}))
            window = self.check(app, root)
            self.assertEqual("2 of 9 installed" in window.note.cget("text"), said, state)
            window.destroy()
            app._ready_window = None

    def test_an_mo2_that_isnt_open_changes_nothing_later(self):
        app, root = self.start()
        window = self.check(app, root)
        app.FIX_PATIENCE = 0.0
        window.tree.selection_set([r for r, p in window.rows.items() if p.what == "Patch.esp"])
        root.update()
        window.fix_btn.invoke()
        self.assertTrue(self.pump(root, lambda: "didn't answer" in window.said.cget("text")))
        self.assertFalse((self.downloads / mo2addon.TODO_FILE).exists())
        self.assertEqual(str(window.fix_btn.cget("state")), "normal")


if __name__ == "__main__":
    unittest.main()
