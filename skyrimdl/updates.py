"""Find newer files for the ones you picked.

Asks Nexus again for each mod's Files tab and uses its record of which file
replaced which (authors upload a new version and Nexus links old -> new),
plus files that moved to "Old versions" or were removed.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .gameversion import GameTarget
from .nexus import NexusError, file_links
from .selection import ARCHIVED, CURRENT, OLD, FileOption, annotate, primary_file, sort_options


@dataclass
class Update:
    plan: object
    old: FileOption
    new: FileOption | None     # None: no replacement found
    note: str
    unfit: str = ""            # why it isn't taken by itself: for another game version, say

    @property
    def label(self) -> str:
        if self.new is None:
            return f"{self.plan.title}: {self.old.name} - {self.note}"
        old_v = f" v{self.old.version}" if self.old.version else ""
        new_v = f" v{self.new.version}" if self.new.version else ""
        note = "; ".join(x for x in (self.note, self.unfit) if x)
        return f"{self.plan.title}: {self.old.name}{old_v} → {self.new.name}{new_v} ({note})"


def _line(file_id: int, links: dict[int, int]) -> list[int]:
    """The files that took this one's place, one after the other (Nexus's old -> new links)."""
    line = []
    while file_id in links and links[file_id] not in line:
        file_id = links[file_id]
        line.append(file_id)
    return line


def _latest(file_id: int, updates: list[dict]) -> int:
    """Follow Nexus's old -> new links to the newest file."""
    links = file_links(updates)
    return ([file_id] + _line(file_id, {k: v for k, v in links.items() if v != file_id}))[-1]


def _newest(file_id: int, links: dict[int, int], by_id: dict) -> tuple[FileOption | None, str]:
    """(the newest file in this one's line, "") - the newest that is current and made for your
    game. When there is only one that isn't: that one, and why it isn't taken by itself."""
    line = [by_id[i] for i in _line(file_id, links) if i in by_id and i != file_id]
    good = [o for o in line if o.category in CURRENT and not o.fit.hidden]
    if good:
        return good[-1], ""
    if not line:
        return None, ""
    newest = line[-1]
    return newest, ((newest.fit.note or "for another game version") if newest.fit.hidden
                    else "its author has taken it back")


def behind(plan) -> bool:
    """Is a newer file that fits known already (from the last lookup) for one you picked?"""
    by_id = {o.file_id: o for o in plan.options}
    for fid in plan.selected:
        new, unfit = _newest(fid, plan.newer_than or {}, by_id)
        if new is not None and not unfit and new.file_id not in plan.selected:
            return True
    return False


NEWER = "newer file uploaded"
MOVED = "updated to the newer file"


def ready(found: list[Update]) -> tuple[list[Update], list[Update]]:
    """(the updates to take without asking, the ones to leave to you). Taken: what Nexus itself
    links as the newer version of your file, for your game version. Left: one for another game
    version, a guess at a replacement, a file that's gone."""
    go, left = [], []
    for u in found:
        if u.new is not None and u.new.file_id == u.old.file_id:
            continue            # the same file with another label: nothing to download
        (go if u.new is not None and u.note == NEWER and not u.unfit else left).append(u)
    return go, left


def check_plan(client, plan, target: GameTarget | None = None) -> list[Update]:
    entry = plan.entry
    raw_files, file_updates = client.files_and_updates(entry.game, entry.mod_id, fresh=True)
    try:
        plan.mod = client.mod(entry.game, entry.mod_id, fresh=True)
    except NexusError:
        pass
    fresh = sort_options([FileOption.from_api(f) for f in raw_files])
    annotate(fresh, target)
    by_id = {o.file_id: o for o in fresh}
    old_by_id = {o.file_id: o for o in plan.options}
    links = file_links(file_updates)
    plan.newer_than = {**(plan.newer_than or {}), **links}
    found: list[Update] = []
    for fid in plan.selected:
        old = old_by_id.get(fid) or by_id.get(fid)
        if old is None:
            continue
        now = by_id.get(fid)
        newest, unfit = _newest(fid, links, by_id)
        if newest is not None:
            found.append(Update(plan, old, newest, NEWER, unfit))
        elif now is None or now.category in (OLD, ARCHIVED):
            # Only suggest a file from the same section (Main / Optional...) that isn't picked already.
            same_kind = [o for o in fresh if o.category == old.category and o.category in CURRENT
                         and not o.fit.hidden and o.file_id not in plan.selected]
            guess = primary_file(same_kind) if same_kind else None
            why = "removed from Nexus" if now is None else "moved to old versions"
            found.append(Update(plan, old, guess, why + ("; is this its replacement?" if guess else "")))
        elif (now.version and old.version and now.version != old.version) or now.uploaded > old.uploaded:
            found.append(Update(plan, old, now, "same file, updated"))
    plan.options = fresh  # show what's on Nexus now
    return found


