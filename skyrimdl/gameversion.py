"""Which Skyrim the files are for, so files for other versions can be weeded out.

Nexus doesn't record which game version a file is for, but authors say so in the
file's name (and sometimes its description): "for 1.5.97", "AE 1.6.1170",
"1.6.1130+", "pre-AE", "VR", "GOG version"... This module reads those hints and
compares them with your game.

Versions are compared by *runtime family*, because that's what decides whether
an SKSE plugin loads: a file built for 1.6.1130 works on 1.6.1170, one for
1.6.640 doesn't.

    SE        1.5.x            (Special Edition before the AE update)
    AE-early  1.6.317-1.6.353  (first AE releases)
    AE-640    1.6.629-1.6.659  (Nov 2022 - Dec 2023, incl. GOG 1.6.659)
    AE-1130   1.6.1130 and up  (Creations update and later)
    1.7       1.7.99 and up    (a new Address Library: what is built for it stays off on 1.6)
    VR        1.4.x            (Skyrim VR)
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

Version = tuple[int, int, int]

PRESETS: list[tuple[str, str]] = [
    ("Any version (don't filter)", ""),
    ("1.7.104 - latest", "1.7.104"),
    ("1.6.1170 - Anniversary Edition (Creations update)", "1.6.1170"),
    ("1.6.640 - Anniversary Edition, 2022-2023", "1.6.640"),
    ("1.5.97 - Special Edition, before AE", "1.5.97"),
    ("1.4.15 - Skyrim VR", "1.4.15"),
]
STORES = ("Steam", "GOG", "Game Pass")

FAMILY_LABEL = {
    "SE": "SE 1.5.97", "AE-early": "early AE (1.6.353 and before)", "AE-640": "AE 1.6.640",
    "AE-1130": "AE 1.6.1130+", "1.7": "1.7.99+", "VR": "Skyrim VR",
}


def parse_version(text: str | None) -> Version | None:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def version_text(v: Version | None) -> str:
    return ".".join(map(str, v)) if v else ""


def family(v: Version) -> str:
    if v[:2] == (1, 4):
        return "VR"
    if v[:2] == (1, 5):
        return "SE"
    if v[:2] == (1, 6):
        if v[2] < 354:
            return "AE-early"
        if v[2] < 1130:
            return "AE-640"
        return "AE-1130"
    return f"{v[0]}.{v[1]}"


def preset_label(version: str) -> str:
    for label, value in PRESETS:
        if value == version:
            return label
    return version


@dataclass
class GameTarget:
    """Your game: its version (None = don't filter) and where it's from."""

    version: Version | None = None
    store: str = "Steam"
    texture: str = ""    # texture size you want ("2K"); blank = no preference
    # Auto-pick settings (used when ``smart``): see selection._auto_pick
    smart: bool = False
    skip_extras: bool = True        # translations, readmes, sources, old/beta files stay unticked
    only_real_choices: bool = True  # one main file + optional extras: no need to ask
    prefer: tuple = ()              # words to go for ("ESL", "Desaturated")
    avoid: tuple = ()               # words to stay away from ("Loose", "Beta")
    # My setup (a setup.Setup): when set, files are picked from its answers instead of the
    # five settings above. None in the Manual method.
    setup: object = None

    @classmethod
    def from_settings(cls, version: str, store: str, texture: str = "") -> "GameTarget":
        return cls(parse_version(version), store if store in STORES else "Steam", texture or "")

    @property
    def active(self) -> bool:
        return self.version is not None

    @property
    def family(self) -> str | None:
        return family(self.version) if self.version else None

    def describe(self) -> str:
        if not self.version:
            return "any version"
        return f"{version_text(self.version)} ({FAMILY_LABEL.get(self.family, self.family)}, {self.store})"


#: Builds Skyrim actually had. A "1.5.12" or "1.6.200" in a file name is the mod's own version.
SE_BUILDS = {3, 16, 23, 39, 50, 53, 62, 73, 80, 97}
#: The early ones nobody names files for on their own: "Mod v1.5.16" is the mod's version,
#: "for Skyrim 1.5.39" and "1.5.39 - 1.5.97" are the game's.
_OWN_TOO = SE_BUILDS - {73, 80, 97}
#: Builds as they are written short: "AE 1170", "1.6.640/1170".
AE_BUILDS = {317, 318, 320, 323, 342, 353, 629, 640, 659, 678, 1130, 1170, 1179}


def is_game_build(v) -> bool:
    _, minor, build = v[:3]
    if minor == 5:
        return build in SE_BUILDS
    if minor == 6:
        return build >= 317     # the first Anniversary Edition build
    if minor == 7:
        return build >= 99      # 1.7.99 came after 1.6.1170
    if minor == 4:
        return build == 15      # Skyrim VR
    return False


# -- reading a file's name -------------------------------------------------

_SEP = r"[._]"
# Game builds have 2-4 digit build numbers (1.5.97, 1.6.640, 1.6.1170, VR 1.4.15),
# which keeps a mod's own "v1.6.2" from being read as a game version.
_FULL_VERSION = re.compile(
    r"(?<!\d)(?<!\d\.)1" + _SEP + r"(?:(5)" + _SEP + r"(\d{2})|(6)" + _SEP + r"(\d{3,4})|(4)" + _SEP + r"(\d{2})|(7)" + _SEP + r"(\d{2,3}))"
    r"(?:" + _SEP + r"\d+)?(?![\d])")
_AE_BUILD = re.compile(r"\b(?:AE|anniversary(?: edition)?)\W{0,3}(\d{3,4})\b", re.I)
_AND_BUILD = re.compile(r"\s*(?:[/,&|\-–]|and|or|to)\s*(?:AE\s*)?(\d{3,4})(?![\d]|[._]\d)", re.I)   # "1.6.640/1170"
_LATER = re.compile(
    r"^\s*(?:\+|(?:and|or|&)\s*(?:up(?:wards?)?|onwards?|later|newer|above|higher|beyond)\b|\(?and newer|"
    r"(?:onwards?|upwards?)\b|(?:-|–|->|to|through|until)\s*(?:the\s+)?(?:latest|newest|current)\b)", re.I)
_EARLIER = re.compile(r"^\s*(?:and|or|&)\s*(?:below|before|earlier|older|lower|prior)\b", re.I)
_GAME = r"\W*(?:(?:skyrim|S?SE|AE|version|v)\W*)*$"          # what may stand between such a word and the number
_FROM = re.compile(r"(?:\b(?P<past>newer than|later than|after|above)|\b(?:from|since|starting (?:with|from))|(?P<more>>)|>=|≥)"
                   + _GAME, re.I)
_UNTIL = re.compile(r"(?:\b(?P<under>before|below|under|older than|earlier than|lower than|prior to)|"
                    r"\b(?:up to|until|till)|(?P<less><)|<=|≤)" + _GAME, re.I)
_RANGE = re.compile(r"^\s*(?:-|–|~|->|→|\.{2,3}|to|through)\s*$", re.I)
_NEUTRAL = re.compile(
    r"\b(?:all (?:game )?versions|any (?:game )?version|version[- ]independent|"
    r"S?SE\s*(?:/|&|and|\+|-|,|\||\s)\s*AE|AE\s*(?:/|&|and|\+|-|,|\||\s)\s*S?SE)\b", re.I)
_ANY_VERSION = re.compile(r"\b(?:all (?:game )?versions|any (?:game )?version|version[- ]independent)\b", re.I)
NEWER = "(newer than yours)"
#: "for Skyrim 1.5.39", "runtime 1.5.50": the game's version, whatever its number.
_OF_THE_GAME = re.compile(r"\b(?:for|on|with|requires?|skyrim|runtime|game)\W*(?:(?:skyrim|S?SE|special edition|version|game|v)\W*)*$", re.I)
_AND_AE = re.compile(r"1[._]5[._]\d+(?:[._]\d+)?[\s/&+,()\-–]*(?:(?:and|or|S?SE)[\s/&+,()\-–]*)*(?:skyrim\s+)?"
                     r"(?:AE|anniversary)\b(?!\s+(?:users?|players?))|"
                     r"\bAE\s*(?:and|or|/|&)\s*(?:skyrim\s+)?(?:S?SE\s*)?\(?v?1[._]5[._]\d", re.I)
_SE_ONLY = re.compile(r"\b(?:pre[- ]?AE|non[- ]?AE|SE[- ]only|before AE|old(?:er)? SE)\b", re.I)
_AE = re.compile(r"\b(?:post[- ]?AE|AE|anniversary(?: edition)?)\b", re.I)
_VR = re.compile(r"\bVR\b")
_JOINS = r"(?:[/&+,|]|\band\b|\bor\b|\bincl(?:uding|\.)?)"
#: VR or a store as one more the file is also for: "SE/AE/VR", "SE, AE and GOG".
_VR_TOO = re.compile(_JOINS + r"\s*(?:skyrim\s*)?VR\b|\bVR\s*" + _JOINS + r"|\bAE[\s-]+VR\b(?!\s*(?:version|only|edition|port))")
_STORE_TOO = re.compile(_JOINS + r"\s*(?:GOG|game ?pass)\b|\b(?:GOG|game ?pass)\s*" + _JOINS, re.I)
_SE_AND_VR = re.compile(r"\bS?SE\s*(?:[/&+,|]|and)\s*VR\b|\bVR\s*(?:[/&+,|]|and)\s*S?SE\b")
#: "1.6.x", "1.6.11xx"; and a bare "1.6" next to another version or after the game's name.
_ANY_BUILD = re.compile(r"(?<![\d.])1[._]([567])[._](\d{0,2})x+\b", re.I)
_AND_16 = re.compile(r"(?:[/&+,\-–]|\b(?:and|or|to|AE|skyrim))\s*\(?v?1[._]6(?![._]?\d)(?![._]x)", re.I)
_BY_START = {"": {"AE-early", "AE-640", "AE-1130"}, "3": {"AE-early"}, "6": {"AE-640"}, "11": {"AE-1130"}}
_STORES = {
    "GOG": re.compile(r"\bGOG\b", re.I),
    # ("Xbox" alone is about controller buttons.)
    "Game Pass": re.compile(r"\bgame ?pass\b|\bMS ?store\b|\bmicrosoft store\b|\bxbox (?:app|store)\b", re.I),
    "Steam": re.compile(r"\bsteam\b", re.I),
}


@dataclass
class Hints:
    exact: list[Version] = field(default_factory=list)
    ranges: list[tuple[Version, Version]] = field(default_factory=list)
    families: set[str] = field(default_factory=set)
    stores: set[str] = field(default_factory=set)
    vr: bool = False
    neutral: bool = False
    vr_too: bool = False        # VR is named as one of several
    store_too: bool = False     # so is the store
    se_and_vr: bool = False     # "SE/VR": says nothing about AE
    unsure: bool = False        # "AE ... 1.5.97": for which of the two?

    @property
    def empty(self) -> bool:
        return not (self.exact or self.ranges or self.families or self.stores or self.vr or self.neutral)

    def describe(self) -> str:
        bits = []
        if self.vr:
            bits.append("Skyrim VR")
        fams = {family(v) for v in self.exact} | self.families
        for lo, hi in self.ranges:
            if hi[2] >= 9999:
                bits.append(f"{version_text(lo)}+")
            elif lo == (1, 0, 0):
                bits.append(f"{version_text(hi)} and earlier")
            else:
                bits.append(f"{version_text(lo)}-{version_text(hi)}")
        bits += [FAMILY_LABEL.get(f, f) for f in sorted(fams) if f != "VR"]
        if self.stores:
            bits.append("/".join(sorted(self.stores)))
        return ", ".join(dict.fromkeys(bits)) or "another version"


#: Without one of these a text says nothing about the game's version (most don't: a quick way out).
_ABOUT_GAME = re.compile(r"1[._][4-7]|(?<![a-z])(?:AE|S?SE|anniversary|special|VR|GOG|game ?pass|MS ?store|microsoft|xbox|"
                         r"steam|version)", re.I)


def read_hints(text: str, *, from_description: bool = False) -> Hints:
    h = Hints()
    if not text or not _ABOUT_GAME.search(text):
        return h
    if _NEUTRAL.search(text):
        h.neutral = True
    found = []
    for m in _FULL_VERSION.finditer(text):
        minor, build = next((m.group(i), m.group(i + 1)) for i in (1, 3, 5, 7) if m.group(i))
        v = (1, int(minor), int(build))
        if not is_game_build(v):
            continue  # "Mod v1.5.12" is the mod's own version, not a game version
        found.append((m.start(), m.end(), v))
    for m in _AE_BUILD.finditer(text):
        if int(m.group(1)) in AE_BUILDS and not any(a <= m.start(1) < b for a, b, _ in found):
            found.append((m.start(1), m.end(1), (1, 6, int(m.group(1)))))
    if any(v[:2] == (1, 5) and v[2] in _OWN_TOO for _, _, v in found):
        sure = any(v[:2] != (1, 5) or v[2] not in _OWN_TOO for _, _, v in found)
        found = [(a, b, v) for a, b, v in found if sure or v[:2] != (1, 5) or v[2] not in _OWN_TOO
                 or _OF_THE_GAME.search(text[max(0, a - 30):a])]
    for start, end, v in list(found):       # "1.6.640/1170", "AE (640, 1130, 1170)"
        while v[:2] == (1, 6) and (m := _AND_BUILD.match(text, end)) and int(m.group(1)) in AE_BUILDS:
            if not any(a <= m.start(1) < b for a, b, _ in found):
                found.append((m.start(1), m.end(1), (1, 6, int(m.group(1)))))
            end = m.end(1)
    found.sort()
    used_as_range_end = set()
    for i, (start, end, v) in enumerate(found):
        if i in used_as_range_end:
            continue
        after = text[end:end + 16]
        before = text[max(0, start - 30):start].lower()
        if i + 1 < len(found) and _RANGE.match(text[end:found[i + 1][0]]):
            h.ranges.append((v, found[i + 1][2]))
            used_as_range_end.add(i + 1)
        elif _LATER.match(after) or re.search(r"post[- ]?$", before):
            h.ranges.append((v, _open_end(v)))
        elif _EARLIER.match(after):
            h.ranges.append(((1, 0, 0), v))
        elif until := _UNTIL.search(before):
            h.ranges.append(((1, 0, 0), (v[0], v[1], v[2] - 1) if until["under"] or until["less"] else v))
        # (A description's "updated from 1.5.97" is history, not what it is for.)
        elif not from_description and (since := _FROM.search(before)):
            h.ranges.append(((v[0], v[1], v[2] + 1) if since["past"] or since["more"] else v, _open_end(v)))
        elif re.search(r"pre[- ]?$", before):
            h.ranges.append(((1, 0, 0), (v[0], v[1], max(v[2] - 1, 0))))
        else:
            h.exact.append(v)
    if not from_description:
        if _VR.search(text):
            h.vr = True
            h.vr_too, h.se_and_vr = bool(_VR_TOO.search(text)), bool(_SE_AND_VR.search(text))
        for store, rx in _STORES.items():
            if rx.search(text):
                h.stores.add(store)
        h.store_too = bool(_ANY_VERSION.search(text) or _STORE_TOO.search(text))
    for m in _ANY_BUILD.finditer(text):
        h.families |= {"5": {"SE"}, "6": _BY_START.get(m.group(2), set()), "7": {"1.7"}}[m.group(1)]
    if h.exact and all(v[1] != 6 for v in h.exact) and not any(hi[1] >= 6 for _, hi in h.ranges):
        # "SE 1.5.97 and AE", "1.5.97 - 1.6": the other half has no number of its own.
        if _AND_16.search(text):
            h.families |= _BY_START[""]
        elif all(v[1] == 5 for v in h.exact) and not _SE_ONLY.search(text):
            joined = _AND_AE.search(text)
            if joined or (not from_description and _AE.search(text)):
                h.families |= _BY_START[""] | {"1.7"}
                h.unsure = not joined
    if not (h.exact or h.ranges or h.families):
        if _SE_ONLY.search(text):
            h.families.add("SE")
        elif _AE.search(text) and not from_description:
            h.families.update({"AE-early", "AE-640", "AE-1130", "1.7"})
    return h


def _open_end(v: Version) -> Version:
    """Where "1.6.640+" ends: with 1.6. "1.5.97+" goes on through 1.6, which came next."""
    return (1, 6 if v[1] == 5 else v[1], 99999)


@dataclass
class Fit:
    status: str      # "ok" (for your game), "other" (for another version), "unknown"
    note: str = ""
    unsure: bool = False    # shown, but its name can be read either way

    @property
    def hidden(self) -> bool:
        return self.status == "other"


def fit(name: str, file_name: str, description: str, target: GameTarget | None) -> Fit:
    """Is this file for the target game?"""
    if not target or not target.active:
        return Fit("unknown")
    return _fit(name, file_name, description, target.version, target.store)


@lru_cache(maxsize=100_000)         # the same files are asked about again and again
def _fit(name: str, file_name: str, description: str, version: Version, store: str) -> Fit:
    target = GameTarget(version, store)
    if description and not _ABOUT_GAME.search(description[:600]):
        description = ""
    # Nexus file names swap spaces/dots for underscores and add -modid-version.
    base = re.sub(r"-\d+-[\d-]+[a-z]*\.\w+$", "", file_name or "", flags=re.I)
    h = read_hints(f"{name} {base}")
    # "AE SE" in a name is about SE and AE, not about every build since: a description that
    # says it is built for a newer one than yours still counts.
    pair = h.neutral and not _ANY_VERSION.search(f"{name} {base}")
    if description and not (h.exact or h.ranges) and (pair or not h.neutral):
        said = _plainly_said(description[:600], target)
        if pair and said is not None and NEWER not in said.note:
            said = None
        if said is not None and not (said.status == "ok" and _compare(h, target).status == "other"):
            return said
    from_description = False
    if h.empty and description:
        h = read_hints(description[:300], from_description=True)
        from_description = True
    if h.empty:
        return Fit("unknown")
    result = _compare(h, target)
    if result.status == "other" and not from_description and (h.exact or h.ranges) and _covers(description[:600], target):
        return Fit("ok", "for your version too")
    if from_description and result.status == "other":
        # A description saying "works on 1.6.1170" isn't proof it won't work on yours -
        # but one saying it's *for* / *requires* a newer version than yours is.
        newer = [x for x in specific_versions(description[:600]) if x > target.version]
        if newer and target.family not in h.families and not _OLDER_TOO.search(description[:600]) \
                and not any(family(x) == target.family and x <= target.version
                            for x in specific_versions(description[:600])):
            return Fit("other", f"description says it's for {version_text(max(newer))} (newer than yours)")
        return Fit("unknown", f"description mentions {h.describe()}")
    return result


#: "This is for ALL game versions up to 1.7.104.0" (Address Library 1.7.104).
_EVERY = re.compile(r"\b(?:for|on|with|supports?|supporting)\s+(?:all|every|any)\s+(?:(?:game|skyrim|runtime)\s+){0,2}"
                    r"versions?\b(?!\s+of\s+th(?!e\s+(?:game|skyrim)))", re.I)
#: "with support for Skyrim 1.6.1170 and 1.7.99": the versions it goes on to list.
_SUPPORTS = re.compile(
    r"\b(?:support(?:s|ed|ing)?(?:\s+for)?|compatible\s+with|works?\s+(?:on|with|for))\s+"
    r"((?:skyrim|special edition|anniversary edition|S?SE|AE|runtimes?|game|versions?|both|and|or|[\s,/&v:]|"
    r"1[._][4567][._](?:\d{2,4}(?:[._]\d+)?(?!\d)|x+\b))+)", re.I)
#: "for all versions..." from / before / up to one.
_BOUND = re.compile(
    r"^\W*(?:(from|since|starting (?:with|from)|(?P<past>after|above|newer than|later than))|(before|below|prior to|older than|earlier than|under)|"
    r"(?P<upto>up to|until|till?|through|to))\s+(?:and including\s+)?(?:skyrim\s+)?(?:(?:SE|AE)\s+)?v?1[._](?P<minor>\d)(?:[._](?P<build>\d{1,4}))?", re.I)
#: What is for all versions, or supports yours, is something else: what it needs, or another file.
_ANOTHER = re.compile(r"(?:\baddress library|\bskse(?:64)?|\b(?:the|other|another)\s+(?:\w+\s+){0,2}(?:file|one|build|edition|version))\W+"
                      r"(?:also\s+)?$", re.I)
_DENIED = re.compile(r"(?:\b(?:no|not|without|dropped|drops|removed|longer)|n't)\W+(?:\w+\W+)?$", re.I)


def _covers(text: str, target: GameTarget) -> bool:
    """A description that says outright your version is fine too, whatever version the name has."""
    allowed = lambda m: not (_DENIED.search(text[max(0, m.start() - 24):m.start()])  # noqa: E731
                             or _ANOTHER.search(text[max(0, m.start() - 60):m.start()]))
    for m in _EVERY.finditer(text or ""):
        if not allowed(m):
            continue
        bound = _BOUND.search(text[m.end():m.end() + 60])
        if bound is None:
            return True
        edge = (1, int(bound["minor"])) + ((int(bound["build"]),) if bound["build"] else ())
        mine = tuple(target.version)[:len(edge)]
        if mine > edge or (mine == edge and not bound["past"]) if bound.group(1) else \
                mine < edge or (mine == edge and bool(bound["upto"])):
            return True
    said = [read_hints(m.group(1), from_description=True) for m in _SUPPORTS.finditer(text or "") if allowed(m)]
    return any(target.family in h.families or any(family(v) == target.family and v <= target.version for v in h.exact)
               for h in said)


#: "Not works for anniversary edition", "doesn't work with AE".
_NOT_ON = re.compile(
    r"(?:\bnot|n't)\s+(?:work(?:s|ing)?\s+|compatible\s+|supported\s+|usable\s+)?(?:for|with|on)\s+(?:the\s+)?(?:skyrim\s+)?"
    r"(?:(AE\b|anniversary(?:\s+edition)?)|(SE\b|special edition))"
    # ...but what comes with the Anniversary Edition is not the game's version.
    r"(?!\s+edition|['\u2019]s\b|\W{0,3}(?:content|creations?|CC\b|upgrade|dlc|add-?ons?|bundle|survival|fishing|saints|"
    r"camping|farming|armou?rs?|weapons?|items?|mods?|patch|quests?|(?:users?|players?|owners?)\s+without))", re.I)
#: "Requires BEES for Skyrim SE 1.5.97": what that game needs, not what this file is for.
_NEEDED_THERE = re.compile(r"\b(?:requires?|needs?|install|use|get)\s+(?!.*\b(?:skse|address library))[\w &()'-]{2,40}\s*$", re.I)
#: "Compatible only with SkyrimSE.exe 1.6.640".
_ONLY_WITH = re.compile(
    r"\bonly\s+(?:compatible\s+|works?\s+)?(?:with|for|on)\s+(?:skyrim\w*(?:\.exe)?\s+)?(?:(?:SE|AE|SSE)\s+)?"
    r"v?1[._]([4567])[._](\d{2,4})(?![\d.]*\s*(?:\+|-|~|and|or|to|/|,))", re.I)
#: What an SKSE plugin says it is built for: "SKSE 2.2.6 / SSE (SAE) 1.6.1170", "Supported game
#: version: v1.6.640", "Support for Runtime 1.5.97". Not "added support for...", "tested on...".
_BUILT_FOR = re.compile(
    r"(?:^\s*(?:support(?:ed|s)?\s+(?:for\s+)?)?|[\n/:(]\s*|(?<!support )\bfor\s+|\bsupported\s+|\brequires?\s+|"
    r"(?<!also )\bcompatible\s+with\s+(?=SkyrimSE\.exe))(?:SkyrimSE\.exe|SSE|SAE|runtime|(?:game|skyrim) version|skyrim\s+(?:SSE|SE|AE))\s*:?\s*(?:\((?:SAE|SSE|SE|AE)\)\s*)?"
    r"v?1[._]([4567])[._](\d{2,4})(?:[._]\d+)?(?!\d)(.{0,14})", re.I | re.S)
#: "Version 4.8 for SKSE 2.3.1, Skyrim 1.7.104, & Address Library AE" (PapyrusUtil).
_SKSE_AND_GAME = re.compile(
    r"\bSKSE(?:64)?\s+v?[\d.]+\+?(?:\s*(?:/|or)\s*v?[\d.]+\+?){0,3}\s*(?:,|&|and)\s*(?:Skyrim|SSE)\s+(?:(?:SE/AE|SE|AE)\s+)?"
    r"(?:runtime\s+)?v?1[._]([4567])[._](\d{2,4})(?:[._]\d+)?(?!\d)(.{0,14})", re.I | re.S)
_SKSE_TALK = re.compile(r"\bskse|\bruntime\b|\bgame version\b|\.exe\b|\.dll\b", re.I)


def _plainly_said(text: str, target: GameTarget) -> Fit | None:
    """What a description states outright about the game version, or None when it only mentions
    some. Whole groups only (1.5, 1.6, 1.7): within 1.6 a build often works on the next one."""
    minor = target.version[1]
    if minor < 5:
        return None
    for m in _NOT_ON.finditer(text):
        if (m.group(1) and minor >= 6) or (m.group(2) and minor == 5):
            return Fit("other", "description says it doesn't work on your version")
    only = [(1, int(m.group(1)), int(m.group(2))) for m in _ONLY_WITH.finditer(text)]
    only = [v for v in only if is_game_build(v)]
    if only:
        fits = any(family(v) == target.family and v <= target.version for v in only)
        return Fit("ok", "for your version") if fits else \
            Fit("other", "only for " + ", ".join(version_text(v) for v in only))
    if not _SKSE_TALK.search(text) or _OLDER_TOO.search(text) or _NEUTRAL.search(text):
        return None
    built = []
    for m in [*_BUILT_FOR.finditer(text), *_SKSE_AND_GAME.finditer(text)]:
        if re.match(r"for\b", m.group(0), re.I) and _NEEDED_THERE.search(text[max(0, m.start() - 50):m.start()]):
            continue
        v = (1, int(m.group(1)), int(m.group(2)))
        if is_game_build(v):
            # "1.5.97 and later", or a word to some: "FOR Skyrim SE 1.5.97 USERS: it should work"
            if _LATER.match(m.group(3)) or re.match(r"\s*(?:users?|players?)\b", m.group(3), re.I):
                return None
            built.append(v)
    if not built:
        return None
    if re.search(r"\bGOG\b", text) and target.store != "GOG":
        return None
    mentioned = read_hints(text, from_description=True)
    every = mentioned.exact + [v for pair in mentioned.ranges for v in pair]
    if any(family(v) == target.family and v <= target.version for v in built):
        return Fit("ok", "for your version")
    if target.family not in mentioned.families and all(v[1] != minor for v in every):
        newest = max(built)
        return Fit("other", f"built for {version_text(newest)}" + (f" {NEWER}" if newest > target.version else ""))
    return None


_SPECIFIC = re.compile(
    r"\b(?<!support )(?<!updated )(?:for|requires?|required|needs?|only(?: for| on)?|built for|made for|compiled for|"
    r"supports? only|minimum(?: version)?(?: is)?|at least)\s*:?\s+(?:skyrim\s+)?(?:(?:SE|AE|SSE)\s+)?"
    r"(?:v(?:ersion)?\.?\s*)?1[._]([4567])[._](\d{2,4})", re.I)


#: A description that goes on to say the versions before it work as well.
_OLDER_TOO = re.compile(
    r"\b(?:previous|older|earlier|prior|other|all)\s+(?:game |skyrim |runtime )?versions?\b[^.\n]{0,40}"
    r"\b(?:compatible|supported|works?|working|fine|ok)\b", re.I)


def specific_versions(text: str) -> list[Version]:
    """Versions a text says something is *for*: "for 1.6.1170", "requires AE 1.6.1130"."""
    return [(1, int(m.group(1)), int(m.group(2))) for m in _SPECIFIC.finditer(text or "")]


def _compare(h: Hints, target: GameTarget) -> Fit:
    fam, v = target.family, target.version
    same_family = [e for e in h.exact if family(e) == fam]
    matches = (any(e <= v for e in same_family)
               or any(lo <= v <= hi for lo, hi in h.ranges)
               or fam in h.families)
    every = h.neutral and not (h.exact or h.ranges)
    if h.stores and target.store not in h.stores and not (h.store_too and (matches or every)):
        return Fit("other", f"for {'/'.join(sorted(h.stores))}")
    numbered = matches and fam not in h.families            # "1.5.97 1.6.1170 VR": VR is one more
    if h.vr and fam != "VR" and not (numbered or h.vr_too and (matches or every)):
        if h.se_and_vr and not (h.exact or h.ranges or h.families):
            return Fit("ok", "for your version") if fam == "SE" else \
                Fit("unknown", "says SE and VR, not whether AE works", unsure=True)
        return Fit("other", f"for {h.describe()}")
    if fam == "VR" and not h.vr and (h.exact or h.ranges or h.families):
        return Fit("other", f"for {h.describe()}")
    if every:
        return Fit("ok", "all versions")
    if matches:
        return Fit("ok", "for your version", unsure=h.unsure and fam in h.families)
    newer = [e for e in same_family if e > v]
    if newer:
        # Same group but made for a later build than yours, e.g. "for 1.6.1179" on 1.6.1130.
        return Fit("other", f"for {version_text(max(newer))} (newer than yours)")
    if h.exact or h.ranges or h.families:
        return Fit("other", f"for {h.describe()}")
    return Fit("ok", "for your version")  # only a matching store name


# -- finding your game and its version ---------------------------------------

@dataclass
class GameInstall:
    folder: Path
    exe: Path
    version: Version | None
    store: str
    found_by: str

    def describe(self) -> str:
        v = version_text(self.version) or "unknown version"
        return f"Skyrim {v} ({self.store}) - {self.folder}"


def exe_version(path: Path) -> Version | None:
    """File version of a Windows .exe (e.g. SkyrimSE.exe -> (1, 6, 1170))."""
    if sys.platform != "win32" or not path.is_file():
        return None
    try:
        import ctypes
        from ctypes import wintypes

        ver = ctypes.windll.version
        size = ver.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(str(path), 0, size, buf):
            return None
        ptr = ctypes.c_void_p()
        length = wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None

        class FixedFileInfo(ctypes.Structure):
            _fields_ = [(n, wintypes.DWORD) for n in (
                "signature", "struc_version", "file_ms", "file_ls", "product_ms", "product_ls",
                "flags_mask", "flags", "os", "type", "subtype", "date_ms", "date_ls")]

        info = ctypes.cast(ptr, ctypes.POINTER(FixedFileInfo)).contents
        return (info.file_ms >> 16, info.file_ms & 0xFFFF, info.file_ls >> 16)
    except Exception:
        return None


def store_of(folder: Path) -> str:
    try:
        names = {p.name.lower() for p in folder.iterdir()}
    except OSError:
        names = set()
    text = str(folder).lower()
    if any(n.startswith("goggame-") for n in names) or "galaxy64.dll" in names:
        return "GOG"
    if ("xboxgames" in text or "windowsapps" in text or "appxmanifest.xml" in names
            or "microsoftgame.config" in names):
        return "Game Pass"
    return "Steam"


def _install(folder: Path, found_by: str, read_version=exe_version) -> GameInstall | None:
    for exe_name in ("SkyrimSE.exe", "SkyrimVR.exe"):
        exe = folder / exe_name
        if exe.is_file():
            version = read_version(exe)
            if version is None and exe_name == "SkyrimVR.exe":
                version = (1, 4, 15)
            return GameInstall(folder, exe, version, store_of(folder), found_by)
    return None


def _steam_libraries() -> list[Path]:
    roots: list[Path] = []
    if sys.platform == "win32":
        import winreg
        for root, sub, name in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(root, sub) as key:
                    roots.append(Path(str(winreg.QueryValueEx(key, name)[0])))
            except OSError:
                pass
    libraries = []
    for steam in roots:
        vdf = steam / "steamapps" / "libraryfolders.vdf"
        libraries.append(steam)
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libraries.append(Path(m.group(1).replace("\\\\", "\\")))
    return libraries


def _gog_folders() -> list[Path]:
    if sys.platform != "win32":
        return []
    import winreg
    out = []
    for sub in (r"SOFTWARE\WOW6432Node\GOG.com\Games", r"SOFTWARE\GOG.com\Games"):
        try:
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub)
        except OSError:
            continue
        with key:
            i = 0
            while True:
                try:
                    name = winreg.EnumKey(key, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(key, name) as game:
                        title = str(winreg.QueryValueEx(game, "gameName")[0])
                        if "skyrim" in title.lower():
                            out.append(Path(str(winreg.QueryValueEx(game, "path")[0])))
                except OSError:
                    continue
    return out


def find_games(mo2_game_path: str | Path | None = None, *, read_version=exe_version,
               extra_folders: list[Path] | None = None) -> list[GameInstall]:
    """Skyrim SE/AE (and VR) installs on this PC; the MO2 instance's game first."""
    found: list[GameInstall] = []
    seen: set[str] = set()

    def add(folder: Path, how: str) -> None:
        key = os.path.normcase(str(folder))
        if key in seen:
            return
        inst = _install(folder, how, read_version)
        if inst:
            seen.add(key)
            found.append(inst)

    if mo2_game_path:
        add(Path(mo2_game_path), "MO2 instance")
    for folder in extra_folders or []:
        add(folder, "folder")
    for lib in _steam_libraries():
        for game in ("Skyrim Special Edition", "SkyrimVR"):
            add(lib / "steamapps" / "common" / game, "Steam")
    for folder in _gog_folders():
        add(folder, "GOG")
    from .finder import fixed_drives
    for drive in fixed_drives():
        xbox = Path(drive) / "XboxGames"
        if xbox.is_dir():
            for game in xbox.glob("*Skyrim*"):
                add(game / "Content", "Game Pass")
    return found


def mo2_game_path(instance_dir: str | Path | None) -> str | None:
    """The game folder an MO2 instance manages ([General] gamePath)."""
    if not instance_dir:
        return None
    from .managers.mo2 import read_instance_ini
    ini = Path(instance_dir) / "ModOrganizer.ini"
    if not ini.is_file():
        return None
    try:
        return read_instance_ini(ini).get("General/gamePath")
    except Exception:
        return None
