"""A mod's installer (FOMOD): reading it, and choosing its options without the window.

``parse`` reads ``fomod/ModuleConfig.xml`` the way Mod Organizer 2's own installer does,
``choose`` ticks the options - what goes with the mods in the player's list (installed yet
or not), what fits My setup, otherwise what the author would have ticked - and ``lay_out``
says where each file of the archive ends up. Anything it can't be sure to do the way MO2
would raises ``Unsure``: MO2's window then appears as it always did.

Imports only ``setup``, ``gameversion`` and ``decide``: the MO2 add-on carries a copy of the four.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .decide import Opt, decide_each, decide_one
from .gameversion import GameTarget, _compare, parse_version, read_hints, version_text
from .setup import Setup


class Unsure(Exception):
    """Not one to decide here: MO2's own installer window does it."""


@dataclass
class FileItem:
    source: str
    destination: str
    priority: int
    is_folder: bool
    seq: int                 # its place in the file, which orders items of one priority


@dataclass
class Option:
    name: str
    files: list = field(default_factory=list)
    flags: list = field(default_factory=list)       # (name, value) set when it is ticked
    kind: str = "Optional"
    patterns: list = field(default_factory=list)    # (condition, kind): the first that holds
    about: str = ""
    image: str = ""          # its path, from the folder that holds "fomod"


@dataclass
class Group:
    name: str
    kind: str
    options: list


@dataclass
class Step:
    name: str
    visible: tuple | None
    groups: list


@dataclass
class Installer:
    name: str = ""
    needs: tuple | None = None
    required: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    conditional: list = field(default_factory=list)   # (condition, [FileItem])


GROUP_KINDS = ("SelectAtLeastOne", "SelectAtMostOne", "SelectExactlyOne", "SelectAny", "SelectAll")
OPTION_KINDS = ("Required", "Optional", "Recommended", "NotUsable", "CouldBeUsable")
ORDERS = ("Ascending", "Descending", "Explicit")


# -- reading -------------------------------------------------------------------------------

def _tag(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _root(data: bytes):
    try:
        return ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError):
        pass
    # A header that names the wrong encoding: MO2 tries these in turn too.
    for encoding in ("utf-16", "utf-8-sig", "latin-1"):
        try:
            text = bytes(data).decode(encoding)
        except (UnicodeError, ValueError):
            continue
        text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text.lstrip("\ufeff"), count=1)
        try:
            return ET.fromstring(text)
        except (ET.ParseError, ValueError):
            continue
    raise Unsure("its installer file can't be read")


def _order(el) -> str:
    order = el.get("order", "Ascending")
    if order not in ORDERS:
        raise Unsure(f"its installer has an order MO2 doesn't know ({order})")
    return order


def _sorted(items: list, order: str) -> list:
    if order == "Explicit":
        return items
    return sorted(items, key=lambda item: item.name, reverse=order == "Descending")


def _number(text: str) -> int:
    try:
        return int((text or "").strip())
    except ValueError:
        return 0


def _condition(el) -> tuple:
    """<dependencies>, <visible>, <moduleDependencies>: ("all" | "any", [conditions])."""
    out = []
    for child in el:
        tag = _tag(child)
        if tag == "fileDependency":
            out.append(("file", child.get("file", ""), child.get("state", "")))
        elif tag == "flagDependency":
            out.append(("flag", child.get("flag", ""), child.get("value", "")))
        elif tag == "gameDependency":
            out.append(("game", child.get("version", "")))
        elif tag == "fommDependency":
            out.append(("fomm", child.get("version", "")))
        elif tag == "foseDependency":
            out.append(("fose", child.get("version", "")))
        elif tag == "dependencies":
            out.append(_condition(child))
    return ("any" if el.get("operator") == "Or" else "all", out)


def _wants_a_file(condition) -> bool:
    """Whether it asks for a file to be there ("must be missing" is no sign of a mod)."""
    if condition[0] in ("all", "any"):
        return any(_wants_a_file(c) for c in condition[1])
    return condition[0] == "file" and condition[2] != "Missing"


def _leaves(condition) -> list:
    if condition[0] in ("all", "any"):
        return [leaf for part in condition[1] for leaf in _leaves(part)]
    return [condition]


def _one_mod_s(option) -> bool:
    """Whether the option goes with one file being there, and nothing else: then the mod
    it is named after is the one that brings the file."""
    asks = [_leaves(condition) for condition, kind in option.patterns
            if kind in ("Required", "Recommended") and _wants_a_file(condition)]
    return bool(asks) and all(len(leaves) == 1 and leaves[0][0] == "file" for leaves in asks)


