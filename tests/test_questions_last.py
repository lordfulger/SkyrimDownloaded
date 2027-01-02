"""The mods that need you (an installer window, a question) wait until everything else of the
list is installed: one of them doesn't stop the whole list."""

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

from skyrimdl import mo2addon
from tests import test_mo2addon as base
from tests.test_addon_data import BAIN, LOOSE
from tests.test_addon_options import FILES, Manager, Organizer, PATCHES, Tree
from tests.test_fomod import KNOWN


class ListTests(unittest.TestCase):
    """A whole list, in an MO2 where some of its mods show a window."""
    setUp, download_list, auto = base.AddonTests.setUp, base.AddonTests.download_list, base.AddonTests.auto
    still_downloading, arrives = base.AddonTests.still_downloading, base.AddonTests.arrives
    done, job = base.AddonTests.done, base.AddonTests.job
    PT2K, PATCH, SKYUI, USSEP = (base.AddonTests.PT2K, base.AddonTests.PATCH, base.AddonTests.SKYUI,
                                 base.AddonTests.USSEP)

    def asking(self, *windows, **more):
        """MO2 shows a window for these archives, unless the add-on's installers put it off."""
        p, org = self.auto(**more)
        install, self.shown = org.installMod, []

        def with_window(path, name):
            if Path(path).name in windows:
                if self.plugin.PICKING["later"]:
                    self.plugin.PICKING["why"] = "red or blue?"
                    org.installed.append("put off")
                    return None
                self.shown.append(Path(path).name)
            return install(path, name)
        org.installMod = with_window
        return p, org

    def status(self):
        plan = json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())
        return mo2addon.read_status(plan), plan

    def test_everything_else_first_then_the_windows(self):
        p, org = self.asking(self.PT2K, self.SKYUI)
        p._poll()
        self.assertEqual([a for a in org.installed if a != "put off"], [self.PATCH, self.USSEP])
        self.assertEqual((self.shown, self.asked, self.reports, self.done()), ([], [], [], set()))
        self.assertEqual(org.list.active, {"Pretty Textures - USSEP Patch, for real",
                                           "Unofficial Skyrim Special Edition Patch"})
        self.assertEqual(p.check_auto(), "install")
        p._poll()
        self.assertEqual(self.shown, [self.PT2K, self.SKYUI])
        self.assertEqual(len(self.asked), 1)                # said once, before the first window
        self.assertIn("2 mods need you", self.asked[0])
        self.assertIn("Pretty Textures - Pretty Textures 2K (red or blue?)", self.asked[0])
        # and each is where the list has it
        self.assertEqual(org.list.order, ["01 - TEXTURES_separator", "Pretty Textures - Pretty Textures 2K",
                                          "Pretty Textures - USSEP Patch, for real", "02 - INTERFACE_separator",
                                          "SkyUI", "Unofficial Skyrim Special Edition Patch"])
        self.assertEqual(len(self.reports), 1)
        self.assertEqual(len(self.reports[0]["installed"]), 4)
        self.assertEqual(len(self.done()), 1)
        self.assertIsNone(p.check_auto())

    def test_no_leaves_them_out_and_says_so(self):
        p, org = self.asking(self.SKYUI, say=False)
        p._poll()
        p._poll()
        self.assertEqual(self.shown, [])
        self.assertEqual(self.reports[0]["for_later"], ["SkyUI"])
        self.assertEqual(self.reports[0]["failed"], [])
        self.assertEqual(len(self.done()), 1)
        said = []
        del p._report
        self.plugin.QMessageBox = types.SimpleNamespace(information=lambda parent, title, text: said.append(text))
        p._report(self.reports[0])
        self.assertIn("Left for later, they need you: SkyUI", said[0])

    def test_while_it_downloads_a_window_holds_up_nothing(self):
        p, org = self.asking(self.PT2K)
        self.still_downloading(self.USSEP)
        p._poll()
        self.assertEqual([a for a in org.installed if a != "put off"], [self.PATCH, self.SKYUI])
        self.assertIsNone(p.check_auto())               # not tried over and over
        self.assertEqual(self.asked, [])
        self.arrives(self.USSEP)
        p._poll()
        p._poll()
        self.assertEqual(self.shown, [self.PT2K])
        self.assertEqual(len(self.done()), 1)

    def test_a_mod_that_fails_doesnt_stop_it_either(self):
        p, org = self.auto(cancel={self.PT2K})
        p._poll()
        self.assertEqual(self.asked, [])
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])
        p._poll()                                       # once more, with you there
        self.assertEqual(org.installed[4:], [self.PT2K])
        self.assertEqual(len(self.asked), 2)
        self.assertIn("wasn't installed", self.asked[1])
        self.assertEqual(self.reports[0]["failed"], [self.PT2K])

    def test_another_mod_with_that_name_is_a_question_too(self):
        p, org = self.auto()
        org.list.mods["SkyUI"] = base.FakeMod("SkyUI", "somebody-elses.7z")
        org.list.order.append("SkyUI")
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.USSEP])
        p._poll()
        self.assertIn("SkyUI (another mod has that name)", self.asked[0])
        self.assertEqual(org.installed[3:], [self.SKYUI])

    def test_switched_off_in_mo2_every_window_comes_in_its_place(self):
        p, org = self.asking(self.PT2K, questions_last=False)
        p._poll()
        self.assertEqual(self.shown, [self.PT2K])
        self.assertEqual(self.asked, [])
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])

    def test_started_by_hand_it_does_the_same(self):
        p, org = self.asking(self.PT2K)
        path = self.downloads / mo2addon.PLAN_FILE
        path.write_text(json.dumps(dict(json.loads(path.read_text()), auto_install=False)))
        p.display()
        self.assertEqual(self.shown, [])
        self.assertEqual(len(self.asked), 1)            # "Start?"
        p._poll()
        self.assertEqual(self.shown, [self.PT2K])
        self.assertEqual(len(self.reports), 1)
        self.assertIsNone(p.check_auto())

    def test_the_app_says_that_mo2_has_questions(self):
        p, org = self.asking(self.PT2K, self.SKYUI)
        path = self.downloads / mo2addon.PLAN_FILE
        path.write_text(json.dumps(dict(json.loads(path.read_text()), status=str(self.tmp / "s.json"))))
        seen = []
        p._poll()
        p._ask = lambda text: seen.append(self.status()) or True
        p._poll()
        status, plan = seen[0]
        for later in (5, 100000):       # however long you're away
            text = mo2addon.status_text(status, plan, now=status["at"] + later)
            self.assertEqual(text, "MO2: 2 of 4 installed - the last 2 need you: answer the question in MO2")

    def test_boxes_that_would_wait_for_you_are_closed_meanwhile(self):
        p, org = self.auto()
        pressed = []

        class Box:
            StandardButton = types.SimpleNamespace(No="no")
            said = ""

            def text(self):
                return self.said

            def accept(self):
                pressed.append("ok")

            def button(self, which):
                return types.SimpleNamespace(click=lambda: pressed.append(which))
        self.plugin.QMessageBox = Box
        self.plugin.QApplication = types.SimpleNamespace(activeModalWidget=Box)
        texts = ["None of the available installer plugins were able to handle that archive.\nThis is likely",
                 "Something went wrong while installing this mod.",
                 "This mod contains ini tweaks. Do you want to configure them now?"]
        self.plugin.PICKING.update(run=True, later=False)
        self.addCleanup(self.plugin.stop_picking)
        for Box.said in texts:
            p._press_ok()
        self.assertEqual(pressed, [])                   # you're there: yours to read
        self.plugin.PICKING["later"] = True
        for Box.said in texts + ["Anything else?"]:
            p._press_ok()
        self.assertEqual(pressed, ["ok", "ok", "no"])


