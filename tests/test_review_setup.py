"""Cases found by the review of 1.18.0 (My setup): each one picked a wrong file, or none,
without saying so."""
import json
import tempfile
import time
import unittest
from pathlib import Path

from skyrimdl import detect
from skyrimdl.config import forget_kept_picks, remembered_picks
from skyrimdl.decide import Opt, decide_one
from skyrimdl.engine import MissingRequirement, ModPlan, apply_setup, requirements_to_add
from skyrimdl.gameversion import GameTarget, parse_version
from skyrimdl.links import ListEntry, parse_line
from skyrimdl.nexus import Requirement
from skyrimdl.selection import FileOption, _alike, choose
from skyrimdl.setup import Setup, recognise


def opt(fid, name, cat=1, primary=False, up=0):
    return FileOption(fid, name, name + ".7z", "1.0", cat, 6000, is_primary=primary, uploaded=up)


def target(**answers):
    return GameTarget(setup=Setup(**answers))


def pick(files, line="1", **answers):
    return choose(parse_line(line)[0], files, target=target(**answers))


class OptionalFileTests(unittest.TestCase):
    def test_esl_bsa_or_a_size_in_the_name_doesnt_switch_an_optional_file_on(self):      # C2
        files = [opt(1, "Main", primary=True), opt(2, "ELFX patch (ESL)", 3), opt(3, "Lux patch (ESL)", 3),
                 opt(4, "Some other addon BSA", 3)]
        self.assertEqual(pick(files).selected, [1])
        files = [opt(1, "Rocks 2K", primary=True), opt(2, "Mossy rocks addon 2K", 3)]
        self.assertEqual(pick(files, texture="2K").selected, [1])

    def test_an_unanswered_graphics_question_matches_nothing(self):                       # I7
        files = [opt(1, "Rocks", primary=True), opt(2, "Rocks - PBR"), opt(3, "Rocks - Parallax")]
        c = pick(files, parallax="no")
        self.assertEqual(c.selected, [1])
        self.assertNotIn("your graphics", c.reason)
        files = [opt(1, "Main", primary=True), opt(2, "Parallax meshes", 3)]
        self.assertEqual(pick(files, pbr="no").selected, [1])
        self.assertEqual(pick(files, parallax="yes").selected, [1, 2])


