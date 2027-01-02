"""Missed connections and Unsure choices on a big setup: nothing is read over and over."""

import os
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from skyrimdl import connections, fomod, installers, listcheck, mo2addon, review
from skyrimdl.setup import Setup
from tests import test_connections as base
from tests.test_fomod import folder, group, option, step, steps, xml


class Kept(dict):
    def get(self, key, max_age=None):
        return dict.get(self, key)

    put = dict.__setitem__


class ScanTests(unittest.TestCase):
    setUp, add = base.ScanTests.setUp, base.ScanTests.add

    def scan(self, answers=None, **more):
        (self.profile / "modlist.txt").write_text("\n".join(self.on))
        return review.scan(self.inst, self.inst / "mods", self.downloads, self.jobs, known=base.KNOWN, setup=Setup(),
                           game=(1, 6, 1170), answers=answers, **more)

    def missed(self, **more):
        (self.profile / "modlist.txt").write_text("\n".join(self.on))
        return connections.scan(self.inst, self.inst / "mods", self.downloads, self.jobs, known=base.KNOWN, setup=Setup(),
                                game=(1, 6, 1170), **more)

    def big(self, options=40):
        plan, opt = self.add(9, 90, "Big", ["a.esp"])
        data = xml(steps(step("S", group("Kind", "SelectExactlyOne", *(
            option(f"O{i}", folder(f"F{i}")).replace("</description>", f'</description><image path="fomod\\{i}.png"/>')
            for i in range(options))))))
        with zipfile.ZipFile(self.downloads / opt.file_name, "w") as z:
            z.writestr("fomod/ModuleConfig.xml", data)
            for i in range(options):
                z.writestr(f"fomod/{i}.PNG", "p")
                z.writestr(f"F{i}/a.nif", "x")
        return options

    def test_an_archive_s_files_are_gone_through_once_however_many_options(self):
        options, split = self.big(), []
        real = fomod._parts
        with mock.patch.object(fomod, "_parts", lambda path: split.append(path) or real(path)):
            item, = self.scan().items
        self.assertEqual(len(item.questions[0].options), options)
        self.assertLessEqual(split.count("F3/a.nif"), 1)
        self.assertEqual(item.questions[0].options[3].image, "fomod/3.PNG")

    def test_an_archive_is_listed_once_by_all_of_them(self):
        self.big()
        cache, listed = Kept(), []
        real = listcheck.list_archive
        with mock.patch.object(listcheck, "list_archive", lambda path, *a: listed.append(Path(path).name) or real(path)):
            mo2addon.known_mods(self.jobs, cache, fetch=lambda *a: None, downloads=self.downloads)
            first = self.scan(cache=cache).items[0]
            again = self.scan(cache=cache).items[0]
            self.missed(cache=cache)
        self.assertEqual(listed, ["Big-90.zip"])
        self.assertEqual((first.found.paths, first.found.data), (again.found.paths, again.found.data))

    def test_an_installer_kept_by_an_earlier_version(self):
        self.big()
        cache = Kept()
        self.scan(cache=cache)
        for key in [k for k in cache if k.startswith("preview:paths:")]:
            del cache[key]
        self.assertEqual(len(self.scan(cache=cache).items), 1)
        self.assertEqual(len([k for k in cache if k.startswith("preview:paths:")]), 1)

    def test_one_that_cant_be_read_is_said(self):
        plan, opt = self.add(2, 22, "Patch Hub", ["Hub.esp"])
        (self.downloads / opt.file_name).write_bytes(b"no archive")
        with mock.patch.object(listcheck, "TAR", ""):
            report, missed = self.scan(), self.missed()
        self.assertEqual((report.read, report.unread), (0, 1))
        self.assertEqual((missed.read, missed.unread), (0, 1))

    def test_a_file_that_is_no_archive_has_no_installer(self):
        path = self.downloads / "a.exe"
        path.write_bytes(b"x")
        self.assertIsNone(installers.read(path))


class FileTests(unittest.TestCase):
    """What an installer asks about: is this file there?"""

    def setUp(self):
        base.ScanTests.setUp(self)
        self.game = self.tmp / "Skyrim"
        (self.inst / "ModOrganizer.ini").write_text(
            f"[General]\nselected_profile=Main\ngamePath={self.game.as_posix()}\n[Settings]\n"
            f"overwrite_directory={(self.tmp / 'Over').as_posix()}\n")
        for path in (self.game / "Data" / "Skyrim - Patch.bsa", self.tmp / "Over" / "SKSE" / "Made.ini",
                     self.inst / "mods" / "A" / "skse" / "Plugins" / "Some.dll", self.inst / "mods" / "Off" / "off.txt"):
            path.parent.mkdir(parents=True)
            path.write_text("x")
        modlist = [("A", True), ("Off", False), ("Gone", True)] + [(f"M{i}", True) for i in range(30)]
        for name, _ in modlist[3:]:
            (self.inst / "mods" / name / "textures").mkdir(parents=True)
        self.state = connections._State(self.profile, connections.in_the_game(self.inst, self.inst / "mods", modlist))

    def test_wherever_mo2_shows_it_from(self):
        for name, there in (("SKSE\\Plugins\\some.dll", True), ("skse/made.INI", True), ("Skyrim - Patch.bsa", True),
                            ("textures", True), ("off.txt", False), ("textures/x/y.dds", False), ("SKSE/Plugins/No.dll", False),
                            ("skse/plugins/some.dll/x", False), ("", False)):
            self.assertEqual(self.state(name), "Active" if there else "Missing", name)

    def test_folders_are_read_once(self):
        self.state("SKSE/Plugins/a.dll")
        with mock.patch.object(os, "listdir", side_effect=AssertionError("read again")):
            self.assertEqual(self.state("SKSE/Plugins/b.dll"), "Missing")
            self.assertEqual(self.state("SKSE/Plugins/Some.dll"), "Active")



if __name__ == "__main__":
    unittest.main()
