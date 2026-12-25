"""Picking a mod's files from My setup (Task 3 of the My setup plan)."""
import json
import tempfile
import time
import unittest
from pathlib import Path

from skyrimdl import session
from skyrimdl.config import load_choice_owners, load_choices, save_choices
from skyrimdl.engine import ModPlan, apply_setup, rechoose
from skyrimdl.gameversion import GameTarget, parse_version
from skyrimdl.links import ListEntry, parse_line
from skyrimdl.selection import FileOption, choose
from skyrimdl.setup import Setup


def opt(fid, name, cat=1, primary=False, desc="", up=0):
    return FileOption(fid, name, name + ".7z", "1.0", cat, 6000, is_primary=primary, uploaded=up, description=desc)


def target(**answers):
    return GameTarget(setup=Setup(**answers))


def entry(text="1"):
    return parse_line(text)[0]


class SetupPickTests(unittest.TestCase):
    def test_body_variant_is_picked_without_asking(self):
        files = [opt(1, "Armor UNP", primary=True), opt(2, "Armor CBBE 3BA"), opt(3, "Armor BHUNP")]
        c = choose(entry(), files, target=target(female_body="3ba"))
        self.assertEqual((c.selected, c.needs_choice, c.check), ([2], False, ""))
        self.assertIn("CBBE 3BA (your body)", c.reason)
        self.assertEqual(c.by, "setup")

    def test_unsure_takes_the_primary_and_lists_it(self):
        files = [opt(1, "Fences Version 1"), opt(2, "Fences Version 2", primary=True)]
        c = choose(entry(), files, target=target(female_body="cbbe"))
        self.assertEqual((c.selected, c.needs_choice), ([2], False))
        self.assertEqual(c.check, "couldn't tell Fences Version 2 from Fences Version 1")
        self.assertEqual(c.reason, "author's default")

    def test_assisted_asks_when_unsure(self):
        files = [opt(1, "Fences Version 1", primary=True), opt(2, "Fences Version 2")]
        c = choose(entry(), files, target=target(when_unsure="ask"))
        self.assertTrue(c.needs_choice)
        self.assertEqual(c.selected, [1])

    def test_texture_size_esl_and_packed_still_apply(self):
        files = [opt(1, "Rocks 1K - Loose", primary=True), opt(2, "Rocks 2K - BSA"), opt(3, "Rocks 2K - Loose")]
        c = choose(entry(), files, target=target(texture="2K"))
        self.assertEqual((c.selected, c.check), ([2], ""))
        self.assertIn("2K (your texture size)", c.reason)
        loose = choose(entry(), files, target=target(texture="2K", archive="loose"))
        self.assertEqual(loose.selected, [3])

    def test_sizes_of_one_file_say_your_texture_size(self):
        files = [opt(1, "Pretty Textures 1K", primary=True), opt(2, "Pretty Textures 2K")]
        c = choose(entry(), files, target=target(texture="2K"))
        self.assertEqual((c.selected, c.check), ([2], ""))
        self.assertIn("2K (your texture size)", c.reason)
        self.assertNotIn("texture size", choose(entry(), files, target=target()).reason)

    def test_optional_files(self):
        files = [opt(1, "Main", primary=True), opt(2, "ENB Light patch", 3), opt(3, "Non-ENB patch", 3),
                 opt(4, "Russian translation", 3), opt(5, "Extra hats", 3)]
        c = choose(entry(), files, target=target(post="enb"))
        self.assertEqual((c.selected, c.needs_choice, c.check), ([1, 2], False, ""))

    def test_your_language_is_taken(self):
        files = [opt(1, "Main", primary=True), opt(2, "German translation", 3), opt(3, "Russian translation", 3)]
        self.assertEqual(choose(entry(), files, target=target(language="german")).selected, [1, 2])
        self.assertEqual(choose(entry(), files, target=target()).selected, [1])

    def test_update_file_newer_than_main_is_taken(self):
        files = [opt(1, "Main", primary=True, up=100), opt(2, "Hotfix", 2, up=200), opt(3, "Old hotfix", 2, up=50)]
        self.assertEqual(choose(entry(), files, target=target()).selected, [1, 2])
        self.assertEqual(choose(entry(), files, target=target(updates="off")).selected, [1])

    def test_nothing_for_your_game_version_is_left_out_and_listed(self):
        t = GameTarget(parse_version("1.6.1170"), setup=Setup())
        files = [opt(1, "Thing for 1.5.97", primary=True), opt(2, "Readme", 5)]
        c = choose(entry(), files, target=t)
        self.assertEqual((c.selected, c.needs_choice), ([], False))
        self.assertIn("game version", c.check)
        asked = choose(entry(), files, target=GameTarget(parse_version("1.6.1170"), setup=Setup(when_unsure="ask")))
        self.assertTrue(asked.needs_choice)

    def test_everything_ruled_out_still_gets_a_file_and_a_reason(self):   # Review Focus 3
        files = [opt(1, "Armor UNP", primary=True), opt(2, "Armor BHUNP")]
        c = choose(entry(), files, target=target(female_body="cbbe"))
        self.assertEqual(c.selected, [1])
        self.assertIn("none of them", c.check)

    def test_what_the_main_file_already_says_doesnt_switch_extras_on(self):
        # Seen on CBBE's own page: every file says "CBBE", so that tells nothing about the extras.
        files = [opt(1, "Caliente's Beautiful Bodies Enhancer CBBE - v2.0.3", primary=True),
                 opt(2, "CBBE Outfits - No Rim Lighting", 3), opt(3, "PSD Resources (CBBE) - v1.0.3", 5)]
        c = choose(entry(), files, target=target(female_body="cbbe"))
        self.assertEqual((c.selected, c.check), ([1], ""))
        # ...but an extra that says more than the main file does is taken (Ciri's Outfit).
        files = [opt(1, "Ciri's Outfit 1.5", primary=True), opt(2, "Ciri's Outfit CBBE-Bodyslide", 3),
                 opt(3, "Ciri's Outfit UNP-Bodyslide", 3)]
        c = choose(entry(), files, target=target(female_body="cbbe", bodyslide="yes"))
        self.assertEqual(c.selected, [1, 2])

    def test_numbered_parts_are_all_taken(self):
        files = [opt(1, "Skyrim 202X - Part 1 - Architecture", primary=True), opt(2, "Skyrim 202X - Part 2 - Landscape"),
                 opt(3, "Skyrim 202X - Part 3 - Other")]
        c = choose(entry(), files, target=target())
        self.assertEqual((c.selected, c.check), ([1, 2, 3], ""))
        self.assertIn("all 3 parts", c.reason)

    def test_list_rules_win(self):
        files = [opt(1, "Armor UNP", primary=True), opt(2, "Armor CBBE")]
        c = choose(entry("1 | match=UNP"), files, target=target(female_body="cbbe"))
        self.assertEqual((c.selected, c.by), ([1], "list"))

    def test_manual_method_is_unchanged(self):
        files = [opt(1, "Armor UNP", primary=True), opt(2, "Armor CBBE")]
        c = choose(entry(), files, target=GameTarget())
        self.assertEqual((c.selected, c.needs_choice, c.by), ([1], True, ""))