class MainFileTests(unittest.TestCase):
    def test_a_main_file_is_never_dropped_for_a_word_in_its_name(self):                  # C3
        for name in ("Legacy of the Dragonborn SSE", "DynDOLOD Resources SE 3.00 Alpha-53", "Shader Fix (BETA)",
                     "Experimental Lighting", "User Manual Framework"):
            files = [opt(1, name, primary=True), opt(2, "Some patch", 3)]
            self.assertEqual(pick(files).selected, [1], name)
        files = [opt(1, "Japanese Kimono CBBE", primary=True), opt(2, "Japanese Kimono UNP"), opt(3, "Extra obi", 3)]
        self.assertEqual(pick(files, female_body="cbbe").selected, [1])

    def test_the_authors_main_being_a_beta_is_said(self):                                # C3
        files = [opt(1, "FISSES (Special Edition)"), opt(2, "FISSES (Anniversary Edition) BETA", primary=True)]
        c = pick(files)
        self.assertEqual(len(c.selected), 1)
        self.assertTrue(c.check)

    def test_body_comes_before_texture_size(self):                                       # I4
        files = [opt(1, "Armor 4k 3BA", primary=True), opt(2, "Armor 2k 3BA"), opt(3, "Armor 2k CBBE"),
                 opt(4, "Armor 4k CBBE")]
        c = pick(files, female_body="3ba", texture="2K")
        self.assertEqual((c.selected, c.check), ([2], ""))

    def test_bodyslide_files_come_with_the_main_file_not_instead_of_it(self):            # I5
        files = [opt(1, "Iron Armors and Weapons Retexture SE", primary=True), opt(2, "Iron Bodyslide Patches")]
        self.assertEqual(pick(files, bodyslide="yes").selected, [1, 2])
        self.assertEqual(pick(files, bodyslide="no").selected, [1])
        both = [opt(1, "Outfit CBBE BodySlide", primary=True), opt(2, "Outfit BHUNP BodySlide")]
        self.assertEqual(pick(both, female_body="bhunp", bodyslide="yes").selected, [2])

    def test_parts_of_another_variant_are_not_taken(self):                               # I6
        files = [opt(1, "CBBE Part 1", primary=True), opt(2, "CBBE Part 2"), opt(3, "UNP Part 1"), opt(4, "UNP Part 2")]
        self.assertEqual(pick(files, female_body="cbbe").selected, [1, 2])
        unsure = pick(files)
        self.assertTrue(unsure.check)
        self.assertNotEqual(unsure.selected, [1, 2, 3, 4])

    def test_parts_are_the_mod_and_other_main_files_go_with_them(self):                  # real: Skyrim 202X
        files = [opt(1, "Parallax Meshes - Whiterun"), opt(2, "-Skyrim 202X 10.5.2 - Architecture PART 1"),
                 opt(3, "-Skyrim 202X 10.5.2 - Landscape PART 2"), opt(4, "-Skyrim 202X 10.5.2 - Other PART 3"),
                 opt(5, "Terrain Parallax 1.5 - 4K2K", up=5)]
        c = pick(files)
        self.assertEqual(sorted(c.selected), [2, 3, 4])
        self.assertIn("also a main file, not taken", c.check)
        self.assertEqual(sorted(pick(files, parallax="yes").selected), [1, 2, 3, 4, 5])
        self.assertEqual(pick(files, parallax="no").check, "")

    def test_an_update_that_is_a_patch_for_another_mod_is_not_taken(self):               # real: Lux Orbis
        files = [opt(1, "Lux Orbis - Patch Hub", primary=True, up=100),
                 opt(2, "Lux Orbis - Blue Palace Terrace Renewed Patch", 2, up=200),
                 opt(3, "Updated Solitude Mesh for LOTD Users", 2, up=200), opt(4, "Hotfix 1.1", 2, up=200),
                 opt(5, "Patch 1.2", 2, up=300), opt(6, "Update", 2, up=400)]
        self.assertEqual(sorted(pick(files).selected), [1, 4, 5, 6])

    def test_the_one_left_that_says_nothing_is_to_check(self):                           # ruling reversed
        d = decide_one([Opt(0, "Outfit - UNP", True), Opt(1, "Outfit")], Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([1], False))
        d = decide_one([Opt(0, "Outfit", True), Opt(1, "Outfit - UNP")], Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([0], True))         # the author's default: fine


class UpdateAndLanguageTests(unittest.TestCase):
    def test_updates_for_another_variant_are_left(self):                                 # I3
        files = [opt(1, "Armor CBBE", primary=True, up=100), opt(2, "Armor UNP", up=100),
                 opt(3, "UNP hotfix", 2, up=200), opt(4, "CBBE hotfix", 2, up=200)]
        self.assertEqual(pick(files, female_body="cbbe").selected, [1, 4])
        files = [opt(1, "Armor - Vanilla body", primary=True, up=100), opt(2, "Hotfix for 3BA version", 2, up=200)]
        self.assertEqual(pick(files, female_body="vanilla").selected, [1])
        files = [opt(1, "Main", primary=True, up=100), opt(2, "Bodyslide for HIMBO V5", 2, up=200),
                 opt(3, "Hotfix", 2, up=200)]
        self.assertEqual(pick(files).selected, [1, 3])
        self.assertEqual(pick(files, male_body="himbo", bodyslide="yes").selected, [1, 2, 3])

    def test_your_language_replaces_the_main_file_it_translates(self):                   # I10
        files = [opt(1, "Mod English", primary=True), opt(2, "Mod German"), opt(3, "Mod Russian")]
        c = pick(files, language="german")
        self.assertEqual(c.selected, [2])
        self.assertIn("your language", c.reason)
        self.assertEqual(pick(files, language="english").selected, [1])

    def test_several_translations_to_choose_from_are_not_all_ticked(self):               # I10
        files = [opt(1, "Font pack", primary=True)] + [opt(i, f"Font {n} GERMAN", 3) for i, n in
                                                       ((2, "Arial"), (3, "Futura"), (4, "Gothic"))]
        c = pick(files, language="german")
        self.assertEqual(c.selected, [1])
        self.assertIn("your language", c.check)
        one = [opt(1, "Main", primary=True), opt(2, "German translation", 3)]
        self.assertIn("your language", pick(one, language="german").reason)

    def test_detected_language_never_replaces_an_answer(self):                           # I10
        self.assertEqual(detect.fill(Setup(language="english"), {"language": "german"}).language, "english")
        first = detect.fill(Setup(), {"language": "german"}, first=True)
        self.assertEqual((first.language, first.detected), ("german", ["language"]))


