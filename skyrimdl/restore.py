"""Restore points: the order of your mods and plugins in an MO2 profile and which are switched
on, saved before each big change, to go back to. A point is a small .zip of the profile's own
list files. No mod files: a mod that was updated or removed since stays that way."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .mo2import import SEPARATOR, read_modlist_text
from .plugincount import plugins_on

log = logging.getLogger(__name__)

#: The profile's files that say the order and what is on. MO2 writes each of them.
FILES = ("modlist.txt", "plugins.txt", "loadorder.txt", "lockedorder.txt", "archives.txt")
ABOUT = "about.json"
#: Points made by the app itself that are kept; the ones you made stay until you delete them.
KEEP = 20


@dataclass(frozen=True)
class Point:
    path: Path
    when: float
    why: str
    profile: str
    mods: int = 0           # switched on
    plugins: int = 0
    own: bool = False       # you made it


@dataclass
class Changes:
    """What going back to a point does to the profile as it is now."""
    on: list = field(default_factory=list)          # mods it switches on
    off: list = field(default_factory=list)
    since: list = field(default_factory=list)       # not there then: switched off (and last)
    gone: list = field(default_factory=list)        # there then, and not now: stay gone
    plugins_on: list = field(default_factory=list)
    plugins_off: list = field(default_factory=list)


def folder_for(instance: Path, profile: str) -> Path:
    from .nexuscache import cache_dir
    key = hashlib.sha1(f"{os.path.normcase(str(instance))}|{profile}".encode("utf-8")).hexdigest()[:12]
    return cache_dir() / "restore" / key


def _read(profile_dir: Path) -> dict:
    found = {}
    for name in FILES:
        try:
            found[name] = (profile_dir / name).read_bytes()
        except FileNotFoundError:
            pass
    return found


def _contents(point: Point) -> dict:
    with zipfile.ZipFile(point.path) as z:
        return {name: z.read(name) for name in FILES if name in z.namelist()}


def _as_named_now(files: dict, now: dict) -> dict:
    """The point's files, with the names of today: Ready to play? gives a mod a shorter name when
    MO2 can't read its files, and it is the same mod."""
    from .mo2addon import NAME_MOST, shorten
    had, have = _mods(files), _mods(now)
    starts: dict = {}
    for name in have:
        if name not in had:
            starts.setdefault(name[:6].lower(), []).append(name)
    new = {}
    for old in had:
        if old in have or len(old) < 12:
            continue
        for name in starts.get(old[:6].lower(), ()):    # (how short it had to be depends on the folder)
            if len(name) < len(old) and name not in new.values() and \
                    any(shorten(old, most) == name for most in range(len(name), NAME_MOST + 1)):
                new[old] = name
                break
    if not new:
        return files
    lines = files["modlist.txt"].decode("utf-8", errors="surrogateescape").splitlines(keepends=True)
    for i, line in enumerate(lines):
        name = line[1:].strip()
        if line[:1] in "+-" and name in new:
            lines[i] = line.replace(name, new[name])
    return {**files, "modlist.txt": "".join(lines).encode("utf-8", errors="surrogateescape")}


def _write(path: Path, files: dict, about: dict) -> None:
    part = path.with_suffix(".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(ABOUT, json.dumps(about))
        for name, data in files.items():
            z.writestr(name, data)
    os.replace(part, path)


def _text(files: dict, name: str) -> str:
    return files.get(name, b"").decode("utf-8-sig", errors="replace")


def _mods(files: dict) -> dict:
    return {mod: on for mod, on in read_modlist_text(_text(files, "modlist.txt")) if not mod.endswith(SEPARATOR)}


def points(folder: Path) -> list[Point]:
    """The newest first."""
    out = []
    for path in folder.glob("*.zip") if folder.is_dir() else ():
        try:
            with zipfile.ZipFile(path) as z:
                about = json.loads(z.read(ABOUT))
            out.append(Point(path, float(about["when"]), str(about["why"]), str(about["profile"]),
                             int(about["mods"]), int(about["plugins"]), bool(about["own"])))
        except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as err:
            log.warning("restore point %s can't be read: %s", path.name, err)
    return sorted(out, key=lambda p: (p.when, p.path.name), reverse=True)


def save(folder: Path, profile_dir: Path, why: str, own: bool = False, keep: int = KEEP,
         spare: Point | None = None) -> Point | None:
    """Save the profile as it is. When nothing changed since the last point, that one will do
    (unless you ask for one yourself). ``spare``: one that stays, however old. None: there is
    no profile to save."""
    files = _read(profile_dir)
    mods = _mods(files)
    if not mods:
        return None
    before = points(folder)
    if before and not own:
        try:
            if _contents(before[0]) == files:
                return before[0]
        except (OSError, zipfile.BadZipFile):
            pass
    now = time.time()
    about = {"when": now, "why": why, "profile": profile_dir.name, "own": own,
             "mods": sum(mods.values()), "plugins": len(plugins_on(_text(files, "plugins.txt")))}
    folder.mkdir(parents=True, exist_ok=True)
    n, path = 0, folder / f"{int(now * 1000)}-0.zip"
    while path.exists():
        n += 1
        path = folder / f"{int(now * 1000)}-{n}.zip"
    _write(path, files, about)
    for old in [p for p in points(folder) if not p.own][keep:]:
        if spare is None or old.path != spare.path:
            delete(old)
    return Point(path, now, why, about["profile"], about["mods"], about["plugins"], own)


def delete(point: Point) -> None:
    point.path.unlink(missing_ok=True)


def changes(point: Point, profile_dir: Path) -> Changes:
    now = _read(profile_dir)
    then = _as_named_now(_contents(point), now)
    had, have = _mods(then), _mods(now)
    plugins_then, plugins_now = (plugins_on(_text(files, "plugins.txt")) for files in (then, now))
    low_then, low_now = {p.lower() for p in plugins_then}, {p.lower() for p in plugins_now}
    return Changes([m for m, on in had.items() if on and have.get(m) is False],
                   [m for m, on in had.items() if not on and have.get(m)],
                   [m for m in have if m not in had], [m for m in had if m not in have],
                   [p for p in plugins_then if p.lower() not in low_now],
                   [p for p in plugins_now if p.lower() not in low_then])


def to_give(point: Point, profile_dir: Path) -> Path:
    """The file for the add-on in MO2 to put back: the point's own, unless mods got another name."""
    files = _contents(point)
    now = _as_named_now(files, _read(profile_dir))
    if now is files:
        return point.path
    path = point.path.with_name("going-back.tmp")
    _write(path, now, {})
    return path


def put_back(point: Point, profile_dir: Path) -> None:
    """Write the point's files back. Only with MO2 closed: open, it has its own lists in mind and
    writes them over these (then its add-on does this: ask_addon's "restore")."""
    if point.profile != profile_dir.name:
        raise ValueError(f"this restore point is of the profile {point.profile}, not {profile_dir.name}")
    files = _as_named_now(_contents(point), _read(profile_dir))
    for name, data in files.items():
        part = profile_dir / (name + ".new")
        part.write_bytes(data)
        os.replace(part, profile_dir / name)
