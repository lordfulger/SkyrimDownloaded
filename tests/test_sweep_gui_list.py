"""The list, the picks and the windows about them, as found by the review of 1.28. Drives the real
window against the fake Nexus server; needs tkinter and a display."""

import json
import time
import unittest
from unittest import mock

from tests import test_run_all as base
from tests.test_run_all import HAVE_TK

if HAVE_TK:
    import tkinter as tk
    from tkinter import filedialog, messagebox

from skyrimdl.nexus import NexusError

LINK = "https://www.nexusmods.com/skyrimspecialedition/mods/%d"


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class ListTests(unittest.TestCase):
    setUp, pump, app = base.RunAllTests.setUp, base.RunAllTests.pump, base.RunAllTests.app

    def file(self, name, *mods, text=None):
        path = self.tmp / name
        path.write_text(text if text is not None else "\n".join(LINK % m for m in mods), encoding="utf-8")
        return path

    def looked_up(self, *mods, method="assisted", path=None):
        """The window with these mods looked up (without the windows that come after it)."""
        app, root, inst = self.app(method)
        self.after = app._requirements_done
        app._requirements_done = lambda *a, **k: None
        if path is None:
            app.list_text.delete("1.0", "end")
            app.list_text.insert("1.0", "\n".join(LINK % m for m in mods))
        else:
            self.open(app, path)
        self.lookup(app, root)
        return app, root

    def open(self, app, path):
        with mock.patch.object(filedialog, "askopenfilename", return_value=str(path)):
            app.open_list()

    def lookup(self, app, root):
        before = app.plans
        self.assertTrue(app.lookup())
        self.assertTrue(self.pump(root, lambda: app.plans is not before and not app.busy, limit=10))

    def plan(self, app, mod_id):
        return next(p for p in app.plans if p.entry.mod_id == mod_id)

    def hand(self, app, mod_id, *files):
        plan = self.plan(app, mod_id)
        plan.selected, plan.needs_choice, plan.chosen_by_user = list(files), False, True
        return plan

    def saved(self, path):
        from skyrimdl.config import choices_path
        return json.loads(choices_path(path).read_text(encoding="utf-8"))["mods"] if choices_path(path).exists() else {}

    # -- picks are kept beside their own list ----------------------------------------------

    def test_picks_are_saved_when_another_list_is_opened(self):
        a, b = self.file("a.txt", 2000, 266), self.file("b.txt", 2000, 12604)
        app, root = self.looked_up(path=a)
        key = self.hand(app, 2000, 2002).entry.key
        self.open(app, b)
        self.assertEqual(self.saved(a)[key]["files"], [2002])
        self.assertEqual(self.saved(b), {})
        # Start downloads before looking B up is still about A's mods: B gets none of its picks.
        app.start()
        self.assertEqual(self.saved(b), {})
        self.pump(root, lambda: not app.busy, limit=10)
        self.lookup(app, root)
        self.hand(app, 2000, 2001)
        self.open(app, a)
        self.assertEqual(self.saved(b)[key]["files"], [2001])
        self.lookup(app, root)
        self.assertEqual(self.plan(app, 2000).selected, [2002])      # A's own pick, not B's

    def test_picks_are_saved_when_starting_over_and_after_choose_options(self):
        a = self.file("a.txt", 2000, 266)
        app, root = self.looked_up(path=a)
        key = self.plan(app, 2000).entry.key

        def act():
            dlg = next(w for w in root.winfo_children() if type(w).__name__ == "ChoiceDialog")
            for var, fid in dlg.vars:
                var.set(fid == 2002)
            dlg.finish()
        root.after(200, act)
        app.walk_choices(show_all=True)
        self.assertEqual(self.saved(a)[key]["files"], [2002])
        self.hand(app, 2000, 2001)
        with mock.patch.object(messagebox, "askyesno", return_value=True):
            app.start_over()
        self.assertEqual(self.saved(a)[key]["files"], [2001])

    def test_a_lookup_that_fails_keeps_the_mod_and_your_pick(self):
        app, root = self.looked_up(2000, 266)
        self.hand(app, 2000, 2002)
        title = self.plan(app, 2000).title
        good = app.client.mod
        app.client.mod = mock.Mock(side_effect=NexusError("Can't reach Nexus Mods"))
        self.lookup(app, root)
        plan = self.plan(app, 2000)
        self.assertIn("reach", plan.error)
        self.assertEqual((plan.title, plan.selected), (title, [2002]))
        app.client.mod = good
        self.lookup(app, root)
        plan = self.plan(app, 2000)
        self.assertEqual((plan.error, plan.selected, plan.picked_by), (None, [2002], "hand"))

    def test_a_mod_you_left_out_is_saved_as_left_out(self):
        a = self.file("a.txt", 2000, 266)
        app, root = self.looked_up(path=a)
        key = self.hand(app, 2000).entry.key
        self.open(app, self.file("b.txt", 12604))
        self.assertEqual(self.saved(a)[key]["files"], [])

    def test_what_still_waits_for_you_isnt_saved_as_chosen(self):
        a = self.file("a.txt", 2000, 266)
        app, root = self.looked_up(path=a, method="manual")
        waits = self.plan(app, 2000)
        self.assertTrue(waits.needs_choice)
        self.hand(app, 266, 501)
        self.open(app, self.file("b.txt", 12604))
        self.assertNotIn(waits.entry.key, self.saved(a))
        self.assertIn(self.plan(app, 266).entry.key, self.saved(a))

    def test_a_list_that_isnt_a_file_gets_no_choices_file(self):
        app, root = self.looked_up(2000, 266)
        self.hand(app, 2000, 2002)
        self.open(app, self.file("b.txt", 12604))
        self.assertEqual([p.name for p in self.tmp.glob("*.choices.json")], [])

    # -- a lookup doesn't come in between ---------------------------------------------------

    def test_a_lookup_that_waited_doesnt_start_under_an_open_window(self):
        app, root = self.looked_up(2000, 266)
        calls = []
        with mock.patch.object(app, "lookup", side_effect=lambda: calls.append(1) or True):
            win = tk.Toplevel(root)
            win.grab_set()
            app._pending_lookup = True
            app.lookup_if_added()
            self.pump(root, lambda: False, limit=0.4)
            self.assertEqual(calls, [])
            win.destroy()
            self.assertTrue(self.pump(root, lambda: calls, limit=5))

    def test_pick_another_file_waits_for_a_running_job(self):
        from skyrimdl.gui.light import LightDialog
        from skyrimdl.gui.ready import ReadyDialog
        for kind in (ReadyDialog, LightDialog):
            app = mock.Mock()
            app.busy_with_list.return_value = True
            window = mock.Mock(app=app)
            window.selected.return_value = [mock.Mock(mod_id=1)]
            kind.pick_file(window)
            app.walk_choices.assert_not_called()

    def test_the_version_changed_during_the_lookup_counts(self):
        app, root, _ = self.app("assisted")
        app._requirements_done = lambda *a, **k: None
        app.list_text.delete("1.0", "end")
        app.list_text.insert("1.0", LINK % 1000)
        app.texture_var.set("1K")
        self.fake.state["delay"] = 0.2
        app.lookup()
        app.texture_var.set("2K")
        app._version_changed()
        self.assertTrue(self.pump(root, lambda: app.plans and not app.busy, limit=10))
        self.assertIn(202, app.plans[0].selected)
        self.assertNotIn(201, app.plans[0].selected)

    def test_new_files_stay_marked_after_a_lookup(self):
        from skyrimdl import nexuscache
        app, root = self.looked_up(2000, 266)
        app.client.disk_cache = nexuscache.shared()
        self.addCleanup(setattr, nexuscache, "_shared", None)
        app.client._cache.clear()
        self.lookup(app, root)                                      # now on disk
        self.plan(app, 2000).newer_files = True
        app.settings.newer_mod_ids = [2000, 777]
        self.lookup(app, root)
        self.assertTrue(self.plan(app, 2000).newer_files)
        app.client.disk_cache.forget("/games/skyrimspecialedition/mods/2000/files.json")
        app.client._cache.clear()
        self.lookup(app, root)                                      # its files were asked for again
        self.assertFalse(self.plan(app, 2000).newer_files)
        self.assertEqual(app.settings.newer_mod_ids, [777])

    def test_undo_doesnt_reach_back_before_a_lookup(self):
        app, root = self.looked_up(1000, 2000)
        self.hand(app, 1000, 201, 203)
        app.bulk("main-only")
        self.assertTrue(app._undo)
        self.lookup(app, root)
        app.undo_bulk()
        self.assertEqual(app.status_var.get(), "Nothing to undo.")

    def test_missed_connections_ticks_in_the_mods_as_they_are_now(self):
        from skyrimdl.connections import Row
        app, root = self.looked_up(1000, 2000)
        row = Row("patch", "USSEP Patch", "Pretty Textures", "for USSEP", "Download it", self.plan(app, 1000), 203, 1000)
        app._connect_window = None
        for plan in app.plans:
            plan.selected = [f for f in plan.selected if f != 203]
            plan.needs_choice = False
        self.lookup(app, root)                                      # new mods: the row's own is gone
        now = self.plan(app, 1000)
        now.selected = [201]
        now.needs_choice = False
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            app.add_missed([row])
        self.assertIn(203, now.selected)
        self.lookup(app, root)
        self.assertIn(203, self.plan(app, 1000).selected)           # and it's kept

    # -- adding to the list -------------------------------------------------------------------

    def missing(self, n):
        from skyrimdl.engine import MissingRequirement
        from skyrimdl.nexus import Requirement
        return [MissingRequirement(["SkyUI"], Requirement(mod_id=50000 + i, name=f"Needed {i}", url=LINK % (50000 + i),
                                                          notes="", external=False)) for i in range(n)]

    def test_required_mods_are_added_all_at_once(self):
        app, root = self.looked_up(2000)
        before = app.list_text.get("1.0", "end-1c")
        calls = []
        real = app.add_to_list
        with mock.patch.object(app, "lookup_if_added", return_value=True), \
                mock.patch.object(app, "add_to_list", side_effect=lambda *a: calls.append(1) or real(*a)):
            missing = self.missing(50)
            self.after(missing, True)
        self.assertEqual(len(calls), 1)
        text = app.list_text.get("1.0", "end-1c")
        self.assertTrue(text.startswith(before))
        self.assertEqual(text.count("required by SkyUI"), 50)
        self.assertTrue(app._pending_lookup)
        self.assertLessEqual({m.link for m in missing}, app.declined)

    def test_undo_takes_back_only_what_was_added(self):
        app, root = self.looked_up(2000)
        app.list_text.edit_reset()
        before = app.list_text.get("1.0", "end-1c")
        app.add_to_list([(LINK % 50001, "one")], "# Added requirements")
        app.add_to_list([(LINK % 50002, "two")], "# Added requirements")
        self.assertEqual(app.list_text.get("1.0", "end-1c"), before + "\n\n# Added requirements\n"
                         + LINK % 50001 + "    # one\n" + LINK % 50002 + "    # two\n")
        app.list_text.edit_undo()
        self.assertIn("50001", app.list_text.get("1.0", "end"))
        self.assertNotIn("50002", app.list_text.get("1.0", "end"))
        app.list_text.edit_undo()
        self.assertEqual(app.list_text.get("1.0", "end-1c"), before)

    def test_a_list_from_notepad_keeps_its_letters(self):
        path = self.tmp / "old.txt"
        raw = (LINK % 2000 + "  # Br\u00fccke").encode("cp1252")
        path.write_bytes(raw)
        with mock.patch("locale.getpreferredencoding", return_value="cp1252"):
            app, root = self.looked_up(path=path)
            self.assertIn("Br\u00fccke", app.list_text.get("1.0", "end"))
            app.add_to_list([(LINK % 50001, "one")], "# Added requirements")
        self.assertEqual(path.read_bytes(), raw)                    # not written over by itself
        path.write_bytes((LINK % 2000 + "  # Br\u00fccke").encode("utf-16"))
        app._read_list(path)
        self.assertIn("Br\u00fccke", app.list_text.get("1.0", "end"))

    def test_changes_you_havent_saved_arent_written_to_the_file(self):
        path = self.file("a.txt", 2000)
        app, root = self.looked_up(path=path)
        app.add_to_list([(LINK % 50001, "one")], "# Added requirements")
        self.assertIn("50001", path.read_text())                    # in step: kept in step
        app.list_text.insert("end", "# a try\n")
        app.add_to_list([(LINK % 50002, "two")], "# Added requirements")
        self.assertNotIn("a try", path.read_text())

    # -- the files list and Choose options -----------------------------------------------------

    def test_the_picked_mod_stays_picked_for_the_keyboard_too(self):
        app, root = self.looked_up(2000, 266)
        row = next(r for r, p in app._row_plan.items() if p.entry.mod_id == 266)
        app.tree.selection_set(row)
        app.tree.focus(row)
        root.update()
        app._fill_tree()
        root.update()
        self.assertEqual(app._focused_plan().entry.mod_id, 266)

    def test_the_list_is_filled_once_for_a_search(self):
        app, root = self.looked_up(2000, 266)
        fills = []
        real = app._update_plan_summary
        with mock.patch.object(app, "_update_plan_summary", side_effect=lambda: fills.append(1) or real()):
            app.filter_var.set("fences")
            app._fill_tree()
            self.pump(root, lambda: False, limit=0.5)
        self.assertEqual(len(fills), 1)
        self.assertEqual([p.entry.mod_id for p in app._row_plan.values()], [2000])
        self.assertTrue(all(app.tree.item(r, "open") for r in app._row_plan))

    def test_what_is_in_the_rows(self):
        from skyrimdl.gui.common import OFF, ON
        app, root = self.looked_up(2000)
        plan = self.hand(app, 2000, 2002)
        plan.options[0].name = "Odd {name} $x [y] \\ \""
        app._fill_tree()
        row, = app._row_plan
        got = {app.tree.item(r, "text"): app.tree.set(r, "get") for r in app.tree.get_children(row)}
        self.assertEqual(got, {"Odd {name} $x [y] \\ \"": OFF, "Fences Version B": ON})

    def dialog(self, root, *plans):
        from skyrimdl.gui.dialogs import ChoiceDialog
        dlg = ChoiceDialog(root, list(plans), False)
        self.addCleanup(lambda: dlg.winfo_exists() and dlg.destroy())
        return dlg

    def test_no_to_accept_the_rest_changes_nothing(self):
        app, root = self.looked_up(1000, 2000, method="manual")
        a, b = self.plan(app, 1000), self.plan(app, 2000)
        before = list(a.selected)
        dlg = self.dialog(root, a, b)
        for var, fid in dlg.vars:
            var.set(fid == 203)
        dlg.accept_rest()                                           # the boxes answer no
        self.assertEqual((a.selected, a.needs_choice), (before, True))
        with mock.patch.object(messagebox, "askyesno", return_value=True):
            dlg.accept_rest()
        self.assertEqual((a.selected, a.reason, a.picked_by), ([203], "your choice", "hand"))
        self.assertFalse(b.needs_choice)

    def test_unticked_patches_stay_unticked_after_show_all(self):
        app, root = self.looked_up(1000, 2000)
        plan = self.plan(app, 1000)
        app.compat = mock.Mock()
        app.compat.suggestions.return_value = {id(plan): {203: "for USSEP"}}
        app.compat.warnings.return_value = {}
        plan.selected = [201]
        seen = []

        def act():
            dlg = next(w for w in root.winfo_children() if type(w).__name__ == "ChoiceDialog")
            seen.append(dlg)
            if len(seen) == 1:
                root.after(300, act)
                dlg.reopen = (True, dlg.plan)
                dlg.grab_release()
                dlg.destroy()
            else:
                app.compat.suggestions.return_value = {}
                dlg.finish()
        root.after(200, act)
        app.walk_choices(plans=[plan])
        self.assertEqual(len(seen), 2)
        self.assertIn(app._patch_key(plan, 203), app.patch_declined)

    def test_thousands_of_skipped_mods_are_sorted_quickly(self):
        from skyrimdl.engine import ModPlan
        from skyrimdl.links import ListEntry
        from skyrimdl.selection import FileOption
        app, root = self.looked_up(2000)
        app.plans = [ModPlan(ListEntry("skyrimspecialedition", 1), needs_choice=True, selected=[1], options=[
            FileOption(k, "A file", "a.7z", "1", 1, 10) for k in range(8)],
            reason="skipped for now" if i % 2 else "") for i in range(1500)]
        began = time.perf_counter()
        plans, _ = app.choices_to_walk(True)
        self.assertLess(time.perf_counter() - began, 1.0)
        self.assertEqual([p.reason for p in plans], [""] * 750 + ["skipped for now"] * 750)

    def test_my_setup_works_off_the_windows_thread_with_a_long_list(self):
        import threading
        app, root = self.looked_up(1000, 2000)
        app.FEW = 1
        threads = []
        real = app._say_picking
        app._say_picking = lambda *a: threads.append(threading.current_thread()) or real(*a)
        app.settings.texture_size = "1K"
        app.texture_var.set("1K")
        app.apply_setup_now()
        self.assertTrue(app.busy)
        app.texture_var.set("2K")                   # changed while it works: the last one counts
        app._version_changed()
        self.assertTrue(self.pump(root, lambda: not app.busy and not app._deciding, limit=5))
        self.assertNotIn(threading.main_thread(), threads)
        self.assertIn(202, self.plan(app, 1000).selected)


if __name__ == "__main__":
    unittest.main()
