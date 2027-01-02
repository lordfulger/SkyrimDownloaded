"""Ready to play? Looks through an MO2 profile for what crashes the game at startup, or quietly
breaks a mod:

- a plugin that needs another one (its master) that isn't there, or is there but switched off:
  the game closes before the main menu;
- a mod that is on while its plugin is off: it's installed and does nothing;
- a plugin that is empty or damaged;
- an SKSE plugin (DLL) built for another game version, which SKSE refuses to load - by the
  rules in SKSE's own source (PluginManager::CheckPluginCompatibility);
- SKSE itself, or the Address Library, not there for this game version;
- more regular plugins than the game loads.

Only reads: every header that is switched on, and the exports of every DLL. What to do about a
problem is in ``Problem.do``, for the add-on in MO2 to carry out (see mo2addon.ask_addon).
"""

from __future__ import annotations

import os
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

from .gameversion import GameTarget, fit, mo2_game_path, version_text
from .mo2addon import NAME_MOST, shorten
from .mo2import import SEPARATOR, current_profile, deep, overwrite_dir, profiles_dir, read_modlist
from .plugincount import LIGHT_FLAG, REGULAR_LIMIT, profile_plugins, the_game_s

_EXTS = (".esp", ".esm", ".esl")
#: What is listed, the worst first: {kind: (heading, what it means)}.
KINDS = {
    "game": ("Game folder not found", "so what is in it couldn't be checked"),
    "skse": ("SKSE files missing", "your SKSE mods need these"),
    "limit": ("Too many plugins", "more than the game can load"),
    "path": ("Path too long", "MO2 can't read these where they are"),
    "master": ("Needs a missing plugin", "the game closes before the main menu"),
    "damaged": ("Damaged plugins", "empty or cut short: install their mods again"),
    "off": ("Switched off", "installed, but the game doesn't load it"),
    "version": ("Wrong game version", "SKSE won't load these"),
    "coming": ("Waiting for a mod", "what it needs is in your list, and not installed yet"),
}
LATELY = 120.0      # seconds: a file written since may be one that MO2 is still installing
TOO_LONG = 260      # characters in a path, with the one Windows keeps for itself
SKSE_PAGE = "https://www.nexusmods.com/skyrimspecialedition/mods/30379"
ADDRESS_LIBRARY_PAGE = "https://www.nexusmods.com/skyrimspecialedition/mods/32444"


@dataclass
class Problem:
    kind: str           # one of KINDS
    what: str           # the plugin, the DLL
    mod: str            # the mod in MO2 it is from
    why: str
    do: list = field(default_factory=list)      # [(what to do, name)], for the add-on
    fix: str = ""       # ...in words
    mod_id: int = 0
    url: str = ""
    in_all: bool = True     # "Fix all" does it too, not only when you select it
    needed: bool = False    # another plugin that is on can't do without

    @property
    def stops(self) -> bool:
        """The game doesn't start with this."""
        return self.kind in ("master", "limit") or self.needed


@dataclass
class Report:
    profile: str
    problems: list = field(default_factory=list)
    plugins: int = 0        # switched on
    regular: int = 0        # of those, the ones that count towards the limit
    dlls: int = 0
    dlls_checked: bool = False      # not without knowing the game version

    def count(self, *kinds) -> int:
        return sum(1 for p in self.problems if p.kind in kinds)


def to_do(problems) -> list:
    """Everything there is to do about these, each once; a mod is switched on before its plugins,
    and gets another name last: the other steps go by the one it has."""
    return sorted(dict.fromkeys(step for p in problems for step in p.do),
                  key=lambda step: {"mod_on": 0, "mod_rename": 2}.get(step[0], 1))


# -- reading the files --------------------------------------------------------------------------

def read_plugin(path: Path):
    """(flags, [the plugins it needs]) from a plugin's header, or None if it can't be read."""
    try:
        with open(deep(path), "rb") as fh:
            head = fh.read(24)
            if len(head) < 24 or head[:4] != b"TES4":
                return None
            size, flags = struct.unpack_from("<II", head, 4)
            data = fh.read(min(size, 1 << 20))
    except OSError:
        return None
    masters, at = [], 0
    while at + 6 <= len(data):
        kind, length = data[at:at + 4], struct.unpack_from("<H", data, at + 4)[0]
        if kind == b"MAST":
            raw = data[at + 6:at + 6 + length].split(b"\0")[0]
            try:
                masters.append(raw.decode("utf-8"))
            except UnicodeDecodeError:
                masters.append(raw.decode("cp1252", "replace"))
        at += 6 + length
    return flags, masters


