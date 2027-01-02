"""Turn a list into a plan (look up every mod and its files), then carry it out."""

from __future__ import annotations

import re
import logging
import os
import time

import threading
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, as_completed, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .gameversion import GameTarget
from .downloader import Cancelled, archive_state, disk_full, download, safe_file_name
from .links import ListEntry
from .managers import ManagerError, Target, nxm_url
from .nexus import file_links, files_path, ModInfo, NexusClient, NexusError, Requirement, StoppedError
from .selection import MAIN, UPDATE, FileOption, choose, human_size, build_key, only_part, sort_options


@dataclass
class ModPlan:
    entry: ListEntry
    mod: ModInfo | None = None
    options: list[FileOption] = field(default_factory=list)
    selected: list[int] = field(default_factory=list)
    needs_choice: bool = False
    reason: str = ""
    error: str | None = None
    newer_files: bool = False   # Nexus says it has files newer than the ones we've seen
    # Who made the pick: "hand" (you, in the window or by a rule in the list), "setup" (My setup),
    # "kept" (carried over from before), "" (the app's plain default). Only "hand" is protected.
    picked_by: str = ""
    check: str = ""             # why the pick is uncertain ("Check these"); empty when it isn't

    # Which file took which one's place: {old file id: newer file id}, as Nexus links them and
    # as you switched them in Check for updates. None: not known yet (a session from before 1.23).
    newer_than: dict | None = None

    def older_files(self, file_id: int) -> list[int]:
        """The files this one is installed over: its older versions, oldest links included, and
        the builds of it for other game versions.
        Not the ones also picked, nor what came before those: that is theirs to replace."""
        links = self.newer_than or {}
        found, todo = [], [file_id]
        while todo:
            new = todo.pop()
            for old, newer in links.items():
                if newer == new and old != file_id and old not in found and old not in self.selected:
                    found.append(old)
                    todo.append(old)
        mine = next((o for o in self.options if o.file_id == file_id and not o.fit.hidden), None)
        if mine is not None and mine.category == MAIN and not only_part(mine):
            found += [o.file_id for o in self.options if o.file_id != file_id and o.fit.hidden
                      and o.category in (MAIN, UPDATE) and build_key(o) == build_key(mine)
                      and 0.5 <= (o.approx_bytes or 1) / (mine.approx_bytes or 1) <= 2]
        return sorted({old for old in found if old not in self.selected})

    @property
    def chosen_by_user(self) -> bool:
        """Kept on a new lookup: picked by hand, or carried over."""
        return self.picked_by in ("hand", "kept")

    @chosen_by_user.setter
    def chosen_by_user(self, value: bool) -> None:
        if value:
            self.picked_by, self.check = "hand", ""
        elif self.picked_by in ("hand", "kept"):
            self.picked_by = ""

    @property
    def title(self) -> str:
        if self.mod:
            return self.mod.name
        return self.entry.note or f"Mod {self.entry.mod_id}"

    def option(self, file_id: int) -> FileOption | None:
        return next((o for o in self.options if o.file_id == file_id), None)

    def selected_options(self) -> list[FileOption]:
        return [o for o in (self.option(fid) for fid in self.selected) if o]

    @property
    def skipped(self) -> bool:
        return self.entry.rule.mode == "skip"


def resolve_one(client: NexusClient, entry: ListEntry,
                remembered: dict[str, list[int]] | None = None,
                target: GameTarget | None = None, hand=None) -> ModPlan:
    plan = ModPlan(entry)
    if entry.rule.mode == "skip":
        plan.reason = "skipped in the list"
        return plan
    try:
        plan.mod = client.mod(entry.game, entry.mod_id)
        if not plan.mod.available or plan.mod.status not in ("published", ""):
            plan.error = f"not available on Nexus ({plan.mod.status})"
            return plan
        files, file_updates = client.files_and_updates(entry.game, entry.mod_id)
        plan.options = sort_options([FileOption.from_api(f) for f in files])
        plan.newer_than = file_links(file_updates)
    except StoppedError:
        plan.error = "not looked up - stopped (Look up mods carries on)"
        return plan
    except NexusError as err:
        plan.error = str(err) if err.status != 404 else "not found on Nexus (removed, hidden or wrong link)"
        return plan
    rechoose(plan, (remembered or {}).get(entry.key), target)
    if plan.picked_by == "kept" and entry.key in (hand or ()):
        plan.picked_by = "hand"       # picked by hand before this lookup: still yours
    return plan


