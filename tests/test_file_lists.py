"""Nexus's list of what is inside a download ("Preview file contents"): fetching it, and
reading both of the shapes it comes in."""

import json
import subprocess
import sys
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from skyrimdl import listcheck

TREE = {"children": [{"type": "file", "name": "Footprints.esp"},
                     {"type": "directory", "name": "textures", "children": [{"type": "file", "name": "a.dds"}]}]}


class Server:
    """A stand-in for Nexus's file-list hosts: answers what ``pages`` says for a path."""

    def __init__(self, pages):
        asked = self.asked = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                page = pages.get(self.path)
                body = json.dumps(page).encode() if page is not None else b"<html>Not Found</html>"
                self.send_response(200 if page is not None else 404)
                self.send_header("Content-Type", "application/json" if page is not None else "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class FetchTests(unittest.TestCase):
    def serve(self, pages):
        server = Server(pages)
        self.addCleanup(server.close)
        return server

    def test_an_address_with_a_space_in_it_is_fetched(self):
        # Nexus gives "…/1704/3808/Footprints 1.6.1-3808-1-6-1-1613434284.7z.json", space and all.
        server = self.serve({"/file/meta/1704/3808/Footprints%201.6.1-3808-1-6-1.7z.json": TREE})
        got = listcheck.fetch_preview(server.url + "/file/meta/1704/3808/Footprints 1.6.1-3808-1-6-1.7z.json")
        self.assertEqual(got, TREE)
        self.assertEqual(server.asked, ["/file/meta/1704/3808/Footprints%201.6.1-3808-1-6-1.7z.json"])

    def test_an_address_written_out_already_is_left_as_it_is(self):
        server = self.serve({"/a%20b/K%C3%B6nig%20%26%20Co.json": TREE})
        self.assertEqual(listcheck.fetch_preview(server.url + "/a%20b/K%C3%B6nig%20%26%20Co.json"), TREE)
        self.assertEqual(listcheck.fetch_preview(server.url + "/a b/König %26 Co.json"), TREE)
        self.assertEqual(server.asked, ["/a%20b/K%C3%B6nig%20%26%20Co.json"] * 2)

    def test_a_host_that_has_nothing_any_more_is_left_alone_after_a_few_tries(self):
        # Nexus's older host answers "not found" for every file: thousands of them in a long list.
        server = self.serve({"/new/1": TREE})
        self.addCleanup(listcheck._NOT_THERE.clear)
        for n in range(40):
            self.assertIsNone(listcheck.fetch_preview(f"{server.url}/old/{n}.json"))
        self.assertEqual(len(server.asked), listcheck.GIVE_UP_AFTER)
        listcheck._NOT_THERE.clear()
        self.assertEqual(listcheck.fetch_preview(server.url + "/new/1"), TREE)   # one that answers: asked on
        for n in range(3):
            listcheck.fetch_preview(f"{server.url}/old/x{n}.json")
        self.assertEqual(listcheck.fetch_preview(server.url + "/new/1"), TREE)


#: Nexus's newer shape (files uploaded since June 2026): every file with its path, size and hashes.
MANIFEST = {"version": 1, "archive": {"size": 591, "hashes": {"MD5": "190b"}},
            "repacked": {"size": 1219, "hashes": {"MD5": "d4aa"}},
            "files": [{"file_path": "fomod/ModuleConfig.xml", "file_size": 9, "file_hashes": {"MD5": "a" * 32}},
                      {"file_path": "Core.esp", "file_size": 856, "file_hashes": {"MD5": "b" * 32}},
                      {"file_path": "Option A/A.esp", "file_size": 1, "file_hashes": {"MD5": "c" * 32}},
                      {"file_path": "Option A/textures/x.dds", "file_size": 1, "file_hashes": {}},
                      {"file_path": "Option B\\B.esl", "file_size": 1, "file_hashes": {}}]}


class Cache(dict):
    def get(self, key, max_age=None):
        return dict.get(self, key)

    def put(self, key, data):
        self[key] = data


class ShapeTests(unittest.TestCase):
    def test_the_newer_shape_reads_like_the_older_one(self):
        tree = listcheck.as_tree(MANIFEST)
        plugins = {(p.name, p.optional, p.light) for p in listcheck.preview_plugins(tree)}
        self.assertEqual(plugins, {("Core.esp", False, False), ("A.esp", True, False), ("B.esl", True, True)})
        self.assertEqual(listcheck.as_tree(TREE), TREE)
        self.assertIsNone(listcheck.as_tree({"something": "else"}))
        self.assertIsNone(listcheck.as_tree(["not", "a", "list of files"]))

    def test_what_is_fetched_and_kept_is_the_names_only(self):
        server = Server({"/m/1": MANIFEST})
        self.addCleanup(server.close)
        cache = Cache()
        tree = listcheck.fetch_preview(server.url + "/m/1", cache)
        self.assertEqual([p.name for p in listcheck.preview_plugins(tree)], ["Core.esp", "A.esp", "B.esl"])
        kept = json.dumps(cache["preview:" + server.url + "/m/1"])
        self.assertNotIn("hashes", kept)
        self.assertNotIn("file_size", kept)
        self.assertEqual(listcheck.fetch_preview(server.url + "/m/1", cache), tree)
        self.assertEqual(len(server.asked), 1)

    def test_one_kept_whole_by_an_earlier_version_is_read_and_slimmed(self):
        # 1.20 kept 810 of these whole for this list: most of a 190 MB file.
        cache = Cache({"preview:u": MANIFEST})
        tree = listcheck.fetch_preview("u", cache)
        self.assertEqual(len(listcheck.preview_plugins(tree)), 3)
        self.assertNotIn("hashes", json.dumps(cache["preview:u"]))


class ArchiveTests(unittest.TestCase):
    def folder(self):
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def test_a_zip_is_read_as_it_is(self):
        import zipfile
        path = self.folder() / "Keyword Compatibility Framework-79564-3-1.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("fomod/ModuleConfig.xml", "x")
            z.writestr("main/kcf.esm", "x")
            z.writestr("main/textures/", "")
        self.assertEqual(listcheck.list_archive(path), ["fomod/ModuleConfig.xml", "main/kcf.esm"])

    def test_the_others_are_listed_by_windows_own_tar(self):
        path = self.folder() / "Footprints 1.6.1-3808-1-6-1.7z"
        path.write_bytes(b"7z")
        ran = []

        def run(command, **how):
            ran.append((command, how))
            return types.SimpleNamespace(returncode=0, stdout="Footprints.bsa\r\nFootprints.esp\r\ntextures/\r\n"
                                         "textures/Sn\u00f6.dds\r\n".encode("utf-8"), stderr=b"")
        self.assertEqual(listcheck.list_archive(path, run=run, tar="tar.exe"),
                         ["Footprints.bsa", "Footprints.esp", "textures/Sn\u00f6.dds"])
        command, how = ran[0]
        self.assertEqual(command, ["tar.exe", "-tf", str(path)])
        self.assertTrue(how.get("timeout"))
        self.assertTrue(how.get("capture_output"))
        if sys.platform == "win32":
            self.assertTrue(how.get("creationflags"))        # no console window flashing up for each

    def test_a_folder_named_like_a_plugin_is_no_plugin(self):
        # Face and voice files sit in folders named after a plugin ("…/FaceGeom/3DNPC.esp/0001.nif"),
        # and tar lists a .rar's folders without the "/" at the end that says so.
        path = self.folder() / "Faces.rar"
        path.write_bytes(b"Rar!")
        lines = ["Fossilsyum.esp", "meshes/FaceGeom/Fossilsyum.esp", "meshes/FaceGeom/Fossilsyum.esp/0004BBE1.NIF",
                 "meshes", "meshes/FaceGeom", "sound/voice/3DNPC.esp", "sound/voice/3DNPC.esp/Fe/a.fuz"]
        run = lambda command, **how: types.SimpleNamespace(   # noqa: E731
            returncode=0, stdout="\n".join(lines).encode(), stderr=b"")
        self.assertEqual(listcheck.list_archive(path, run=run, tar="tar"),
                         ["Fossilsyum.esp", "meshes/FaceGeom/Fossilsyum.esp/0004BBE1.NIF",
                          "sound/voice/3DNPC.esp/Fe/a.fuz"])

    def test_a_name_tar_cant_write_doesnt_lose_the_rest(self):
        # "Archive entry has empty or unreadable filename ... skipping": it lists the others and
        # says it failed. (10 of 3,749 archives of a real list; 7 more were damaged for real.)
        path = self.folder() / "Food.7z"
        path.write_bytes(b"7z")
        warned = lambda command, **how: types.SimpleNamespace(   # noqa: E731
            returncode=1, stdout=b"Food.esp\nmeshes/a.nif\n",
            stderr=b"tar.exe: Archive entry has empty or unreadable filename ... skipping.\r\n"
                   b"tar.exe: Archive entry has empty or unreadable filename ... skipping.\r\n"
                   b"tar.exe: Error exit delayed from previous errors.\r\n")
        self.assertEqual(listcheck.list_archive(path, run=warned, tar="tar"), ["Food.esp", "meshes/a.nif"])
        damaged = lambda command, **how: types.SimpleNamespace(   # noqa: E731
            returncode=1, stdout=b"Food.esp\n", stderr=b"tar.exe: Header CRC error\r\n"
                                                        b"tar.exe: Error exit delayed from previous errors.\r\n")
        self.assertIsNone(listcheck.list_archive(path, run=damaged, tar="tar"))

    def test_one_that_cant_be_read_is_not_known(self):
        folder = self.folder()
        bad = folder / "broken.zip"
        bad.write_bytes(b"not a zip")
        self.assertIsNone(listcheck.list_archive(bad))
        self.assertIsNone(listcheck.list_archive(folder / "not there.7z"))
        rar = folder / "a.rar"
        rar.write_bytes(b"Rar!")
        self.assertIsNone(listcheck.list_archive(rar, tar="tar", run=lambda c, **k: types.SimpleNamespace(
            returncode=1, stdout=b"", stderr=b"tar: Error opening archive")))
        self.assertIsNone(listcheck.list_archive(rar, tar="tar", run=lambda c, **k: 1 / 0))
        self.assertIsNone(listcheck.list_archive(rar, tar=""))              # no tar on this computer
        self.assertIsNone(listcheck.list_archive(folder / "setup.exe"))

    @unittest.skipUnless(sys.platform == "win32", "Windows' own tar")
    def test_windows_tar_for_real(self):
        import zipfile
        path = self.folder() / "A mod with spaces-1-2.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("Data/Thing.esp", "x")
            z.writestr("Data/meshes/a.nif", "x")
        self.assertTrue(listcheck.TAR)
        listed = listcheck._by_tar(path, listcheck.TAR, subprocess.run)
        self.assertEqual(sorted(listed), ["Data/Thing.esp", "Data/meshes/a.nif"])


if __name__ == "__main__":
    unittest.main()