class ListRuleTests(unittest.TestCase):
    FILES = [opt(1, "Thing for 1.6.640", primary=True), opt(2, "Thing for 1.6.1170")]

    def automatic(self, line):
        t = GameTarget(parse_version("1.6.1170"), setup=Setup(when_unsure="default"))
        return choose(parse_line(line)[0], list(self.FILES), target=t)

    def test_automatic_never_waits_on_a_list_rule_and_lists_it(self):                    # I2
        for line in ("1 | file=99", "1 | file=1", "1 | match=NoSuch", "1 | ask"):
            c = self.automatic(line)
            self.assertFalse(c.needs_choice, line)
            self.assertTrue(c.check, line)

    def test_assisted_still_asks(self):
        t = GameTarget(parse_version("1.6.1170"), setup=Setup(when_unsure="ask"))
        self.assertTrue(choose(parse_line("1 | file=99")[0], list(self.FILES), target=t).needs_choice)


class RecogniseTests(unittest.TestCase):
    def test_words_that_are_not_variants(self):                                          # I8
        for text in ("Static Mesh Improvement Mod", "Banners - Static", "Static Lights",
                     "SkyUI Fix - Widescreen", "Complete Widescreen Fix for Vanilla and SkyUI 5.2"):
            self.assertEqual(recognise(text), frozenset(), text)
        self.assertNotIn(("male_body", "sos"), recognise("Armor - SAM Light refit"))
        self.assertNotIn(("male_body", "sos"), recognise("TNG patch"))
        self.assertIn(("aspect", "21:9"), recognise("Less Intrusive HUD II SE Ultra Widescreen Fix"))

    def test_a_no_cancels_the_word_it_is_about(self):                                    # I8
        self.assertEqual(recognise("Rocks - Non PBR"), frozenset({("surface", "no_pbr")}))
        self.assertEqual(recognise("Meshes (No PBR)"), frozenset({("surface", "no_pbr")}))
        self.assertEqual({v for k, v in recognise("Patch - No ENB Light") if k == "post"}, {"none"})
        self.assertEqual({v for k, v in recognise("Patch without ENB Light") if k == "post"}, {"none"})

    def test_unp_in_any_letter_case(self):                                               # I8
        self.assertIn(("female_body", "unp"), recognise("armor unp"))
        self.assertIn(("female_body", "unp"), recognise("Unp Version"))
        self.assertEqual(recognise("Unpacked BSA"), frozenset())


class SavedDataTests(unittest.TestCase):
    def test_answers_of_the_wrong_type_are_dropped(self):                                # I9
        got = Setup.from_dict({"female_body": ["cbbe"], "texture": {"a": 1}, "tick_patches": "yes", "detected": "x",
                               "when_unsure": 7})
        self.assertEqual(got, Setup())

    def test_decide_again_is_not_undone_by_the_next_lookup(self):                        # C1
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "list.choices.json"
            path.write_text(json.dumps({"version": 1, "mods": {
                "skyrimspecialedition/1": {"files": [1]},                      # saved by 1.17: no owner
                "skyrimspecialedition/2": {"files": [5], "by": "kept"},
                "skyrimspecialedition/3": {"files": [7], "by": "hand"}}}))
            self.assertEqual(len(remembered_picks(path, True)[0]), 3)
            forget_kept_picks(path)
            remembered, hand = remembered_picks(path, True)
            self.assertEqual((sorted(remembered), hand), (["skyrimspecialedition/3"], {"skyrimspecialedition/3"}))
            self.assertEqual(len(remembered_picks(path, False)[0]), 3)         # Manual still remembers them
        forget_kept_picks(None)
        forget_kept_picks(Path(tmp) / "gone.json")