def keep_known(plan: ModPlan, before: ModPlan | None) -> None:
    """A lookup that failed (no connection, Stop...) says nothing about the mod's files or your
    picks: they stay as they were. The mod still shows the error and is looked up again next time."""
    if plan.error and before is not None and not plan.options:
        plan.mod = plan.mod or before.mod
        for name in ("options", "selected", "needs_choice", "reason", "picked_by", "check", "newer_than"):
            setattr(plan, name, getattr(before, name))


def rechoose(plan: ModPlan, remembered: list[int] | None = None,
             target: GameTarget | None = None) -> None:
    """(Re)pick a looked-up mod's files, e.g. after the game version changed."""
    choice = choose(plan.entry, plan.options, remembered, target)
    plan.selected, plan.needs_choice, plan.reason = choice.selected, choice.needs_choice, choice.reason
    plan.picked_by = "hand" if choice.by == "list" else choice.by
    plan.check = choice.check


def learn_links(plans: list[ModPlan], cache) -> None:
    """Which file replaced which, for mods looked up before the app kept that: from the saved
    lookups, without asking Nexus."""
    for plan in plans:
        if plan.newer_than is None:
            data = cache.get(files_path(plan.entry.game, plan.entry.mod_id), max_age=float("inf"))
            plan.newer_than = file_links(data.get("file_updates")) if isinstance(data, dict) else {}


def has_list_rule(entry: ListEntry) -> bool:
    """The list itself says which files (``| file=``, ``| match=``, ``| main``...)."""
    rule = entry.rule
    return bool(entry.file_ids or rule.file_ids or rule.match or rule.mode not in ("auto", "ask"))


def apply_setup(plans: list[ModPlan], target: GameTarget | None, keep_kept: bool) -> tuple[int, int]:
    """Re-decide every mod that wasn't picked by hand (and, with ``keep_kept``, wasn't carried
    over from before). Returns (how many were decided, how many of those are to check)."""
    decided = to_check = 0
    for plan in plans:
        if plan.error or plan.skipped or not plan.options or has_list_rule(plan.entry):
            continue
        if plan.picked_by == "hand" or (plan.picked_by == "kept" and keep_kept):
            continue
        rechoose(plan, None, target)
        if not plan.needs_choice:
            decided += 1
            to_check += bool(plan.check)
    return decided, to_check


def resolve(client: NexusClient, entries: list[ListEntry], *,
            remembered: dict[str, list[int]] | None = None,
            on_progress: Callable[[int, int, ModPlan], None] | None = None,
            workers: int = 4, target: GameTarget | None = None, hand=None,
            previous: list[ModPlan] | None = None) -> list[ModPlan]:
    """Look up every mod in the list. Order is kept. ``previous``: the plans from before this
    lookup - a mod that can't be looked up now keeps its files and picks from there."""
    plans: list[ModPlan | None] = [None] * len(entries)
    before = {p.entry.key: p for p in previous or ()}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(resolve_one, client, e, remembered, target, hand): i for i, e in enumerate(entries)}
        done = 0
        try:
            for fut in as_completed(futures):
                i = futures[fut]
                try:
                    plans[i] = fut.result()
                except Exception as err:  # never lose the whole list over one mod
                    plans[i] = ModPlan(entries[i], error=f"unexpected error: {err}")
                keep_known(plans[i], before.get(entries[i].key))
                done += 1
                if on_progress:
                    on_progress(done, len(entries), plans[i])
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)      # Ctrl+C: not the whole list first
            raise
    return [p for p in plans if p is not None]