class _Reader:
    def __init__(self):
        self.seq = 0

    def files(self, el) -> list:
        out = []
        for child in el:
            tag = _tag(child)
            if tag not in ("folder", "file") or not child.get("source"):
                continue                      # an entry with no source does nothing
            self.seq += 1
            source = child.get("source")
            out.append(FileItem(source, child.get("destination", source), _number(child.get("priority", "0")),
                                tag == "folder", self.seq))
        return out

    def option(self, el) -> Option:
        option = Option(el.get("name", ""))
        for child in el:
            tag = _tag(child)
            if tag == "description":
                option.about = (child.text or "").strip()
            elif tag == "image":
                option.image = (child.get("path") or "").strip()
            elif tag == "files":
                option.files = sorted(self.files(child), key=lambda f: (f.priority, f.seq))
            elif tag == "conditionFlags":
                option.flags = [(f.get("name", ""), (f.text or "").strip()) for f in child if _tag(f) == "flag"]
            elif tag == "typeDescriptor":
                for kind in child:
                    if _tag(kind) == "type":
                        option.kind = _kind(kind.get("name", ""))
                    elif _tag(kind) == "dependencyType":
                        for part in kind:
                            if _tag(part) == "defaultType":
                                option.kind = _kind(part.get("name", ""))
                            elif _tag(part) == "patterns":
                                for pattern in part:
                                    if _tag(pattern) == "pattern":
                                        option.patterns.append(self.pattern(pattern))
        return option

    @staticmethod
    def pattern(el) -> tuple:
        condition, kind = ("all", []), "Optional"
        for child in el:
            if _tag(child) == "dependencies":
                condition = _condition(child)
            elif _tag(child) == "type":
                kind = _kind(child.get("name", ""))
        return condition, kind

    def group(self, el) -> Group:
        kind = el.get("type", "")
        if kind not in GROUP_KINDS:
            raise Unsure(f"its installer has a kind of group MO2 doesn't know ({kind or 'none'})")
        options: list = []
        for child in el:
            if _tag(child) == "plugins":
                options += _sorted([self.option(p) for p in child if _tag(p) == "plugin"], _order(child))
        if len(options) == 1:      # one option that has to be picked is picked; one that may be is a tick box
            kind = {"SelectAtLeastOne": "SelectAll", "SelectExactlyOne": "SelectAll",
                    "SelectAtMostOne": "SelectAny"}.get(kind, kind)
        return Group(el.get("name", ""), kind, options)

    def step(self, el) -> Step:
        visible, groups = None, []
        for child in el:
            if _tag(child) == "visible":
                visible = _condition(child)
            elif _tag(child) == "optionalFileGroups":
                groups += [self.group(g) for g in child if _tag(g) == "group"]
        if visible is not None and not visible[1]:
            visible = None
        return Step(el.get("name", ""), visible, groups)


def _kind(name: str) -> str:
    return name if name in OPTION_KINDS else "Optional"


def parse(data: bytes) -> Installer:
    """``fomod/ModuleConfig.xml`` as MO2 reads it."""
    root = _root(data)
    if _tag(root) != "config":
        raise Unsure("its installer file isn't one MO2 reads")
    reader, out = _Reader(), Installer()
    for child in root:
        tag = _tag(child)
        if tag == "moduleName":
            out.name = (child.text or "").strip()
        elif tag == "moduleDependencies":
            out.needs = _condition(child)
        elif tag == "requiredInstallFiles":
            out.required += reader.files(child)
        elif tag == "installSteps":
            out.steps += _sorted([reader.step(s) for s in child if _tag(s) == "installStep"], _order(child))
        elif tag == "conditionalFileInstalls":
            for patterns in child:
                if _tag(patterns) != "patterns":
                    continue
                for pattern in patterns:
                    if _tag(pattern) != "pattern":
                        continue
                    condition, files = ("all", []), []
                    for part in pattern:
                        if _tag(part) == "dependencies":
                            condition = _condition(part)
                        elif _tag(part) == "files":
                            files += reader.files(part)
                    out.conditional.append((condition, files))
    return out


# -- what the list has ---------------------------------------------------------------------

#: Words that name nothing: what is left of an option's name once the mod it is for is taken out.
_GENERIC = frozenset("""
    a an the of for to in on by with and or plus my your this that it is are use using used
    patch patches patched compatibility compatible compat version versions support supported
    plugin plugins esp esl esm espfe flagged file files addon addons add ons optional option options
    main core default base fix fixes fixed textures texture meshes mesh replacer replacers
    se sse ae le vr only all one aio mod mods integration tweaks tweak lite full edition
    bsa loose packed install installed installs if you have users user recommended required
    new old original vanilla standard normal regular
""".split())
#: Upper-case tokens that aren't a mod's short name.
_NOT_A_NAME = frozenset("""SE SSE AE LE VR ESP ESL ESM BSA ENB HD HQ UHD DLC NPC NPCS PBR CBBE UNP SMP FPS LOD
    UI HUD MCM AIO FOMOD CC DX USA EU PC ALL THE AND FOR NEW OLD FIX MOD MODS XML INI DDS NIF HDT BHUNP
    UNPB CBPC NSFW SFW ESPFE README""".split())