def check_updates(client, plans, target: GameTarget | None = None, *, workers: int = 4,
                  progress=None) -> tuple[list[Update], list[str]]:
    todo = [p for p in plans if p.mod and not p.error and not p.skipped and p.selected]
    updates: list[Update] = []
    errors: list[str] = []

    def one(plan):
        try:
            return check_plan(client, plan, target), None
        except NexusError as err:
            return [], f"{plan.title}: {err}"
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for i, (found, err) in enumerate(pool.map(one, todo), start=1):
            updates += found
            if err:
                errors.append(err)
            if progress:
                progress(i, len(todo))
    return updates, errors


def apply(updates: list[Update]) -> int:
    """Swap old files for their replacements in each mod's picks."""
    n = 0
    for u in updates:
        if u.new is None or u.old.file_id not in u.plan.selected:
            continue
        sel = u.plan.selected
        if u.new.file_id == u.old.file_id:  # the same file, re-uploaded: nothing to swap
            u.plan.reason = "updated file (same file on Nexus)"
            n += 1
            continue
        u.plan.newer_than = {**(u.plan.newer_than or {}), u.old.file_id: u.new.file_id}
        if u.new.file_id in sel:
            sel.remove(u.old.file_id)
        else:
            sel[sel.index(u.old.file_id)] = u.new.file_id
        u.plan.reason = MOVED
        n += 1
    return n


def mend(plans, target: GameTarget | None = None) -> list:
    """Put right the picks that an update moved to an old or archived file (1.23 followed links
    that are the wrong way round on Nexus), or that are built for another game version while the
    build for yours is known by now. Returns the mods whose pick changed."""
    from .engine import has_list_rule, rechoose
    from .selection import choose
    out = []
    for p in plans:
        if p.error or p.skipped or p.chosen_by_user or has_list_rule(p.entry):
            continue
        by_id = {o.file_id: o for o in p.options}
        lost = lambda: [f for f in p.selected if f in by_id and by_id[f].category not in CURRENT]  # noqa: E731
        if any(by_id[f].fit.hidden for f in p.selected if f in by_id):
            now = choose(p.entry, p.options, None, target)
            if now.selected and not now.needs_choice and not any(by_id[f].fit.hidden for f in now.selected):
                rechoose(p, None, target)
                out.append(p)
            continue
        bad = lost()
        if not bad or p.reason != MOVED:
            continue
        before = list(p.selected)
        for fid in bad:
            new, unfit = _newest(fid, p.newer_than or {}, by_id)
            if new is not None and not unfit:
                apply([Update(p, by_id[fid], new, NEWER)])
        if lost():
            rechoose(p, None, target)
        if p.selected != before:
            out.append(p)
    return out


def newer_on_nexus(plans, updated: list[dict]) -> list:
    """Mods in the list with a file on Nexus newer than any file we know of (from one
    "updated this week" answer). Marks them with ``newer_files``."""
    latest = {}
    for u in updated:
        try:
            latest[int(u.get("mod_id"))] = int(u.get("latest_file_update") or 0)
        except (TypeError, ValueError):
            continue
    out = []
    for p in plans:
        if p.error or p.skipped or not p.options or p.entry.mod_id not in latest:
            continue
        known = max((o.uploaded for o in p.options), default=0)
        if latest[p.entry.mod_id] > known + 60:
            p.newer_files = True
            out.append(p)
    return out
