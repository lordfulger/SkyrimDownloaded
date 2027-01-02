"""Which files of a mod's Files tab My setup takes, and which picks it marks to check."""
import unittest

from skyrimdl.gameversion import GameTarget
from skyrimdl.links import parse_line
from skyrimdl.selection import (MAIN, MISC, OLD, OPTIONAL, UPDATE, FileOption, choose, says_light, siblings,
                                variant_score)
from skyrimdl.setup import Setup

GAME = (1, 6, 1170)


def opt(file_id, name, category=MAIN, description="", kb=6000, primary=False):
    return FileOption(file_id, name, f"{name.replace(' ', '_')}-999-1-0-{1700000000 + file_id}.7z", "1.0", category, None,
                      kb, is_primary=primary, uploaded=file_id, description=description)


class Picks(unittest.TestCase):
    def pick(self, *files, game=GAME, **setup):
        files[0].is_primary = not any(f.is_primary for f in files)
        return choose(parse_line("999")[0], list(files), target=GameTarget(game, setup=Setup(**setup)))

    def check(self, selected, to_check, *files, **setup):
        c = self.pick(*files, **setup)
        self.assertEqual((sorted(c.selected), bool(c.check)), (selected, to_check), c)
        return c


class MainFileTests(Picks):
    def test_just_the_plugin_as_esl_never_replaces_the_mod(self):
        for description in ("", "Requires the main file."):
            self.check([1], False, opt(1, "Foo", kb=900_000), opt(2, "Foo ESL", OPTIONAL, description, kb=20))
        self.check([1], False, opt(1, "Foo"), opt(2, "Foo ESL", OPTIONAL, "Requires the main file."))
        self.check([1], True, opt(1, "Foo", kb=900_000), opt(2, "Foo ESL", kb=20))      # a second main file
        self.check([1], True, opt(2, "Foo ESL", kb=20), opt(1, "Foo", kb=900_000))      # the author's first one, even
        self.check([2], False, opt(1, "Foo"), opt(2, "Foo ESL", OPTIONAL))              # the whole mod as ESL
        c = choose(parse_line("999 | primary")[0], [opt(1, "Foo", kb=900_000, primary=True), opt(2, "Foo ESL", OPTIONAL, kb=20)],
                   target=GameTarget(GAME))
        self.assertEqual(c.selected, [1])                                               # Manual too

    def test_a_size_or_form_doesnt_settle_which_of_two_things(self):
        self.check([1], True, opt(1, "Main File"), opt(2, "Alternate Perk Tree - ESL"))
        self.check([1], True, opt(1, "Book Covers Original - Loose"), opt(2, "Book Covers Desaturated - BSA"))
        self.check([1], True, opt(1, "Noble Farmhouses 4K"), opt(2, "Noble Whiterun 2K"), texture="2K")
        c = self.check([2], True, opt(1, "Foo Vanilla 4K"), opt(2, "Foo Vanilla 2K"), opt(3, "Foo Mossy 2K"), opt(4, "Foo Mossy 4K"), texture="2K")
        self.assertIn("Foo Mossy", c.check)

    def test_a_word_on_most_files_is_no_other_thing(self):
        self.check([3], False, opt(1, "Trees Bark 1k"), opt(2, "Trees Bark 2k"), opt(3, "Skyland Trees Bark 4k"),
                   opt(4, "Skyland Trees Bark - Aspens Patch", OPTIONAL), opt(5, "Skyland Trees Bark - LOD", OPTIONAL), texture="4K")

    def test_not_esl_and_no_bsa(self):
        self.check([1], False, opt(1, "Foo"), opt(2, "Foo - Non-ESL"))
        self.check([2], False, opt(1, "Foo - Non-ESL"), opt(2, "Foo - ESL"))
        self.check([1], False, opt(1, "Foo - BSA"), opt(2, "Foo - Loose files (no BSA)"))
        self.check([2], False, opt(1, "Foo - BSA"), opt(2, "Foo - Loose files (no BSA)"), archive="loose")
        self.assertEqual(variant_score(opt(1, "Foo Non-ESL")), 0)
        self.assertFalse(says_light("Foo (no ESL)"))
        self.assertEqual(siblings(opt(1, "Foo"), [opt(2, "Foo - Non-ESL")])[0].file_id, 2)

    def test_an_optional_main_file_isnt_the_mod(self):
        files = lambda: [opt(1, "Lux Via (main)"), opt(2, "Optional Lux Pack (ENB light)"), opt(3, "Optional Lux Pack (No ENB light)")]  # noqa: E731
        for f in (files(), files()):
            f[0].uploaded = 9
        c = choose(parse_line("999")[0], files(), target=GameTarget(GAME, setup=Setup(post="enb")))
        self.assertEqual(c.selected, [1, 2])

    def test_a_name_that_can_be_read_either_way_is_marked(self):
        self.check([1], True, opt(1, "Foo AE content patch 1.5.97"))
        self.check([1], True, opt(1, "Foo SE/VR"))
        self.check([1], False, opt(1, "Foo SE/AE/VR"))


