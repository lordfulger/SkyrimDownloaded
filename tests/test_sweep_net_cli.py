"""The command line, run for real against the pretend Nexus."""
import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from skyrimdl import cli, config, links, nexus
from skyrimdl.managers.mo2 import MO2Target
from skyrimdl.nexuscache import DiskCache

from tests.fake_nexus import GOOD_KEY, PAYLOADS, FakeNexus

SE = "https://www.nexusmods.com/skyrimspecialedition/mods/"


class CliCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.fake = FakeNexus()
        self.fake.__enter__()
        self.addCleanup(self.fake.__exit__, None, None, None)
        real, cache = nexus.NexusClient, DiskCache(self.tmp / "cache.json")
        self.addCleanup(cache.flush)
        for patch in (mock.patch.object(cli, "NexusClient",
                                        lambda key, **kw: real(key, base_url=self.fake.base, **kw)),
                      mock.patch.object(cli.nexuscache, "shared", lambda: cache),
                      mock.patch.object(config, "config_dir", lambda: self.tmp / "settings")):
            patch.start()
            self.addCleanup(patch.stop)
        self.instance = self.tmp / "mo2"
        self.instance.mkdir()
        (self.instance / "ModOrganizer.exe").write_text("")
        (self.instance / "ModOrganizer.ini").write_text("[General]\ngameName=Skyrim Special Edition\n")
        self.downloads = self.instance / "downloads"
        self.list = self.tmp / "list.txt"
        self.list.write_text("12604\n")
        self.store = config.choices_path(self.list)

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([args[0], str(self.list), "--key", GOOD_KEY, *args[1:]])
        return code, out.getvalue()

    def run_list(self, *args):
        return self.cli("run", "--manager", "mo2", "--mo2-instance", str(self.instance), "-y", *args)


class RunTests(CliCase):
    def test_direct_downloads_the_list(self):
        code, out = self.run_list("--mode", "direct")
        self.assertEqual(code, 0, out)
        self.assertIn("Done: 1 done", out)
        self.assertIn(str(self.downloads), out)
        self.assertEqual((self.downloads / "SkyUI_5_2_SE-12604-5-2SE.7z").read_bytes(), PAYLOADS[101])
        code, out = self.run_list("--mode", "direct")
        self.assertEqual(code, 0, out)
        self.assertIn("already in the downloads folder", out)

    def test_handoff_sends_the_links(self):
        sent = []
        with mock.patch.object(MO2Target, "handoff", lambda target, url, install=True: sent.append(url)):
            code, out = self.run_list("--mode", "handoff")
        self.assertEqual(code, 0, out)
        self.assertEqual(sent, ["nxm://skyrimspecialedition/mods/12604/files/101"])
        self.assertIn("Sending links to Mod Organizer 2", out)

    def test_dry_run_downloads_nothing(self):
        self.list.write_text("12604\n1000 | match=2K\n999\n")
        code, out = self.run_list("--dry-run", "--compat", "--export", str(self.tmp / "shared.txt"))
        self.assertEqual(code, 0, out)
        self.assertIn("2 files from 2 mods", out)
        self.assertIn("!! Gone Mod", out)
        self.assertFalse(self.downloads.exists())
        self.assertEqual(config.load_choices(self.store)["skyrimspecialedition/1000"], [202])
        self.assertIn("1000", (self.tmp / "shared.txt").read_text(encoding="utf-8"))

    def test_missing_requirements_are_added_to_the_list(self):
        self.list.write_text("1000 | match=2K\n")
        code, out = self.run_list("--dry-run", "--add-requirements")
        self.assertEqual(code, 0, out)
        self.assertEqual({e.mod_id for e in links.parse_list(self.list.read_text(encoding="utf-8"))[0]},
                         {1000, 12604, 30379})

    def test_a_wrong_key_says_so(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["run", str(self.list), "--key", "nope"])
        self.assertEqual(code, 1)
        self.assertIn("login failed", out.getvalue())


