"""The MO2 add-on in a big setup: what a round costs, what it may not touch, and what it does
when nobody is there to answer."""

import json
import os
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from skyrimdl import mo2addon
from tests import test_addon_replace as base


class Case(unittest.TestCase):
    setUp, archive, mod, go = (base.ReplaceTests.setUp, base.ReplaceTests.archive, base.ReplaceTests.mod,
                               base.ReplaceTests.go)
    pressed = base.ReplaceTests.pressed

    def start(self, entries, mods=(), arrived=None, active=(), **plan):
        """The add-on with this list, before its first look. entries: (name, mod id, file id, archive, replaces)."""
        listed = [dict({"name": n, "mod_id": m, "file_id": f, "file": n, "archive": a, "separator": "S"},
                       **({"replaces": r} if r else {})) for n, m, f, a, r in entries]
        for entry in listed:
            if arrived is None or entry["archive"] in arrived:
                self.archive(entry["archive"], entry["mod_id"], entry["file_id"])
        settings = plan.pop("settings", {})
        self.plan = dict({"format": 1, "id": "1", "auto_install": True, "status": str(self.tmp / "s.json"),
                          "mods": listed}, **plan)
        (self.downloads / mo2addon.PLAN_FILE).write_text(json.dumps(self.plan))
        self.org = org = base.Organizer(self.downloads, mods)
        org.settings.update(settings)
        org.list.active = set(active)
        org.list.state = lambda name: 2 if name in org.list.active else 0
        self.restart()
        return org

    def restart(self, say=True):
        self.tool = tool = self.plugin.createPlugins()[0]
        tool.init(self.org)
        self.org.plugin, self.org.tool = self.plugin, tool
        self.reports, self.asked = [], []
        tool._report = self.reports.append
        tool._ask = lambda text: self.asked.append(text) or say

    def merged(self, name, archive, files, *more):
        """An installed mod that other files were merged into. more: (mod id, file id)."""
        mod = self.mod(name, *more[0], archive=archive, files=files)
        meta = mod.folder / "meta.ini"
        lines = [f"{i}\\modid={m}\n{i}\\fileid={f}\n" for i, (m, f) in enumerate(more, 1)]
        meta.write_text(f"[General]\nmodid={more[0][0]}\ninstallationFile={archive}\n[installedFiles]\n"
                        + "".join(lines) + f"size={len(more)}\n")
        return mod

    def many(self, count, first=1):
        return [(f"M{i}", i, i, f"m{i}.7z", None) for i in range(first, first + count)]


