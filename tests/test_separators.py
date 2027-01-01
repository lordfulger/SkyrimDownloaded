"""Separators made by themselves, and every mod under the right one."""

import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

from skyrimdl import mo2addon, separators
from skyrimdl.engine import ModPlan, Runner, jobs_for
from skyrimdl.links import ListEntry
from skyrimdl.nexus import ModInfo
from skyrimdl.selection import FileOption

from tests import test_mo2addon as base
from tests.test_addon_replace import Mod, Organizer

GAME = "skyrimspecialedition"


def mod(mod_id, title, category, files=("Main",), section="", kind="MAIN"):
    options = [FileOption.from_api({
        "file_id": mod_id * 10 + i, "name": name, "version": "1", "category_id": 1, "category_name": kind,
        "size_in_bytes": 10, "file_name": f"{name}-{mod_id}-{i}.7z", "uploaded_timestamp": 1, "description": ""})
        for i, name in enumerate(files)]
    entry = ListEntry(GAME, mod_id)
    entry.section = section
    return ModPlan(entry, mod=ModInfo.from_api(GAME, {
        "mod_id": mod_id, "name": title, "available": True, "status": "published", "category_id": category}),
        options=options, selected=[o.file_id for o in options])


class GroupTests(unittest.TestCase):
    def group(self, *args, names=None, **more):
        plan = mod(*args, **more)
        return [separators.group_for(plan, o, names or {}) for o in plan.options]

    def test_by_what_the_mod_is(self):
        # (Nexus category ids as on the Skyrim SE site; the mods are real ones with those.)
        for title, category, words in (
                ("Mod Organizer 2", 39, "TOOLS"), ("Address Library for SKSE Plugins", 82, "TOOLS"),
                ("Unofficial Skyrim Special Edition Patch - USSEP", 95, "FIXES"), ("SkyUI", 42, "INTERFACE"),
                ("Chapter II - Jeremy Soule Inspired Music", 110, "AUDIO"), ("Embers XD", 29, "TEXTURES"),
                ("Folkvangr", 74, "LANDSCAPE"), ("Seagulls of Skyrim", 83, "CREATURES"),
                ("Aesthetic Elves", 26, "BODIES"), ("Practical Pirate Outfit", 54, "ARMOUR"),
                ("Immersive Weapons", 55, "WEAPONS"), ("Jump Behavior Overhaul", 51, "ANIMATION"),
                ("Experience", 73, "GAMEPLAY"), ("Mysticism", 75, "MAGIC"), ("JK's Skyrim", 53, "CITIES"),
                ("Beyond Reach", 89, "NEW LANDS"), ("Serana Re-Imagined SE", 96, "FOLLOWERS")):
            self.assertIn(words, self.group(1, title, category)[0], title)

    def test_patches_come_after_what_they_patch(self):
        self.assertEqual(self.group(1, "Sons of Skyrim - Patch Collection", 54), [separators.PATCHES])
        self.assertEqual(self.group(1, "Unofficial Carved Brink Patch", 84), [separators.PATCHES])
        body, patch = self.group(1, "QUI", 42, files=("QUI", "QUI - MoreHUD Patch"))
        self.assertIn("INTERFACE", body)
        self.assertEqual(patch, separators.PATCHES)
        self.assertEqual(separators.GROUPS[-1], separators.PATCHES)

    def test_but_a_fix_or_an_update_called_patch_stays_with_its_kind(self):
        self.assertIn("FIXES", self.group(1, "Unofficial Skyrim Special Edition Patch", 95)[0])
        self.assertIn("INTERFACE", self.group(1, "QUI", 42, files=("QUI patch 1.2",), kind="UPDATE")[0])

    def test_a_category_it_doesnt_know_goes_by_its_name_or_to_miscellaneous(self):
        self.assertIn("ARMOUR", self.group(1, "X", 9999, names={9999: "Armour - Shields"})[0])
        self.assertIn("MISCELLANEOUS", self.group(1, "X", 9999)[0])

    def test_a_fix_with_patch_in_its_name_and_its_file(self):
        self.assertIn("FIXES", self.group(1, "Unofficial Skyrim Special Edition Patch", 95,
                                          files=("Unofficial Skyrim Special Edition Patch",))[0])

    def test_numbered_in_order_and_fit_for_a_folder_name(self):
        every = [*separators.GROUPS, separators.OWN]
        self.assertEqual([g[:2] for g in every], [f"{i:02d}" for i in range(1, len(every) + 1)])
        for g in every:
            self.assertFalse(set(g) & set('<>:"/\\|?*'), g)


