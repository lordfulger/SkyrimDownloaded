"""Ready to play?: what in an MO2 setup crashes the game at startup or quietly breaks mods."""

import struct
import tempfile
import unittest
from pathlib import Path

from skyrimdl import setupcheck

LIGHT = 0x200


def plugin(path, masters=(), flags=LIGHT):
    """A plugin file: a TES4 record that names its masters."""
    def sub(kind, data):
        return kind + struct.pack("<H", len(data)) + data
    data = sub(b"HEDR", struct.pack("<fII", 1.7, 1, 1)) + sub(b"CNAM", b"me\0")
    for name in masters:
        data += sub(b"MAST", name.encode("cp1252") + b"\0") + sub(b"DATA", b"\0" * 8)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"TES4" + struct.pack("<IIIIHH", len(data), flags, 0, 0, 44, 0) + data + b"GRUP" + b"\0" * 50)


def version_data(compatible=(), independence=0, ex=0):
    """SKSEPluginVersionData, as in SKSE's PluginAPI.h."""
    data = struct.pack("<II", 1, 1) + b"Mod".ljust(256, b"\0") + b"\0" * 256 + b"\0" * 252
    packed = [(a << 24) | (b << 16) | (c << 4) for a, b, c in compatible]
    return data + struct.pack("<II16II", ex, independence, *(packed + [0] * (16 - len(packed))), 0)


