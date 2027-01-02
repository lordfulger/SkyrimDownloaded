"""Light plugins: which ones can be marked light as they are, marking them, and taking it back."""

import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N

from skyrimdl import lightplugins as light
from skyrimdl.plugincount import read_header
from tests.test_setupcheck import Setup

ESM = 1


def record(kind, form, data=b"\0" * 10):
    return kind.encode() + struct.pack("<IIIIHH", len(data), 0, form, 0, 44, 0) + data


def group(content, label=b"MISC", kind=0):
    return b"GRUP" + struct.pack("<I4siII", 24 + len(content), label, kind, 0, 0) + content


def esp(path, records=(), masters=("Skyrim.esm",), flags=0, version=1.7):
    """A plugin with these records: [(kind, FormID as in the file)]."""
    def sub(kind, data):
        return kind + struct.pack("<H", len(data)) + data
    head = sub(b"HEDR", struct.pack("<fII", version, len(records), 0x800))
    for name in masters:
        head += sub(b"MAST", name.encode("cp1252") + b"\0") + sub(b"DATA", b"\0" * 8)
    path.parent.mkdir(parents=True, exist_ok=True)
    inside = b"".join(record(*r) for r in records)
    path.write_bytes(b"TES4" + struct.pack("<IIIIHH", len(head), flags, 0, 0, 44, 0) + head
                     + (group(group(inside, kind=2)) if records else b""))
    return path


