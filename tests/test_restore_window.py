"""The Restore points window, and the points the app makes by itself.
Needs tkinter and a display."""

import json
import unittest
from unittest import mock

from skyrimdl import mo2addon
from tests import test_ready_window as ready
from tests.test_run_all import HAVE_TK

if HAVE_TK:
    from tkinter import messagebox
    from skyrimdl.gui import restore as window_mod


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class RestoreTests(unittest.TestCase):
    setUp, app, pump = ready.ReadyTests.setUp, ready.ReadyTests.app, ready.ReadyTests.pump
    start, plugins = ready.ReadyTests.start, ready.ReadyTests.plugins

    def open(self, app, root, mo2=True):
        patch = mock.patch.object(window_mod, "process_running", lambda image: mo2)
        patch.start()
        self.addCleanup(patch.stop)
        app.check_menu.invoke("Restore points\u2026")
        root.update()
        return app._restore_window

    def rows(self, window):
        return [window.tree.item(r)["text"] and window.tree.item(r)["values"][0] for r in window.tree.get_children()]

    def mods(self, text):
        (self.profile / "modlist.txt").write_text(text)

    def test_save_one_and_go_back_with_mo2_closed(self):
        app, root = self.start()
        window = self.open(app, root, mo2=False)
        self.assertEqual(self.rows(window), [])
        self.assertEqual(str(window.back_btn.cget("state")), "disabled")
        window.save_btn.invoke()
        self.assertEqual(self.rows(window), ["Saved by you"])
        before = (self.profile / "modlist.txt").read_bytes()
        self.mods("-MCM Helper\n+New\n+Patch\n+Voice\n")
        window.tree.selection_set(window.tree.get_children()[0])
        root.update()
        self.assertIn("switches 1 mod on", window.said.cget("text"))
        self.assertIn("1 mod added since", window.said.cget("text"))
        window.back_btn.invoke()
        self.assertNotEqual((self.profile / "modlist.txt").read_bytes(), before)        # answered no
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.back_btn.invoke()
        self.assertEqual((self.profile / "modlist.txt").read_bytes(), before)
        self.assertEqual(self.rows(window), ["Before going back", "Saved by you"])      # so it can be undone

    def test_with_mo2_open_its_add_on_does_it(self):
        app, root = self.start()
        window = self.open(app, root)
        window.save_btn.invoke()
        now = (self.profile / "modlist.txt").read_bytes()
        self.mods("-MCM Helper\n+Patch\n+Voice\n")
        window.tree.selection_set(window.tree.get_children()[0])
        root.update()
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.back_btn.invoke()
        asked = json.loads((self.downloads / mo2addon.TODO_FILE).read_text())
        (what, profile, path), = asked["do"]
        self.assertEqual((what, profile), ("restore", "Main"))
        self.assertTrue(path.endswith(".zip"))
        self.assertNotEqual((self.profile / "modlist.txt").read_bytes(), now)   # the app leaves the files alone
        self.assertEqual(str(window.back_btn.cget("state")), "disabled")
        mo2addon._write_whole(mo2addon.status_path().with_name(mo2addon.DID_FILE),
                              json.dumps({"id": asked["id"], "done": 1, "failed": []}))
        self.assertTrue(self.pump(root, lambda: "is back" in window.said.cget("text")))

    def test_mo2_that_does_not_answer(self):
        app, root = self.start()
        app.FIX_PATIENCE = 0.2
        window = self.open(app, root)
        window.save_btn.invoke()
        self.mods("-MCM Helper\n")
        window.tree.selection_set(window.tree.get_children()[0])
        root.update()
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.back_btn.invoke()
        self.assertTrue(self.pump(root, lambda: "nothing was changed" in window.said.cget("text")))
        self.assertFalse((self.downloads / mo2addon.TODO_FILE).exists())

    def test_one_is_made_before_installing_and_before_a_fix(self):
        app, root = self.start()
        app.keep_point("Before installing")
        app.keep_point("Before installing")
        self.mods("+Patch\n")
        app.keep_point("Before Ready to play? fixes")
        window = self.open(app, root)
        self.assertEqual(self.rows(window), ["Before Ready to play? fixes", "Before installing"])
        with mock.patch.object(window_mod.restore, "save", side_effect=OSError("disk full")):
            app.keep_point("x")         # never in the way of what you were doing

    def test_the_buttons_make_one(self):
        app, root = self.start()
        made = []
        app.keep_point = made.append
        window = ready.ReadyTests.check(self, app, root)
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.all_btn.invoke()
        self.assertEqual(made, ["Before Ready to play? fixes"])

    def test_delete(self):
        app, root = self.start()
        window = self.open(app, root)
        window.save_btn.invoke()
        window.tree.selection_set(window.tree.get_children()[0])
        root.update()
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.delete_btn.invoke()
        self.assertEqual(self.rows(window), [])


if __name__ == "__main__":
    unittest.main()
