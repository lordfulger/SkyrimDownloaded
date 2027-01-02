"""File names and descriptions that were read as "for another game version" while they are fine."""
import unittest

from skyrimdl.gameversion import GameTarget, fit

SE, AE640, AE, NEW, VR = (GameTarget(v) for v in ((1, 5, 97), (1, 6, 640), (1, 6, 1170), (1, 7, 104), (1, 4, 15)))


class NameTests(unittest.TestCase):
    def check(self, status, target, *names):
        for name in names:
            with self.subTest(name=name, game=target.version):
                self.assertEqual(fit(name, "", "", target).status, status)

    def test_vr_or_a_store_named_as_one_of_several(self):
        names = ("Quick Loot EE (SE/AE/VR)", "SSE-AE-VR NG", "Foo SE AE VR", "Foo - SE, AE and VR", "Foo (SE/AE/GOG)",
                 "Foo SE/AE Steam and GOG", "Foo - All versions (SE AE VR GOG)", "Foo SE/AE/VR 1.5.97-1.6.1170")
        self.check("ok", AE, *names, "Foo 1.5.97 1.6.1170 VR")
        self.check("ok", SE, *names)
        self.check("other", AE, "Foo VR", "Foo SE - VR version", "Foo SE/AE - VR version", "Foo SE AE (GOG)", "Main (GOG)")
        self.check("unknown", AE, "Foo SE/VR")
        self.check("ok", SE, "Foo SE/VR")

    def test_from_a_version_on(self):
        since = ("Foo 1.6.640 & up", "Foo 1.6.640 onwards", "Foo 1.6.640 upwards", "Foo (1.6.640 and beyond)", "Foo from 1.6.640",
                 "Foo >=1.6.640", "Foo 1.6.640 - latest", "Foo 1.6.640 to latest", "Foo 1.6.640+")
        self.check("ok", AE, *since, "Foo 1.5.97+", "Foo SE 1.5.97 and newer", "Foo (1.5.97 and up)")
        self.check("other", SE, *since)
        self.check("other", NEW, *since)
        self.check("ok", SE, "Foo 1.5.97+")

    def test_up_to_a_version(self):
        until = ("Foo before 1.6.1130", "Foo below 1.6.1130", "Foo <1.6.1130", "Foo (older than 1.6.1130)", "Foo prior to 1.6.1130",
                 "Foo under 1.6.1130", "Foo until 1.6.640", "Foo up to 1.6.640")
        self.check("other", AE, *until)
        self.check("ok", AE640, *until)

    def test_several_versions_written_short(self):
        self.check("ok", AE, "Foo 1.6.640/1170", "Foo AE (640, 1130, 1170)", "Foo AE 640/1170", "Foo AE 1.6.629-1170",
                   "Foo 1.6.640, 1170", "Foo 1.5.97...1.6.1170", "Foo SE 1.5.97 & AE", "Foo 1.5.97 and 1.6.x",
                   "Foo 1.5.97 - 1.6.x", "Foo 1.6.11xx")
        self.check("other", AE, "Foo SE 1.5.x", "Foo 1.7.x", "Foo 1.5.97 and AE 1.6.640", "Foo 1.5.97 v1.6")

    def test_which_of_the_two_is_marked_to_check(self):
        self.assertTrue(fit("Foo AE content patch 1.5.97", "", "", AE).unsure)
        self.assertFalse(fit("Foo SE 1.5.97 & AE", "", "", AE).unsure)

    def test_an_xbox_button_is_not_a_store(self):
        self.check("unknown", AE, "Xbox Buttons", "Dear Diary - Xbox One button icons")
        self.check("other", AE, "Foo Xbox Game Pass", "Foo - Xbox app version", "Main for Game Pass")

    def test_the_mods_own_version_is_not_the_games(self):
        self.check("unknown", AE, "Better Combat AI 1.5.16", "Foo v1.5.23", "Foo v1.5.50")
        self.check("other", AE, "Foo for Skyrim 1.5.39", "Foo 1.5.39 - 1.5.97", "Foo 1.5.97")
        self.check("ok", AE, "Foo AE 2048", "Foo AE 1170")
        self.check("other", AE, "Foo AE 353")


class DescriptionTests(unittest.TestCase):
    def check(self, status, target, *texts, name="Foo"):
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(fit(name, "", text, target).status, status)

    def test_what_names_your_version_too(self):
        self.check("ok", AE, "SKSE plugin for Skyrim SE 1.5.97 and AE (1.6.x)", "For Skyrim SE 1.5.97 and AE. Needs SKSE",
                   "Compiled for SSE 1.5.97 and 1.6.x (NG), SKSE", "Runtime 1.5.97 to latest. dll",
                   "Built for 1.7.104 and 1.6.x", "For 1.7.104 (also works on AE 1.6+)")
        self.check("ok", AE, "Compatible with AE 1.6.x and 1.7.x", name="Foo 1.7.104")

    def test_what_only_talks_about_a_version(self):
        self.check("unknown", AE, "Requires BEES for Skyrim SE 1.5.97. ESL-flagged. Requires SKSE.",
                   "Main file. Does not work with Anniversary Edition's Survival Mode.",
                   "Not compatible with Anniversary Edition content (Fishing, Saints and Seducers).",
                   "Not for AE content owners: no CC patches included.")

    def test_what_is_for_another_one_stays_so(self):
        self.check("other", AE, "Doesn't work with AE.", "Not compatible with the Anniversary Edition",
                   "Game version 1.5.97 (SE). SKSE", "SKSE 2.0.19 or 2.0.20 / SSE 1.5.97", "For 1.7.99+", "Only for 1.5.97")


if __name__ == "__main__":
    unittest.main()
