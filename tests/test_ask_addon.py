"""SkyrimDownloaded asks its add-on in MO2 to do something (switch plugins on or off...)."""

import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from skyrimdl import mo2addon
from tests import test_mo2addon as base


class Plugins:
    """MO2's plugin list: what setState does is only kept once the list is saved, which moving
    a plugin does (also to where it is)."""

    def __init__(self, **states):
        self.states = {name.replace("_", "."): state for name, state in states.items()}
        self.saved = dict(self.states)

    def state(self, name):
        return self.states.get(name, 0)

    def setState(self, name, state):
        if name in self.states:
            self.states[name] = state

    def priority(self, name):
        return list(self.states).index(name) if name in self.states else -1

    def setPriority(self, name, place):
        if place != self.priority(name) or place < 0:
            raise AssertionError("moved it")
        self.saved = dict(self.states)
        return True


class AskTests(unittest.TestCase):
    def setUp(self):
        base.AddonTests.setUp(self)
        self.downloads.mkdir()
        self.tmp = Path(tempfile.mkdtemp())
        patch = mock.patch.object(mo2addon, "status_path", lambda: self.tmp / "s.json")
        patch.start()
        self.addCleanup(patch.stop)
        self.org = base.FakeOrganizer(self.downloads, [base.FakeMod("Base", "b.7z"), base.FakeMod("Other", "o.7z")])
        self.plugins = Plugins(A_esp=1, B_esp=2, C_esp=2)
        self.org.pluginList = lambda: self.plugins
        self.p = self.plugin.createPlugins()[0]
        self.p.init(self.org)

    def ask(self, *do):
        return mo2addon.ask_addon(self.downloads, do)

    def test_switches_plugins_and_mods(self):
        asked = self.ask(("mod_on", "Base"), ("plugin_on", "A.esp"), ("plugin_off", "B.esp"))
        self.assertIsNone(mo2addon.addon_did(asked))
        self.p._poll()
        self.assertEqual(self.org.list.active, {"Base"})
        self.assertEqual(self.plugins.states, {"A.esp": 2, "B.esp": 1, "C.esp": 2})
        self.assertEqual(self.plugins.saved, self.plugins.states)       # or the next refresh takes it back
        self.assertEqual(mo2addon.addon_did(asked), {"done": 3, "failed": []})
        self.assertFalse((self.downloads / mo2addon.TODO_FILE).exists())

    def test_puts_a_mod_above_another(self):
        asked = self.ask(("mod_above", "Base", "Other"), ("mod_above", "Base", "Gone"))
        self.p._poll()
        self.assertEqual(self.org.list.order, ["Other", "Base"])        # the later one wins
        self.assertEqual(mo2addon.addon_did(asked), {"done": 1, "failed": ["Base"]})
        self.ask(("mod_above", "Base", "Other"))                        # it is already
        self.p._poll()
        self.assertEqual(self.org.list.order, ["Other", "Base"])

    def test_gives_a_mod_a_shorter_name(self):
        mods = self.org.list.mods

        def rename(mod, name):
            mods[name] = mods.pop(mod.name())
            mod._name = name
            return mod
        self.org.list.renameMod = rename
        asked = self.ask(("mod_rename", "Base", "B"), ("mod_rename", "Gone", "G"), ("mod_rename", "B", "Other"))
        self.p._poll()
        self.assertEqual(sorted(mods), ["B", "Other"])              # never over another one
        self.assertEqual(mo2addon.addon_did(asked), {"done": 1, "failed": ["Gone", "B"]})

    def test_once(self):
        self.ask(("plugin_off", "B.esp"))
        with mock.patch.object(self.plugin.os, "remove", side_effect=OSError):
            self.p._poll()
        self.plugins.states["B.esp"] = 2
        self.p._poll()
        self.assertEqual(self.plugins.states["B.esp"], 2)

    def test_a_plugin_mo2_doesnt_know_yet_is_switched_on_when_it_does(self):
        asked = self.ask(("mod_on", "Base"), ("plugin_on", "New.esp"))
        self.p._poll()
        self.assertEqual(mo2addon.addon_did(asked), {"done": 2, "failed": []})
        self.plugins.states["New.esp"] = 1
        self.p._poll()
        self.assertEqual(self.plugins.saved["New.esp"], 2)

    def test_what_isnt_there_is_reported(self):
        asked = self.ask(("mod_on", "Gone"), ("plugin_off", "Gone.esp"), ("dance", "A.esp"))
        self.p._poll()
        self.assertEqual(mo2addon.addon_did(asked), {"done": 0, "failed": ["Gone", "Gone.esp", "A.esp"]})

    def test_an_old_request_is_forgotten(self):
        # asked while MO2 was closed, and by now you may have seen to it yourself
        self.ask(("plugin_off", "B.esp"))
        path = self.downloads / mo2addon.TODO_FILE
        path.write_text(json.dumps(dict(json.loads(path.read_text()), at=1000)))
        self.p._poll()
        self.assertEqual(self.plugins.states["B.esp"], 2)
        self.assertFalse(path.exists())

    def test_not_in_the_middle_of_an_install(self):
        asked = self.ask(("plugin_off", "B.esp"))
        self.p._busy = True
        self.p._poll()
        self.assertIsNone(mo2addon.addon_did(asked))
        self.p._busy = False
        self.p._poll()
        self.assertEqual(mo2addon.addon_did(asked)["done"], 1)

    def test_taking_it_back(self):
        asked = self.ask(("plugin_off", "B.esp"))
        mo2addon.forget_request(self.downloads, asked)
        self.p._poll()
        self.assertEqual(self.plugins.states["B.esp"], 2)

    def test_plugins_switched_on_afterwards_are_saved_too(self):
        # the "Plugin not found" ones of an install
        self.p._unfound.append("A.esp")
        self.p._poll()
        self.assertEqual(self.plugins.saved["A.esp"], 2)


if __name__ == "__main__":
    unittest.main()
