"""The My setup window (Task 5). Needs a display: run with xvfb-run and a Python that has tkinter."""
import os
import unittest

try:
    import tkinter as tk
    HAVE_TK = bool(os.environ.get("DISPLAY")) or os.name == "nt"
except ImportError:
    HAVE_TK = False

from skyrimdl.setup import Setup


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class SetupWindowTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_answers_detection_and_save(self):
        from skyrimdl.gui.setup_window import SetupWindow
        win = SetupWindow(self.root, Setup(female_body="cbbe"), {"post": "enb"})
        self.assertEqual(win.vars["female_body"].get(), "CBBE")
        self.assertEqual(win.vars["post"].get(), "ENB")
        self.assertEqual(win.marks["post"].cget("text"), "detected")
        self.assertEqual(win.marks["female_body"].cget("text"), "")
        win.vars["texture"].set("4K")
        win.switches["add_required"].set(False)
        win.save()
        self.assertEqual((win.result.texture, win.result.female_body, win.result.post), ("4K", "cbbe", "enb"))
        self.assertIn("post", win.result.detected)
        self.assertFalse(win.result.add_required)

    def test_changing_a_detected_answer_makes_it_yours(self):
        from skyrimdl.gui.setup_window import SetupWindow
        win = SetupWindow(self.root, Setup(), {"post": "enb"})
        win.vars["post"].set("Community Shaders")
        win.save()
        self.assertEqual(win.result.post, "cs")
        self.assertNotIn("post", win.result.detected)

    def test_cancel_gives_nothing(self):
        from skyrimdl.gui.setup_window import SetupWindow
        win = SetupWindow(self.root, Setup(), {})
        win.cancel()
        self.assertIsNone(win.result)


if __name__ == "__main__":
    unittest.main()
