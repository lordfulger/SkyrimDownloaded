"""The MO2 add-on: a newer version takes the old one's place (no second mod, no question)."""

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

from skyrimdl import mo2addon
from tests import test_mo2addon as base


class Mod(base.FakeMod):
    def __init__(self, name, archive, folder):
        super().__init__(name, archive)
        self.folder = folder

    def absolutePath(self):
        return str(self.folder)


class Button:
    def __init__(self, press):
        self.click = press


class Exists:
    """MO2's "Mod Exists" box (QueryOverwriteDialog)."""

    def __init__(self):
        self.pressed = None

    def metaObject(self):
        return types.SimpleNamespace(className=lambda: "QueryOverwriteDialog")

    def findChild(self, kind, name):
        return Button(lambda: setattr(self, "pressed", name))


class Organizer(base.FakeOrganizer):
    """Installs over an existing mod the way MO2 does: it asks first."""
    plugin = tool = None
    brings = ()

    def __init__(self, downloads, mods=()):
        super().__init__(downloads, mods)
        self.boxes = []
        self.states = {}

    def installMod(self, path, name):
        if name in self.list.mods:
            box = Exists()
            self.boxes.append((name, box))
            self.plugin.QApplication = types.SimpleNamespace(activeModalWidget=lambda: box)
            self.tool._press_ok()
            self.plugin.QApplication = types.SimpleNamespace(activeModalWidget=lambda: None)
            self.installed.append(Path(path).name)
            if box.pressed != "replaceBtn":
                return None
            mod = self.list.mods[name]
            mod._archive = str(path)
            for file in mod.folder.iterdir():
                if file.name != "meta.ini":
                    file.unlink()
        else:
            self.installed.append(Path(path).name)
            folder = self.downloads.parent / "mods" / name
            folder.mkdir(parents=True)
            mod = self.list.mods[name] = Mod(name, str(path), folder)
            self.list.order.append(name)
        for file in self.brings:
            (mod.folder / file).write_text("x")
        return mod

    def pluginList(self):
        return types.SimpleNamespace(state=lambda n: self.states.get(n, 0), setState=self.states.__setitem__)