@dataclass
class MissingRequirement:
    needed_by: list[str]
    requirement: Requirement

    @property
    def link(self) -> str:
        return self.requirement.url or f"dlc:{self.requirement.name}"


_ONE_OF = re.compile(r"\b(?:choose|pick|select|either|one of|any of|if (?:you(?:'re| are)? )?us(?:e|ing)|when using|"
                     r"or(?! (?:newer|higher|later|above|greater|more|up|it|else|the mod|you)\b)|"
                     r"for (?!(?:the )?(?:latest|newest|current|new|this|all|any|every|it|mod|game)\b)(?:the )?[\w.+-]+(?: [\w.+-]+)? "
                     r"(?:version|variant|option|body|users?))\b", re.I)


def requirements_to_add(missing: list[MissingRequirement], add_required: bool,
                        setup=None) -> tuple[list[MissingRequirement], list[MissingRequirement]]:
    """(the ones to add to the list without asking, the ones still to show).

    Added by themselves: mods on Nexus that a mod in the list requires. Never: optional ones
    ("Optional compatibility patch", "only if you use X"), downloads from other sites, DLC,
    one of several to choose from ("For the BHUNP version", "or CBBE 3BA") unless it's the
    one My setup asks for, and anything for a body or setup that isn't yours."""
    if not add_required:
        return [], list(missing)
    from .compat import optional_note
    from .decide import Opt, goes_with
    from .setup import Setup, recognise

    def mine(m: MissingRequirement) -> bool:
        r = m.requirement
        if not r.mod_id or r.external or r.dlc or optional_note(r.notes):
            return False
        text = f"{r.name} {r.notes or ''}"
        if not goes_with(Opt(0, text), setup or Setup()) and recognise(text):
            return False                       # for another body / ENB / ... or one you didn't answer
        if _ONE_OF.search(r.notes or ""):
            return bool(recognise(text)) and setup is not None     # one of several: only the one that's yours
        return True

    auto = [m for m in missing if mine(m)]
    return auto, [m for m in missing if m not in auto]


def missing_requirements(client: NexusClient, plans: list[ModPlan], *,
                         workers: int = 4, unasked: list[ModPlan] | None = None
                         ) -> tuple[list[MissingRequirement], bool]:
    """Requirements of the mods in the list that the list doesn't have.

    Returns (missing, checked): ``checked`` is False when Nexus couldn't be asked. The mods it
    gave no answer for are added to ``unasked``.
    """
    wanted = [p for p in plans if p.mod and not p.error and not p.skipped]
    have = {(p.entry.game, p.entry.mod_id) for p in plans}
    found: dict[str, MissingRequirement] = {}
    checked = False
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(lambda p: (p, client.requirements(p.entry.game, p.entry.mod_id)), wanted))
    for plan, reqs in results:
        if reqs is None:
            if unasked is not None:
                unasked.append(plan)
            continue
        checked = True
        for req in reqs:
            if not req.external and req.mod_id and (plan.entry.game, req.mod_id) in have:
                continue
            if not req.external and not req.mod_id:
                continue
            key = (f"dlc:{req.name}" if req.dlc else f"ext:{req.url or req.name}" if req.external
                   else f"{plan.entry.game}/{req.mod_id}")
            if not req.url and not req.external:
                req.url = f"https://www.nexusmods.com/{plan.entry.game}/mods/{req.mod_id}"
            if key in found:
                if plan.title not in found[key].needed_by:
                    found[key].needed_by.append(plan.title)
            else:
                found[key] = MissingRequirement([plan.title], req)
    # Nexus mods first (they can be added), then outside downloads.
    # Nexus mods first (they can be added), then outside downloads, then DLC / Creations.
    return sorted(found.values(), key=lambda m: (m.requirement.dlc, m.requirement.external,
                                                 m.requirement.name.lower())), checked


# -- carrying it out ---------------------------------------------------------

