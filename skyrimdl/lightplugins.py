"""Light plugins: which of the regular plugins that are on can be marked light (ESL-flagged), so
that they don't count towards the 254 the game loads - and marking them.

A light plugin has room for record numbers up to FFF only. One whose own records all fit can be
marked as it is: that is one bit in its header, and nothing else changes (the rules are xEdit's:
"Find ESP plugins which could be turned into ESL"). The others would have to be renumbered,
which changes every reference to them, so that is left to xEdit.
"""

from __future__ import annotations

import json
import logging
import mmap
import os
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from . import selection
from .mo2import import current_profile, deep, profiles_dir
from .plugincount import LIGHT_FLAG, MASTER_FLAG, REGULAR_LIMIT, plugin_files, profile_plugins, the_game_s
from .setupcheck import _Ids, _words, read_plugin

log = logging.getLogger(__name__)
KEPT_FILE = "light-plugins.json"
LAST = 0xFFF            # the highest number of a record in a light plugin
FIRST = 0x800           # the lowest, before header version 1.71
NEW_HEADER = 1.709
NEW_GAME = (1, 6, 1130)    # the first that takes the lower numbers
_KIND = re.compile(rb"[A-Z0-9_]{4}")     # of a record: "WEAP", "NPC_"
ROOM = LAST - FIRST + 1
#: {kind: (heading, what it means)}, in the order they are shown.
KINDS = {
    "ready": ("Can be light", "safe to mark as they are"),
    "risk": ("Can be light, with a risk", "not done unless you pick it"),
    "made": ("Made light here", "can be set back"),
    "xedit": ("Only with xEdit", "its records have to be renumbered first"),
    "full": ("Too much in it", "more new records than a light plugin has room for"),
    "no": ("Can't be light", ""),
}


@dataclass
class Inside:
    """What a plugin has in it, as far as this matters."""
    masters: list
    version: float
    new: int = 0            # records of its own
    highest: int = 0        # their highest number, and the lowest
    lowest: int = 0xFFFFFF
    cells: bool = False     # places among them
    changes: dict = field(default_factory=dict)     # its master's place -> [highest number, changes a cell of it]


@dataclass
class Row:
    kind: str               # one of KINDS
    plugin: str
    mod: str                # in MO2
    path: Path
    why: str
    new: int = 0
    mod_id: int = 0
    stamp: tuple = ()       # the file when it was looked at
    was: str = "ready"      # what it is without what was done here


@dataclass
class Report:
    profile: str
    regular: int = 0
    light: int = 0
    rows: list = field(default_factory=list)
    stopped: bool = False

    def sort(self) -> None:
        """By name; what is too big for now, the smallest first."""
        order = list(KINDS)
        self.rows.sort(key=lambda r: (order.index(r.kind), r.new if r.kind in ("xedit", "full") else 0, r.plugin.lower()))

    def of(self, kind: str) -> list:
        return [r for r in self.rows if r.kind == kind]

    @property
    def after(self) -> int:
        """How many regular ones are left when all that can be light are."""
        return self.regular - len(self.of("ready"))

    @property
    def over(self) -> int:
        return max(0, self.after - REGULAR_LIMIT)