class OwnershipTests(unittest.TestCase):
    FILES = [opt(1, "Armor UNP", primary=True), opt(2, "Armor CBBE")]

    def plan(self, by, selected=(1,)):
        return ModPlan(ListEntry("skyrimspecialedition", 1), options=list(self.FILES), selected=list(selected),
                       picked_by=by)

    def test_hand_picks_win(self):
        plan = self.plan("hand")
        self.assertEqual(apply_setup([plan], target(female_body="cbbe"), keep_kept=False), (0, 0))
        self.assertEqual(plan.selected, [1])

    def test_kept_picks_follow_the_keep_answer(self):
        plan = self.plan("kept")
        apply_setup([plan], target(female_body="cbbe"), keep_kept=True)
        self.assertEqual(plan.selected, [1])
        self.assertEqual(apply_setup([plan], target(female_body="cbbe"), keep_kept=False), (1, 0))
        self.assertEqual((plan.selected, plan.picked_by), ([2], "setup"))

    def test_uncertain_ones_are_counted(self):
        plan = ModPlan(ListEntry("skyrimspecialedition", 1), options=[opt(1, "V1", primary=True), opt(2, "V2")])
        self.assertEqual(apply_setup([plan], target(), keep_kept=True), (1, 1))
        self.assertTrue(plan.check)

    def test_chosen_by_user_still_works_for_the_window(self):
        plan = self.plan("setup")
        self.assertFalse(plan.chosen_by_user)
        plan.chosen_by_user = True
        self.assertEqual(plan.picked_by, "hand")
        plan.check = "x"
        rechoose(plan, [1], target(female_body="cbbe"))       # an earlier pick comes back as kept
        self.assertEqual((plan.selected, plan.picked_by, plan.check), ([1], "kept", ""))
        self.assertTrue(plan.chosen_by_user)

    def test_saved_choices_remember_who_picked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "list.txt.choices.json"
            a, b = self.plan("hand"), self.plan("setup", (2,))
            b.entry = ListEntry("skyrimspecialedition", 2)
            save_choices(path, [a, b])
            self.assertEqual(load_choice_owners(path), {"skyrimspecialedition/1": "hand",
                                                        "skyrimspecialedition/2": "setup"})
            self.assertEqual(load_choices(path)["skyrimspecialedition/1"], [1])
            # a choices file from 1.17 has no owner: those picks are "kept"
            path.write_text(json.dumps({"version": 1, "mods": {"skyrimspecialedition/1": {"files": [1]}}}))
            self.assertEqual(load_choice_owners(path), {"skyrimspecialedition/1": "kept"})

    def test_old_sessions_load(self):                                 # Review Focus 4
        raw = {"file_id": 1, "name": "Armor UNP", "file_name": "a.7z", "category_id": 1}
        plan = ModPlan(ListEntry("skyrimspecialedition", 1), options=[FileOption.from_api(raw)], selected=[1],
                       picked_by="hand")
        new = session._plan_to(plan)
        self.assertEqual(session._plan_from(new).picked_by, "hand")
        old = dict(new)
        del old["picked_by"], old["check"]
        old["chosen"] = True
        self.assertEqual(session._plan_from(old).picked_by, "kept")
        old["chosen"] = False
        self.assertEqual(session._plan_from(old).picked_by, "setup")

    def test_three_thousand_mods_are_quick(self):                    # Review Focus 5
        plans = [ModPlan(ListEntry("skyrimspecialedition", i),
                         options=[opt(i * 10, f"Armor {i} UNP", primary=True), opt(i * 10 + 1, f"Armor {i} CBBE"),
                                  opt(i * 10 + 2, "Russian", 3)], picked_by="setup") for i in range(1, 3001)]
        start = time.perf_counter()
        self.assertEqual(apply_setup(plans, target(female_body="cbbe"), keep_kept=True), (3000, 0))
        self.assertLess(time.perf_counter() - start, 3.0)
        self.assertEqual(plans[0].selected, [11])


class RequirementsTests(unittest.TestCase):
    def missing(self, name, **kw):
        from skyrimdl.engine import MissingRequirement
        from skyrimdl.nexus import Requirement
        url = "" if kw.get("dlc") else kw.pop("url", f"https://www.nexusmods.com/skyrimspecialedition/mods/{len(name)}")
        kw.setdefault("mod_id", None)
        return MissingRequirement(["Some Mod"], Requirement(name=name, url=url, **kw))

    def test_required_nexus_mods_are_added_by_themselves(self):
        from skyrimdl.engine import requirements_to_add
        needed = self.missing("Address Library", mod_id=32444)
        optional = self.missing("Lux patch", mod_id=1, notes="Optional compatibility patch")
        outside = self.missing("SKSE", external=True, url="https://skse.silverlock.org")
        dlc = self.missing("Dawnguard", dlc=True)
        auto, show = requirements_to_add([needed, optional, outside, dlc], add_required=True)
        self.assertEqual((auto, show), ([needed], [optional, outside, dlc]))
        self.assertEqual(requirements_to_add([needed, optional], add_required=False), ([], [needed, optional]))


if __name__ == "__main__":
    unittest.main()
