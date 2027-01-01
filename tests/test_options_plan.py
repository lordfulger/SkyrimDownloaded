"""The install plan tells the MO2 add-on what the list has, so it can tick installer options."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from skyrimdl import engine, mo2addon
from skyrimdl.setup import Setup


def job(mod_id, title, file_id, preview="", name="Main"):
    plan = SimpleNamespace(title=title, entry=SimpleNamespace(mod_id=mod_id, section=""), older_files=lambda file_id: [])
    option = SimpleNamespace(file_id=file_id, name=name, file_name=f"{title}-{mod_id}-{file_id}.7z",
                             raw={"content_preview_link": preview})
    return SimpleNamespace(plan=plan, option=option)


def tree(*paths):
    root = {"children": []}
    for path in paths:
        node = root
        *folders, name = path.split("/")
        for folder in folders:
            child = next((c for c in node["children"] if c["name"] == folder), None)
            if child is None:
                child = {"name": folder, "type": "directory", "children": []}
                node["children"].append(child)
            node = child
        node["children"].append({"name": name, "type": "file"})
    return root


PREVIEWS = {
    "ia": tree("Hothtrooper44_ArmorCompilation.esp", "Hothtrooper44_Armor_Ecksstra.esp",
               "Hothtrooper44_ArmorCompilation.bsa", "textures/a.dds"),
    "cs": tree("SKSE/Plugins/CommunityShaders.dll", "SKSE/Plugins/CommunityShaders.ini", "readme.txt"),
    "patch": tree("fomod/ModuleConfig.xml", "01 Main/IA - Patch.esp"),
}


class KnownTests(unittest.TestCase):
    def known(self, jobs, **more):
        self.asked = []

        def fetch(url, cache=None):
            self.asked.append(url)
            return PREVIEWS.get(url)
        return mo2addon.known_mods(jobs, fetch=fetch, **more)

    def test_each_mod_of_the_list_with_the_files_it_brings(self):
        known = self.known([job(100, "Immersive Armors", 1, "ia"), job(200, "Community Shaders", 2, "cs"),
                            job(100, "Immersive Armors", 3, "patch", name="Patch")])
        self.assertEqual(known, [
            {"id": 100, "name": "Immersive Armors",
             "files": ["Hothtrooper44_ArmorCompilation.bsa", "Hothtrooper44_ArmorCompilation.esp",
                       "Hothtrooper44_Armor_Ecksstra.esp", "IA - Patch.esp"]},
            {"id": 200, "name": "Community Shaders", "files": ["CommunityShaders.dll"]}])

    def test_a_file_nexus_shows_nothing_of_still_counts_by_name(self):
        known = self.known([job(300, "SkyUI", 5, ""), job(400, "Other", 6, "gone")])
        # "blind": not all of its files are known - an option named after it goes by the name
        self.assertEqual(known, [{"id": 300, "name": "SkyUI", "files": [], "blind": True},
                                 {"id": 400, "name": "Other", "files": [], "blind": True}])
        self.assertEqual(self.asked, ["gone"])
        known = self.known([job(100, "Immersive Armors", 1, "ia"), job(100, "Immersive Armors", 9, "gone")])
        self.assertEqual((len(known[0]["files"]), known[0].get("blind")), (3, True))

    def test_stopping_or_running_out_of_time_leaves_the_names(self):
        stop = threading.Event()
        stop.set()
        jobs = [job(100, "Immersive Armors", 1, "ia")]
        nothing = [{"id": 100, "name": "Immersive Armors", "files": [], "blind": True}]
        self.assertEqual(self.known(jobs, cancel=stop), nothing)
        self.assertEqual(self.known(jobs, budget=0), nothing)

    class Cache(dict):
        def get(self, key, max_age=None):
            return dict.get(self, key)

        def put(self, key, data):
            self[key] = data

    def test_only_the_telling_names_are_kept_not_whole_file_lists(self):
        cache = self.Cache()
        jobs = [job(100, "Immersive Armors", 1, "ia"), job(400, "Other", 6, "gone")]
        first = self.known(jobs, cache=cache)
        self.assertEqual(cache, {"preview:names:ia": ["Hothtrooper44_ArmorCompilation.bsa",
                                                      "Hothtrooper44_ArmorCompilation.esp",
                                                      "Hothtrooper44_Armor_Ecksstra.esp"]})
        self.assertEqual(self.known(jobs, cache=cache), first)
        self.assertEqual(self.asked, ["gone"])              # the other one came from what was kept
        # a whole file list Check list already saved is used, not fetched again
        cache.clear()
        cache["preview:cs"] = PREVIEWS["cs"]
        known = self.known([job(200, "Community Shaders", 2, "cs")], cache=cache)
        self.assertEqual((known[0]["files"], self.asked), (["CommunityShaders.dll"], []))

    def test_nexus_s_newer_file_lists_are_read_too(self):
        # Files uploaded since June 2026: a flat list with sizes and hashes. 1.20 read "no files"
        # out of every one of them, and kept that answer.
        newer = {"version": 1, "archive": {}, "repacked": {}, "files": [
            {"file_path": "main/kcf.esm", "file_size": 1, "file_hashes": {}},
            {"file_path": "fomod/ModuleConfig.xml", "file_size": 1, "file_hashes": {}}]}
        PREVIEWS["kcf"] = newer
        self.addCleanup(PREVIEWS.pop, "kcf")
        jobs = [job(79564, "Keyword Compatibility Framework", 1, "kcf")]
        self.assertEqual(self.known(jobs), [{"id": 79564, "name": "Keyword Compatibility Framework",
                                            "files": ["kcf.esm"]}])
        cache = self.Cache({"preview:files:kcf": [], "preview:kcf": newer})     # as 1.20 left them
        self.assertEqual(self.known(jobs, cache=cache)[0]["files"], ["kcf.esm"])
        self.assertEqual(self.asked, [])

    def test_a_downloaded_archive_says_itself_what_is_in_it(self):
        # Nexus's older file lists (most of a long list) are gone; the archive is right there.
        import zipfile
        downloads = Path(tempfile.mkdtemp())
        jobs = [job(3808, "Footprints", 1, "gone"), job(79564, "KCF", 2, ""), job(5, "Not here yet", 3, "gone")]
        with zipfile.ZipFile(downloads / "Footprints-3808-1.7z", "w") as z:     # (a zip, whatever its name)
            z.writestr("Footprints.esp", "x")
        (downloads / "KCF-79564-2.7z").write_bytes(b"7z")
        listed = []

        def lister(path):
            listed.append(path.name)
            return {"Footprints-3808-1.7z": ["Footprints.esp", "Footprints.bsa", "readme.txt"],
                    "KCF-79564-2.7z": ["fomod/ModuleConfig.xml", "main/kcf.esm"]}.get(path.name)
        cache = self.Cache()
        known = self.known(jobs, cache=cache, downloads=downloads, lister=lister)
        self.assertEqual(known, [{"id": 3808, "name": "Footprints", "files": ["Footprints.bsa", "Footprints.esp"]},
                                 {"id": 79564, "name": "KCF", "files": ["kcf.esm"]},
                                 {"id": 5, "name": "Not here yet", "files": [], "blind": True}])
        self.assertEqual(self.asked, ["gone"])              # only for the one that isn't downloaded
        self.assertEqual(sorted(listed), ["Footprints-3808-1.7z", "KCF-79564-2.7z"])
        self.assertEqual(self.known(jobs, cache=cache, downloads=downloads, lister=lister), known)
        self.assertEqual(len(listed), 2)                    # kept: not read again
        # an archive that can't be read: as before, whatever Nexus shows
        (downloads / "Not here yet-5-3.7z").write_bytes(b"?")
        PREVIEWS["gone"] = tree("Late.esp")
        self.addCleanup(PREVIEWS.pop, "gone")
        self.assertEqual(self.known(jobs, cache=cache, downloads=downloads, lister=lister)[2],
                         {"id": 5, "name": "Not here yet", "files": ["Late.esp"]})

    def test_archives_are_read_for_real(self):
        import zipfile
        downloads = Path(tempfile.mkdtemp())
        with zipfile.ZipFile(downloads / "Thing-7-1.7z", "w") as z:     # our job() names everything .7z
            z.writestr("Data/Thing.esp", "x")
        known = mo2addon.known_mods([SimpleNamespace(
            plan=SimpleNamespace(title="Thing", entry=SimpleNamespace(mod_id=7, section="")),
            option=SimpleNamespace(file_id=1, name="Main", file_name="Thing-7-1.zip", raw={}))], downloads=downloads)
        self.assertEqual(known, [{"id": 7, "name": "Thing", "files": [], "blind": True}])   # not that file
        (downloads / "Thing-7-1.7z").rename(downloads / "Thing-7-1.zip")
        known = mo2addon.known_mods([SimpleNamespace(
            plan=SimpleNamespace(title="Thing", entry=SimpleNamespace(mod_id=7, section="")),
            option=SimpleNamespace(file_id=1, name="Main", file_name="Thing-7-1.zip", raw={}))], downloads=downloads)
        self.assertEqual(known, [{"id": 7, "name": "Thing", "files": ["Thing.esp"]}])

    def test_it_says_how_far_it_is(self):
        seen = []
        self.known([job(100, "A mod", 1, "ia"), job(200, "B mod", 2, "cs")],
                   on_progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(seen[-1], (2, 2))


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.downloads = Path(tempfile.mkdtemp())
        self.jobs = [job(100, "Immersive Armors", 1), job(200, "Community Shaders", 2)]

    def plan(self):
        return json.loads((self.downloads / mo2addon.PLAN_FILE).read_text())

    def test_the_plan_carries_the_setup_and_what_the_list_has(self):
        known = [{"id": 100, "name": "Immersive Armors", "files": ["x.esp"]}]
        mo2addon.write_plan(self.downloads, self.jobs, options={"setup": {"when_unsure": "ask"}, "known": known})
        plan = self.plan()
        self.assertIs(plan["options"], True)
        self.assertEqual((plan["setup"], plan["known"]), ({"when_unsure": "ask"}, known))

    def test_without_them_mo2_s_own_windows_stay(self):
        mo2addon.write_plan(self.downloads, self.jobs)
        self.assertFalse(self.plan().get("options"))
        self.assertNotIn("known", self.plan())

    def test_the_plan_is_swapped_in_whole(self):
        # MO2's add-on reads these every few seconds: it must never find half of one.
        import os
        from unittest import mock
        swaps, real = [], os.replace

        def replace(new, old):
            swaps.append((Path(new).name, Path(old).name, bool(json.loads(Path(new).read_text()))))
            return real(new, old)
        with mock.patch("os.replace", replace):
            mo2addon.write_plan(self.downloads, self.jobs)
            mo2addon.write_given_up(self.downloads, 2)
        self.assertEqual(swaps, [(mo2addon.PLAN_FILE + ".new", mo2addon.PLAN_FILE, True),
                                 (mo2addon.SKIP_FILE + ".new", mo2addon.SKIP_FILE, True)])
        self.assertEqual(sorted(p.name for p in self.downloads.iterdir()), [mo2addon.PLAN_FILE, mo2addon.SKIP_FILE])

    def test_a_file_held_open_doesnt_lose_the_plan(self):
        from unittest import mock
        with mock.patch("os.replace", side_effect=PermissionError("in use")), mock.patch("time.sleep"):
            mo2addon.write_plan(self.downloads, self.jobs)
        self.assertEqual(len(self.plan()["mods"]), 2)
        self.assertEqual([p.name for p in self.downloads.iterdir()], [mo2addon.PLAN_FILE])

    def test_installer_options_for_a_method(self):
        setup = Setup()
        self.assertIsNone(mo2addon.installer_options("manual", setup, self.jobs))
        fetch = lambda url, cache=None: None   # noqa: E731
        auto = mo2addon.installer_options("automatic", setup, self.jobs, fetch=fetch)
        self.assertEqual(auto["setup"]["when_unsure"], "default")
        self.assertEqual([m["name"] for m in auto["known"]], ["Immersive Armors", "Community Shaders"])
        self.assertEqual(mo2addon.installer_options("assisted", setup, self.jobs, fetch=fetch)["setup"]["when_unsure"],
                         "ask")


class Manager:
    name = "Mod Organizer 2"

    def __init__(self):
        self.prepared = []

    def prepare(self, jobs, install=False, now=False, options=None, only=None, layout=None):
        self.prepared.append(options)
        return list(jobs)

    def wrong_size(self, option):
        return None

    def existing(self, option):
        return Path("there.7z")

    def gave_up(self, job):
        pass


class RunnerTests(unittest.TestCase):
    def jobs(self):
        return [engine.Job(plan=j.plan, option=j.option) for j in [job(100, "Immersive Armors", 1)]]

    def runner(self, options):
        self.manager = Manager()
        runner = engine.Runner(None, self.manager, mode="handoff", options=options)
        runner._set_separators = lambda jobs: None
        return runner

    def test_the_run_hands_them_to_the_manager(self):
        asked = []
        runner = self.runner(lambda jobs: asked.append(len(jobs)) or {"setup": {}, "known": []})
        runner.install_only(self.jobs())
        self.assertEqual((asked, self.manager.prepared), ([1], [{"setup": {}, "known": []}]))

    def test_trouble_with_them_doesnt_stop_the_run(self):
        runner = self.runner(lambda jobs: 1 / 0)
        with self.assertLogs("skyrimdl", "ERROR"):
            runner.install_only(self.jobs())
        self.assertEqual(self.manager.prepared, [None])


if __name__ == "__main__":
    unittest.main()
