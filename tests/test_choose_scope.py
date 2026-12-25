"""Choose options only walks what needs you; the Check these list (Task 6).
Uses the window's own code without opening a window; needs tkinter to import it."""
import types
import unittest

try:
    import tkinter  # noqa: F401
    HAVE_TK = True
except ImportError:
    HAVE_TK = False

from skyrimdl.config import Settings
from skyrimdl.engine import ModPlan
from skyrimdl.links import ListEntry
from skyrimdl.selection import FileOption


def plan(mod_id, **state):
    files = [FileOption(mod_id * 10, "Main A", "a.7z", "1", 1, 10, is_primary=True),
             FileOption(mod_id * 10 + 1, "Main B", "b.7z", "1", 1, 10)]
    p = ModPlan(ListEntry("skyrimspecialedition", mod_id), options=files, selected=[mod_id * 10])
    for name, value in state.items():
        setattr(p, name, value)
    return p


@unittest.skipUnless(HAVE_TK, "needs tkinter")
class ChooseScopeTests(unittest.TestCase):
    def host(self, method="assisted"):
        from skyrimdl.gui.common import SHOW_FILTERS
        from skyrimdl.gui.plan import PlanMixin

        class Host(PlanMixin):
            pass
        h = Host()
        h.asks = plan(1, needs_choice=True, reason="2 files to choose from")
        h.to_check = plan(2, picked_by="setup", check="author's default - couldn't tell Main A from Main B",
                          reason="author's default")
        h.certain = plan(3, picked_by="setup", reason="CBBE (your body)")
        h.by_hand = plan(4, picked_by="hand", reason="your choice")
        h.plans = [h.asks, h.to_check, h.certain, h.by_hand]
        h.settings = Settings(method=method)
        h.choose_start = ""
        h._row_plan = {}
        h.show = SHOW_FILTERS[0]
        h.show_var = types.SimpleNamespace(get=lambda: h.show)
        return h

    def test_only_mods_that_need_you_are_walked(self):
        h = self.host()
        self.assertEqual(h.choices_to_walk(), ([h.asks], 0))
        plans, start = h.choices_to_walk(show_all=True)
        self.assertEqual((plans, start), (h.plans, 0))

    def test_manual_walks_every_mod_with_options_as_before(self):
        h = self.host("manual")
        self.assertEqual(h.choices_to_walk()[0], h.plans)

    def test_start_from_is_kept(self):
        h = self.host()
        h.choose_start = h.certain.entry.key
        self.assertEqual(h.choices_to_walk(show_all=True)[1], 2)
        self.assertEqual(h.choices_to_walk()[1], 0)             # not among the ones to choose: first waiting

    def test_skipped_for_now_come_last(self):
        h = self.host()
        later = plan(5, needs_choice=True, reason="skipped for now")
        h.plans = [later] + h.plans
        self.assertEqual(h.choices_to_walk()[0], [h.asks, later])

    def test_check_these_filter(self):
        from skyrimdl.gui.common import SHOW_FILTERS
        h = self.host()
        self.assertIn("Check these", SHOW_FILTERS)
        self.assertEqual(SHOW_FILTERS.index("Check these"), SHOW_FILTERS.index("Still to choose") + 1)
        h.show = "Check these"
        self.assertEqual([p for p in h.plans if h._matches(p, "")], [h.to_check])

    def test_status_says_what_to_check(self):
        h = self.host()
        self.assertEqual(h.plan_status(h.to_check),
                         "? author's default - couldn't tell Main A from Main B \u00b7 author's default")
        self.assertEqual(h.plan_status(h.certain), "CBBE (your body)")
        self.assertEqual(h.plan_status(h.asks), "Choose files: 2 files to choose from")

    def test_ticking_a_file_by_hand_makes_the_pick_yours(self):
        h = self.host()
        h._mark_chosen(h.to_check)
        self.assertEqual((h.to_check.check, h.to_check.picked_by), ("", "hand"))

    def test_looks_right_keeps_the_pick(self):
        h = self.host()
        h._refresh_row = lambda p: None
        h.save_session = lambda: None
        h.looks_right(h.to_check)
        self.assertEqual((h.to_check.check, h.to_check.picked_by, h.to_check.selected, h.to_check.reason),
                         ("", "hand", [20], "author's default - you said it looks right"))

    def test_decided_summary(self):
        h = self.host()
        self.assertEqual(h.setup_summary(), "2 decided by your setup, 1 to check")
        self.assertEqual(self.host("manual").setup_summary(), "")


if __name__ == "__main__":
    unittest.main()