#: One word that is no mod's name by itself: the game's own files, and what half of all mods are called.
_EVERYDAY = frozenset("""
    skyrim dawnguard dragonborn hearthfire hearthfires update tamriel unofficial special anniversary creation
    club immersive realistic enhanced better improved simple simply ultimate complete true real dynamic static
    total legacy more less extra extended expanded overhaul redux remastered reborn revamped essentials
""".split())
_NEGATION = frozenset("no non not without minus except disable disabled remove removed skip".split())
_PATCHY = re.compile(r"patch|compat|add[\s-]?ons?\b|support|integrat|other mods|optional (?:plugins|mods)|"
                     r"mods? (?:support|options)", re.I)
_EDITION = re.compile(r"(?<![A-Za-z0-9])(?:skyrim\s+)?(?:se|sse|ae|special edition|anniversary edition)"
                      r"(?![A-Za-z0-9])", re.I)
_WORD = re.compile(r"[A-Za-z0-9']+|[+/,;&|]")
_PLUGIN = re.compile(r"\.(?:esp|esm|esl)$", re.I)


def _words(text: str) -> list[str]:
    return [w.replace("'", "") for w in re.findall(r"[A-Za-z0-9']+|&", text.replace("&", " and "))]


_BREAK = re.compile(r"\s+[-\u2013\u2014:|]\s+|\s*[(\[]")
_CAPITALS = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{2,}(?![A-Za-z0-9])")


def _short_names(title: str, head: str) -> list[str]:
    """The short names a mod goes by: "ELFX - Exteriors", "... Patch - USSEP", "... (ELFX)".
    Not those of other mods its title says it is for: "... for Obsidian Weathers - LUX - ELFX",
    "... Fixes (Beyond Reach-Gray Cowl-ELFX)"."""
    own, others, _ = re.split(r"(\bfor\b.*)", head + " for", maxsplit=1, flags=re.I | re.S)
    names = _CAPITALS.findall(own)
    if others == "for":                 # the head names no other mod
        alone = []
        for part in _BREAK.split(title)[1:]:
            part = re.sub(r"(?<![A-Za-z0-9])v?\d[\d.]*(?![A-Za-z0-9])", " ", _EDITION.sub(" ", part)).strip(" )]")
            if _CAPITALS.fullmatch(part):
                alone.append(part)
        if len(alone) == 1:
            names += alone
    return [n for n in names if n not in _NOT_A_NAME]


def base_name(path: str) -> str:
    return re.split(r"[\\/]+", path.strip())[-1].lower()