class CostTests(Case):
    """MO2 reads every plugin of the list again after an install, and twice each time it is asked
    to switch mods on."""

    def test_a_round_switches_its_mods_on_all_at_once(self):
        org = self.start(self.many(25))
        calls = []

        def set_active(names, active):
            calls.append(names)
            org.list.active.update([names] if isinstance(names, str) else names)
        org.list.setActive = set_active
        self.tool._poll()
        self.assertEqual([len(names) for names in calls if not isinstance(names, str)], [25])
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(org.list.active), 25)

    def test_an_mo2_that_takes_them_one_by_one_gets_them_one_by_one(self):
        org = self.start(self.many(3))      # (its fake mod list does)
        self.tool._poll()
        self.assertEqual(org.list.active, {"M1", "M2", "M3"})

    def test_one_that_stayed_off_is_asked_for_by_itself(self):
        org = self.start(self.many(3))
        calls = []

        def set_active(names, on):          # says nothing, and leaves M2 off
            calls.append(names)
            org.list.active.update(["M2"] if names == "M2" else [n for n in names if n != "M2"])
        org.list.setActive = set_active
        self.tool._poll()
        self.assertEqual(calls[1:], ["M2"])
        self.assertEqual(org.list.active, {"M1", "M2", "M3"})

    def test_a_plugin_two_of_them_bring_is_on_as_well(self):
        # Together MO2 finds it twice and takes it for one you had already: it stays off.
        org = self.start(self.many(2))
        org.brings = ("Same.esp",)
        org.list.setActive = lambda names, on: org.states.update({"Same.esp": 1})
        self.tool._poll()
        self.tool._poll()
        self.assertEqual(org.states["Same.esp"], 2)

    def test_but_not_one_of_yours_that_is_off(self):
        org = self.start(self.many(2))
        org.brings = ("Same.esp",)
        org.states["Same.esp"] = 1          # from a third mod
        self.tool._poll()
        self.tool._poll()
        self.assertEqual(org.states["Same.esp"], 1)

    def test_downloads_hidden_already_arent_read_again(self):
        mods = [self.mod(f"M{i}", i, i, f"m{i}.7z") for i in range(1, 41)]
        self.start(self.many(41), mods)
        for i in range(1, 41):
            self.assertTrue(self.plugin.hide_download(str(self.downloads / f"m{i}.7z")))
        hidden, real = [], self.plugin.hide_download
        self.plugin.hide_download = lambda archive: hidden.append(os.path.basename(archive)) or real(archive)
        self.tool._poll()
        self.assertEqual(hidden, ["m41.7z"])
        self.assertIn("removed=true", (self.downloads / "m41.7z.meta").read_text())

    def test_one_that_was_installed_before_but_still_shows_is_hidden(self):
        self.start(self.many(2), [self.mod("M1", 1, 1, "m1.7z")])
        self.tool._poll()
        self.assertIn("removed=true", (self.downloads / "m1.7z.meta").read_text())

    def test_the_source_of_mods_without_a_file_id_is_read_once(self):
        # 23 of 32 on a real setup: their download's .meta says it.
        mods = []
        for i in range(1, 21):
            self.archive(f"m{i}.7z", i, i)
            mods.append(self.mod(f"M{i}", i, 0, f"m{i}.7z"))
        self.start([("New", 90, 902, "new.7z", [901])], mods)
        reads, real = [], self.plugin._read_meta
        self.plugin._read_meta = lambda path: reads.append(path) or real(path)
        self.tool._poll()
        self.assertLessEqual(len(reads), 24)        # once each, and the new one's around hiding it

    def test_the_list_is_read_once_while_it_doesnt_change(self):
        self.start(self.many(3), arrived=("m1.7z",))
        self.tool._poll()
        with mock.patch.object(self.plugin.json, "load", side_effect=AssertionError("read again")) as load:
            self.plugin.read_plan_file(str(self.downloads))
        self.assertEqual(load.call_count, 0)
        path = self.downloads / mo2addon.PLAN_FILE
        path.write_text(json.dumps(dict(self.plan, id="another")))
        self.assertEqual(self.plugin.read_plan_file(str(self.downloads))["id"], "another")

    def test_a_damaged_download_doesnt_start_a_round_every_few_seconds(self):
        org = self.start(self.many(4), arrived=("m1.7z", "m2.7z", "m3.7z"))
        mo2addon.write_given_up(self.downloads, 2, damaged=True)
        rounds, real = [], self.tool._install
        self.tool._install = lambda *a, **k: rounds.append(1) or real(*a, **k)
        for _ in range(10):
            self.tool._poll()
        self.assertEqual(org.installed, ["m1.7z", "m3.7z"])
        self.assertEqual(len(rounds), 1)

    def test_one_found_damaged_later_is_noticed(self):
        self.start(self.many(3), arrived=("m1.7z", "m2.7z"))
        self.assertEqual(self.tool.check_auto(), "some")
        for i in (1, 2):
            mo2addon.write_given_up(self.downloads, i, damaged=True)
        self.assertIsNone(self.tool.check_auto())

    def test_mods_the_app_asks_for_go_on_together_too(self):
        org = self.start([], [self.mod("A", 1, 1), self.mod("B", 2, 2)])
        calls = []
        org.list.setActive = lambda names, on: calls.append(names) or org.list.active.update(names)
        with mock.patch.object(mo2addon, "status_path", lambda: self.tmp / "s.json"):
            asked = mo2addon.ask_addon(self.downloads, [("mod_on", "A"), ("mod_on", "Gone"), ("mod_on", "B")])
            self.tool._poll()
            self.assertEqual(calls, [["A", "B"]])
            self.assertEqual(mo2addon.addon_did(asked), {"done": 2, "failed": ["Gone"]})


