"""The MO2 add-on sets an archive's data folder itself: a third plugin, an installer MO2 asks
after its Quick Install and before the windows where you would do it by hand."""

import sys
import tempfile
import types
import unittest
from pathlib import Path

from skyrimdl import mo2addon
from tests.test_addon_options import Manager, Organizer, Tree
from tests.test_fomod import KNOWN
from tests.test_mo2addon import fake_mobase

LOOSE = ["Read me.docx", "My Mod v2/meshes/a.nif", "My Mod v2/My Mod.esp", "My Mod v2/notes.txt"]
SKSE = ["skse64_loader.exe", "skse64_1_6_1170.dll", "skse64_readme.txt", "Data/Scripts/a.pex",
        "Data/Scripts/Source/a.psc", "src/skse64/a.cpp"]
BAIN = ["00 Core/Mod.esp", "00 Core/meshes/a.nif", "10 Immersive Armors Patch/Mod - IA.esp",
        "10 Immersive Armors Patch/meshes/a.nif", "20 Other Patch/Mod - Other.esp", "Docs/readme.txt"]


class DataFolderTests(unittest.TestCase):
    def setUp(self):
        sys.modules["mobase"] = self.mobase = fake_mobase()
        self.addCleanup(sys.modules.pop, "mobase", None)
        self.plugin = types.ModuleType("SkyrimDownloaded")
        exec(compile(mo2addon.PLUGIN_SOURCE, "SkyrimDownloaded.py", "exec"), self.plugin.__dict__)
        self.addCleanup(lambda: [sys.modules.pop(k) for k in list(sys.modules)
                                 if k.startswith("skyrimdownloaded_parts")])
        self.tmp = Path(tempfile.mkdtemp())
        self.tool, self.options, self.data = self.plugin.createPlugins()
        self.organizer = Organizer()
        self.data.init(self.organizer)

    def running(self, options=False, setup=None, **more):
        plan = dict({"id": "1", "status": str(self.tmp / "mo2-installing.json")}, **more)
        if options:
            plan.update(options=True, known=KNOWN, setup=setup or {})
        self.plugin.start_picking(self.organizer, plan)
        self.addCleanup(self.plugin.stop_picking)
        return self.plugin.PICKING

    def install(self, files, nexus_id=0, name="Mod"):
        tree = Tree(files=files)
        self.data.manager = Manager(self.tmp, {})
        self.assertTrue(self.data.isArchiveSupported(tree))
        return self.data.install(self.mobase.GuessedString(name), tree, "1.0", nexus_id)

    def test_it_is_asked_after_quick_install_and_before_the_windows(self):
        self.assertLess(self.data.priority(), 50)          # MO2's Quick Install: archives that need nothing
        self.assertGreater(self.data.priority(), 40)       # MO2's BAIN window, and the manual one at 0
        self.assertFalse(self.data.isManualInstaller())

    def test_only_during_this_add_on_s_own_run(self):
        tree = Tree(files=LOOSE)
        self.assertFalse(self.data.isArchiveSupported(tree))            # you, installing by hand
        self.running()                                                  # any method, also the original way
        self.assertTrue(self.data.isArchiveSupported(tree))
        self.plugin.stop_picking()
        self.assertFalse(self.data.isArchiveSupported(tree))

    def test_it_can_be_switched_off_in_mo2(self):
        self.organizer.settings["data_folder"] = False
        self.running()
        self.assertFalse(self.data.isArchiveSupported(Tree(files=LOOSE)))

    def test_the_one_folder_that_looks_like_data_becomes_the_mod(self):
        picking = self.running()
        new = self.install(LOOSE)
        self.assertEqual(new.laid(), {"meshes/a.nif": "My Mod v2/meshes/a.nif", "My Mod.esp": "My Mod v2/My Mod.esp",
                                      "notes.txt": "My Mod v2/notes.txt"})
        note = picking["notes"][-1]
        self.assertEqual((note["mod"], note["how"], note["where"], note["left"]), ("Mod", "data", "My Mod v2", []))

    def test_files_for_the_game_folder_are_left_out_and_named(self):
        picking = self.running()
        new = self.install(SKSE, name="SKSE64")
        self.assertEqual(sorted(new.laid()), ["Scripts/Source/a.psc", "Scripts/a.pex"])
        self.assertEqual(picking["notes"][-1]["left"], ["skse64_1_6_1170.dll", "skse64_loader.exe", "src/skse64/a.cpp"])
        log = (self.tmp / "mo2-options.txt").read_text(encoding="utf-8")
        self.assertIn("SKSE64", log)
        self.assertIn("data folder: Data", log)
        self.assertIn("skse64_loader.exe", log)
        self.assertIn("game folder", log)

    def test_other_files_beside_a_folder_not_called_data_are_your_call(self):
        # A DLL next to "source/scripts" is more likely the mod itself than something for the
        # game folder: only beside a folder named Data is that clear.
        picking = self.running()
        result = self.install(["Plugin.dll", "Plugin.pdb", "source/scripts/x.psc"])
        self.assertEqual(result, self.mobase.InstallResult.NOT_ATTEMPTED)
        self.assertEqual(picking["notes"][-1]["how"], "window")
        self.assertIn("Plugin.dll", picking["notes"][-1]["why"])

    def test_the_game_s_name_for_the_data_folder_is_used(self):
        self.organizer.managedGame = lambda: types.SimpleNamespace(
            dataDirectory=lambda: types.SimpleNamespace(dirName=lambda: "Data Files"))
        self.running()
        self.assertEqual(self.install(SKSE), self.mobase.InstallResult.NOT_ATTEMPTED)
        new = self.install([f.replace("Data/", "data files/") for f in SKSE])
        self.assertEqual(sorted(new.laid()), ["Scripts/Source/a.psc", "Scripts/a.pex"])

    def test_it_looks_as_deep_as_it_takes(self):
        self.running()
        new = self.install(["docs/readme.txt", "A/B/textures/x.dds", "A/notes.txt"])
        self.assertEqual(new.laid(), {"textures/x.dds": "A/B/textures/x.dds"})

    def test_archives_that_are_none_of_its_business(self):
        self.running()
        for files in (["meshes/a.nif", "Mod.esp"],                       # fine as it is: Quick Install's
                      ["MyPlugin.dll", "MyPlugin.toml"],                 # nothing looks like data: your call
                      ["fomod/ModuleConfig.xml", "Core/meshes/a.nif"],   # an installer: not this one's
                      ["Main/meshes/a.nif", "Optional/textures/b.dds"],  # a choice, and no one to make it
                      ["A/meshes/a.nif", "B/C/textures/b.dds"]):         # ...nor a set of packages
            self.assertFalse(self.data.isArchiveSupported(Tree(files=files)), files)

    def test_packages_the_core_and_what_goes_with_the_list(self):
        picking = self.running(options=True)
        new = self.install(BAIN)
        self.assertEqual(new.laid(), {"Mod.esp": "00 Core/Mod.esp", "Mod - IA.esp": "10 Immersive Armors Patch/Mod - IA.esp",
                                      "meshes/a.nif": "10 Immersive Armors Patch/meshes/a.nif"})   # the later one wins
        note = picking["notes"][-1]
        self.assertEqual((note["how"], note["patches"]), ("packages", 1))
        self.assertEqual(len(note["unsure"]), 1)                        # "20 Other Patch": left out, as MO2's window has it
        log = (self.tmp / "mo2-options.txt").read_text(encoding="utf-8")
        self.assertIn("00 Core", log)
        self.assertIn("10 Immersive Armors Patch", log)
        self.assertIn("20 Other Patch", log)

    def test_packages_in_assisted_go_to_mo2_s_window_when_one_isnt_clear(self):
        picking = self.running(options=True, setup={"when_unsure": "ask"})
        self.assertEqual(self.install(BAIN), self.mobase.InstallResult.NOT_ATTEMPTED)
        self.assertIn("20 Other Patch", picking["notes"][-1]["why"])
        clear = [f for f in BAIN if not f.startswith("20 ")]
        self.assertIsInstance(self.install(clear), Tree)

    def test_packages_without_a_core_go_to_mo2_s_window(self):
        picking = self.running(options=True)
        result = self.install(["Textures 2K/textures/a.dds", "Textures 4K/textures/a.dds"])
        self.assertEqual(result, self.mobase.InstallResult.NOT_ATTEMPTED)
        self.assertEqual(picking["notes"][-1]["how"], "window")

    def test_the_mod_s_own_name_is_no_reason_to_tick_a_package(self):
        self.running(options=True)
        new = self.install(BAIN, nexus_id=100)          # this is Immersive Armors itself
        self.assertEqual(sorted(new.laid()), ["Mod.esp", "meshes/a.nif"])

    def test_anything_going_wrong_goes_to_mo2_s_window(self):
        picking = self.running()
        self.plugin._data_folders = lambda *a, **k: 1 / 0
        self.assertFalse(self.data.isArchiveSupported(Tree(files=LOOSE)))
        del self.plugin._data_folders
        exec("def _data_folders(tree, valid, deep=8):\n    return [('x', None)]", self.plugin.__dict__)
        self.assertEqual(self.data.install(self.mobase.GuessedString("Mod"), Tree(files=LOOSE), "1", 0),
                         self.mobase.InstallResult.NOT_ATTEMPTED)
        self.assertEqual(picking["notes"][-1]["how"], "window")

    def test_an_mo2_without_the_game_s_rule_leaves_it_alone(self):
        self.organizer.gameFeatures = lambda: types.SimpleNamespace(gameFeature=lambda kind: None)
        self.running()
        self.assertFalse(self.data.isArchiveSupported(Tree(files=LOOSE)))


if __name__ == "__main__":
    unittest.main()
