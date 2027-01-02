"""Light plugins, Ready to play? and the plugin count: false alarms and what they missed."""

import os
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from skyrimdl import lightplugins as light, mo2import, plugincount, setupcheck
from tests.test_lightplugins import esp
from tests.test_setupcheck import Setup, plugin


def long_ago(path):
    """As if it was written well before now (a file's "changed" time can't be set)."""
    os.utime(path, (1, 1))
    real = os.stat

    def stat(p, *args, **how):
        st = real(p, *args, **how)
        if str(p).endswith(path.name):
            st = os.stat_result(tuple(st)[:7] + (1, 1, 1))
        return st
    return mock.patch.object(setupcheck.os, "stat", stat)


class LightTests(unittest.TestCase):
    def setUp(self):
        self.setup = Setup()
        self.kept = Path(tempfile.mkdtemp()) / "light.json"

    def add(self, name, *args, **how):
        folder = self.setup.mod(name.rpartition(".")[0] + " Mod")
        self.setup.plugins.append("*" + name)
        return esp(folder / name, *args, **how)

    def look(self, **more):
        self.setup.check()          # (writes the profile)
        return light.check(self.setup.inst, self.setup.mods, kept=self.kept, **more)

    def kinds(self, **more):
        return {r.plugin: r.kind for r in self.look(**more).rows}

    def test_every_kind_of_record(self):
        # "_" is no letter: each plugin with a person in it was called damaged
        self.add("People.esp", [("NPC_", 0x01000800), ("WEAP", 0x01000801)])
        self.add("Odd.esp", [("A1B2", 0x01000800)])
        path = self.add("Damaged.esp", [("WEAP", 0x01000800)])
        path.write_bytes(path.read_bytes().replace(b"WEAP", b"we\0\xff"))
        self.assertEqual(self.kinds(), {"People.esp": "ready", "Odd.esp": "ready", "Damaged.esp": "no"})

    def test_a_mod_s_plugin_that_starts_with_cc(self):
        self.add("CCOR-LHRM Patch Master.esp", [("WEAP", 0x01000800)])
        self.add("ccbgssse001-fish_patch.esp", [("WEAP", 0x01000800)])
        self.add("ccBGSSSE001-Fish.esm", [("WEAP", 0x01000800)], flags=1)      # a cleaned copy
        report = self.look()
        self.assertEqual(sorted(r.plugin for r in report.rows), ["CCOR-LHRM Patch Master.esp", "ccbgssse001-fish_patch.esp"])
        self.assertEqual(report.regular, 3)

    def test_one_that_may_change_it_and_cant_be_read(self):
        self.add("Small.esp", [("WEAP", 0x01000800)])
        self.add("Alone.esp", [("WEAP", 0x01000800)])
        patch = self.add("Patch.esp", [("WEAP", 0x01005000)], masters=("Skyrim.esm", "Small.esp"))
        patch.write_bytes(patch.read_bytes()[:-3])
        report = self.look()
        self.assertEqual({r.plugin: r.kind for r in report.rows}, {"Small.esp": "no", "Alone.esp": "ready", "Patch.esp": "no"})
        self.assertIn("Patch.esp", next(r.why for r in report.rows if r.plugin == "Small.esp"))

    def test_low_numbers_on_an_older_game(self):
        self.add("New.esp", [("WEAP", 0x01000123)], version=1.71)
        self.add("High.esp", [("WEAP", 0x01000900)], version=1.71)
        for game, kind in ((None, "ready"), ((1, 6, 1170), "ready"), ((1, 6, 1130), "ready"), ((1, 6, 640), "risk"),
                           ((1, 5, 97), "risk")):
            self.assertEqual(self.kinds(game=game), {"New.esp": kind, "High.esp": "ready"}, game)
        self.assertIn("BEES", next(r.why for r in self.look(game=(1, 5, 97)).rows if r.plugin == "New.esp"))


class WhereTests(unittest.TestCase):
    def test_an_overwrite_folder_that_is_elsewhere(self):
        for setting in ("overwrite_directory={}/over", "base_directory={}\noverwrite_directory=%BASE_DIR%/over",
                        "base_directory={}"):
            s = Setup()
            elsewhere = s.inst.parent / "Elsewhere"
            ini = s.inst / "ModOrganizer.ini"
            ini.write_text(ini.read_text() + "[Settings]\nprofiles_directory=" + (s.inst / "profiles").as_posix() + "\n"
                           + setting.format(elsewhere.as_posix()) + "\n")
            over = elsewhere / ("over" if "over" in setting.split("=", 1)[1] or "over" in setting[:4] else "overwrite")
            self.assertEqual(mo2import.overwrite_dir(s.inst), over, setting)
            plugin(over / "Made.esp", ["Skyrim.esm"])
            s.mod("Needs it", {"Patch.esp": ["Made.esp"]})
            s.plugins.append("*Made.esp")
            self.assertEqual(s.check().problems, [], setting)
            self.assertNotIn("Made.esp", plugincount.count(s.inst, s.mods, "Main").missing, setting)

    def test_by_itself_next_to_the_mods(self):
        self.assertEqual(mo2import.overwrite_dir(Path("x")), Path("x/overwrite"))

    def test_a_long_path_is_read_as_windows_wants_it(self):
        asked = []
        real = plugincount.deep
        s = Setup()
        s.mod("A", {"A.esp": []})
        s.check()
        with mock.patch.object(plugincount, "deep", lambda p: asked.append(Path(p).name) or real(p)):
            plugincount.count(s.inst, s.mods, "Main")
        self.assertIn("A.esp", asked)