class OldBuildTests(Picks):
    def test_the_old_build_for_your_version(self):
        self.check([2], False, opt(1, "Foo 1.7.104"), opt(2, "Foo 1.6.1170", OLD))
        self.check([2], False, opt(1, "Foo v3.2 for Skyrim 1.7.104"), opt(2, "Foo v3.1 for Skyrim 1.6.1170", OLD))
        for name in ("Source code 1.6.1170", "Foo Source 1.6.1170", "Foo Armory 1.6.1170"):
            self.check([], True, opt(1, "Foo 1.7.104"), opt(2, name, OLD))


class UpdateTests(Picks):
    def test_one_size_of_an_update(self):
        sizes = lambda: [opt(1, "Foo 2K"), opt(2, "Foo 4K"), opt(3, "Foo 2K Hotfix", UPDATE), opt(4, "Foo 4K Hotfix", UPDATE)]  # noqa: E731
        self.check([1, 3], False, *sizes(), texture="2K")
        self.check([2, 4], False, *sizes(), texture="4K")
        self.check([1, 3], False, opt(1, "Foo"), opt(2, "Foo Stairs 4K", UPDATE), opt(3, "Foo Stairs 2K", UPDATE), texture="2K")

    def test_the_one_for_the_main_file_you_have(self):
        self.check([1, 3], True, opt(1, "Foo Green"), opt(2, "Foo Blue"), opt(3, "Foo Green Update", UPDATE), opt(4, "Foo Blue Update", UPDATE))
        self.check([2, 3], False, opt(1, "Foo"), opt(2, "Foo ESL"), opt(3, "Foo ESL Hotfix", UPDATE), opt(4, "Foo ESP Hotfix", UPDATE))
        self.check([1, 3], False, opt(1, "Foo"), opt(3, "Foo Hotfix", UPDATE), opt(4, "Foo Hotfix ESL", UPDATE))

    def test_different_updates_are_all_taken(self):
        self.check([1, 2, 3, 4], False, opt(1, "Foo"), opt(2, "Hotfix 1.1", UPDATE), opt(3, "Patch 1.2", UPDATE), opt(4, "Meshes update", UPDATE))

    def test_several_that_need_the_main_file_are_a_choice(self):
        need = "Requires the main file."
        c = self.check([1, 3], True, opt(1, "Foo"), opt(2, "Foo Red", description=need), opt(3, "Foo Blue", description=need))
        self.assertIn("Foo Red", c.check)
        self.check([1, 2], False, opt(1, "Foo"), opt(2, "Foo DLL", description=need))
        self.check([1, 2, 3], False, opt(1, "Foo"), opt(2, "Foo hotfix", description=need), opt(3, "Foo Red", description=need))


class ExtraTests(Picks):
    def test_the_bodyslide_files_for_your_body(self):
        body = dict(female_body="3ba", bodyslide="yes")
        self.check([1, 3], False, opt(1, "Armor 3BA"), opt(2, "Armor CBBE"), opt(3, "Armor 3BA BodySlide", MISC), opt(4, "Armor CBBE BodySlide", MISC), **body)
        self.check([1, 2, 3], False, opt(1, "Armor"), opt(2, "CBBE Bodyslide - Boots", OPTIONAL), opt(3, "CBBE Bodyslide - Gloves ESL", OPTIONAL), **body)


if __name__ == "__main__":
    unittest.main()
