import json
import unittest
from pathlib import Path

from skyrimdl.setup import CHOICES, KINDS, Setup, neutral, recognise, wanted


class RecogniseTests(unittest.TestCase):
    def test_bodies(self):
        self.assertIn(("female_body", "3ba"), recognise("Armor Replacer - CBBE 3BA (3BBB)"))
        self.assertIn(("female_body", "cbbe"), recognise("CBBE SE textures 2K"))
        self.assertIn(("female_body", "bhunp"), recognise("BHUNP Bodyslide files"))
        self.assertIn(("female_body", "unp"), recognise("UNPB version"))
        self.assertIn(("male_body", "himbo"), recognise("HIMBO refit"))
        self.assertIn(("male_body", "sos"), recognise("SOS compatible meshes"))
        # from real Files tabs (tests/data/files_sample.json)
        self.assertIn(("female_body", "3ba"), recognise("FB - Witch Slayer 4k 3BA"))
        self.assertEqual({v for k, v in recognise("Shiny Leather 3BA-CBBE") if k == "female_body"}, {"3ba", "cbbe"})
        self.assertEqual({v for k, v in recognise("Shiny Leather BHUNP-UNP") if k == "female_body"}, {"bhunp", "unp"})
        self.assertIn(("female_body", "cbbe"), recognise("wilderness_witch_cbbe_bodyslide"))
        self.assertIn(("female_body", "vanilla"), recognise("Knight-Herald armor set 4K-2K res - Vanilla body"))
        self.assertIn(("bodyslide", "yes"), recognise("Ciri's Outfit CBBE-Bodyslide"))
        self.assertIn(("male_body", "himbo"), recognise("Fashions Of The Huntsmen- HIMBO bodyslide files"))

    def test_graphics_and_screen(self):
        self.assertIn(("post", "enb"), recognise("ENB Light patch"))
        self.assertIn(("post", "none"), recognise("Non-ENB version"))
        self.assertIn(("post", "none"), recognise("Optional Lux Resource pack (No ENB light)"))
        self.assertIn(("post", "cs"), recognise("Community Shaders version"))
        self.assertIn(("surface", "parallax"), recognise("2K Parallax"))
        self.assertIn(("surface", "complex"), recognise("Complex Material meshes"))
        self.assertIn(("surface", "pbr"), recognise("PBR textures"))
        self.assertIn(("surface", "pbr"), recognise("Gryphonknight Regalia - PBR 4k"))
        self.assertIn(("aspect", "21:9"), recognise("Ultrawide 21x9"))
        self.assertIn(("aspect", "21:9"), recognise("Less Intrusive HUD II SE Ultra Widescreen Fix"))
        self.assertIn(("aspect", "16:9"), recognise("16-9 version"))
        self.assertIn(("controls", "controller"), recognise("Gamepad layout"))
        self.assertIn(("quality", "performance"), recognise("Performance version"))
        self.assertIn(("quality", "performance"), recognise("Winged Hussar Armor and Weapons - Main File (Lite)"))
        self.assertIn(("physics", "smp"), recognise("HDT-SMP hair"))
        self.assertIn(("physics", "smp"), recognise("Male Body - Vanilla Body (hdtSMP)"))
        self.assertIn(("physics", "none"), recognise("Male Body - Vanilla Body (no hdtSMP)"))
        self.assertIn(("physics", "cbpc"), recognise("CBPC version"))
        self.assertIn(("nudity", "never"), recognise("Never Nude"))
        self.assertIn(("nudity", "never"), recognise("01a) HIMBO V5 - Core (Nevernude Body)"))
        self.assertIn(("nudity", "allowed"), recognise("01b) HIMBO V5 - Core (Nude Body with SOS or TNG)"))
        self.assertIn(("fps", "60"), recognise("Special Edition interface (60 FPS)"))

    def test_found_in_the_real_sample(self):
        self.assertEqual(recognise("Male Body - Vanilla Body (no hdtSMP)"),
                         frozenset({("male_body", "vanilla"), ("physics", "none")}))
        self.assertEqual(recognise("Less Intrusive HUD II SE Ultra Widescreen Fix"), frozenset({("aspect", "21:9")}))
        self.assertIn(("quality", "quality"), recognise("01 - Skysight Skins ULTRA - FOMOD Installer"))
        self.assertEqual(recognise("AIM FIX 2.2 (full - not lite) Source Code"), frozenset())

    def test_a_no_wins_over_the_bare_word(self):
        self.assertNotIn(("post", "enb"), recognise("Non-ENB version"))
        self.assertNotIn(("physics", "smp"), recognise("Body (no hdtSMP)"))
        self.assertNotIn(("surface", "parallax"), recognise("No Parallax version"))
        self.assertIn(("surface", "plain"), recognise("No Parallax version"))

    def test_ordinary_words_are_not_recognised(self):          # Review Focus 2
        for text in ("Sounds of Skyrim - Civilization", "SoS - The Wilds", "Elite Guard Armor",
                     "Unpacked BSA", "CSI Whiterun", "Scs Patch", "Benben's Hair", "Simply Bigger Trees",
                     "Quality World Map", "A Quality World Map - Vivid with Stone Roads", "Controller for Followers"):
            self.assertEqual(recognise(text), frozenset(), text)

    def test_two_values_in_one_name(self):
        got = recognise("CBBE and UNP textures")
        self.assertTrue({("female_body", "cbbe"), ("female_body", "unp")} <= got)

    def test_real_names_dont_crash_and_many_say_something(self):
        sample = json.loads((Path(__file__).parent / "data" / "files_sample.json").read_text(encoding="utf-8"))
        names = [f["name"] for m in sample for f in m["files"]]
        self.assertGreaterEqual(len(names), 120)
        said = sum(1 for n in names if recognise(n))
        self.assertGreater(said, 150)

    def test_every_kind_has_written_forms(self):
        for kind, values in KINDS.items():
            for value, forms in values.items():
                self.assertTrue(forms, f"{kind}/{value}")


class SetupTests(unittest.TestCase):
    def test_round_trip_and_unknown_values(self):                # Review Focus 4
        s = Setup(female_body="3ba", texture="2K")
        self.assertEqual(Setup.from_dict(s.to_dict()), s)
        loaded = Setup.from_dict({"female_body": "from-the-future", "new_question": "x", "texture": "4K"})
        self.assertEqual((loaded.female_body, loaded.texture), ("", "4K"))
        self.assertEqual(Setup.from_dict(None), Setup())

    def test_every_question_has_no_preference(self):
        for name, choices in CHOICES.items():
            self.assertEqual(choices[0], ("", "No preference"), name)
            self.assertTrue(hasattr(Setup(), name), name)

    def test_wanted(self):
        w = wanted(Setup(female_body="3ba", physics="both", parallax="yes", pbr="no"))
        self.assertEqual(w["female_body"], ("3ba", "cbbe"))          # in order of preference
        self.assertEqual(set(w["physics"]), {"cbpc", "smp"})
        self.assertIn("parallax", w["surface"])
        self.assertNotIn("pbr", w["surface"])
        self.assertNotIn("male_body", w)                         # not answered
        self.assertEqual(wanted(Setup(parallax="no", complex_material="no", pbr="no"))["surface"],
                         ("plain", "no_pbr"))
        self.assertEqual(wanted(Setup(parallax="no"))["surface"], ("plain",))
        self.assertEqual(neutral(Setup(parallax="no"))["surface"], frozenset({"complex", "pbr", "no_pbr"}))
        self.assertEqual(neutral(Setup(female_body="cbbe")), {})


if __name__ == "__main__":
    unittest.main()
