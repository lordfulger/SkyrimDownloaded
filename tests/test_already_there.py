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
