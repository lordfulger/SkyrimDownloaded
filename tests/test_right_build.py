"""Picking the file that is built for your game version (real descriptions from Nexus)."""

import unittest

from skyrimdl import updates
from skyrimdl.engine import ModPlan, rechoose
from skyrimdl.gameversion import GameTarget, fit
from skyrimdl.links import parse_line
from skyrimdl.selection import MAIN, OLD, OPTIONAL, UPDATE, FileOption, annotate, visible_options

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


class NameAgainstDescriptionTests(unittest.TestCase):
    """A name can carry the newest version a file works on: its description says so."""

    def test_a_file_for_every_version(self):
        said = "This is for ALL game versions up to 1.7.104.0."
        for target in (AE, SE, NEW):
            self.assertNotEqual(status(said, target, "Address Library All in One (1.7.104.0) v13"), "other")
        # the same page, the file that really is for one version
        said = "ID to offset for mod author easy lookup. For game version 1.7.104.0 (Steam) specifically."
        self.assertEqual(status(said, AE, "Offsets 1 7 104 0"), "other")

    def test_a_list_of_versions_with_yours_in_it(self):
        said = "CommonLibSSE-NG update with support for Skyrim 1.6.1170 and 1.7.99."
        self.assertNotEqual(status(said, AE, "Contextual Crosshair 1.7.99"), "other")
        self.assertEqual(status(said, SE, "Contextual Crosshair 1.7.99"), "other")

    def test_all_versions_from_or_before_one(self):
        for name, said, target, other in (
                ("Foo 1.6.1170", "For all versions from 1.6.1130 onwards", SE, True),
                ("Foo 1.5.97", "For all versions before 1.6", AE, True),
                ("Foo 1.7.104", "For all versions after 1.6.1170", AE, True),
                ("Foo 1.7.104", "Requires Address Library for all versions", AE, True),
                ("Foo 1.5.97", "Only works on 1.5.97. The NG file supports 1.6.640 and 1.6.1170", AE, True),
                ("Foo 1.7.104", "For all versions up to 1.6.640", AE, True),
                ("Foo 1.7.104", "For ALL game versions up to 1.7.104.0", AE, False),
                ("Foo 1.7.104", "For all versions since 1.5.97", AE, False),
                ("Foo 1.7.104", "For all versions.", AE, False),
                ("Foo 1.7.104", "For all versions of the game", AE, False)):
            self.assertEqual(status(said, target, name) == "other", other, said)

    def test_names_that_mean_it(self):
        for name, said in (
                ("Engine Fixes 7.0.21 beta for Skyrim AE 1.7.99", "This beta is for 1.7.99 only.  The SKSE preloader is "
                 "no longer required for 1.7.99, and you do not need it if you are on that version."),
                ("Bug Fixes SSE Anniversary (1.7.99.0 And Later)", "For game version 1.7.99.0 (And later)."),
                ("Touching You - DLL for 1.7.104", "For Skyrim 1.7.104 only. Needs SKSE64 2.3.1 and Address Library v13."),
                ("Mod for 1.7.104", "For 1.6.1170 use the other file. Not for all versions."),
                ("Mod for 1.7.104", "No support for Skyrim 1.6.1170.")):
            self.assertEqual(status(said, AE, name), "other", name)

    def test_what_the_dry_run_got_wrong(self):
        self.assertEqual(status("Compatible with SkyrimSE.exe 1.5.97.0 (SKSE64 2.0.17 ~ 2.0.20)", AE,
                                "FISSES (Special Edition)"), "other")
        self.assertNotEqual(status("The mod itself. Install with your mod manager, start a scene and press V.\nFOR Skyrim "
                                   "SE 1.5.97 USERS: It should work with the same file, but I haven't played it. SKSE"),
                            "other")
        for said in ("Updated for 1.7.99", "v. 2.1.5: Updated for Skyrim 1.7.104"):
            self.assertNotEqual(status(said), "other", said)
        for said in ("For v1.7.104", "Requires Skyrim SE v1.7.104.0"):
            self.assertEqual(status(said), "other", said)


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

    def papyrus(self):
        said = "Version {} for SKSE {}, Skyrim {}, & Address Library AE"
        name = "PapyrusUtil AE SE - Scripting Utility Functions"
        return self.plan([
            file(122686, "PapyrusUtil SE - Scripting Utility Functions", "Version 3.9 for SKSE64 2.0.20 & Skyrim 1.5.97", MAIN),
            file(319680, name, "Version 4.4 for SKSE 2.2.2+, Skyrim 1.6.640, & Address Library"),
            file(462773, name, said.format("4.6", "2.2.6", "1.6.1170"), MAIN),
            file(474875, "PapyrusUtil GOG - Scripting Utility Functions",
                 "FOR THE GOG VERSION OF SKYRIM ONLY. SKSE 2.2.6, Skyrim 1.6.1179(GOG)", MAIN),
            file(797330, name, said.format("4.8", "2.3.1", "1.7.104"), MAIN)])

    def test_the_right_one_of_several_main_files(self):
        plan = self.papyrus()
        for target, file_id in ((AE, 462773), (NEW, 797330), (SE, 122686)):
            rechoose(plan, None, target)
            self.assertEqual(plan.selected, [file_id], target.version)

    def test_a_wrong_main_file_is_put_right_too(self):
        plan = self.papyrus()
        plan.selected = [797330]
        annotate(plan.options, AE)
        self.assertEqual(updates.mend([plan], AE), [plan])
        self.assertEqual(plan.selected, [462773])
        self.assertIn(797330, plan.older_files(462773))         # goes over it in MO2

    def test_builds_whose_names_say_their_version_are_the_same_file(self):
        for wrong, right in (("Bug Fixes SSE Anniversary (1.7.99.0 And Later)",
                              "Bug Fixes SSE - Anniversary Edition (1.6.629.0 and later)"),
                             ("Engine Fixes 7.0.21 beta for Skyrim AE 1.7.99", "Engine Fixes - Main File")):
            plan = self.plan([file(1, right, "", MAIN), file(2, wrong, "", MAIN), file(3, "Extra for 1.7.99", "", MAIN)])
            plan.selected = [1]
            annotate(plan.options, AE)
            self.assertEqual(plan.older_files(1), [2], right)

    def test_part_of_the_mod_does_not_go_over_the_whole(self):
        full = "The full mod, for Skyrim SE 1.5.97"
        for name, said, size in (("Foo DLL AE 1.6.1170", "", 100), ("Foo AE 1.6.1170", "Just the dll.", 100),
                                 ("Foo AE 1.6.1170", "Requires the main file", 100), ("Foo AE 1.6.1170", "", 30)):
            plan = self.plan([file(1, "Foo SE 1.5.97", full, MAIN), file(2, name, said, MAIN)])
            plan.options[1].size_bytes = size
            plan.selected = [2]
            annotate(plan.options, AE)
            self.assertEqual(plan.older_files(2), [], (name, said))
        optional = self.plan([file(1, "Foo 1.5.97", full, MAIN), file(2, "Foo 1.6.1170", "", OPTIONAL)])
        optional.selected = [2]
        annotate(optional.options, AE)
        self.assertEqual(optional.older_files(2), [])

    def test_an_addition_whose_main_file_is_for_another_version_is_asked_about(self):
        from skyrimdl.setup import Setup
        plan = self.plan([file(1, "Foo SE 1.5.97", "The full mod", MAIN),
                          file(2, "Foo AE 1.6.1170", "Just the DLL, needs the main file", MAIN)])
        rechoose(plan, None, GameTarget((1, 6, 1170), setup=Setup()))
        self.assertIn("main file", plan.check)

    def test_one_that_does_not_need_the_main_file_stands_alone(self):
        for said in ("Replacer for Valerica. Does not require the main mod.", "Doesn't need the main file",
                     "You don\u2019t need the main file", "No longer requires the main file"):
            plan = self.plan([file(1, "Serana", "", MAIN), file(2, "Valerica", said, MAIN)])
            annotate(plan.options, AE)
            self.assertEqual(plan.options[1].category, MAIN, said)

    def test_an_update_that_needs_the_main_file(self):
        from skyrimdl.setup import Setup
        said = ("Only update for the SKSE plugin, still needs the main file Install over the main file Supports 1.5.97 to "
                "1.7.104")
        plan = self.plan([file(669995, "Simple Diving System", "OAR & Math Plugin are mandatory", MAIN),
                          file(798335, "SDS Update 1.0.4", said, MAIN)])
        plan.options[0].is_primary = True
        for setup in (Setup(), None):
            target = GameTarget((1, 6, 1170), setup=setup)
            annotate(plan.options, target)
            self.assertEqual([o.category for o in plan.options], [MAIN, UPDATE])
        rechoose(plan, None, GameTarget((1, 6, 1170), setup=Setup()))
        self.assertEqual(plan.selected, [669995, 798335])
        alone = [file(1, "Patch", "Needs the main file of another mod", MAIN)]
        annotate(alone, AE)
        self.assertEqual(alone[0].category, MAIN)


if __name__ == "__main__":
    unittest.main()
