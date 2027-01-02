"""The Update mods button: newer files that fit are downloaded and installed over the old ones.
Drives the real window against the fake Nexus server; needs tkinter and a display."""

import json
import unittest
from unittest import mock

from tests import test_run_all as base
from tests.test_run_all import HAVE_TK

if HAVE_TK:
    import tkinter as tk
    from tkinter import messagebox, ttk


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class UpdateButtonTests(unittest.TestCase):
    setUp, app = base.RunAllTests.setUp, base.RunAllTests.app
    pump = base.RunAllTests.pump

    def ready(self, method="automatic"):
        """A list that is looked up and downloaded; then a newer file of one mod comes out."""
        from skyrimdl import oldfiles
        from skyrimdl.nexus import NexusClient
        app, root, inst = self.app(method)
        app.run_all()
        self.assertTrue(self.pump(root, lambda: app._run_stage == "" and app.run_report is not None))
        app.run_report.destroy()
        self.textures = next(p for p in app.plans if p.entry.mod_id == 1000)
        self.textures.selected = [202]
        self.assertIsNotNone(app.start())
        self.assertTrue(self.pump(root, lambda: not app.busy and any(b[1][1].startswith("Finished") for b in self.boxes)))
        self.boxes.clear()
        app._mo2_addon_ready = lambda target: True
        self.binned = []

        def recycle(paths):
            self.binned += [p.name for p in paths]
            for p in paths:
                p.unlink()
        patch = mock.patch.object(oldfiles, "to_recycle_bin", side_effect=recycle)
        patch.start()
        self.addCleanup(patch.stop)
        self.fake.state["new_upload"] = True
        self.fake.state["updated"] = [{"mod_id": 1000, "latest_file_update": 1700000500}]
        base.fake_nexus.PAYLOADS[205] = b"N" * 120_000
        self.addCleanup(base.fake_nexus.PAYLOADS.pop, 205, None)
        return app, root, inst

    def update(self, app, root):
        app.updates_go_btn.invoke()
        self.assertTrue(self.pump(root, lambda: not app.busy and self.boxes))

    def install(self, inst, name, file_id):
        folder = inst / "mods" / name
        folder.mkdir(parents=True)
        (folder / "meta.ini").write_text(f"[General]\nmodid=1000\n[installedFiles]\n1\\modid=1000\n"
                                         f"1\\fileid={file_id}\nsize=1\n")

    def test_an_installed_mod_is_downloaded_and_installed_over_the_old_one(self):
        app, root, inst = self.ready()
        self.install(inst, "Pretty Textures", 202)
        self.update(app, root)
        self.assertEqual(self.textures.selected, [205])
        self.assertTrue((inst / "dl" / "Pretty Textures 2K-1000-2-1.7z").exists())
        plan = json.loads((inst / "dl" / "SkyrimDownloaded-install.json").read_text())
        self.assertTrue(plan["auto_install"])
        self.assertEqual([(m["file_id"], m["replaces"]) for m in plan["mods"]], [(205, [202])])
        self.assertGreater(len(plan["listed"]), 1)
        self.assertEqual(self.binned, [])                   # still installed: MO2 replaces it first
        self.assertIn("1 mod", self.boxes[-1][1][1])
        # MO2's add-on has replaced it: now the old download goes too.
        meta = inst / "mods" / "Pretty Textures" / "meta.ini"
        meta.write_text(meta.read_text().replace("202", "205"))
        from pathlib import Path
        Path(plan["status"]).write_text(json.dumps({"plan": plan["id"], "state": "done", "at": float(plan["id"]) + 9,
                                                    "total": 1, "installed": 1, "arrived": 1}))
        self.assertTrue(self.pump(root, lambda: self.binned, limit=12))
        self.assertEqual(self.binned, ["Pretty Textures 2K-1000-2-0.7z", "Pretty Textures 2K-1000-2-0.7z.meta"])

    def test_a_hotfix_for_an_installed_mod_is_installed_right_away(self):
        app, root, inst = self.ready()
        self.install(inst, "Pretty Textures", 202)
        plan, target = self.textures, app._target()
        main, hotfix = plan.option(202), plan.option(203)
        plan.selected = [202, 203]
        from skyrimdl.engine import Job, jobs_for
        whole, job = jobs_for(app.plans), Job(plan, hotfix)
        self.assertEqual(plan.older_files(203), [])
        self.assertEqual(app._update_how(target, [job], whole), (False, whole, None))    # not one it knows of
        self.assertEqual(app._update_how(target, [job], whole, {203}), (True, whole, {203}))
        import shutil
        shutil.rmtree(inst / "mods" / "Pretty Textures")
        self.assertEqual(app._update_how(target, [job], whole, {203}), (False, whole, None))

    def test_one_that_isnt_installed_yet_only_has_its_download_swapped(self):
        app, root, inst = self.ready()
        self.update(app, root)
        self.assertEqual(self.textures.selected, [205])
        self.assertEqual(self.binned, ["Pretty Textures 2K-1000-2-0.7z", "Pretty Textures 2K-1000-2-0.7z.meta"])
        plan = json.loads((inst / "dl" / "SkyrimDownloaded-install.json").read_text())
        self.assertFalse(plan["auto_install"])
        self.assertGreater(len(plan["mods"]), 1)            # the whole list, for Install mods
        self.assertIn("Install mods", self.boxes[-1][1][1])

    def test_while_mo2_is_installing_the_list_the_whole_plan_stays(self):
        from pathlib import Path
        app, root, inst = self.ready()
        path = inst / "dl" / "SkyrimDownloaded-install.json"
        plan = json.loads(path.read_text())
        import time
        plan.update(auto_install=True, id=f"{time.time():.3f}")
        path.write_text(json.dumps(plan))
        Path(plan["status"]).write_text(json.dumps({"plan": plan["id"], "state": "installing", "at": time.time(),
                                                    "total": 4, "installed": 1, "arrived": 4}))
        self.update(app, root)
        plan = json.loads(path.read_text())
        self.assertTrue(plan["auto_install"])
        self.assertGreater(len(plan["mods"]), 1)
        self.assertIn([202], [m.get("replaces") for m in plan["mods"]])

    def test_nothing_new(self):
        app, root, inst = self.ready()
        self.fake.state["new_upload"], self.fake.state["updated"] = False, []
        self.update(app, root)
        self.assertEqual(self.textures.selected, [202])
        self.assertIn("up to date", self.boxes[-1][1][1])

    def test_only_mods_with_something_new_are_asked_about(self):
        app, root, inst = self.ready()
        app.settings.last_mod_update_check = __import__("time").time()
        before = app.client.requests_made
        self.update(app, root)
        self.assertLessEqual(app.client.requests_made - before, 6)      # not every mod of the list

    def test_the_old_downloads_can_be_kept(self):
        app, root, inst = self.ready()
        app.settings.recycle_old_downloads = False
        self.update(app, root)
        self.assertEqual(self.binned, [])

    def test_it_sits_with_install_and_download_and_waits_its_turn(self):
        app, root, inst = self.app("automatic")
        root.update()
        row = [app.updates_go_btn, app.install_btn, app.start_btn, app.stop_btn]
        self.assertEqual({str(b.master) for b in row}, {str(app.go_row)})
        self.assertEqual(sorted(row, key=lambda b: b.winfo_x()), row)
        self.assertNotEqual(str(app.updates_btn.master), str(app.go_row))   # checking stays with the list
        app._set_busy(True)
        self.assertEqual(str(app.updates_go_btn["state"]), "disabled")
        app._set_busy(False)
        self.assertEqual(str(app.updates_go_btn["state"]), "normal")
        # the whole row fits in the smallest window
        root.state("normal") if root.tk.call("tk", "windowingsystem") == "win32" else root.attributes("-zoomed", False)
        root.geometry("%dx%d" % root.minsize())
        for _ in range(10):
            root.update()
        for b in row:
            self.assertGreaterEqual(b.winfo_width(), b.winfo_reqwidth())

    def test_one_for_another_game_version_isnt_ticked_in_the_list_of_updates(self):
        from skyrimdl.gui.dialogs import UpdatesDialog
        from skyrimdl.updates import Update
        app, root, inst = self.app("automatic")
        from tests.test_old_versions import file, plan
        p = plan([file(1), file(2)], [1])
        dlg = UpdatesDialog(root, [Update(p, p.options[0], p.options[1], "newer file uploaded", "for 1.6.1179"),
                                   Update(p, p.options[0], p.options[1], "newer file uploaded")])
        self.assertEqual([var.get() for var, _ in dlg.vars], [False, True])
        dlg.destroy()

    def test_separators_are_on_by_themselves_for_the_whole_list(self):
        import tempfile
        from pathlib import Path
        from skyrimdl import config
        # (Before 1.24 this was off unless you asked, and the setting was saved either way.)
        folder = Path(tempfile.mkdtemp())
        (folder / config.CONFIG_FILE).write_text(json.dumps({"category_separators": False}))
        self.assertTrue(config.Settings.load(folder).auto_separators)
        app, root, inst = self.ready()
        file = inst / "dl" / "SkyrimDownloaded-install.json"
        for on in (True, False):
            file.unlink()
            app.separators_var.set(on)
            with mock.patch.object(messagebox, "askokcancel", return_value=True):
                app.install_now()
            self.assertTrue(self.pump(root, lambda: not app.busy and file.exists()))
            self.assertIs(json.loads(file.read_text())["layout"]["organize"], on)
        app.separators_var.set(True)
        self.install(inst, "Pretty Textures", 202)
        self.update(app, root)
        plan = json.loads(file.read_text())
        self.assertEqual(len(plan["mods"]), 1)                          # one to install,
        self.assertGreater(len(plan["layout"]["mods"]), 1)              # all of them to organize
        self.assertTrue(all(m["separator"] for m in plan["layout"]["mods"]))


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class ScrollbarTests(unittest.TestCase):
    @staticmethod
    def light(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in parts]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def test_the_grip_stands_out(self):
        from skyrimdl import theme
        for colors in (theme.LIGHT, theme.DARK):
            for grip in ("grip", "grip_hover"):
                a, b = sorted((self.light(colors[grip]), self.light(colors["bg"])))
                self.assertGreaterEqual((b + 0.05) / (a + 0.05), 3, grip)       # WCAG, for controls

    def test_it_stays_big_enough_to_grab_in_a_list_of_thousands(self):
        from skyrimdl.theme import Theme
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("300x400")
        Theme(root, "Dark").apply()
        bar = ttk.Scrollbar(root, orient="vertical")
        bar.pack(side="right", fill="y", expand=True)
        for first in (0.0, 0.5, 0.995):
            bar.set(first, first + 0.005)
            root.update()
            grip = [y for y in range(bar.winfo_height()) if "thumb" in bar.identify(5, y)]
            self.assertGreaterEqual(len(grip), 36, first)
            self.assertEqual(len(grip), grip[-1] - grip[0] + 1)
        Theme(root, "Light").apply()                        # changed while it runs
        root.update()


if __name__ == "__main__":
    unittest.main()
