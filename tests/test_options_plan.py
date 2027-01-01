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
    plan = SimpleNamespace(title=title, entry=SimpleNamespace(mod_id=mod_id, section=""))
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
        self.assertEqual(known, [{"id": 300, "name": "SkyUI", "files": []},
                                 {"id": 400, "name": "Other", "files": []}])
        self.assertEqual(self.asked, ["gone"])

    def test_stopping_or_running_out_of_time_leaves_the_names(self):
        stop = threading.Event()
        stop.set()
        jobs = [job(100, "Immersive Armors", 1, "ia")]
        self.assertEqual(self.known(jobs, cancel=stop), [{"id": 100, "name": "Immersive Armors", "files": []}])
        self.assertEqual(self.known(jobs, budget=0), [{"id": 100, "name": "Immersive Armors", "files": []}])

    def test_only_the_telling_names_are_kept_not_whole_file_lists(self):
        class Cache(dict):
            def get(self, key, max_age=None):
                return dict.get(self, key)

            def put(self, key, data):
                self[key] = data
        cache = Cache()
        jobs = [job(100, "Immersive Armors", 1, "ia"), job(400, "Other", 6, "gone")]
        first = self.known(jobs, cache=cache)
        self.assertEqual(cache, {"preview:files:ia": ["Hothtrooper44_ArmorCompilation.bsa",
                                                      "Hothtrooper44_ArmorCompilation.esp",
                                                      "Hothtrooper44_Armor_Ecksstra.esp"]})
        self.assertEqual(self.known(jobs, cache=cache), first)
        self.assertEqual(self.asked, ["gone"])              # the other one came from what was kept
        # a whole file list Check list already saved is used, not fetched again
        cache.clear()
        cache["preview:cs"] = PREVIEWS["cs"]
        known = self.known([job(200, "Community Shaders", 2, "cs")], cache=cache)
        self.assertEqual((known[0]["files"], self.asked), (["CommunityShaders.dll"], []))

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

    def prepare(self, jobs, install=False, now=False, options=None):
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
