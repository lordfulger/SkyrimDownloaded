"""What you picked, and what Nexus already answered, isn't lost when something goes wrong."""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from skyrimdl import config, session
from skyrimdl.engine import missing_requirements, resolve
from skyrimdl.links import parse_list
from skyrimdl.nexus import NexusClient, NexusError, files_path
from skyrimdl.nexuscache import DiskCache

from tests.fake_nexus import GOOD_KEY, FakeNexus

SE = "skyrimspecialedition"
KEY = SE + "/1000"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def nexus(self, **how):
        fake = FakeNexus()
        fake.__enter__()
        self.addCleanup(fake.__exit__, None, None, None)
        return fake, NexusClient(GOOD_KEY, base_url=fake.base, **how)


def handpicked(client):
    """Mod 1000 with its 1K file picked by hand."""
    plans = resolve(client, parse_list("1000\n")[0])
    plans[0].selected, plans[0].chosen_by_user, plans[0].needs_choice = [201], True, False
    return plans


class FailedLookupTests(Case):
    def test_a_stopped_lookup_keeps_the_mod_and_your_pick(self):
        fake, client = self.nexus()
        plans = handpicked(client)
        stopped = NexusClient(GOOD_KEY, base_url=fake.base)
        stopped.cancel = threading.Event()
        stopped.cancel.set()
        entries = parse_list("1000\n12604\n")[0]
        after = resolve(stopped, entries, previous=plans)
        self.assertIn("stopped", after[0].error)            # still to be looked up
        self.assertEqual((after[0].title, after[0].selected, after[0].picked_by),
                         ("Pretty Textures", [201], "hand"))
        self.assertEqual([o.file_id for o in after[0].options], [o.file_id for o in plans[0].options])
        self.assertIs(after[0].entry, entries[0])
        self.assertEqual((after[1].options, after[1].selected), ([], []))   # never looked up before
        self.assertIn("stopped", after[1].error)
        # ... a second failure in a row loses nothing either, and the next good one has the pick back.
        after = resolve(stopped, entries, previous=after)
        kept = {p.entry.key: p.selected for p in after if p.chosen_by_user}
        good = resolve(client, entries, previous=after, remembered=kept, hand=set(kept))
        self.assertEqual((good[0].error, good[0].selected, good[0].picked_by, good[0].needs_choice),
                         (None, [201], "hand", False))

    def test_a_good_lookup_doesnt_use_the_old_one(self):
        _, client = self.nexus()
        plans = handpicked(client)
        again = resolve(client, parse_list("1000\n")[0], previous=plans)    # "ignore saved choices"
        self.assertNotEqual(again[0].picked_by, "hand")

    def test_a_mod_taken_down_keeps_what_was_known(self):
        _, client = self.nexus()
        plans = handpicked(client)
        gone = mock.Mock(wraps=client)
        gone.mod.side_effect = NexusError("no", 404)
        after = resolve(gone, parse_list("1000\n")[0], previous=plans)
        self.assertIn("not found", after[0].error)
        self.assertEqual(after[0].selected, [201])

    def test_ctrl_c_ends_a_lookup_at_once(self):
        asked = []
        client = mock.Mock()
        client.mod.side_effect = lambda game, mod_id: asked.append(mod_id) or time.sleep(0.02) or (
            _ for _ in ()).throw(NexusError("down"))

        def stop(done, total, plan):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            resolve(client, parse_list("".join(f"{i}\n" for i in range(1, 80)))[0], on_progress=stop)
        self.assertLess(len(asked), 20)