@dataclass
class Dll:
    machine: int
    built: int                  # when, in seconds since 1970 (or what the compiler put there)
    exports: set
    version: bytes = b""        # what SKSEPlugin_Version points at


def read_dll(path: Path) -> Dll | None:
    """A DLL's exports, from its headers and export table alone. None: not a DLL, or damaged."""
    try:
        with open(deep(path), "rb") as fh:
            def at(offset, size):
                fh.seek(offset)
                data = fh.read(size)
                if len(data) < size:
                    raise ValueError("cut short")
                return data

            if at(0, 2) != b"MZ":
                return None
            pe = struct.unpack("<I", at(0x3c, 4))[0]
            if at(pe, 4) != b"PE\0\0":
                return None
            machine, sections, built, _, _, optional_size, _ = struct.unpack("<HHIIIHH", at(pe + 4, 20))
            optional = at(pe + 24, optional_size)
            wide = struct.unpack_from("<H", optional)[0] == 0x20b
            table = struct.unpack_from("<I", optional, 112 if wide else 96)[0]
            places = []
            for i in range(sections):
                size, rva, raw_size, raw = struct.unpack_from("<IIII", at(pe + 24 + optional_size + 40 * i, 40), 8)
                places.append((rva, max(size, raw_size), raw))

            def where(rva):
                for start, size, raw in places:
                    if start <= rva < start + size:
                        return raw + rva - start
                raise ValueError("points outside the file")

            result = Dll(machine, built, set())
            if not table:
                return result
            count, functions, names, ordinals = struct.unpack_from("<IIII", at(where(table), 40), 24)
            if not count:
                return result
            count = min(count, 20000)
            pointers = struct.unpack(f"<{count}I", at(where(names), 4 * count))
            for i, pointer in enumerate(pointers):
                fh.seek(where(pointer))
                name = fh.read(64).split(b"\0")[0].decode("latin-1")
                result.exports.add(name)
                if name == "SKSEPlugin_Version":
                    index = struct.unpack("<H", at(where(ordinals) + 2 * i, 2))[0]
                    rva = struct.unpack("<I", at(where(functions) + 4 * index, 4))[0]
                    result.version = at(where(rva), 848)
            return result
    except (OSError, ValueError, struct.error):
        return None


_ADDRESS_LIBRARY, _SIGNATURES, _NEW_STRUCTS = 1, 2, 4       # SKSEPluginVersionData.versionIndependence
_NO_STRUCTS, _ADDRESS_LIBRARY_V5 = 1, 2                     # ...versionIndependenceEx


def _versions(data: bytes) -> list:
    out = []
    for packed in struct.unpack_from("<16I", data, 780):
        if not packed:
            break
        out.append((packed >> 24, packed >> 16 & 0xFF, packed >> 4 & 0xFFF))
    return list(dict.fromkeys(out))


def wont_load(dll: Dll, game) -> str:
    """Why SKSE won't load this DLL on this game version, or "" when it will (or it isn't an
    SKSE plugin). The same questions SKSE asks, in the same order."""
    old, new = "SKSEPlugin_Query" in dll.exports, bool(dll.version)
    if not (old or new or "SKSEPlugin_Load" in dll.exports):
        return ""
    if dll.machine == 0x14c:
        return "it is for the original Skyrim of 2011"
    if game[1] < 6:
        return "" if old else "it is for the Anniversary Edition (1.6) only"
    if not new:
        return "it is built for Special Edition 1.5.97"
    ex, independence = struct.unpack_from("<II", dll.version, 772)
    if independence & ~7:
        return "it is built for a newer SKSE"
    independent = bool(independence & (_ADDRESS_LIBRARY | _SIGNATURES))
    if independence & _ADDRESS_LIBRARY and game >= (1, 7, 99) and not ex & _ADDRESS_LIBRARY_V5 \
            and 520128000 <= dll.built < 1748217600:
        independent = False         # built before the Address Library of 1.7.99
    if independent and not ex & _NO_STRUCTS:
        if game >= (1, 6, 629) and not independence & _NEW_STRUCTS:
            return "it is built for a game version before 1.6.629"
        if game < (1, 6, 629) and independence & _NEW_STRUCTS:
            return "it is built for 1.6.629 and later"
    if not independent:
        versions = _versions(dll.version)
        if game not in versions:
            return "it is built for " + (", ".join(version_text(v) for v in versions[:4]) or "an earlier version")
    return ""


