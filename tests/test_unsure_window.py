"""The Unsure choices window: what was left as the author has it, and choosing it yourself.
Needs tkinter and a display."""

import base64
import json
import unittest
from unittest import mock

from skyrimdl import mo2addon, review
from tests import test_connect_window as connect
from tests.test_review import archive
from tests.test_run_all import HAVE_TK

if HAVE_TK:
    from tkinter import messagebox


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class UnsureTests(unittest.TestCase):
    setUp, app, pump = connect.ConnectTests.setUp, connect.ConnectTests.app, connect.ConnectTests.pump
    start, install = connect.ConnectTests.start, connect.ConnectTests.install

    def open(self, installed=("a.esp", "hair.nif")):
        """The window, for a mod with one question, installed with its first option."""
        app, root = self.start()
        plan = self.fences
        opt = plan.selected_options()[0]
        opt.file_name = "Hair.zip"
        path = archive(self.downloads / "Hair.zip")
        opt.size_bytes = path.stat().st_size
        folder = app._target().mods_dir() / "My Fences"
        (folder / "fence.nif").unlink()
        for name in installed:
            (folder / name).write_text("x")
        (folder / "meta.ini").write_text(f"[General]\nmodid={plan.entry.mod_id}\ninstallationFile=Hair.zip\n")
        app.check_menu.invoke("Unsure choices")
        self.assertTrue(self.pump(root, lambda: getattr(app, "_unsure_window", None) is not None))
        root.update()
        return app, root, app._unsure_window, plan, opt

    def test_choosing_one_yourself(self):
        app, root, window, plan, opt = self.open()
        self.assertEqual(window.head.cget("text"), "1 choice nobody could make for you.")
        row, = window.rows
        self.assertEqual(window.tree.item(row)["values"][:2], ["Look > Hair", "Short"])
        window.tree.selection_set(row)
        root.update()
        self.assertEqual([b.cget("text") for b in window.boxes], ["Short", "Long"])
        self.assertEqual(window.value.get(), 0)
        window.boxes[1].invoke()
        root.update()
        self.assertIn("Very long", window.about.get("1.0", "end"))
        answer = review.Answers().of(plan.entry.mod_id)["Look > Hair"]
        self.assertEqual((answer["picked"], answer["of"]), (["Long"], ["Short", "Long"]))
        self.assertEqual(window.tree.item(row)["values"][1:], ["Long", "your choice - not installed like this yet"])
        self.assertEqual(window.head.cget("text"), "All of them are your own choice now.")
        # and have it installed like that
        made = []
        app.busy_with_list = lambda what: True      # (not in the middle of downloads: that plan would be lost)
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.install_btn.invoke()
        del app.busy_with_list
        self.assertEqual(made, [])
        app._install_some = lambda again, others=(): made.append(set(again)) or True
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.install_btn.invoke()
        self.assertEqual(made, [{opt.file_id}])

    def test_fine_as_it_is(self):
        app, root, window, plan, opt = self.open()
        row, = window.rows
        window.tree.selection_set(row)
        root.update()
        self.assertEqual(str(window.install_btn.cget("state")), "disabled")
        window.keep_btn.invoke()
        self.assertEqual(review.Answers().of(plan.entry.mod_id)["Look > Hair"]["picked"], ["Short"])
        self.assertEqual(window.tree.item(row)["values"][2], "your choice")
        self.assertEqual(str(window.install_btn.cget("state")), "disabled")      # it is installed like that
        window.forget_btn.invoke()
        self.assertEqual(review.Answers().of(plan.entry.mod_id), {})
        self.assertEqual(window.head.cget("text"), "1 choice nobody could make for you.")

    def test_the_answers_go_to_mo2_with_the_next_install(self):
        app, root, window, plan, opt = self.open()
        review.Answers().put(plan.entry.mod_id, "x", ["A"], ["A"])
        told = app._installer_options(app._target())([])
        self.assertEqual(told["answers"][str(plan.entry.mod_id)], review.Answers().of(plan.entry.mod_id))

    def test_the_author_s_picture(self):
        data = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
        with mock.patch.object(review.Item, "picture", lambda item, choice: data if choice.image else None):
            app, root, window, plan, opt = self.open()
            window.tree.selection_set(next(iter(window.rows)))
            root.update()
            window.boxes[1].invoke()
            self.assertTrue(self.pump(root, lambda: window.photo is not None))


del json, mo2addon

if __name__ == "__main__":
    unittest.main()