class Known:
    """The mods of the player's list: [{"id": 100, "name": "Immersive Armors", "files":
    ["Hothtrooper44_ArmorCompilation.esp"]}, ...] - their plugin files count as there, and
    an option named after one of them is for it. ``"blind": True``: not all of its files
    are known."""

    def __init__(self, mods=()):
        self.files: set[str] = set()
        self.phrases: dict[str, tuple] = {}     # "immersive armors" -> (id, title)
        self.squashed: dict[str, tuple] = {}    # "immersivearmors"
        self.short: dict[str, tuple] = {}       # "USSEP", as written
        self.blind: set[str] = set()            # titles of the mods whose files aren't known
        self.kinds: dict[str, set] = {}         # title -> what its plugins are: {"esl"}
        for mod in mods or ():
            if not isinstance(mod, dict):
                continue
            title = str(mod.get("name") or "").strip()
            who = (mod.get("id") or 0, title)
            kinds = self.kinds.setdefault(title, set())
            for name in mod.get("files") or ():
                name = base_name(str(name))
                if name:
                    self.files.add(name)
                    if _PLUGIN.search(name):
                        kinds.add(name[-3:])
                        self._phrase(_PLUGIN.sub("", name), who)
            if not title:
                continue
            if mod.get("blind"):        # a file of it that neither its archive nor Nexus told about
                self.blind.add(title)
            head = _BREAK.split(title, maxsplit=1)[0]
            for text in {title, head}:
                self._phrase(text, who)
                self._phrase(_EDITION.sub(" ", text), who)
            for token in _short_names(title, head):
                self.short.setdefault(token, who)
            initials = "".join(w[0] for w in re.findall(r"[A-Za-z]+", head)).upper()
            if len(initials) >= 4 and initials not in _NOT_A_NAME and len(re.findall(r"[A-Za-z]+", head)) >= 4:
                self.short.setdefault(initials, who)         # "Legacy of the Dragonborn": LOTD

    def _phrase(self, text: str, who: tuple) -> None:
        words = [w.lower() for w in _words(text)]
        if not words or all(w in _GENERIC or w.isdigit() for w in words):
            return
        if len("".join(words)) < 3 or (len(words) == 1 and words[0] in _EVERYDAY):
            return
        self.phrases.setdefault(" ".join(words), who)
        if len("".join(words)) >= 6:
            self.squashed.setdefault("".join(words), who)

    def has(self, file: str) -> bool:
        return base_name(file) in self.files

    def _find(self, words: list[str], own_id, among_patches: bool) -> list[tuple]:
        """[(first word, one past the last, title)] of the list's mods named in these words."""
        low = [w.lower() for w in words]
        out, i = [], 0
        while i < len(words):
            found = None
            for n in range(min(8, len(words) - i), 0, -1):
                who = self.phrases.get(" ".join(low[i:i + n])) or self.squashed.get("".join(low[i:i + n]))
                if who and n == 1 and not among_patches:
                    who = None                 # one everyday word ("Lux", "Embers") names a mod only among patches
                if not who and n == 1:
                    who = self.short.get(words[i])
                if who and who[0] != own_id:
                    found = (i, i + n, who[1])
                    break
            if found:
                out.append(found)
                i = found[1]
            else:
                i += 1
        return out

    def names(self, text: str, own_id=0, among_patches: bool = False, exactly: bool = False) -> tuple:
        """Whether an option called ``text`` is for mods of the list: ("yes", titles) when every
        mod it names is in the list, ("no", titles) when it says *without* one that is,
        ("partial", titles) when it also names something that isn't, else (None, []).
        ``exactly``: "yes" only when it says nothing besides those mods' names."""
        if not (self.phrases or self.short):
            return None, []
        tokens = [t.replace("'", "") for t in _WORD.findall(text.replace("&", " and "))]
        # The runs of words between the signs that join two names ("A + B", "A / B", "A, B").
        runs, run = [], []
        for token in tokens:
            if token in "+/,;|":
                runs.append(run)
                run = []
            else:
                run.append(token)
        runs.append(run)
        parts = []                  # (has a mod of the list, says "without", other words that name something)
        titles: list[str] = []
        for run in runs:
            found = self._find(run, own_id, among_patches)
            inside = {i for a, b, _ in found for i in range(a, b)}
            # "and" joins two names too, unless it is part of one ("Cloaks and Capes").
            pieces, piece = [], []
            for i, word in enumerate(run):
                if word.lower() in ("and", "plus") and i not in inside:
                    pieces.append(piece)
                    piece = []
                else:
                    piece.append(i)
            pieces.append(piece)
            for piece in pieces:
                mine = [f for f in found if f[0] in piece]
                first = min((f[0] for f in mine), default=len(run))
                negated = any(run[i].lower() in _NEGATION for i in piece if i < first)
                other = [run[i] for i in piece if i not in inside and run[i].lower() not in _GENERIC
                         and run[i].lower() not in _NEGATION and len(run[i]) > 1
                         and not re.fullmatch(r"v?\d[\dxk.]*", run[i], re.I)]
                parts.append((bool(mine), negated, other))
                titles += [f[2] for f in mine]
        titles = list(dict.fromkeys(titles))
        if not titles:
            return None, []
        if any(has and negated for has, negated, _ in parts):
            return "no", titles
        if any(other for has, _, other in parts if exactly or not has):
            return "partial", titles
        return "yes", titles


# -- choosing ------------------------------------------------------------------------------

@dataclass
class Pick:
    step: str
    group: str
    picked: list             # the names of the options ticked
    reason: str
    certain: bool
    goes_with: list = field(default_factory=list)   # [(Option, the mod it is for)], of the ones ticked
    where: str = ""          # what an answer of yours goes by: "step > group"
    kind: str = ""           # the group's
    options: list = field(default_factory=list)     # all of them: Option
    able: list = field(default_factory=list)        # the places in it that can be ticked with these mods
    at: list = field(default_factory=list)          # ...and that are


@dataclass
class Result:
    files: list              # FileItem, in the order they are laid down
    picks: list
    unsure: list             # what was left at the author's default without knowing better
    patches: int             # options ticked because the list has the mod they are for


