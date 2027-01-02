"""Old and new versions of a file: which took which one's place, what an update may pick, and
clearing the old downloads away."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from skyrimdl import mo2addon, oldfiles, session, updates
from skyrimdl.engine import ModPlan, jobs_for, learn_links, resolve
from skyrimdl.gameversion import GameTarget
from skyrimdl.links import ListEntry, parse_list
from skyrimdl.managers.mo2 import MO2Target, read_installed
from skyrimdl.nexus import ModInfo, NexusClient
from skyrimdl.selection import FileOption, annotate

from tests.fake_nexus import GOOD_KEY, FakeNexus

AE = GameTarget.from_settings("1.6.1170", "Steam")
GAME = "skyrimspecialedition"


def file(file_id, name="Lux", category="MAIN", version="1", size=10, **more):
    return FileOption.from_api(dict({
        "file_id": file_id, "name": name, "version": version, "category_id": 1 if category == "MAIN" else 4,
        "category_name": category,
        "size_in_bytes": size, "file_name": f"{name}-50-{file_id}.7z", "uploaded_timestamp": file_id,
        "description": ""}, **more))


def plan(files, selected, links=None, mod_id=50, title="Lux"):
    return ModPlan(ListEntry(GAME, mod_id), mod=ModInfo.from_api(GAME, {
        "mod_id": mod_id, "name": title, "available": True, "status": "published"}),
        options=list(files), selected=list(selected), newer_than=links)


class LinkTests(unittest.TestCase):
    def test_the_lookup_keeps_which_file_replaced_which(self):
        with FakeNexus() as fake:
            fake.state["new_upload"] = True
            client = NexusClient(GOOD_KEY, base_url=fake.base)
            p = resolve(client, parse_list("1000 | file=205\n")[0], target=AE)[0]
        self.assertEqual(p.newer_than, {202: 205})
        self.assertEqual(p.older_files(205), [202])
        self.assertEqual(p.older_files(202), [])

    def test_older_versions_all_the_way_back_but_not_one_you_also_picked(self):
        p = plan([], [4], {1: 2, 2: 4, 3: 4, 8: 9, 4: 1})       # 4 -> 1: a loop must not hang
        self.assertEqual(p.older_files(4), [1, 2, 3])
        p.selected = [4, 2]
        self.assertEqual(p.older_files(4), [3])         # (1 is an older one of 2)

    def test_switching_to_a_newer_file_is_remembered_and_saved(self):
        # One Nexus doesn't link: "moved to old versions; is this its replacement?" - you said yes.
        p = plan([file(1, category="OLD_VERSION"), file(2)], [1], {})
        updates.apply([updates.Update(p, p.options[0], p.options[1], "moved to old versions")])
        self.assertEqual((p.selected, p.older_files(2)), ([2], [1]))
        again = session.Restored(json.loads(json.dumps(session.snapshot(list_text="", list_path="", plans=[p]))))
        self.assertEqual(again.plans[0].older_files(2), [1])

    def test_a_session_from_before_learns_the_links_without_a_request(self):
        data = session.snapshot(list_text="", list_path="", plans=[plan([file(2)], [2], {})])
        del data["plans"][0]["newer_than"]
        p = session.Restored(json.loads(json.dumps(data))).plans[0]
        self.assertIsNone(p.newer_than)
        asked = []

        class Cache:
            def get(self, key, max_age=None):
                asked.append(key)
                return {"files": [], "file_updates": [{"old_file_id": 1, "new_file_id": 2}]}
        learn_links([p], Cache())
        learn_links([p], Cache())
        self.assertEqual(asked, [f"/games/{GAME}/mods/50/files.json"])
        self.assertEqual(p.older_files(2), [1])

    def test_the_install_plan_says_what_each_file_replaces(self):
        folder = Path(tempfile.mkdtemp())
        p = plan([file(2), file(7, name="Patch")], [2, 7], {1: 2})
        mo2addon.write_plan(folder, jobs_for([p]))
        mods = json.loads((folder / mo2addon.PLAN_FILE).read_text())["mods"]
        self.assertEqual([m.get("replaces") for m in mods], [[1], None])
        # An update installs just the updated file, under the name it has in the whole list.
        mo2addon.write_plan(folder, jobs_for([p]), auto_install=True, only={2})
        plan_ = json.loads((folder / mo2addon.PLAN_FILE).read_text())
        self.assertEqual([(m["name"], m["file_id"]) for m in plan_["mods"]], [("Lux - Lux", 2)])
        self.assertEqual([m["file_id"] for m in plan_["listed"]], [2, 7])


class FitTests(unittest.TestCase):
    def check(self, files, links, selected=1, target=AE, before=None):
        annotate(files, target)
        p = plan([before or files[0]], [selected], {})

        class Client:
            def files_and_updates(self, game, mod_id, fresh=False):
                return [f.raw for f in files], [{"old_file_id": a, "new_file_id": b} for a, b in links]

            def mod(self, game, mod_id, fresh=False):
                return p.mod
        found, errors = updates.check_updates(Client(), [p], target)
        self.assertEqual(errors, [])
        return p, found

    def test_the_newest_one_that_fits_your_game_is_taken(self):
        p, found = self.check([file(1, "Lux for 1.6.1170", "OLD_VERSION"), file(2, "Lux for 1.6.1170"),
                               file(3, "Lux for 1.6.1179")], [(1, 2), (2, 3)])
        self.assertEqual([(u.new.file_id, u.unfit) for u in found], [(2, "")])
        go, left = updates.ready(found)
        self.assertEqual(([u.new.file_id for u in go], left), ([2], []))

    def test_one_for_another_game_version_only_isnt_taken_by_itself(self):
        p, found = self.check([file(1, "Lux for 1.6.1170"), file(3, "Lux for 1.6.1179")], [(1, 3)])
        go, left = updates.ready(found)
        self.assertEqual(go, [])
        self.assertEqual(len(left), 1)
        self.assertTrue(left[0].unfit)
        self.assertIn(left[0].unfit, left[0].label)         # Check for updates says it too

    def test_a_guess_is_left_to_you(self):
        p, found = self.check([file(1, category="OLD_VERSION"), file(2, "Lux Remade")], [], before=file(1))
        self.assertIsNotNone(found[0].new)
        go, left = updates.ready(found)
        self.assertEqual((go, len(left)), ([], 1))

    def test_the_same_file_relabelled_is_nothing_to_download(self):
        p, found = self.check([file(1)], [])
        found = [updates.Update(p, p.options[0], p.options[0], "same file, updated")]
        self.assertEqual(updates.ready(found), ([], []))

    def test_mods_known_to_be_behind(self):
        fine, behind = plan([file(2)], [2], {1: 2}), plan([file(1, category="OLD_VERSION"), file(2)], [1], {1: 2})
        unfit = plan([file(1), file(3, "Lux for 1.6.1179")], [1], {1: 3})
        for p in (fine, behind, unfit):
            annotate(p.options, AE)
        self.assertEqual([updates.behind(p) for p in (fine, behind, unfit)], [False, True, False])


class BackwardLinkTests(unittest.TestCase):
    """Some authors' uploads are linked the wrong way round on Nexus: the current file "replaced"
    by one uploaded before it, which is archived (and which Nexus no longer lets MO2 download)."""
    RAW = [{"old_file_id": 1, "new_file_id": 3}, {"old_file_id": 3, "new_file_id": 9},
           {"old_file_id": 9, "new_file_id": 2}]

    def test_a_newer_file_is_never_one_uploaded_earlier(self):
        from skyrimdl.nexus import file_links
        self.assertEqual(file_links(self.RAW), {1: 3, 3: 9, 2: 9})

    def session_plan(self, selected, files=None, links=None, **more):
        from skyrimdl import session
        p = plan(files or [file(9, version="0.3.6"), file(3, category="OLD_VERSION"), file(2, category="ARCHIVED")],
                 selected)
        p.newer_than = links or {1: 3, 3: 9, 9: 2}          # as 1.23 saved them
        p.reason = "updated to the newer file"
        for k, v in more.items():
            setattr(p, k, v)
        return session._plan_from(json.loads(json.dumps(session._plan_to(p))))

    def test_a_pick_that_ended_up_on_such_a_file_is_put_right(self):
        p = self.session_plan([2])
        self.assertEqual([m.entry.mod_id for m in updates.mend([p], None)], [50])
        self.assertEqual(p.selected, [9])
        self.assertIn(2, p.older_files(9))          # installed already? Then 9 goes over it
        self.assertEqual(updates.mend([p], None), [])

    def test_one_that_nothing_links_any_more_is_picked_again(self):
        p = self.session_plan([5], [file(9), file(5, category="ARCHIVED")], {9: 4, 4: 5})
        self.assertEqual(len(updates.mend([p], None)), 1)
        self.assertEqual(p.selected, [9])

    def test_an_old_file_you_picked_yourself_stays(self):
        p = self.session_plan([2], picked_by="hand", reason="")
        self.assertEqual(updates.mend([p], None), [])
        self.assertEqual(p.selected, [2])


class OldDownloadTests(unittest.TestCase):
    def setUp(self):
        self.inst = Path(tempfile.mkdtemp())
        (self.inst / "ModOrganizer.ini").write_text("[Settings]\ndownload_directory=%BASE_DIR%/downloads\n")
        self.downloads = self.inst / "downloads"
        self.downloads.mkdir()
        self.target = MO2Target(GAME, instance=self.inst)
        self.target.LOOK_EVERY = 0
        self.plan = plan([file(1, category="OLD_VERSION"), file(2)], [2], {1: 2})
        self.gone = []

    def download(self, name, file_id, size=10):
        (self.downloads / name).write_bytes(b"x" * size)
        (self.downloads / (name + ".meta")).write_text(f"[General]\nmodID=50\nfileID={file_id}\n")

    def install(self, name, file_id="", archive=""):
        folder = self.inst / "mods" / name
        folder.mkdir(parents=True)
        (folder / "meta.ini").write_text(f"[General]\nmodid=50\ninstallationFile={archive}\n" + (
            f"[installedFiles]\n1\\modid=50\n1\\fileid={file_id}\nsize=1\n" if file_id else ""))

    def sweep(self):
        def recycle(paths):
            self.gone += [p.name for p in paths]
            for p in paths:
                p.unlink()
        return [p.name for p in oldfiles.sweep(self.target, [self.plan], recycle=recycle)]

    def test_the_old_download_goes_once_the_new_one_is_here(self):
        self.download("Lux v1.7z", 1)
        self.download("Other.7z", 99)
        self.assertEqual(self.sweep(), [])                  # the new one isn't here yet
        self.download("Lux-50-2.7z", 2, size=4)
        self.assertEqual(self.sweep(), [])                  # it is, but not all of it
        self.download("Lux-50-2.7z", 2)
        self.assertEqual(self.sweep(), ["Lux v1.7z"])
        self.assertEqual(self.gone, ["Lux v1.7z", "Lux v1.7z.meta"])
        self.assertEqual(sorted(p.name for p in self.downloads.iterdir()),
                         ["Lux-50-2.7z", "Lux-50-2.7z.meta", "Other.7z", "Other.7z.meta"])
        self.assertEqual(self.sweep(), [])

    def test_one_still_installed_stays_until_it_is_replaced(self):
        self.download("Lux v1.7z", 1)
        self.download("Lux-50-2.7z", 2)
        self.install("Lux", file_id=1)
        self.assertEqual(self.sweep(), [])

    def test_also_when_mo2_only_noted_the_archive(self):
        self.download("Lux v1.7z", 1)
        self.download("Lux-50-2.7z", 2)
        self.install("Lux", archive="C:\\\\MO2\\\\downloads\\\\Lux v1.7z")
        self.assertIn("lux v1.7z", read_installed(self.inst / "mods")["archives"])
        self.assertTrue(oldfiles.is_installed(self.target, self.plan, 1, self.target.installed()))
        self.assertEqual(self.sweep(), [])

    def test_an_old_version_you_also_picked_stays(self):
        self.download("Lux v1.7z", 1)
        self.download("Lux-50-2.7z", 2)
        self.plan.selected = [1, 2]
        self.assertEqual(self.sweep(), [])

    def test_what_couldnt_be_moved_isnt_counted(self):
        self.download("Lux v1.7z", 1)
        self.download("Lux-50-2.7z", 2)
        self.assertEqual(oldfiles.sweep(self.target, [self.plan], recycle=lambda paths: None), [])

    @unittest.skipUnless(sys.platform == "win32", "the Recycle Bin is Windows'")
    def test_the_recycle_bin_for_real(self):
        self.download("Lux v1.7z", 1)
        self.download("Lux-50-2.7z", 2)
        self.assertEqual([p.name for p in oldfiles.sweep(self.target, [self.plan])], ["Lux v1.7z"])
        self.assertFalse((self.downloads / "Lux v1.7z").exists())
        self.assertFalse((self.downloads / "Lux v1.7z.meta").exists())
        self.assertTrue((self.downloads / "Lux-50-2.7z").exists())


if __name__ == "__main__":
    unittest.main()
