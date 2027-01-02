"""The choices in mods' installers that nothing could decide: your list and My setup don't say,
so they were left as the author has them. Lists them with the author's words and pictures, and
keeps your answers, which the add-on in MO2 then goes by - for updates of the mod too."""

from __future__ import annotations

import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from . import connections, fomod, installers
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
    questions: list = field(default_factory=list)
    differs: bool = False   # your answers aren't what is installed

    def picture(self, choice: Choice) -> bytes | None:
        return installers.unpack(self.path, choice.image) if choice.image else None


@dataclass
class Report:
    items: list = field(default_factory=list)
    read: int = 0           # mods looked at
    unread: int = 0         # their download isn't there any more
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
    want = (found.base + image.replace("\\", "/").lstrip("/")).lower()
    return next((p for p in found.paths if p.lower() == want), "")


def _there(option, found: installers.Found, files: set) -> bool | None:
    """Is what this option installs there? None when it installs nothing."""
    try:
        placed, _ = fomod.lay_out(option.files, found.paths, found.base)
    except fomod.Unsure:
        return None
    return all(where in files for where in placed) if placed else None


def _installed_now(pick, found, files: set, one: bool) -> list | None:
    """The places of the options that are installed; None when the files don't tell."""
    there = [_there(o, found, files) for o in pick.options]
    at = [i for i, yes in enumerate(there) if yes]
    if one and len(at) > 1:     # one's files can be part of another's: the one with the most
        size = {i: len(fomod.lay_out(pick.options[i].files, found.paths, found.base)[0]) for i in at}
        most = max(size.values())
        at = [i for i in at if size[i] == most]
        if len(at) > 1:
            return None
    if not at and (one or None in there):
        return None
    return at


def _differs(pick, item: Item, answer: dict, before: list | None) -> bool:
    """Whether what you chose is not what is installed. ``before``: the places it would have
    ticked without your answer."""
    found, files = item.found, item.files
    brings = {}
    for i, option in enumerate(pick.options):
        try:
            brings[i] = set(fomod.lay_out(option.files, found.paths, found.base)[0])
        except fomod.Unsure:
            brings[i] = set()
    chosen = set().union(*(brings[i] for i in pick.at)) if pick.at else set()
    if not chosen <= files:
        return True
    if any(names and names <= files and not names <= chosen for i, names in brings.items() if i not in pick.at):
        return True
    # Files of the same names from another option can't be told apart: then it goes by whether the
    # mod was installed since you chose.
    others = [names for i, names in brings.items() if i not in pick.at and chosen and names >= chosen]
    if not others or before is None or before == pick.at or item.folder is None:
        return False
    try:
        installed = os.stat(deep(item.folder / sorted(chosen)[0])).st_ctime
    except OSError:
        return False
    return installed < float(answer.get("at") or 0)


def _look(item: Item, answers: dict, known, setup, state, versions: dict) -> None:
    item.questions, item.differs = [], False
    installer = fomod.parse(item.found.data)
    own = item.plan.entry.mod_id
    for something in (False, True):         # (as the add-on does it)
        result = fomod.choose(installer, state, known, setup, own_id=own, versions=versions, something=something,
                              answers=answers.get(str(own)))
        placed, missing = fomod.lay_out(result.files, item.found.paths, item.found.base)
        if placed or missing:
            break
    mine = answers.get(str(own)) or {}
    before = {}
    if mine and item.installed:
        before = {p.where: p.at for p in fomod.choose(installer, state, known, setup, own_id=own, versions=versions).picks}
    for pick in result.picks:
        answered = pick.reason == fomod.YOURS
        if not answered and pick.certain and not any(u.startswith(pick.where + ": ") for u in result.unsure):
            continue
        one = pick.kind in ("SelectExactlyOne", "SelectAtMostOne")
        now = _installed_now(pick, item.found, item.files, one) if item.installed else None
        if answered and item.installed and _differs(pick, item, mine.get(pick.where) or {}, before.get(pick.where)):
            item.differs = True
        item.questions.append(Question(
            pick.where, one, pick.kind in ("SelectAtMostOne", "SelectAny"),
            [Choice(o.name, o.about, _picture_path(item.found, o.image), i in pick.able)
             for i, o in enumerate(pick.options)],
            pick.at if answered or now is None else now, pick.reason, answered))


def scan(instance: Path, mods_dir: Path, downloads: Path, jobs, *, known=(), setup=None, game=None, answers=None,
         cache=None, on_progress=None, cancel=None, workers: int = 2, reader=installers.read, find=None) -> Report:
    """Every picked file of the list that is downloaded, installed yet or not. The arguments are
    connections.scan's; ``answers``: Answers.all()."""
    mods_dir, downloads = Path(mods_dir), Path(downloads)
    stopped = lambda: cancel is not None and cancel.is_set()     # noqa: E731
    profile = profiles_dir(Path(instance)) / current_profile(Path(instance))
    modlist = [(name, on) for name, on in read_modlist(profile) if not name.endswith(SEPARATOR)]
    installed = connections._installed(mods_dir, [name for name, _ in modlist])
    here, waiting = connections.placed(installed, downloads, jobs, find)
    what = [(job, path, name) for job, path, name in here] + [(job, path, None) for job, path in waiting]
    known = fomod.Known(known)
    state = connections._State(profile, [mods_dir / name for name, on in modlist if on])
    versions = {"game": ".".join(map(str, game))} if game else {}
    report = Report(look=lambda item, now: _look(item, now, known, setup, state, versions))

    def work(job, path, name):
        if stopped():
            return None
        if path is None:
            return False if name is not None else None      # (not downloaded yet: nothing to ask)
        found = reader(path, cache=cache)
        if found is None:
            return True
        item = Item(job.plan, job.option.file_id, name or job.option.name, name is not None, path, found,
                    connections._files(mods_dir / name) if name is not None else set(),
                    mods_dir / name if name is not None else None)
        try:
            report.again(item, answers or {})
        except fomod.Unsure:
            return True             # MO2's own window does this one
        return item if item.questions else True

    rows = {}
    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="installers") as pool:
        waits = {pool.submit(work, *one): i for i, one in enumerate(what)}
        for done, future in enumerate(as_completed(waits), 1):
            i = waits[future]
            try:
                rows[i] = future.result()
            except Exception:
                log.exception("looking in the installer of %s", what[i][0].option.name)
                rows[i] = False
            if on_progress and not stopped():
                on_progress(done, len(what))
    for i in range(len(what)):
        if rows[i] is False:
            report.unread += 1
        elif rows[i] is not None:
            report.read += 1
            if rows[i] is not True:
                report.items.append(rows[i])
    report.stopped = stopped()
    return report
