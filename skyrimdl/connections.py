"""Missed connections: once everything is installed, is everything there that goes together?

Looks at every mod of the list that is installed in MO2:

- **option**: its own installer has something for a mod you have (a patch, as a rule) that
  isn't installed: the mod is installed again to get it;
- **patch**: its Files tab on Nexus has a file for another mod of yours that you didn't get;
- **needs**: a mod it requires on Nexus is neither installed nor in your list;
- **install**: you picked the file, and it isn't installed.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from . import compat, fomod, installers
from .gameversion import mo2_game_path
from .mo2import import SEPARATOR, current_profile, deep, overwrite_dir, profiles_dir, read_modlist
from .plugincount import profile_plugins

#: {kind: (heading, what it means)}, in the order shown.
KINDS = {
    "needs": ("Required mods", "needed by a mod you have, and nowhere to be found"),
    "option": ("Patches in installers", "in the mod's own installer, for a mod you have"),
    "patch": ("Patch files on Nexus", "on the mod's page, for a mod you have"),
    "install": ("Not installed", "picked in your list, and not in MO2"),
}

INSTALL, DOWNLOAD = "Install it", "Download it"


@dataclass
class Row:
    kind: str
    what: str
    mod: str
    why: str
    fix: str
    plan: object = None
    file_id: int = 0
    mod_id: int = 0
    url: str = ""


@dataclass
class Report:
    missed: list = field(default_factory=list)
    mods: int = 0           # of the list, installed
    read: int = 0           # of those, the archives looked in
    unread: int = 0         # the download isn't there any more, or can't be read
    stopped: bool = False

    def count(self, kind) -> int:
        return sum(1 for r in self.missed if r.kind == kind)


def patch_files(report, skip=lambda plan, file_id: False, texture: str = "") -> list:
    """Patch files for other mods of the list that aren't ticked: [(plan, file id, whose)]."""
    whose = {(id(f.plan), f.file_id): f.other.title for f in report.by_kind(compat.PATCH) if f.other is not None}
    return [(plan, fid, whose.get((id(plan), fid), "another mod"))
            for plan, fid in compat.patches_to_tick(report, skip=skip, texture=texture)]


def version_files(plans, target, skip=lambda plan, file_id: False) -> list:
    """Optional files that say they are for exactly your game version, of mods where you have no
    file that does (an SKSE mod's "plugin for Skyrim 1.6.1170"): [(plan, file id, what for)]."""
    from .gameversion import version_text
    from .selection import MISC, OPTIONAL
    if target is None or not target.version:
        return []

    says = re.compile(r"(?<!\d)" + r"[._-]".join(map(str, target.version)) + r"(?!\d)")

    def exact(o):
        return bool(says.search(f"{o.name} {o.file_name}"))

    out = []
    for plan in plans:
        if plan.error or plan.skipped or not plan.selected or any(exact(o) for o in plan.selected_options()):
            continue
        fits = [o for o in plan.options if o.category in (OPTIONAL, MISC) and exact(o) and not o.fit.hidden
                and not compat.not_for_auto(o) and not skip(plan, o.file_id)]
        if fits:
            best = max(fits, key=lambda o: (o.category == OPTIONAL, o.uploaded))
            out.append((plan, best.file_id, f"Skyrim {version_text(target.version)}, your game version"))
    return out


def _archive_name(text: str) -> str:
    return re.split(r"[\\/]+", text.strip().strip('"'))[-1].lower()


def _installed(mods_dir: Path, names) -> dict:
    """{mod in MO2: (Nexus mod id, the archive it was installed from, in small letters, the
    Nexus file ids in it)}"""
    from .managers.mo2 import _section
    out = {}
    for name in names:
        try:
            text = (mods_dir / name / "meta.ini").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        general = _section(text, "General")
        try:
            mod_id = int(general.get("modid", "").strip('"') or 0)
        except ValueError:
            mod_id = 0
        files = {int(value) for key, value in _section(text, "installedFiles").items()
                 if key.endswith("fileid") and value.isdigit()}
        out[name] = (mod_id, _archive_name(general.get("installationfile", "")), files)
    return out


def _files(folder: Path) -> set:
    out = set()
    top = deep(folder)
    start = len(top) + 1
    for where, _, files in os.walk(top):
        inside = where[start:].replace("\\", "/").lower()
        out.update((inside + "/" if inside else "") + f.lower() for f in files)
    out.discard("meta.ini")
    return out


def in_the_game(instance: Path, mods_dir: Path, modlist) -> list:
    """The folders that MO2 shows the game as one Data folder."""
    game = mo2_game_path(instance)
    return ([Path(game) / "Data"] if game else []) + [mods_dir / name for name, on in modlist if on] \
        + [overwrite_dir(instance)]


class _State:
    """What an installer asks about: is this file there, and is that plugin on?"""

    def __init__(self, profile: Path, folders):
        self.plugins = {name.lower(): on for name, on in profile_plugins(profile)}
        self._inside: dict = {(): None}         # a folder in Data -> {what is in it: [its places on disk]}
        self._top, self._lock = [str(folder) for folder in folders], threading.Lock()

    def _look_in(self, where: tuple) -> dict:
        """What is in this folder, in small letters. Each is read once: installers ask about the
        same few folders, and with thousands of mods asking every mod about every file is slow."""
        if self._inside.get(where) is None:
            out = self._inside[where] = {}
            for folder in self._look_in(where[:-1]).get(where[-1], ()) if where else self._top:
                try:
                    names = os.listdir(deep(folder))
                except OSError:             # a file, or gone
                    continue
                for name in names:
                    out.setdefault(name.lower(), []).append(os.path.join(folder, name))
        return self._inside[where]

    def __call__(self, name: str) -> str:
        where = [p for p in re.split(r"[\\/]+", name) if p]
        if not where:
            return "Missing"
        if where[-1].lower().endswith((".esp", ".esm", ".esl")):
            on = self.plugins.get(where[-1].lower())
            return "Missing" if on is None else "Active" if on else "Inactive"
        *folders, name = (part.lower() for part in where)
        with self._lock:
            return "Active" if name in self._look_in(tuple(folders)) else "Missing"


