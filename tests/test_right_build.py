"""Picking the file that is built for your game version (real descriptions from Nexus)."""

import unittest

from skyrimdl import updates
from skyrimdl.engine import ModPlan, rechoose
from skyrimdl.gameversion import GameTarget, fit
from skyrimdl.links import parse_line
from skyrimdl.selection import MAIN, OLD, FileOption, annotate, visible_options

AE, SE, NEW = GameTarget((1, 6, 1170)), GameTarget((1, 5, 97)), GameTarget((1, 7, 104))


def status(description, target=AE, name="Main File"):
    return fit(name, "", description, target).status


class DescriptionTests(unittest.TestCase):
    def test_says_it_doesnt_work_on_yours(self):
        for text in ("For Skyrim SE 1.5.39 - 1.5.97. Not works for anniversary edition EXE(1.6x).",
                     "Doesn't work with AE.", "Not compatible with the Anniversary Edition"):
            self.assertEqual(status(text), "other", text)
            self.assertEqual(status(text, NEW), "other", text)
            self.assertNotEqual(status(text, SE), "other", text)
        text = "For anniversary edition exe(1.6x). Not works for special edition(1.5.39 - 1.5.97)."
        self.assertNotEqual(status(text), "other")
        self.assertEqual(status(text, SE), "other")

    def test_says_what_it_is_built_for(self):
        for text, fits in (("SKSE 2.3.1 / SSE (SAE) 1.7.104", NEW), ("SKSE 2.0.19 or 2.0.20 / SSE 1.5.97", SE),
                           ("Support for Runtime 1.5.97 (Requires SKSE64 v2.0.19)", SE),
                           ("For RM 0.4.16 and matching SKSE64 version\nGame version 1.5.97 (SE)", SE),
                           ("Supported game version: v1.7.104", NEW), ("SKSE 2.2.6 / SSE (SAE) 1.6.1170", AE)):
            for target in (AE, SE, NEW):
                self.assertEqual(status(text, target), "ok" if target is fits else "other", (text, target.version))

    def test_only_one_build(self):
        text = "Compatible only with SkyrimSE.exe 1.6.640"
        self.assertEqual(status(text, name="FISSES (Anniversary Edition) BETA"), "other")
        self.assertEqual(status(text, GameTarget((1, 6, 640)), name="FISSES (Anniversary Edition) BETA"), "ok")

    def test_no_false_alarms(self):
        for text in ("CommonLibSSE-NG update with added support for Skyrim 1.7.99, previous versions are still compatible",
                     "CommonLibSSE-NG update with support for Skyrim 1.6.1170 and 1.7.99.",
                     "For Skyrim SE 1.5.39 and newer game version.", "Updated for AE 1.6.640",
                     "Works on all versions. Tested on Skyrim 1.5.97.", "Not for beginners. AE users: read the page",
                     "Fixed a crash on Skyrim 1.7.104", "Doesn't work with Skyrim VR. Needs AE or SE."):
            self.assertNotEqual(status(text), "other", text)


def file(file_id, name, description, category=OLD, uploaded=None):
    return FileOption(file_id, name, f"{name}-{file_id}.7z", "1", category, 100, description=description,
                      uploaded=uploaded or file_id, is_primary=False)


def jcontainers():
    return [file(463765, "JContainers SE", "SKSE 2.2.6 / SSE (SAE) 1.6.1170"),
            file(482214, "JContainers GOG", "SKSE GOG 2.2.6 / Skyrim GOG 1.6.1179"),
            file(800245, "JContainers SE", "SKSE 2.3.1 / SSE (SAE) 1.7.104", MAIN),
            file(800243, "JContainers VR", "For Skyrim VR 1.4.15 and SKSE 2.0.12", MAIN),
            file(813180, "JContainers SE", "SKSE 2.2.8 / SSE (SAE) 1.6.1170"),
            file(818785, "JContainers SE", "SKSE 2.0.19 or 2.0.20 / SSE 1.5.97", MAIN)]


class OldFileTests(unittest.TestCase):
    def plan(self, options):
        return ModPlan(parse_line("https://www.nexusmods.com/skyrimspecialedition/mods/16495")[0], options=options)

    def test_the_old_file_for_your_version_is_used(self):
        plan = self.plan(jcontainers())
        for target, file_id in ((AE, 813180), (NEW, 800245), (SE, 818785), (AE, 813180)):
            rechoose(plan, None, target)
            self.assertEqual((plan.selected, plan.needs_choice), ([file_id], False))
        self.assertIn("for your version", next(o for o in plan.options if o.file_id == 813180).category_label)
        self.assertIn(813180, [o.file_id for o in visible_options(plan.options)])

    def test_not_when_a_current_file_will_do(self):
        options = [file(1, "Mod", "SSE 1.6.1170"), file(2, "Mod", "Main Download", MAIN)]
        annotate(options, AE)
        self.assertEqual(options[0].category, OLD)

    def test_not_another_kind_of_file(self):
        options = [file(1, "Source code", "SSE 1.6.1170"), file(2, "Mod", "SSE 1.7.104", MAIN)]
        annotate(options, AE)
        self.assertEqual(options[0].category, OLD)

    def test_a_wrong_pick_of_before_is_put_right(self):
        wrong, by_hand = self.plan(jcontainers()), self.plan(jcontainers())
        for plan in (wrong, by_hand):
            plan.selected = [800245]
        by_hand.chosen_by_user = True
        for plan in (wrong, by_hand):
            annotate(plan.options, AE)
        self.assertEqual(updates.mend([wrong, by_hand], AE), [wrong])
        self.assertEqual((wrong.selected, by_hand.selected), ([813180], [800245]))
        self.assertEqual(updates.mend([wrong, by_hand], AE), [])

    def test_it_is_installed_over_the_wrong_one(self):
        plan = self.plan(jcontainers())
        rechoose(plan, None, AE)
        self.assertEqual(plan.older_files(813180), [800245, 818785])        # (not the GOG or VR ones)

    def test_a_wrong_pick_with_nothing_better_stays(self):
        plan = self.plan([file(2, "Mod", "SSE 1.5.97", MAIN)])
        plan.selected = [2]
        annotate(plan.options, AE)
        self.assertEqual(updates.mend([plan], AE), [])
        self.assertEqual(plan.selected, [2])


if __name__ == "__main__":
    unittest.main()