YOURS = "your own choice"
#: A notice to tick before the installer goes on: "I'VE READ AND UNDERSTAND".
_NOTICE = re.compile(
    r"^\W*(?:yes\W+)?i(?:\s+have|['\u2019]?ve)?\s+(?:(?:read|understand|understood|agree|accept|acknowledge)\b\W*(?:and\s+|&\s*)?)+"
    r"(?:(?:to|with|the|this|these|that|above|all|of|it|terms|conditions|description|instructions|notice|warning|readme|mod|page|"
    r"everything|requirements)\b\W*)*$", re.I)


def _your_answer(answer, names: list, kind: str, usable: list) -> set | None:
    """The places of the options you chose yourself, when that still is an answer to this."""
    if not isinstance(answer, dict):
        return None
    picked = list(answer.get("picked") or [])
    at = {i for i in usable if names[i] in picked}
    if len(at) != len(picked) or (not picked and sorted(answer.get("of") or []) != sorted(names)):
        return None         # an option that is gone, or "none of them" about other options
    if (kind in ("SelectExactlyOne", "SelectAtLeastOne") and not at) or \
            (kind in ("SelectExactlyOne", "SelectAtMostOne") and len(at) > 1):
        return None
    return at


_SIZE = re.compile(r"(?<![A-Za-z0-9])(?:([1248])\s?k|(1024|2048|4096|8192))(?![A-Za-z0-9])", re.I)
_PIXELS = {"1024": "1", "2048": "2", "4096": "4", "8192": "8"}


_WITHOUT = re.compile(r"(?<![A-Za-z])(?:non|not|no|without)[-_ ]{0,3}(?:an? )?(esl|espfe|bsa|packed)(?![A-Za-z])", re.I)


def _extras(text: str) -> frozenset:
    """What an option's name says that My setup's word list doesn't cover."""
    out = set()
    sizes = {(m.group(1) or _PIXELS[m.group(2)]) + "K" for m in _SIZE.finditer(text)}
    if len(sizes) == 1:
        out.add(("texture", sizes.pop()))
    text, without = _WITHOUT.sub(" ", text), {m.group(1).lower() for m in _WITHOUT.finditer(text)}
    if re.search(r"(?<![A-Za-z])(?:esl|espfe)(?![A-Za-z])", text, re.I):
        out.add(("esl", "yes"))
    if re.search(r"(?<![A-Za-z])(?:bsa|packed)(?![A-Za-z])", text, re.I):
        out.add(("archive", "packed"))
    elif re.search(r"(?<![A-Za-z])loose(?![A-Za-z])", text, re.I) or without & {"bsa", "packed"}:
        out.add(("archive", "loose"))
    return frozenset(out)


def _version(text: str) -> tuple:
    numbers = [int(n) for n in re.findall(r"\d+", text or "")[:4]]
    return tuple(numbers + [0] * (4 - len(numbers)))


_SE_WORD = re.compile(r"(?<![A-Za-z])(?:S?SE|special edition)(?![A-Za-z])", re.I)


def for_versions(names: list[str], game: str | None, one_only: bool) -> tuple[set, set]:
    """Which of a group's options say they are for your game version, and which for another
    one. "AE" alone counts only between alternatives: elsewhere it is often about the
    Anniversary Edition's Creation Club content."""
    target = GameTarget(parse_version(game))
    mine: set[int] = set()
    other: set[int] = set()
    if not target.active:
        return mine, other
    for i, name in enumerate(names):
        hints = read_hints(name)
        hints.stores.clear()
        if hints.neutral:               # "SE/AE/VR"
            hints.vr = False
        if hints.empty or (hints.families and hints.families != {"SE"} and not one_only):
            continue
        (mine if _compare(hints, target).status == "ok" else other).add(i)
    if one_only and mine and target.family.startswith("AE"):
        other |= {i for i, name in enumerate(names) if i not in mine and _SE_WORD.search(name)}
    return mine, other


def _by_plugin(names: list[str], titles: list[list], known: Known) -> int | None:
    """Of several patches for the same mod, the one for the kind of plugin the list has of it
    ("Navigator (ESL version)", "(ESPFE version)"): a patch for the other kind would miss its
    master. None: that doesn't tell."""
    if any(t != titles[0] for t in titles) or len(titles[0]) != 1:
        return None
    have = known.kinds.get(titles[0][0]) or set()
    says = []
    for name in names:
        m = re.search(r"(?<![A-Za-z])(esp)(?:fe)?(?![A-Za-z])", name, re.I) or re.search(
            r"(?<![A-Za-z])(esl|esm)(?![A-Za-z])", name, re.I)
        says.append(m.group(1).lower() if m else None)
    fits = [i for i, kind in enumerate(says) if kind in have]
    return fits[0] if len(have) == 1 and len(fits) == 1 and None not in says else None