def placed(installed: dict, downloads: Path, jobs, find=None) -> tuple[list, list]:
    """The list's files that are installed in MO2, [(job, its download or None, the mod in MO2)],
    and the ones that aren't, [(job, its download or None)]."""
    from .downloader import safe_file_name
    by_archive = {archive: name for name, (_, archive, _) in installed.items() if archive}
    by_file = {(mod_id, fid): name for name, (mod_id, _, files) in installed.items() for fid in files}
    here, waiting = [], []
    for job in jobs:
        path = downloads / safe_file_name(job.option.file_name)
        name = by_archive.get(path.name.lower()) or by_file.get((job.plan.entry.mod_id, job.option.file_id))
        path = find(job.option) if find else path if path.is_file() else None
        name = name or (by_archive.get(path.name.lower()) if path else None)
        if name is not None:
            here.append((job, path, name))
        else:
            waiting.append((job, path))
    return here, waiting


def scan(instance: Path, mods_dir: Path, downloads: Path, jobs, *, known=(), setup=None, game=None,
         patches=(), requirements=(), cache=None, on_progress=None, cancel=None, workers: int = 2,
         reader=installers.read, find=None) -> Report:
    """``jobs``: the list's picked files (.plan, .option). ``known``: what they bring
    (mo2addon.known_mods). ``patches``: [(plan, file id, the mod it is for)], as far as Nexus's
    file lists tell. ``requirements``: engine.missing_requirements'. ``find``: where the download
    of a file is (Target.existing), or None."""
    instance, mods_dir, downloads = Path(instance), Path(mods_dir), Path(downloads)
    stopped = lambda: cancel is not None and cancel.is_set()     # noqa: E731
    report = Report()
    profile = profiles_dir(instance) / current_profile(instance)
    modlist = [(name, on) for name, on in read_modlist(profile) if not name.endswith(SEPARATOR)]
    installed = _installed(mods_dir, [name for name, _ in modlist])
    ids = {mod_id for mod_id, _, _ in installed.values() if mod_id}

    for need in requirements:
        r = need.requirement
        if r.external or r.dlc or not r.mod_id or r.mod_id in ids:
            continue
        by = list(need.needed_by)
        report.missed.append(Row("needs", r.name, ", ".join(by[:3]) + (f" and {len(by) - 3} more" if len(by) > 3 else ""),
                                 "required on its Nexus page" + (f": {r.notes}" if r.notes else ""),
                                 "Add it to your list", mod_id=r.mod_id, url=r.url))
    for plan, file_id, other in patches:
        opt = next((o for o in plan.options if o.file_id == file_id), None)
        if opt is not None:
            report.missed.append(Row("patch", opt.name, plan.title, f"for {other}", DOWNLOAD,
                                     plan, file_id, plan.entry.mod_id))

    here, waiting = placed(installed, downloads, jobs, find)
    report.mods = len(here)

    if setup is None or setup.tick_patches:
        known = fomod.Known(known)
        state = _State(profile, in_the_game(instance, mods_dir, modlist))
        versions = {"game": ".".join(map(str, game))} if game else {}

        def look(job, path, name):
            if stopped():
                return None
            if path is None:
                return False
            try:
                found = reader(path, cache=cache)
            except installers.Unreadable as err:
                logging.getLogger("skyrimdl").info("can't be read: %s", err)
                return False
            if found is None:
                return []
            return installers.missed(found, _files(mods_dir / name), known, setup, state,
                                     own_id=job.plan.entry.mod_id, versions=versions)

        rows = {}
        with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="installers") as pool:
            waits = {pool.submit(look, *what): i for i, what in enumerate(here)}
            for done, future in enumerate(as_completed(waits), 1):
                i = waits[future]
                try:
                    rows[i] = future.result()
                except Exception:
                    logging.getLogger("skyrimdl").exception("looking in the installer of %s", here[i][2])
                    rows[i] = False
                if on_progress and not stopped():
                    on_progress(done, len(here))
        for i, (job, _, name) in enumerate(here):
            if rows.get(i) is False:
                report.unread += 1
            elif rows.get(i) is not None:
                report.read += 1
                for m in rows[i]:
                    report.missed.append(Row(
                        "option", m.option, name, f"for {m.why}" + (f" ({m.group})" if m.group else ""),
                        "Install it again with this", job.plan, job.option.file_id, job.plan.entry.mod_id))
    for job, downloaded in waiting:
        report.missed.append(Row("install", job.option.name, job.plan.title,
                                 "downloaded, and not installed" if downloaded else "not downloaded yet",
                                 INSTALL if downloaded else DOWNLOAD, job.plan, job.option.file_id,
                                 job.plan.entry.mod_id))
    report.stopped = stopped()
    order = list(KINDS)
    report.missed.sort(key=lambda r: order.index(r.kind))
    return report