class KeepTests(Case):
    """What a round leaves as it is."""

    def test_an_update_doesnt_take_away_what_was_merged_into_the_older_one(self):
        both = self.merged("Lux", "patch.7z", ("main.nif", "patch.esp"), (5, 50), (5, 51))
        org = self.start([("Lux - Main", 5, 60, "main2.7z", [50]), ("Lux - Patch", 5, 51, "patch.7z", None)],
                         [both], active=["Lux"])
        self.restart(say=False)
        self.tool._poll()
        self.tool._poll()
        self.assertEqual(org.installed, [])
        self.assertEqual(sorted(p.name for p in both.folder.iterdir()), ["main.nif", "meta.ini", "patch.esp"])
        self.assertEqual(self.reports[0]["for_later"], ["Lux - Main"])
        self.assertIn("merged into it", self.reports[0]["reasons"]["Lux - Main"])
        said = []
        del self.tool._report
        self.plugin.QMessageBox = N(information=lambda parent, title, text: said.append(text))
        self.tool._report(self.reports[0])
        self.assertIn("Lux - Main (Lux also holds other files", said[0])

    def test_one_you_merge_yourself_when_its_turn_comes_stays_off(self):
        both = self.merged("Lux", "main.7z", ("main.nif", "other.esp"), (5, 50), (9, 99))
        org = self.start([("Lux - Main", 5, 60, "main2.7z", [50])], [both])
        self.tool._poll()
        names = []
        org.installMod = lambda path, name: names.append(name) or both      # MO2's box: Merge
        self.tool._poll()
        self.assertEqual((names, org.list.active, self.reports[0]["replaced"]), (["Lux"], set(), []))

    def test_nor_what_came_from_another_page(self):
        both = self.merged("Lux", "main.7z", ("main.nif", "other.esp"), (5, 50), (9, 99))
        self.start([("Lux - Main", 5, 60, "main2.7z", [50])], [both])
        self.tool._poll()
        self.assertTrue((both.folder / "other.esp").exists())
        self.assertEqual(self.pressed(self.org), [])

    def test_nor_does_another_file_that_gets_its_name(self):
        both = self.merged("Lux", "main.7z", ("main.nif", "other.esp"), (5, 50), (5, 55))
        self.start([("Lux", 5, 60, "main2.7z", None)], [both])
        self.tool._poll()
        self.assertEqual(self.pressed(self.org), [])

    def test_mods_you_switched_off_stay_off(self):
        org = self.start(self.many(3), [self.mod("M1", 1, 1, "m1.7z"), self.mod("M2", 2, 2, "m2.7z")], active=["M1"])
        self.tool._poll()
        self.assertEqual(org.list.active, {"M1", "M3"})

    def test_mods_a_round_that_broke_off_left_off_come_on_with_the_next(self):
        org = self.start(self.many(3), arrived=("m1.7z", "m2.7z"))
        real = self.plugin.arrange
        self.plugin.arrange = mock.Mock(side_effect=RuntimeError("halfway"))
        self.plugin.QMessageBox = N(warning=lambda *a: None)
        self.tool._poll()
        self.assertEqual(org.list.active, set())
        self.plugin.arrange = real
        self.archive("m3.7z", 3, 3)
        self.tool._install(str(self.downloads), self.plugin.read_plan_file(str(self.downloads)))    # by hand
        self.assertEqual(org.list.active, {"M1", "M2", "M3"})
        self.assertFalse((self.tmp / "mo2-still-off.json").exists())

    def test_no_to_carrying_on_is_the_end_of_it(self):
        org = self.start(self.many(40), settings={"questions_last": False})
        self.restart(say=False)
        install = org.installMod
        org.installMod = lambda path, name: None if name == "M3" else install(path, name)
        for _ in range(3):
            self.tool._poll()
        self.assertEqual(org.installed, ["m1.7z", "m2.7z"])
        self.assertEqual(len(self.reports), 1)

    def test_a_name_that_is_the_same_to_windows_is_the_same(self):
        for have, want in (("lux", "Lux"), ("Lux Reborn", "Lux: Reborn"), ("Lux", "Lux. ")):
            with self.subTest(want):
                self.setUp()
                org = self.start([(want, 50, 502, "Lux-2.7z", None)], [self.mod(have, 99, 990)])
                self.tool._poll()
                self.assertEqual(org.installed, [])         # another mod's: yours to decide, later
                self.assertEqual(self.tool._later["1"]["lux-2.7z"][1], "another mod has that name")
                self.setUp()
                org = self.start([(want, 50, 502, "Lux-2.7z", None)], [self.mod(have, 50, 501)])
                self.tool._poll()
                self.assertEqual(self.pressed(org), [(have, "replaceBtn")])

    def test_the_second_download_of_a_file_isnt_another_mod(self):
        mod = self.mod("Lux", 50, 0, "1_Lux-1.7z", files=("a.nif", "mine.txt"))
        self.archive("1_Lux-1.7z", 50, 501)
        org = self.start([("Lux", 50, 501, "Lux-1.7z", None)], [mod])
        self.tool._poll()
        self.assertEqual(org.installed, [])
        self.assertTrue((mod.folder / "mine.txt").exists())
        self.assertEqual(len(self.reports[0]["skipped"]), 1)

    def test_nor_is_one_the_mod_itself_says_it_has(self):
        org = self.start([("Lux", 50, 501, "Lux-1.7z", None)], [self.mod("Lux", 50, 501, "Lux from elsewhere.7z")])
        self.tool._poll()
        self.assertEqual(org.installed, [])

    def test_mo2_s_backup_of_a_mod_is_left_alone(self):
        mods = [self.mod("Lux", 50, 501, "Lux-1.7z"), self.mod("Lux_backup", 50, 501, "Lux-1.7z")]
        mods[1].isBackup = lambda: True
        org = self.start([("Lux", 50, 501, "Lux-1.7z", None)], mods, active=["Lux"])
        self.plan["mods"][0]["redo"] = 100.0
        (self.downloads / mo2addon.PLAN_FILE).write_text(json.dumps(self.plan))
        self.tool._poll()
        self.assertEqual(self.pressed(org), [("Lux", "replaceBtn")])
        self.setUp()
        mods = [self.mod("Lux_backup", 50, 501, "Lux-1.7z")]
        mods[0].isBackup = lambda: True
        org = self.start([("Lux", 50, 502, "Lux-2.7z", [501])], mods)
        self.tool._poll()
        self.assertEqual((org.installed, self.pressed(org)), (["Lux-2.7z"], []))

    def test_the_plugins_an_update_had_on_are_on_again(self):
        old = self.mod("Lux", 50, 501, files=("On.esp", "Off.esp", "Gone.esp"))
        org = self.start([("Lux", 50, 502, "Lux-2.7z", [501])], [old], active=["Lux"])
        org.states.update({"On.esp": 2, "Off.esp": 1, "Gone.esp": 2})
        org.brings = ("On.esp", "Off.esp", "New.esp")
        install = org.installMod

        def replaced(path, name):
            mod = install(path, name)
            org.states.update({"On.esp": 1, "New.esp": 1})      # MO2 saw them go and come
            del org.states["Gone.esp"]
            return mod
        org.installMod = replaced
        self.tool._poll()
        self.tool._poll()
        self.assertEqual(org.states, {"On.esp": 2, "Off.esp": 1, "New.esp": 2})

    def test_a_plugin_mo2_missed_is_found_by_another_refresh(self):
        org = self.start(self.many(1))
        self.tool._poll()
        self.tool._unfound.append("Missed.esp")
        refreshed = []
        org.refresh = lambda *a: refreshed.append(1) or org.states.update({"Missed.esp": 1})
        for _ in range(6):
            self.tool._poll()
        self.assertEqual((refreshed, org.states["Missed.esp"]), ([1], 2))

    def test_an_update_that_failed_after_the_old_one_was_gone_is_named(self):
        old = self.mod("Lux", 50, 501)
        org = self.start([("Lux", 50, 502, "Lux-2.7z", [501])], [old])

        def broken(path, name):
            (old.folder / "a.nif").unlink()     # MO2 empties the folder, then can't unpack
            raise RuntimeError("extracting failed")
        org.installMod = broken
        self.tool._poll()
        org.installMod = lambda path, name: None
        self.tool._poll()
        self.assertEqual(self.reports[0]["lost"], ["Lux"])
        said = []
        del self.tool._report
        self.plugin.QMessageBox = N(information=lambda parent, title, text: said.append(text))
        self.tool._report(self.reports[0])
        self.assertIn("lost the version you had", said[0])

    def test_one_that_was_only_cancelled_isnt(self):
        org = self.start([("Lux", 50, 502, "Lux-2.7z", [501])], [self.mod("Lux", 50, 501)])
        org.installMod = lambda path, name: None
        self.tool._poll()
        self.tool._poll()
        self.assertEqual(self.reports[0]["lost"], [])

    def test_quick_install_s_window_is_back_after_mo2_was_closed_halfway(self):
        org = self.start(self.many(1))
        kept = {}
        org.setPersistent = lambda plugin, key, value, sync=True: kept.__setitem__((plugin, key), value)
        org.persistent = lambda plugin, key, default=None: kept.get((plugin, key), default)
        silent = ("Simple Installer", "silent")
        self.assertTrue(self.tool._skip_quick_install())        # and MO2 is gone
        self.restart()
        org.ui_callback(None)
        self.assertIs(org.others[silent], False)
        org.others[silent] = True                               # your own choice, from here on
        self.restart()
        org.ui_callback(None)
        self.assertIs(org.others[silent], True)