def look_inside(path: Path) -> Inside | None:
    """Goes through the headers of all its records. None: damaged, or not a plugin."""
    head = read_plugin(path)
    if head is None:
        return None
    with open(deep(path), "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
        end = len(data)
        size = struct.unpack_from("<I", data, 4)[0]
        version = struct.unpack_from("<f", data, 30)[0] if data[24:28] == b"HEDR" and end >= 34 else 0.0
        out = Inside(head[1], version)
        own, at, unpack = len(head[1]), 24 + size, struct.Struct("<4sIII").unpack_from
        while at < end:
            if at + 24 > end:
                return None
            kind, size, _, form = unpack(data, at)
            if kind == b"GRUP":         # a group's size has what is in it: go in
                if size < 24 or at + size > end:
                    return None
                at += 24
                continue
            at += 24 + size
            if at > end or not _KIND.fullmatch(kind):
                return None
            number, place = form & 0xFFFFFF, form >> 24
            if place >= own:
                out.new += 1
                out.highest, out.lowest = max(out.highest, number), min(out.lowest, number)
                out.cells = out.cells or kind == b"CELL"
            else:
                there = out.changes.setdefault(place, [0, False])
                there[0] = max(there[0], number)
                there[1] = there[1] or kind == b"CELL"
        return out


def _stamp(path: Path) -> tuple:
    st = os.stat(deep(path))
    return st.st_size, st.st_mtime_ns


class _Kept:
    """The plugins that were made light here: {path: [size, changed]}. One that is another file by
    now (an update of the mod) isn't ours any more."""

    def __init__(self, path: Path | None):
        if path is None:
            from .config import config_dir
            path = config_dir() / KEPT_FILE
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.all = data if isinstance(data, dict) else {}

    def has(self, path: Path) -> bool:
        try:
            return self.all.get(str(path)) == list(_stamp(path))
        except OSError:
            return False

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".new")
        part.write_text(json.dumps(self.all, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)


def _judge(inside: Inside | None, others: list, master: bool, unread=(), game=None) -> tuple[str, str]:
    """(kind, why). ``others``: [(plugin, [highest number, changes a cell])] of the ones that change it;
    ``unread``: the ones that may, and can't be read."""
    if inside is None:
        return "no", "it can't be read: it is damaged, or still being installed"
    first = 1 if inside.version >= NEW_HEADER else FIRST
    news = f"{inside.new:,} new record{'' if inside.new == 1 else 's'}"
    if inside.new and inside.highest > LAST:
        room = LAST - first + 1
        if inside.new > room:
            return "full", f"{news}, and a light plugin has room for {room:,}"
        return "xedit", f"{news}, with numbers too high for a light plugin: \u201cCompact FormIDs for ESL\u201d in xEdit " \
                        "changes them, and then the patches for it have to be made for that too"
    if inside.new and inside.lowest < first:
        return "no", "it has records with numbers below 800, which only plugins with the newer header (1.71) can have"
    wrong = [name for name, (highest, _) in others if highest > LAST]
    if wrong:
        return "no", f"{_words(wrong)} change{'s' if len(wrong) == 1 else ''} records it doesn't have (made for another " \
                     "version of it), and the game would take those for others"
    if unread:
        return "no", f"{_words(unread)} may change it and can't be read (damaged?), so there is no telling"
    if inside.new and inside.lowest < FIRST and game and tuple(game) < NEW_GAME:
        return "risk", "it has records with numbers below 800: on your version of the game that takes the mod BEES " \
                       "(Backported Extended ESL Support)"
    cells = [name for name, (_, cell) in others if cell]
    if master and inside.cells and cells:
        return "risk", f"it is a master with new places in it that {_words(cells)} change{'s' if len(cells) == 1 else ''}: " \
                       "a bug in the game can undo such changes when it is light"
    return "ready", news if inside.new else "it only changes what other plugins have"


def check(instance: Path, mods_dir: Path, *, game=None, kept: Path | None = None, on_progress=None, cancel=None) -> Report:
    """Look at every plugin that is on in MO2. Only reads. ``game``: its version, (1, 6, 1170), when known."""
    instance, mods_dir = Path(instance), Path(mods_dir)
    stopped = lambda: cancel is not None and cancel.is_set()     # noqa: E731
    name = current_profile(instance)
    profile = profiles_dir(instance) / name
    report, ids, ours = Report(name), _Ids(mods_dir), _Kept(kept)
    files = plugin_files(instance, mods_dir, profile)
    heads, regular, made = {}, [], set()
    for plugin, on in profile_plugins(profile):
        low = plugin.lower()
        if not on or low not in files:
            continue
        path, mod = files[low]
        heads[low] = head = read_plugin(path)
        if low.endswith(".esl") or head and head[0] & LIGHT_FLAG:
            report.light += 1
            if low.endswith(".esl") or not ours.has(path):
                continue
            made.add(low)
        else:
            report.regular += 1
        if mod != "game" and not the_game_s(low):
            regular.append(low)

    # Theirs, and the ones that change them.
    wanted = set(regular)
    to_read = regular + [low for low, head in heads.items()
                         if low not in wanted and head and wanted & {m.lower() for m in head[1]}]
    inside, others, unread, stamps = {}, {}, {}, {}
    for done, low in enumerate(to_read, 1):
        if stopped():
            report.stopped = True
            return report
        path = files[low][0]
        try:
            stamps[low] = _stamp(path)
            inside[low] = look_inside(path)
        except (OSError, ValueError, struct.error) as err:
            log.info("reading %s: %s", path, err)
            inside[low] = None
        if inside[low] is None and heads[low]:
            for master in heads[low][1]:
                unread.setdefault(master.lower(), []).append(path.name)
        for place, change in (inside[low].changes.items() if inside[low] else ()):
            others.setdefault(inside[low].masters[place].lower(), []).append((path.name, change))
        if on_progress:
            on_progress(done, len(to_read))
    for low in regular:
        path, mod = files[low]
        master = low.endswith(".esm") or bool(heads[low] and heads[low][0] & MASTER_FLAG)
        kind, why = _judge(inside[low], others.get(low, []), master, unread.get(low, ()), game)
        report.rows.append(Row("made" if low in made else kind, path.name, mod, path, why, inside[low].new if inside[low] else 0,
                               ids.of(mod) if mod != "Overwrite" else 0, stamps.get(low, ()), kind))
    report.sort()
    return report


def _set(row: Row, light: bool) -> None:
    """Change the one bit in its header that says so."""
    if _stamp(row.path) != row.stamp:
        raise ValueError("it changed since it was looked at: look again")
    with open(deep(row.path), "r+b") as fh:
        head = fh.read(12)
        if len(head) < 12 or head[:4] != b"TES4":
            raise ValueError("it isn't a plugin")
        flags = struct.unpack_from("<I", head, 8)[0]
        fh.seek(8)
        fh.write(struct.pack("<I", flags | LIGHT_FLAG if light else flags & ~LIGHT_FLAG))


def _change(rows: list, light: bool, kept: Path | None) -> tuple[list, list]:
    ours, done, failed = _Kept(kept), [], []
    for row in rows:
        try:
            _set(row, light)
            row.stamp = _stamp(row.path)
        except PermissionError:
            failed.append((row.plugin, "it is in use, or write-protected"))
            continue
        except (OSError, ValueError) as err:
            failed.append((row.plugin, str(err)))
            continue
        done.append(row.plugin)
        row.kind, row.was = ("made", row.kind) if light else (row.was, row.was)
        if light:
            ours.all[str(row.path)] = list(row.stamp)
        else:
            ours.all.pop(str(row.path), None)
    if done:
        ours.save()
    return done, failed


def mark(rows: list, kept: Path | None = None) -> tuple[list, list]:
    """Mark these light: ([plugins], [(plugin, why not)]). Only the ones that can be."""
    return _change([r for r in rows if r.kind in ("ready", "risk")], True, kept)


def unmark(rows: list, kept: Path | None = None) -> tuple[list, list]:
    """Set the ones that were made light here back to regular."""
    return _change([r for r in rows if r.kind == "made"], False, kept)


def light_version(plan):
    """A file of this mod that says it is the light one and isn't picked, or None."""
    for opt in plan.options:
        text = f"{opt.name} {opt.file_name}"
        if opt.file_id not in plan.selected and not opt.fit.hidden and selection.says_light(text) \
                and (opt.category in selection.CURRENT or opt.was_old):
            return opt
    return None
