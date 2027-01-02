import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock
from pathlib import Path

from skyrimdl import mo2addon
from skyrimdl.engine import jobs_for, resolve
from skyrimdl.links import parse_list
from skyrimdl.managers.mo2 import MO2Target, write_meta
from skyrimdl.nexus import NexusClient

from tests.fake_nexus import GOOD_KEY, FakeNexus


def fake_mobase():
    m = types.ModuleType("mobase")

    class IPluginTool:
        def __init__(self):
            pass

    class ReleaseType:
        FINAL = 3

    class VersionInfo:
        def __init__(self, *a):
            self.parts = a
    class GuessedString(str):
        pass

    class PluginSetting:
        def __init__(self, *a):
            self.args = a
    class IPluginInstallerSimple:
        def __init__(self):
            self.manager = None

        def _manager(self):
            return self.manager

    class InstallResult:
        SUCCESS, FAILED, CANCELED, MANUAL_REQUESTED, NOT_ATTEMPTED = range(5)

    class PluginState:
        MISSING, INACTIVE, ACTIVE = range(3)

    class IFileTree:
        CONTINUE, STOP, SKIP = range(3)

        class InsertPolicy:
            FAIL_IF_EXISTS, REPLACE, MERGE = range(3)
    class ModDataChecker:
        class CheckReturn:
            INVALID, FIXABLE, VALID = range(3)
    m.ModDataChecker = ModDataChecker
    m.IPluginTool, m.ReleaseType, m.VersionInfo = IPluginTool, ReleaseType, VersionInfo
    m.GuessedString, m.PluginSetting = GuessedString, PluginSetting
    m.IPluginInstallerSimple, m.InstallResult, m.PluginState, m.IFileTree = (
        IPluginInstallerSimple, InstallResult, PluginState, IFileTree)
    return m


class FakeMod:
    def __init__(self, name, archive):
        self._name, self._archive = name, archive

    def name(self):
        return self._name

    def installationFile(self):
        return self._archive


class FakeModList:
    def __init__(self, mods):
        self.order = [m.name() for m in mods]
        self.mods = {m.name(): m for m in mods}
        self.active = set()

    def allMods(self):
        return list(self.order)

    def getMod(self, name):
        return self.mods.get(name)

    def priority(self, name):
        return self.order.index(name)

    def setPriority(self, name, priority):
        self.order.remove(name)
        self.order.insert(min(priority, len(self.order)), name)
        return True

    def setActive(self, name, active):
        (self.active.add if active else self.active.discard)(name)


class FakeOrganizer:
    def __init__(self, downloads, mods=(), cancel=()):
        self.downloads = downloads
        self.list = FakeModList(list(mods))
        self.cancel = set(cancel)
        self.installed = []
        self.settings = {}
        self.others = {("Simple Installer", "silent"): False}   # other plugins' settings, as MO2 ships
        self.quiet = []                 # was Quick Install's window off, at each install?

    def modList(self):
        return self.list

    def downloadsPath(self):
        return str(self.downloads)

    def installMod(self, path, name):
        archive = Path(path).name
        self.installed.append(archive)
        self.quiet.append(self.others[("Simple Installer", "silent")])
        if archive in self.cancel:
            return None
        mod = FakeMod(name or archive, str(path))
        self.list.mods[mod.name()] = mod
        self.list.order.append(mod.name())
        return mod

    created = ()

    def refresh(self):
        for mod in self.created:
            self.list.mods[mod.name()] = mod
            self.list.order.append(mod.name())
        self.created = ()

    def createMod(self, name):
        # (As MO2 does: it isn't in the mod list until MO2 refreshes.)
        mod = FakeMod(str(name), "")
        self.created = [*self.created, mod]
        return mod

    def modsPath(self):
        return str(self.downloads.parent / "mods")

    def pluginSetting(self, plugin, key):
        if (plugin, key) in self.others:
            return self.others[(plugin, key)]
        return self.settings.get(key, True)

    def setPluginSetting(self, plugin, key, value):
        if (plugin, key) not in self.others:
            raise RuntimeError(f"no such setting: {plugin} / {key}")
        self.others[(plugin, key)] = value

    def onUserInterfaceInitialized(self, callback):
        self.ui_callback = callback


LIST = "## 01 - TEXTURES\n1000 | file=202,203\n## 02 - INTERFACE\n12604\n266\n"


