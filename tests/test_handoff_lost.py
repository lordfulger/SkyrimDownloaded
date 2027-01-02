"""Links a mod manager never took (MO2: "failed to receive data from secondary process").

MO2 shows that error and drops the link when it is busy as the link arrives. Two fixes:
the link is given straight to the running MO2 and held until MO2 has read it, and a link
whose download never starts is sent again."""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from skyrimdl import engine
from skyrimdl.engine import DONE, FAILED, SENT, SKIPPED, jobs_for
from skyrimdl.links import ListEntry
from skyrimdl.managers import mo2
from skyrimdl.managers.base import Target
from skyrimdl.nexus import ModInfo, NexusClient
from skyrimdl.selection import FileOption


class FakeManager(Target):
    """Starts a download for each link it takes (an .unfinished file, then the file)."""
    name = "Fake MO2"
    in_flight = 4
    handoff_gap = 0

    def __init__(self, folder, drop=(), acks=False, visible=True, stall=()):
        super().__init__("skyrimspecialedition")
        self.folder, self.acks, self.visible = folder, acks, visible
        self.stall = set(stall)         # file ids whose download starts and never gets a byte
        self.drop = list(drop)          # file ids whose next link is lost, once per entry
        self.links, self.given_up, self.planned, self.order = [], [], [], None

    def prepare(self, jobs, install=False, now=False, options=None, only=None, layout=None):
        self.planned = [j.option.file_id for j in jobs]
        return self.order(jobs) if self.order else None

    def gave_up(self, job):
        self.given_up.append(job.option.file_id)

    def downloads_dir(self):
        return self.folder

    def handoff(self, url, install=True):
        fid = int(url.rsplit("/", 1)[-1])
        self.links.append(fid)
        if fid in self.drop:
            self.drop.remove(fid)
            return False
        if self.visible:
            part = self.folder / f"file{fid}.7z.unfinished"
            part.write_text("")
            if fid not in self.stall:
                threading.Timer(0.15, lambda: part.rename(self.folder / f"file{fid}.7z")).start()
        return self.acks


def run(manager, count=6, only=None, **limits):
    opts = [FileOption(i, f"F{i}", f"file{i}.7z", "1", 1, 10) for i in range(1, count + 1)]
    plan = engine.ModPlan(ListEntry("skyrimspecialedition", 1), ModInfo("skyrimspecialedition", 1, "M"),
                          options=opts, selected=[o.file_id for o in opts])
    jobs = jobs_for([plan])
    runner = engine.Runner(NexusClient("test-key"), manager, mode="handoff")
    runner.NEVER_STARTED, runner.START_GRACE = limits.get("never_started", 0.6), 0.3
    runner.STALLED, runner.STUCK_AFTER = limits.get("stalled", 300.0), limits.get("stuck_after", 900.0)
    start = time.monotonic()
    if only:
        runner.run([j for j in jobs if j.option.file_id in only], plan=jobs)
    else:
        runner.run(jobs)
    return jobs, time.monotonic() - start