class ChoicesTests(Case):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / "list.txt.choices.json"
        self.path.write_text(json.dumps({"version": 1, "mods": {
            f"{SE}/{i}": {"files": [i], "by": "hand"} for i in range(1, 51)}}))

    def plan(self, selected, by):
        return mock.Mock(error=None, skipped=False, needs_choice=False, selected=selected, picked_by=by, title="M",
                         entry=mock.Mock(key=f"{SE}/7"), **{"selected_options.return_value": []})

    def test_a_mod_you_left_out_stays_out(self):
        config.save_choices(self.path, [self.plan([], "hand")])
        self.assertEqual(config.load_choices(self.path)[f"{SE}/7"], [])
        self.assertEqual(config.load_choice_owners(self.path)[f"{SE}/7"], "hand")

    def test_a_mod_nothing_was_decided_for_keeps_the_earlier_pick(self):
        config.save_choices(self.path, [self.plan([], "setup")])
        self.assertEqual(config.load_choices(self.path)[f"{SE}/7"], [7])

    def busy(self, times):
        real, left = Path.read_text, [times]

        def read(path, *args, **how):
            if path == self.path and left[0]:
                left[0] -= 1
                raise PermissionError(13, "in use")
            return real(path, *args, **how)
        return mock.patch.object(Path, "read_text", read)

    def test_a_file_that_is_busy_for_a_moment_is_read_again(self):
        with self.busy(2), mock.patch("time.sleep"):
            self.assertEqual(len(config.load_choices(self.path)), 50)
        with self.busy(2), mock.patch("time.sleep"):
            config.save_choices(self.path, [self.plan([70], "hand")])
        saved = config.load_choices(self.path)
        self.assertEqual((len(saved), saved[f"{SE}/7"]), (50, [70]))

    def test_a_file_that_cant_be_read_isnt_written_over(self):
        with self.busy(10 ** 6), mock.patch("time.sleep"):
            self.assertEqual(config.load_choices(self.path), {})
            with self.assertRaises(OSError):
                config.save_choices(self.path, [self.plan([70], "hand")])
            config.forget_kept_picks(self.path)
        self.assertEqual(len(config.load_choices(self.path)), 50)

    def test_a_full_disk_doesnt_leave_half_a_file(self):
        real = Path.write_text

        def full(path, text, *args, **how):
            real(path, text[:20], *args, **how)
            raise OSError(28, "No space left on device")
        with mock.patch.object(Path, "write_text", full):
            with self.assertRaises(OSError):
                config.save_choices(self.path, [self.plan([70], "hand")])
            config.forget_kept_picks(self.path)
        self.assertEqual(len(config.load_choices(self.path)), 50)
        self.assertEqual([p.name for p in self.tmp.iterdir()], [self.path.name])


class SessionFileTests(Case):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / "session.json"

    def save(self, text):
        session.save(self.path, list_text=text, list_path="", plans=[])

    def test_the_one_before_is_used_when_the_file_is_damaged(self):
        self.save("first")
        self.save("second")
        self.assertEqual(session.load(self.path).list_text, "second")
        self.path.write_bytes(b"\0" * 300)          # (what a power cut can leave)
        self.assertEqual(session.load(self.path).list_text, "first")
        self.path.unlink()
        self.assertEqual(session.load(self.path).list_text, "first")
        session.clear(self.path)
        self.assertIsNone(session.load(self.path))
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_a_file_held_open_for_a_moment(self):
        self.save("first")
        real, left = os.replace, [3]

        def replace(new, old):
            if left[0]:
                left[0] -= 1
                raise PermissionError(13, "in use")
            return real(new, old)
        with mock.patch("os.replace", replace), mock.patch("time.sleep"):
            self.save("second")
        self.assertEqual(session.load(self.path).list_text, "second")

    def test_a_session_from_a_newer_version_is_read(self):
        _, client = self.nexus()
        plans = handpicked(client)
        reqs = {"req:" + KEY: client.requirements(SE, 1000)}
        session.save(self.path, list_text="1000\n", list_path="", plans=plans, requirements=reqs)
        data = json.loads(self.path.read_text())
        data["plans"][0]["entry"]["new"] = data["plans"][0]["entry"]["rule"]["new"] = 1
        data["requirements"]["req:" + KEY][0]["new"] = 1
        self.path.write_text(json.dumps(data))
        back = session.load(self.path)
        self.assertEqual(back.plans[0].selected, [201])
        self.assertEqual(len(back.requirements["req:" + KEY]), len(reqs["req:" + KEY]))


