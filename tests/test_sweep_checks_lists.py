"""Check list, Discover and the crash log: false alarms, wrong mods and wrong counts."""

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as N

from skyrimdl import crashlog, discover, listcheck
from tests.test_listcheck import d, f, opt, plan
from tests.test_setupcheck import Setup, plugin

PAGE = "https://www.nexusmods.com/skyrimspecialedition/mods/17230"


class RetiredTests(unittest.TestCase):
    def why(self, text, summary=""):
        found = listcheck.retired([plan(1, "A", [], [], raw={"description": text, "summary": summary,
                                                            "updated_timestamp": time.time()})])
        return found[0].why if found else None

    def test_what_isnt_about_the_mod_being_gone(self):
        for text in ("This mod is part of my Immersive series.", "All textures are included in the BSA.",
                     "A fork integrated with SkyUI MCM.", "Use the left hand for blocking instead of parrying.",
                     "Patches have been included in the installer.", "Everything has been merged into one plugin.",
                     "An abandoned house near Whiterun.", "The merchant moved to Solitude.", "Comes with patches included with the main file."):
            self.assertIsNone(self.why(text), text)

    def test_what_is(self):
        for text in ("This mod has been merged into Engine Fixes.", "Merged into Engine Fixes.", "It is now part of Engine Fixes.",
                     "This is now included in USSEP.", "This mod was integrated into SkyUI.", "No longer supported.", "OBSOLETE",
                     "Superseded by version 2.", f"Use [url={PAGE}]SSE Engine Fixes[/url] instead.", f"Please use {PAGE} instead",
                     f"Moved to [url={PAGE}]a new page[/url]", "This page has moved to another one.", "This mod is abandoned.",
                     "New version here: x"):
            self.assertIsNotNone(self.why(text), text)
        self.assertIsNotNone(self.why("", "Has been replaced by something better"))


class CountTests(unittest.TestCase):
    def count(self, tree, name="Main", desc=""):
        c = listcheck.count_plugins([plan(1, "A", [opt(1, name, preview="a", desc=desc)], [1])], fetch=lambda url: tree)
        return c.full, c.light, c.optional

    def test_a_file_that_says_it_isnt_light(self):
        tree = {"children": [f("A.esp")]}
        self.assertEqual(self.count(tree, desc="This is NOT ESL flagged"), (1, 0, 0))
        self.assertEqual(self.count(tree, "Non-ESL version", "for those who can't use the ESL version"), (1, 0, 0))
        self.assertEqual(self.count(tree, desc="ESL flagged"), (0, 1, 0))
        self.assertEqual(self.count(tree, "ESL version", "Only if you don't use the non-ESL version"), (0, 1, 0))

    def test_the_same_plugin_in_two_folders(self):
        self.assertEqual(self.count({"children": [d("00 Core", f("A.esp")), d("01 Other", f("a.esp"))]}), (1, 0, 0))
        self.assertEqual(self.count({"children": [d("fomod"), d("1K", f("A.esp")), d("2K", f("A.esp")), d("B", f("B.esp"))]}), (0, 0, 2))


class SpaceTests(unittest.TestCase):
    def setUp(self):
        self.files = [opt(1, "Here", size=100), opt(2, "Done", size=1000), opt(3, "New", size=10000)]
        self.tmp = Path(tempfile.mkdtemp())

    def test_what_is_downloaded_still_has_to_be_installed(self):
        space, = listcheck.space_needed([plan(1, "A", self.files, [1, 2, 3])], self.tmp, self.tmp / "mods",
                                        already=lambda o: o.file_id in (1, 2), installed=lambda o: o.file_id == 2)
        self.assertEqual(space.need, 10000 + int(10100 * listcheck.INSTALL_FACTOR))


class Nexus:
    """Two pages of mods that need yours; the second can fail."""

    def __init__(self, nodes, total, second=None):
        self.nodes, self.total, self.second = nodes, total, second

    def _graphql(self, query, variables, field, raise_errors=False):
        if field == "mod":
            if variables["offset"]:
                return self.second
            return {"modRequirements": {"modsRequiringThisMod": {"totalCount": self.total, "nodes": self.nodes}}}
        need = [{"modId": "1", "modName": "A"}, {"modId": "2", "modName": "B"}]
        ids = [one["modId"][0]["value"] for one in variables["f"]]
        return {"nodes": [{"modId": i, "name": f"Patch {i}", "modRequirements": {"nexusRequirements": {"nodes": need}}} for i in ids]}


class DiscoverTests(unittest.TestCase):
    def setUp(self):
        self.plans = [plan(1, "A", [], []), plan(2, "B", [], [])]
        self.cache = {}
        self.cached = N(get=lambda key, max_age=None: self.cache.get(key), put=self.cache.__setitem__)

    def test_a_mod_for_another_game_isnt_one_for_yours(self):
        nodes = [{"modId": 777, "modName": "Enderal patch", "gameId": 3685}, {"modId": 778, "modName": "Patch", "gameId": 1704}]
        found = discover.suggest(Nexus(nodes, 2), self.plans, self.cached)
        self.assertEqual([m.mod_id for m in found], [778])

    def test_half_an_answer_isnt_kept(self):
        nodes = [{"modId": 778, "modName": "Patch", "gameId": 1704}]
        whole = {"modRequirements": {"modsRequiringThisMod": {"totalCount": 100, "nodes": []}}}
        for second, kept in ((None, False), (whole, True)):     # (hidden mods count in the total, and aren't shown)
            self.cache.clear()
            self.assertEqual(len(discover.requiring(Nexus(nodes, 100, second), "skyrimspecialedition", 1, self.cached)), 1)
            self.assertEqual(bool(self.cache), kept)


class CrashTests(unittest.TestCase):
    LOG = ("Skyrim SSE v1.6.1170\nCrashLoggerSSE v1\nPROBABLE CALL STACK:\n\t[0] 0x7FF1 Culprit.dll+123\n\t[1] 0x7FF1 Hook.dll+12\n"
           "\t[2] 0x7FF1 Hook.dll+13\nREGISTERS:\n\tRAX 0x1 (void* -> Hook.dll+1)\n\tFile: \"ccBGSSSE001-Fish.esm\"\n"
           "\tFile: \"ccqdrsse001-survivalmode.esl\"\n\tFile: \"CCOR - Patch.esp\"\nMODULES:\n")

    def test_the_top_of_the_call_stack_comes_first(self):
        self.assertEqual([n.name for n in crashlog.parse(self.LOG).named], ["Culprit.dll", "Hook.dll", "CCOR - Patch.esp"])

    def test_the_mod_whose_file_the_game_has(self):
        s = Setup()
        s.mod("A Old", {"X.esp": [], "Only.esp": []}, on=False)
        s.mod("B Loses", {"X.esp": [], "Y.esp": []})
        s.mod("C Wins", {"X.esp": [], "Made.esp": []})
        s.mod("D Off", {"X.esp": []}, on=False)
        for mod in ("A Old", "C Wins", "D Off"):
            (s.mods / mod / "skse" / "Plugins").mkdir(parents=True)
            (s.mods / mod / "skse" / "Plugins" / "X.dll").write_text("")
        plugin(s.inst / "overwrite" / "Made.esp")
        s.check()
        self.assertEqual(crashlog.index_mo2(s.mods, s.inst),
                         {"x.esp": "C Wins", "y.esp": "B Loses", "x.dll": "C Wins", "only.esp": "A Old", "made.esp": "Overwrite"})


if __name__ == "__main__":
    unittest.main()