QUEUED, WORKING, DONE, SENT, SKIPPED, FAILED, STOPPED = (
    "queued", "downloading", "done", "sent", "already there", "failed", "stopped")


@dataclass
class Job:
    plan: ModPlan
    option: FileOption
    state: str = QUEUED
    done_bytes: int = 0
    total_bytes: int | None = None
    note: str = ""
    path: Path | None = None
    speed: float = 0.0            # bytes per second, smoothed
    separator: str = ""           # the MO2 separator it goes under
    _last: tuple[float, int] | None = field(default=None, repr=False)

    @property
    def label(self) -> str:
        return f"{self.plan.title} - {self.option.name}"

    def track(self, done: int, now: float | None = None) -> None:
        """Update the download speed from the bytes done so far."""
        now = time.monotonic() if now is None else now
        if self._last is None:
            self._last = (now, done)
            return
        t0, d0 = self._last
        if now - t0 >= 0.5:
            current = max(0.0, (done - d0) / (now - t0))
            self.speed = current if not self.speed else 0.7 * self.speed + 0.3 * current
            self._last = (now, done)

    @property
    def seconds_left(self) -> float | None:
        if not self.speed or not self.total_bytes:
            return None
        return max(0.0, (self.total_bytes - self.done_bytes) / self.speed)


EventFn = Callable[[Job], None]


def jobs_for(plans: list[ModPlan]) -> list[Job]:
    jobs = []
    for plan in plans:
        if plan.error or plan.skipped:
            continue
        for option in plan.selected_options():
            jobs.append(Job(plan, option, total_bytes=option.approx_bytes))
    return jobs


#: Download attempts after the first, and the waits between them (seconds).
RETRIES = 3
RETRY_WAIT = (5, 20, 60)


@dataclass
class _Sent:
    """A link given to the mod manager, and what became of it."""
    job: "Job"
    at: float               # when it was (last) sent
    tries: int = 1
    seen: bool = False      # its download showed up in the manager (or it ended some other way)
    taken: bool = False     # the manager confirmed it took the link
    size: int = -1          # how much of it had arrived when last looked
    moved: float = 0.0      # when that last grew

    def __iter__(self):     # (job, when) - how the pacing code reads it
        return iter((self.job, self.at))

    def __getitem__(self, index):
        return (self.job, self.at)[index]