class PlanTests(unittest.TestCase):
    def plan(self, plans, organize=True, part=None):
        folder = Path(tempfile.mkdtemp())
        everything = jobs_for(plans)
        asked = []
        client = types.SimpleNamespace(categories=lambda game: asked.append(game) or {})
        runner = Runner(client, None, mode="handoff", organize=organize)
        jobs = everything if part is None else everything[part:]
        layout = runner.layout(everything)
        mo2addon.write_plan(folder, jobs, layout=layout)
        self.assertEqual(asked, [])             # no Nexus request for it
        return json.loads((folder / mo2addon.PLAN_FILE).read_text())

    def test_the_plan_keeps_your_lists_order_and_says_where_each_goes(self):
        plans = [mod(3, "SkyUI", 42), mod(1, "Embers XD", 29), mod(2, "TrueHUD", 42)]
        plan = self.plan(plans)
        self.assertEqual([m["name"] for m in plan["mods"]], ["SkyUI", "Embers XD", "TrueHUD"])
        layout = plan["layout"]
        self.assertTrue(layout["organize"])
        self.assertEqual([s[:2] for s in layout["separators"]], ["03", "05"])
        self.assertEqual([m["separator"][:2] for m in layout["mods"]], ["03", "05", "03"])

    def test_mods_left_out_as_already_installed_are_still_placed(self):
        plan = self.plan([mod(1, "Embers XD", 29), mod(2, "TrueHUD", 42)], part=1)
        self.assertEqual(len(plan["mods"]), 1)
        self.assertEqual([m["mod_id"] for m in plan["layout"]["mods"]], [1, 2])

    def test_your_own_headings_win(self):
        plan = self.plan([mod(1, "Embers XD", 29), mod(2, "TrueHUD", 42, section="My UI")])
        self.assertEqual([m["separator"] for m in plan["mods"]], [separators.group_for(mod(1, "x", 29), None, {}), "My UI"])
        self.assertEqual(plan["layout"]["separators"][0], "My UI")

    def test_switched_off_only_your_headings(self):
        plan = self.plan([mod(1, "Embers XD", 29), mod(2, "TrueHUD", 42, section="My UI")], organize=False)
        self.assertEqual([m["separator"] for m in plan["mods"]], ["", "My UI"])
        self.assertFalse(plan["layout"]["organize"])

    def test_the_app_reads_the_plan_without_the_long_lists(self):
        folder = Path(tempfile.mkdtemp())
        jobs = jobs_for([mod(1, "Embers XD", 29)])
        mo2addon.write_plan(folder, jobs, layout=Runner(None, None, organize=True).layout(jobs))
        self.assertFalse({"mods", "layout", "listed"} & set(mo2addon.plan_head(folder)))


