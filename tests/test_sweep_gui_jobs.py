"""Stop, updates, downloads, browsing and opening the app, as found by the review of 1.28. Drives
the real window against the fake Nexus server; needs tkinter and a display."""

import threading
import time
import unittest
from unittest import mock

from tests import test_run_all as base
from tests.test_run_all import HAVE_TK

if HAVE_TK:
    import tkinter as tk
    from tkinter import filedialog, messagebox

LINK = "https://www.nexusmods.com/skyrimspecialedition/mods/%d"
DAY = 86400


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class JobTests(unittest.TestCase):
    setUp, pump, app = base.RunAllTests.setUp, base.RunAllTests.pump, base.RunAllTests.app

    def looked_up(self, *mods, method="assisted"):
        app, root, inst = self.app(method)
        app._requirements_done = lambda *a, **k: None
        app.list_text.delete("1.0", "end")
        app.list_text.insert("1.0", "\n".join(LINK % m for m in mods))
        app.lookup()
        self.assertTrue(self.pump(root, lambda: app.plans and not app.busy, limit=10))
        return app, root, inst

    def plan(self, app, mod_id):
        return next(p for p in app.plans if p.entry.mod_id == mod_id)

    # -- Stop ------------------------------------------------------------------------------

    def test_after_stop_nexus_can_be_asked_again(self):
        app, root, _ = self.looked_up(2000)
        go = threading.Event()
        app.new_operation()
        app._background(go.wait)
        app.stop()
        go.set()
        self.assertTrue(self.pump(root, lambda: not app.busy, limit=5))
        self.assertIn("Stopped", app.status_var.get())
        self.assertTrue(app.client.updated_mods("skyrimspecialedition", "1d") is not None)
        app.status_var.set("something else")        # the next job that ends wasn't stopped
        app._background(lambda: None)
        self.assertTrue(self.pump(root, lambda: not app.busy, limit=5))
        self.assertEqual(app.status_var.get(), "something else")

    def test_stop_during_a_run_says_so_once(self):
        app, root, _ = self.looked_up(2000, method="automatic")
        app.jobs = [mock.Mock(state="stopped", total_bytes=1, done_bytes=0, note="stopped")]
        app._run_stage, app._run_notes = "download", []
        app.stop()
        app._handle_event("finished", app.jobs)
        self.pump(root, lambda: False, limit=0.3)
        self.assertEqual(self.boxes, [])
        self.assertIsNotNone(app.run_report)

    def test_stop_reaches_the_apps_own_update(self):
        from skyrimdl import appupdate
        app, root, _ = self.looked_up(2000)
        for part, ready in (("download_setup", "start_install"), ("download_update", "start_swap")):
            def slow(found, folder, progress=None, cancel=None):
                while not (cancel and cancel.is_set()) and time.time() < end:
                    time.sleep(0.02)
                return folder / "new.exe"
            end = time.time() + 4
            found = appupdate.NewVersion("9.9", "https://example.com/", exe_url="https://example.com/a.exe",
                                         setup_url="https://example.com/b.exe")
            with mock.patch.object(appupdate, part, slow), mock.patch.object(appupdate, ready) as put_in, \
                    mock.patch.object(appupdate, "running_exe", return_value=self.tmp / "a.exe"), \
                    mock.patch.object(appupdate, "is_installed", return_value=part == "download_setup"), \
                    mock.patch("skyrimdl.gui.app.sys.platform", "win32"), \
                    mock.patch.object(messagebox, "askyesno", return_value=True), \
                    mock.patch.object(root, "destroy") as closed:
                app.update_app(found)
                self.assertEqual(str(app.update_btn["state"]), "disabled")
                with mock.patch("skyrimdl.gui.app.sys.platform", "linux"):
                    app.stop()
                    self.assertTrue(self.pump(root, lambda: not app.busy, limit=6))
                put_in.assert_not_called()
                closed.assert_not_called()
            self.assertEqual(str(app.update_btn["state"]), "normal")
        self.assertEqual(self.boxes, [])

    # -- updates -----------------------------------------------------------------------------

    def one_fails(self, app, mod_id):
        from skyrimdl.nexus import NexusError
        real = app.client.files_and_updates

        def files(game, mod, **k):
            if mod == mod_id:
                raise NexusError("no answer")
            return real(game, mod, **k)
        return mock.patch.object(app.client, "files_and_updates", files)

    def test_mods_that_couldnt_be_checked_keep_their_mark(self):
        app, root, _ = self.looked_up(1000, 2000)
        for plan in app.plans:
            plan.newer_files = True
        with self.one_fails(app, 2000):
            app.check_for_updates()
            self.assertTrue(self.pump(root, lambda: not app.busy and self.boxes, limit=10))
        self.assertEqual([p.newer_files for p in app.plans], [False, True])
        self.assertEqual(app.settings.newer_mod_ids, [2000])
        self.assertNotIn("Everything you picked is up to date", self.boxes[-1][1][1])
        self.assertIn("Better Fences", self.boxes[-1][1][1])

    def test_one_mod_that_fails_doesnt_keep_the_mark_of_the_others(self):
        app, root, _ = self.looked_up(1000, 2000)
        app._run_blocker = lambda: ""
        app._mo2_addon_ready = lambda target: True
        for plan in app.plans:
            plan.newer_files = True
        with self.one_fails(app, 2000):
            app.update_mods()
            self.assertTrue(self.pump(root, lambda: not app.busy and self.boxes, limit=10))
        self.assertEqual([p.newer_files for p in app.plans], [False, True])

    def known_since(self, app, ages):
        """Mods' files as read from Nexus so many days ago."""
        from skyrimdl import nexuscache
        patch = mock.patch.object(nexuscache.shared(), "age",
                                  lambda key: next((d * DAY for m, d in ages.items() if f"/mods/{m}/" in key), None))
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(setattr, nexuscache, "_shared", None)

    def test_a_gap_of_two_months_stays_on_record(self):
        app, root, _ = self.looked_up(1000, 2000)
        app._run_blocker = lambda: ""
        app._mo2_addon_ready = lambda target: True
        long_ago = time.time() - 60 * DAY
        app.settings.last_mod_update_check = long_ago
        self.known_since(app, {1000: 60, 2000: 3})
        app.daily_mod_check()
        self.pump(root, lambda: False, limit=0.6)
        self.assertEqual(app.settings.last_mod_update_check, long_ago)
        asked = []
        from skyrimdl import updates
        real = updates.check_updates
        with mock.patch.object(updates, "check_updates",
                               side_effect=lambda c, plans, *a, **k: asked.extend(plans) or real(c, plans, *a, **k)):
            app.update_mods()
            self.assertTrue(self.pump(root, lambda: not app.busy and self.boxes, limit=10))
        self.assertEqual([p.entry.mod_id for p in asked], [1000])   # the one a month's answer can't cover
        self.assertGreater(app.settings.last_mod_update_check, long_ago)

    def test_a_new_list_counts_as_looked_at(self):
        app, root, _ = self.looked_up(1000, 2000)
        app.settings.last_mod_update_check = 0.0
        self.known_since(app, {1000: 0.1, 2000: 0.1})
        app.daily_mod_check()
        self.assertTrue(self.pump(root, lambda: app.settings.last_mod_update_check > 0, limit=5))

    def test_the_daily_look_is_tried_again_when_nexus_doesnt_answer(self):
        from skyrimdl.nexus import NexusError
        app, root, _ = self.looked_up(2000)
        app.settings.last_mod_update_check = 0.0
        with mock.patch.object(app.client, "updated_mods", side_effect=NexusError("down")), \
                mock.patch.object(app, "_daily_later", create=True) as later:
            app.daily_mod_check()
            self.assertTrue(self.pump(root, lambda: later.called, limit=3))
        self.assertEqual(app.settings.last_mod_update_check, 0.0)

    # -- downloads ------------------------------------------------------------------------------

    def test_start_without_a_login_says_so(self):
        app, root, _ = self.looked_up(2000)
        for plan in app.plans:
            plan.needs_choice = False
        app.client = None
        self.assertFalse(app.start())
        self.assertEqual(len(self.boxes), 1)
        self.assertIn("Log in", self.boxes[0][1][1])

    def test_mo2s_mods_are_read_off_the_windows_thread(self):
        app, root, _ = self.looked_up(2000)
        for plan in app.plans:
            plan.needs_choice = False
        seen = []
        said = []
        app.status_var.trace_add("write", lambda *a: said.append(app.status_var.get()))
        with mock.patch("skyrimdl.managers.mo2.MO2Target.installed",
                        side_effect=lambda *a: seen.append(threading.current_thread()) or {}):
            self.assertTrue(app.start())
            self.assertTrue(self.pump(root, lambda: not app.busy and self.boxes, limit=10))
        self.assertTrue(seen)
        self.assertNotIn(threading.main_thread(), seen)
        self.assertTrue(any(s.startswith("Reading what is installed") for s in said), said)

    def test_a_run_ends_when_the_second_half_of_start_says_no(self):
        app, root, _ = self.looked_up(2000, method="automatic")
        short = mock.Mock(enough=False, folder="D", need=10, free=1)
        app._run_stage, app._run_notes = "lookup", []
        with mock.patch.object(app, "_space_for", return_value=[short]):
            app._run_next()
            self.assertTrue(self.pump(root, lambda: app.run_report is not None, limit=5))
        self.assertEqual(app._run_stage, "")
        self.assertIn("Not enough disk space", app.run_report.text.get("1.0", "end"))

    def test_an_update_that_broke_off_doesnt_speak_for_the_next_downloads(self):
        app, root, _ = self.looked_up(2000)
        for plan in app.plans:
            plan.needs_choice = False
        app._update_left = (1, [], True, None)
        app.start()
        self.assertTrue(self.pump(root, lambda: not app.busy and self.boxes, limit=10))
        self.assertTrue(self.boxes[-1][1][1].startswith("Finished"), self.boxes)

    def test_what_mo2_waits_for_never_holds_up_the_window(self):
        app, root, inst = self.looked_up(2000)
        from skyrimdl import mo2addon
        with mock.patch.object(mo2addon, "installing_line", return_value="MO2 isn't installing: restart it"), \
                mock.patch.object(mo2addon, "plan_head", return_value={"id": "1"}):
            app._run_stage = "download"
            app.show_mo2_installing(force=True)
            root.update()
            self.assertEqual(self.boxes, [])                # a Run asks nothing and isn't held up
            app._run_stage = ""
            app.show_mo2_installing(force=True)
            self.assertEqual(self.boxes, [])                # not inside the pump...
            root.update()
            self.assertEqual(len(self.boxes), 1)            # ...but right after it

    def test_progress_is_shown_in_the_right_rows(self):
        from skyrimdl.engine import jobs_for
        app, root, _ = self.looked_up(1000, 2000, 266)
        self.plan(app, 1000).selected = [201, 203]
        app.jobs = jobs_for(app.plans)
        app._fill_tree()
        for job in app.jobs:
            plan, fid = app._row_option[app._job_rows[id(job)]]
            self.assertIs(plan, job.plan)
            self.assertEqual(fid, job.option.file_id)
        self.assertEqual(len(app._job_rows), len(app.jobs))

    # -- browsing ---------------------------------------------------------------------------------

    def found(self, *ids):
        from skyrimdl.discover import Found
        return [Found.from_node("skyrimspecialedition", {"modId": i, "name": f"Mod {i}", "status": "published"}) for i in ids]

    def test_browse_has_its_own_choice(self):
        app, root, _ = self.looked_up(2000)
        from skyrimdl import discover
        with mock.patch.object(discover, "browse", return_value=([], 0)) as ask:
            app.browse_nexus()
            self.assertTrue(self.pump(root, lambda: ask.called and "Asking" not in app.discover_note.get(), limit=3))
        self.assertEqual(ask.call_args[0][2:4], ("Most endorsed", "Last month"))
        self.assertIn("most endorsed", app.discover_note.get())

    def test_an_older_answer_is_ignored_and_more_goes_on_by_the_page(self):
        app, root, _ = self.looked_up(2000)
        from skyrimdl import discover
        first, calls = threading.Event(), []

        def browse(client, game, show, period, search="", adult=False, offset=0, count=40, now=None):
            calls.append((search, offset))
            if search == "slow":
                first.wait(5)
                return self.found(1), 100
            return self.found(*range(10 + offset, 10 + offset + 30)), 100      # 10 of each 40 are hidden
        with mock.patch.object(discover, "browse", browse):
            app.browse_search.set("slow")
            app.browse_nexus()
            app.browse_search.set("quick")
            app.browse_nexus()
            self.assertTrue(self.pump(root, lambda: len(app._found_rows) == 30, limit=3))
            first.set()
            self.pump(root, lambda: False, limit=0.5)
            self.assertEqual(len(app._found_rows), 30)
            app.browse_nexus(more=True)
            self.assertEqual(str(app.more_btn["state"]), "disabled")
            self.assertTrue(self.pump(root, lambda: len(app._found_rows) == 60, limit=3))
            self.assertEqual(calls[-1], ("quick", 40))
            app.browse_nexus(more=True)
            self.assertTrue(self.pump(root, lambda: len(app._found_rows) == 90, limit=3))
            self.assertEqual(str(app.more_btn["state"]), "disabled")           # 120 of 100 asked for

    # -- reading MO2 and crash logs -----------------------------------------------------------------

    def test_crash_logs_and_mo2s_list_are_read_off_the_windows_thread(self):
        from skyrimdl import crashlog, mo2import
        app, root, inst = self.looked_up(2000)
        (inst / "mods").mkdir(exist_ok=True)
        (inst / "profiles" / "Main").mkdir(parents=True)
        (inst / "profiles" / "Main" / "modlist.txt").write_text("+A\n")
        crash = self.tmp / "crash-1.log"
        crash.write_text("Skyrim SSE v1.6.1170\nUnhandled exception\n")
        where = []

        def spy(real):
            return lambda *a, **k: where.append(threading.current_thread()) or real(*a, **k)
        with mock.patch.object(crashlog, "index_mo2", spy(crashlog.index_mo2)), \
                mock.patch.object(filedialog, "askopenfilename", return_value=str(crash)):
            app.read_crash_log()
            self.assertTrue(self.pump(root, lambda: any(
                type(w).__name__ == "CrashDialog" for w in root.winfo_children()), limit=5))
        built = mo2import.Built(LINK % 5, mods=1)
        with mock.patch.object(mo2import, "build_list", spy(lambda *a, **k: built)), \
                mock.patch.object(messagebox, "askyesnocancel", return_value=False):
            app.build_from_mo2()
            self.assertTrue(self.pump(root, lambda: "mods/5" in app.list_text.get("1.0", "end"), limit=5))
        self.assertEqual(len(where), 2)
        self.assertNotIn(threading.main_thread(), where)

    def test_a_crash_log_that_cant_be_read_says_so(self):
        app, root, _ = self.looked_up(2000)
        with mock.patch.object(filedialog, "askopenfilename", return_value=str(self.tmp / "gone.log")):
            app.read_crash_log()
            self.assertTrue(self.pump(root, lambda: self.boxes, limit=5))
        self.assertEqual(self.boxes[0][0], "showerror")

    # -- picks that were put right on opening ----------------------------------------------------------

    def reopen(self, answer, downloaded=True):
        """Close with a pick that the app corrects the next time; open again."""
        from skyrimdl import mo2addon, updates
        from skyrimdl.gui.app import App
        app, root, inst = self.looked_up(2000, 266)
        for plan in app.plans:
            plan.needs_choice = False
        if downloaded:
            mo2addon.write_plan(inst / "dl", [])
        app.save_session(now=True, wait=True)
        settings, client = app.settings, app.client
        root.destroy()
        root.winfo_exists = lambda: False           # (for the cleanup)

        def mend(plans, target=None):
            bad = [p for p in plans if p.selected == [2001]]
            for p in bad:
                p.selected = [2002]
            return bad
        patch = mock.patch.object(updates, "mend", mend)
        patch.start()
        self.addCleanup(patch.stop)
        messagebox.askyesno.side_effect = lambda *a, **k: self.boxes.append(("askyesno", a[:2])) or answer
        root = tk.Tk()
        self.addCleanup(lambda: root.winfo_exists() and root.destroy())
        with mock.patch("skyrimdl.gui.manager_panel.ManagerMixin.find_folders", lambda self, deep=False: None):
            app = App(root, settings)
        app.client = client
        return app, root

    def test_corrected_picks_are_said_and_offered_once(self):
        app, root = self.reopen(True)
        said = app.status_var.get()
        self.assertTrue(said.startswith("Welcome back"), said)
        self.assertIn("1 file pick was corrected", said)
        self.assertEqual(self.boxes, [])                    # the start isn't held up
        with mock.patch.object(app, "start") as start:
            self.assertTrue(self.pump(root, lambda: self.boxes, limit=5))
            self.assertIn("1 file was corrected for your game version and isn't downloaded yet", self.boxes[0][1][1])
            start.assert_called_once()
        self.pump(root, lambda: False, limit=2.2)           # (and it's saved: the next time nothing is corrected)
        self.assertEqual(len(self.boxes), 1)
        from skyrimdl import session
        kept = session.load(app.session_file)
        self.assertIn([2002], [p.selected for p in kept.plans])

    def test_nothing_is_offered_when_nothing_was_ever_downloaded(self):
        app, root = self.reopen(True, downloaded=False)
        self.assertIn("corrected", app.status_var.get())
        self.pump(root, lambda: False, limit=2.5)
        self.assertEqual(self.boxes, [])

    # -- windows with thousands of rows -------------------------------------------------------------------

    def test_the_last_of_thousands_of_updates_can_be_reached(self):
        from skyrimdl.gui.dialogs import RequirementsDialog, UpdatesDialog
        from skyrimdl.engine import MissingRequirement
        from skyrimdl.nexus import Requirement
        from skyrimdl.updates import Update
        app, root, _ = self.looked_up(2000)
        plan = app.plans[0]
        needs = [MissingRequirement(["A"], Requirement(mod_id=i, name=f"M{i}", url=LINK % i, notes="", external=False))
                 for i in range(1, 2001)]
        newer = [Update(plan, plan.options[0], plan.options[1], "newer file uploaded")] * 2000
        for kind, rows in ((UpdatesDialog, newer), (RequirementsDialog, needs)):
            dlg = kind(root, rows)
            dlg.geometry("820x480")
            tree = dlg.rows.tree
            last = tree.get_children()[-1]
            tree.see(last)
            root.update()
            x, y, w, h = tree.bbox(last, "get")
            self.assertLess(y + h, dlg.winfo_height())
            tree.event_generate("<ButtonRelease-1>", x=x + w // 2, y=y + h // 2)
            root.update()
            self.assertEqual([v.get() for v, _ in dlg.vars], [True] * 1999 + [False])
            (dlg._use if hasattr(dlg, "_use") else dlg._add)()
            self.assertEqual(len(dlg.chosen), 1999)

    # -- small things ----------------------------------------------------------------------------------

    def test_small_wheel_steps_add_up(self):
        from skyrimdl.scrolling import wheel_scroll
        root = tk.Tk()
        self.addCleanup(root.destroy)
        target = tk.Canvas(root)
        bound = {}
        target.bind = lambda seq, fn, add=None: bound.setdefault(seq, fn)
        moved = []
        target.yview_scroll = lambda n, what: moved.append(n)
        wheel_scroll(target)
        with mock.patch("skyrimdl.scrolling.sys.platform", "win32"):
            for _ in range(8):
                bound["<MouseWheel>"](mock.Mock(num=None, delta=-30))
            self.assertEqual(sum(moved), 6)                 # two whole notches
            moved.clear()
            bound["<MouseWheel>"](mock.Mock(num=None, delta=120))
            self.assertEqual(moved, [-3])

    def test_a_picture_belongs_to_its_file_not_to_a_place_in_memory(self):
        from skyrimdl.gui.unsure import UnsureDialog
        window = mock.Mock(pictures={}, _wanted=None)
        window.app.events.put = lambda event: window.pictures.__setitem__(event[1][1], event[1][2])
        for file_id in (1, 2):
            item = mock.Mock(file_id=file_id)
            item.picture.return_value = f"picture of {file_id}"
            with mock.patch("skyrimdl.gui.unsure.threading.Thread",
                            lambda target, daemon: mock.Mock(start=target)):
                UnsureDialog._tell_about(window, item, mock.Mock(image="a.png", about="x"))
        self.assertEqual(window.pictures, {(1, "a.png"): "picture of 1", (2, "a.png"): "picture of 2"})


if __name__ == "__main__":
    unittest.main()
