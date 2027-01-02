"""The Missed connections window and "Install again", over a real MO2 folder and the fake Nexus.
Needs tkinter and a display."""

import json
import unittest
import zipfile
from unittest import mock

from skyrimdl import mo2addon
from tests import test_run_all as base
from tests.test_connections import archive
from tests.test_run_all import HAVE_TK

if HAVE_TK:
    from tkinter import messagebox

XML = """<config><moduleName>Fences</moduleName><installSteps order="Explicit"><installStep name="Patches">
<optionalFileGroups order="Explicit"><group name="Patches" type="SelectAny"><plugins order="Explicit">
<plugin name="SkyUI patch"><description/><files><file source="Patches/Hub - Lux.esp" destination="sky.esp"/></files>
<typeDescriptor><dependencyType><defaultType name="Optional"/><patterns><pattern>
<dependencies><fileDependency file="SkyUI_SE.esp" state="Active"/></dependencies><type name="Recommended"/>
</pattern></patterns></dependencyType></typeDescriptor></plugin>
</plugins></group></optionalFileGroups></installStep></installSteps></config>"""


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class ConnectTests(unittest.TestCase):
    setUp, app = base.RunAllTests.setUp, base.RunAllTests.app
    pump = base.RunAllTests.pump

    def start(self):
        """Everything of the list is looked up; SkyUI and Better Fences are installed, without
        the patch in Better Fences' installer."""
        app, root, inst = self.app("automatic")
        app._requirements_done = lambda *a, **k: None       # its window would wait for an answer
        app.lookup()
        self.assertTrue(self.pump(root, lambda: len(app.plans) == 4 and not app.busy, limit=10))
        app._mo2_addon_ready = lambda target: True
        self.downloads = app._target().downloads_dir()
        self.downloads.mkdir(exist_ok=True)
        profile = inst / "profiles" / "Main"
        profile.mkdir(parents=True)
        ini = inst / "ModOrganizer.ini"
        ini.write_text("[General]\nselected_profile=Main\n" + ini.read_text())
        (profile / "modlist.txt").write_text("+SkyUI\n+My Fences\n")
        (profile / "plugins.txt").write_text("*SkyUI_SE.esp\n")
        (profile / "loadorder.txt").write_text("SkyUI_SE.esp\n")
        self.fences = next(p for p in app.plans if p.entry.mod_id == 2000)
        self.skyui = next(p for p in app.plans if p.entry.mod_id == 12604)
        self.fences.selected, self.skyui.selected = [2001], self.skyui.selected[:1] or [self.skyui.options[0].file_id]
        self.install(inst, "SkyUI", self.skyui, ["SkyUI_SE.esp"])
        self.install(inst, "My Fences", self.fences, ["fence.nif"], XML)
        for plan in app.plans:
            if plan not in (self.fences, self.skyui):
                plan.selected = []
        return app, root

    def install(self, inst, name, plan, files, xml=None):
        file_name = plan.option(plan.selected[0]).file_name
        path = self.downloads / file_name
        if xml:
            archive(path.with_suffix(".zip"), xml=xml).replace(path)
        else:
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("a.txt", "x")
        plan.option(plan.selected[0]).size_bytes = path.stat().st_size
        path.with_name(file_name + ".meta").write_text(
            f"[General]\nmodID={plan.entry.mod_id}\nfileID={plan.selected[0]}\n")
        folder = inst / "mods" / name
        folder.mkdir(parents=True)
        (folder / "meta.ini").write_text(f"[General]\nmodid={plan.entry.mod_id}\ninstallationFile={file_name}\n")
        for file in files:
            (folder / file).write_text("x")

    def plan_file(self):
        return json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())

    def scan(self, app, root):
        from skyrimdl import listcheck
        lister = lambda path, **k: zipfile.ZipFile(path).namelist() if zipfile.is_zipfile(path) else None  # noqa: E731
        with mock.patch.object(listcheck, "list_archive", lister), \
                mock.patch("skyrimdl.installers.unpack", lambda path, member: zipfile.ZipFile(path).read(member)):
            app.check_menu.invoke("Missed connections")
            self.assertTrue(self.pump(root, lambda: getattr(app, "_connect_window", None) is not None and not app.busy, limit=10))
        return app._connect_window

    def test_it_finds_the_option_and_installs_the_mod_again(self):
        app, root = self.start()
        window = self.scan(app, root)
        rows = {r.what: r for r in window.rows.values()}
        self.assertEqual((rows["SkyUI patch"].kind, rows["SkyUI patch"].mod), ("option", "My Fences"))
        window.tree.selection_set([k for k, r in window.rows.items() if r.what == "SkyUI patch"])
        root.update()
        self.assertIn("SkyUI patch", window.said.cget("text"))
        window.add_btn.invoke()
        self.assertIn("install 1 mod again", self.boxes[-1][1][1])
        self.assertFalse((self.downloads / mo2addon.PLAN_FILE).exists())        # answered no
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            window.add_btn.invoke()
        self.assertTrue(self.pump(root, lambda: (self.downloads / mo2addon.PLAN_FILE).exists() and not app.busy))
        entry, = self.plan_file()["mods"]
        self.assertEqual(entry["file_id"], 2001)
        self.assertGreater(entry["redo"], 0)

    def test_a_patch_file_and_a_required_mod(self):
        from skyrimdl.connections import Row
        app, root = self.start()
        window = self.scan(app, root)
        self.fences.options[1].category = 3
        rows = [Row("patch", "Fences Version B", "Better Fences", "for SkyUI", "Download it", self.fences, 2002, 2000),
                Row("needs", "Base Object Swapper", "Better Fences", "required", "Add it to your list", mod_id=60805)]
        with mock.patch.object(messagebox, "askokcancel", return_value=True), \
                mock.patch.object(app, "lookup_if_added") as lookup:
            app.add_missed(rows)
        self.assertEqual(self.fences.selected, [2001, 2002])
        self.assertIn("mods/60805", app.list_text.get("1.0", "end"))
        lookup.assert_called_once()
        self.assertIn("Start downloads", window.said.cget("text"))

    def test_install_again_from_the_list(self):
        app, root = self.start()
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            app.redo_mod(self.fences)
        self.assertTrue(self.pump(root, lambda: (self.downloads / mo2addon.PLAN_FILE).exists() and not app.busy))
        first = self.plan_file()["mods"]
        self.assertEqual([m["file_id"] for m in first], [2001])
        # Start downloads before MO2 has got round to it: it still is to be done...
        self.assertEqual(app._redo_now(), {2001: first[0]["redo"]})
        # ...and after it, no more
        done = mo2addon.status_path().with_name(mo2addon.REDONE_FILE)
        done.parent.mkdir(parents=True, exist_ok=True)
        done.write_text(json.dumps({"2001": first[0]["redo"]}))
        self.assertEqual(app._redo_now(), {})

    def test_not_in_the_middle_of_an_install(self):
        # the rest of the list mustn't be dropped from the plan MO2 is working on
        app, root = self.start()
        mo2addon.write_plan(self.downloads, [], auto_install=True)
        path = mo2addon.status_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"plan": self.plan_file()["id"], "state": "installing", "installed": 1, "total": 2,
                                    "at": 9e9}))
        with mock.patch.object(messagebox, "askokcancel", return_value=True):
            app.redo_mod(self.fences)
        self.assertTrue(self.pump(root, lambda: len(self.plan_file()["mods"]) == 2 and not app.busy))
        self.assertEqual([bool(m.get("redo")) for m in self.plan_file()["mods"]].count(True), 1)

    def test_one_whose_download_is_gone(self):
        app, root = self.start()
        for file in self.downloads.glob("Fences*"):
            file.unlink()
        app.redo_mod(self.fences)
        self.assertIn("downloads folder", self.boxes[-1][1][1])
        self.assertFalse((self.downloads / mo2addon.PLAN_FILE).exists())


if __name__ == "__main__":
    unittest.main()
