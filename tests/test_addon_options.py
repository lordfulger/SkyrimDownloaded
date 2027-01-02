"""The MO2 add-on picks a mod's installer options itself: a second plugin, an installer that
MO2 asks before its own FOMOD window."""

import json
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path

from skyrimdl import mo2addon
from tests.test_fomod import KNOWN, file_dep, folder, group, option, step, steps, when, xml
from tests.test_mo2addon import fake_mobase


class Entry:
    """A file in an archive, as MO2 shows it to an installer."""

    def __init__(self, name, parent=None, source=None):
        self._name, self._parent, self.source = name, parent, source

    def name(self):
        return self._name

    def parent(self):
        return self._parent

    def isDir(self):
        return isinstance(self, Tree)

    def isFile(self):
        return not self.isDir()


def _split(path):
    return [p for p in re.split(r"[\\/]+", path) if p]


class Tree(Entry):
    def __init__(self, name="", parent=None, files=()):
        super().__init__(name, parent)
        self.children = []
        for path in files:
            parts = _split(path)
            if path.endswith("/"):
                self.addDirectory(path)
            else:
                self._dir(parts[:-1]).children.append(Entry(parts[-1], None, source=path))

    def __iter__(self):
        return iter(self.children)

    def __len__(self):
        return len(self.children)

    def __getitem__(self, i):
        return self.children[i]

    def _child(self, name):
        return next((c for c in self.children if c.name().lower() == name.lower()), None)

    def _dir(self, parts):
        tree = self
        for part in parts:
            child = tree._child(part)
            if child is None:
                child = Tree(part, tree)
                tree.children.append(child)
            elif not child.isDir():
                return None
            tree = child
        return tree

    def addDirectory(self, path):
        return self._dir(_split(path))

    def find(self, path, type=None):
        entry = self
        for part in _split(path):
            entry = entry._child(part) if entry is not None and entry.isDir() else None
        return entry if _split(path) else None

    def exists(self, path, type=None):
        return self.find(path) is not None

    def createOrphanTree(self, name=""):
        return Tree(name)

    def copy(self, entry, path="", insert_policy=None):
        assert entry.isFile(), "the add-on copies file by file"
        parts = _split(path)
        name = entry.name() if (not path or path.endswith(("/", "\\"))) else parts.pop()
        tree = self._dir(parts)
        if tree is None:
            raise RuntimeError("copy failed")
        old = tree._child(name)
        if old is not None:
            if old.isDir() or insert_policy != sys.modules["mobase"].IFileTree.InsertPolicy.REPLACE:
                raise RuntimeError("copy failed")
            tree.children.remove(old)
        clone = Entry(name, tree, entry.source)
        tree.children.append(clone)
        return clone

    def walk(self, callback, sep="\\"):
        stack = [("", c) for c in reversed(self.children)]
        while stack:
            path, entry = stack.pop()
            callback(path, entry)
            if entry.isDir():
                stack += [(path + entry.name() + sep, c) for c in reversed(entry.children)]

    def laid(self):
        """{where it ends up: where it came from in the archive}."""
        out = {}
        self.walk(lambda path, e: out.update({(path + e.name()).replace("\\", "/"): e.source})
                  if e.isFile() else None)
        return out


class Manager:
    """MO2's side of an install: unpacks a file of the archive for the installer."""

    def __init__(self, tmp, contents):
        self.tmp, self.contents, self.asked = tmp, contents, []

    def extractFile(self, entry, silent=False):
        self.asked.append(entry.source)
        if entry.source not in self.contents:
            return ""
        path = self.tmp / f"extracted-{len(self.asked)}.xml"
        path.write_bytes(self.contents[entry.source])
        return str(path)


class Plugins:
    def __init__(self, active=()):
        self.active = {a.lower() for a in active}

    def state(self, name):
        state = sys.modules["mobase"].PluginState
        return state.ACTIVE if name.lower() in self.active else state.MISSING


class Checker:
    """The game's own rule for "this folder looks like a Data folder" (as MO2 has it for Skyrim)."""
    FOLDERS = {"fonts", "interface", "menus", "meshes", "music", "scripts", "shaders", "sound", "strings",
               "textures", "trees", "video", "facegen", "materials", "skse", "tools", "mcm", "calientetools",
               "netscriptframework", "shadersfx"}
    FILES = (".esp", ".esm", ".esl", ".bsa", ".ba2", ".modgroups", ".ini")

    def dataLooksValid(self, tree):
        check = sys.modules["mobase"].ModDataChecker.CheckReturn
        for entry in tree:
            if entry.name().lower() in self.FOLDERS if entry.isDir() else entry.name().lower().endswith(self.FILES):
                return check.VALID
        return check.INVALID


