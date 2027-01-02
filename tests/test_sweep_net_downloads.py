"""Downloading, and knowing what is in the downloads folder."""
import errno
import io
import json
import os
import struct
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from skyrimdl import downloader, engine, mo2addon
from skyrimdl.links import ListEntry
from skyrimdl.managers import MO2Target, VortexTarget
from skyrimdl.managers import mo2
from skyrimdl.nexus import ModInfo, NexusClient
from skyrimdl.selection import FileOption

GAME = "skyrimspecialedition"


def seven_zip(size, rest=40):
    """A 7z archive of ``size`` bytes, as far as its own header is concerned."""
    return b"7z\xbc\xaf\x27\x1c\0\4" + bytes(4) + struct.pack("<QQ", size - 32 - rest, rest) + bytes(size - 28)


def zipped(size=3000, comment=b""):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("textures/a.dds", bytes(size))
        z.comment = comment
    return out.getvalue()


def option(file_id=1, name="Mod.7z", size=None, kb=None):
    return FileOption.from_api({"file_id": file_id, "name": f"F{file_id}", "file_name": name, "version": "1",
                                "category_id": 1, "size_in_bytes": size, "size_kb": kb})


def jobs(*options):
    plan = engine.ModPlan(ListEntry(GAME, 1), ModInfo(GAME, 1, "M"), list(options), [o.file_id for o in options])
    return engine.jobs_for([plan])


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class WholeArchiveTests(Case):
    """Nexus's own number for a file is wrong at times. Seen: 5 complete downloads of a real list,
    one of 20.0 GB where Nexus says 9.2 GB, called damaged on every run and never installed."""

    def setUp(self):
        super().setUp()
        self.target = MO2Target(GAME, downloads=self.tmp)

    def check(self, data, name="Mod.7z", **size):
        """What is said about this file: "there" or "damaged"."""
        (self.tmp / name).write_bytes(data)
        opt = option(name=name, **size)
        there, wrong = self.target.existing(opt), self.target.wrong_size(opt)
        self.assertNotEqual(bool(there), bool(wrong))
        return "there" if there else "damaged"

    def test_7z(self):
        whole = seven_zip(5000)
        self.assertEqual(self.check(whole, size=2000), "there")         # bigger than Nexus says
        self.assertEqual(self.check(whole, size=9000), "there")         # smaller, but complete
        self.assertEqual(self.check(whole[:4000], size=5000), "damaged")
        self.assertEqual(self.check(whole[:4000], size=2000), "damaged")    # cut off, though bigger
        self.assertEqual(self.check(whole[:4990], kb=5), "damaged")
        self.assertEqual(self.check(whole, kb=5), "there")
        self.assertEqual(self.check(seven_zip(5000)[:20], size=5000), "damaged")

    def test_zip(self):
        for whole in (zipped(), zipped(comment=b"made by me" * 20)):
            self.assertEqual(self.check(whole, "Mod.zip", size=900), "there")
            self.assertEqual(self.check(whole, "Mod.zip", size=90000), "there")
            self.assertEqual(self.check(whole[:-30 if whole[-1:] == b"\0" else -5], "Mod.zip", size=900), "damaged")
            self.assertEqual(self.check(whole[:2000], "Mod.zip", size=len(whole)), "damaged")
        self.assertEqual(self.check(zipped(), "Mod.7z", size=900), "there")     # (by what it is, not its name)

    def test_a_zip_inside_a_cut_off_zip_isnt_taken_for_its_end(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("inner.zip", zipped())
            z.writestr("more.dds", bytes(5000))
        data = out.getvalue()
        cut = data[:data.index(b"PK\5\6") + 22 + 100]
        self.assertEqual(self.check(cut, "Mod.zip", size=len(data)), "damaged")

    def test_rar_goes_by_the_size(self):
        rar = b"Rar!\x1a\x07\x01\0" + bytes(4000)
        self.assertEqual(self.check(rar, "Mod.rar", size=2000), "there")
        self.assertEqual(self.check(rar, "Mod.rar", size=9000), "damaged")

    def test_something_else_under_an_archives_name(self):
        self.assertEqual(self.check(b"<html>" + bytes(4000), size=2000), "damaged")

    def test_it_is_read_once_per_file(self):
        (self.tmp / "Mod.7z").write_bytes(seven_zip(5000))
        with mock.patch("builtins.open", side_effect=open) as opened:
            for _ in range(5):
                self.target.existing(option(size=2000))
                self.target.wrong_size(option(size=2000))
        self.assertEqual(opened.call_count, 1)
        (self.tmp / "Mod.7z").write_bytes(seven_zip(5000)[:4500])
        self.assertIsNone(self.target.existing(option(size=2000)))

    def test_one_that_cant_be_opened_just_now_goes_by_its_size(self):
        (self.tmp / "Mod.7z").write_bytes(seven_zip(5000))
        with mock.patch("builtins.open", side_effect=PermissionError("in use")):
            self.assertIsNotNone(self.target.existing(option(size=2000)))
            self.assertIsNotNone(self.target.wrong_size(option(size=9000)))
        self.assertIsNotNone(self.target.existing(option(size=9000)))       # (not remembered)

    def test_such_a_download_is_used_and_not_reported(self):
        (self.tmp / "Mod.7z").write_bytes(seven_zip(5000))
        todo = jobs(option(size=2000))
        self.target.handoff = mock.Mock()
        engine.Runner(NexusClient("k"), self.target, mode="handoff").run(todo)
        self.assertEqual(todo[0].state, engine.SKIPPED)
        engine.Runner(NexusClient("k"), self.target, mode="handoff").install_only(todo)
        self.assertFalse((self.tmp / mo2addon.SKIP_FILE).exists())


class IniTests(Case):
    def ini(self, text):
        path = self.tmp / "ModOrganizer.ini"
        path.write_text(text, encoding="utf-8")
        return path

    def value(self, text):
        return mo2.read_instance_ini(self.ini("[General]\nx=" + text + "\n")).get("General/x")

    def test_values_as_mo2_writes_them(self):
        self.assertEqual(self.value('"@ByteArray(Skyrim, 2024)"'), "Skyrim, 2024")
        self.assertEqual(self.value(r"@ByteArray(P\xc3\xb6)"), "P\u00f6")
        self.assertEqual(self.value(r'"@ByteArray(P\xc3\xb6\x31, \xe4\xb8\xad)"'), "P\u00f61, \u4e2d")
        self.assertEqual(self.value(r"D:\\M\xf6gel"), "D:\\M\u00f6gel")
        self.assertEqual(self.value("@ByteArray(P\u00f6)"), "P\u00f6")
        self.assertEqual(self.value("@ByteArray(C:\\\\Games\\\\xEdit)"), "C:\\Games\\xEdit")
        self.assertEqual(self.value(r'"a \"b\", c"'), 'a "b", c')
        self.assertEqual(self.value("@ByteArray(Main)"), "Main")

    def test_the_file_is_read_once(self):
        path = self.ini("[Settings]\ndownload_directory=D:/one\n")
        target = MO2Target(GAME, instance=self.tmp)
        with mock.patch.object(mo2.configparser, "RawConfigParser", side_effect=mo2.configparser.RawConfigParser) as p:
            threads = [threading.Thread(target=lambda: [target.downloads_dir() for _ in range(50)]) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertLessEqual(p.call_count, 4)
            target.settings()["Settings/download_directory"] = "changed by a caller"
            self.assertEqual(target.downloads_dir(), Path("D:/one"))
        path.write_text("[Settings]\ndownload_directory=D:/other\n")
        self.assertEqual(target.downloads_dir(), Path("D:/other"))


class GivenUpTests(Case):
    def test_many_failures_at_once_are_all_told(self):
        mo2addon.write_plan(self.tmp, [])
        threads = [threading.Thread(target=lambda n=n: [mo2addon.write_given_up(self.tmp, n * 100 + i, damaged=i == 0)
                                                        for i in range(25)]) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        skip = json.loads((self.tmp / mo2addon.SKIP_FILE).read_text())
        self.assertEqual((len(skip["files"]), len(skip["damaged"])), (150, 6))
        self.assertEqual(skip["plan"], json.loads((self.tmp / mo2addon.PLAN_FILE).read_text())["id"])

    def test_the_whole_plan_isnt_read_for_each(self):
        mo2addon.write_plan(self.tmp, jobs(*(option(i, f"f{i}.7z") for i in range(200))))
        with mock.patch.object(mo2addon.json, "loads", side_effect=json.loads) as loads:
            mo2addon.write_given_up(self.tmp, 3)
            mo2addon.write_given_up(self.tmp, 4)
        self.assertTrue(all(len(c.args[0]) < 1000 for c in loads.call_args_list))
        self.assertEqual(json.loads((self.tmp / mo2addon.SKIP_FILE).read_text())["files"], [3, 4])


class VortexTests(Case):
    def test_the_shared_folder_gets_the_games_own(self):
        root = self.tmp / "downloads"
        root.mkdir()
        self.assertEqual(VortexTarget(GAME, downloads=root).downloads_dir(), root / "skyrimse")
        other = self.tmp / "My mods"
        other.mkdir()
        self.assertEqual(VortexTarget(GAME, downloads=other).downloads_dir(), other)
        (other / "__vortex_downloads_folder").write_text("{}")
        self.assertEqual(VortexTarget(GAME, downloads=other).downloads_dir(), other / "skyrimse")
        self.assertEqual(VortexTarget(GAME, downloads=root / "skyrimse").downloads_dir(), root / "skyrimse")

    def target(self):
        target = VortexTarget(GAME, downloads=self.tmp)
        target.in_flight = 2
        return target

    def test_a_file_still_coming_in_isnt_done(self):
        target, opt = self.target(), option(size=5000)
        (self.tmp / "Mod.7z").write_bytes(seven_zip(5000)[:100])
        self.assertEqual(target.download_state(opt), "downloading")
        self.assertIsNotNone(target.wrong_size(opt))        # (before a run: one left from earlier)
        (self.tmp / "Mod.7z").write_bytes(seven_zip(5000))
        self.assertEqual(target.download_state(opt), "done")

    def test_links_wait_for_the_downloads_under_way_and_arent_sent_twice(self):
        target, sent, most = self.target(), [], []

        def handoff(url, install=True):
            n = int(url.rsplit("/", 1)[-1])
            sent.append(n)
            most.append(sum(1 for p in self.tmp.iterdir() if p.stat().st_size < 5000))
            if n == 2:
                return False            # Vortex does something else with this one: not seen here
            path = self.tmp / f"f{n}.7z"
            path.write_bytes(seven_zip(5000)[:100])
            threading.Timer(0.6, lambda: path.write_bytes(seven_zip(5000))).start()
            return False
        target.handoff = handoff
        todo = jobs(*(option(i, f"f{i}.7z", 5000) for i in range(1, 6)))
        runner = engine.Runner(NexusClient("k"), target, mode="handoff")
        runner.START_GRACE, runner.NEVER_STARTED = 0.3, 0.5
        runner.run(todo)
        self.assertEqual(sent, [1, 2, 3, 4, 5])
        self.assertLessEqual(max(most), 1)
        self.assertNotIn(engine.FAILED, [j.state for j in todo])
        time.sleep(0.8)


class Server(BaseHTTPRequestHandler):
    """/bad is down, /cut/<n> ends after n bytes, /good has it all."""
    DATA = seven_zip(100_000)

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.asked.append(self.path)
        if self.path == "/bad":
            self.send_error(503)
            return
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        if start >= len(self.DATA):
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(self.DATA)}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(self.DATA) - 1}/{len(self.DATA)}")
        self.send_header("Content-Length", str(len(self.DATA) - start))
        self.end_headers()
        end = len(self.DATA)
        if self.path.startswith("/cut/") and self.server.cuts > 0:
            self.server.cuts -= 1
            end = start + int(self.path[5:])
        self.wfile.write(self.DATA[start:end])
        self.close_connection = True


class DownloadTests(Case):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.server.asked, self.server.cuts = [], 2
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        patch = mock.patch.object(downloader, "_sleep", lambda seconds, cancel: None)
        patch.start()
        self.addCleanup(patch.stop)

    def get(self, *paths, **how):
        urls = [f"http://127.0.0.1:{self.server.server_port}{p}" for p in paths]
        dest = downloader.download(urls, self.tmp / "out" / "Mod.7z", partial_dir=self.tmp / "part", **how)
        return dest.read_bytes() == Server.DATA

    def test_the_next_server_is_asked_when_one_is_down(self):
        self.assertTrue(self.get("/bad", "/good", expected_size=100_000))
        self.assertEqual(self.server.asked, ["/bad", "/good"])

    def test_a_resumed_download_that_is_cut_off_again_isnt_taken_for_whole(self):
        self.assertTrue(self.get("/cut/30000"))             # (Nexus gave no exact size)
        self.assertEqual(len(self.server.asked), 3)

    def test_a_wrong_size_from_nexus_doesnt_get_it_over_and_over(self):
        for size in (40_000, 100_500):
            del self.server.asked[:]
            self.assertTrue(self.get("/good", expected_size=size))
            self.assertEqual(len(self.server.asked), 1)

    def test_a_complete_one_that_couldnt_be_moved_isnt_downloaded_again(self):
        (self.tmp / "part").mkdir()
        (self.tmp / "part" / "Mod.7z.part").write_bytes(Server.DATA)
        self.assertTrue(self.get("/good", expected_size=40_000))
        self.assertEqual(len(self.server.asked), 1)

    def test_a_short_answer_that_isnt_the_file_is_refused(self):
        with mock.patch.object(Server, "DATA", b"<html>busy</html>"):
            with self.assertRaises(downloader.DownloadError):
                self.get("/good", expected_size=100_000)

    def test_a_full_disk_is_said_at_once(self):
        real = open

        def full(path, mode="r", *args, **how):
            out = real(path, mode, *args, **how)
            if "b" in mode and ("w" in mode or "a" in mode):
                file, out = out, mock.MagicMock(wraps=out)
                out.__enter__.return_value = out
                out.__exit__.side_effect = lambda *why: file.close()    # (Windows deletes no open file)
                out.write.side_effect = OSError(errno.ENOSPC, "No space left on device")
            return out
        with mock.patch("builtins.open", full):
            with self.assertRaises(OSError) as caught:
                self.get("/good", expected_size=100_000)
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        self.assertEqual(len(self.server.asked), 1)


class FullDiskRunTests(Case):
    def test_a_full_disk_ends_the_run_and_says_why(self):
        tried = []

        def download(urls, dest, **how):
            tried.append(dest)
            raise OSError(errno.ENOSPC, "No space left on device")
        client = mock.Mock(**{"download_links.return_value": ["x"]})
        todo = jobs(*(option(i, f"f{i}.7z", 10) for i in range(30)))
        start = time.monotonic()
        with mock.patch.object(engine, "download", download):
            engine.Runner(client, MO2Target(GAME, downloads=self.tmp), mode="direct", parallel=2).run(todo)
        self.assertLess(time.monotonic() - start, 3)
        self.assertLessEqual(len(tried), 2)
        states = [j.state for j in todo]
        self.assertEqual(set(states), {engine.FAILED, engine.STOPPED})
        for job in todo:
            self.assertIn("disk", job.note)
            self.assertIn("full", job.note)

    def test_a_file_that_cant_be_saved_isnt_called_a_connection_problem(self):
        notes = []

        def download(urls, dest, **how):
            raise PermissionError(errno.EACCES, "in use")
        client = mock.Mock(**{"download_links.return_value": ["x"]})
        todo = jobs(option(size=10))
        with mock.patch.object(engine, "download", download), mock.patch.object(engine, "RETRY_WAIT", (0, 0, 0)):
            engine.Runner(client, MO2Target(GAME, downloads=self.tmp), mode="direct",
                          on_event=lambda j: notes.append(j.note)).run(todo)
        self.assertEqual(todo[0].state, engine.FAILED)
        self.assertNotIn("connection", " ".join(notes))
        self.assertEqual(client.download_links.call_count, 1)


class FinderTests(Case):
    def test_vortex_tidying_its_settings_meanwhile(self):
        from skyrimdl import finder
        db = self.tmp / "Vortex" / "state.v2"
        db.mkdir(parents=True)
        for name in ("1.ldb", "2.log"):
            (db / name).write_bytes(b"settings###downloads###path" + json.dumps(str(self.tmp)).encode())
        real, looks = Path.stat, []

        def stat(path, **how):
            if path.name == "1.ldb":
                looks.append(path)
                if len(looks) > 2:
                    raise FileNotFoundError(path)
            return real(path, **how)
        with mock.patch.dict(os.environ, {"APPDATA": str(self.tmp)}), mock.patch.object(Path, "stat", stat), \
                mock.patch.dict(finder._vortex_memo, clear=True):
            self.assertEqual(finder.vortex_saved_downloads_root(), self.tmp)


if __name__ == "__main__":
    unittest.main()