class AddonTests(unittest.TestCase):
    def setUp(self):
        sys.modules["mobase"] = fake_mobase()
        self.addCleanup(sys.modules.pop, "mobase", None)
        self.plugin = types.ModuleType("SkyrimDownloaded")
        exec(compile(mo2addon.PLUGIN_SOURCE, "SkyrimDownloaded.py", "exec"), self.plugin.__dict__)
        self.tmp = Path(tempfile.mkdtemp())
        self.downloads = self.tmp / "downloads"

    def download_list(self, auto=False):
        """Download a list into an MO2 instance the way SkyrimDownloaded does (plan + .meta files)."""
        inst = self.tmp / "inst"
        inst.mkdir()
        (inst / "ModOrganizer.ini").write_text("[Settings]\ndownload_directory=%BASE_DIR%/downloads\n")
        target = self.target = MO2Target("skyrimspecialedition", instance=inst)
        with FakeNexus() as fake:
            client = NexusClient(GOOD_KEY, base_url=fake.base)
            client.validate()
            plans = resolve(client, parse_list(LIST)[0])
            jobs = jobs_for(plans)
            from skyrimdl.engine import Runner
            Runner(client, target, mode="direct", install=auto).run(jobs)
        self.downloads = inst / "downloads"
        return jobs

    def test_plan_and_install_in_list_order(self):
        jobs = self.download_list()
        plan = json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())["mods"]
        self.assertEqual([(m["mod_id"], m["file_id"]) for m in plan], [(1000, 202), (1000, 203), (12604, 101), (266, 501)])
        # USSEP is already installed as a mod in MO2.
        ussep = FakeMod("USSEP", str(self.downloads / "USSEP-266-4-3-2.7z"))
        other = FakeMod("Something else", "elsewhere.7z")
        org = FakeOrganizer(self.downloads, [other, ussep])
        steps = self.plugin.make_steps(org, str(self.downloads), self.plugin.read_plan(str(self.downloads)))
        self.assertEqual([(s[1], s[2]) for s in steps],
                         [("Pretty Textures 2K-1000-2-0.7z", False), ("Patch-1000-1-1.zip", False),
                          ("SkyUI_5_2_SE-12604-5-2SE.7z", False), ("USSEP-266-4-3-2.7z", True)])
        result = self.plugin.run(org, str(self.downloads), steps)
        self.assertEqual(org.installed, ["Pretty Textures 2K-1000-2-0.7z", "Patch-1000-1-1.zip",
                                         "SkyUI_5_2_SE-12604-5-2SE.7z"])
        self.assertEqual(result["skipped"], ["USSEP-266-4-3-2.7z"])
        # Left pane: the new mods at the bottom, in list order, under the list's separators;
        # USSEP was already installed, so it stays where you had it. All switched on.
        pt2k, patch = "Pretty Textures - Pretty Textures 2K", "Pretty Textures - USSEP Patch, for real"
        self.assertEqual(org.list.order, ["Something else", "USSEP", "01 - TEXTURES_separator", pt2k, patch,
                                          "02 - INTERFACE_separator", "SkyUI"])
        self.assertEqual(org.list.active, {pt2k, patch, "SkyUI", "USSEP"})
        self.assertEqual(len(jobs), 4)

    def test_existing_separator_keeps_its_place(self):
        self.download_list()
        # You already have "02 - INTERFACE" with your own mod under it, and more below.
        mine = [FakeMod(n, "") for n in ("02 - INTERFACE_separator", "My UI Tweak", "Other_separator", "Late Mod")]
        org = FakeOrganizer(self.downloads, mine)
        steps = self.plugin.make_steps(org, str(self.downloads), self.plugin.read_plan(str(self.downloads)))
        self.plugin.run(org, str(self.downloads), steps)
        order = org.list.order
        # SkyUI goes after your own mod under the existing separator; nothing of yours moves.
        self.assertEqual(order[3:], ["02 - INTERFACE_separator", "My UI Tweak", "SkyUI",
                                     "Unofficial Skyrim Special Edition Patch", "Other_separator", "Late Mod"])
        self.assertEqual(order[0], "01 - TEXTURES_separator")  # a new one: where the list has it

    def test_cancelled_install_asks_and_missing_downloads_are_reported(self):
        self.download_list()
        (self.downloads / "SkyUI_5_2_SE-12604-5-2SE.7z").unlink()
        org = FakeOrganizer(self.downloads, cancel={"Pretty Textures 2K-1000-2-0.7z"})
        steps = self.plugin.make_steps(org, str(self.downloads), self.plugin.read_plan(str(self.downloads)))
        asked = []
        result = self.plugin.run(org, str(self.downloads), steps, ask_continue=lambda m: asked.append(m) or True)
        self.assertEqual(result["failed"], ["Pretty Textures 2K-1000-2-0.7z"])
        self.assertEqual(len(asked), 1)
        self.assertEqual(result["missing"], ["SkyUI_5_2_SE"])
        self.assertIn("USSEP-266-4-3-2.7z", result["installed"])

    def test_automatic_mode(self):
        self.download_list(auto=True)
        plan = json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())
        self.assertTrue(plan["auto_install"])
        self.assertEqual(plan["mods"][0]["separator"], "01 - TEXTURES")
        org = FakeOrganizer(self.downloads)
        org.settings["while_downloading"] = False           # install at the end, as before 1.19
        p = self.plugin.createPlugins()[0]
        p.init(org)
        reports = []
        p._report = reports.append
        # One download hasn't arrived yet: wait, then ask after a long quiet spell.
        skyui = self.downloads / "SkyUI_5_2_SE-12604-5-2SE.7z"
        skyui.rename(skyui.with_suffix(".unfinished"))
        self.assertIsNone(p.check_auto(now=1000))
        self.assertIsNone(p.check_auto(now=1100))
        self.assertEqual(p.check_auto(now=1000 + 11 * 60), "ask")
        # It arrives: install everything, once.
        skyui.with_suffix(".unfinished").rename(skyui)
        self.assertEqual(p.check_auto(now=2000), "install")
        p._install(str(self.downloads), self.plugin.read_plan_file(str(self.downloads)))
        self.assertEqual(len(reports[0]["installed"]), 4)
        self.assertIsNone(p.check_auto(now=2100))          # done: not again
        # Switched off in MO2's settings: does nothing.
        org.settings["auto_install"] = False
        self.download_list_again = None
        self.assertIsNone(p.check_auto(now=3000))

    # -- installing while the rest downloads, in list order ---------------------------

    PT2K, PATCH = "Pretty Textures 2K-1000-2-0.7z", "Patch-1000-1-1.zip"
    SKYUI, USSEP = "SkyUI_5_2_SE-12604-5-2SE.7z", "USSEP-266-4-3-2.7z"

    def auto(self, cancel=(), say=True, **settings):
        """The add-on in an MO2 where the list has just been downloaded with installing on."""
        self.jobs = self.download_list(auto=True)
        org = FakeOrganizer(self.downloads, cancel=cancel)
        org.settings.update(settings)
        p = self.plugin.createPlugins()[0]
        p.init(org)
        self.reports, self.asked = [], []
        p._report = self.reports.append
        p._ask = lambda text: self.asked.append(text) or say
        return p, org

    def still_downloading(self, archive):
        path = self.downloads / archive
        path.rename(path.with_name(archive + ".unfinished"))
        meta = path.with_name(archive + ".meta")
        meta.rename(path.with_name(archive + ".unfinished.meta"))

    def arrives(self, archive):
        path = self.downloads / archive
        path.with_name(archive + ".unfinished").rename(path)
        path.with_name(archive + ".unfinished.meta").rename(path.with_name(archive + ".meta"))

    def done(self):
        return self.plugin.done_plans(str(self.downloads))

    def job(self, archive):
        from skyrimdl.downloader import safe_file_name
        return next(j for j in self.jobs if safe_file_name(j.option.file_name) == archive)

    def test_installs_in_list_order_while_the_rest_downloads(self):
        p, org = self.auto()
        self.still_downloading(self.SKYUI)                  # the third of four
        self.assertEqual(p.check_auto(), "some")
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH])        # what's above it, in order
        pt2k, patch = "Pretty Textures - Pretty Textures 2K", "Pretty Textures - USSEP Patch, for real"
        self.assertEqual(org.list.order, ["01 - TEXTURES_separator", pt2k, patch])
        self.assertEqual(org.list.active, {pt2k, patch})
        self.assertEqual((self.reports, self.done()), ([], set()))      # not finished: no summary yet
        self.assertIsNone(p.check_auto())                       # nothing new to do
        p._poll()
        self.assertEqual(len(org.installed), 2)
        # The slow one arrives: the rest is installed, the summary counts all four, and it's done.
        self.arrives(self.SKYUI)
        self.assertEqual(p.check_auto(), "install")
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])
        self.assertEqual(org.list.order, ["01 - TEXTURES_separator", pt2k, patch, "02 - INTERFACE_separator",
                                          "SkyUI", "Unofficial Skyrim Special Edition Patch"])
        self.assertEqual(len(self.reports), 1)
        self.assertEqual(sorted(self.reports[0]["installed"]), sorted([self.PT2K, self.PATCH, self.SKYUI, self.USSEP]))
        self.assertEqual(self.reports[0]["skipped"], [])
        self.assertEqual(len(self.done()), 1)
        self.assertIsNone(p.check_auto())

    def test_a_download_on_its_way_holds_up_everything_below_it(self):
        p, org = self.auto()
        self.still_downloading(self.PT2K)                   # the first in the list
        self.assertIsNone(p.check_auto())
        p._poll()
        self.assertEqual(org.installed, [])

    def test_a_download_the_app_gave_up_on_doesnt_hold_up_the_rest(self):
        p, org = self.auto()
        (self.downloads / self.PT2K).unlink()               # Nexus never served it
        (self.downloads / (self.PT2K + ".meta")).unlink()
        self.still_downloading(self.SKYUI)
        self.assertIsNone(p.check_auto())
        self.target.gave_up(self.jobs[0])                   # ... and SkyrimDownloaded marked it failed
        self.assertEqual(p.check_auto(), "some")
        p._poll()
        self.assertEqual(org.installed, [self.PATCH])
        self.arrives(self.SKYUI)
        self.assertEqual(p.check_auto(), "install")  # nothing else is coming
        p._poll()
        self.assertEqual(org.installed, [self.PATCH, self.SKYUI, self.USSEP])
        self.assertEqual(self.reports[0]["missing"], ["Pretty Textures 2K"])
        self.assertEqual(len(self.done()), 1)

    def test_what_another_run_gave_up_on_is_ignored(self):
        p, org = self.auto()
        (self.downloads / self.plugin.SKIP_FILE).write_text(json.dumps({"plan": "an older run", "files": [202]}))
        self.still_downloading(self.PT2K)
        self.assertIsNone(p.check_auto())

    def test_a_cancelled_install_isnt_tried_again(self):
        p, org = self.auto(cancel={self.PT2K}, questions_last=False)
        self.still_downloading(self.SKYUI)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH])        # asked, carried on
        self.assertEqual(len(self.asked), 1)
        self.assertIsNone(p.check_auto())
        p._poll()
        self.arrives(self.SKYUI)
        p._poll()
        self.assertEqual(org.installed.count(self.PT2K), 1)             # also not at the end
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.reports[0]["failed"], [self.PT2K])
        self.assertEqual(sorted(self.reports[0]["installed"]), sorted([self.PATCH, self.SKYUI, self.USSEP]))

    def test_saying_no_after_a_cancelled_install_stops_it(self):
        p, org = self.auto(cancel={self.PT2K}, say=False, questions_last=False)
        self.still_downloading(self.SKYUI)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K])
        self.assertEqual(len(self.reports), 1)
        self.assertEqual(len(self.done()), 1)
        self.arrives(self.SKYUI)
        self.assertIsNone(p.check_auto())

    def test_an_install_that_errors_counts_as_failed_and_the_rest_goes_on(self):
        p, org = self.auto()
        real = org.installMod

        def install(path, name):
            if Path(path).name == self.PT2K:
                org.installed.append(self.PT2K)
                raise RuntimeError("the archive is broken")
            return real(path, name)
        org.installMod = install
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])
        p._poll()
        self.assertEqual(org.installed[4:], [self.PT2K])        # once more at the end
        self.assertEqual(self.reports[0]["failed"], [self.PT2K])

    def test_a_round_that_breaks_isnt_repeated_every_few_seconds(self):
        p, org = self.auto()
        self.still_downloading(self.SKYUI)
        calls = []
        self.plugin.run = lambda *a, **k: calls.append(1) and {}["broken"]
        p._poll()
        p._poll()
        self.assertEqual(len(calls), 1)
        self.assertIsNone(p.check_auto())

    def test_the_tools_menu_tries_a_cancelled_install_again(self):
        p, org = self.auto(cancel={self.PT2K})
        self.still_downloading(self.SKYUI)
        p._poll()
        org.cancel.clear()
        p.display()
        self.assertEqual(org.installed.count(self.PT2K), 2)

    def test_a_download_mo2_hid_after_installing_it_doesnt_hold_up_the_rest(self):
        # MO2's "hide downloads after installation" marks the download's .meta removed=true.
        p, org = self.auto()
        plan_file = self.downloads / mo2addon.PLAN_FILE     # MO2 saved them under other names than
        plan = json.loads(plan_file.read_text())            # Nexus gave: only the .meta says what's what
        for mod in plan["mods"]:
            mod["archive"] = "as Nexus named it " + mod["archive"]
        plan_file.write_text(json.dumps(plan))
        self.still_downloading(self.SKYUI)
        p._poll()
        for archive in (self.PT2K, self.PATCH):
            meta = self.downloads / (archive + ".meta")
            meta.write_text(meta.read_text() + "\nremoved=true\n")
        self.assertIsNone(p.check_auto())                   # still waiting for SkyUI, nothing else
        self.arrives(self.SKYUI)
        self.assertEqual(p.check_auto(), "install")
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])
        self.assertEqual(self.reports[0]["missing"], [])
        # Hidden but not installed (its mod was removed, say): still a download of the list.
        steps = self.plugin.make_steps(FakeOrganizer(self.downloads), str(self.downloads),
                                       self.plugin.read_plan(str(self.downloads)))
        self.assertEqual([s[1:] for s in steps[:2]], [(self.PT2K, False), (self.PATCH, False)])

    def test_downloads_that_didnt_change_arent_read_again(self):
        self.download_list()
        opened = []

        def counting(path, *args, **kwargs):
            opened.append(os.path.basename(str(path)))
            return open(path, *args, **kwargs)
        self.plugin.open = counting
        first = self.plugin.meta_index(str(self.downloads))
        self.assertEqual(len(opened), 4)
        self.assertEqual(self.plugin.meta_index(str(self.downloads)), first)
        self.assertEqual(len(opened), 4)                    # 3,000 downloads, looked at every few seconds
        meta = self.downloads / (self.SKYUI + ".meta")
        meta.write_text(meta.read_text() + "\npaused=true\n")
        self.assertNotIn((12604, 101), self.plugin.meta_index(str(self.downloads)))
        self.assertEqual(opened[4:], [self.SKYUI + ".meta"])

    # -- the add-on says what it's doing, so the app can show why nothing is installing -----

    def status(self):
        plan = json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())
        return mo2addon.read_status(plan), plan

    def test_the_addon_reports_what_it_is_waiting_for(self):
        p, org = self.auto(install_while_downloading=None)
        self.assertIsNone(self.status()[0])                 # MO2 hasn't looked at this plan yet
        self.still_downloading(self.SKYUI)
        p._poll()
        status, plan = self.status()
        self.assertEqual((status["plan"], status["state"]), (plan["id"], "waiting"))
        self.assertEqual((status["total"], status["arrived"], status["installed"]), (4, 3, 2))
        self.assertEqual(status["waiting_for"], "SkyUI_5_2_SE")
        text = mo2addon.status_text(status, plan, now=status["at"] + 5)
        self.assertIn("2 of 4 installed", text)
        self.assertIn("waiting for SkyUI_5_2_SE", text)
        self.arrives(self.SKYUI)
        p._poll()
        status, plan = self.status()
        self.assertEqual((status["state"], status["installed"]), ("done", 4))
        self.assertIn("4 of 4 installed", mo2addon.status_text(status, plan, now=status["at"] + 5))

    def test_the_status_isnt_written_into_the_downloads_folder(self):
        # MO2 watches that folder and re-reads its whole downloads list when a file in it changes.
        p, org = self.auto()
        self.still_downloading(self.SKYUI)
        before = sorted(f.name for f in self.downloads.iterdir())
        p._poll()
        p._poll()
        self.assertEqual(sorted(f.name for f in self.downloads.iterdir()), before)

    def test_the_first_download_holding_everything_up_is_named(self):
        p, org = self.auto()
        self.still_downloading(self.PT2K)
        p._poll()
        status, plan = self.status()
        self.assertEqual((status["state"], status["installed"], status["waiting_for"]),
                         ("waiting", 0, "Pretty Textures 2K"))

    def test_an_addon_that_never_reports_is_pointed_out(self):
        self.download_list(auto=True)
        plan = json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())
        made = float(plan["id"])
        self.assertEqual(mo2addon.status_text(None, plan, now=made + 5), "")       # give MO2 a moment
        text = mo2addon.status_text(None, plan, now=made + 60)
        self.assertIn("restart Mod Organizer 2", text)
        other = {"plan": "an older run", "state": "done", "at": made, "total": 1, "installed": 1}
        self.assertIn("restart Mod Organizer 2", mo2addon.status_text(other, plan, now=made + 60))

    def test_a_silent_addon_is_probably_showing_a_window(self):
        p, org = self.auto()
        self.still_downloading(self.SKYUI)
        p._poll()
        status, plan = self.status()
        status = dict(status, state="installing", now="Pretty Textures")
        text = mo2addon.status_text(status, plan, now=status["at"] + 300)
        self.assertIn("Pretty Textures", text)
        self.assertIn("window in MO2", text)

    def test_switched_off_in_mo2_is_said(self):
        p, org = self.auto(auto_install=False)
        p._poll()
        status, plan = self.status()
        self.assertEqual(status["state"], "off")
        self.assertIn("switched off in MO2", mo2addon.status_text(status, plan, now=status["at"] + 1))

    def test_a_round_installs_a_few_and_looks_again(self):
        p, org = self.auto()
        self.plugin.ROUND = 1
        self.still_downloading(self.SKYUI)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K])        # then the timer comes round again
        self.assertEqual(self.status()[0]["installed"], 1)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH])

    def test_saying_yes_to_installing_what_is_here_goes_through_every_round(self):
        p, org = self.auto(while_downloading=False)
        self.plugin.ROUND = 1
        self.plugin.WAIT_BEFORE_ASKING = -1                 # it has been quiet long enough
        self.still_downloading(self.SKYUI)
        for _ in range(5):
            p._poll()
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.USSEP])
        self.assertEqual(len(self.reports), 1)              # one summary, at the end

    def test_installing_by_hand_from_the_tools_menu_does_it_all_at_once(self):
        p, org = self.auto(auto_install=False)
        self.plugin.ROUND = 1
        p.display()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])

    def test_a_download_that_looks_damaged_isnt_installed_by_itself(self):
        # Seen: an archive twice the size Nexus gives was installed as a mod with 1 file in it.
        p, org = self.auto()
        patch = self.job(self.PATCH)
        patch.damaged = True
        self.target.gave_up(patch)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.SKYUI, self.USSEP])
        self.assertIn(self.status()[1]["id"], self.done())
        self.assertIn(self.PATCH, "\n".join(str(r.get("left_out")) for r in self.reports))

    def test_a_download_given_up_on_is_still_installed_if_it_turns_up(self):
        p, org = self.auto()
        patch = self.job(self.PATCH)
        self.target.gave_up(patch)                          # e.g. stuck at 0 B/s, then it came through
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])

    def meta(self, archive):
        return (self.downloads / (archive + ".meta")).read_text()

    # -- the app's "Install mods" button: install what's downloaded, now ------------------------

    def install_now(self, **settings):
        p, org = self.auto(**settings)
        mo2addon.write_plan(self.downloads, self.jobs, auto_install=True, install_now=True)
        return p, org

    def test_install_mods_installs_what_is_there_without_waiting_for_the_rest(self):
        p, org = self.install_now()
        self.plugin.ROUND = 1
        self.still_downloading(self.SKYUI)
        for _ in range(5):
            p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.USSEP])    # list order, a round at a time
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.reports), 1)
        self.assertEqual(self.reports[0]["missing"], ["SkyUI_5_2_SE"])
        self.assertIn(self.status()[1]["id"], self.done())
        self.assertEqual(self.status()[0]["state"], "done")

    def test_install_mods_works_with_automatic_installing_switched_off_in_mo2(self):
        p, org = self.install_now(auto_install=False)       # you pressed the button: that's asking
        p._poll()
        self.assertEqual(len(org.installed), 4)

    # -- MO2's "Quick Install" window (name + OK) for mods without installer options -----------

    def test_quick_install_s_window_is_skipped_and_the_list_s_name_is_used(self):
        p, org = self.auto()
        p._poll()
        self.assertEqual(org.quiet, [True, True, True, True])
        self.assertIn("Pretty Textures - Pretty Textures 2K", org.list.mods)    # the name from the list
        self.assertIs(org.others[("Simple Installer", "silent")], False)        # put back afterwards

    def test_it_is_put_back_when_an_install_goes_wrong(self):
        p, org = self.auto()
        org.installMod = lambda path, name: (_ for _ in ()).throw(RuntimeError("boom"))
        self.plugin.run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        p._poll()
        self.assertIs(org.others[("Simple Installer", "silent")], False)

    def test_someone_who_already_had_it_off_keeps_it_off(self):
        p, org = self.auto()
        org.others[("Simple Installer", "silent")] = True
        p._poll()
        self.assertIs(org.others[("Simple Installer", "silent")], True)

    def test_the_window_can_be_kept(self):
        p, org = self.auto(quick_install=False)
        p._poll()
        self.assertEqual(org.quiet, [False, False, False, False])

    def test_an_mo2_without_that_setting_still_installs(self):
        p, org = self.auto()
        del org.others[("Simple Installer", "silent")]
        org.quiet = None
        org.installMod = lambda path, name, real=FakeOrganizer.installMod: (
            org.installed.append(Path(path).name), FakeMod(name, str(path)))[1]
        p._poll()
        self.assertEqual(len(org.installed), 4)

    def test_two_mods_with_one_name_get_names_of_their_own(self):
        # (With the window skipped nobody is asked for another name: MO2 would ask to merge or replace.)
        jobs = self.download_list(auto=True)
        from dataclasses import replace
        for job in jobs[2:]:
            job.plan.mod = replace(job.plan.mod, name="Same Title")
        mo2addon.write_plan(self.downloads, jobs, auto_install=True)
        names = [m["name"] for m in json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())["mods"]]
        self.assertEqual(len({n.lower() for n in names}), 4, names)
        self.assertEqual(names[2], "Same Title")
        self.assertIn("Same Title", names[3])

    def test_installed_downloads_are_hidden_in_mo2_s_downloads_tab(self):
        # MO2 hides by itself only what is installed from its Downloads tab; with thousands of
        # downloads in that tab MO2 gets slow. "removed=true" in the .meta is what its hide does.
        p, org = self.auto()
        before = (self.downloads / (self.PT2K + ".meta")).read_bytes()
        self.assertNotIn(b"\r\r", before)                   # (the app writes plain Windows line ends)
        self.still_downloading(self.SKYUI)
        p._poll()
        after = (self.downloads / (self.PT2K + ".meta")).read_bytes()
        self.assertIn(b"removed=true", after)
        self.assertNotIn(b"removed=false", after)
        self.assertEqual(after.replace(b"removed=true", b"removed=false"), before)  # nothing else touched
        self.assertTrue((self.downloads / self.PT2K).exists())                      # the file stays
        self.assertIn("removed=true", self.meta(self.PATCH))
        self.assertNotIn("removed=true", self.meta(self.USSEP))                     # not installed yet
        self.arrives(self.SKYUI)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])   # each once
        self.assertIn("removed=true", self.meta(self.USSEP))

    def test_a_hidden_download_whose_mod_was_removed_is_installed_again(self):
        # (Not waited for as if it still had to download - it would hold up everything below it.)
        p, org = self.auto()
        saved = self.downloads / "SkyUI saved under another name.7z"
        (self.downloads / self.SKYUI).rename(saved)
        meta = self.downloads / (self.SKYUI + ".meta")
        meta.write_text(meta.read_text().replace("removed=false", "removed=true"))
        meta.rename(saved.with_name(saved.name + ".meta"))
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, saved.name, self.USSEP])

    def test_a_download_whose_install_was_cancelled_stays_in_the_list(self):
        p, org = self.auto(cancel=[self.PATCH])
        p._poll()
        self.assertNotIn("removed=true", self.meta(self.PATCH))
        self.assertIn("removed=true", self.meta(self.PT2K))

    def test_hiding_can_be_switched_off_in_mo2(self):
        p, org = self.auto(hide_installed=False)
        p._poll()
        self.assertEqual(len(org.installed), 4)
        self.assertNotIn("removed=true", self.meta(self.PT2K))

    def test_a_meta_without_the_line_gets_it(self):
        self.auto()
        meta = self.downloads / (self.PT2K + ".meta")
        meta.write_text("\r\n".join(l for l in meta.read_text().splitlines() if not l.startswith("removed=")) + "\r\n",
                        newline="")
        self.assertTrue(self.plugin.hide_download(str(self.downloads / self.PT2K)))
        odd = self.downloads / (self.PATCH + ".meta")       # one with doubled line ends, as 1.19.3 and
        odd.write_bytes(odd.read_bytes().replace(b"\r\n", b"\r\r\n"))     # older wrote on Windows
        was = odd.read_bytes()
        self.assertTrue(self.plugin.hide_download(str(self.downloads / self.PATCH)))
        self.assertEqual(odd.read_bytes(), was.replace(b"removed=false", b"removed=true"))
        self.assertTrue(meta.read_bytes().endswith(b"\r\nremoved=true\r\n"))
        self.assertFalse(self.plugin.hide_download(str(self.downloads / self.PT2K)))    # already hidden

    def not_a_mod(self, archive):
        """MO2 saved this download as a program, the way a tool's installer comes."""
        path = self.downloads / archive
        exe = path.with_suffix(".exe")
        path.rename(exe)
        path.with_name(archive + ".meta").rename(exe.with_name(exe.name + ".meta"))
        return exe.name

    def test_a_program_in_the_list_isnt_installed_as_a_mod(self):
        # Seen: "Mod Organizer 2 wasn't installed (cancelled or failed)" for MO2's own installer,
        # after MO2 said the file type exe isn't supported.
        p, org = self.auto()
        exe = self.not_a_mod(self.PATCH)
        for _ in range(3):
            p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.SKYUI, self.USSEP])
        self.assertEqual(self.asked, [])                    # no question about it
        self.assertEqual(len(self.reports), 1)
        self.assertEqual(self.reports[0]["not_mods"], [exe])
        self.assertEqual(self.reports[0]["failed"], [])

    def test_a_program_in_the_list_doesnt_keep_the_rounds_going(self):
        p, org = self.auto()
        self.not_a_mod(self.PATCH)
        self.still_downloading(self.SKYUI)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K])
        self.assertIsNone(p.check_auto())                   # nothing more until SkyUI arrives
        self.arrives(self.SKYUI)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.SKYUI, self.USSEP])

    def test_installing_by_hand_leaves_programs_alone_too(self):
        p, org = self.auto(auto_install=False)
        exe = self.not_a_mod(self.PATCH)
        p.display()
        self.assertEqual(org.installed, [self.PT2K, self.SKYUI, self.USSEP])
        self.assertEqual(self.reports[0]["not_mods"], [exe])

    def test_nothing_is_worked_out_again_while_nothing_changed(self):
        p, org = self.auto()
        self.still_downloading(self.SKYUI)
        p._poll()                                           # installs the two above it
        calls = []
        real = self.plugin.make_steps
        self.plugin.make_steps = lambda *a, **k: calls.append(1) or real(*a, **k)
        p._poll()
        first = len(calls)
        p._poll()
        p._poll()
        self.assertEqual(len(calls), first)                 # 3,000 downloads, every 4 seconds
        self.arrives(self.SKYUI)
        p._poll()
        self.assertEqual(org.installed, [self.PT2K, self.PATCH, self.SKYUI, self.USSEP])

    def test_plugin_metadata_and_install_into_mo2(self):
        p = self.plugin.createPlugins()[0]
        self.assertEqual(p.displayName(), "SkyrimDownloaded: install downloaded mods")
        self.assertTrue(p.init(object()))
        mo2 = self.tmp / "MO2"
        (mo2 / "plugins").mkdir(parents=True)
        (mo2 / "ModOrganizer.exe").write_text("")
        self.assertFalse(mo2addon.addon_installed(mo2 / "ModOrganizer.exe"))
        where = mo2addon.install_addon(mo2 / "ModOrganizer.exe")
        self.assertEqual(where, mo2 / "plugins" / "SkyrimDownloaded.py")
        self.assertTrue(mo2addon.addon_installed(mo2 / "ModOrganizer.exe"))
        # An add-on from an older SkyrimDownloaded: there, but to be updated.
        self.assertFalse(mo2addon.addon_out_of_date(mo2 / "ModOrganizer.exe"))
        where.write_text("# the add-on of an older version", encoding="utf-8")
        self.assertFalse(mo2addon.addon_installed(mo2 / "ModOrganizer.exe"))
        self.assertTrue(mo2addon.addon_out_of_date(mo2 / "ModOrganizer.exe"))
        where.unlink()
        self.assertFalse(mo2addon.addon_out_of_date(mo2 / "ModOrganizer.exe"))

    # -- installer options: the options installer is on only during this add-on's own run --

    def test_options_are_picked_only_while_the_add_on_installs(self):
        p, org = self.auto()
        path = self.downloads / mo2addon.PLAN_FILE
        plan = json.loads(path.read_text())
        plan.update(options=True, setup={}, known=[{"id": 1, "name": "Immersive Armors", "files": []}],
                    status=str(self.tmp / "mo2-installing.json"))
        path.write_text(json.dumps(plan))
        during = []
        install = org.installMod
        org.installMod = lambda path, name: during.append(self.plugin.PICKING["on"]) or install(path, name)
        p._poll()
        self.assertEqual(during, [True, True, True, True])
        self.assertFalse(self.plugin.PICKING["on"])

    def test_the_report_says_what_was_picked(self):
        p, org = self.auto()
        path = self.downloads / mo2addon.PLAN_FILE
        plan = json.loads(path.read_text())
        plan.update(options=True, setup={}, known=[], status=str(self.tmp / "mo2-installing.json"))
        path.write_text(json.dumps(plan))
        install = org.installMod

        def with_options(path, name):
            self.plugin._note(name, "picked", patches=2, unsure=["Look: couldn't tell"])
            self.plugin._note(name + " B", "window", why="its installer file can't be read")
            return install(path, name)
        org.installMod = with_options
        del p._report                       # the real one, with its message box caught
        said = []
        self.plugin.QMessageBox = types.SimpleNamespace(information=lambda parent, title, text: said.append(text))
        p._poll()
        self.assertEqual(len(said), 1)
        self.assertIn("Installer options chosen without a window for 4 mod(s): 8 ticked because they go with mods "
                      "in your list, 4 choice(s) left as the author set them.", said[0])
        self.assertIn("MO2's own window was used for 4", said[0])
        self.assertIn("mo2-options.txt", said[0])
        self.assertEqual(self.plugin.PICKING["notes"], [])

    # -- "Plugin not found": a mod switched on while MO2 is still refreshing --

    def test_mods_are_switched_on_once_mo2_has_finished_refreshing(self):
        # Switched on during a refresh, MO2 doesn't know the mod's plugins yet: it says
        # "Plugin not found: X.esp" in a box and leaves the plugin off.
        self.download_list()
        org = FakeOrganizer(self.downloads)
        waiting = []
        org.onNextRefresh = lambda callback, now=True: waiting.append((callback, now))
        steps = self.plugin.make_steps(org, str(self.downloads), self.plugin.read_plan(str(self.downloads)))
        self.plugin.run(org, str(self.downloads), steps)
        self.assertEqual(org.list.active, set())                # not yet: MO2 says when
        self.assertEqual([now for _, now in waiting], [True])   # at once if it isn't refreshing
        waiting[0][0]()
        self.assertEqual(len(org.list.active), 4)

    def test_the_next_mods_wait_until_the_last_ones_are_switched_on(self):
        # Not in the middle of the next install: MO2 would be switching mods on inside it.
        p, org = self.auto()
        self.still_downloading(self.SKYUI)
        waiting = []
        org.onNextRefresh = lambda callback, now=True: waiting.append(callback)
        p._poll()
        self.assertEqual((len(org.installed), org.list.active), (2, set()))
        self.arrives(self.SKYUI)
        p._poll()
        self.assertEqual(len(org.installed), 2)             # MO2 is still refreshing
        waiting.pop(0)()
        self.assertEqual(len(org.list.active), 2)
        p._poll()
        self.assertEqual(len(org.installed), 4)
        # An MO2 that never says it has finished doesn't hold the list up for good.
        self.assertEqual(len(org.list.active), 2)
        later = self.plugin.time.time() + self.plugin.WAIT_FOR_REFRESH + 1
        with mock.patch.object(self.plugin.time, "time", lambda: later):
            p._poll()
        self.assertEqual(len(org.list.active), 4)
        waiting.pop(0)()                                    # said after all: nothing happens twice
        self.assertEqual(self.plugin.WAITING["pending"], [])

    def test_an_mo2_that_cant_say_when_gets_them_switched_on_at_once(self):
        self.download_list()
        org = FakeOrganizer(self.downloads)
        org.onNextRefresh = lambda callback, now=True: 1 / 0
        steps = self.plugin.make_steps(org, str(self.downloads), self.plugin.read_plan(str(self.downloads)))
        self.plugin.run(org, str(self.downloads), steps)
        self.assertEqual(len(org.list.active), 4)

    def test_ok_is_pressed_on_mo2_s_plugin_not_found_box_and_the_plugin_switched_on(self):
        p, org = self.auto()

        class Box:
            def __init__(self, text):
                self._text, self.closed = text, False

            def text(self):
                return self._text

            def accept(self):
                self.closed = True
        found = Box("Plugin not found: ChillwindDepths.esp")
        other = Box("Something else went wrong")
        showing = [found]
        self.plugin.QMessageBox = Box
        self.plugin.QApplication = types.SimpleNamespace(activeModalWidget=lambda: showing[0])
        p._press_ok()
        self.assertFalse(found.closed)                      # not this add-on's doing: yours to read
        self.plugin.PICKING["run"] = True
        self.addCleanup(self.plugin.stop_picking)
        p._press_ok()
        self.assertTrue(found.closed)
        showing[0] = other
        p._press_ok()
        self.assertFalse(other.closed)                      # any other box stays for you
        showing[0] = None
        p._press_ok()
        # afterwards the plugin MO2 couldn't find is switched on, as it would have been
        states = {"ChillwindDepths.esp": self.plugin.mobase.PluginState.INACTIVE}
        org.pluginList = lambda: types.SimpleNamespace(state=states.get, setState=states.__setitem__)
        p._unfound.append("NotThereYet.esp")
        states["NotThereYet.esp"] = self.plugin.mobase.PluginState.MISSING
        p._poll()                                           # the add-on's regular look
        self.assertEqual(states["ChillwindDepths.esp"], self.plugin.mobase.PluginState.ACTIVE)
        self.assertEqual(p._unfound, ["NotThereYet.esp"])   # MO2 doesn't know it yet: tried again later
        states["NotThereYet.esp"] = self.plugin.mobase.PluginState.INACTIVE
        p._poll()
        self.assertEqual((states["NotThereYet.esp"], p._unfound), (self.plugin.mobase.PluginState.ACTIVE, []))

    def test_ok_is_pressed_on_mo2_s_load_order_box(self):
        p, org = self.auto()
        closed = []

        class Box:
            def text(self):
                return "failed to restore load order for Landscape - v1.5.97-Only Fixes.esp"

            def accept(self):
                closed.append(1)
        self.plugin.QMessageBox = Box
        self.plugin.QApplication = types.SimpleNamespace(activeModalWidget=Box)
        p._press_ok()
        self.assertEqual((len(closed), p._unfound, p._pressed), (1, [], 0))
        self.assertEqual(p._reordered, 1)

        # also while the mods are being switched on, which is when MO2 reads the plugins again
        during = []

        def work():
            p._press_ok()
            during.append((len(closed), p._poll()))         # and no next round starts inside of it
        with mock.patch.object(p, "check_auto", side_effect=AssertionError("started a round")):
            self.plugin.after_refresh(org, work)
        self.assertEqual(during, [(2, None)])

    def test_the_load_order_box_is_closed_at_any_time(self):
        # MO2 shows it while it starts too, before its window is there and the add-on has work
        timers = []

        class Timer:
            def __init__(self):
                self.timeout = types.SimpleNamespace(connect=lambda f: setattr(self, "what", f))
                timers.append(self)

            def start(self, every):
                self.every = every
        self.plugin.QTimer = Timer
        p, org = self.auto()
        self.assertEqual([t.what for t in timers], [p._press_ok])
        closed = []

        class Box:
            def text(self):
                return "failed to restore load order for B.esp"

            def accept(self):
                closed.append(1)
        self.plugin.QMessageBox = Box
        self.plugin.QApplication = types.SimpleNamespace(activeModalWidget=Box)
        timers[0].what()
        self.assertEqual(closed, [1])
        org.ui_callback(None)
        self.assertEqual([t.what for t in timers], [p._press_ok, p._poll])

    def test_after_a_load_order_box_the_order_is_saved_so_it_doesnt_come_back(self):
        p, org = self.auto()
        places = {"B.esp": 7}
        saved = []
        org.pluginList = lambda: types.SimpleNamespace(
            priority=lambda name: places.get(name, -1), setPriority=lambda name, to: saved.append((name, to)))
        install, at = org.installMod, []

        def with_box(path, name):
            at.append(list(saved))
            if len(at) == 2:
                p._misplaced |= {"B.esp", "Gone.esp"}
            return install(path, name)
        org.installMod = with_box
        p._poll()
        self.assertEqual(at, [[], [], [("B.esp", 7)], [("B.esp", 7)]])      # right after that install, once

    def test_mods_whose_switching_on_was_cut_short_are_switched_on_next_time(self):
        p, org = self.auto()
        waiting = []
        org.onNextRefresh = lambda callback, now=True: waiting.append(callback)
        p._poll()                               # MO2 is closed before these are switched on
        self.assertEqual(org.list.active, set())
        self.plugin.WAITING["pending"].clear()
        names = [n for n in org.list.order if not n.endswith("_separator")]
        for name in names:                      # (where each mod's files are)
            folder = self.tmp / "mods" / name
            folder.mkdir(parents=True)
            (folder / (name[:6] + ".esp")).write_text("")
            org.list.mods[name].absolutePath = lambda folder=folder: str(folder)
        states = {name[:6] + ".esp": self.plugin.mobase.PluginState.INACTIVE for name in names}
        org.pluginList = lambda: types.SimpleNamespace(state=states.get, setState=states.__setitem__)
        org.onNextRefresh = lambda callback, now=True: callback()
        again = self.plugin.createPlugins()[0]  # MO2 started again
        again.init(org)
        again._report = lambda result: None
        again._poll()
        again._poll()
        self.assertEqual(org.list.active, set(names))
        self.assertEqual(set(states.values()), {self.plugin.mobase.PluginState.ACTIVE})
        states[next(iter(states))] = self.plugin.mobase.PluginState.INACTIVE   # you switch one off
        again._poll()
        self.assertIn(self.plugin.mobase.PluginState.INACTIVE, states.values())

    def test_the_report_counts_the_load_order_boxes(self):
        p, org = self.auto()
        del p._report
        p._reordered = 8
        said = []
        self.plugin.QMessageBox = types.SimpleNamespace(information=lambda parent, title, text: said.append(text))
        p._poll()
        self.assertIn('MO2\'s "failed to restore load order" box came up 8 time(s)', said[0])
        self.assertEqual(p._reordered, 0)

    def test_the_report_counts_the_boxes_it_closed(self):
        p, org = self.auto()
        install = org.installMod

        def with_box(path, name):
            p._pressed += 1
            return install(path, name)
        org.installMod = with_box
        del p._report
        said = []
        self.plugin.QMessageBox = types.SimpleNamespace(information=lambda parent, title, text: said.append(text))
        p._poll()
        self.assertIn('MO2\'s "Plugin not found" box came up 4 time(s)', said[0])
        self.assertEqual(p._pressed, 0)

    def test_the_data_folder_installer_is_on_for_every_run_of_the_add_on(self):
        p, org = self.auto()                        # a plan without installer options
        during = []
        install = org.installMod
        org.installMod = lambda path, name: during.append(self.plugin.PICKING["run"]) or install(path, name)
        p._poll()
        self.assertEqual(during, [True, True, True, True])
        self.assertFalse(self.plugin.PICKING["run"])

    def test_the_report_says_where_the_data_folder_was_set(self):
        p, org = self.auto()
        path = self.downloads / mo2addon.PLAN_FILE
        plan = json.loads(path.read_text())
        plan.update(status=str(self.tmp / "mo2-installing.json"))
        path.write_text(json.dumps(plan))
        install = org.installMod
        first = []

        def with_data(path, name):
            self.plugin._note(name, "data", where="Data", left=[] if first else ["loader.exe"])
            first.append(name)
            return install(path, name)
        org.installMod = with_data
        del p._report
        said = []
        self.plugin.QMessageBox = types.SimpleNamespace(information=lambda parent, title, text: said.append(text))
        p._poll()
        self.assertIn("Data folder set without a window for 4 mod(s); 1 of them have files beside it that were "
                      "not installed", said[0])
        self.assertIn("mo2-options.txt", said[0])

    def test_a_plan_without_options_leaves_installers_to_mo2(self):
        p, org = self.auto()
        during = []
        install = org.installMod
        org.installMod = lambda path, name: during.append(self.plugin.PICKING["on"]) or install(path, name)
        p._poll()
        self.assertEqual(during, [False, False, False, False])


if __name__ == "__main__":
    unittest.main()