class Signal:
    def __init__(self):
        self.told = []

    def connect(self, what):
        self.told.append(what)


def message_box(shown):
    """A QMessageBox that only says it is shown."""
    class Box:
        Yes, No, Ok, Question, Information, Warning = 1, 2, 4, "q", "i", "w"

        def __init__(self, parent=None):
            self.finished, self.text, self.clicked, self.modal = Signal(), "", None, True

        def setText(self, text):
            self.text = text

        def setModal(self, modal):
            self.modal = modal

        def setIcon(self, icon):
            pass
        setWindowTitle = setStandardButtons = setIcon

        def show(self):
            shown.append(self)

        def button(self, which):
            return which

        def clickedButton(self):
            return self.clicked

        def press(self, which):
            self.clicked = which
            self.close()

        def close(self):
            for what in self.finished.told:
                what(0)
    return Box


class NobodyThereTests(Case):
    """Overnight: nothing waits for an answer that doesn't come."""

    def quiet(self, minutes=11):
        """That long without anything coming in."""
        self.tool._seen = (*self.tool._seen[:2], self.tool._seen[2] - minutes * 60)

    def waiting(self, **more):
        """m1 and m3 are here, m2 is on its way."""
        self.shown = []
        org = self.start(self.many(3), arrived=("m1.7z", "m3.7z"), **more)
        self.plugin.QMessageBox = message_box(self.shown)
        del self.tool._ask
        (self.downloads / "m2.7z.unfinished").write_bytes(b"x")
        self.tool._poll()
        return org

    def test_a_download_that_grows_is_no_standstill(self):
        self.waiting()
        for size in (10, 20):
            self.quiet()
            (self.downloads / "m2.7z.unfinished").write_bytes(b"x" * size)
            self.assertIsNone(self.tool.check_auto())
        part = self.downloads / ".skyrimdl-partial" / "m2.7z.part"      # one of the app's own
        part.parent.mkdir()
        part.write_bytes(b"xx")
        self.quiet()
        self.assertIsNone(self.tool.check_auto())

    def test_what_has_arrived_is_installed_without_an_answer(self):
        org = self.waiting()
        self.assertEqual(org.installed, ["m1.7z"])
        self.quiet()
        self.tool._poll()
        self.assertEqual((org.installed, self.shown), (["m1.7z", "m3.7z"], []))
        self.tool._poll()
        self.assertEqual(len(self.shown), 1)
        self.assertFalse(self.shown[0].modal)
        self.tool._poll()
        self.assertEqual((len(self.shown), self.reports), (1, []))      # still up, and asked once
        self.shown[0].press(1)
        self.tool._poll()
        self.assertEqual(self.reports[0]["missing"], ["M2"])

    def test_the_question_goes_when_it_comes_after_all(self):
        org = self.waiting()
        self.quiet()
        self.tool._poll()
        self.tool._poll()
        (self.downloads / "m2.7z.unfinished").unlink()
        self.archive("m2.7z", 2, 2)
        self.tool._poll()
        self.assertEqual(org.installed, ["m1.7z", "m3.7z", "m2.7z"])
        self.assertEqual(self.tool._open, [])
        self.assertEqual(len(self.reports), 1)
        self.assertEqual([n for n in org.list.order if n.startswith("M")], ["M1", "M2", "M3"])

    def test_no_keeps_waiting(self):
        org = self.waiting()
        self.quiet()
        self.tool._poll()
        self.tool._poll()
        self.shown[0].press(2)
        self.tool._poll()
        self.assertEqual((self.reports, len(self.shown)), ([], 1))

    def test_installing_only_at_the_end_still_asks_first(self):
        org = self.waiting(settings={"while_downloading": False})
        self.quiet()
        self.tool._poll()
        self.assertEqual((org.installed, len(self.shown)), ([], 1))
        self.shown[0].press(1)
        self.tool._poll()
        self.assertEqual(org.installed, ["m1.7z", "m3.7z"])

    def test_a_summary_nobody_closed_doesnt_hold_up_the_next_list(self):
        org = self.start(self.many(1))
        self.shown = []
        self.plugin.QMessageBox = message_box(self.shown)
        del self.tool._report
        self.tool._poll()
        self.assertFalse(self.shown[0].modal)
        self.assertIn("Installed: 1", self.shown[0].text)
        self.assertEqual(org.installed, ["m1.7z"])

    def test_mo2_s_question_about_categories_is_answered_while_the_others_wait(self):
        self.start(self.many(1))
        pressed = []

        class Box:
            YesRole, AcceptRole, DestructiveRole = range(3)

            def text(self):
                return ("This Nexus category has not yet been mapped. Do you wish to proceed without setting a "
                        "category, proceed and disable automatic Nexus mappings, or stop and configure?")

            def buttons(self):
                return [N(role=r, click=lambda r=r: pressed.append(r)) for r in (2, 1, 0)]

            def buttonRole(self, button):
                return button.role
        self.plugin.QMessageBox = Box
        self.plugin.QApplication = N(activeModalWidget=Box)
        self.plugin.PICKING.update(run=True, later=False)
        self.tool._press_ok()
        self.assertEqual(pressed, [])
        self.plugin.PICKING.update(run=True, later=True)
        self.tool._press_ok()
        self.assertEqual(pressed, [0])


