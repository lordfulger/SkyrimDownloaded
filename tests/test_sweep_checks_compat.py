"""The compatibility check on a list of thousands: no work that grows with its square."""

import unittest
from unittest import mock

from skyrimdl import compat
from skyrimdl.engine import ModPlan
from skyrimdl.links import ListEntry
from skyrimdl.nexus import ModInfo
from skyrimdl.selection import FileOption


def plan(mod_id, name, text="", files=("Main",)):
    options = [FileOption(mod_id * 10 + i, n, f"{mod_id}-{i}.7z", "1", 3 if i else 1, 10) for i, n in enumerate(files)]
    return ModPlan(ListEntry("skyrimspecialedition", mod_id), ModInfo("skyrimspecialedition", mod_id, name, raw={"description": text}),
                   options, selected=[mod_id * 10])


class Counted(list):
    """A list that counts how often it is gone through."""
    times = 0

    def __iter__(self):
        Counted.times += 1
        return super().__iter__()


class SpeedTests(unittest.TestCase):
    def plans(self, n):
        return [plan(i, f"Quarry{i} Armor", f"Requires Quarry{i % n + 1} Armor. Works with Quarry{(i + 1) % n + 1} Armor.",
                     ("Main", f"Quarry{i % n + 1} Armor patch")) for i in range(1, n + 1)]

    def test_the_findings_arent_gone_through_for_every_mod(self):
        report = compat.check(self.plans(40))
        self.assertEqual([len(report.by_kind(k)) for k in (compat.PATCH, compat.NEEDS, compat.WORKS_WITH)], [40, 40, 40])
        report.findings = Counted(report.findings)
        Counted.times = 0
        self.assertEqual(len(compat.patches_to_tick(report)), 40)
        self.assertLess(Counted.times, 5)

    def test_only_mods_that_can_be_meant_are_looked_for(self):
        # "Armor" is in every name: the word that few have tells which ones to look at
        looked = []
        real = compat._mentions
        with mock.patch.object(compat, "_mentions", lambda *a: looked.append(1) or real(*a)):
            compat.check(self.plans(40))
        self.assertLess(len(looked), 400)

    def test_mods_to_review_once_each(self):
        plans = self.plans(5)
        plans[4] = plan(5, "Quarry5 Armor", "Incompatible with Quarry1 Armor.")
        report = compat.check(plans)
        with mock.patch.object(ModPlan, "__eq__", side_effect=AssertionError("compared field by field")):
            review = report.plans_to_review()
        self.assertEqual(sorted(p.entry.mod_id for p in review), [1, 2, 3, 4, 5])

    def test_a_required_mod_on_the_page_too_is_said_once(self):
        a, b = plan(1, "Alpha Armor", "Requires Beta Armor."), plan(2, "Beta Armor")

        class Client:
            def requirements(self, game, mod_id):
                from skyrimdl.nexus import Requirement
                return [Requirement(2, "Beta Armor", "")] if mod_id == 1 else []
        self.assertEqual([f.kind for f in compat.check([a, b], Client()).findings], [compat.NEEDS])


if __name__ == "__main__":
    unittest.main()
