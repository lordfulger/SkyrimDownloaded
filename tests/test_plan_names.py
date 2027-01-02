"""The names mods get in MO2: short enough that MO2 can read what is in them."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from skyrimdl import mo2addon


class NameTests(unittest.TestCase):
    def names(self, title, *files):
        plan = N(entry=N(mod_id=5, section=""), title=title, older_files=lambda f: [])
        jobs = [N(plan=plan, option=N(file_id=i, name=f, file_name=f"{i}.7z")) for i, f in enumerate(files)]
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(mo2addon, "status_path", lambda: tmp / "s.json"):
            return [m["name"] for m in json.loads(mo2addon.write_plan(tmp, jobs).read_text())["mods"]]

    def test_long_titles(self):
        title = ("True Son of Skyrim Refined - Men of Skyrim Refined - Women of Skyrim Refined - Refined Children - "
                 "Amon Patches Compendium")
        names = self.names(title, "MOS Refined Unplayable Faction Armor WACCF Patch", "WOS Refined WACCF Patch",
                           "x" * 120 + "1", "x" * 120 + "2")
        self.assertTrue(all(len(n) <= 120 for n in names), names)
        self.assertEqual(len(set(names)), 4)
        self.assertTrue(names[0].endswith("WACCF Patch") and names[0].startswith("True Son of Skyrim"), names[0])

    def test_others_stay(self):
        self.assertEqual(self.names("Lux", "Main", "Patch"), ["Lux - Main", "Lux - Patch"])


if __name__ == "__main__":
    unittest.main()