class InstallerTests(unittest.TestCase):
    """What the add-on's own installers tell MO2 about an archive that needs a window."""

    def setUp(self):
        base.AddonTests.setUp(self)
        self.mobase = sys.modules["mobase"]
        self.addCleanup(lambda: [sys.modules.pop(k) for k in list(sys.modules)
                                 if k.startswith("skyrimdownloaded_parts")])
        self.tmp = Path(tempfile.mkdtemp())
        self.tool, self.options, self.data = self.plugin.createPlugins()
        self.organizer = Organizer()
        self.options.init(self.organizer)
        self.data.init(self.organizer)

    def start(self, later=True, **plan):
        self.plugin.start_picking(self.organizer, dict({"id": "1", "status": str(self.tmp / "s.json")}, **plan), later)
        self.addCleanup(self.plugin.stop_picking)

    def ask(self, files, data=PATCHES):
        """What MO2 gets, asking the two installers the way it does. Between them are its own for
        options, scripts and wizards (Quick Install too: nothing here is one for that)."""
        for installer in (self.options, self.data):
            if installer is self.data and {"fomod/ModuleConfig.xml", "fomod/script.cs", "wizard.txt"} & set(files):
                break
            installer.manager = Manager(self.tmp, {"fomod/ModuleConfig.xml": data})
            tree = Tree(files=files)
            if installer.isArchiveSupported(tree):
                result = installer.install(self.mobase.GuessedString("Mod"), tree, "1.0", 0)
                if result != self.mobase.InstallResult.NOT_ATTEMPTED:
                    return result
        return "MO2's window"

    WINDOWS = {"options, the original way": (FILES, {}),
               "options it isn't sure about": (FILES, {"options": True, "known": KNOWN, "setup": {"when_unsure": "ask"}}),
               "a scripted installer": (["fomod/script.cs", "Data/a.esp"], {}),
               "a BAIN wizard": (["wizard.txt", "00 Core/a.esp"], {}),
               "packages": (BAIN, {}),
               "no data folder to be seen": (["x/y/readme.txt", "x/z/b.txt"], {})}

    def test_a_window_is_put_off(self):
        for what, (files, plan) in self.WINDOWS.items():
            with self.subTest(what):
                self.start(**plan)
                self.assertEqual(self.ask(files), self.mobase.InstallResult.CANCELED)
                self.assertTrue(self.plugin.PICKING["why"])
                self.assertEqual(self.plugin.PICKING["notes"], [])      # noted when it is shown
                self.plugin.stop_picking()

    def test_and_shown_when_its_turn_comes(self):
        for what, (files, plan) in self.WINDOWS.items():
            with self.subTest(what):
                self.start(later=False, **plan)
                self.assertEqual(self.ask(files), "MO2's window")
                self.plugin.stop_picking()

    def test_what_needs_no_window_is_installed_as_ever(self):
        self.start(options=True, known=KNOWN, setup={})
        self.assertIsInstance(self.ask(FILES), Tree)
        self.assertIsInstance(self.ask(LOOSE), Tree)
        self.assertIsInstance(self.ask(BAIN), Tree)

    def test_your_own_installs_are_never_put_off(self):
        self.start()
        self.plugin.stop_picking()
        for files, _ in self.WINDOWS.values():
            self.assertEqual(self.ask(files), "MO2's window")

    def test_a_quick_install_is_left_to_mo2(self):
        self.start()
        tree = Tree(files=["Mod/meshes/a.nif", "Mod/a.esp"])
        self.assertFalse(self.options.isArchiveSupported(tree))


if __name__ == "__main__":
    unittest.main()
