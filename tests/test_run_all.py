"""The Automatic method's Run button: the whole list without a question (Task 7).
Drives the real window against the fake Nexus server; needs tkinter and a display."""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    import tkinter as tk
    from tkinter import messagebox
    HAVE_TK = bool(os.environ.get("DISPLAY")) or os.name == "nt"
except ImportError:
    HAVE_TK = False

from tests import fake_nexus
from tests.fake_nexus import GOOD_KEY, FakeNexus

FENCES = [
    {"file_id": 2001, "name": "Fences Version A", "version": "1.0", "category_id": 1, "is_primary": True,
     "size_in_bytes": 900, "file_name": "FencesA-2000-1-0.7z", "uploaded_timestamp": 1700000000, "description": ""},
    {"file_id": 2002, "name": "Fences Version B", "version": "1.0", "category_id": 1, "is_primary": False,
     "size_in_bytes": 900, "file_name": "FencesB-2000-1-0.7z", "uploaded_timestamp": 1700000000, "description": ""}]


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class RunAllTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.tmp / "cfg"),
                                           "XDG_CACHE_HOME": str(self.tmp / "cache"),
                                           "APPDATA": str(self.tmp / "cfg"),  # the same, on Windows
                                           "LOCALAPPDATA": str(self.tmp / "cache")})
        env.start()
        self.addCleanup(env.stop)
        self.fake = FakeNexus().__enter__()
        self.addCleanup(self.fake.__exit__)
        fake_nexus.MODS[2000] = {"mod_id": 2000, "name": "Better Fences", "version": "1.0", "author": "fencer",
                                 "available": True, "status": "published", "category_id": 29}
        fake_nexus.FILES[2000] = FENCES
        fake_nexus.PAYLOADS.update({2001: b"X" * 900, 2002: b"Y" * 900})
        self.addCleanup(lambda: [d.pop(k, None) for d, k in ((fake_nexus.MODS, 2000), (fake_nexus.FILES, 2000),
                                                             (fake_nexus.PAYLOADS, 2001), (fake_nexus.PAYLOADS, 2002))])
        self.boxes = []
        for name in ("showinfo", "showwarning", "showerror", "askyesno", "askokcancel", "askyesnocancel"):
            patch = mock.patch.object(messagebox, name,
                                      side_effect=lambda *a, _n=name, **k: self.boxes.append((_n, a[:2])) or False)
            patch.start()
            self.addCleanup(patch.stop)

    def app(self, method):
        from skyrimdl.config import Settings
        from skyrimdl.gui.app import App
        from skyrimdl.nexus import NexusClient
        inst = self.tmp / "MO2"
        inst.mkdir(exist_ok=True)
        (inst / "ModOrganizer.ini").write_text("[General]\ngameName=Skyrim Special Edition\n[Settings]\n"
                                               "download_directory=%BASE_DIR%/dl\n", encoding="utf-8")
        settings = Settings(game_version="1.6.1170", setup_done=True, method=method, manager="mo2", mode="direct",
                            install=False, mo2_instance=str(inst))
        root = tk.Tk()
        root.geometry("1400x900")
        self.addCleanup(lambda: root.winfo_exists() and root.destroy())
        with mock.patch("skyrimdl.gui.manager_panel.ManagerMixin.find_folders", lambda self, deep=False: None):
            app = App(root, settings)
        app.find_folders = lambda deep=False: None
        app.client = NexusClient(GOOD_KEY, base_url=self.fake.base)
        app.client.validate()
        app.list_text.delete("1.0", "end")
        app.list_text.insert("1.0", "\n".join(f"https://www.nexusmods.com/skyrimspecialedition/mods/{m}"
                                              for m in (12604, 1000, 2000, 266)))
        root.update()
        return app, root, inst

    def test_the_window_says_how_far_mo2_is_with_installing(self):
        import json
        from skyrimdl import mo2addon
        app, root, inst = self.app("assisted")
        app.install_var.set(True)
        downloads = inst / "dl"
        mo2addon.write_plan(downloads, [], auto_install=True)
        plan = json.loads((downloads / mo2addon.PLAN_FILE).read_text())
        app.show_mo2_installing(force=True)
        self.assertEqual(app.mo2_var.get(), "")             # just written: MO2 gets a moment
        # MO2's add-on never answers (MO2 wasn't restarted after the add-on was updated):
        with mock.patch("time.time", return_value=float(plan["id"]) + 60):
            app.show_mo2_installing(force=True)
            self.assertIn("restart Mod Organizer 2", app.mo2_var.get())
            root.update()
            self.assertTrue(app.mo2_label.winfo_ismapped())
            self.assertEqual([b[0] for b in self.boxes], ["showwarning"])       # said once, loudly
            app.show_mo2_installing(force=True)
            self.assertEqual(len(self.boxes), 1)
        Path(plan["status"]).write_text(json.dumps({
            "plan": plan["id"], "state": "waiting", "at": float(plan["id"]) + 70, "total": 3751,
            "arrived": 2635, "installed": 1200, "waiting_for": "SkyUI_5_2_SE"}))
        with mock.patch("time.time", return_value=float(plan["id"]) + 75):
            app.show_mo2_installing(force=True)
        self.assertIn("1,200 of 3,751 installed", app.mo2_var.get())
        self.assertIn("waiting for SkyUI_5_2_SE", app.mo2_var.get())
        app.install_var.set(False)                          # (Install mods works with that box off)
        app.show_mo2_installing(force=True)
        root.update()
        self.assertTrue(app.mo2_label.winfo_ismapped())
        app.manager_var.set("vortex")
        app.show_mo2_installing(force=True)
        root.update()
        self.assertFalse(app.mo2_label.winfo_ismapped())

    def test_install_mods_tells_mo2_to_install_what_is_downloaded(self):
        import json
        from skyrimdl import mo2addon
        app, root, inst = self.app("automatic")
        app.run_all()                                       # downloads the list (installing is off)
        self.assertTrue(self.pump(root, lambda: app._run_stage == "" and app.run_report is not None))
        downloads = inst / "dl"
        plan = json.loads((downloads / mo2addon.PLAN_FILE).read_text())
        self.assertFalse(plan.get("install_now"))
        self.assertTrue(app.install_btn.winfo_ismapped())
        (downloads / "FencesA-2000-1-0.7z").write_bytes(b"not the size Nexus gives for it")
        app._mo2_addon_ready = lambda target: True
        del self.boxes[:]
        with mock.patch.object(messagebox, "askokcancel",
                               side_effect=lambda *a, **k: self.boxes.append(("askokcancel", a[:2])) or True):
            app.install_now()
            self.assertTrue(self.pump(root, lambda: json.loads((downloads / mo2addon.PLAN_FILE).read_text())
                                      .get("install_now") is True))
        self.pump(root, lambda: "MO2" in app.status_var.get(), limit=5)
        new = json.loads((downloads / mo2addon.PLAN_FILE).read_text())
        self.assertNotEqual(new["id"], plan["id"])
        self.assertTrue(new["auto_install"])
        self.assertEqual(len(new["mods"]), len(app.jobs))
        self.assertIn("in MO2's downloads folder", self.boxes[0][1][1])         # it says how many are there
        fences = next(j for j in app.jobs if j.option.file_name == "FencesA-2000-1-0.7z")
        skip = json.loads((downloads / mo2addon.SKIP_FILE).read_text())
        self.assertEqual((skip["plan"], skip["damaged"]), (new["id"], [fences.option.file_id]))
        self.assertIn("MO2", app.status_var.get())

    def test_the_plan_tells_mo2_how_to_tick_installer_options(self):
        import json
        from skyrimdl import mo2addon
        app, root, inst = self.app("automatic")
        app.run_all()
        self.assertTrue(self.pump(root, lambda: app._run_stage == "" and app.run_report is not None))
        plan = json.loads((inst / "dl" / mo2addon.PLAN_FILE).read_text())
        self.assertIs(plan["options"], True)
        self.assertEqual(plan["setup"]["when_unsure"], "default")           # automatic: never a window
        self.assertEqual(sorted(m["name"] for m in plan["known"]),
                         sorted({j.plan.title for j in app.jobs}))

    def test_the_plan_knows_the_plugins_in_what_is_downloaded(self):
        import json
        from skyrimdl import listcheck, mo2addon
        app, root, inst = self.app("automatic")
        app.run_all()
        self.assertTrue(self.pump(root, lambda: app._run_stage == "" and app.run_report is not None))
        downloads = inst / "dl"
        read = []

        def inside(path, **how):
            read.append(path)
            return ["Data/Fences.esp", "Data/meshes/fence.nif"] if path.name == "FencesA-2000-1-0.7z" else None
        app._mo2_addon_ready = lambda target: True
        with mock.patch.object(listcheck, "list_archive", side_effect=inside), \
                mock.patch.object(messagebox, "askokcancel", return_value=True):
            app.install_now()
            self.assertTrue(self.pump(root, lambda: json.loads((downloads / mo2addon.PLAN_FILE).read_text())
                                      .get("install_now") is True))
        plan = json.loads((downloads / mo2addon.PLAN_FILE).read_text())
        fences = next(j for j in app.jobs if j.option.file_name == "FencesA-2000-1-0.7z")
        known = {m["id"]: m for m in plan["known"]}
        self.assertEqual(known[fences.plan.entry.mod_id]["files"], ["Fences.esp"])
        self.assertTrue(all(path.parent == downloads for path in read))
        self.assertTrue(any(m.get("blind") for m in plan["known"]))         # the ones nothing told about

    def test_the_original_way_leaves_installers_to_mo2(self):
        import json
        from skyrimdl import mo2addon
        from skyrimdl.engine import jobs_for
        app, root, inst = self.app("manual")
        self.assertIsNone(app._installer_options(app._target()))
        app.settings.method = "assisted"
        ask = app._installer_options(app._target())
        app.plans = []
        self.assertEqual(ask([])["setup"]["when_unsure"], "ask")
        app.manager_var.set("vortex")
        self.assertIsNone(app._installer_options(app._target()))

    def test_install_mods_explains_itself_for_vortex(self):
        app, root, inst = self.app("assisted")
        app.manager_var.set("vortex")
        app.install_now()
        self.assertEqual([b[0] for b in self.boxes], ["showinfo"])
        self.assertIn("Vortex", self.boxes[0][1][1])

    def pump(self, root, until, limit=30.0):
        end = time.time() + limit
        while time.time() < end and not until():
            root.update()
            time.sleep(0.02)
        for _ in range(10):
            root.update()
        return until()

    def test_run_does_the_whole_list_without_a_question(self):
        from skyrimdl.engine import DONE, SKIPPED
        app, root, inst = self.app("automatic")
        self.assertTrue(app.run_btn.winfo_ismapped())
        app.run_all()
        self.assertTrue(self.pump(root, lambda: app._run_stage == "" and app.run_report is not None),
                        f"run didn't finish: stage {app._run_stage!r}, status {app.status_var.get()!r}")
        self.assertEqual(self.boxes, [])
        self.assertTrue(app.jobs)
        self.assertEqual({j.state for j in app.jobs} - {DONE, SKIPPED}, set(), [(j.label, j.note) for j in app.jobs])
        names = {p.name for p in (inst / "dl").iterdir()}
        self.assertIn("FencesA-2000-1-0.7z", names)
        self.assertIn("SkyUI_5_2_SE-12604-5-2SE.7z", names)
        fences = next(p for p in app.plans if p.entry.mod_id == 2000)
        self.assertTrue(fences.check)
        self.assertFalse(any(p.needs_choice for p in app.plans))
        report = app.run_report.text.get("1.0", "end")
        self.assertIn("Check these", report)
        self.assertIn("Better Fences", report)
        self.assertIn("downloaded", report)
        if os.environ.get("RUN_REPORT_SHOT"):
            print(report)
            print([b for b in self.fake.state["requests"] if "download_link" in b][:3], len(self.fake.state["requests"]))
            root.update()
            os.system("import -window root " + os.environ["RUN_REPORT_SHOT"])
        app.run_report.show_check_these()
        self.assertEqual(app.show_var.get(), "Check these")

    def test_run_stops_with_one_message_when_something_is_missing(self):
        app, root, inst = self.app("automatic")
        app.client = None
        app.run_all()
        self.assertEqual(app._run_stage, "")
        self.assertEqual(len(self.boxes), 1)
        self.assertIn("Log in", self.boxes[0][1][1])
        self.boxes.clear()
        app2, root2, _ = self.app("automatic")
        app2.list_text.delete("1.0", "end")
        app2.run_all()
        self.assertEqual((app2._run_stage, len(self.boxes)), ("", 1))
        self.assertIn("no mods", self.boxes[0][1][1])

    # -- found by the review of 1.18.0 ---------------------------------------------------------

    def report(self, app):
        return app.run_report.text.get("1.0", "end") if app.run_report is not None else ""

    def test_run_ends_when_the_second_lookup_is_refused(self):
        # SkyUI needs SKSE64: it is added and the list looked up again. No requests left by then.
        app, root, _ = self.app("automatic")
        calls = []
        app._requests_ok = lambda needed, what: calls.append(what) or len(calls) == 1 or app._ask(
            "requests", "Nexus requests", "Not enough Nexus requests left.\n\nGo ahead anyway?")
        app.run_all()
        self.assertTrue(self.pump(root, lambda: app._run_stage == "" and app.run_report is not None, limit=20),
                        f"run hung: stage {app._run_stage!r}, {len(calls)} lookups, status {app.status_var.get()!r}")
        self.assertEqual(len(calls), 2)
        self.assertIn("Not enough Nexus requests left", self.report(app))
        self.assertEqual(self.boxes, [])

    def test_run_ends_when_a_step_breaks(self):
        app, root, _ = self.app("automatic")
        app.start = mock.Mock(side_effect=RuntimeError("boom"))
        app.run_all()
        self.assertTrue(self.pump(root, lambda: app._run_stage == "" and app.run_report is not None, limit=20),
                        f"run hung: stage {app._run_stage!r}")
        self.assertIn("Stopped", self.report(app))

    def test_run_ends_when_the_retry_cant_start(self):
        from skyrimdl.managers.base import ManagerError
        app, root, _ = self.app("automatic")
        app._run_stage, app._run_notes = "download", []
        app._target = mock.Mock(side_effect=ManagerError("The MO2 folder is gone."))
        app.retry_failed([])
        self.assertEqual(app._run_stage, "")
        self.assertIn("The MO2 folder is gone.", self.report(app))
        self.assertEqual(self.boxes, [])

    def test_report_says_what_was_kept_and_what_nobody_chose(self):
        app, root, _ = self.app("automatic")
        app.run_all()
        self.assertTrue(self.pump(root, lambda: app._run_stage == "" and app.run_report is not None))
        self.assertNotIn("kept from before", self.report(app))
        plans = [p for p in app.plans if not p.error and p.selected]
        plans[0].picked_by = "kept"
        plans[1].needs_choice = True
        text = "\n".join(line for _, lines in app.run_summary("", True) for line in lines)
        heads = [h for h, _ in app.run_summary("", True)]
        self.assertIn("1 pick(s) kept from before", text)
        self.assertTrue(any(h.startswith("Used what was ticked (1)") for h in heads), heads)

    def kept_app(self, answer):
        import json
        from skyrimdl.config import choices_path
        app, root, _ = self.app("assisted")
        app.list_text.delete("1.0", "end")       # (a mod without requirements: no window to answer)
        app.list_text.insert("1.0", "https://www.nexusmods.com/skyrimspecialedition/mods/2000")
        app.walk_choices = lambda *a, **k: None
        app.lookup()
        self.assertTrue(self.pump(root, lambda: not app.busy and len(app.plans) == 1 and app.plans[0].options))
        self.boxes.clear()
        app.list_path = self.tmp / "list.txt"
        app.list_path.write_text(app.list_text.get("1.0", "end-1c"), encoding="utf-8")
        app._list_was_saved = True
        fences = next(p for p in app.plans if p.entry.mod_id == 2000)
        fences.selected, fences.picked_by, fences.check, fences.needs_choice = [2002], "kept", "", False
        store = choices_path(app.list_path)
        store.write_text(json.dumps({"version": 1, "mods": {fences.entry.key: {"files": [2002]}}}))  # as 1.17 saved it
        messagebox.askyesnocancel.side_effect = lambda *a, **k: self.boxes.append(("askyesnocancel", a[:2])) or answer
        app.apply_setup_now()
        return app, fences, store

    def test_decide_again_also_forgets_the_saved_old_picks(self):
        from skyrimdl.config import remembered_picks
        app, fences, store = self.kept_app(False)
        self.assertEqual([b[0] for b in self.boxes], ["askyesnocancel"])
        self.assertEqual((fences.selected, fences.picked_by), ([2001], "setup"))
        self.assertEqual(remembered_picks(store, True)[0], {})       # the next lookup doesn't bring it back

    def test_cancel_on_keep_or_decide_again_is_not_an_answer(self):
        from skyrimdl.config import remembered_picks
        app, fences, store = self.kept_app(None)
        self.assertEqual((fences.selected, app.settings.kept_picks), ([2002], ""))
        self.assertEqual(len(remembered_picks(store, True)[0]), 1)
        app2, fences2, _ = self.kept_app(True)
        self.assertEqual((fences2.selected, app2.settings.kept_picks), ([2002], "keep"))

    def test_assisted_has_no_run_button_and_still_asks(self):
        app, root, _ = self.app("assisted")
        self.assertFalse(app.run_btn.winfo_ismapped())
        app._ask("ready", "Ready?", "Go?")
        self.assertEqual([b[0] for b in self.boxes], ["askyesno"])
        app.method_var.set("automatic")
        app._method_changed()
        root.update()
        self.assertTrue(app.run_btn.winfo_ismapped())


if __name__ == "__main__":
    unittest.main()