class RequirementTests(unittest.TestCase):
    def need(self, name, notes="", mod_id=5):
        return MissingRequirement(["Some Armor"], Requirement(
            mod_id=mod_id, name=name, url=f"https://www.nexusmods.com/skyrimspecialedition/mods/{mod_id}", notes=notes))

    def test_one_of_several_or_for_another_variant_is_not_added_by_itself(self):         # I11
        setup = Setup(female_body="cbbe", post="cs")
        plain = self.need("Address Library")
        mine = self.need("Caliente's Beautiful Bodies Enhancer -CBBE-", "For the CBBE version")
        others = [self.need("BHUNP", "For BHUNP version"), self.need("XP32", "Choose one"),
                  self.need("CBBE 3BA", "or CBBE 3BA"), self.need("ENB Helper", "If using ENB"),
                  self.need("Baka High Poly UNP body")]
        auto, show = requirements_to_add([plain, mine] + others, True, setup)
        self.assertEqual([m.requirement.name for m in auto], ["Address Library", mine.requirement.name])
        self.assertEqual(show, others)

    def test_ordinary_notes_dont_hold_a_required_mod_back(self):
        needs = [self.need("SKSE64", "2.0.17 or newer"), self.need("SkyUI", "Version 5.2 or higher for the MCM"),
                 self.need("PapyrusUtil", "Required for the latest version"), self.need("USSEP", "Hard requirement")]
        self.assertEqual(requirements_to_add(needs, True, Setup(female_body="cbbe"))[0], needs)
        self.assertEqual(requirements_to_add(needs, True, None)[0], needs)
        self.assertEqual(requirements_to_add(needs, False, Setup())[0], [])


class CreationClubTests(unittest.TestCase):
    FILES = [opt(1, "Main", primary=True), opt(2, "Creation Club patch", 3), opt(3, "CC Fishing patch", 3)]

    def test_creation_club_patches_follow_the_answer(self):
        self.assertEqual(pick(self.FILES, cc_content="all").selected, [1, 2, 3])
        self.assertEqual(pick(self.FILES, cc_content="none").selected, [1])
        self.assertEqual(pick(self.FILES).selected, [1])
        mains = [opt(1, "Mod", primary=True), opt(2, "Mod - Creation Club version")]
        self.assertEqual(pick(mains, cc_content="none").selected, [1])
        self.assertEqual(pick(mains, cc_content="all").selected, [2])
        self.assertEqual(recognise("Accurate cc armor"), frozenset())
        self.assertNotIn(("cc", "yes"), recognise("CC's HQ Mines 2K"))


class SpeedTests(unittest.TestCase):
    def test_three_thousand_real_mods_are_decided_quickly(self):                         # I12
        sample = json.loads((Path(__file__).parent / "data" / "files_sample.json").read_text(encoding="utf-8"))
        cat = {"MAIN": 1, "UPDATE": 2, "OPTIONAL": 3, "MISCELLANEOUS": 5}
        plans, n = [], 0
        for copy in range(20):
            for mod in sample:
                n += 1
                files = [FileOption(n * 100 + i, f["name"], f["name"] + ".7z", "1", cat.get(f["category"].upper(), 5),
                                    1000, is_primary=bool(f.get("primary")), uploaded=i)
                         for i, f in enumerate(mod["files"])]
                plans.append(ModPlan(ListEntry("skyrimspecialedition", n), options=files, picked_by="setup"))
        self.assertGreaterEqual(len(plans), 3000)
        t = target(female_body="3ba", texture="2K", post="enb")
        start = time.perf_counter()
        apply_setup(plans, t, keep_kept=True)
        self.assertLess(time.perf_counter() - start, 3.0)

    def test_a_main_file_is_always_taken_or_the_mod_is_to_check(self):                   # reviewer's invariant
        sample = json.loads((Path(__file__).parent / "data" / "files_sample.json").read_text(encoding="utf-8"))
        cat = {"MAIN": 1, "UPDATE": 2, "OPTIONAL": 3, "MISCELLANEOUS": 5}
        for answers in ({}, {"female_body": "3ba", "texture": "2K", "post": "enb", "bodyslide": "yes"},
                        {"female_body": "unp", "male_body": "himbo", "parallax": "no", "language": "german"}):
            for mod in sample:
                files = [FileOption(i + 1, f["name"], f["name"] + ".7z", "1", cat.get(f["category"].upper(), 5), 1000,
                                    is_primary=bool(f.get("primary")), uploaded=i) for i, f in enumerate(mod["files"])]
                if not any(f.category == 1 for f in files):
                    continue
                c = pick(files, **answers)
                # (The ESL or BSA form of a main file, kept under Optional files, counts as it.)
                forms = set().union(*(_alike(f, files) for f in files if f.category == 1))
                self.assertTrue(forms & set(c.selected) or c.check, (mod["mod"], answers, c.selected))


if __name__ == "__main__":
    unittest.main()