class ArrangeTests(unittest.TestCase):
    """The add-on, in MO2."""

    def setUp(self):
        sys.modules["mobase"] = base.fake_mobase()
        self.addCleanup(sys.modules.pop, "mobase", None)
        self.plugin = types.ModuleType("SkyrimDownloaded")
        exec(compile(mo2addon.PLUGIN_SOURCE, "SkyrimDownloaded.py", "exec"), self.plugin.__dict__)
        self.plugin.QMessageBox = type("QMessageBox", (), {})
        self.plugin.QPushButton = type("QPushButton", (), {})
        self.tmp = Path(tempfile.mkdtemp())
        self.downloads = self.tmp / "downloads"
        self.profile = self.tmp / "profile"
        for folder in (self.downloads, self.profile):
            folder.mkdir()
        (self.profile / "modlist.txt").write_text("+before\n")

    def installed(self, name, mod_id=0, file_id=0, archive=""):
        folder = self.tmp / "mods" / name.replace(":", "")      # (MO2's "DLC: x" has no folder of its own)
        folder.mkdir(parents=True)
        (folder / "meta.ini").write_text(f"[General]\nmodid={mod_id}\n" + (
            f"[installedFiles]\n1\\modid={mod_id}\n1\\fileid={file_id}\nsize=1\n" if file_id else ""))
        return Mod(name, archive, folder)

    def go(self, listed, mods=(), coming=(), organize=True, separators_=("A", "B", "C"), rounds=1):
        """listed: (mod id, separator) in the list's order; coming: the mod ids downloaded now."""
        entries = [{"name": f"M{i}", "mod_id": i, "file_id": i * 10, "file": f"M{i}", "archive": f"m{i}.7z",
                    "separator": sep} for i, sep in listed]
        for i in coming:
            (self.downloads / f"m{i}.7z").write_bytes(b"x")
            (self.downloads / f"m{i}.7z.meta").write_text(f"[General]\nmodID={i}\nfileID={i * 10}\n")
        (self.downloads / mo2addon.PLAN_FILE).write_text(json.dumps({
            "format": 1, "id": "1", "auto_install": True, "install_now": True, "status": str(self.tmp / "s.json"),
            "mods": [e for e in entries if e["mod_id"] in coming],
            "layout": {"organize": organize, "separators": list(separators_), "own": "Z",
                       "mods": [{k: e[k] for k in ("mod_id", "file_id", "archive", "separator")} for e in entries]}}))
        org = Organizer(self.downloads, mods)
        org.profilePath = lambda: str(self.profile)
        tool = self.plugin.createPlugins()[0]
        tool.init(org)
        org.plugin, org.tool, self.tool = self.plugin, tool, tool
        self.reports = []
        tool._report = self.reports.append
        tool._ask = lambda text: True
        moves, real = [], org.list.setPriority
        org.list.setPriority = lambda n, p: moves.append(n) or real(n, p)
        for _ in range(rounds):
            tool._poll()
        self.moves = moves
        return [n.replace("_separator", "|") for n in org.list.order]

    def test_new_mods_go_under_new_separators_in_their_order(self):
        # Installed in the list's order (B's first), placed by separator.
        order = self.go([(1, "B"), (2, "A"), (3, "B"), (4, "A")], coming=(1, 2, 3, 4))
        self.assertEqual(order, ["A|", "M2", "M4", "B|", "M1", "M3"])

    def test_the_mods_you_already_have_are_organized_too(self):
        mods = [self.installed("DLC: Dawnguard"), self.installed("one", 1, 10), self.installed("two", 2, archive="D:/x/m2.7z"),
                self.installed("three", 3, 999), self.installed("My output")]
        order = self.go([(1, "B"), (2, "A"), (3, "B"), (4, "A")], mods, coming=(4,))
        # (three: another version of a mod in the list. My output isn't in the list at all: it was
        # last, so it stays last - it still wins over the others.)
        self.assertEqual(order, ["DLC: Dawnguard", "A|", "two", "M4", "B|", "one", "three", "Z|", "My output"])

    def test_also_when_nothing_is_left_to_install(self):
        order = self.go([(1, "B"), (2, "A")], [self.installed("one", 1, 10), self.installed("M2", 2, 20, "m2.7z")],
                        coming=(2,))
        self.assertEqual(order, ["A|", "M2", "B|", "one"])

    def test_what_you_put_somewhere_yourself_stays(self):
        mods = [self.installed(n, *ids) for n, ids in (
            ("Mine_separator", ()), ("one", (1, 10)), ("B_separator", ()), ("x", ()), ("three", (3, 30)))]
        order = self.go([(1, "A"), (2, "B"), (3, "B"), (4, "A")], mods, coming=(2, 4))
        self.assertEqual(order, ["Mine|", "one", "A|", "M4", "B|", "M2", "x", "three"])

    def test_the_order_before_is_kept_for_mo2s_restore_button(self):
        self.go([(1, "A")], [self.installed("one", 1, 10)], coming=())
        kept = [n for n in os.listdir(self.profile) if n != "modlist.txt"]
        self.assertEqual(len(kept), 1)
        self.assertRegex(kept[0], r"^modlist\.txt\.\d{4}(_\d\d){5}$")       # the name MO2 gives its own
        self.assertEqual((self.profile / kept[0]).read_text(), "+before\n")

    def test_only_when_mods_you_had_are_moved(self):
        self.go([(1, "A")], coming=(1,))
        self.assertEqual(os.listdir(self.profile), ["modlist.txt"])

    def test_no_more_moves_than_needed(self):
        mods = [self.installed("A_separator"), self.installed("one", 1, 10), self.installed("B_separator"),
                self.installed("two", 2, 20)]
        order = self.go([(1, "A"), (2, "B"), (3, "A")], mods, coming=(3,))
        self.assertEqual(order, ["A|", "one", "M3", "B|", "two"])
        self.assertEqual(self.moves, ["M3"])

    def test_switched_off_your_mods_stay_where_they_are(self):
        mods = [self.installed("one", 1, 10), self.installed("other")]
        order = self.go([(1, "A"), (2, "B")], mods, coming=(2,), organize=False, separators_=("A", "B"))
        self.assertEqual(order, ["one", "other", "B|", "M2"])

    def test_a_heading_windows_cant_have_as_a_folder(self):
        order = self.go([(1, "UI: menus / HUD?")], coming=(1,), separators_=("UI: menus / HUD?",))
        self.assertEqual(order, ["UI menus HUD|", "M1"])

    def test_mo2s_own_folders_are_left_out(self):
        over = self.installed("Overwrite")
        over.isOverwrite = lambda: True
        foreign = self.installed("Foreign: x")          # (MO2 in another language names them so)
        foreign.isForeign = lambda: True
        order = self.go([(1, "A")], [foreign, self.installed("one", 1, 10), over])
        self.assertEqual(order[:3], ["Foreign: x", "A|", "one"])
        self.assertNotIn("Overwrite", self.moves)

    def test_what_a_mod_is_is_read_from_disk_once(self):
        mods = [self.installed("one", 1, 10)]
        read, real = [], self.plugin.configparser.RawConfigParser

        class Counting(real):
            def read_file(self, fh, *a):
                read.append(getattr(fh, "name", ""))
                return super().read_file(fh, *a)
        self.plugin.configparser = types.SimpleNamespace(RawConfigParser=Counting)
        for _ in range(3):
            self.plugin.mod_source(mods[0])
        self.assertEqual(len(read), 1)
        meta = self.tmp / "mods" / "one" / "meta.ini"
        meta.write_text(meta.read_text().replace("fileid=10", "fileid=1234"))
        self.assertEqual(self.plugin.mod_source(mods[0])[:2], (1, {1234}))

    def test_thousands_of_mods(self):
        import random
        import time
        rnd = random.Random(5)
        listed = [(i, rnd.choice("ABC")) for i in range(1, 3001)]
        mods = [self.installed(f"n{i}", i, i * 10, f"m{i}.7z") for i, _ in listed]
        start = time.monotonic()
        order = self.go(listed, mods)
        self.assertLess(time.monotonic() - start, 20)
        want = [x for s in "ABC" for x in [f"{s}|"] + [f"n{i}" for i, sep in listed if sep == s]]
        self.assertEqual(order, want)

    def test_the_summary_says_so(self):
        self.go([(1, "A"), (2, "B")], [self.installed("one", 1, 10)], coming=(2,))
        self.assertEqual(self.reports[-1]["organized"], 1)
        self.assertTrue(self.reports[-1]["order_kept"])


if __name__ == "__main__":
    unittest.main()
