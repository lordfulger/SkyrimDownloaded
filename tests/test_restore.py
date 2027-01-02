"""Restore points: the order of mods and plugins and what is on, saved and put back."""

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from skyrimdl import mo2addon, restore
from tests import test_ask_addon as ask
from tests import test_mo2addon as base

MODS = "# managed by MO2\r\n+Top Mod\r\n-Off Mod\r\n-Group_separator\r\n+Base Mod\r\n"
PLUGINS = "# managed by MO2\r\n*Base.esp\r\n*Caf\u00e9.esp\r\nOff.esp\r\n"
ORDER = "# managed by MO2\r\nSkyrim.esm\r\nBase.esp\r\nCaf\u00e9.esp\r\nOff.esp\r\n"


class PointTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.profile, self.folder = tmp / "profiles" / "Mine", tmp / "points"
        self.profile.mkdir(parents=True)
        self.write()
        self.clock = 1_800_000_000
        patch = mock.patch.object(restore.time, "time", lambda: self.clock)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, mods=MODS, plugins=PLUGINS, order=ORDER):
        for name, text in (("modlist.txt", mods), ("plugins.txt", plugins), ("loadorder.txt", order)):
            (self.profile / name).write_bytes(text.encode())
        (self.profile / "skyrim.ini").write_text("[General]")

    def save(self, why="before installing", **more):
        self.clock += 60
        return restore.save(self.folder, self.profile, why, **more)

    def test_saves_what_is_on_and_lists_it(self):
        point = self.save()
        self.assertEqual((point.why, point.profile, point.mods, point.plugins, point.when),
                         ("before installing", "Mine", 2, 2, self.clock))
        self.assertEqual(restore.points(self.folder), [point])

    def test_nothing_new_is_not_saved_twice(self):
        first = self.save()
        self.assertEqual(self.save("before updating"), first)
        self.assertEqual(len(restore.points(self.folder)), 1)
        self.write(mods=MODS.replace("-Off", "+Off"))
        self.assertNotEqual(self.save("before updating"), first)
        self.assertEqual([p.why for p in restore.points(self.folder)], ["before updating", "before installing"])

    def test_keeps_the_last_ones_and_yours(self):
        self.save("mine", own=True)
        for n in range(5):
            self.write(mods=MODS + f"+Mod {n}\r\n")
            self.save(f"auto {n}", keep=3)
        self.assertEqual([p.why for p in restore.points(self.folder)], ["auto 4", "auto 3", "auto 2", "mine"])

    def test_the_one_you_go_back_to_is_never_the_one_dropped(self):
        for n in range(3):
            self.write(mods=MODS + f"+Mod {n}\r\n")
            self.save(f"auto {n}", keep=3)
        oldest = restore.points(self.folder)[-1]
        self.write(mods=MODS + "+Now\r\n")
        self.save("Before going back", keep=3, spare=oldest)
        self.assertIn(oldest, restore.points(self.folder))
        restore.put_back(oldest, self.profile)

    def test_a_name_that_had_to_be_shorter_still(self):
        long = "Some Mod With A Name - Of Ninety Three Characters In All, More Or Less, For A Deep Folder"
        self.write(mods=f"+Top\r\n+{long}\r\n")
        point = self.save()
        short = mo2addon.shorten(long, 60)
        self.write(mods=f"+{short}\r\n+Top\r\n+Some Mod With Another Name\r\n")
        change = restore.changes(point, self.profile)
        self.assertEqual((change.gone, change.since), ([], ["Some Mod With Another Name"]))

    def test_an_empty_or_missing_profile_is_not_saved(self):
        (self.profile / "modlist.txt").unlink()
        self.assertIsNone(self.save())
        self.write(mods="# managed by MO2\r\n")
        self.assertIsNone(self.save())
        self.assertEqual(restore.points(self.folder), [])

    def test_says_what_would_change(self):
        point = self.save()
        self.write(mods="-Top Mod\r\n+Off Mod\r\n+New Mod\r\n-Newer_separator\r\n", plugins="*Base.esp\r\n*Off.esp\r\n")
        change = restore.changes(point, self.profile)
        self.assertEqual((change.on, change.off, change.since, change.gone),
                         (["Top Mod"], ["Off Mod"], ["New Mod"], ["Base Mod"]))
        self.assertEqual((change.plugins_on, change.plugins_off), (["Caf\u00e9.esp"], ["Off.esp"]))

    def test_puts_it_back_byte_for_byte(self):
        point = self.save()
        self.write("+x\r\n", "*x.esp\r\n", "x.esp\r\n")
        restore.put_back(point, self.profile)
        for name, text in (("modlist.txt", MODS), ("plugins.txt", PLUGINS), ("loadorder.txt", ORDER)):
            self.assertEqual((self.profile / name).read_bytes(), text.encode())
        self.assertEqual((self.profile / "skyrim.ini").read_text(), "[General]")

    def test_a_mod_that_got_a_shorter_name_since_is_the_same_mod(self):
        long = "A Very Long Name " * 9 + "End"
        self.write(mods=f"+Top\r\n+{long}\r\n-Off\r\n")
        point = self.save()
        short = mo2addon.shorten(long)
        self.assertNotEqual(short, long)
        self.write(mods=f"-{short}\r\n+Top\r\n-Off\r\n")
        change = restore.changes(point, self.profile)
        self.assertEqual((change.on, change.since, change.gone), ([short], [], []))
        with zipfile.ZipFile(restore.to_give(point, self.profile)) as z:        # (for MO2's add-on)
            self.assertEqual(z.read("modlist.txt"), f"+Top\r\n+{short}\r\n-Off\r\n".encode())
            self.assertEqual(z.read("plugins.txt"), PLUGINS.encode())
        self.assertEqual(restore.points(self.folder), [point])
        restore.put_back(point, self.profile)
        self.assertEqual((self.profile / "modlist.txt").read_bytes(), f"+Top\r\n+{short}\r\n-Off\r\n".encode())
        self.assertEqual(restore.to_give(point, self.profile.with_name("gone")), point.path)      # nothing renamed

    def test_not_into_another_profile(self):
        point = self.save()
        other = self.profile.with_name("Other")
        other.mkdir()
        with self.assertRaises(ValueError):
            restore.put_back(point, other)

    def test_a_broken_file_is_skipped_and_a_point_can_be_deleted(self):
        point = self.save()
        (self.folder / "broken.zip").write_bytes(b"no")
        self.assertEqual(restore.points(self.folder), [point])
        restore.delete(point)
        self.assertEqual(restore.points(self.folder), [])

    def test_each_profile_has_its_own_place(self):
        a, b = Path("C:/MO2"), Path("D:/MO2")
        self.assertNotEqual(restore.folder_for(a, "Mine"), restore.folder_for(b, "Mine"))
        self.assertNotEqual(restore.folder_for(a, "Mine"), restore.folder_for(a, "Other"))