class LogTests(Case):
    """Its own log, for afterwards: MO2 starts its own anew each time."""

    def log(self):
        return (self.tmp / "mo2-history.txt").read_text(encoding="utf-8")

    def test_every_mod_and_every_round(self):
        org = self.start(self.many(3), [self.mod("M2", 99, 990)])
        install = org.installMod

        def some(path, name):
            if name == "M3":
                raise RuntimeError("the archive is broken")
            return install(path, name)
        org.installMod = some
        self.tool._poll()
        text = self.log()
        self.assertRegex(text, r"(?m)^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d  Round: 3 to install, 0 there already, 1 in MO2$")
        self.assertRegex(text, r"M1: installed in \d+\.\d s, by itself")
        self.assertIn("M2: put off, another mod has that name", text)
        self.assertRegex(text, r"M3: put off after \d+\.\d s, the archive is broken")
        self.assertRegex(text, r"Round done in \d+ s: installing \d+\.\d, arranging \d+\.\d, waiting for MO2's refresh "
                               r"\d+\.\d, switching on \d+\.\d\. 1 installed, 2 put off, 0 failed")
        self.restart()
        self.tool._poll()
        self.assertTrue(self.log().startswith(text))        # added to, not begun again

    def test_the_boxes_and_the_questions(self):
        self.start(self.many(1))
        self.tool._poll()

        class Box:
            Yes, No = 1, 2

            def text(self):
                return "failed to restore load order for B.esp"

            def accept(self):
                pass

            @staticmethod
            def question(*a):
                return 1
        self.plugin.QMessageBox = Box
        self.plugin.QApplication = N(activeModalWidget=Box)
        self.tool._press_ok()
        del self.tool._ask
        self.assertTrue(self.tool._ask("Shall I?"))
        self.assertIn("MO2's box: OK (failed to restore load order for B.esp)", self.log())
        self.assertRegex(self.log(), r"Asked: Shall I\?\n.*  Answered Yes after 0 s")

    def test_it_doesnt_grow_for_ever(self):
        path = self.tmp / "mo2-history.txt"
        path.write_text("".join(f"line {i}\n" for i in range(250_000)))
        self.start(self.many(1))
        self.tool._poll()
        self.assertLess(path.stat().st_size, 1_100_000)
        lines = self.log().splitlines()
        self.assertRegex(lines[0], r"^line \d+$")
        self.assertIn("line 249999", lines)

    def test_what_was_ticked_the_run_before_is_kept(self):
        note = self.plugin._note
        for plan in ("1", "2", "3"):
            self.plugin.start_picking(N(pluginSetting=lambda *a: True), {"id": plan, "status": str(self.tmp / "s.json")})
            note("Mod " + plan, "window", why="x")
        self.assertIn("Mod 3", (self.tmp / "mo2-options.txt").read_text())
        old = (self.tmp / "mo2-options-old.txt").read_text()
        self.assertIn("Mod 2", old)
        self.assertNotIn("Mod 1", old)


class NameTests(unittest.TestCase):
    def test_the_plan_names_mods_as_mo2_will(self):
        from tests.test_plan_names import NameTests as Names
        names = lambda title, *files: Names.names(self, title, *files)
        self.assertEqual(names("Lux: Reborn", "Main"), ["Lux Reborn"])
        self.assertEqual(names("Lux", "A/B?", "AB"), ["Lux - AB", "Lux - AB (5)"])      # one folder otherwise
        self.assertEqual(names("???", "Main"), ["Mod 5"])

    def test_both_sides_name_them_alike(self):
        case = Case("setUp")
        case.setUp()
        self.addCleanup(case.doCleanups)
        for name in ("A: B", "  a   b. ", "con", "Com1", "Console", "a<>b\\c", "x. .", "...", "é|ü", "AUX ."):
            self.assertEqual(mo2addon.mo2_name(name), case.plugin.clean_name(name), name)
        self.assertEqual(mo2addon.mo2_name("  A:  B.. "), "A B")
        self.assertEqual(mo2addon.mo2_name("nul"), "")


if __name__ == "__main__":
    unittest.main()