def dll(path, exports, machine=0x8664):
    """A 64-bit DLL with these exports: {name: the data it points at}."""
    rva, raw = 0x1000, 0x400
    names = sorted(exports)
    table = 40
    functions, pointers, ordinals = table, table + 4 * len(names), table + 8 * len(names)
    body = bytearray(ordinals + 2 * len(names))
    for i, name in enumerate(names):
        struct.pack_into("<I", body, pointers + 4 * i, rva + len(body))
        body += name.encode() + b"\0"
    for i, name in enumerate(names):
        struct.pack_into("<I", body, functions + 4 * i, rva + len(body))
        struct.pack_into("<H", body, ordinals + 2 * i, i)
        body += exports[name] or b"\xc3"
    struct.pack_into("<IIHHIIIIIII", body, 0, 0, 0, 0, 0, 0, 1, len(names), len(names), rva + functions,
                     rva + pointers, rva + ordinals)
    head = bytearray(raw)
    head[:2] = b"MZ"
    struct.pack_into("<I", head, 0x3c, 0x80)
    head[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", head, 0x84, machine, 1, 0, 0, 0, 240, 0x2022)
    optional = 0x98
    struct.pack_into("<H", head, optional, 0x20b)
    struct.pack_into("<I", head, optional + 108, 16)
    struct.pack_into("<II", head, optional + 112, rva, len(body))
    section = optional + 240
    head[section:section + 8] = b".rdata\0\0"
    struct.pack_into("<IIII", head, section + 8, len(body), rva, len(body), raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(head) + bytes(body))


class Setup:
    """An MO2 instance on disk."""

    def __init__(self):
        root = Path(tempfile.mkdtemp())
        self.inst, self.game, self.mods = root / "MO2", root / "Skyrim", root / "MO2" / "mods"
        self.profile = self.inst / "profiles" / "Main"
        self.profile.mkdir(parents=True)
        (self.inst / "ModOrganizer.ini").write_text(
            f"[General]\nselected_profile=Main\ngamePath={self.game.as_posix()}\n")
        for name in ("Skyrim.esm", "Update.esm"):
            plugin(self.game / "Data" / name)
        (self.game / "skse64_1_6_1170.dll").write_bytes(b"x")
        self.list, self.plugins = [], []

    def mod(self, name, plugins=None, on=True, mod_id=0, off=()):
        """plugins: {name: masters}. ``off``: the ones that are switched off."""
        (self.mods / name).mkdir(parents=True)
        (self.mods / name / "meta.ini").write_text(f"[General]\nmodid={mod_id}\n")
        for file, masters in (plugins or {}).items():
            plugin(self.mods / name / file, masters)
            if on:
                self.plugins.append(("" if file in off else "*") + file)
        self.list.append(("+" if on else "-") + name)
        return self.mods / name

    def dll(self, mod, name="a.dll", **exports):
        folder = self.mod(mod) if not (self.mods / mod).exists() else self.mods / mod
        dll(folder / "SKSE" / "Plugins" / name, exports)

    def check(self, game=(1, 6, 1170), known=()):
        (self.profile / "modlist.txt").write_text("\n".join(reversed(self.list)))
        (self.profile / "plugins.txt").write_text("\n".join(self.plugins))
        (self.profile / "loadorder.txt").write_text("\n".join(p.lstrip("*") for p in self.plugins))
        return setupcheck.check(self.inst, self.mods, game, known=known)


def rows(report):
    return [(p.kind, p.what, p.mod, p.do) for p in report.problems]


class FoundOnARealSetupTests(unittest.TestCase):
    def test_what_needs_a_waiting_plugin_waits_too(self):
        # not "switch it off": Lingerie.esp itself only waits for Heels Sound
        s = Setup()
        s.mod("Lingerie", {"Lingerie.esp": ["Heels.esm"]})
        s.mod("Shop", {"Shop.esp": ["Lingerie.esp"]})
        s.mod("Both", {"Both.esp": ["Lingerie.esp", "Gone.esp"]})
        report = s.check(known=[{"id": 9, "name": "Heels Sound", "files": ["Heels.esm"]}])
        self.assertEqual([(p.kind, p.what) for p in report.problems],
                         [("master", "Both.esp"), ("coming", "Lingerie.esp"), ("coming", "Shop.esp")])
        self.assertEqual(report.problems[2].why, "needs Lingerie.esp, which is waiting itself")

    def test_plugins_that_are_rightly_off(self):
        s = Setup()
        s.mod("Water", {"Water.esp": [], "Water - v1.5.97-Only Fixes.esp": [], "Water - Farming.esp": []},
              off=("Water - v1.5.97-Only Fixes.esp", "Water - Farming.esp"))
        s.mod("Odd", {".esp": []}, off=(".esp",))
        self.assertEqual([p.what for p in s.check().problems], ["Water - Farming.esp"])
        self.assertIn("Water - v1.5.97-Only Fixes.esp", [p.what for p in s.check(game=(1, 5, 97)).problems])

    def test_a_copy_that_would_load_loses_to_one_that_wont(self):
        s = Setup()
        s.dll("Sparks NG", "spark.dll", SKSEPlugin_Version=version_data(independence=5, ex=2), SKSEPlugin_Load=b"")
        s.dll("Sparks SE", "Spark.dll", SKSEPlugin_Query=b"", SKSEPlugin_Load=b"")
        (s.mods / "Sparks NG" / "x").mkdir()
        problem, = [p for p in s.check().problems if p.kind == "version"]
        self.assertEqual((problem.mod, problem.do), ("Sparks SE", [("mod_above", "Sparks NG", "Sparks SE")]))
        self.assertIn("Sparks NG", problem.why)
        self.assertTrue(problem.fix)

    def test_a_path_too_long_for_mo2(self):
        s = Setup()
        name = "True Son of Skyrim Refined - Men of Skyrim Refined - " + "Women of Skyrim Refined - " * 4 + "WACCF Patch"
        file = "x" * 90 + ".esp"
        s.mod(name, {file: [], "short.esp": []})
        s.mod("Fine", {"Fine.esp": []})
        problem, = s.check().problems
        self.assertEqual((problem.kind, problem.what, problem.mod), ("path", file, name))
        (what, old, new), = problem.do
        self.assertEqual((what, old), ("mod_rename", name))
        self.assertTrue(new.startswith("True Son") and new.endswith(" - WACCF Patch"), new)
        self.assertLess(len(str(s.mods / new / file)), 260)
        self.assertEqual(setupcheck.to_do([problem, problem]), [("mod_rename", name, new)])


class ShortNameTests(unittest.TestCase):
    def test_shorter_and_still_telling(self):
        from skyrimdl.mo2addon import shorten
        self.assertEqual(shorten("Lux - Main File", 100), "Lux - Main File")
        armoury = ("Animated Armoury - New Weapons with animations SSE Version - Animated Armoury - Scripted Leveled List "
                   "Version")
        self.assertEqual(shorten(armoury, 100), "Animated Armoury - New Weapons with animations SSE Version - Scripted "
                         "Leveled List Version")
        for most in (40, 60, 80):
            short = shorten(armoury, most)
            self.assertLessEqual(len(short), most)
            self.assertTrue(short.startswith("Animated Armoury"), short)
            self.assertIn("Scripted", short)
        self.assertLessEqual(len(shorten("x" * 300, 100)), 100)
        self.assertEqual(shorten("Word. " * 40, 30)[-1], "d")       # Windows drops a dot at the end


class MasterTests(unittest.TestCase):
    def test_nothing_wrong(self):
        s = Setup()
        s.mod("Main", {"Main.esp": ["Skyrim.esm"]})
        s.mod("Patch", {"Patch.esp": ["skyrim.ESM", "main.esp"]})
        report = s.check()
        self.assertEqual(report.problems, [])
        self.assertEqual((report.profile, report.plugins, report.regular), ("Main", 4, 0))

    def test_a_patch_for_a_mod_that_isnt_there(self):
        s = Setup()
        s.mod("Patches", {"JK Patch.esp": ["Skyrim.esm", "JKs Skyrim.esp"]})
        report = s.check()
        self.assertEqual(rows(report), [("master", "JK Patch.esp", "Patches", [("plugin_off", "JK Patch.esp")])])
        self.assertIn("JKs Skyrim.esp", report.problems[0].why)
        self.assertIn("isn't installed", report.problems[0].why)

    def test_the_mod_is_in_the_list_and_still_to_come(self):
        s = Setup()
        s.mod("Patches", {"JK Patch.esp": ["JKs Skyrim.esp"]})
        known = [{"id": 6289, "name": "JK's Skyrim", "files": ["jks skyrim.esp"]}]
        report = s.check(known=known)
        self.assertEqual(rows(report), [("coming", "JK Patch.esp", "Patches", [])])     # don't switch it off now
        self.assertIn("JK's Skyrim is in your list but not installed yet", report.problems[0].why)
        # installed without that plugin (another option of its installer): then it is a problem
        s.mod("JK's Skyrim", {"JKs Skyrim Lite.esp": []}, mod_id=6289)
        report = s.check(known=known)
        self.assertEqual(rows(report), [("master", "JK Patch.esp", "Patches", [("plugin_off", "JK Patch.esp")])])
        self.assertIn("JK's Skyrim is installed without it", report.problems[0].why)

    def test_the_required_plugin_is_there_but_off(self):
        s = Setup()
        s.mod("MCM Helper", {"MCMHelper.esp": ["Skyrim.esm"]}, off=["MCMHelper.esp"])
        s.mod("Valhalla", {"ValhallaCombat.esp": ["MCMHelper.esp"]})
        report = s.check()
        # one thing to do about it, said once
        self.assertEqual(rows(report), [("off", "MCMHelper.esp", "MCM Helper", [("plugin_on", "MCMHelper.esp")])])
        self.assertIn("ValhallaCombat.esp needs it", report.problems[0].why)

    def test_the_required_mod_is_switched_off(self):
        s = Setup()
        s.mod("Base", {"Base.esm": []}, on=False)
        s.mod("Addon", {"Addon.esp": ["Base.esm"]})
        self.assertEqual(rows(s.check()), [("off", "Base.esm", "Base", [("mod_on", "Base"), ("plugin_on", "Base.esm")])])

    def test_what_needs_a_patch_that_cant_work_cant_either(self):
        s = Setup()
        s.mod("A", {"A.esp": ["Gone.esm"]}, off=["A.esp"])     # off, and rightly so
        s.mod("B", {"B.esp": ["A.esp"]})
        report = s.check()
        self.assertEqual(rows(report), [("master", "B.esp", "B", [("plugin_off", "B.esp")])])
        self.assertIn("A.esp", report.problems[0].why)

    def test_plugins_that_name_each_other_dont_hang_it(self):
        s = Setup()
        s.mod("A", {"A.esp": ["B.esp"], "B.esp": ["A.esp"]})
        self.assertEqual(s.check().problems, [])

    def test_a_mod_that_is_on_with_its_plugin_off(self):
        s = Setup()
        s.mod("Fix", {"Fix.esp": ["Skyrim.esm"]}, off=["Fix.esp"])
        s.mod("Off", {"Off.esp": ["Skyrim.esm"]}, on=False)
        report = s.check()
        self.assertEqual(rows(report), [("off", "Fix.esp", "Fix", [("plugin_on", "Fix.esp")])])

    def test_plugins_that_cant_be_read_are_left_alone(self):
        # a mod being installed this moment: its files come and go
        s = Setup()
        s.mod("A", {"A.esp": ["Skyrim.esm"]})
        (s.mods / "A" / "A.esp").write_bytes(b"TES4")
        s.mod("B", {"B.esp": ["A.esp"]})
        self.assertEqual(s.check().problems, [])

    def test_too_many_plugins(self):
        s = Setup()
        folder = s.mod("Many")
        for i in range(255):
            plugin(folder / f"P{i}.esp", flags=0)
            s.plugins.append(f"*P{i}.esp")
        report = s.check()
        self.assertEqual([p.kind for p in report.problems], ["limit"])
        self.assertIn("255", report.problems[0].what)


class DllTests(unittest.TestCase):
    def one(self, game=(1, 6, 1170), **exports):
        s = Setup()
        if game[:2] == (1, 5):
            (s.game / "skse64_1_5_97.dll").write_bytes(b"x")
        (s.mod("Address Library") / "SKSE" / "Plugins").mkdir(parents=True)
        for name in ("versionlib-1-6-1170-0.bin", "version-1-5-97-0.bin"):
            (s.mods / "Address Library" / "SKSE" / "Plugins" / name).write_bytes(b"x")
        s.dll("Mod", **exports)
        return s.check(game).problems

    def test_what_skse_loads(self):
        for data in (version_data([(1, 6, 1170)]), version_data([(1, 7, 104), (1, 6, 1170)]),
                     version_data(independence=5), version_data(independence=1, ex=1), version_data(independence=6)):
            self.assertEqual(self.one(SKSEPlugin_Version=data, SKSEPlugin_Load=None), [])

    def test_made_for_another_version(self):
        problem, = self.one(SKSEPlugin_Version=version_data([(1, 7, 104)]))
        self.assertEqual((problem.kind, problem.what, problem.mod, problem.do), ("version", "a.dll", "Mod", []))
        self.assertIn("1.7.104", problem.why)
        problem, = self.one(SKSEPlugin_Version=version_data(independence=1))
        self.assertIn("before 1.6.629", problem.why)
        problem, = self.one(SKSEPlugin_Query=None, SKSEPlugin_Load=None)
        self.assertIn("Special Edition 1.5.97", problem.why)

    def test_on_special_edition(self):
        se = (1, 5, 97)
        self.assertEqual(self.one(se, SKSEPlugin_Query=None, SKSEPlugin_Load=None), [])
        self.assertEqual(self.one(se, SKSEPlugin_Query=None, SKSEPlugin_Version=version_data(independence=5)), [])
        problem, = self.one(se, SKSEPlugin_Version=version_data(independence=5))
        self.assertIn("Anniversary Edition", problem.why)

    def test_a_library_isnt_a_plugin(self):
        self.assertEqual(self.one(Something=None), [])

    def test_a_32_bit_dll_is_for_the_old_skyrim(self):
        s = Setup()
        dll(s.mod("Old") / "SKSE" / "Plugins" / "old.dll", {"SKSEPlugin_Query": None}, machine=0x14c)
        problem, = s.check().problems
        self.assertIn("2011", problem.why)

    def test_a_damaged_dll_is_left_alone(self):
        s = Setup()
        folder = s.mod("Odd") / "SKSE" / "Plugins"
        folder.mkdir(parents=True)
        (folder / "a.dll").write_bytes(b"MZ nothing")
        self.assertEqual(s.check().problems, [])

    def test_only_the_dll_that_wins_counts(self):
        s = Setup()
        s.dll("Old build", SKSEPlugin_Version=version_data([(1, 7, 104)]))
        s.dll("Hotfix", SKSEPlugin_Version=version_data([(1, 6, 1170)]))
        self.assertEqual(s.check().problems, [])

    def test_skse_and_the_address_library_are_needed(self):
        s = Setup()
        s.dll("Mod", SKSEPlugin_Version=version_data(independence=5))
        report = s.check()
        self.assertEqual([(p.kind, p.what) for p in report.problems], [("skse", "Address Library")])
        self.assertIn("32444", report.problems[0].url)
        (s.game / "skse64_1_6_1170.dll").unlink()
        self.assertEqual([p.what for p in s.check().problems], ["SKSE", "Address Library"])
        # installed by way of Root Builder
        (s.mods / "Mod" / "Root").mkdir()
        (s.mods / "Mod" / "Root" / "skse64_1_6_1170.dll").write_bytes(b"x")
        self.assertEqual([p.what for p in s.check().problems], ["Address Library"])

    def test_without_a_game_version_the_dlls_cant_be_judged(self):
        s = Setup()
        s.dll("Mod", SKSEPlugin_Version=version_data([(1, 7, 104)]))
        report = s.check(None)
        self.assertEqual(report.problems, [])
        self.assertFalse(report.dlls_checked)

    def test_the_mod_page_is_known(self):
        s = Setup()
        s.mod("JContainers", mod_id=16495)
        s.dll("JContainers", SKSEPlugin_Version=version_data([(1, 7, 104)]))
        problem, = s.check().problems
        self.assertEqual(problem.mod_id, 16495)


class FixTests(unittest.TestCase):
    def test_everything_to_do_once(self):
        s = Setup()
        s.mod("Base", {"Base.esm": []}, on=False)
        s.mod("Addon", {"Addon.esp": ["Base.esm"], "Other.esp": ["Base.esm"], "Bad.esp": ["Gone.esm"]})
        report = s.check()
        self.assertEqual(setupcheck.to_do(report.problems),
                         [("mod_on", "Base"), ("plugin_off", "Bad.esp"), ("plugin_on", "Base.esm")])


if __name__ == "__main__":
    unittest.main()
