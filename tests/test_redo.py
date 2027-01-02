"""Redo this mod: installed again from its download, over itself."""

import json
import unittest

from skyrimdl import mo2addon
from tests import test_addon_replace as base


class RedoTests(unittest.TestCase):
    setUp, archive, mod, go = (base.ReplaceTests.setUp, base.ReplaceTests.archive, base.ReplaceTests.mod,
                               base.ReplaceTests.go)
    pressed = base.ReplaceTests.pressed

    def plan(self, **redo):
        path = self.downloads / mo2addon.PLAN_FILE
        plan = json.loads(path.read_text())
        for entry in plan["mods"]:
            if entry["name"] in redo:
                entry["redo"] = redo[entry["name"]]
        return path, plan

    def redo(self, at=100.0, again=(), active=("My Base",), **settings):
        """Base and Other are installed; Base is asked to be redone."""
        mods = [self.mod("My Base", 5, 50, "b.7z"), self.mod("Other", 6, 60, "o.7z")]
        entries = [("Base", 5, 50, "b.7z", None), ("Other", 6, 60, "o.7z", None)]
        org = self.go(entries, mods, active=active, brings=("new.esp",), **settings)
        self.assertEqual(org.installed, [])                     # both are there already
        org.states["new.esp"] = 1                               # MO2 finds new plugins switched off
        for i, asked in enumerate((at, *again)):
            path, plan = self.plan(Base=asked)
            plan["id"] = f"redo {i}"
            path.write_text(json.dumps(plan))
            self.tool._poll()
            self.tool._poll()
        return org

    def test_over_itself_where_it_is(self):
        org = self.redo()
        self.assertEqual(org.installed, ["b.7z"])
        self.assertEqual(self.pressed(org), [("My Base", "replaceBtn")])    # under the name it has
        self.assertEqual(org.list.order[0], "My Base")
        self.assertEqual(org.list.active, {"My Base"})                      # Other was off: it stays off
        self.assertEqual(org.states, {"new.esp": 2})                        # what it brings along is switched on
        self.assertEqual(self.reports[-1]["replaced"], ["My Base"])

    def test_one_that_is_off_stays_off(self):
        org = self.redo(active=())
        org.list.active.clear()
        path, plan = self.plan(Base=300.0)
        plan.update(id="alone", mods=plan["mods"][:1])
        path.write_text(json.dumps(plan))
        org.states["new.esp"] = 1
        self.tool._poll()
        self.tool._poll()
        self.assertEqual((org.installed[-1], org.list.active, org.states), ("b.7z", set(), {"new.esp": 1}))

    def test_once_for_each_time_it_is_asked(self):
        # the next plan still names it (Start downloads, before the app heard it was done)
        self.assertEqual(self.redo(at=100.0, again=(100.0, 100.0)).installed, ["b.7z"])

    def test_again_when_asked_again(self):
        self.assertEqual(self.redo(at=100.0, again=(200.0,)).installed, ["b.7z", "b.7z"])

    def test_also_with_replacing_switched_off(self):
        # replace_older is about newer versions; this was asked for
        self.assertEqual(self.pressed(self.redo(replace_older=False)), [("My Base", "replaceBtn")])

    def test_one_that_isnt_installed_is_just_installed(self):
        org = self.go([("Base", 5, 50, "b.7z", None)], [self.mod("Other", 6, 60, "o.7z")])
        self.assertEqual(org.installed, ["b.7z"])

    def test_not_one_you_merged_with_another_file_of_the_list(self):
        # Its folder holds both: installing one over it would take the other's files away.
        both = self.mod("My Base", 5, 50, "patch.7z", files=("main.nif", "patch.esp"))
        meta = both.folder / "meta.ini"
        meta.write_text(meta.read_text().replace("size=1", "2\\modid=5\n2\\fileid=51\nsize=2"))
        org = self.go([("Main", 5, 50, "main.7z", None), ("Patch", 5, 51, "patch.7z", None)], [both], active=["My Base"])
        before = list(org.installed)
        path, plan = self.plan(Patch=100.0)
        plan["id"] = "redo"
        path.write_text(json.dumps(plan))
        self.tool._poll()
        self.tool._poll()
        self.assertEqual(org.installed, before)
        self.assertTrue((both.folder / "main.nif").exists())
        self.assertEqual(self.reports[-1]["failed"], ["patch.7z"])

    def test_one_you_cancel_does_not_come_back_by_itself(self):
        from unittest import mock
        org = self.go([("Base", 5, 50, "b.7z", None)], [self.mod("My Base", 5, 50, "b.7z")])
        tried = []
        org.installMod = lambda path, name: tried.append(name)      # (None: cancelled)
        for i in range(2):
            path, plan = self.plan(Base=100.0)
            plan["id"] = f"redo {i}"
            path.write_text(json.dumps(plan))
            for _ in range(3):
                self.tool._poll()
        self.assertEqual(set(tried), {"My Base"})
        self.assertLessEqual(len(tried), 2)                         # once, and once more with you there
        with mock.patch.object(mo2addon, "status_path", lambda: self.tmp / "s.json"):
            self.assertEqual(mo2addon.still_to_redo({50: 100.0}), {})

    def test_the_app_knows_what_is_done(self):
        from unittest import mock
        self.redo()
        with mock.patch.object(mo2addon, "status_path", lambda: self.tmp / "s.json"):
            self.assertEqual(mo2addon.still_to_redo({50: 100.0, 60: 100.0}), {60: 100.0})
            self.assertEqual(mo2addon.still_to_redo({50: 300.0}), {50: 300.0})


class PlanTests(unittest.TestCase):
    def test_the_plan_says_which(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace as N
        from unittest import mock
        plan = N(entry=N(mod_id=5, section=""), title="Base", older_files=lambda f: [])
        jobs = [N(plan=plan, option=N(file_id=f, name=f"f{f}", file_name=f"{f}.7z")) for f in (50, 51)]
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(mo2addon, "status_path", lambda: tmp / "s.json"):
            path = mo2addon.write_plan(tmp, jobs, auto_install=True, redo={51: 7.0})
        self.assertEqual([m.get("redo") for m in json.loads(path.read_text())["mods"]], [None, 7.0])


if __name__ == "__main__":
    unittest.main()