def author_default(kind: str, kinds: list[str]) -> set[int]:
    """What MO2's window shows ticked before anyone clicks."""
    if kind == "SelectAll":
        return set(range(len(kinds)))
    one_only = kind in ("SelectExactlyOne", "SelectAtMostOne")
    must = kind in ("SelectExactlyOne", "SelectAtLeastOne")
    ticked: set[int] = set()

    def tick(i):
        if one_only:
            ticked.clear()
        ticked.add(i)

    may_more, first_optional, first_could = True, None, None
    for i, option_kind in enumerate(kinds):
        if option_kind == "Required":
            tick(i)
        elif option_kind == "Recommended":
            if may_more or not must:
                tick(i)
        elif option_kind == "Optional":
            first_optional = i if first_optional is None else first_optional
        elif option_kind == "NotUsable":
            ticked.discard(i)
        elif option_kind == "CouldBeUsable":
            first_could = i if first_could is None else first_could
        if i in ticked:
            may_more = False
    if may_more and must and kinds:
        tick(first_optional if first_optional is not None else first_could if first_could is not None else 0)
    return ticked


class _Run:
    def __init__(self, installer: Installer, file_state, known: Known, versions: dict):
        self.installer = installer
        self.file_state = file_state
        self.known = known
        self.versions = versions
        self.visible: list[bool] = []
        self.chosen: list[list[Option]] = []     # per step: the ticked options, in the order shown
        self.from_list = False                   # the last test leant on a file of the list

    def test(self, condition, upto: int) -> bool:
        what = condition[0]
        if what in ("all", "any"):
            for part in condition[1]:
                holds = self.test(part, upto)
                if what == "any" and holds:
                    return True
                if what == "all" and not holds:
                    return False
            return what == "all"
        if what == "file":
            name, state = condition[1], condition[2]
            if self.known.has(name):
                self.from_list = True
                actual = "Active"
            else:
                actual = self.file_state(name)
            return actual == state
        if what == "flag":
            return self._flag(condition[1], condition[2], upto)
        if what == "fomm":
            return _version(condition[1]) <= _version("0.13.21")
        have = self.versions.get(what)
        if have is None:
            raise Unsure("it asks which version of the game or of SKSE this is")
        return _version(condition[1]) <= _version(str(have))

    def _flag(self, name: str, value: str, upto: int) -> bool:
        for i in range(min(upto, len(self.chosen)) - 1, -1, -1):
            if not self.visible[i]:
                continue
            for option in self.chosen[i]:
                for flag, set_to in option.flags:
                    if flag and flag == name:
                        return set_to == value
        return value == ""

    def kind(self, option: Option, upto: int) -> tuple:
        """(kind now, "yes" | "absent" | None, from the list?): whether it is one that goes
        with a file being there, and whether that file is - in MO2, or in the list."""
        goes_with_a_file = any(kind in ("Required", "Recommended") and _wants_a_file(condition)
                               for condition, kind in option.patterns)
        for condition, kind in option.patterns:
            self.from_list = False
            if self.test(condition, upto):
                if kind in ("Required", "Recommended") and _wants_a_file(condition):
                    return kind, "yes", self.from_list
                return kind, ("absent" if goes_with_a_file and kind != "NotUsable" else None), False
        return option.kind, ("absent" if goes_with_a_file and option.kind in ("Optional", "CouldBeUsable")
                             else None), False


