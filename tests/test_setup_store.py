"""Saving, sharing and detecting My setup answers; the three methods (Task 4)."""
import json
import tempfile
import unittest
from pathlib import Path

from skyrimdl import detect, sharing
from skyrimdl.config import Settings
from skyrimdl.engine import ModPlan
from skyrimdl.links import ListEntry
from skyrimdl.nexus import ModInfo
from skyrimdl.setup import Setup


def plan(mod_id):
    return ModPlan(ListEntry("skyrimspecialedition", mod_id), ModInfo("skyrimspecialedition", mod_id, f"Mod {mod_id}"))


class StoreTests(unittest.TestCase):
    def test_old_settings_migrate(self):
        s = Settings(texture_size="2K", skip_extras=False)
        got = s.get_setup()
        self.assertEqual((got.texture, got.optional_files, got.old_files), ("2K", "", ""))
        self.assertEqual(Settings().get_setup().optional_files, "off")

    def test_round_trip_through_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Settings()
            s.set_setup(Setup(female_body="3ba", texture="4K"))
            s.method = "automatic"
            s.save(Path(tmp))
            loaded = Settings.load(Path(tmp))
            self.assertEqual((loaded.get_setup().female_body, loaded.get_setup().texture, loaded.texture_size),
                             ("3ba", "4K", "4K"))
            self.assertEqual(loaded.method, "automatic")

    def test_a_settings_file_from_before_methods(self):               # Review Focus 4
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "settings.json").write_text(json.dumps({"manager": "mo2", "auto_pick": False}))
            self.assertEqual(Settings.load(Path(tmp)).method, "manual")
            (Path(tmp) / "settings.json").write_text(json.dumps({"manager": "mo2", "auto_pick": True}))
            self.assertEqual(Settings.load(Path(tmp)).method, "assisted")
            (Path(tmp) / "settings.json").write_text(json.dumps({"setup": "nonsense", "method": "weird"}))
            loaded = Settings.load(Path(tmp))
            self.assertEqual((loaded.method, loaded.get_setup()), ("assisted", Setup()))

    def test_the_method_decides_how_files_are_picked(self):
        s = Settings(game_version="1.6.1170")
        s.method = "manual"
        t = s.game_target()
        self.assertIsNone(t.setup)
        self.assertFalse(t.smart)
        s.method = "assisted"
        self.assertEqual(s.game_target().setup.when_unsure, "ask")
        s.method = "automatic"
        self.assertEqual(s.game_target().setup.when_unsure, "default")

    def test_setup_picks_are_decided_again_not_remembered(self):
        from skyrimdl.config import remembered_picks, save_choices
        from skyrimdl.selection import FileOption
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "list.choices.json"
            plans = []
            for mod_id, by in ((1, "hand"), (2, "setup"), (3, "kept"), (4, "")):
                p = plan(mod_id)
                p.options = [FileOption(mod_id * 10, "Main", "m.7z", "1", 1, 10)]
                p.selected, p.picked_by = [mod_id * 10], by
                plans.append(p)
            save_choices(path, plans)
            remembered, hand = remembered_picks(path, with_setup=True)
            self.assertEqual(sorted(remembered), ["skyrimspecialedition/1", "skyrimspecialedition/3"])
            self.assertEqual(hand, {"skyrimspecialedition/1"})
            everything, _ = remembered_picks(path, with_setup=False)      # Manual: as before 1.18
            self.assertEqual(len(everything), 4)
        self.assertEqual(remembered_picks(None, True), ({}, set()))

    def test_shared_lists_carry_the_answers(self):
        setup = Setup(female_body="cbbe", post="enb", detected=["post"])
        text = sharing.export_text([], None, setup=setup)
        got = sharing.shared_setup(text)
        self.assertEqual((got.female_body, got.post), ("cbbe", ""))     # detected answers aren't shared
        self.assertIsNone(sharing.shared_setup("https://www.nexusmods.com/skyrimspecialedition/mods/1\n"))
        self.assertIsNone(sharing.shared_setup("#! setup: {broken\n"))


    def test_taking_a_shared_lists_answers(self):
        mine = Setup(female_body="unp", texture="4K", post="enb", detected=["post"])
        theirs = sharing.shared_setup(sharing.export_text([], None, setup=Setup(female_body="cbbe", parallax="yes")))
        merged = sharing.merge_setup(mine, theirs)
        self.assertEqual((merged.female_body, merged.parallax, merged.texture, merged.post, merged.detected),
                         ("cbbe", "yes", "4K", "enb", ["post"]))
        self.assertEqual(sharing.merge_setup(mine, theirs), sharing.merge_setup(merged, theirs))   # nothing new
        self.assertTrue(sharing.setup_differs(mine, theirs))
        self.assertFalse(sharing.setup_differs(merged, theirs))


class DetectTests(unittest.TestCase):
    def test_creation_club_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "Data"
            data.mkdir()
            self.assertEqual(detect.detect([], Path(tmp), None, "").get("cc_content"), "none")
            for name in ("ccBGSSSE001-Fish.esm", "ccQDRSSE001-SurvivalMode.esl", "ccBGSSSE037-Curios.esl",
                         "ccBGSSSE025-AdvDSGS.esm"):
                (data / name).write_text("")
            self.assertEqual(detect.detect([], Path(tmp), None, "")["cc_content"], "free")
            for i in range(70):
                (data / f"ccXXXSSE{i:03}-Thing.esl").write_text("")
            self.assertEqual(detect.detect([], Path(tmp), None, "")["cc_content"], "all")
        self.assertNotIn("cc_content", detect.detect([], None, None, ""))

    def test_mods_in_the_list(self):
        found = detect.detect([plan(30174), plan(21224), plan(57339), plan(46311), plan(201), plan(86492)],
                              None, None, "")
        self.assertEqual((found["female_body"], found["physics"], found["male_body"], found["bodyslide"],
                          found["post"]), ("3ba", "both", "himbo", "yes", "cs"))
        self.assertEqual(detect.detect([plan(198)], None, None, "")["female_body"], "cbbe")
        self.assertNotIn("female_body", detect.detect([plan(198), plan(31126)], None, None, ""))   # two bodies: ask

    def test_screen_and_language(self):
        self.assertEqual(detect.detect([], None, (3440, 1440), "")["aspect"], "21:9")
        self.assertEqual(detect.detect([], None, (1920, 1080), "")["aspect"], "16:9")
        self.assertEqual(detect.detect([], None, (1920, 1200), "")["aspect"], "16:10")
        self.assertEqual(detect.detect([], None, (5120, 1440), "")["aspect"], "32:9")
        self.assertEqual(detect.detect([], None, None, "de_DE")["language"], "german")
        self.assertEqual(detect.detect([], None, None, "English_United States")["language"], "english")

    def test_fill_only_fills_blanks(self):
        setup = detect.fill(Setup(female_body="unp"), {"female_body": "cbbe", "post": "enb", "bogus": "x"})
        self.assertEqual((setup.female_body, setup.post, setup.detected), ("unp", "enb", ["post"]))
        again = detect.fill(setup, {"post": "cs"})            # a detected answer follows the detection
        self.assertEqual(again.post, "cs")


if __name__ == "__main__":
    unittest.main()