class StalledTests(unittest.TestCase):
    """Seen in MO2: a download that starts and then sits at 0 B/s for hours."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_the_last_few_that_never_start_arent_waited_for_forever(self):
        # Seen: 3,619 files already there, 2 links sent, neither started. Nothing that was sent
        # showed up, so the app took it that MO2's downloads can't be seen - and MO2 waited.
        with tempfile.TemporaryDirectory() as tmp:
            m = FakeManager(Path(tmp), drop=[5, 5, 5, 6, 6, 6], acks=True)
            for i in range(1, 5):
                (Path(tmp) / f"file{i}.7z").write_bytes(b"x" * 10)
            jobs, _ = run(m)
            self.assertEqual([j.state for j in jobs], [SKIPPED] * 4 + [FAILED] * 2)
            self.assertEqual(m.links, [5, 6] * 3)           # sent again first
            self.assertEqual(m.given_up, [5, 6])            # and then MO2 is told to go on without them

    def test_a_download_that_gets_no_data_stops_holding_up_the_rest(self):
        manager = FakeManager(self.tmp, stall=[1])
        manager.in_flight = 1
        jobs, took = run(manager, count=4, stalled=0.5, stuck_after=30)
        self.assertEqual(manager.links, [1, 2, 3, 4])
        self.assertLess(took, 10)
        self.assertEqual([j.state for j in jobs[:3]], [FAILED, DONE, DONE])
        self.assertIn(jobs[3].state, (SENT, DONE))          # the last one may still be coming in
        self.assertIn("0 B/s", jobs[0].note)
        self.assertIn("Cancel", jobs[0].note)               # what to do about it, in MO2
        self.assertEqual(manager.given_up, [1])             # installing doesn't wait for it either

    def test_a_stuck_download_left_from_an_earlier_run_isnt_counted_as_busy(self):
        old = self.tmp / "something else.7z.unfinished"
        old.write_text("")
        long_ago = time.time() - 7200
        os.utime(old, (long_ago, long_ago))
        manager = FakeManager(self.tmp)
        manager.in_flight = 1
        jobs, took = run(manager, count=3, stuck_after=30)
        self.assertLess(took, 10)
        self.assertEqual([j.state for j in jobs[:2]], [DONE, DONE])
        self.assertIn(jobs[2].state, (SENT, DONE))

    def test_a_download_that_keeps_getting_data_is_left_alone(self):
        manager = FakeManager(self.tmp, stall=[1])
        part = self.tmp / "file1.7z.unfinished"
        stop = threading.Event()

        def trickle():
            while not stop.wait(0.1):
                if part.exists():
                    with open(part, "ab") as fh:
                        fh.write(b"x")
        threading.Thread(target=trickle, daemon=True).start()
        self.addCleanup(stop.set)
        manager.in_flight = 2
        jobs, _ = run(manager, count=4, stalled=0.5)
        self.assertEqual(jobs[0].state, SENT)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_trying_the_failed_ones_again_keeps_the_whole_install_plan(self):
        # The add-on in MO2 installs from the plan: a plan of just the two retried files would
        # make it forget the thousands it hasn't installed yet.
        manager = FakeManager(self.tmp)
        run(manager, only=[2, 5])
        self.assertEqual(sorted(manager.links), [2, 5])
        self.assertEqual(manager.planned, [1, 2, 3, 4, 5, 6])

    def test_links_go_out_in_the_order_the_manager_installs_in(self):
        # (MO2 with category separators installs separator by separator, not in list order.)
        manager = FakeManager(self.tmp)
        manager.in_flight = 1
        manager.order = lambda jobs: list(reversed(jobs))
        run(manager)
        self.assertEqual(manager.links, [6, 5, 4, 3, 2, 1])


class LostLinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_a_link_the_manager_never_started_is_sent_again(self):
        manager = FakeManager(self.tmp, drop=[2, 5])
        jobs, _ = run(manager)
        self.assertEqual(sorted(manager.links), [1, 2, 2, 3, 4, 5, 5, 6])
        self.assertEqual({j.state for j in jobs} - {SENT, DONE}, set(), [(j.option.file_id, j.note) for j in jobs])
        time.sleep(0.3)
        self.assertTrue(all((self.tmp / f"file{i}.7z").exists() for i in range(1, 7)))

    def test_the_last_links_are_watched_too(self):
        manager = FakeManager(self.tmp, drop=[6])
        jobs, _ = run(manager)
        self.assertEqual(manager.links.count(6), 2)

    def test_a_link_never_taken_ends_as_failed_and_says_so(self):
        manager = FakeManager(self.tmp, drop=[3, 3, 3, 3, 3])
        jobs, _ = run(manager)
        lost = next(j for j in jobs if j.option.file_id == 3)
        self.assertEqual(lost.state, FAILED)
        self.assertIn("didn't start", lost.note)
        self.assertEqual(manager.links.count(3), 3)         # sent, then twice more
        self.assertTrue(all(j.state != FAILED for j in jobs if j is not lost))
        self.assertEqual(manager.given_up, [3])             # the installer needn't wait for it

    def test_nothing_is_sent_twice_when_all_goes_well(self):
        manager = FakeManager(self.tmp)
        jobs, took = run(manager)
        self.assertEqual(sorted(manager.links), [1, 2, 3, 4, 5, 6])
        self.assertLess(took, 5)

    def test_nothing_is_sent_twice_when_the_downloads_cant_be_seen(self):
        # (Another downloads folder, or other file names: no way to tell what started.)
        manager = FakeManager(self.tmp, visible=False)
        jobs, took = run(manager)
        self.assertEqual(sorted(manager.links), [1, 2, 3, 4, 5, 6])
        self.assertEqual({j.state for j in jobs}, {SENT})
        self.assertLess(took, 6)

    def taking(self, starts_after):
        """A manager that takes every link, but only starts file 4 from its Nth link on:
        MO2 took the link, asked Nexus about the file, and Nexus answered with a server error."""
        manager = FakeManager(self.tmp, acks=True)
        real = manager.handoff

        def handoff(url, install=True):
            if url.endswith("/4") and manager.links.count(4) + 1 < starts_after:
                manager.links.append(4)
                return True                     # taken, and then nothing
            return real(url, install)
        manager.handoff = handoff
        return manager

    def test_a_link_the_manager_took_but_never_started_is_sent_again(self):
        manager = self.taking(starts_after=2)
        jobs, _ = run(manager)
        self.assertEqual(manager.links.count(4), 2)
        self.assertNotEqual(next(j for j in jobs if j.option.file_id == 4).state, FAILED)
        time.sleep(0.3)
        self.assertTrue((self.tmp / "file4.7z").exists())
        self.assertEqual(sorted(set(manager.links)), [1, 2, 3, 4, 5, 6])
        self.assertEqual(len(manager.links), 7)             # and nothing else went twice

    def test_a_link_taken_that_never_starts_ends_as_failed_and_says_where_to_look(self):
        manager = self.taking(starts_after=99)
        jobs, _ = run(manager)
        lost = next(j for j in jobs if j.option.file_id == 4)
        self.assertEqual(lost.state, FAILED)
        self.assertEqual(manager.links.count(4), 3)         # sent, then twice more
        self.assertIn("took the link", lost.note)
        self.assertIn("Nexus", lost.note)                   # the usual reason, and it shows in the manager
        self.assertTrue(all(j.state != FAILED for j in jobs if j is not lost))


class Mo2LinkTests(unittest.TestCase):
    def target(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "ModOrganizer.exe").write_text("")
        (tmp / "ModOrganizer.ini").write_text("[General]\ngameName=Skyrim Special Edition\n", encoding="utf-8")
        target = mo2.MO2Target("skyrimspecialedition", instance=tmp)
        target.handoff_gap = 0
        launched = []
        target._launch = lambda args: launched.append(args)
        return target, launched

    def test_the_link_goes_straight_to_the_running_mo2(self):
        target, launched = self.target()
        with mock.patch.object(mo2, "send_to_running", return_value=True) as send:
            self.assertTrue(target.handoff("nxm://skyrimspecialedition/mods/1/files/2"))
        send.assert_called_once()
        self.assertEqual(send.call_args[0][0], "nxm://skyrimspecialedition/mods/1/files/2")
        self.assertEqual(launched, [])

    def test_mo2_is_started_the_usual_way_when_none_is_running(self):
        target, launched = self.target()
        with mock.patch.object(mo2, "send_to_running", return_value=None):
            self.assertFalse(target.handoff("nxm://skyrimspecialedition/mods/1/files/2"))
        self.assertEqual(len(launched), 1)
        self.assertEqual(launched[0][-1], "nxm://skyrimspecialedition/mods/1/files/2")

    def test_a_link_mo2_didnt_answer_isnt_also_sent_the_other_way(self):
        target, launched = self.target()
        with mock.patch.object(mo2, "send_to_running", return_value=False):
            self.assertFalse(target.handoff("nxm://skyrimspecialedition/mods/1/files/2"))
        self.assertEqual(launched, [])

    @unittest.skipIf(os.name == "nt", "the other way round on Windows")
    def test_there_is_no_pipe_off_windows(self):
        self.assertIsNone(mo2.send_to_running("nxm://x"))


@unittest.skipUnless(os.name == "nt", "Windows named pipes")
class Mo2PipeTests(unittest.TestCase):
    """send_to_running against a real named pipe that behaves like MO2's.

    MO2 (Qt) takes what is already in the pipe when it picks the connection up, and then
    waits up to 5 seconds for *more* to arrive before it reads the link. So a link that got
    there first holds MO2 for the whole 5 seconds, unless something else arrives."""

    LINK = b"nxm://skyrimspecialedition/mods/1/files/2"

    def serve(self, busy=0.0, read=True):
        import _winapi
        name = rf"\\.\pipe\skyrimdl-test-{os.getpid()}-{time.monotonic_ns()}"
        handle = _winapi.CreateNamedPipe(name, _winapi.PIPE_ACCESS_DUPLEX, _winapi.PIPE_WAIT, 1, 65536, 65536,
                                         0, _winapi.NULL)
        got = []

        def work():
            try:
                _winapi.ConnectNamedPipe(handle)
            except OSError as err:
                if err.winerror != 535:                    # (ERROR_PIPE_CONNECTED: the link's sender was first)
                    raise
            time.sleep(busy)                               # MO2 is busy before it picks the connection up
            if not read:
                time.sleep(3)
                _winapi.CloseHandle(handle)
                return
            there = _winapi.PeekNamedPipe(handle, 0)[0]    # taken as it picks the connection up
            end = time.monotonic() + 5.0                   # ... then it waits for more
            while time.monotonic() < end and _winapi.PeekNamedPipe(handle, 0)[0] <= there:
                time.sleep(0.002)
            data, _ = _winapi.ReadFile(handle, 65536)
            got.append(data)
            _winapi.CloseHandle(handle)                    # what MO2 does once it has the link
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        return name, got, thread

    def test_mo2_gets_the_link_and_we_know_it(self):
        name, got, thread = self.serve()
        start = time.monotonic()
        self.assertIs(mo2.send_to_running(self.LINK.decode(), pipe=name), True)
        self.assertLess(time.monotonic() - start, 2.0, "MO2 was held for its whole 5 second wait")
        thread.join(5)
        self.assertEqual(got, [self.LINK])                 # and nothing but the link

    def test_a_busy_mo2_still_gets_the_link(self):
        # The error in MO2 comes from the sender leaving before a busy MO2 reads: we stay.
        name, got, thread = self.serve(busy=1.5)
        start = time.monotonic()
        self.assertIs(mo2.send_to_running(self.LINK.decode(), pipe=name), True)
        self.assertGreaterEqual(time.monotonic() - start, 1.0)
        thread.join(5)
        self.assertTrue(got and got[0].startswith(self.LINK), got)

    def test_a_busy_mo2_isnt_held_for_five_seconds(self):
        # The link was there before MO2 looked: a little more is sent after it, which is what
        # ends MO2's wait. It goes after a "#", where MO2's link reader ignores it.
        name, got, thread = self.serve(busy=1.0)
        start = time.monotonic()
        self.assertIs(mo2.send_to_running(self.LINK.decode(), pipe=name), True)
        took = time.monotonic() - start
        thread.join(5)
        self.assertLess(took, 3.0, f"MO2 was held for {took:.1f} s")
        self.assertRegex(got[0].decode(), r"^nxm://skyrimspecialedition/mods/1/files/2#\.*$")

    def test_no_mo2_running(self):
        self.assertIsNone(mo2.send_to_running("nxm://a", pipe=r"\\.\pipe\skyrimdl-test-nobody-there"))

    def test_an_mo2_that_never_reads(self):
        name, got, thread = self.serve(read=False)
        self.assertIs(mo2.send_to_running("nxm://a", pipe=name, timeout=0.5), False)


if __name__ == "__main__":
    unittest.main()