def _join(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def choose(installer: Installer, file_state, known: Known | None = None, setup: Setup | None = None,
           own_id=0, versions: dict | None = None, something: bool = False, answers: dict | None = None) -> Result:
    """Tick the installer's options. ``file_state(name)`` is MO2's answer for a plugin:
    "Active", "Inactive" or "Missing". ``known``: the mods of the list. ``own_id``: the Nexus
    id of the mod being installed, whose own name is no reason to tick anything.
    ``something``: the first time round nothing at all was installed, and the player did pick
    this file - so the first "one of these, or none" that could go either way isn't left empty.
    ``answers``: what you chose yourself: {"step > group": {"picked": [names], "of": [all names]}}."""
    setup = setup or Setup()
    if known is None or not setup.tick_patches:
        known = Known()
    run = _Run(installer, file_state, known, versions or {})
    if installer.needs is not None and not run.test(installer.needs, 0):
        raise Unsure("it says it isn't for this game or setup")
    result = Result([], [], [], 0)
    asked: dict[str, int] = {}

    for index, step in enumerate(installer.steps):
        run.visible.append(step.visible is None or run.test(step.visible, index))
        run.chosen.append([])
        if not run.visible[index]:
            continue
        for group in step.groups:
            options = group.options
            if not options:
                continue
            facts = [run.kind(option, index) for option in options]
            kinds = [fact[0] for fact in facts]
            default = author_default(group.kind, kinds)
            where = f"{step.name or 'Options'} > {group.name or 'Options'}"
            asked[where] = asked.get(where, 0) + 1
            if asked[where] > 1:
                where += f" ({asked[where]})"

            evidence: dict[int, str] = {}
            who: dict[int, str] = {}

            def done(ticked, reason, certain=True):
                ticked = sorted(set(ticked))
                run.chosen[index] += [options[i] for i in ticked]
                result.picks.append(Pick(step.name, group.name, [options[i].name for i in ticked], reason, certain,
                                         [(options[i], who[i]) for i in ticked if evidence.get(i) == "yes"],
                                         where, group.kind, options,
                                         [i for i, kind in enumerate(kinds) if kind != "NotUsable"], ticked))
                if not certain:
                    result.unsure.append(f"{where}: {reason}")

            if group.kind == "SelectAll":
                done(range(len(options)), "all of it is installed")
                continue
            usable = [i for i, kind in enumerate(kinds) if kind != "NotUsable"]
            required = [i for i in usable if kinds[i] == "Required"]
            one_only = group.kind in ("SelectExactlyOne", "SelectAtMostOne")
            if not usable:
                if group.kind in ("SelectExactlyOne", "SelectAtLeastOne"):
                    raise Unsure(f"none of the options of \"{group.name}\" can be used with your mods")
                done([], "nothing here can be used with your mods")
                continue
            if one_only and required:
                done(default, "the installer leaves no choice")
                continue

            yours = _your_answer((answers or {}).get(where), [o.name for o in options], group.kind, usable)
            if yours is not None:
                done(yours | set(required), YOURS)
                continue

            notice = [i for i in usable if _NOTICE.search(options[i].name)]
            if len(notice) == 1 and group.kind in ("SelectAny", "SelectAtMostOne"):
                done(({i for i in default if not one_only}) | set(notice), "a notice to agree with before it goes on")
                continue

            # An option named for a game version goes by your game, whatever else it names.
            game = str(run.versions.get("game") or "")
            mine, other = for_versions([o.name for o in options], game, one_only)
            other -= set(required)
            wrong_game = False              # all of them are for other versions
            if other.intersection(usable):
                left = [i for i in usable if i not in other]
                if one_only:
                    left = [i for i in left if i in mine] or left
                if not left and group.kind in ("SelectExactlyOne", "SelectAtLeastOne"):
                    wrong_game = True
                elif not left:
                    done([], "none of them is for your game version")
                    continue
                elif one_only and len(left) == 1 and (left[0] in mine or group.kind == "SelectExactlyOne"):
                    done(left, "for your game version" if left[0] in mine
                         else "the only one not for another game version")
                    continue
                else:
                    usable, default = left, default - other
                    if not one_only:
                        default |= mine.intersection(left)
            if wrong_game:
                done(default or usable[:1], "the author's default - none of them is for your game version ("
                     + version_text(parse_version(game)) + ")", certain=False)
                continue

            # What the list says about each: "yes" it is for a mod of the list, "no" it isn't.
            among_patches = bool(_PATCHY.search(f"{step.name} {group.name}"))
            named: dict[int, list] = {}
            for i in usable:
                by_file, from_list = facts[i][1], facts[i][2]
                if by_file == "yes":
                    evidence[i] = "yes"
                    who[i] = "a file of a mod in your list" if from_list else "a file you have"
                elif by_file == "absent":
                    evidence[i] = "no"
                    # Unless it is named after a mod of the list whose files aren't known (Nexus
                    # shows no file list for it, or there was no time to read it): then the
                    # name is all there is to go by.
                    if setup.tick_patches and known.blind and _one_mod_s(options[i]):
                        verdict, titles = known.names(options[i].name, own_id, True, exactly=True)
                        if verdict == "yes" and all(title in known.blind for title in titles):
                            evidence[i], who[i] = "yes", _join(titles)
                elif setup.tick_patches:
                    verdict, titles = known.names(options[i].name, own_id,
                                                  among_patches or bool(_PATCHY.search(options[i].name)))
                    if verdict:
                        evidence[i], who[i], named[i] = verdict, _join(titles), titles
            for i in usable:
                if evidence.get(i) == "partial":
                    result.unsure.append(f"{where}: \"{options[i].name}\" names {who[i]} (in your list) and "
                                         "something else - left as the author set it")

            def opt(i, with_list=False):
                extra = set(_extras(options[i].name))
                if with_list and evidence.get(i) in ("yes", "no"):
                    extra.add(("mod_in_list", evidence[i]))
                return Opt(i, options[i].name, i in default, frozenset(extra))

            if one_only:
                yes = [i for i in usable if evidence.get(i) == "yes"]
                if len(yes) > 1 and all(i in named for i in yes):
                    fits = _by_plugin([options[i].name for i in yes], [named[i] for i in yes], known)
                    yes = yes if fits is None else [yes[fits]]
                if len(yes) == 1:
                    result.patches += 1
                    done(yes, f"goes with {who[yes[0]]}" if who[yes[0]].startswith("a file")
                         else f"for {who[yes[0]]} (in your list)")
                    continue
                pool = yes or [i for i in usable if evidence.get(i) != "no"] or usable
                decision = decide_one([opt(i) for i in pool], setup)
                if yes:
                    result.patches += 1
                may_be_none = group.kind == "SelectAtMostOne" and not yes and not default
                if may_be_none and all(evidence.get(i) == "no" for i in pool):
                    done([], "none (they are for mods you don't have)")
                elif may_be_none and (not decision.certain or decision.reason == "the only one"):
                    empty = not any(option.files for chosen in run.chosen for option in chosen)
                    if something and empty:
                        done(decision.picked, "the first one - the author ticks none, which would install nothing",
                             certain=False)
                    else:
                        done([], "none (as the author set it)")
                elif not yes and not decision.certain and len(pool) < len(usable) and len(pool) == 1:
                    done(decision.picked, "the only one not for a mod you don't have")
                else:
                    done(decision.picked, decision.reason, decision.certain)
                continue

            decision = decide_each([opt(i, with_list=True) for i in usable if i not in required], setup,
                                   default_on=lambda o: o.default)
            ticked = set(required) | set(decision.picked)
            for_list = [i for i in ticked if evidence.get(i) == "yes"]
            result.patches += len(for_list)
            reason = decision.reason
            if for_list and not reason:
                reason = "goes with mods in your list"
            if not ticked and group.kind == "SelectAtLeastOne":
                done(default or usable[:1], "the author's default - one of these is needed and none stood out",
                     certain=False)
            else:
                done(ticked, reason or "as the author set it")

    files = list(installer.required)
    for condition, items in installer.conditional:
        if run.test(condition, len(installer.steps)):
            files += items
    for index in range(len(installer.steps)):
        if run.visible[index]:
            for option in run.chosen[index]:
                files += option.files
    files.sort(key=lambda f: (f.priority, f.seq))
    result.files = files
    return result


# -- where the files go --------------------------------------------------------------------

def _parts(path: str) -> list[str]:
    parts = [p for p in re.split(r"[\\/]+", path or "") if p and p != "."]
    if ".." in parts:
        raise Unsure("its installer reaches outside the mod's folder")
    return parts


class Listing:
    """The files of an archive, ready to look up: made once for an archive that is asked about often."""

    def __init__(self, paths, folders=()):
        self.index: dict[str, str] = {}
        self.under: dict[str, list[str]] = {}
        for path in paths:
            parts = _parts(path)
            if not parts:
                continue
            self.index["/".join(parts).lower()] = "/".join(parts)
            for depth in range(1, len(parts)):
                self.under.setdefault("/".join(parts[:depth]).lower(), []).append("/".join(parts))
        for path in folders:
            parts = _parts(path)
            for depth in range(1, len(parts) + 1):
                self.under.setdefault("/".join(parts[:depth]).lower(), [])


def lay_out(files: list, listing, base: str = "", folders=()) -> tuple[dict, list]:
    """Where the archive's files end up: ({destination, lower case: (destination, path in
    the archive)}, [sources the archive doesn't have]). ``listing``: every file path in the
    archive, or a Listing of them; ``base``: the folder that holds ``fomod`` when everything sits in one folder;
    ``folders``: the archive's folders, for the empty ones."""
    if not isinstance(listing, Listing):
        listing = Listing(listing, folders)
    index, under = listing.index, listing.under
    placed: dict[str, tuple] = {}
    missing: list[str] = []
    for item in files:
        source = _parts(base) + _parts(item.source)
        key = "/".join(source).lower()
        target = _parts(item.destination)
        if item.is_folder:
            if key not in under:
                missing.append(item.source)
                continue
            for path in under[key]:
                rest = path.split("/")[len(source):]
                where = "/".join(target + rest)
                placed[where.lower()] = (where, path)
        else:
            if key not in index:
                missing.append(item.source)
                continue
            if item.destination == "" or item.destination.endswith(("/", "\\")):
                target = target + [index[key].split("/")[-1]]
            where = "/".join(target)
            placed[where.lower()] = (where, index[key])
    return placed, missing