class UpdatesTests(CliCase):
    def test_apply_keeps_who_picked_what(self):
        key = "skyrimspecialedition/"
        self.list.write_text("1000\n12604\n")
        self.store.write_text(json.dumps({"version": 1, "mods": {
            key + "1000": {"files": [202], "by": "hand"}, key + "12604": {"files": [101], "by": "setup"}}}))
        self.fake.state["new_upload"] = True
        code, out = self.cli("updates", "--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("Switched 1 file", out)
        self.assertEqual(config.load_choices(self.store)[key + "1000"], [205])
        owners = config.load_choice_owners(self.store)
        self.assertEqual(owners[key + "1000"], "hand")
        self.assertNotIn(owners[key + "12604"], ("hand", "kept"))   # My setup still decides this one


class ListFileTests(CliCase):
    TEXT = f"## M\u00f6bel\n{SE}12604 # f\u00fcr sp\u00e4ter\n"

    def test_a_list_saved_by_an_older_editor_is_read_right(self):
        for encoding in ("utf-8", "utf-8-sig", "cp1252", "utf-16"):
            with self.subTest(encoding):
                self.list.write_bytes(self.TEXT.replace("\n", "\r\n").encode(encoding))
                self.assertEqual(links.read_list(self.list), self.TEXT)

    def test_one_odd_byte_doesnt_spoil_the_rest(self):
        self.list.write_bytes(self.TEXT.encode("utf-8") + b"# caf\xe9\n")
        self.assertEqual(links.read_list(self.list), self.TEXT + "# caf\ufffd\n")

    def test_the_command_line_reads_it_too(self):
        self.list.write_bytes(self.TEXT.encode("utf-16"))
        code, out = self.run_list("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("1 files from 1 mods", out)

    def test_requirements_added_to_a_utf16_list_can_be_read_back(self):
        self.list.write_bytes("1000 | match=2K # f\u00fcr\n".encode("utf-16"))
        code, out = self.run_list("--dry-run", "--add-requirements")
        self.assertEqual(code, 0, out)
        text = links.read_list(self.list)
        self.assertIn("f\u00fcr", text)
        self.assertEqual({e.mod_id for e in links.parse_list(text)[0]}, {1000, 12604, 30379})


class OutputTests(CliCase):
    def test_a_name_the_console_cant_show_doesnt_end_the_run(self):
        pipe = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        self.list.write_text("12604\n")
        with mock.patch.dict("tests.fake_nexus.MODS", {12604: dict(
                name="\u4e2d\u6587 SkyUI", mod_id=12604, version="1", available=True, status="published")}), \
                mock.patch.object(sys, "stdout", pipe):
            code = cli.main(["run", str(self.list), "--key", GOOD_KEY, "--manager", "mo2",
                             "--mo2-instance", str(self.instance), "-y", "--dry-run"])
            pipe.flush()
        self.assertEqual(code, 0)
        self.assertIn(b"?? SkyUI", pipe.buffer.getvalue())


class StopTests(CliCase):
    def test_ctrl_c_stops_the_rest_of_the_downloads(self):
        from skyrimdl import engine
        from skyrimdl.links import ListEntry
        from skyrimdl.selection import FileOption
        got = []

        def download(urls, dest, **how):
            time.sleep(0.02)
            got.append(dest)
            return dest

        def event(job):
            if job.state == engine.DONE and len(got) > 2:
                raise KeyboardInterrupt
        options = [FileOption(i, f"F{i}", f"f{i}.7z", "1", 1, 10) for i in range(40)]
        jobs = [engine.Job(engine.ModPlan(ListEntry("skyrimspecialedition", o.file_id), None, [o], [o.file_id]), o)
                for o in options]
        client = mock.Mock(**{"download_links.return_value": ["x"]})
        with mock.patch.object(engine, "download", download), \
                mock.patch.object(MO2Target, "after_download", return_value=""):
            with self.assertRaises(KeyboardInterrupt):
                engine.Runner(client, MO2Target("skyrimspecialedition", downloads=self.tmp), mode="direct",
                              on_event=event).run(jobs)
        self.assertLess(len(got), 12)


if __name__ == "__main__":
    unittest.main()
