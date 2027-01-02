"""Missed connections: what goes together in what is installed, and isn't there."""

import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace as N

from skyrimdl import connections, fomod, installers
from skyrimdl.setup import Setup

XML = """<config><moduleName>Hub</moduleName>
<requiredInstallFiles><folder source="Core" destination=""/></requiredInstallFiles>
<installSteps order="Explicit"><installStep name="Patches"><optionalFileGroups order="Explicit">
<group name="Compatibility Patches" type="SelectAny"><plugins order="Explicit">
<plugin name="Lux"><description/><files><file source="Patches/Hub - Lux.esp" destination="Hub - Lux.esp"/></files>
<typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
<plugin name="Embers XD"><description/><files><file source="Patches/Hub - Embers.esp" destination="Hub - Embers.esp"/></files>
<typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
</plugins></group></optionalFileGroups></installStep></installSteps></config>"""
KNOWN = [{"id": 1, "name": "Lux", "files": ["Lux.esp"]}, {"id": 2, "name": "Patch Hub", "files": ["Hub.esp"]}]


def archive(path, prefix="", xml=XML):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, text in (("fomod/ModuleConfig.xml", xml), ("Core/Hub.esp", "x"), ("Patches/Hub - Lux.esp", "x"),
                           ("Patches/Hub - Embers.esp", "x")):
            z.writestr(prefix + name, text)
    return path


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_the_installer_of_an_archive(self):
        found = installers.read(archive(self.tmp / "a.zip", "Hub [v1]/"))
        self.assertEqual(found.base, "Hub [v1]/")
        self.assertEqual(found.data.decode(), XML)
        self.assertEqual(len(found.paths), 4)

    def test_an_archive_without_one_is_asked_once(self):
        path = self.tmp / "b.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("a.esp", "x")
        kept, asked = {}, []
        cache = N(get=lambda k, max_age=None: kept.get(k), put=kept.__setitem__)
        lister = lambda p: asked.append(p) or ["a.esp"]     # noqa: E731
        for _ in range(2):
            self.assertIsNone(installers.read(path, cache=cache, lister=lister))
        self.assertEqual(len(asked), 1)

    def test_by_tar(self):
        # bsdtar takes the name as a pattern: [v1] would be "v or 1"
        ran = []
        path = self.tmp / "c.7z"
        path.write_bytes(b"x")

        def run(args, **how):
            ran.append(args)
            return N(returncode=0, stdout=XML.encode(), stderr=b"")
        data = installers.unpack(path, "Hub [v1] \u00e9t\u00e9/fomod/ModuleConfig.xml", run=run, tar="tar")
        self.assertEqual(data.decode(), XML)
        self.assertEqual(ran, [["tar", "-xOqf", str(path), "Hub ?v1? *t*/fomod/ModuleConfig.xml"]])

    @unittest.skipUnless(shutil.which("bsdtar"), "needs bsdtar")
    def test_by_the_real_tar(self):
        path = archive(self.tmp / "d.zip", "Hub [v1] \u00e9t\u00e9/")
        data = installers.unpack(path, "Hub [v1] \u00e9t\u00e9/fomod/ModuleConfig.xml", tar=shutil.which("bsdtar"), zip_too=False)
        self.assertEqual(data.decode(), XML)


class MissedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.found = installers.read(archive(self.tmp / "a.zip"))

    def missed(self, *installed, known=KNOWN, **setup):
        return installers.missed(self.found, set(installed), fomod.Known(known), Setup(**setup), lambda name: "Missing",
                                 own_id=2, versions={"game": "1.6.1170"})

    def test_a_patch_for_a_mod_that_is_here(self):
        missed, = self.missed("hub.esp")
        self.assertEqual((missed.option, missed.files), ("Lux", ["Hub - Lux.esp"]))
        self.assertIn("Lux", missed.why)

    def test_all_in_order(self):
        self.assertEqual(self.missed("hub.esp", "hub - lux.esp"), [])
        # hidden or moved aside in MO2: you know about that one
        self.assertEqual(self.missed("hub.esp", "hub - lux.esp.mohidden"), [])
        self.assertEqual(self.missed("hub.esp", "optional/hub - lux.esp"), [])

    def test_more_than_it_would_tick_is_fine(self):
        self.assertEqual(self.missed("hub.esp", "hub - lux.esp", "hub - embers.esp"), [])

    def test_patches_switched_off_in_my_setup(self):
        self.assertEqual(self.missed("hub.esp", tick_patches=False), [])

    def test_an_installer_it_cant_work_out(self):
        self.found.data = b"<config"
        self.assertEqual(self.missed("hub.esp"), [])