class Organizer:
    def __init__(self, active=(), settings=None):
        self.plugins, self.settings = Plugins(active), settings or {}

    def gameFeatures(self):
        return types.SimpleNamespace(gameFeature=lambda kind: Checker())

    def pluginList(self):
        return self.plugins

    def pluginSetting(self, plugin, key):
        return self.settings.get(key, True)

    def findFiles(self, path, check):
        return [f for f in ("SKSE/Plugins/Installed.dll",) if f.startswith(str(path).replace("\\", "/"))
                and check(f)]


PATCHES = xml('<requiredInstallFiles>' + folder("Core") + '</requiredInstallFiles>' + steps(step(
    "Patches", group("Patches", "SelectAny",
                     option("Immersive Armors", folder("Patches\\IA", ""),
                            patterns=when(file_dep("Hothtrooper44_ArmorCompilation.esp"), "Recommended")),
                     option("Other", folder("Patches\\Other", ""), patterns=when(file_dep("Other.esp"),
                                                                                  "Recommended"))),
    group("Look", "SelectExactlyOne", option("Red", folder("Red", "textures")),
          option("Blue", folder("Blue", "textures"))))))
FILES = ["fomod/ModuleConfig.xml", "fomod/info.xml", "fomod/images/a.png", "Core/Mod.esp", "Core/meshes/m.nif",
         "Patches/IA/Mod - IA.esp", "Patches/Other/Mod - Other.esp", "Red/c.dds", "Blue/c.dds", "readme.txt"]