class LightTests(unittest.TestCase):
    def setUp(self):
        self.setup = Setup()
        self.kept = Path(tempfile.mkdtemp()) / "light.json"

    def add(self, name, *args, on=True, **how):
        """A mod with one plugin of this name."""
        mod = name.rpartition(".")[0] + " Mod"
        folder = self.setup.mod(mod, mod_id=len(self.setup.list) + 1)
        self.setup.plugins.append(("*" if on else "") + name)
        return esp(folder / name, *args, **how)

    def look(self, **more):
        s = self.setup
        (s.profile / "modlist.txt").write_text("\n".join(reversed(s.list)))
        (s.profile / "plugins.txt").write_text("\n".join(s.plugins))
        (s.profile / "loadorder.txt").write_text("\n".join(p.lstrip("*") for p in s.plugins))
        return light.check(s.inst, s.mods, kept=self.kept, **more)

    def kinds(self, **more):
        return {r.plugin: r.kind for r in self.look(**more).rows}

    def test_by_the_numbers_of_its_own_records(self):
        self.add("Patch.esp", [("WEAP", 0x00012EB7)])                       # only changes the game's
        self.add("Small.esp", [("WEAP", 0x01000800), ("ARMO", 0x01000FFF)])
        self.add("Far.esp", [("WEAP", 0x01000800), ("ARMO", 0x01001000)])
        self.add("Big.esp", [("MISC", 0x01000800 + i) for i in range(2049)])
        self.add("Empty.esp")
        self.add("Already.esp", [("WEAP", 0x01000800)], flags=0x200)
        self.add("Off.esp", on=False)
        report = self.look()
        self.assertEqual({r.plugin: r.kind for r in report.rows},
                         {"Patch.esp": "ready", "Small.esp": "ready", "Empty.esp": "ready", "Far.esp": "xedit", "Big.esp": "full"})
        self.assertEqual((report.regular, report.light), (5, 3))        # (the game's own are light in this test)
        small = next(r for r in report.rows if r.plugin == "Small.esp")
        self.assertEqual((small.mod, small.mod_id, small.new), ("Small Mod", 2, 2))

    def test_low_numbers_need_the_new_header(self):
        self.add("Low.esp", [("WEAP", 0x01000123)])
        self.add("New.esp", [("WEAP", 0x01000123)], version=1.71)
        self.assertEqual(self.kinds(), {"Low.esp": "no", "New.esp": "ready"})

    def test_a_new_header_has_room_for_more(self):
        self.add("New.esp", [("MISC", 0x01000001 + i) for i in range(4000)], version=1.71)
        self.assertEqual(self.kinds(), {"New.esp": "ready"})

    def test_another_plugin_that_has_numbers_in_it_that_a_light_one_cannot_have(self):
        # A patch for another version of the mod: the game would take them for other records.
        self.add("Small.esp", [("WEAP", 0x01000800)])
        self.add("Old Patch.esp", [("WEAP", 0x01005000)], masters=("Skyrim.esm", "small.ESP"))
        report = self.look()
        small = next(r for r in report.rows if r.plugin == "Small.esp")
        self.assertEqual(small.kind, "no")
        self.assertIn("Old Patch.esp", small.why)

    def test_a_light_plugin_s_changes_count_too(self):
        self.add("Small.esp", [("WEAP", 0x01000800)])
        self.add("Old Patch.esp", [("WEAP", 0x01005000)], masters=("Skyrim.esm", "Small.esp"), flags=0x200)
        self.assertEqual(self.kinds(), {"Small.esp": "no"})

    def test_new_places_in_a_master_that_others_change(self):
        cells = [("CELL", 0x01000800), ("REFR", 0x01000801)]
        self.add("House.esp", cells, flags=ESM)
        self.add("Quiet House.esp", cells, flags=ESM)
        self.add("Plain House.esp", cells)
        self.add("House Patch.esp", [("CELL", 0x01000800), ("CELL", 0x02000800)], masters=("Skyrim.esm", "House.esp", "Plain House.esp"))
        self.assertEqual(self.kinds(), {"House.esp": "risk", "Quiet House.esp": "ready", "Plain House.esp": "ready",
                                        "House Patch.esp": "ready"})

    def test_damaged_or_cut_short(self):
        path = self.add("Half.esp", [("WEAP", 0x01000800)] * 3)
        path.write_bytes(path.read_bytes()[:-7])
        self.add("Not.esp").write_bytes(b"something else")
        self.assertEqual(self.kinds(), {"Half.esp": "no", "Not.esp": "no"})

    def test_the_game_s_own_files_are_left_alone(self):
        esp(self.setup.game / "Data" / "Skyrim.esm", masters=(), flags=ESM)
        self.assertEqual(self.look().rows, [])

    def test_nor_a_cleaned_copy_of_them_in_a_mod(self):
        for name in ("Update.esm", "ccBGSSSE001-Fish.esm"):
            self.add(name, [("WEAP", 0x01000800)], flags=ESM)
        report = self.look()
        self.assertEqual((report.rows, report.regular), ([], 2))

    def test_marking_changes_one_bit_and_back(self):
        path = self.add("Small.esp", [("WEAP", 0x01000800)], flags=ESM)
        before = path.read_bytes()
        rows = self.look().rows
        self.assertEqual(light.mark(rows, kept=self.kept), (["Small.esp"], []))
        after = path.read_bytes()
        self.assertEqual(read_header(path), (True, True))
        self.assertEqual([i for i in range(len(before)) if before[i] != after[i]], [9])
        report = self.look()
        self.assertEqual(({r.plugin: r.kind for r in report.rows}, report.regular), ({"Small.esp": "made"}, 0))
        self.assertEqual(light.unmark(report.rows, kept=self.kept), (["Small.esp"], []))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.kinds(), {"Small.esp": "ready"})

    def test_one_the_author_made_light_since_is_not_ours(self):
        path = self.add("Small.esp", [("WEAP", 0x01000800)])
        light.mark(self.look().rows, kept=self.kept)
        esp(path, [("WEAP", 0x01000800), ("WEAP", 0x01000801)], flags=0x200)       # an update
        self.assertEqual(self.kinds(), {})

    def test_a_file_that_changed_since_it_was_looked_at_is_left_alone(self):
        path = self.add("Small.esp", [("WEAP", 0x01000800)])
        rows = self.look().rows
        esp(path, [("WEAP", 0x01000800), ("WEAP", 0x01009000)])
        before = path.read_bytes()
        done, failed = light.mark(rows, kept=self.kept)
        self.assertEqual((done, [name for name, why in failed]), ([], ["Small.esp"]))
        self.assertEqual(path.read_bytes(), before)

    def test_what_cannot_be_light_is_never_marked(self):
        path = self.add("Far.esp", [("ARMO", 0x01001000)])
        before = path.read_bytes()
        self.assertEqual(light.mark(self.look().rows, kept=self.kept), ([], []))
        self.assertEqual(path.read_bytes(), before)

    def test_what_it_comes_to(self):
        for n in range(3):
            self.add(f"P{n}.esp")
        self.add("Far.esp", [("ARMO", 0x01001000)])
        report = self.look()
        self.assertEqual((report.regular, report.after), (4, 1))

    def test_stopped(self):
        self.add("Small.esp")
        report = self.look(cancel=N(is_set=lambda: True))
        self.assertTrue(report.stopped)

    def test_a_light_version_on_the_mod_s_page(self):
        def opt(file_id, name, hidden=False, category=3):
            return N(file_id=file_id, name=name, file_name=name + ".7z", fit=N(hidden=hidden), category=category, was_old=False)
        plan = N(options=[opt(1, "Armor"), opt(2, "Armor (non-ESL)"), opt(3, "Armor ESL", hidden=True),
                          opt(4, "Armor - ESPFE"), opt(5, "Armor ESL v1", category=4)], selected=[1])
        self.assertEqual(light.light_version(plan).file_id, 4)
        plan.selected = [4]
        self.assertIsNone(light.light_version(plan))


if __name__ == "__main__":
    unittest.main()