class GameFolderTests(unittest.TestCase):
    def test_gone_is_one_problem_not_one_for_every_plugin(self):
        for how in ("empty", "moved", "not said"):
            s = Setup()
            s.mod("A", {"A.esp": ["Skyrim.esm", "Dawnguard.esm", "ccBGSSSE001-Fish.esm"]})
            s.mod("B", {"B.esp": ["Skyrim.esm", "A.esp"], "C.esp": ["Gone.esp"]})
            s.dll("Mod", SKSEPlugin_Version=b"\0" * 848)
            if how == "not said":
                (s.inst / "ModOrganizer.ini").write_text("[General]\nselected_profile=Main\n")
            else:
                for name in ("Skyrim.esm", "Update.esm"):
                    (s.game / "Data" / name).unlink()
            if how == "moved":
                (s.game / "Data").rmdir()
                (s.game / "skse64_1_6_1170.dll").unlink()
                s.game.rmdir()
            report = s.check()
            kinds = [(p.kind, p.what) for p in report.problems]
            self.assertEqual(kinds[0][0], "game", how)
            self.assertEqual([k for k in kinds[1:] if k[0] != "version"], [("master", "C.esp")], how)
            self.assertEqual(setupcheck.to_do(report.problems), [("plugin_off", "C.esp")])

    def test_one_of_the_game_s_that_isnt_there_is_still_missed(self):
        s = Setup()
        s.mod("A", {"A.esp": ["ccBGSSSE001-Fish.esm"]})
        self.assertEqual([(p.kind, p.what) for p in s.check().problems], [("master", "A.esp")])


class FixAllTests(unittest.TestCase):
    def setUp(self):
        self.s = Setup()

    def many(self, n):
        folder = self.s.mod("Many")
        for i in range(n):
            plugin(folder / f"P{i}.esp", flags=0)
            self.s.plugins.append(f"*P{i}.esp")

    def off(self, *names, flags=0):
        for name in names:
            plugin(self.s.mod(name) / f"{name}.esp", flags=flags)
            self.s.plugins.append(f"{name}.esp")

    def all(self):
        problems = self.s.check().problems
        return [p.what for p in problems if p.do and p.in_all], [p.what for p in problems if p.do and not p.in_all], problems

    def test_regular_ones_only_as_far_as_there_is_room(self):
        self.many(252)
        self.off("C", "A", "B")
        self.off("Light", flags=0x200)
        done, left, problems = self.all()
        self.assertEqual((done, left), (["A.esp", "B.esp", "Light.esp"], ["C.esp"]))
        self.assertIn("254", next(p.why for p in problems if p.what == "C.esp"))

    def test_one_that_others_need_comes_first(self):
        self.many(253)
        self.off("A", "Needed")
        plugin(self.s.mod("Patch") / "Patch.esp", ["Needed.esp"])
        self.s.plugins.append("*Patch.esp")
        done, left, _ = self.all()
        self.assertEqual((done, left), (["Needed.esp"], ["A.esp"]))

    def test_with_too_many_on_none_are_added(self):
        self.many(260)
        self.off("A")
        self.assertEqual(self.all()[:2], ([], ["A.esp"]))

    def test_what_another_one_needs_stops_the_game(self):
        self.off("Needed", "Other")
        plugin(self.s.mod("Patch") / "Patch.esp", ["Needed.esp"])
        self.s.plugins.append("*Patch.esp")
        self.assertEqual({p.what: p.stops for p in self.s.check().problems}, {"Needed.esp": True, "Other.esp": False})

    def test_a_shorter_name_comes_last(self):
        # the other steps go by the name the mod has now
        steps = [("mod_rename", "Long", "L"), ("mod_above", "Long", "B"), ("mod_on", "C")]
        self.assertEqual([s[0] for s in setupcheck.to_do([setupcheck.Problem("path", "", "", "", steps)])],
                         ["mod_on", "mod_above", "mod_rename"])


class DamagedTests(unittest.TestCase):
    def test_it_is_said_and_counted(self):
        for data in (b"", b"TES4", b"nothing like a plugin at all, this is"):
            s = Setup()
            s.mod("A", {"A.esp": ["Skyrim.esm"]})
            path = s.mods / "A" / "A.esp"
            path.write_bytes(data)
            self.assertEqual(s.check().problems, [])        # MO2 may be writing it this moment
            with long_ago(path):
                report = s.check()
            self.assertEqual([(p.kind, p.what, p.mod, p.do) for p in report.problems], [("damaged", "A.esp", "A", [])])
            self.assertEqual(report.regular, 1)
            self.assertEqual(plugincount.count(s.inst, s.mods, "Main").regular_count, 1)


if __name__ == "__main__":
    unittest.main()