class OptionsTests(unittest.TestCase):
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
        self.options.init(self.organizer)

    def picking(self, known=KNOWN, setup=None, **more):
        plan = dict({"id": "1", "options": True, "known": known, "setup": setup or {},
                     "status": str(self.tmp / "mo2-installing.json")}, **more)
        self.plugin.start_picking(self.organizer, plan)
        self.addCleanup(self.plugin.stop_picking)
        return self.plugin.PICKING

    def install(self, files=FILES, data=PATCHES, where="fomod/ModuleConfig.xml", nexus_id=0, name="Mod"):
        tree = Tree(files=files)
        self.options.manager = Manager(self.tmp, {where: data})
        self.assertTrue(self.options.isArchiveSupported(tree))
        return self.options.install(self.mobase.GuessedString(name), tree, "1.0", nexus_id)

    def test_the_add_on_is_three_plugins_and_still_loads(self):
        self.assertEqual([type(p).__name__ for p in self.plugin.createPlugins()],
                         ["SkyrimDownloadedInstaller", "SkyrimDownloadedOptions", "SkyrimDownloadedDataFolder"])
        self.assertEqual(len({p.name() for p in self.plugin.createPlugins()}), 3)
        self.assertGreater(self.options.priority(), 120)      # asked before MO2's FOMOD and BAIN installers
        self.assertLess(self.options.priority(), 1000)        # after the one that unwraps an archive in an archive
        self.assertFalse(self.options.isManualInstaller())
        self.assertNotEqual(self.options.name(), self.tool.name())

    def test_an_mo2_too_old_for_it_still_gets_the_tool(self):
        del self.mobase.IPluginInstallerSimple
        old = types.ModuleType("SkyrimDownloaded")
        exec(compile(mo2addon.PLUGIN_SOURCE, "SkyrimDownloaded.py", "exec"), old.__dict__)
        self.assertEqual([type(p).__name__ for p in old.createPlugins()], ["SkyrimDownloadedInstaller"])

    def test_rules_that_dont_load_leave_installers_to_mo2_and_say_so(self):
        broken = types.ModuleType("SkyrimDownloaded")
        source = mo2addon.PLUGIN_SOURCE.replace("import xml.etree.ElementTree as ET", "import no_such_module as ET")
        self.assertNotEqual(source, mo2addon.PLUGIN_SOURCE)
        exec(compile(source, "SkyrimDownloaded.py", "exec"), broken.__dict__)
        self.assertEqual([type(p).__name__ for p in broken.createPlugins()],
                         ["SkyrimDownloadedInstaller", "SkyrimDownloadedDataFolder"])
        broken.start_picking(self.organizer, {"id": "1", "options": True})
        self.assertFalse(broken.PICKING["on"])
        self.assertIn("no_such_module", broken.PARTS_ERROR)

    def test_it_keeps_out_of_installs_that_arent_this_add_on_s(self):
        tree = Tree(files=FILES)
        self.assertFalse(self.options.isArchiveSupported(tree))            # you, installing by hand
        self.picking()
        self.assertTrue(self.options.isArchiveSupported(tree))
        self.assertFalse(self.options.isArchiveSupported(Tree(files=["Mod.esp", "meshes/m.nif"])))   # no installer
        self.plugin.stop_picking()
        self.assertFalse(self.options.isArchiveSupported(tree))

    def test_a_wizard_archive_stays_with_mo2_s_wizard_when_that_is_preferred(self):
        tree = Tree(files=FILES + ["wizard.txt"])
        self.picking()
        self.assertTrue(self.options.isArchiveSupported(tree))        # MO2's default: the FOMOD goes first
        self.organizer.settings["prefer_fomod"] = False               # ...unless you told MO2 otherwise
        self.assertFalse(self.options.isArchiveSupported(tree))
        self.assertTrue(self.options.isArchiveSupported(Tree(files=FILES)))

    def test_the_files_end_up_where_mo2_s_installer_puts_them(self):
        picking = self.picking()
        new = self.install()
        self.assertIsInstance(new, Tree)
        self.assertEqual(new.laid(), {"Mod.esp": "Core/Mod.esp", "meshes/m.nif": "Core/meshes/m.nif",
                                      "Mod - IA.esp": "Patches/IA/Mod - IA.esp", "textures/c.dds": "Red/c.dds"})
        note = picking["notes"][-1]
        self.assertEqual((note["mod"], note["how"], note["patches"]), ("Mod", "picked", 1))
        self.assertEqual(len(note["unsure"]), 1)              # red or blue: the author's default
        log = (self.tmp / "mo2-options.txt").read_text(encoding="utf-8")
        self.assertIn("Mod", log)
        self.assertIn("Patches > Patches: Immersive Armors", log)
        self.assertIn("Look", log)
        # and for good, for the app's Unsure choices
        kept = json.loads((self.tmp / mo2addon.TICKED_FILE).read_text(encoding="utf-8"))
        self.assertEqual((kept["mod"], kept["ticked"]["Patches > Patches"]), ("Mod", ["Immersive Armors"]))

    def test_one_left_to_mo2_s_window_is_written_down_too(self):
        self.picking()
        self.install()
        self.install(data=b"<config><broken")
        lines = (self.tmp / mo2addon.TICKED_FILE).read_text(encoding="utf-8").splitlines()
        self.assertEqual([("ticked" in json.loads(line)) for line in lines], [True, False])

    def test_plugins_active_in_mo2_count_too(self):
        self.organizer.plugins = Plugins(["Other.esp"])
        self.picking(known=[])
        self.assertIn("Mod - Other.esp", self.install().laid())

    def test_everything_inside_one_folder(self):
        self.picking()
        new = self.install(files=["My Mod 1.2/" + f for f in FILES], where="My Mod 1.2/fomod/ModuleConfig.xml")
        self.assertEqual(new.laid()["Mod - IA.esp"], "My Mod 1.2/Patches/IA/Mod - IA.esp")

    def test_what_it_cant_decide_goes_to_mo2_s_window(self):
        picking = self.picking()
        result = self.install(data=b"<config><broken")
        self.assertEqual(result, self.mobase.InstallResult.NOT_ATTEMPTED)
        self.assertEqual(picking["notes"][-1]["how"], "window")
        self.assertIn("can't be read", picking["notes"][-1]["why"])

    def test_a_file_the_archive_lacks_goes_to_mo2_s_window(self):
        picking = self.picking()
        result = self.install(files=[f for f in FILES if not f.startswith("Core/")])
        self.assertEqual(result, self.mobase.InstallResult.NOT_ATTEMPTED)
        self.assertIn("Core", picking["notes"][-1]["why"])

    def test_anything_going_wrong_goes_to_mo2_s_window(self):
        picking = self.picking()
        self.plugin.parts.fomod.choose = lambda *a, **k: 1 / 0
        self.assertEqual(self.install(), self.mobase.InstallResult.NOT_ATTEMPTED)
        self.assertIn("ZeroDivisionError", picking["notes"][-1]["why"])

    def test_assisted_shows_the_window_when_it_isnt_sure(self):
        picking = self.picking(setup={"when_unsure": "ask"})
        self.assertEqual(self.install(), self.mobase.InstallResult.NOT_ATTEMPTED)     # red or blue?
        self.assertIn("Look", picking["notes"][-1]["why"])
        sure = xml(steps(step("S", group("Patches", "SelectAny", option("Immersive Armors", folder("Core"))))))
        self.assertIsInstance(self.install(data=sure), Tree)

    def test_your_earlier_answer_is_used(self):
        answers = {"7": {"Patches > Look": {"picked": ["Blue"], "of": ["Red", "Blue"]}}}
        picking = self.picking(setup={"when_unsure": "ask"}, answers=answers)
        self.assertEqual(self.install(nexus_id=7).laid()["textures/c.dds"], "Blue/c.dds")
        self.assertEqual(picking["notes"][-1]["unsure"], [])
        self.assertEqual(self.install(nexus_id=8), self.mobase.InstallResult.NOT_ATTEMPTED)     # another mod

    def test_switched_off_in_mo2_or_not_asked_for(self):
        self.organizer.settings["pick_options"] = False
        self.picking()
        self.assertFalse(self.options.isArchiveSupported(Tree(files=FILES)))
        self.organizer.settings["pick_options"] = True
        self.plugin.stop_picking()
        self.picking(options=False)
        self.assertFalse(self.options.isArchiveSupported(Tree(files=FILES)))

    def test_the_mod_s_own_name_ticks_nothing(self):
        own = xml(steps(step("S", group("Patches", "SelectAny", option("Immersive Armors", folder("Core"))))))
        picking = self.picking()
        # ...and an installer that would then leave nothing at all is one for MO2's window
        self.assertEqual(self.install(data=own, nexus_id=100), self.mobase.InstallResult.NOT_ATTEMPTED)
        self.assertIn("nothing", picking["notes"][-1]["why"])
        self.assertNotEqual(self.install(data=own, nexus_id=5).laid(), {})

    STATUE = xml(steps(step("S", group("Statue", "SelectAtMostOne", option("HD", folder("Red")),
                                       option("HD Cape", folder("Blue"))))))

    def test_an_installer_that_would_leave_nothing_gets_its_first_choice(self):
        picking = self.picking()
        self.assertEqual(self.install(data=self.STATUE).laid(), {"c.dds": "Red/c.dds"})
        self.assertEqual(len(picking["notes"][-1]["unsure"]), 1)

    def test_in_assisted_that_first_choice_is_yours(self):
        self.picking(setup={"when_unsure": "ask"})
        self.assertEqual(self.install(data=self.STATUE), self.mobase.InstallResult.NOT_ATTEMPTED)

    def test_the_game_s_version_is_read_the_way_mo2_s_installer_reads_it(self):
        class Version:
            def canonicalString(self):
                return "1.6.1170.0"

            def __str__(self):
                return "<VersionInfo>"
        self.organizer.managedGame = lambda: types.SimpleNamespace(gameVersion=Version)
        self.assertEqual(self.options._versions()["game"], "1.6.1170.0")

    def test_files_that_arent_plugins_are_looked_for_too(self):
        dll = xml(steps(step("S", group("G", "SelectAny",
                                        option("A", folder("Red"), patterns=when(
                                            file_dep("SKSE\\Plugins\\Installed.dll"), "Recommended")),
                                        option("B", folder("Blue"), patterns=when(
                                            file_dep("SKSE\\Plugins\\Absent.dll"), "Recommended"))))))
        self.picking(known=[])
        self.assertEqual(self.install(data=dll).laid(), {"c.dds": "Red/c.dds"})


class PartsTests(unittest.TestCase):
    def test_the_add_on_carries_the_app_s_own_rules(self):
        from skyrimdl import addonparts
        folder_ = Path(mo2addon.__file__).parent
        for name in ("setup", "gameversion", "decide", "fomod"):
            self.assertEqual(addonparts.PARTS[name], (folder_ / f"{name}.py").read_text(encoding="utf-8"),
                             f"{name}.py changed: run  python tools/pack_addon.py")
        compile(mo2addon.PLUGIN_SOURCE, "SkyrimDownloaded.py", "exec")
        self.assertNotIn("@PARTS@", mo2addon.PLUGIN_SOURCE)


if __name__ == "__main__":
    unittest.main()
