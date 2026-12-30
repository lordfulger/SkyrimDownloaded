"""Files that are already in the mod manager's downloads folder aren't sent to it again.

Seen with MO2 asking "Download again?": Nexus gives some files an exact size of 0 bytes
(only the size in KB is right), and the app took the 0 at its word."""
import tempfile
import unittest
from pathlib import Path

from skyrimdl import engine
from skyrimdl.engine import FAILED, SKIPPED, jobs_for
from skyrimdl.links import ListEntry
from skyrimdl.nexus import ModInfo, NexusClient
from skyrimdl.selection import FileOption

from tests.test_handoff_lost import FakeManager


def option(file_id=1, **sizes):
    return FileOption.from_api({"file_id": file_id, "name": "Road Signs", "file_name": "Road Signs 1.1.7z",
                                "version": "1.1", "category_id": 2, **sizes})


class ZeroSizeTests(unittest.TestCase):
    def test_zero_bytes_from_nexus_isnt_a_size(self):
        opt = option(size_in_bytes=0, size_kb=43682, size=43682)
        self.assertIsNone(opt.size_bytes)
        self.assertEqual(opt.approx_bytes, 43682 * 1024)
        self.assertTrue(opt.size_matches(44730682))         # the real file: 43,682 KB and a bit
        self.assertFalse(opt.size_matches(21440978263))

    def test_an_exact_size_still_counts(self):
        opt = option(size_in_bytes=44730682, size_kb=43682)
        self.assertTrue(opt.size_matches(44730682))
        self.assertFalse(opt.size_matches(44730683))


class AlreadyThereTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.manager = FakeManager(self.tmp)

    def run_one(self, opt, on_disk, **runner):
        (self.tmp / "Road Signs 1.1.7z").write_bytes(b"x" * on_disk)
        plan = engine.ModPlan(ListEntry("skyrimspecialedition", 1), ModInfo("skyrimspecialedition", 1, "M"),
                              options=[opt], selected=[opt.file_id])
        jobs = jobs_for([plan])
        run = engine.Runner(NexusClient("test-key"), self.manager, mode="handoff", **runner)
        run.NEVER_STARTED, run.START_GRACE = 0.6, 0.3
        run.run(jobs)
        return jobs[0]

    def test_a_file_already_there_isnt_sent_again_when_nexus_says_zero_bytes(self):
        job = self.run_one(option(size_in_bytes=0, size_kb=3), on_disk=3400)
        self.assertEqual((job.state, self.manager.links), (SKIPPED, []))

    def test_a_file_there_with_another_size_isnt_sent_again_and_says_so(self):
        # MO2 would only ask "Download again?" and save a second copy under another name.
        job = self.run_one(option(size_in_bytes=5000, size_kb=5), on_disk=9000)
        self.assertEqual((job.state, self.manager.links), (FAILED, []))
        self.assertIn("may be damaged", job.note)
        self.assertIn("Delete", job.note)

    def test_download_again_still_sends_it(self):
        job = self.run_one(option(size_in_bytes=5000, size_kb=5), on_disk=9000, redownload=True)
        self.assertEqual(self.manager.links, [1])


if __name__ == "__main__":
    unittest.main()


class AnotherNameTests(unittest.TestCase):
    """MO2 doesn't always save a file under the name Nexus gives for it. Seen with
    "Journeyman - A Fast Travel Overhaul (1.2.2) 92220 ...7z", saved without the "(1.2.2)":
    the app never saw it arrive and sent the link again and again."""

    def setUp(self):
        from skyrimdl.managers.mo2 import MO2Target
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "ModOrganizer.ini").write_text("[Settings]\ndownload_directory=%BASE_DIR%/downloads\n")
        self.downloads = self.tmp / "downloads"
        self.downloads.mkdir()
        self.target = MO2Target("skyrimspecialedition", instance=self.tmp)
        self.target.LOOK_EVERY = 0                          # (it looks at the folder once a second)
        self.option = FileOption.from_api({
            "file_id": 871019, "name": "Journeyman (1.2.2)", "version": "1.2.2", "category_id": 1,
            "file_name": "Journeyman (1.2.2) 92220 1.2.2 oPpNfLhxF.7z", "size_in_bytes": 4000})

    def saved(self, name, size=4000, file_id=871019):
        (self.downloads / name).write_bytes(b"x" * size)
        (self.downloads / (name + ".meta")).write_text(
            f"[General]\ngameName=SkyrimSE\nmodID=92220\nfileID={file_id}\ninstalled=false\n")

    def test_a_download_saved_under_another_name_is_found_by_its_file_id(self):
        self.assertIsNone(self.target.existing(self.option))
        self.assertEqual(self.target.download_state(self.option), "")
        self.saved("Journeyman 92220 1.2.2 oPpNfLhxF.7z.unfinished", size=10)
        self.assertEqual(self.target.download_state(self.option), "downloading")
        (self.downloads / "Journeyman 92220 1.2.2 oPpNfLhxF.7z.unfinished").unlink()
        (self.downloads / "Journeyman 92220 1.2.2 oPpNfLhxF.7z.unfinished.meta").unlink()
        self.saved("Journeyman 92220 1.2.2 oPpNfLhxF.7z")
        self.assertEqual(self.target.download_state(self.option), "done")
        self.assertEqual(self.target.existing(self.option).name, "Journeyman 92220 1.2.2 oPpNfLhxF.7z")
        self.assertIsNone(self.target.wrong_size(self.option))

    def test_it_isnt_sent_again(self):
        self.saved("Journeyman 92220 1.2.2 oPpNfLhxF.7z")
        sent = []
        self.target.handoff = lambda url, install=True: sent.append(url)
        plan = engine.ModPlan(ListEntry("skyrimspecialedition", 92220), ModInfo("skyrimspecialedition", 92220, "J"),
                              options=[self.option], selected=[871019])
        jobs = jobs_for([plan])
        engine.Runner(NexusClient("test-key"), self.target, mode="handoff").run(jobs)
        self.assertEqual((jobs[0].state, sent), (SKIPPED, []))

    def test_another_file_s_download_isnt_taken_for_it(self):
        self.saved("Journeyman 92220 1.2.1 old.7z", file_id=555)
        self.assertIsNone(self.target.existing(self.option))

    def test_a_finished_copy_counts_even_with_a_stuck_second_download_next_to_it(self):
        # (MO2 was sent the link again, started a second copy and that one hung.)
        name = "Journeyman (1.2.2) 92220 1.2.2 oPpNfLhxF.7z"
        self.saved(name)
        (self.downloads / (name + ".unfinished")).write_bytes(b"x" * 10)
        self.assertEqual(self.target.download_state(self.option), "done")