class SavedAnswerTests(Case):
    def setUp(self):
        super().setUp()
        self.disk = DiskCache(self.tmp / "cache.json")
        self.addCleanup(self.disk.flush)
        self.fake, self.client = self.nexus(disk_cache=self.disk, max_retries=0)
        self.client.files_and_updates(SE, 1000)
        self.client.mod(SE, 1000)

    def test_asking_again_keeps_the_saved_answer_until_there_is_a_new_one(self):
        base, self.client.base_url = self.client.base_url, "http://127.0.0.1:9"
        for ask in (self.client.files_and_updates, self.client.mod):
            with self.assertRaises(NexusError):
                ask(SE, 1000, fresh=True)
        self.assertTrue(self.client.is_saved(SE, 1000))
        self.client.base_url = base
        self.client.cancel = threading.Event()
        self.client.cancel.set()                            # Stop
        with self.assertRaises(NexusError):
            self.client.files_and_updates(SE, 1000, fresh=True)
        self.assertTrue(self.client.is_saved(SE, 1000))
        self.client.cancel = None
        self.fake.state["new_upload"] = True
        files, _ = self.client.files_and_updates(SE, 1000, fresh=True)
        self.assertIn(205, [f["file_id"] for f in files])
        self.assertIn(205, [f["file_id"] for f in self.disk.get(files_path(SE, 1000))["files"]])
        self.assertIn(205, [f["file_id"] for f in self.client.files(SE, 1000)])

    def test_a_mod_that_is_gone_isnt_answered_from_before(self):
        with mock.patch.dict("tests.fake_nexus.MODS"):
            from tests.fake_nexus import MODS
            del MODS[1000]
            with self.assertRaises(NexusError):
                self.client.mod(SE, 1000, fresh=True)
        self.assertFalse(self.client.is_saved(SE, 1000))

    def test_refresh_from_nexus_asks_again_in_the_same_window(self):
        entries = parse_list("1000\n")[0]
        resolve(self.client, entries)
        self.client.requirements(SE, 1000)
        self.fake.state["new_upload"] = True
        made, posts = self.client.requests_made, self.posts()
        self.client.refresh = True
        self.assertEqual(self.client.estimate_lookup([(SE, 1000)]), 2)
        plan = resolve(self.client, entries)[0]
        self.client.refresh = False
        self.assertEqual(self.client.requests_made - made, 2)
        self.assertIsNotNone(plan.option(205))
        self.client.requirements(SE, 1000)                  # (the window asks for these afterwards)
        self.assertEqual(self.posts() - posts, 1)
        self.client.requirements(SE, 1000)
        resolve(self.client, entries)
        self.assertEqual((self.client.requests_made - made, self.posts() - posts), (2, 1))     # once is enough

    def test_refresh_asks_once_each_however_often_it_is_needed(self):
        client = NexusClient(GOOD_KEY, base_url=self.fake.base, disk_cache=self.disk, refresh=True)
        posts = self.posts()
        for _ in range(3):
            client.mod(SE, 1000)
            client.requirements(SE, 1000)
        self.assertEqual((client.requests_made, self.posts() - posts), (1, 1))

    def posts(self):
        return sum(r.startswith("POST") for r in self.fake.state["requests"])


class RequirementTests(Case):
    def test_a_busy_nexus_is_asked_again(self):
        fake, client = self.nexus()
        fake.state["graphql_429"] = 3
        self.assertEqual(len(client.requirements(SE, 1000)), 4)
        self.assertEqual(len(fake.state["requests"]), 4)    # (and not with another form of the question)

    def test_mods_that_couldnt_be_asked_about_are_named(self):
        _, client = self.nexus()
        plans = resolve(client, parse_list("12604\n1000\n")[0])
        real = client.requirements
        client.requirements = lambda game, mod_id: None if mod_id == 12604 else real(game, mod_id)
        unasked = []
        missing, checked = missing_requirements(client, plans, unasked=unasked)
        self.assertTrue(checked)
        self.assertEqual(len(missing), 3)
        self.assertEqual([p.title for p in unasked], ["SkyUI"])

    def test_nexus_down_doesnt_make_every_mod_wait(self):
        fake, client = self.nexus()
        fake.state["graphql_down"] = True
        waits = []
        client._wait = waits.append
        for mod_id in range(1, 20):
            self.assertIsNone(client.requirements(SE, mod_id))
        self.assertLessEqual(len(waits), 1)

    def test_stop_ends_the_wait_quietly(self):
        fake, client = self.nexus()
        fake.state["graphql_429"] = 99
        client.cancel = threading.Event()
        threading.Timer(0.1, client.cancel.set).start()
        start = time.monotonic()
        with mock.patch("skyrimdl.nexus._retry_after", return_value=30.0):
            self.assertIsNone(client.requirements(SE, 1000))
        self.assertLess(time.monotonic() - start, 5)


class CacheFileTests(Case):
    def test_closing_waits_for_a_save_under_way(self):
        cache = DiskCache(self.tmp / "cache.json")
        cache.put("a", 1)
        real, writing = Path.write_text, threading.Event()

        def slow(path, *args, **how):
            writing.set()
            time.sleep(0.4)
            return real(path, *args, **how)
        with mock.patch.object(Path, "write_text", slow):
            threading.Thread(target=cache.flush, daemon=True).start()
            writing.wait(5)
            cache.flush()                                   # what runs as the app closes
            self.assertEqual(DiskCache(cache.path).get("a"), 1)

    def test_a_save_that_failed_is_done_later(self):
        cache = DiskCache(self.tmp / "cache.json")
        cache.put("a", 1)
        with mock.patch("os.replace", side_effect=OSError("no")), mock.patch("time.sleep"):
            cache.flush()
        self.assertEqual(list(self.tmp.iterdir()), [])      # nothing left lying about
        cache.flush()
        self.assertEqual(DiskCache(cache.path).get("a"), 1)


if __name__ == "__main__":
    unittest.main()
