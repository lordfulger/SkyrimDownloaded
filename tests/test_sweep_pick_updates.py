"""A hotfix Nexus links as the "newer version" of the main file goes with it, never in its place."""
import unittest

from skyrimdl import updates
from skyrimdl.gameversion import GameTarget
from skyrimdl.selection import annotate
from skyrimdl.setup import Setup

from tests.test_old_versions import file, plan

AE = GameTarget((1, 6, 1170))
BIG, SMALL = 900_000_000, 40_000


def part(file_id, name, category=2, size=SMALL, **more):
    return file(file_id, name, size=size, category_id=category, **more)


class AdditionTests(unittest.TestCase):
    def check(self, files, links, selected=(1,), target=AE, known=None, by="setup"):
        known = files[:1] if known is None else known
        annotate(files, target)
        p = plan(known, selected, {})
        p.picked_by = by

        class Client:
            def files_and_updates(self, game, mod_id, fresh=False):
                return [f.raw for f in files], [{"old_file_id": a, "new_file_id": b} for a, b in links]

            def mod(self, game, mod_id, fresh=False):
                return p.mod
        found, errors = updates.check_updates(Client(), [p], target)
        self.assertEqual(errors, [])
        go, left = updates.ready(found)
        updates.apply(go)
        return p, go, left

    def test_a_linked_hotfix_goes_with_the_main_file(self):
        for by in ("setup", "", "hand", "kept"):
            with self.subTest(by=by):
                p, go, left = self.check([file(1, size=BIG), part(2, "Lux Hotfix 1.0.1")], [(1, 2)], by=by)
                self.assertEqual((p.selected, left), ([1, 2], []))
                self.assertIn(" + ", go[0].label)
                self.assertFalse(updates.behind(p))

    def test_the_hotfix_isnt_installed_over_the_main_file(self):
        # 0.9 -> 1.0 -> its hotfix: 1.0 goes over the 0.9 that is installed, the hotfix next to it.
        p, go, left = self.check([file(3, "Lux 0.9", size=BIG, category_id=4), file(1, size=BIG), part(2, "Lux Hotfix")],
                                 [(3, 1), (1, 2)])
        p.newer_than = {3: 1, 1: 2}
        self.assertEqual((p.selected, p.older_files(1), p.older_files(2)), ([1, 2], [3], []))

    def test_a_main_file_that_says_it_needs_the_main_file_too(self):
        p, go, left = self.check([file(1, size=BIG), part(2, "Lux fix", 1, description="Requires the main file.")], [(1, 2)])
        self.assertEqual(p.selected, [1, 2])

    def test_a_newer_main_file_still_takes_the_old_ones_place(self):
        p, go, left = self.check([file(1, category="OLD_VERSION", size=BIG), file(2, size=BIG, version="2")], [(1, 2)], known=[file(1, size=BIG)])
        self.assertEqual(p.selected, [2])
        p, go, left = self.check([part(1, "Lux - Patch"), part(2, "Lux - Patch 2")], [(1, 2)])
        self.assertEqual(p.selected, [2])                       # one update file for another

    def test_a_newer_main_file_and_its_hotfix(self):
        p, go, left = self.check([file(1, category="OLD_VERSION", size=BIG), file(2, size=BIG, version="2"),
                                  part(3, "Lux Hotfix 2.1"), part(4, "Lux Hotfix 2.2")], [(1, 2), (2, 3), (3, 4)], known=[file(1, size=BIG)])
        self.assertEqual(p.selected, [2, 4])

    def test_a_newer_hotfix_takes_the_old_hotfixs_place(self):
        files = [file(1, size=BIG), part(2, "Lux Hotfix 1"), part(3, "Lux Hotfix 2")]
        p, go, left = self.check(files, [(1, 2), (2, 3)], selected=(1, 2), known=files[:2])
        self.assertEqual(p.selected, [1, 3])

    def test_an_archived_main_file_is_not_traded_for_a_small_update(self):
        p, go, left = self.check([file(1, category="OLD_VERSION", size=BIG), part(2, "Lux Hotfix"), file(3, "Lux Remade", size=BIG)],
                                 [(1, 2)], known=[file(1, size=BIG)])
        self.assertEqual(p.selected, [1, 2])
        self.assertEqual([u.new.file_id for u in left], [3])    # its replacement is a guess: yours to take

    def test_an_optional_file_as_big_as_the_main_file_is_left_to_you(self):
        p, go, left = self.check([file(1, size=BIG), part(2, "Lux 2 test", 3, size=BIG)], [(1, 2)])
        self.assertEqual((p.selected, go, [u.new.file_id for u in left]), ([1], [], [2]))

    def test_one_you_saw_and_didnt_tick_isnt_added_later(self):
        files = [file(1, size=BIG), part(2, "Lux Hotfix")]
        p, go, left = self.check(files, [(1, 2)], known=files, by="hand")
        self.assertEqual((p.selected, go, left), ([1], [], []))

    def test_one_that_isnt_for_your_setup_isnt_added(self):
        files = lambda name: [file(1, size=BIG), part(2, name)]  # noqa: E731
        cbbe = GameTarget((1, 6, 1170), setup=Setup(female_body="cbbe"))
        self.assertEqual(self.check(files("Lux - BHUNP hotfix"), [(1, 2)], target=cbbe)[0].selected, [1])
        self.assertEqual(self.check(files("Lux - CBBE hotfix"), [(1, 2)], target=cbbe)[0].selected, [1, 2])
        off = GameTarget((1, 6, 1170), setup=Setup(updates="off"))
        self.assertEqual(self.check(files("Lux hotfix"), [(1, 2)], target=off)[0].selected, [1])
        self.assertEqual(self.check(files("Lux hotfix for 1.5.97"), [(1, 2)])[0].selected, [1])

    def test_a_main_file_lost_to_its_hotfix_comes_back(self):
        for by in ("setup", "hand"):
            p = plan([file(1, size=BIG), part(2, "Lux Hotfix")], [2], {1: 2})
            p.reason, p.picked_by = updates.MOVED, by
            annotate(p.options, AE)
            self.assertEqual(updates.mend([p], AE), [p])
            self.assertEqual(p.selected, [1, 2])
            self.assertEqual(updates.mend([p], AE), [])
        p.selected, p.reason = [2], "your choice"               # you took only the hotfix yourself
        self.assertEqual(updates.mend([p], AE), [])


if __name__ == "__main__":
    unittest.main()