class ReplaceTests(unittest.TestCase):
    def setUp(self):
        sys.modules["mobase"] = base.fake_mobase()
        self.addCleanup(sys.modules.pop, "mobase", None)
        self.plugin = types.ModuleType("SkyrimDownloaded")
        exec(compile(mo2addon.PLUGIN_SOURCE, "SkyrimDownloaded.py", "exec"), self.plugin.__dict__)
        self.plugin.QMessageBox = type("QMessageBox", (), {})
        self.plugin.QPushButton = type("QPushButton", (), {})
        self.tmp = Path(tempfile.mkdtemp())
        self.downloads = self.tmp / "downloads"
        self.downloads.mkdir()

    def archive(self, name, mod_id, file_id):
        (self.downloads / name).write_bytes(b"x")
        (self.downloads / (name + ".meta")).write_text(f"[General]\nmodID={mod_id}\nfileID={file_id}\n")

    def mod(self, name, mod_id, file_id, archive="", files=("a.nif",)):
        folder = self.tmp / "mods" / name
        folder.mkdir(parents=True)
        installed = (f"[installedFiles]\n1\\modid={mod_id}\n1\\fileid={file_id}\nsize=1\n" if file_id else "")
        (folder / "meta.ini").write_text(f"[General]\nmodid={mod_id}\ninstallationFile={archive}\n{installed}")
        for file in files:
            (folder / file).write_text("old")
        return Mod(name, archive, folder)

    def go(self, entries, mods, active=(), brings=(), listed=None, **settings):
        """One round of the add-on. entries: (name, mod id, file id, archive, replaces)."""
        plan = [dict({"name": n, "mod_id": m, "file_id": f, "file": n, "archive": a, "separator": "S"},
                     **({"replaces": r} if r else {})) for n, m, f, a, r in entries]
        for entry in plan:
            self.archive(entry["archive"], entry["mod_id"], entry["file_id"])
        (self.downloads / mo2addon.PLAN_FILE).write_text(json.dumps(
            {"format": 1, "id": "1", "auto_install": True, "status": str(self.tmp / "s.json"), "mods": plan,
             **({"listed": listed} if listed else {})}))
        org = Organizer(self.downloads, mods)
        org.settings.update(settings)
        org.brings = brings
        org.list.active = set(active)
        org.list.state = lambda name: 2 if name in org.list.active else 0
        tool = self.plugin.createPlugins()[0]
        tool.init(org)
        org.plugin, org.tool = self.plugin, tool
        self.reports = []
        tool._report = self.reports.append
        tool._ask = lambda text: True
        tool._poll()
        tool._poll()            # what needs you comes after the rest
        self.tool = tool
        return org

    def pressed(self, org):
        return [(name, box.pressed) for name, box in org.boxes]

    def test_an_update_replaces_the_older_version_where_it_is(self):
        old = self.mod("Lux - Main v1", 50, 501, "Lux-1.7z")
        other = self.mod("Mine", 7, 70, "Mine.7z")
        org = self.go([("Lux - Main v2", 50, 502, "Lux-2.7z", [500, 501])], [old, other], active=["Lux - Main v1"])
        self.assertEqual(self.pressed(org), [("Lux - Main v1", "replaceBtn")])
        self.assertEqual([n for n in org.list.order if not n.endswith("_separator")], ["Lux - Main v1", "Mine"])
        self.assertEqual(org.list.order[0], "Lux - Main v1")                # not moved
        self.assertEqual(old.installationFile(), str(self.downloads / "Lux-2.7z"))
        self.assertEqual(org.list.active, {"Lux - Main v1"})
        self.assertEqual(self.reports[0]["replaced"], ["Lux - Main v1"])

    def test_an_update_of_a_mod_you_switched_off_stays_off(self):
        org = self.go([("Lux", 50, 502, "Lux-2.7z", [501])], [self.mod("Lux", 50, 501)])
        self.assertEqual(self.pressed(org), [("Lux", "replaceBtn")])
        self.assertEqual(org.list.active, set())

    def test_a_plugin_new_in_the_update_is_switched_on(self):
        # MO2 switches a mod's plugins on when the mod is switched on; this one already is.
        old = self.mod("Lux", 50, 501, files=("Lux.esp",))
        org = self.go([("Lux", 50, 502, "Lux-2.7z", [501])], [old], active=["Lux"],
                      brings=("Lux.esp", "Lux - Extra.esp", "readme.txt"))
        org.states.update({"Lux.esp": 1, "Lux - Extra.esp": 1})
        self.tool._poll()
        self.assertEqual(org.states, {"Lux.esp": 1, "Lux - Extra.esp": 2})      # yours stays as you had it

    def test_a_mod_that_doesnt_say_its_file_is_known_by_its_archive(self):
        # MO2 doesn't always write the file id into a mod's meta.ini (23 of 32 on a real setup).
        self.archive("Lux-1.7z", 50, 501)
        old = self.mod("Lux v1", 50, 0, "C:/MO2/downloads/Lux-1.7z")
        org = self.go([("Lux v2", 50, 502, "Lux-2.7z", [501])], [old], active=["Lux v1"])
        self.assertEqual(self.pressed(org), [("Lux v1", "replaceBtn")])

    def test_an_earlier_upload_your_list_picks_is_named(self):
        # Two uploads of one version: the list picks the first, the second is installed.
        org = self.go([("Swapper", 50, 400, "Swapper-a.7z", None)], [self.mod("Swapper", 50, 501)], active=["Swapper"])
        self.assertEqual(self.pressed(org), [("Swapper", "replaceBtn")])
        self.assertEqual(self.reports[0]["earlier"], ["Swapper"])

    def test_the_same_mod_page_under_that_name_is_replaced(self):
        # An update from before the app told which file replaces which, or an install cut short.
        org = self.go([("Lux", 50, 502, "Lux-2.7z", None)], [self.mod("Lux", 50, 501)], active=["Lux"])
        self.assertEqual(self.pressed(org), [("Lux", "replaceBtn")])

    def test_an_empty_leftover_is_replaced_and_switched_on(self):
        org = self.go([("Lux", 50, 502, "Lux-2.7z", None)], [self.mod("Lux", 0, 0, files=())])
        self.assertEqual(self.pressed(org), [("Lux", "replaceBtn")])
        self.assertEqual(org.list.active, {"Lux"})

    def test_another_mod_of_that_name_is_yours_to_decide(self):
        org = self.go([("Lux", 50, 502, "Lux-2.7z", None)], [self.mod("Lux", 99, 990)])
        self.assertEqual(self.pressed(org), [("Lux", None)])

    def test_a_mod_of_your_own_making_is_yours_to_decide(self):
        org = self.go([("Lux", 50, 502, "Lux-2.7z", None)], [self.mod("Lux", 0, 0, files=("mine.esp",))])
        self.assertEqual(self.pressed(org), [("Lux", None)])

    def test_another_file_the_list_also_installs_isnt_replaced(self):
        main = self.mod("Lux", 50, 501, str(self.downloads / "Lux-main.7z"))
        org = self.go([("Lux - Main", 50, 501, "Lux-main.7z", None), ("Lux", 50, 777, "Lux-patch.7z", None)], [main])
        self.assertEqual(self.pressed(org), [("Lux", None)])

    def test_an_update_by_itself_still_knows_the_rest_of_the_list(self):
        main = self.mod("Lux", 50, 501)
        org = self.go([("Lux", 50, 777, "Lux-patch.7z", None)], [main],
                      listed=[{"mod_id": 50, "file_id": 501, "archive": "a"}, {"mod_id": 50, "file_id": 777, "archive": "b"}])
        self.assertEqual(self.pressed(org), [("Lux", None)])

    def test_it_can_be_switched_off(self):
        org = self.go([("Lux v2", 50, 502, "Lux-2.7z", [501])], [self.mod("Lux", 50, 501)], replace_older=False)
        self.assertEqual(self.pressed(org), [])
        self.assertIn("Lux v2", org.list.mods)
        org = self.go([("Lux", 50, 502, "Lux-2.7z", [501])], [self.mod("Lux B", 50, 501), org.list.mods["Lux v2"]],
                      replace_older=False)
        self.assertEqual(self.pressed(org), [])

    def test_the_box_is_left_alone_when_you_install_something_yourself(self):
        org = self.go([("Lux", 50, 502, "Lux-2.7z", [501])], [self.mod("Lux", 50, 501)], active=["Lux"])
        box = Exists()
        self.plugin.QApplication = types.SimpleNamespace(activeModalWidget=lambda: box)
        self.tool._press_ok()
        self.assertIsNone(box.pressed)
        self.assertEqual(len(org.boxes), 1)

    def test_an_older_version_still_installed_beside_it_is_named(self):
        new = self.mod("Lux v2", 50, 502, str(self.downloads / "Lux-2.7z"))
        self.go([("Lux v2", 50, 502, "Lux-2.7z", [501]), ("New", 60, 601, "New.7z", None)],
                [self.mod("Lux v1", 50, 501), new])
        self.assertEqual(self.reports[0]["doubles"], ["Lux v1"])


if __name__ == "__main__":
    unittest.main()