class Runner:
    def __init__(self, client: NexusClient, target: Target, *, mode: str = "handoff",
                 install: bool = True, parallel: int = 3, redownload: bool = False,
                 on_event: EventFn | None = None, cancel: threading.Event | None = None,
                 organize: bool = False, listed: list[Job] | None = None, options=None,
                 redo: dict | None = None):
        if mode not in ("handoff", "direct"):
            raise ValueError("mode must be 'handoff' or 'direct'")
        self.client = client
        self.target = target
        self.mode = mode
        self.install = install
        self.parallel = max(1, min(int(parallel), 6))
        self.redownload = redownload
        self.on_event = on_event or (lambda job: None)
        self.cancel = cancel or threading.Event()
        self._launch_lock = threading.Lock()
        #: MO2: mods under no "## heading" get a separator by what they are, and the mods that
        #: are there already are put under them too (separators.py).
        self.organize = organize
        #: The whole list, when the jobs are only what is left of it (for that placing).
        self.listed = listed
        self._found_some = False
        self._disk_full = False
        #: Asked with the list's jobs before the manager is prepared: what the install plan
        #: says about installer options (mo2addon.installer_options), or None.
        self.options = options
        #: {file id: when it was asked}: to be installed again over themselves (MO2).
        self.redo = redo

    def _options(self, jobs):
        if self.options is None:
            return None
        try:
            return self.options(jobs)
        except Exception:
            logging.getLogger("skyrimdl").exception("working out the installer options")
            return None

    def _emit(self, job: Job, state: str | None = None, note: str | None = None) -> None:
        if state is not None and state != job.state and state in (FAILED, DONE, SENT):
            log = logging.getLogger("skyrimdl")
            (log.warning if state == FAILED else log.info)("%s: %s %s", job.label, state, note or "")
        if state == FAILED and state != job.state:
            try:
                self.target.gave_up(job)        # MO2's installer needn't wait for this one
            except Exception:
                logging.getLogger("skyrimdl").exception("telling the mod manager about a failed download")
        if state is not None:
            job.state = state
        if note is not None:
            job.note = note
        self.on_event(job)

    def _key_for(self, job: Job) -> tuple[str | None, int | None]:
        entry = job.plan.entry
        if entry.nxm_key and job.option.file_id in entry.file_ids:
            return entry.nxm_key, entry.nxm_expires
        return None, None

    def layout(self, jobs: list[Job]) -> dict:
        """Where MO2 puts the list's mods: the separators from the top down - the list's own
        "## headings", then the ones made here - and which one each file goes under."""
        from . import separators
        from .downloader import safe_file_name
        names: dict = {}
        if self.organize:
            unknown = {j.plan.entry.game for j in jobs
                       if not j.plan.entry.section and j.plan.mod and not separators.known(j.plan.mod.category_id)}
            for game in unknown:
                try:
                    names[game] = self.client.categories(game)
                except NexusError:
                    logging.getLogger("skyrimdl").warning("Couldn't get Nexus's categories for %s", game)
        for job in jobs:
            entry = job.plan.entry
            job.separator = entry.section or (
                separators.group_for(job.plan, job.option, names.get(entry.game, {})) if self.organize else "")
        own = dict.fromkeys(j.plan.entry.section for j in jobs if j.plan.entry.section)
        used = {j.separator for j in jobs}
        return {"organize": self.organize, "own": separators.OWN,
                "separators": list(own) + [g for g in separators.GROUPS if g in used and g not in own],
                "mods": [{"mod_id": j.plan.entry.mod_id, "file_id": j.option.file_id,
                          "archive": safe_file_name(j.option.file_name), "separator": j.separator} for j in jobs]}

    def _layout(self, jobs: list[Job]) -> dict:
        """layout() of the whole list; the jobs get their separators too."""
        layout = self.layout(self.listed or jobs)
        if self.listed:
            where = {(m["mod_id"], m["file_id"]): m["separator"] for m in layout["mods"]}
            for job in jobs:
                job.separator = where.get((job.plan.entry.mod_id, job.option.file_id), job.plan.entry.section or "")
        return layout

    def _again(self) -> dict:
        return {"redo": self.redo} if self.redo else {}

    def install_only(self, jobs: list[Job], only=None) -> None:
        """Nothing is downloaded: the manager is told to install the list's files it already
        has, in the list's order. One that isn't all there is left out."""
        self.target.prepare(jobs, install=True, now=True, options=self._options(jobs), only=only,
                            layout=self._layout(jobs), **self._again())
        for job in jobs:
            if self.target.wrong_size(job.option):
                job.damaged = True
                self.target.gave_up(job)

    def run(self, jobs: list[Job], plan: list[Job] | None = None, only=None) -> list[Job]:
        """Download / send ``jobs``. ``plan``: everything the list installs, when ``jobs`` is only
        part of it (trying the failed ones again) - the manager's install plan stays whole.
        ``only``: the file ids of ``plan`` the manager is to install now."""
        whole = plan if plan is not None else jobs
        order = None
        try:
            order = self.target.prepare(whole, install=self.install, options=self._options(whole), only=only,
                                        layout=self._layout(whole), **self._again())
        except Exception:
            logging.getLogger("skyrimdl").exception("preparing the mod manager")
        if order:
            # Send them in the order the manager installs in, so it can install as they arrive.
            place = {id(job): i for i, job in enumerate(order)}
            ordered = sorted(jobs, key=lambda job: place.get(id(job), len(place)))
        else:
            ordered = jobs
        todo = []
        self._found_some = False
        for job in ordered:
            existing = None if self.redownload else self.target.existing(job.option)
            if existing:
                self._found_some = True
                job.path = existing
                job.done_bytes = job.total_bytes or 0
                self._emit(job, SKIPPED, f"already in the downloads folder ({existing.name})")
                continue
            damaged = None if self.redownload or self.mode != "handoff" else self.target.wrong_size(job.option)
            if damaged:
                # Sending the link would only make the manager ask "Download again?" and keep
                # a second copy under another name.
                self._found_some = True
                job.damaged = True
                size = f"{human_size(damaged.stat().st_size)} and Nexus says {job.option.size_text}"
                self._emit(job, FAILED, "already in the downloads folder, but "
                           + (f"its end is missing (it is {size}): " if archive_state(damaged) == "cut"
                              else f"it is {size}: ")
                           + "it may be damaged, so it isn't installed by itself. Delete it in "
                           f"{self.target.name}'s downloads and try again")
            else:
                todo.append(job)
        if self.mode == "handoff":
            sent: list[_Sent] = []
            for job in todo:
                if not self.cancel.is_set():
                    self._wait_for_room(sent)
                if self.cancel.is_set():
                    self._emit(job, STOPPED, "")
                    continue
                taken = self._handoff(job)
                if job.state == SENT:
                    sent.append(_Sent(job, time.monotonic(), taken=taken))
            self._settle(sent)
            self._arrived(sent)
        else:
            with ThreadPoolExecutor(max_workers=self.parallel) as pool:
                left = [pool.submit(self._direct, job) for job in todo]
                try:
                    while left:     # (a wait without an end can't be broken off with Ctrl+C on Windows)
                        ready, left = wait(left, timeout=0.5, return_when=FIRST_EXCEPTION)
                        for fut in ready:
                            fut.result()
                except BaseException:
                    self.cancel.set()       # or the pool downloads all the rest before it lets go
                    raise
            try:
                self.target.partial_dir().rmdir()  # only if empty
            except (OSError, ManagerError):
                pass
        return jobs

    # -- pacing links to the manager by what it's downloading ---------------------------------

    #: A link sent this recently counts as a download even before its file shows up.
    START_GRACE = 20.0
    #: Give up waiting for room after this long without any change (a stuck download).
    STUCK_AFTER = 15 * 60.0
    #: A link whose download hasn't shown up in the manager after this long was lost: send it
    #: again (MO2 drops a link that arrives while it is busy, with an error window).
    NEVER_STARTED = 90.0
    #: How many more times a lost link is sent before the file counts as failed.
    RESENDS = 2
    #: A download that hasn't received a byte for this long is stuck (MO2 leaves it at 0 B/s
    #: for good): it stops counting as one in progress, and the file counts as failed.
    STALLED = 5 * 60.0

    def _arrived(self, sent) -> None:
        """Files the manager has finished downloading: shown as done."""
        for item in sent:
            job = item[0]
            if job.state == SENT and self.target.download_state(job.option) == "done":
                self._emit(job, DONE, f"downloaded in {self.target.name}")

    def _downloads_seen(self, sent: "list[_Sent]") -> bool:
        """Can the manager's downloads be seen from here? Yes when one of this list's files is
        there: one just sent, or one from before (when only the last few are still to come)."""
        return self._found_some or any(item.seen for item in sent)

    def _resend_lost(self, sent: "list[_Sent]") -> None:
        """Send again the links whose downloads never started in the manager."""
        for item in sent:
            if not item.seen and (item.job.state != SENT or self.target.download_state(item.job.option)):
                item.seen = True
        if not self.target.resends or not self._downloads_seen(sent):
            return          # the manager's downloads can't be seen from here: no way to tell
        log = logging.getLogger("skyrimdl")
        for item in sent:
            job = item.job
            if item.seen or job.state != SENT or self.cancel.is_set() \
                    or time.monotonic() - item.at < self.NEVER_STARTED:
                continue
            if item.tries > self.RESENDS:
                log.warning("%s never started %s (sent %d times, taken: %s)", self.target.name, job.label,
                            item.tries, item.taken)
                if item.taken:
                    # The manager read the link and then gave up: it asks Nexus about the file
                    # first, and shows what Nexus answered (an "Internal Server Error", say).
                    note = (f"{self.target.name} took the link {item.tries} times but never started the "
                            f"download - it shows why (often a Nexus server error); try it again later")
                else:
                    note = (f"{self.target.name} didn't start this download (the link was sent "
                            f"{item.tries} times) - try it again")
                self._emit(job, FAILED, note)
                item.seen = True
                continue
            item.tries += 1
            log.info("%s didn't start %s: sending the link again (try %d)", self.target.name, job.label, item.tries)
            item.taken = self._handoff(job, again=True)
            item.at = time.monotonic()
            if job.state != SENT:
                item.seen = True

    def _settle(self, sent: "list[_Sent]") -> None:
        """After the last link: wait until every download has started (or been sent again)."""
        while not self.cancel.is_set():
            self._arrived(sent)
            self._resend_lost(sent)
            self._give_up_stalled(sent)
            if not self.target.resends or not self._downloads_seen(sent) or all(item.seen or item.job.state != SENT for item in sent):
                return
            self.cancel.wait(0.2 if self.NEVER_STARTED < 5 else 1.0)

    def _moving(self, sent: "list[_Sent]" = ()) -> int:
        """How many downloads in the manager's folder are getting data. One that has stopped
        (also one left over from an earlier run) doesn't take up a place."""
        parts = getattr(self, "_parts", None)
        if parts is None:
            parts = self._parts = {}
        now, seen = time.monotonic(), set()
        try:
            with os.scandir(self.target.downloads_dir()) as entries:
                names = [e.path for e in entries if e.name.lower().endswith(".unfinished")]
        except (OSError, ManagerError):
            return 0
        if not self.target.resends:         # Vortex: the ones it writes under their own names
            parts_there = (self.target.find_download(job.option)[1] for job, _ in sent if job.state == SENT)
            names += [str(part) for part in parts_there if part and str(part) not in names]
        for path in names:
            try:
                st = os.stat(path)      # not the folder's own listing: that lags for a file being written
            except OSError:
                continue
            seen.add(path)
            old = parts.get(path)
            if old is None:             # first look: go by when it was last written to
                parts[path] = (st.st_size, now - max(0.0, time.time() - st.st_mtime))
            elif old[0] != st.st_size:
                parts[path] = (st.st_size, now)
        for path in set(parts) - seen:
            del parts[path]
        return sum(1 for _, moved in parts.values() if now - moved < self.STALLED)

    def _give_up_stalled(self, sent: "list[_Sent]") -> None:
        """A sent file whose download has stopped getting data counts as failed (and says what
        to do in the manager): nothing waits for it any more."""
        now = time.monotonic()
        for item in sent:
            job = item.job
            if job.state != SENT:
                continue
            done, part = self.target.find_download(job.option)
            if done or not part:
                continue
            try:
                size = part.stat().st_size
            except OSError:
                continue
            if size != item.size:
                item.size, item.moved = size, now
            elif now - item.moved > self.STALLED:
                minutes = max(1, round(self.STALLED / 60))
                logging.getLogger("skyrimdl").warning("%s: stuck in %s at %s for %d min", job.label,
                                                      self.target.name, human_size(size), minutes)
                item.seen = True
                self._emit(job, FAILED, f"stuck at 0 B/s in {self.target.name} ({human_size(size)} arrived, "
                           f"nothing for {minutes} min). In its Downloads tab right-click it > Cancel "
                           f"(or Pause, then Resume), then try it again")

    def _in_progress(self, sent) -> int:
        downloading = self._moving(sent)
        now = time.monotonic()
        waiting = sum(1 for job, t in sent if job.state == SENT and now - t < self.START_GRACE
                      and not self.target.download_state(job.option))
        return downloading + waiting

    def _wait_for_room(self, sent) -> None:
        """Keep a few downloads going in the manager at once, not hundreds."""
        limit = max(1, int(getattr(self.target, "in_flight", 0) or 0))
        if not sent or not limit:
            return
        last_change, last = time.monotonic(), None
        while not self.cancel.is_set():
            self._arrived(sent)
            self._resend_lost(sent)
            self._give_up_stalled(sent)
            busy = self._in_progress(sent)
            if busy < limit:
                return
            state = (busy, sum(1 for j, _ in sent if j.state == DONE))
            if state != last:
                last, last_change = state, time.monotonic()
            elif time.monotonic() - last_change > self.STUCK_AFTER:
                logging.getLogger("skyrimdl").warning("%s's downloads haven't moved in a while: sending the next "
                                                      "link anyway", self.target.name)
                return
            self.cancel.wait(1.0)

    def _handoff(self, job: Job, again: bool = False) -> bool:
        """Send the file's link to the manager. True when the manager confirmed it took it."""
        key, expires = self._key_for(job)
        account = self.client._account
        url = nxm_url(job.plan.entry.game, job.plan.entry.mod_id, job.option.file_id,
                      key=key, expires=expires, user_id=account.user_id if account else None)
        try:
            taken = bool(self.target.handoff(url, install=self.install))
            self._emit(job, SENT, f"sent to {self.target.name}"
                       + (" again (it didn't start the first time)" if again else ""))
            return taken
        except ManagerError as err:
            self._emit(job, FAILED, str(err))
            return False

    DISK_FULL = "the disk with the downloads folder is full - free some space, then start again to carry on"

    def _direct(self, job: Job) -> None:
        if self.cancel.is_set() or self._disk_full:
            self._emit(job, STOPPED, self.DISK_FULL if self._disk_full else "")
            return
        entry = job.plan.entry
        try:
            key, expires = self._key_for(job)
            self._emit(job, WORKING, "asking Nexus for the link")
            urls = self.client.download_links(entry.game, entry.mod_id, job.option.file_id,
                                              key=key, expires=expires)
            folder = self.target.downloads_dir()
            dest = folder / safe_file_name(job.option.file_name)

            def progress(done: int, total: int | None) -> None:
                job.done_bytes, job.total_bytes = done, total or job.total_bytes
                job.track(done)
                self._emit(job, WORKING, "")

            for attempt in range(1, RETRIES + 2):
                try:
                    job.path = download(urls, dest, partial_dir=self.target.partial_dir(),
                                        expected_size=job.option.size_bytes, progress=progress,
                                        cancel=self.cancel)
                    break
                except (OSError, RuntimeError) as err:
                    here = isinstance(err, OSError)     # it can't be saved: only worth another try if in use
                    if attempt > RETRIES or (here and not isinstance(err, PermissionError)):
                        raise
                    # A dropped connection or a busy server: wait, then carry on from where it got to.
                    pause = RETRY_WAIT[min(attempt, len(RETRY_WAIT)) - 1]
                    self._emit(job, WORKING, f"{'could not save it' if here else 'connection problem'} ({err}) - "
                                             f"trying again in {pause} s (try {attempt + 1} of {RETRIES + 1})")
                    if self.cancel.wait(pause):
                        raise Cancelled() from None
                    if attempt >= 2 and not here:  # the link may have expired: ask for a new one
                        urls = self.client.download_links(entry.game, entry.mod_id, job.option.file_id,
                                                          key=key, expires=expires)
            with self._launch_lock:
                note = self.target.after_download(job.path, job.plan.mod, job.option, self.install)
            self._emit(job, DONE, note)
        except (Cancelled, StoppedError):
            self._emit(job, STOPPED, "stopped - start again to pick up where it left off")
        except (NexusError, ManagerError, OSError, RuntimeError) as err:
            self._disk_full = self._disk_full or disk_full(err)
            self._emit(job, FAILED, self.DISK_FULL if disk_full(err) else str(err))


def summary(jobs: list[Job]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for job in jobs:
        counts[job.state] = counts.get(job.state, 0) + 1
    return counts