# -- the check ----------------------------------------------------------------------------------

def _entries(folder: Path) -> list:
    try:
        return os.listdir(deep(folder))
    except OSError:
        return []


def _just_written(path: Path) -> bool:
    try:
        st = os.stat(deep(path))
    except OSError:
        return True         # gone again
    return any(-LATELY < time.time() - at < LATELY for at in (st.st_mtime, st.st_ctime))


class _Ids:
    """The Nexus mod id of an installed mod, from its meta.ini."""

    def __init__(self, mods_dir: Path):
        self.mods_dir, self.seen = mods_dir, {}

    def of(self, name: str) -> int:
        if name not in self.seen:
            self.seen[name] = 0
            try:
                with open(self.mods_dir / name / "meta.ini", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        key, _, value = line.partition("=")
                        if key.strip().lower() == "modid":
                            self.seen[name] = int(value.strip().strip('"') or 0)
                            break
            except (OSError, ValueError):
                pass
        return self.seen[name]


def _words(names, most=3) -> str:
    names = list(names)
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def check(instance: Path, mods_dir: Path, game=None, known=(), on_progress=None) -> Report:
    """``game``: its version, (1, 6, 1170). ``known``: what the list brings, as in the install
    plan ([{"id", "name", "files"}]): a mod still to be installed isn't a missing one."""
    instance, mods_dir = Path(instance), Path(mods_dir)
    said = on_progress or (lambda text: None)
    name = current_profile(instance)
    profile = profiles_dir(instance) / name
    report = Report(name)
    ids = _Ids(mods_dir)

    # Every file that counts, the winning one last: the game's, each mod that is on, Overwrite.
    said("Looking through your mods\u2026")
    game_dir = mo2_game_path(instance)
    mods = [(mod, on) for mod, on in read_modlist(profile) if not mod.endswith(SEPARATOR)]
    sources = [(Path(game_dir) / "Data", "")] if game_dir else []
    sources += [(mods_dir / mod, mod) for mod, on in mods if on] + [(overwrite_dir(instance), "Overwrite")]
    files, dlls, libraries, skse, root = {}, {}, set(), [], []
    copies: dict = {}           # DLL -> every copy of it, the one that wins last
    for folder, mod in sources:
        for entry in _entries(folder):
            low = entry.lower()
            if low.endswith(_EXTS):
                files[low] = (folder / entry, mod, entry)
            elif low == "skse":
                skse.append((folder / entry, mod))
            elif low == "root":
                root += _entries(folder / entry)
    for folder, mod in skse:
        place = next((e for e in _entries(folder) if e.lower() == "plugins"), None)
        for entry in _entries(folder / place) if place else ():
            if entry.lower().endswith(".dll"):
                copies.setdefault(entry.lower(), []).append((folder / place / entry, mod))
                dlls[entry.lower()] = (folder / place / entry, mod, entry)
            elif entry.lower().endswith(".bin"):
                libraries.add(entry.lower())
    switched_off = {}           # plugins of the mods that are off
    for mod, on in mods:
        if not on:
            for entry in _entries(mods_dir / mod):
                if entry.lower().endswith(_EXTS):
                    switched_off.setdefault(entry.lower(), (mods_dir / mod / entry, mod, entry))

    # Without the game's folder its own plugins count as there: that is one problem, not one for
    # every plugin.
    no_game = "skyrim.esm" not in files
    if no_game:
        report.problems.append(Problem("game", "Your game folder", "", (
            f"there is no Skyrim.esm in {Path(game_dir) / 'Data'}" if game_dir else "MO2 doesn't say where it is")
            + ": is the drive connected, and is the game's folder right in MO2's settings?"))

    # Plugins
    said("Reading your plugins\u2026")
    state = {plugin.lower(): on for plugin, on in profile_plugins(profile)}
    headers = {}

    def header(low):
        if low not in headers:
            hit = files.get(low) or switched_off.get(low)
            headers[low] = read_plugin(hit[0]) if hit else None
        return headers[low]

    def is_on(low):
        if low not in files:
            return no_game and the_game_s(low)
        return state.get(low, files[low][1] == "")

    fine: dict = {}

    def can_work(low) -> bool:
        """It is there, and so is everything it needs (whether that is on or not)."""
        if low not in files and low not in switched_off:
            return no_game and the_game_s(low)
        if low not in fine:
            fine[low] = True            # (two that need each other)
            head = header(low)
            fine[low] = head is None or all(can_work(m.lower()) for m in head[1])
        return fine[low]

    wanted: dict = {}                   # a plugin that is off -> the ones that need it
    brings = {str(f).lower(): (int(mod.get("id") or 0), str(mod.get("name") or ""))
              for mod in known for f in mod.get("files") or ()}
    installed: set = set()
    missing = []
    if no_game:
        own = [low for low, on in state.items() if on and low not in files and the_game_s(low)]
        report.plugins, report.regular = len(own), sum(not low.endswith(".esl") for low in own)
    for low in sorted(files, key=lambda n: files[n][2].lower()):
        if not is_on(low):
            continue
        head = header(low)
        report.plugins += 1
        if head is None:
            report.regular += not low.endswith(".esl")
            path, mod, plugin = files[low]
            if not _just_written(path):
                report.problems.append(Problem("damaged", plugin, mod or "the game", "can't be read: it is empty or damaged "
                                               "(or in use). Install its mod again", mod_id=ids.of(mod) if mod else 0))
            continue
        if not (low.endswith(".esl") or head[0] & LIGHT_FLAG):
            report.regular += 1
        lacks = [m for m in head[1] if not can_work(m.lower())]
        if lacks:
            missing.append((low, lacks))
            continue
        stack = list(head[1])
        while stack:
            need = stack.pop().lower()
            if not is_on(need) and low not in wanted.setdefault(need, []):
                wanted[need].append(low)
                more = header(need)
                stack += more[1] if more else []

    if missing and brings:
        installed = {ids.of(mod) for mod, _ in mods}
    def waits(low, seen=()) -> bool:
        """Everything that keeps this plugin from working is in the list, still to be installed."""
        if low in files or low in switched_off:
            head = header(low)
            return low in seen or all(waits(m.lower(), (*seen, low)) for m in (head[1] if head else ())
                                      if not can_work(m.lower()))
        mod_id, title = brings.get(low, (0, ""))
        return bool(title) and mod_id not in installed

    for low, lacks in missing:
        _, mod, plugin = files[low]
        reasons, coming = [], True
        for need in lacks:
            mod_id, title = brings.get(need.lower(), (0, ""))
            if (need.lower() in files or need.lower() in switched_off) and waits(need.lower()):
                reasons.append(f"{need}, which is waiting itself")
            elif need.lower() in files or need.lower() in switched_off:
                coming = False
                reasons.append(f"{need}, which can't work itself")
            elif title and mod_id not in installed:
                reasons.append(f"{need}: {title} is in your list but not installed yet")
            elif title:
                coming = False
                reasons.append(f"{need}: {title} is installed without it")
            else:
                coming = False
                reasons.append(f"{need}, which isn't installed")
        report.problems.append(Problem(
            "coming" if coming else "master", plugin, mod or "the game", "needs " + "; ".join(reasons[:3])
            + (f"; and {len(reasons) - 3} more" if len(reasons) > 3 else ""),
            [] if coming else [("plugin_off", plugin)], "" if coming else "Switch this plugin off", ids.of(mod) if mod else 0))

    def rightly_off(low) -> bool:
        """For another game version by its name, or a plugin without one (".esp")."""
        stem = files[low][2].rpartition(".")[0]
        return not stem.strip() or bool(game) and fit(stem, "", "", GameTarget(tuple(game))).hidden

    def regular(low) -> bool:
        head = header(low)
        return not (low.endswith(".esl") or head and head[0] & LIGHT_FLAG)

    room = REGULAR_LIMIT - report.regular - sum(map(regular, wanted))
    idle = [n for n in files if files[n][1] and not is_on(n) and n not in wanted and can_work(n) and not rightly_off(n)]
    for low in sorted(idle, key=lambda n: files[n][2].lower()) + list(wanted):
        path, mod, plugin = files.get(low) or switched_off[low]
        fits = low in wanted or not regular(low) or room > 0
        room -= low not in wanted and regular(low) and fits
        do = ([] if low in files else [("mod_on", mod)]) + [("plugin_on", plugin)]
        needers = [files[n][2] for n in wanted.get(low, ())]
        why = (f"{_words(needers)} need{'s' if len(needers) == 1 else ''} it" if needers else
               "its mod is on, so it was probably meant to be on" if fits else
               f"its mod is on. \u201cFix all\u201d leaves it off: with it, more than the {REGULAR_LIMIT} regular plugins that "
               "the game loads would be on")
        report.problems.append(Problem("off", plugin, mod or "the game", why, do,
                                       "Switch the mod on" if len(do) > 1 else "Switch it on", ids.of(mod) if mod else 0,
                                       in_all=fits, needed=low in wanted))

    # Windows and MO2 open nothing past 259 characters
    named = {mod.lower() for mod, _ in mods}
    longest: dict = {}
    for path, mod, plugin in files.values():
        longest[mod] = max(longest.get(mod, 0), len(plugin))
    for low in sorted(files, key=lambda n: files[n][2].lower()):
        path, mod, plugin = files[low]
        if len(str(path)) < TOO_LONG or not mod or mod == "Overwrite":
            continue
        new = shorten(mod, min(NAME_MOST, TOO_LONG - 1 - len(str(mods_dir)) - 2 - longest[mod]))
        do = [("mod_rename", mod, new)] if 10 < len(new) < len(mod) and new.lower() not in named else []
        report.problems.append(Problem(
            "path", plugin, mod, f"its path is {len(str(path))} characters long, and MO2 can't read past {TOO_LONG - 1}"
            + (f": a shorter name for the mod helps (\u201c{new}\u201d)" if do else ": give its mod a shorter name in MO2"),
            do, "Shorten the mod's name" if do else "", ids.of(mod)))

    if report.regular > REGULAR_LIMIT:
        report.problems.append(Problem(
            "limit", f"{report.regular} regular plugins", "", f"the game loads {REGULAR_LIMIT} at most (light ones, "
            "ESL-flagged, don't count): see which ones can be made light, get the ESL version of a mod, or switch some off",
            fix="Light plugins\u2026"))

    # SKSE plugins
    if game and game[1] >= 5:
        said("Reading your SKSE plugins\u2026")
        report.dlls_checked = True
        by_address = []
        for path, mod, entry in (dlls[n] for n in sorted(dlls)):
            dll = read_dll(path)
            if dll is None or not any(e.startswith("SKSEPlugin_") for e in dll.exports):
                continue
            report.dlls += 1
            why = wont_load(dll, tuple(game))
            if why:
                mod_id = ids.of(mod) if mod else 0
                good = next((m for other, m in reversed(copies[entry.lower()][:-1]) if m and mod not in ("", "Overwrite")
                             and (d := read_dll(other)) is not None and not wont_load(d, tuple(game))), None)
                report.problems.append(Problem(
                    "version", entry, mod or "the game", f"{why}, and your game is {version_text(game)}" + (
                        f". The one in {good} would load, but this one is used instead" if good else ""),
                    [("mod_above", good, mod)] if good else [], f"Let {good} win" if good else "", mod_id))
            elif dll.version and struct.unpack_from("<I", dll.version, 776)[0] & _ADDRESS_LIBRARY:
                by_address.append(entry)
        numbers = "{}_{}_{}".format(*game)
        beside = [e.lower() for e in (_entries(Path(game_dir)) if game_dir else []) + root]
        if report.dlls and not no_game and not any(e.startswith(f"skse64_{numbers}") and e.endswith(".dll")
                                                for e in beside):
            report.problems.append(Problem(
                "skse", "SKSE", "", f"skse64_{numbers}.dll isn't in your game folder, and your SKSE mods ({report.dlls:,} DLLs) need it: "
                f"get the SKSE for {version_text(game)}, and copy its .exe and .dll files next to SkyrimSE.exe",
                url=SKSE_PAGE))
        if by_address and game[1] >= 6 and f"versionlib-{numbers.replace('_', '-')}-0.bin" not in libraries:
            report.problems.append(Problem(
                "skse", "Address Library", "", f"{_words(by_address)} need{'s' if len(by_address) == 1 else ''} the "
                f"Address Library for {version_text(game)}", url=ADDRESS_LIBRARY_PAGE))

    order = list(KINDS)
    report.problems.sort(key=lambda p: order.index(p.kind))     # (stays by name within a kind)
    return report