class AddonTests(unittest.TestCase):
    """With MO2 open, its add-on does it: MO2 would write its own lists over the files."""
    setUp, ask = ask.AskTests.setUp, ask.AskTests.ask

    def point(self):
        profile = self.tmp / "profiles" / "Mine"
        profile.mkdir(parents=True)
        for name, text in (("modlist.txt", MODS), ("plugins.txt", PLUGINS), ("loadorder.txt", ORDER)):
            (profile / name).write_bytes(text.encode())
        point = restore.save(self.tmp / "points", profile, "x")
        for name in ("modlist.txt", "plugins.txt", "loadorder.txt"):
            (profile / name).write_bytes(b"now")
        self.org.profilePath = lambda: str(profile)
        self.org.profileName = lambda: "Mine"
        self.org.refreshed, self.org.later = [], []
        self.org.refresh = lambda save=True: self.org.refreshed.append((save, (profile / "modlist.txt").read_bytes()))
        self.busy = False

        def on_next_refresh(do, now=True):
            if now and not self.busy:
                do()
            elif not now:
                self.org.later.append((do, now))
        self.org.onNextRefresh = on_next_refresh
        return point, profile

    def test_mo2_reads_it_back(self):
        point, profile = self.point()
        asked = self.ask(("restore", "Mine", str(point.path)))
        # Not at once: MO2 may be about to write a change of a moment ago over it. And not
        # while it goes through the mods: it would read the plugins of the mods that were on.
        self.p._poll()
        self.busy = True
        self.p._poll()
        self.assertEqual((self.org.refreshed, mo2addon.addon_did(asked)), ([], None))
        self.assertTrue((self.downloads / mo2addon.TODO_FILE).exists())         # (it can be taken back)
        self.busy = False
        self.p._poll()
        self.assertEqual(self.org.refreshed, [(False, MODS.encode())])      # without saving its own first
        self.assertEqual(mo2addon.addon_did(asked), {"done": 1, "failed": []})
        # Should MO2 write its plugin list meanwhile: just before it reads it, it's put back.
        (profile / "plugins.txt").write_bytes(b"MO2's")
        (do, now), = self.org.later
        self.assertFalse(now)
        do()
        self.assertEqual((profile / "plugins.txt").read_bytes(), PLUGINS.encode())
        self.assertEqual((profile / "loadorder.txt").read_bytes(), ORDER.encode())

    def test_mo2_reads_its_plugins_again_when_asked(self):
        self.point()
        asked = self.ask(("refresh", ""))
        self.p._poll()
        self.assertEqual(self.org.refreshed, [])        # (as with a restore point: when it has nothing to do)
        self.p._poll()
        self.assertEqual([save for save, _ in self.org.refreshed], [True])
        self.assertEqual(mo2addon.addon_did(asked), {"done": 1, "failed": []})

    def test_not_when_mo2_has_another_profile_open(self):
        point, profile = self.point()
        self.org.profileName = lambda: "Other"
        asked = self.ask(("restore", "Mine", str(point.path)))
        self.p._poll()
        self.p._poll()
        self.assertEqual(self.org.refreshed, [])
        self.assertEqual((profile / "modlist.txt").read_bytes(), b"now")
        self.assertEqual(mo2addon.addon_did(asked), {"done": 0, "failed": ["Mine"]})


del base

if __name__ == "__main__":
    unittest.main()
