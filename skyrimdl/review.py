"""The choices in mods' installers that nothing could decide: your list and My setup don't say,
so they were left as the author has them. Lists them with the author's words and pictures, and
keeps your answers, which the add-on in MO2 then goes by - for updates of the mod too."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from . import connections, fomod, installers, mo2addon
from .mo2import import SEPARATOR, current_profile, deep, profiles_dir, read_modlist

log = logging.getLogger(__name__)
ANSWERS_FILE = "installer-answers.json"


class Answers:
    """{mod id on Nexus: {"step > group": {"picked": [names], "of": [every name there was], "at": when}}}"""

    def __init__(self, path: Path | None = None):
        if path is None:
            from .config import config_dir
            path = config_dir() / ANSWERS_FILE
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self._all = {}
        for mod, answers in data.items() if isinstance(data, dict) else ():
            good = {where: a for where, a in answers.items() if isinstance(a, dict)} \
                if isinstance(answers, dict) else {}
            if good:
                self._all[mod] = good

    def all(self) -> dict:
        return {mod: dict(answers) for mod, answers in self._all.items()}

    def of(self, mod_id: int) -> dict:
        return dict(self._all.get(str(mod_id)) or {})

    def put(self, mod_id: int, where: str, picked: list, of: list) -> None:
        self._all.setdefault(str(mod_id), {})[where] = {"picked": list(picked), "of": list(of), "at": time.time()}
        self._save()

    def forget(self, mod_id: int, where: str) -> None:
        mine = self._all.get(str(mod_id)) or {}
        if mine.pop(where, None) is not None:
            if not mine:
                del self._all[str(mod_id)]
            self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".new")
        part.write_text(json.dumps(self._all, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)


def ticked(folder: Path | None = None) -> dict:
    """What the add-on in MO2 wrote down when it installed: {mod, lower case: {"step > group":
    [names], or the names as one text}}. Nothing of the ones MO2's own window did."""
    if folder is None:
        folder = mo2addon.status_path().parent
    out: dict = {}

    def lines(name):
        try:
            return (Path(folder) / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
    mine: dict = {}
    for line in lines(mo2addon.OPTIONS_LOG):        # (only the last run, and before 1.27 all there is)
        if line and not line[0].isspace():
            mine = out[re.split(r"   (?:\[|->|data folder: |packages)", line)[0].strip().lower()] = {}
            continue
        where, colon, names = line.strip().partition(": ")
        names, dash, _ = names.partition("   - ")
        if colon and dash and " > " in where:
            n = 1 + sum(1 for w in mine if w == where or re.fullmatch(re.escape(where) + r" \(\d+\)", w))
            mine[where if n == 1 else f"{where} ({n})"] = names
    for line in lines(mo2addon.TICKED_FILE):
        try:
            said = json.loads(line)
            out[said["mod"].lower()] = dict(said.get("ticked") or {})
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return {mod: picks for mod, picks in out.items() if picks}


def _places(said, names: list) -> list | None:
    """The places of the options a record names; None when it doesn't fit this installer."""
    if isinstance(said, list):
        return [i for i, name in enumerate(names) if name in said] if set(said) <= set(names) else None
    if said == "nothing":
        return []
    ways = [(said, [])]             # names joined with ", ", which can have commas themselves
    while ways:
        rest, at = ways.pop()
        for i in range(at[-1] + 1 if at else 0, len(names)):
            if names[i] and rest == names[i]:
                return at + [i]
            if names[i] and rest.startswith(names[i] + ", "):
                ways.append((rest[len(names[i]) + 2:], at + [i]))
    return None


@dataclass
class Choice:
    name: str
    about: str = ""
    image: str = ""         # its path in the archive; "" when there is none
    able: bool = True       # can be picked, with the mods you have


@dataclass
class Question:
    where: str              # "step > group"
    one: bool               # one of them, not several
    none: bool              # picking nothing is fine
    options: list
    picked: list            # the places of what is installed, or would be
    reason: str
    answered: bool = False  # by you
    known: bool = True      # False: installed, but there is no telling with what


@dataclass
class Item:
    """One file of the list with questions."""
    plan: object
    file_id: int
    name: str               # the mod in MO2, or the file
    installed: bool
    path: Path
    found: installers.Found
    files: set = field(default_factory=set)     # what is in the mod's folder
    folder: Path | None = None
    ticked: dict = field(default_factory=dict)  # what the add-on ticked when it installed it
    questions: list = field(default_factory=list)
    differs: bool = False   # your answers aren't what is installed

    def picture(self, choice: Choice) -> bytes | None:
        return installers.unpack(self.path, choice.image) if choice.image else None


@dataclass
class Report:
    items: list = field(default_factory=list)
    read: int = 0           # mods looked at
    unread: int = 0         # their download isn't there any more, or can't be read
    stopped: bool = False
    look: object = None

    @property
    def open(self) -> int:
        """How many questions you haven't answered."""
        return sum(not q.answered for item in self.items for q in item.questions)

    def again(self, item: Item, answers: dict) -> None:
        """After an answer: what it is now (an answer can bring up another question)."""
        self.look(item, answers)


def _picture_path(found: installers.Found, image: str) -> str:
    """The author's path to a picture, as the archive has it."""
    if not image:
        return ""
    return found.by_name.get((found.base + image.replace("\\", "/").lstrip("/")).lower(), "")


class _Files:
    """What the files in an installed mod's folder say about the options of its installer."""

    def __init__(self, installer, item: Item):
        self.item, self._laid, self._brought = item, {}, None
        self.installer = installer

    def of(self, files: list) -> set:
        """Where these would go."""
        key = tuple(id(f) for f in files)
        if key not in self._laid:
            try:
                self._laid[key] = set(fomod.lay_out(files, self.item.found.listing, self.item.found.base)[0])
            except fomod.Unsure:
                self._laid[key] = set()
        return self._laid[key]

    def brought(self, where: str) -> int:
        """By how many parts of the installer this file is put there."""
        if self._brought is None:
            self._brought = Counter()
            for files in [self.installer.required, *(files for _, files in self.installer.conditional),
                          *(o.files for step in self.installer.steps for group in step.groups for o in group.options)]:
                self._brought.update(self.of(files))
        return self._brought[where]

    def there(self, option) -> bool | None:
        """Whether this option is installed; None when its files don't tell: it has none, or
        they can be there without it."""
        names = self.of(option.files)
        if not names <= self.item.files:
            return False
        return True if any(self.brought(name) == 1 for name in names) else None

    def now(self, pick) -> list | None:
        """The places of the options that are installed; None when there is no telling."""
        said = self.item.ticked.get(pick.where)
        if said is not None:
            at = _places(said, [o.name for o in pick.options])
            if at is not None and all(self.of(pick.options[i].files) <= self.item.files for i in at):
                return at         # (else it was installed another way since)
        there = [self.there(o) for o in pick.options]
        at = [i for i, yes in enumerate(there) if yes]
        if pick.kind in ("SelectExactlyOne", "SelectAtMostOne"):
            if len(at) == 1:
                return at
            rest = [i for i, yes in enumerate(there) if yes is None]
            if not at and len(rest) == 1 and pick.kind == "SelectExactlyOne":
                return rest      # none of the others
            return [] if not at and not rest and pick.kind == "SelectAtMostOne" else None
        return None if None in there else at


def _differs(pick, item: Item, files: _Files, at: list | None, answer: dict, other: bool) -> bool:
    """Whether what you chose is not what is installed. ``other``: your answer makes a difference."""
    if at is not None:
        return any(pick.options[i].files or pick.options[i].flags for i in set(at) ^ set(pick.at))
    there = [files.there(o) for o in pick.options]
    if any(there[i] is False if i in pick.at else there[i] for i in range(len(there))):
        return True
    # No telling: then it goes by whether the mod was installed since you chose.
    if not other or item.folder is None or not item.files:
        return False
    try:
        installed = max(os.stat(deep(item.folder / name)).st_ctime for name in sorted(item.files)[:3])
    except OSError:
        return False
    return installed < float(answer.get("at") or 0)


def _look(item: Item, answers: dict, known, setup, state, versions: dict) -> None:
    item.questions, item.differs = [], False
    installer = fomod.parse(item.found.data)
    own = item.plan.entry.mod_id
    mine = answers.get(str(own)) or {}

    def decide(answers):
        for something in (False, True):         # (as the add-on does it)
            result = fomod.choose(installer, state, known, setup, own_id=own, versions=versions, something=something,
                                  answers=answers)
            placed, missing = fomod.lay_out(result.files, item.found.listing, item.found.base)
            if placed or missing:
                break
        return result, placed
    result, placed = decide(mine)
    files, before, same = _Files(installer, item), {}, True
    if mine and item.installed:
        without, was = decide(None)
        before, same = {p.where: p.at for p in without.picks}, was == placed
    for pick in result.picks:
        answered = pick.reason == fomod.YOURS
        if not answered and pick.certain and not any(u.startswith(pick.where + ": ") for u in result.unsure):
            continue
        now = files.now(pick) if item.installed else None
        if answered and item.installed and _differs(pick, item, files, now, mine.get(pick.where) or {},
                                                    not same and before.get(pick.where) != pick.at):
            item.differs = True
        item.questions.append(Question(
            pick.where, pick.kind in ("SelectExactlyOne", "SelectAtMostOne"), pick.kind in ("SelectAtMostOne", "SelectAny"),
            [Choice(o.name, o.about, _picture_path(item.found, o.image), i in pick.able)
             for i, o in enumerate(pick.options)],
            pick.at if answered or now is None else now, pick.reason, answered,
            answered or not item.installed or now is not None))


def scan(instance: Path, mods_dir: Path, downloads: Path, jobs, *, known=(), setup=None, game=None, answers=None, done=None,
         cache=None, on_progress=None, cancel=None, workers: int = 2, reader=installers.read, find=None) -> Report:
    """Every picked file of the list that is downloaded, installed yet or not. The arguments are
    connections.scan's; ``answers``: Answers.all(), ``done``: ticked()."""
    mods_dir, downloads = Path(mods_dir), Path(downloads)
    stopped = lambda: cancel is not None and cancel.is_set()     # noqa: E731
    profile = profiles_dir(Path(instance)) / current_profile(Path(instance))
    modlist = [(name, on) for name, on in read_modlist(profile) if not name.endswith(SEPARATOR)]
    installed = connections._installed(mods_dir, [name for name, _ in modlist])
    here, waiting = connections.placed(installed, downloads, jobs, find)
    what = [(job, path, name) for job, path, name in here] + [(job, path, None) for job, path in waiting]
    known = fomod.Known(known)
    state = connections._State(profile, connections.in_the_game(Path(instance), mods_dir, modlist))
    versions = {"game": ".".join(map(str, game))} if game else {}
    report = Report(look=lambda item, now: _look(item, now, known, setup, state, versions))

    def work(job, path, name):
        if stopped():
            return None
        if path is None:
            return False if name is not None else None      # (not downloaded yet: nothing to ask)
        try:
            found = reader(path, cache=cache)
        except installers.Unreadable as err:
            log.info("can't be read: %s", err)
            return False
        if found is None:
            return True
        item = Item(job.plan, job.option.file_id, name or job.option.name, name is not None, path, found,
                    connections._files(mods_dir / name) if name is not None else set(),
                    mods_dir / name if name is not None else None,
                    (done or {}).get(name.lower()) or {} if name is not None else {})
        try:
            report.again(item, answers or {})
        except fomod.Unsure:
            return True             # MO2's own window does this one
        return item if item.questions else True

    rows = {}
    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="installers") as pool:
        waits = {pool.submit(work, *one): i for i, one in enumerate(what)}
        for ready, future in enumerate(as_completed(waits), 1):
            i = waits[future]
            try:
                rows[i] = future.result()
            except Exception:
                log.exception("looking in the installer of %s", what[i][0].option.name)
                rows[i] = False
            if on_progress and not stopped():
                on_progress(ready, len(what))
    for i in range(len(what)):
        if rows[i] is False:
            report.unread += 1
        elif rows[i] is not None:
            report.read += 1
            if rows[i] is not True:
                report.items.append(rows[i])
    report.stopped = stopped()
    return report
