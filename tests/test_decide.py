import unittest

from skyrimdl.decide import Opt, decide_each, decide_one, label
from skyrimdl.setup import Setup


def opts(*texts, default=0):
    return [Opt(i, t, i == default) for i, t in enumerate(texts)]


class DecideOneTests(unittest.TestCase):
    def test_answer_picks_and_explains(self):
        d = decide_one(opts("Armor - UNP", "Armor - CBBE", "Armor - BHUNP"), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([1], True))
        self.assertIn("CBBE (your body)", d.reason)

    def test_3ba_prefers_3ba_then_cbbe(self):
        self.assertEqual(decide_one(opts("X CBBE", "X 3BA"), Setup(female_body="3ba")).picked, [1])
        d = decide_one(opts("X UNP", "X CBBE"), Setup(female_body="3ba"))
        self.assertEqual((d.picked, d.certain), ([1], True))

    def test_most_answers_wins(self):
        s = Setup(female_body="cbbe", parallax="yes")
        self.assertEqual(decide_one(opts("CBBE", "CBBE Parallax", "UNP Parallax"), s).picked, [1])

    def test_two_values_in_one_name_fit_either(self):            # Review Focus 1
        d = decide_one(opts("CBBE and UNP textures", "BHUNP textures"), Setup(female_body="unp"))
        self.assertEqual((d.picked, d.certain), ([0], True))

    def test_tie_takes_the_default_and_says_so(self):            # Review Focus 3
        d = decide_one(opts("Version A", "Version B", default=1), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([1], False))
        self.assertIn("author's default", d.reason)
        self.assertEqual(d.passed_over, ["Version A"])

    def test_everything_ruled_out_takes_the_default(self):       # Review Focus 3
        d = decide_one(opts("X UNP", "X BHUNP"), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([0], False))
        self.assertIn("none of them", d.reason)

    def test_no_preference_never_decides(self):
        d = decide_one(opts("X CBBE", "X UNP", default=1), Setup())
        self.assertEqual((d.picked, d.certain), ([1], False))

    def test_extra_pairs_count(self):
        o = [Opt(0, "Rocks", extra=frozenset({("texture", "1K")})),
             Opt(1, "Rocks", True, frozenset({("texture", "2K")}))]
        self.assertEqual(decide_one(o, Setup(texture="1K")).picked, [0])

    def test_one_option_is_certain(self):
        d = decide_one(opts("Only file"), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([0], True))
        self.assertEqual(decide_one([], Setup()).picked, [])

    def test_bare_vanilla_among_bodies_is_the_vanilla_body(self):
        texts = ("Shiny Leather 3BA-CBBE", "Shiny Leather BHUNP-UNP", "Shiny Leather Vanilla")
        self.assertEqual(decide_one(opts(*texts), Setup(female_body="vanilla")).picked, [2])
        self.assertEqual(decide_one(opts(*texts), Setup(female_body="cbbe")).picked, [0])

    def test_saying_nothing_fits_when_the_others_are_ruled_out(self):
        # "Outfit" says no body; the UNP one is out for a CBBE player: taken, but it isn't
        # what the author gives by default and matches nothing itself, so it is to check.
        d = decide_one(opts("Outfit - UNP", "Outfit", default=0), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([1], False))
        d = decide_one(opts("Outfit", "Outfit - UNP", default=0), Setup(female_body="cbbe"))
        self.assertEqual((d.picked, d.certain), ([0], True))

    def test_what_every_option_shares_decides_nothing(self):
        # Both are ENB; they differ in something we can't read: default, to check.
        d = decide_one(opts("Re-Engaged ENB for Obsidian", "Re-Engaged ENB for Cathedral", default=1), Setup(post="enb"))
        self.assertEqual((d.picked, d.certain), ([1], False))


class DecideEachTests(unittest.TestCase):
    def test_mods_in_list_answers_and_defaults(self):
        o = [Opt("a", "Patch for Lux", extra=frozenset({("mod_in_list", "yes")})),
             Opt("b", "Patch for ELFX", extra=frozenset({("mod_in_list", "no")})),
             Opt("c", "ENB Light meshes"), Opt("d", "Non-ENB meshes"), Opt("e", "Extra hats")]
        d = decide_each(o, Setup(post="enb"), default_on=lambda opt: False)
        self.assertEqual(d.picked, ["a", "c"])

    def test_default_on_is_used_for_the_rest(self):
        o = [Opt("a", "Extra hats", True), Opt("b", "Extra boots")]
        self.assertEqual(decide_each(o, Setup(), default_on=lambda opt: opt.default).picked, ["a"])

    def test_bodyslide_no_leaves_them_off(self):
        o = [Opt("a", "CBBE BodySlide files", True)]
        self.assertEqual(decide_each(o, Setup(bodyslide="no"), default_on=lambda opt: True).picked, [])


class LabelTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(label("female_body", "3ba"), "CBBE 3BA (your body)")
        self.assertEqual(label("texture", "2K"), "2K (your texture size)")
        self.assertEqual(label("post", "enb"), "ENB (your graphics)")


if __name__ == "__main__":
    unittest.main()