def option(file_id, name, **more):
    return N(**{**dict(file_id=file_id, name=name, file_name=f"{name}-{file_id}.zip", description=""), **more})


class ScanTests(unittest.TestCase):
    """The whole scan, over an MO2 folder."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.inst, self.downloads = self.tmp / "MO2", self.tmp / "dl"
        self.downloads.mkdir(parents=True)
        self.profile = self.inst / "profiles" / "Main"
        self.profile.mkdir(parents=True)
        (self.inst / "ModOrganizer.ini").write_text("[General]\nselected_profile=Main\n")
        self.on, self.jobs = [], []

    def add(self, mod_id, file_id, name, files=None, xml=False, downloaded=True):
        """One file of the list; ``files``: what is installed of it (None: it isn't)."""
        opt = option(file_id, name)
        if downloaded:
            if xml:
                archive(self.downloads / opt.file_name)
            else:
                with zipfile.ZipFile(self.downloads / opt.file_name, "w") as z:
                    z.writestr("a.txt", "x")
        if files is not None:
            folder = self.inst / "mods" / f"My {name}"
            folder.mkdir(parents=True)
            (folder / "meta.ini").write_text(f"[General]\nmodid={mod_id}\ninstallationFile={opt.file_name}\n")
            for file in files:
                (folder / file).write_text("x")
            self.on.append(f"+My {name}")
        plan = N(title=name, entry=N(mod_id=mod_id, game="skyrimspecialedition"), options=[opt], selected=[file_id])
        self.jobs.append(N(plan=plan, option=opt))
        return plan, opt

    def scan(self, **more):
        (self.profile / "modlist.txt").write_text("\n".join(self.on))
        return connections.scan(self.inst, self.inst / "mods", self.downloads, self.jobs, known=KNOWN, setup=Setup(),
                                game=(1, 6, 1170), **more)

    def test_options_that_go_with_what_you_have(self):
        self.add(1, 11, "Lux", ["Lux.esp"])
        plan, opt = self.add(2, 22, "Patch Hub", ["Hub.esp"], xml=True)
        report = self.scan()
        row, = report.missed
        self.assertEqual((row.kind, row.what, row.mod, row.plan, row.file_id), ("option", "Lux", "My Patch Hub", plan, 22))
        self.assertEqual((report.mods, report.read), (2, 2))

    def test_picked_and_not_installed(self):
        self.add(1, 11, "Lux", ["Lux.esp"])
        self.add(3, 33, "Here", None)
        self.add(4, 44, "Not here", None, downloaded=False)
        self.assertEqual([(r.kind, r.what, r.fix) for r in self.scan().missed],
                         [("install", "Here", "Install it"), ("install", "Not here", "Download it")])

    def test_patch_files_and_requirements(self):
        plan, _ = self.add(1, 11, "Lux", ["Lux.esp"])
        other, _ = self.add(5, 55, "JK", ["JK.esp"])
        plan.options.append(option(12, "JK patch"))
        gone = N(requirement=N(mod_id=99, name="Base Object Swapper", url="https://x/99", external=False, dlc=False,
                               notes=""), needed_by=["Lux", "JK"])
        report = self.scan(patches=[(plan, 12, "JK")], requirements=[gone])
        self.assertEqual([(r.kind, r.what, r.mod, r.file_id) for r in report.missed],
                         [("needs", "Base Object Swapper", "Lux, JK", 0), ("patch", "JK patch", "Lux", 12)])
        self.assertEqual(report.missed[0].url, "https://x/99")
        self.assertIn("JK", report.missed[1].why)

    def test_a_requirement_that_is_installed_outside_the_list(self):
        self.add(1, 11, "Lux", ["Lux.esp"])
        folder = self.inst / "mods" / "BOS"
        folder.mkdir()
        (folder / "meta.ini").write_text("[General]\nmodid=99\n")
        self.on.append("+BOS")
        need = N(requirement=N(mod_id=99, name="BOS", url="", external=False, dlc=False, notes=""), needed_by=["Lux"])
        self.assertEqual(self.scan(requirements=[need]).missed, [])

    def test_a_second_copy_under_another_name(self):
        # "Download again" in MO2 keeps both: the mod was installed from the copy
        self.add(1, 11, "Lux", ["Lux.esp"])
        plan, opt = self.add(2, 22, "Patch Hub", ["Hub.esp"], xml=True)
        copy = self.downloads / "Patch Hub-22_1.zip"
        (self.downloads / opt.file_name).rename(copy)
        (self.inst / "mods" / "My Patch Hub" / "meta.ini").write_text(
            "[General]\nmodid=2\ninstallationFile=Patch Hub-22_1.zip\n\n[installedFiles]\n1\\modid=2\n1\\fileid=22\nsize=1\n")
        report = self.scan(find=lambda o: copy if o is opt else None)
        self.assertEqual([(r.kind, r.what) for r in report.missed], [("option", "Lux")])
        self.assertEqual(report.unread, 1)                  # Lux's own download is gone

    def test_stopping(self):
        self.add(2, 22, "Patch Hub", ["Hub.esp"], xml=True)
        report = self.scan(cancel=N(is_set=lambda: True))
        self.assertTrue(report.stopped)


class PageTests(unittest.TestCase):
    """What the mods' Nexus pages have for what you have."""

    def plan(self, title, files, selected, mod_id=1):
        from skyrimdl.engine import ModPlan
        from skyrimdl.gameversion import GameTarget
        from skyrimdl.links import parse_list
        from skyrimdl.nexus import ModInfo
        from skyrimdl.selection import FileOption, annotate
        options = [FileOption(file_id=i, name=name, file_name=f"{name}.zip", version="1", category=cat, size_bytes=1)
                   for i, name, cat in files]
        self.target = GameTarget((1, 6, 1170))
        annotate(options, self.target)
        entry = parse_list(f"https://www.nexusmods.com/skyrimspecialedition/mods/{mod_id}")[0][0]
        return ModPlan(entry=entry, mod=ModInfo("skyrimspecialedition", mod_id, title), options=options,
                       selected=list(selected))

    def test_a_file_for_exactly_your_game_version(self):
        from skyrimdl.selection import MAIN, OPTIONAL
        files = [(1, "Honed Metal", MAIN), (2, "HM Plugin for Skyrim 1.6.1170", OPTIONAL),
                 (3, "HM Plugin for Skyrim 1.5.97", OPTIONAL), (4, "Silver retexture", OPTIONAL)]
        plan = self.plan("Honed Metal", files, [1])
        self.assertEqual(connections.version_files([plan], self.target), [(plan, 2, "Skyrim 1.6.1170, your game version")])
        plan.selected = [1, 2]
        self.assertEqual(connections.version_files([plan], self.target), [])
        plan.selected = [1]
        plan.options[0].file_name = "Honed-1_6_1170.zip"        # the main file is for it already
        self.assertEqual(connections.version_files([plan], self.target), [])

    def test_patch_files_with_the_mod_they_are_for(self):
        from skyrimdl import compat
        from skyrimdl.selection import MAIN, OPTIONAL
        hub = self.plan("Windmills", [(1, "Windmills", MAIN), (2, "Lux Orbis patch", OPTIONAL)], [1])
        lux = self.plan("Lux Orbis", [(9, "Lux Orbis", MAIN)], [9], mod_id=2)
        report = compat.check([hub, lux])
        self.assertEqual(connections.patch_files(report), [(hub, 2, "Lux Orbis")])
        self.assertEqual(connections.patch_files(report, skip=lambda plan, fid: True), [])

    def test_paths_windows_cuts_off_at_260(self):
        self.assertEqual(connections.deep(Path("C:/a/b"), windows=True)[:4], "\\\\?\\")
        self.assertEqual(connections.deep(Path("/a/b"), windows=False), str(Path("/a/b")))


if __name__ == "__main__":
    unittest.main()
