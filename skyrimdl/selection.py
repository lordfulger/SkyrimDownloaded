"""Work out which files on a mod's Files tab to download.

This is the "options" step: when a mod offers more than one file (say 1K and 2K
textures, or a main file plus optional patches) the user is asked, just like
picking options in a collection. A rule in the list (``| primary``,
``| match=2K``...) answers the question ahead of time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from .gameversion import Fit, GameTarget, fit
from .links import ListEntry, Rule

# Nexus file categories, by category_id and by category_name.
MAIN, UPDATE, OPTIONAL, OLD, MISC, DELETED, ARCHIVED = 1, 2, 3, 4, 5, 6, 7
_BY_NAME = {
    "MAIN": MAIN, "UPDATE": UPDATE, "OPTIONAL": OPTIONAL, "OLD_VERSION": OLD,
    "MISCELLANEOUS": MISC, "DELETED": DELETED, "REMOVED": DELETED, "ARCHIVED": ARCHIVED,
}
CATEGORY_LABEL = {
    MAIN: "Main", UPDATE: "Update", OPTIONAL: "Optional", OLD: "Old version",
    MISC: "Misc", DELETED: "Deleted", ARCHIVED: "Archived",
}
# Order the options appear in, as on the Files tab.
_ORDER = {MAIN: 0, UPDATE: 1, OPTIONAL: 2, MISC: 3, OLD: 4, ARCHIVED: 5, DELETED: 6}
CURRENT = (MAIN, UPDATE, OPTIONAL, MISC)


@dataclass
class FileOption:
    file_id: int
    name: str
    file_name: str
    version: str
    category: int
    size_bytes: int | None          # exact, when Nexus gives it
    size_kb: int | None = None      # always given, but rounded
    is_primary: bool = False
    uploaded: int = 0
    description: str = ""
    fit: Fit = field(default_factory=lambda: Fit("unknown"))   # for your game version?
    raw: dict = field(default_factory=dict, repr=False)
    was_old: bool = False       # an old file, used because it's the build for your game version

    @classmethod
    def from_api(cls, data: dict) -> "FileOption":
        cat = data.get("category_id")
        if not isinstance(cat, int):
            cat = _BY_NAME.get(str(data.get("category_name") or "").upper(), MISC)
        # size_in_bytes is exact when present; size_kb / size are kilobytes. Nexus gives some
        # files a size_in_bytes of 0 (their size in KB is right): that's "not known", not empty.
        size = data.get("size_in_bytes") or None
        kb = data.get("size_kb") if data.get("size_kb") is not None else data.get("size")
        fid = data.get("file_id")
        if fid is None and isinstance(data.get("id"), list) and data["id"]:
            fid = data["id"][0]
        return cls(
            file_id=int(fid),
            name=data.get("name") or data.get("file_name") or f"File {fid}",
            file_name=data.get("file_name") or f"{fid}.7z",
            version=str(data.get("version") or data.get("mod_version") or ""),
            category=cat,
            size_bytes=int(size) if size is not None else None,
            size_kb=int(kb) if kb is not None else None,
            is_primary=bool(data.get("is_primary")),
            uploaded=int(data.get("uploaded_timestamp") or 0),
            description=_plain(data.get("description") or ""),
            raw=data,
        )

    @property
    def category_label(self) -> str:
        return "Old file for your version" if self.was_old else CATEGORY_LABEL.get(self.category, "Other")

    @property
    def approx_bytes(self) -> int | None:
        if self.size_bytes:
            return self.size_bytes
        return self.size_kb * 1024 if self.size_kb is not None else self.size_bytes

    def size_matches(self, actual: int) -> bool:
        """Does a file of ``actual`` bytes look like this one?"""
        if self.size_bytes:
            return actual == self.size_bytes
        if self.size_kb is not None:
            return abs(actual - self.size_kb * 1024) <= 1024
        return actual > 0

    @property
    def size_text(self) -> str:
        return human_size(self.approx_bytes)

    def label(self) -> str:
        bits = [self.name]
        if self.version:
            bits.append(f"v{self.version}")
        return f"[{self.category_label}] " + " ".join(bits) + f"  ({self.size_text})"


@dataclass
class Choice:
    """The files picked for one mod and whether the user still has to decide."""

    selected: list[int]
    needs_choice: bool
    reason: str = ""
    check: str = ""   # why the pick is uncertain (shown under "Check these"); empty when it isn't
    by: str = ""      # who decided: "list" (a rule in the list), "kept" (an earlier pick), "setup", or ""


def human_size(n: int | None) -> str:
    if n is None:
        return "? MB"
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit in ("B", "KB") else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def human_time(seconds: float | None) -> str:
    """12 s, 3 min, 1 h 5 min."""
    if seconds is None:
        return "?"
    s = int(round(seconds))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{max(1, s // 60)} min"
    return f"{s // 3600} h {round((s % 3600) / 60)} min"


def _plain(html: str) -> str:
    """File descriptions are BBCode and HTML; show them as plain text."""
    from .text import bbcode_to_text
    return bbcode_to_text(html or "")


def sort_options(files: list[FileOption]) -> list[FileOption]:
    return sorted(files, key=lambda f: (_ORDER.get(f.category, 9), not f.is_primary, -f.uploaded))


#: A file under Main files that says it is only an addition to the main file.
_ON_TOP = re.compile(
    r"\b(?:still\s+)?(?:needs?|requires?)\s+the\s+(?:main|original)\s+(?:file|mod)\b(?!\s+of\b)|"
    r"\b(?:install|put)\s+(?:it\s+|this\s+)?(?:over|after|on top of)\s+the\s+(?:main|original)\b|"
    r"\b(?:only|just)\s+(?:an?\s+)?update\s+for\b|\b(?:only|just)\s+(?:contains?\s+)?the\s+(?:\.?dll|(?:skse\s+)?plugin)\b", re.I)


_NOT_NEEDED = re.compile(r"(?:\b(?:not|never|no longer|without)|n['\u2019]t)\s+(?:\w+\s+)?$", re.I)


def only_part(f: FileOption) -> bool:
    """Whether a file says it is an addition to the main file, not the whole mod."""
    return bool(f.description) and _says_part(f.description)


@lru_cache(maxsize=50_000)      # (this and the ones below: a big list asks for the same texts over and over)
def _says_part(text: str) -> bool:
    return any(not _NOT_NEEDED.search(text[max(0, m.start() - 24):m.start()]) for m in _ON_TOP.finditer(text))


def annotate(files: list[FileOption], target: GameTarget | None) -> None:
    """Work out which files are for your game version.

    An SKSE mod's author often moves on to the newest game version, and the build for yours is
    then among the old files. When no current main file fits and such a build says it is for your
    version, it takes the main file's place (``was_old``)."""
    for f in files:
        if f.was_old:
            f.category, f.was_old = OLD, False
        f.fit = fit(f.name, f.file_name, f.description, target)
    main = [f for f in files if f.category == MAIN]
    on_top = [f for f in main if only_part(f)]
    if len(on_top) < len(main):
        for f in on_top:
            f.category = UPDATE
    mains = [f for f in files if f.category in (MAIN, UPDATE)]
    if mains and all(f.fit.hidden for f in mains):
        # ("Foo 1.7.104" and the old "Foo 1.6.1170" are one file; "Source code" isn't.)
        names = {_build_key(variant_key(f)) for f in mains}
        fitting = [f for f in files if f.category == OLD and f.fit.status == "ok" and not f.fit.unsure
                   and _build_key(variant_key(f)) in names and not only_part(f) and extra_kind(f) != "docs"]
        if fitting:
            best = max(fitting, key=lambda f: f.uploaded)
            best.category, best.was_old = MAIN, True


def for_other_versions(files: list[FileOption]) -> list[FileOption]:
    return [f for f in files if f.category in CURRENT and f.fit.hidden]


def visible_options(files: list[FileOption], include_old: bool = False,
                    include_other: bool = False) -> list[FileOption]:
    """What the user is offered. Old versions, and files for other game versions,
    only if asked for (or if nothing would be left)."""
    cats = CURRENT + ((OLD, ARCHIVED) if include_old else ())
    shown = [f for f in sort_options(files) if f.category in cats]
    if include_other:
        return shown
    fitting = [f for f in shown if not f.fit.hidden]
    current_fitting = [f for f in fitting if f.category in CURRENT]
    if not current_fitting:
        return shown  # every file looks like it's for another version: show them all
    return fitting


def _rank(f: FileOption) -> int:
    return {"ok": 0, "unknown": 1}.get(f.fit.status, 2)


# -- variants of the same file: ESL or not, packed (BSA) or loose -----------------------

_ESL = re.compile(r"\b(?:esl(?:[- ]?(?:flagged|ified|version|plugin))?|espfe|light ?plugin)\b", re.I)
_NO_ESL = re.compile(r"\b(?:non|not|no|without)[-_ ]{0,3}(?:an? )?(?:esl|espfe|light)", re.I)
_PACKED = re.compile(r"\b(?:bsa|ba2|packed|archived?)\b", re.I)
_NO_BSA = re.compile(r"\b(?:(?:non|not|no|without)[-_ ]{0,3}(?:an? )?(?:bsa|ba2|packed)|unpacked)\b", re.I)
_LOOSE = re.compile(r"\bloose(?: ?files?)?\b", re.I)
_ALTERNATIVE = re.compile(r"alternative (?:to|version of)|instead of the main|(?:don'?t|do not) use both|"
                          r"use (?:only )?one of (?:them|these)|replaces? the main", re.I)
_VARIANT_WORDS = re.compile(r"\b(?:esl(?:[- ]?(?:flagged|ified|version|plugin))?|espfe|light|plugins?|bsa|ba2|"
                            r"packed|archived?|loose|files?|version|edition|ver)\b", re.I)


_NO_FORM = re.compile(r"\b(?:non|not|no|without) +(?=(?:an? )?(?:esl|espfe|light|bsa|ba2|packed)\b)", re.I)


@lru_cache(maxsize=50_000)
def says_light(text: str) -> bool:
    """Whether a file's name says that its plugin is light."""
    return bool(_ESL.search(text)) and not _NO_ESL.search(text)


@lru_cache(maxsize=50_000)
def _archive(text: str) -> str:
    """"packed" (a BSA), "loose", or "" when the name doesn't say."""
    if _NO_BSA.search(text):
        return "loose"
    return "packed" if _PACKED.search(text) else "loose" if _LOOSE.search(text) else ""


def variant_key(opt: FileOption) -> str:
    """The file's name without the ESL / BSA / loose words: variants share it."""
    return _variant_key(opt.name)


@lru_cache(maxsize=50_000)
def _variant_key(name: str) -> str:
    text = re.sub(r"[-_.()\[\]+]", " ", name.lower())
    text = _VARIANT_WORDS.sub(" ", _NO_FORM.sub(" ", text))
    return re.sub(r"\s+", " ", text).strip()


_BUILD_WORDS = re.compile(
    r"\bv?\d+(?: \d+)*[a-z]?\b|\b(?:and|or|later|newer|up|above|earlier|older|for|on|only|skyrim|special|anniversary|edition|version|"
    r"ae|se|sse|sae|ng|beta|main|file)\b")


def build_key(opt: FileOption) -> str:
    """The file's name without what tells its builds for different game versions apart."""
    return _build_key(variant_key(opt)) or variant_key(opt)


@lru_cache(maxsize=50_000)
def _build_key(key: str) -> str:
    return " ".join(_BUILD_WORDS.sub(" ", key).split())


def variant_score(opt: FileOption, loose: bool = False) -> int:
    """Higher is better: ESL-flagged beats regular, packed (BSA) beats loose - or, with
    ``loose``, loose beats packed."""
    text = f"{opt.name} {opt.file_name}"
    right, wrong = ("loose", "packed") if loose else ("packed", "loose")
    form = _archive(text)
    return (2 if says_light(text) else 0) + (form == right) - (form == wrong)


def _is_variant_kind(opt: FileOption) -> bool:
    return _names_a_form(f"{opt.name} {opt.file_name}")


@lru_cache(maxsize=50_000)
def _names_a_form(text: str) -> bool:
    return bool(_ESL.search(text) or _PACKED.search(text) or _LOOSE.search(text))


@lru_cache(maxsize=50_000)
def _says_instead(text: str) -> bool:
    return bool(_ALTERNATIVE.search(text))


def _whole_and_part(a: FileOption, b: FileOption) -> bool:
    """One of the two is only a piece of the other: "Foo" with everything and "Foo ESL" with
    just the plugin. They go together, or only the whole one is used."""
    if only_part(a) != only_part(b):
        return True
    small, big = sorted((a.approx_bytes or 0, b.approx_bytes or 0))
    return 0 < small * 3 < big


def siblings(opt: FileOption, files: list[FileOption]) -> list[FileOption]:
    """Other files that are the same thing in another form (use one, not both)."""
    key, form = variant_key(opt), _is_variant_kind(opt)
    # A file can also say it is used instead of the author's main file, whatever its name.
    first = opt.category == MAIN and opt.is_primary
    instead = opt.category != MAIN and form and bool(opt.description) and _says_instead(opt.description)
    out = []
    for o in files:
        same_name = bool(key) and _variant_key(o.name) == key
        if not (same_name or first or instead) or o.file_id == opt.file_id or o.category not in CURRENT or o.fit.hidden:
            continue
        if same_name and (form or _is_variant_kind(o)) and not _whole_and_part(o, opt) \
                or instead and o.category == MAIN and o.is_primary \
                or first and o.category != MAIN and o.description and _is_variant_kind(o) and _says_instead(o.description):
            out.append(o)
    return out


def prefer_variants(files: list[FileOption], selected: list[int], loose: bool = False) -> list[int]:
    """Swap each picked file for its best variant (ESL, then packed), never two of a kind."""
    by_id = {f.file_id: f for f in files}
    result: list[int] = []
    taken: set[int] = set()
    for fid in selected:
        opt = by_id.get(fid)
        if opt is None:
            result.append(fid)
            continue
        if fid in taken:
            continue
        group = [opt] + siblings(opt, files)
        best = max(group, key=lambda o: (variant_score(o, loose), o.is_primary, o.uploaded))
        taken.update(o.file_id for o in group)
        if best.file_id not in result:
            result.append(best.file_id)
    return result


# -- texture sizes: 1K, 2K, 4K, mixes like "2K4K" ---------------------------------------

TEXTURE_SIZES = ["1K", "2K", "4K", "8K"]
_RES_K = re.compile(r"(?<![a-jl-z\d.])(0?\.5|512|1|2|4|8|16)\s?k(?![a-z])", re.I)  # "2K4K" and "2k_4k" too
_RES_PX = re.compile(r"(?<![a-z\d.])(512|1024|2048|4096|8192)(?:\s?px)?(?![a-z\d.])", re.I)
_PX_TO_K = {"512": 0.5, "1024": 1, "2048": 2, "4096": 4, "8192": 8}
_RES_WORDS = re.compile(r"\b(?:textures?|tex|res(?:olution)?|mix(?:ed)?|and|version|ver|edition|"
                        r"performance|quality|hd|uhd)\b", re.I)


def texture_sizes(opt: FileOption) -> frozenset:
    """Texture sizes a file says it has, in K: "2K" -> {2}, "2K4K" or "2K-4K mix" -> {2, 4}."""
    return _sizes_in(opt.name or "")


@lru_cache(maxsize=50_000)
def _sizes_in(text: str) -> frozenset:
    sizes = {0.5 if m.group(1) == "512" else float(m.group(1)) for m in _RES_K.finditer(text)}
    sizes |= {float(_PX_TO_K[m.group(1)]) for m in _RES_PX.finditer(text)}
    return frozenset(sizes)


def texture_key(opt: FileOption) -> str:
    """The file's name without the size words: the same textures in other sizes share it."""
    return _texture_key(opt.name or "")


@lru_cache(maxsize=50_000)
def _texture_key(name: str) -> str:
    text = _RES_K.sub(" ", name)
    text = _RES_PX.sub(" ", text)
    text = re.sub(r"[-_.()\[\]+/&,|]", " ", text.lower())
    text = _RES_WORDS.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_texture(pref: str | None) -> float | None:
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*k", pref or "", re.I)
    return float(m.group(1)) if m else None


def texture_fit(sizes: frozenset, want: float) -> tuple:
    """Lower is better: exactly your size, then a mix with your size, then the next
    size down, then the next size up."""
    if sizes == {want}:
        return (0, 0)
    if want in sizes:
        return (1, len(sizes))
    if max(sizes) < want:
        return (2, want / max(sizes))
    return (3, min(sizes) / want)


def texture_siblings(opt: FileOption, files: list[FileOption]) -> list[FileOption]:
    """The same file in other texture sizes (use one of them)."""
    if not texture_sizes(opt):
        return []
    key = texture_key(opt)
    return [o for o in files if o.file_id != opt.file_id and o.category in CURRENT and not o.fit.hidden
            and texture_sizes(o) and texture_key(o) == key]


def prefer_texture(files: list[FileOption], selected: list[int], pref: str | None) -> list[int]:
    """Swap each picked file for the same file in your texture size (or the closest)."""
    want = parse_texture(pref)
    if not want:
        return selected
    by_id = {f.file_id: f for f in files}
    result: list[int] = []
    for fid in selected:
        opt = by_id.get(fid)
        group = [opt] + texture_siblings(opt, files) if opt else []
        if len(group) > 1:
            fid = min(group, key=lambda o: (texture_fit(texture_sizes(o), want), not o.is_primary,
                                            -o.uploaded)).file_id
        if fid not in result:
            result.append(fid)
    return result


# -- extras nobody needs to be asked about: translations, readmes, sources, old builds --------

_LANG = re.compile(
    r"\b(?:russian|rus|chinese|chs|cht|japanese|korean|german|deutsch|french|fran[cç]ais|spanish|"
    r"espa[nñ]ol|italian|italiano|polish|polski|portuguese|pt[- ]?br|brazilian|czech|turkish|ukrainian|"
    r"hungarian|swedish|dutch|translation|translated|traduction|traducci[oó]n|[uü]bersetzung|"
    r"locali[sz]ation)\b", re.I)
_DOCS = re.compile(r"\b(?:readme|read me|documentation|manual|sources?(?: ?code| ?files| ?scripts)?|psd|"
                   r"psc files|modders? resources?|resources? for modders|dev(?:eloper)? files)\b", re.I)
_OLDISH = re.compile(r"\b(?:legacy|outdated|deprecated|obsolete|old(?:er)? versions?|beta|alpha|"
                     r"test(?:ing)?|experimental|wip)\b", re.I)


def extra_kind(opt: FileOption) -> str:
    """"translation", "docs" or "old" for files you'd rarely want; "" otherwise."""
    return _extra_kind(opt.name, opt.file_name)


@lru_cache(maxsize=50_000)
def _extra_kind(name: str, file_name: str) -> str:
    text = f"{name} {file_name}"
    if _LANG.search(text):
        return "translation"
    if _DOCS.search(text):
        return "docs"
    if _OLDISH.search(name):
        return "old"
    return ""


def _alike(opt: FileOption, files: list[FileOption]) -> set[int]:
    """This file and the same thing in another form (ESL / BSA / loose / texture size)."""
    return {opt.file_id} | {o.file_id for o in siblings(opt, files) + texture_siblings(opt, files)}


def real_choices(pool: list[FileOption], files: list[FileOption]) -> list[FileOption]:
    """The different main files to pick between (forms of the same file count once)."""
    mains = [f for f in pool if f.category == MAIN] or list(pool)
    reps: list[FileOption] = []
    covered: set[int] = set()
    for f in mains:
        if f.file_id in covered:
            continue
        reps.append(f)
        covered |= _alike(f, files)
    return reps


def word_score(opt: FileOption, prefer, avoid) -> int:
    text = f"{opt.name} {opt.file_name}".lower()
    hit = lambda w: re.search(r"(?<![a-z0-9])" + re.escape(w.lower()) + r"(?![a-z0-9])", text)
    return sum(1 for w in prefer if w and hit(w)) - 10 * sum(1 for w in avoid if w and hit(w))


_DULL_WORDS = {"se", "sse", "ae", "le", "v", "ver", "version", "file", "files", "main", "optional", "mod",
               "the", "for", "and", "or", "with", "a", "of", "to", "in", "by", "esp", "esl", "bsa", "loose", "k"}


def _words(name: str) -> set[str]:
    """Words of a file name and the pairs next to each other ("no snow", "version 2")."""
    words = [w for w in re.findall(r"[a-z]+|\d+", (name or "").lower())
             if not re.fullmatch(r"\d+k|\d{3,}", w)]
    pairs = {f"{a} {b}" for a, b in zip(words, words[1:])}
    return {w for w in words if w not in _DULL_WORDS} | pairs


def pick_like(chosen: list[FileOption], all_files: list[FileOption], title: str,
              other_files: list[FileOption], other_title: str) -> list[int]:
    """Your pick for one mod, applied to a similar mod: the file in ``other_files`` whose
    name has the most of the same telling words (e.g. "No Snow", "Desaturated", "Version 2").
    [] when it isn't clear."""
    current_all = [f for f in all_files if f.category in CURRENT]
    if not chosen or len(real_choices(current_all, all_files)) < 2:
        return []
    shared = set.intersection(*[_words(f.name) for f in current_all])
    want = set().union(*[_words(f.name) for f in chosen]) - shared - _words(title)
    if not want:
        return []
    current = [f for f in other_files if f.category in CURRENT and not f.fit.hidden]
    reps = real_choices(current, other_files)
    if len(reps) < 2:
        return []
    scored = sorted(((len(want & _words(r.name)), r) for r in reps), key=lambda t: -t[0])
    if scored[0][0] == 0 or scored[0][0] == scored[1][0]:
        return []
    return prefer_variants(other_files, [scored[0][1].file_id])


def primary_file(files: list[FileOption]) -> FileOption | None:
    current = [f for f in files if f.category in CURRENT]
    if not current:
        return None
    best = min(_rank(f) for f in current)
    current = [f for f in current if _rank(f) == best]  # prefer files for your version
    for pool in (
        [f for f in current if f.is_primary],
        [f for f in current if f.category == MAIN],
        current,
    ):
        if pool:
            return max(pool, key=lambda f: f.uploaded)
    return None


def choose(entry: ListEntry, files: list[FileOption], remembered: list[int] | None = None,
           target: GameTarget | None = None) -> Choice:
    """Pick files for a mod from its list line, a saved earlier choice, or ask.

    With a ``target`` game version, files for other versions are left out
    (when that leaves a single file, there's nothing to ask).
    """
    choice = _choose(entry, files, remembered, target)
    setup = getattr(target, "setup", None) if target is not None else None
    if choice.needs_choice and setup is not None and setup.when_unsure == "default":
        # Automatic never waits. What the list or an earlier pick couldn't settle (a linked file
        # that's gone or for another game version, a name that matches nothing, "ask") is picked
        # by your setup instead, and listed under "Check these".
        from dataclasses import replace
        why = "you asked to choose this one" if entry.rule.mode == "ask" and choice.by != "list" \
            and not entry.rule.match else choice.reason.removesuffix(" - pick its replacement").removesuffix(
                " - check it")
        again = _choose(replace(entry, file_ids=[], rule=Rule()), files, None, target)
        check = "; ".join(dict.fromkeys(x for x in (why, again.check) if x))
        return Choice(again.selected, False, again.reason, check=check, by="setup")
    return choice


def _choose(entry: ListEntry, files: list[FileOption], remembered: list[int] | None,
            target: GameTarget | None) -> Choice:
    annotate(files, target)
    by_id = {f.file_id: f for f in files}
    rule: Rule = entry.rule

    if rule.mode == "skip":
        return Choice([], False, "skipped in the list")

    # 1. Exact files: from the link itself (file_id=, nxm://) or file= in the rule.
    wanted = list(dict.fromkeys(entry.file_ids + rule.file_ids))
    if wanted:
        found = [fid for fid in wanted if fid in by_id]
        missing = [fid for fid in wanted if fid not in by_id]
        wrong_version = [fid for fid in found if by_id[fid].fit.hidden]
        if found and not missing and wrong_version:
            return Choice(found, True, "the list picked a file for another game version - check it", by="list")
        if found and not missing:
            return Choice(found, rule.mode == "ask", "file picked in the list", by="list")
        if found:
            return Choice(found, True, f"file {', '.join(map(str, missing))} isn't on Nexus any more")
        # The linked file was removed (often replaced by a newer version).
        fallback = primary_file(files)
        return Choice([fallback.file_id] if fallback else [], True,
                      "the linked file isn't on Nexus any more - pick its replacement")

    setup = getattr(target, "setup", None) if target is not None else None
    # Automatic never waits: what has no usable default is left out and listed instead.
    listed = setup is not None and setup.when_unsure == "default" and rule.mode == "auto"

    def no_default(reason: str) -> Choice:
        if listed:
            return Choice([], False, "left out - " + reason, check=reason, by="setup")
        return Choice([], True, reason)

    all_current = [f for f in sort_options(files) if f.category in CURRENT]
    if not all_current:
        return no_default("no current files on the Files tab")
    current = [f for f in all_current if not f.fit.hidden]
    hidden = len(all_current) - len(current)
    if not current:
        # Everything looks like it's for another version: never install one on a guess.
        why = f"no file seems to be for your game version ({target.describe() if target else 'your game'})"
        if listed:
            return no_default(why)
        best = primary_file(files)
        return Choice([best.file_id] if best else [], True,
                      f"no file seems to be for {target.describe() if target else 'your game'}")
    note = f" ({hidden} for other game versions left out)" if hidden else ""
    if any(f.category == MAIN for f in all_current) and not any(f.category == MAIN for f in current):
        # Every main file looks like it's for another version: don't quietly take only the extras.
        return no_default("the main file looks like it's for another game version - check it" + note)

    # 2. Name matches, e.g. "| match=2K".
    if rule.match:
        needles = [m.lower() for m in rule.match]
        hits = [f.file_id for f in current
                if any(n in f.name.lower() or n in f.file_name.lower() for n in needles)]
        if hits:
            return Choice(hits, rule.mode == "ask", "matched by name", by="list")
        fallback = primary_file(files)
        return Choice([fallback.file_id] if fallback else [], True,
                      f"no file name has {', '.join(rule.match)!s} in it")

    # 3. A choice the user made on an earlier run.
    if remembered is not None and len(remembered) == 0 and rule.mode in ("auto", "ask"):
        return Choice([], False, "left out by you", by="kept")
    if remembered and (rule.mode == "ask" or (rule.mode == "auto" and len(current) > 1)):
        still_there = [fid for fid in remembered if fid in by_id]
        if still_there and len(still_there) == len(remembered):
            stale = [fid for fid in still_there
                     if by_id[fid].fit.hidden or by_id[fid].category not in CURRENT]
            if not stale:
                return Choice(still_there, rule.mode == "ask", "your earlier choice", by="kept")
            # Picked before, but now for another game version or moved to old files: ask again.
            return Choice(still_there, True, "your earlier pick is for another game version or an "
                                             "old file now - check it")

    if rule.mode == "main":
        mains = [f.file_id for f in current if f.category == MAIN] or [current[0].file_id]
        return Choice(prefer_variants(files, mains), False, "all main files" + note, by="list")
    if rule.mode == "all":
        return Choice(prefer_variants(files, [f.file_id for f in current]), False, "all current files" + note,
                      by="list")

    if setup is not None and rule.mode in ("auto", "ask"):
        picked = _setup_pick(files, current, setup, note)
        if rule.mode == "ask":
            picked.needs_choice = True
        return picked

    best = primary_file(files)
    selected = prefer_variants(files, [best.file_id]) if best else []
    pref = target.texture if target is not None else ""
    if pref and selected:
        sized = prefer_texture(files, selected, pref)
        if sized != selected:
            selected = prefer_variants(files, sized)
        # Only sizes of the same textures to pick from: no need to ask.
        chosen = [by_id[f] for f in selected if f in by_id]
        alike = {f.file_id for c in chosen for f in [c] + texture_siblings(c, files) + siblings(c, files)}
        if (rule.mode == "auto" and chosen and len(current) > 1 and texture_siblings(chosen[0], files)
                and all(f.file_id in alike for f in current)):
            return Choice(selected, False, f"your texture size ({pref})" + note)
    if rule.mode == "primary":
        return Choice(selected, False, "primary file" + note, by="list")
    if rule.mode == "ask":
        return Choice(selected, True, "you asked to choose" + note)
    # auto: ask only when there is a real choice to make.
    if len(current) == 1:
        return Choice(selected, False,
                      "the only file for your game version" + note if hidden else "only one file")
    if target is not None and getattr(target, "smart", False):
        decided = _auto_pick(files, current, selected, target, note)
        if decided is not None:
            return decided
    return Choice(selected, True, f"{len(current)} files to choose from" + note)


# -- picking from My setup ----------------------------------------------------------------------

_LANGUAGE_WORDS = {
    "german": ("german", "deutsch"), "french": ("french", "fran\u00e7ais", "francais"),
    "spanish": ("spanish", "espa\u00f1ol", "espanol"), "italian": ("italian", "italiano"),
    "polish": ("polish", "polski"), "russian": ("russian", "rus"), "portuguese": ("portuguese", "pt-br", "ptbr",
                                                                                 "brazilian"),
    "chinese": ("chinese", "chs", "cht"), "japanese": ("japanese",), "korean": ("korean",),
}
_PART = re.compile(r"\bpart\s*\d+\b|\b\d+\s*of\s*\d+\b", re.I)
_BODY_FILES = re.compile(r"\b(?:skin|body|bodies|face|faces|complexion)\b", re.I)


def _in_language(opt: FileOption, language: str) -> bool:
    text = f"{opt.name} {opt.file_name}".lower()
    return any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", text) for w in _LANGUAGE_WORDS.get(language, ()))


def _as_opt(f: FileOption, default: bool, form: FileOption | None = None) -> "Opt":
    """``form``: the file in the form you'd get it in (your size, ESL, packed)."""
    from .decide import Opt
    form = form or f
    text = f"{form.name} {form.file_name}"
    extra = set()
    sizes = texture_sizes(form)
    if len(sizes) == 1:
        size = next(iter(sizes))
        extra.add(("texture", (f"{size:g}K")))
    if says_light(text):
        extra.add(("esl", "yes"))
    if _archive(text):
        extra.add(("archive", _archive(text)))
    return Opt(f.file_id, form.name, default, frozenset(extra))


_ADDON = re.compile(r"\b(?:patch(?:es)?|add-?ons?|body ?slide|hotfix(?:es)?)\b", re.I)
_OPTIONAL = re.compile(r"\boptional\b", re.I)
_TRANSLATES = re.compile(r"\b(?:translation|translated|traduction|traducci[o\u00f3]n|[u\u00fc]bersetzung|"
                         r"locali[sz]ation|strings?)\b", re.I)


_PATCH_NAME = re.compile(r"\b(?:patch(?:es)?|add-?ons?)\b", re.I)
_UPDATE_NAME = re.compile(r"\b(?:update|hot ?fix(?:es)?|v?\d+(?:\.\d+)+)\b", re.I)
_FOR_USERS = re.compile(r"\bfor [\w' -]{2,40} users\b", re.I)


def _FOR_ANOTHER_MOD(name: str) -> bool:
    """An "update" that is really a patch for some other mod ("... Blue Palace Terrace Renewed
    Patch", "... for LOTD Users"), not a newer piece of this one ("Patch 1.2", "Hotfix")."""
    words = _PATCH_NAME.sub(" ", _UPDATE_NAME.sub(" ", name))
    return bool(_FOR_USERS.search(name) or (_PATCH_NAME.search(name) and re.search(r"[A-Za-z]{3}", words)
                                             and not _UPDATE_NAME.search(name)))


def _brand(files: list[FileOption]) -> frozenset:
    """Words most of a page's files share, whatever they are ("Skyland ..."): a file without
    them isn't another thing for it."""
    from .decide import thing
    names = {thing(f.name) for f in files}
    words = [w for name in names for w in set(name.split())]
    return frozenset(w for w in set(words) if words.count(w) >= 3 and words.count(w) * 2 > len(names))


_UPDATE_WORDS = {"update", "updated", "hotfix", "hot", "fix", "fixes", "patch", "for", "only", "new", "sse", "se", "ae"}


def _telling(f: FileOption) -> set[str]:
    """The words of a file's name that tell it from the others: "green", "4k", "esl"."""
    words = re.findall(r"[^\W\d_]{2,}", _RES_PX.sub(" ", _RES_K.sub(" ", f.name.lower())))
    return {w for w in words if w not in _UPDATE_WORDS and w not in _DULL_WORDS} \
        | {f"{size:g}k" for size in texture_sizes(f)} | ({"esl"} if says_light(f.name) else set())


def _updates_for(updates: list[FileOption], picked: list[FileOption], mains: list[FileOption],
                 texture: str, loose: bool) -> list[FileOption]:
    """Of a mod's update files, the ones for the main file you have: not "Foo Blue Update" with
    Foo Green, and one size of "Foo 2K Hotfix" / "Foo 4K Hotfix"."""
    from .decide import thing
    ours = set().union(*[_telling(f) for f in picked])
    others = [_telling(f) for f in mains if f not in picked]
    # Another main file's: it has all the words that tell that one from yours, and none the other way.
    left = [f for f in updates if not any(words - ours and words - ours <= _telling(f) and not _telling(f) & (ours - words)
                                          for words in others)]

    light = any(says_light(f"{f.name} {f.file_name}") for f in picked)
    packing = next((a for a in (_archive(f"{f.name} {f.file_name}") for f in picked) if a), "loose" if loose else "packed")
    own_size = next((min(sizes) for sizes in map(texture_sizes, picked) if len(sizes) == 1), None)
    size = own_size or parse_texture(texture)
    alike: dict[str, list[FileOption]] = {}
    for f in left:
        alike.setdefault(re.sub(r"(?<=[a-z])\d+", "", thing(f.name)), []).append(f)     # ("Mortar 8K", "Mortar01 4K")
    drop = []
    for group in alike.values():
        sized = [f for f in group if texture_sizes(f)]
        if len({texture_sizes(f) for f in sized}) > 1:
            near = min((texture_fit(texture_sizes(f), size) for f in sized)) if size else None
            drop += [f for f in sized if (texture_fit(texture_sizes(f), size) != near if size
                                          else texture_sizes(f) != texture_sizes(sized[0]))]
        for says, want in ((lambda f: says_light(f.name), light), (lambda f: _archive(f.name) or packing, packing)):
            if len({says(f) for f in group}) > 1:
                drop += [f for f in group if says(f) != want]
    return [f for f in left if f not in drop]


def goes_with_pick(part: FileOption, main: FileOption, target: GameTarget | None) -> bool:
    """Whether a file that belongs to a picked one (a hotfix, an update) is for you too."""
    from .decide import goes_with
    from .setup import recognise
    setup = getattr(target, "setup", None)
    if setup is None:
        return True
    return not (setup.updates == "off" and part.category == UPDATE) and not _FOR_ANOTHER_MOD(part.name) \
        and goes_with(_as_opt(part, False), setup, frozenset(recognise(main.name)))


def _size(f: FileOption) -> int:
    return f.size_bytes or (f.size_kb or 0) * 1024


def _names(files, limit: int = 3) -> str:
    names = [f.name for f in files]
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def _setup_pick(files: list[FileOption], current: list[FileOption], setup, note: str) -> Choice:
    """A mod's files from the player's answers (My setup). Never returns nothing without saying
    why: what it can't tell takes the author's default and comes back with ``check`` set."""
    from dataclasses import replace
    from .decide import Decision, Opt, decide_each, decide_one, goes_with, label
    from .setup import recognise

    # Bodies and faces may have their own texture size.
    texture = setup.texture
    if setup.body_texture and any(_BODY_FILES.search(f.name) or any(k in ("female_body", "male_body")
                                                                    for k, _ in recognise(f.name)) for f in current):
        texture = setup.body_texture
    answers = replace(setup, texture=texture)
    loose = setup.archive == "loose"
    by_id = {f.file_id: f for f in files}
    alike = {}

    def same(f: FileOption) -> set[int]:          # the file in its other forms (worked out once)
        if f.file_id not in alike:
            alike[f.file_id] = _alike(f, files)
        return alike[f.file_id]

    def choices(pool: list[FileOption]) -> list[FileOption]:
        reps, covered = [], set()
        for f in pool:
            if f.file_id not in covered:
                reps.append(f)
                covered |= same(f)
        return reps

    def formed(fid: int) -> list[int]:           # a file in your size, ESL and packed or loose
        return prefer_variants(files, prefer_texture(files, [fid], texture), loose)

    checks: list[str] = []
    reasons: list[str] = []

    # 1. What's left off without asking: translations (unless it's your language), readmes and
    #    sources, old / beta / test files. A main file is never dropped for a word in its name
    #    when it's the author's main file (not just the newest one), or the only kind there is
    #    ("Legacy of the Dragonborn", "Japanese Kimono", "... BETA").
    kind = {f.file_id: extra_kind(f) for f in current}
    speaks = setup.language not in ("", "english")

    def own(f: FileOption) -> bool:
        return speaks and kind[f.file_id] == "translation" and _in_language(f, setup.language)

    def off(f: FileOption) -> bool:
        k = kind[f.file_id]
        return (k == "translation" and setup.language != "") or (k == "docs" and setup.optional_files == "off") \
            or (k == "old" and setup.old_files == "off")

    first = primary_file(current)
    plain_mains = [f for f in current if f.category == MAIN and not off(f)]
    own_extras = [f for f in current if f.category != MAIN and own(f)]
    pool = [f for f in current if f not in own_extras
            and (not off(f) or (f.category == MAIN and (not plain_mains or own(f) or (
                f is first and (f.is_primary or f.fit.status == "ok" or kind[f.file_id] != "old")))))]
    if not pool:
        pool = [f for f in current if f not in own_extras] or list(current)

    # 2. The main file: one of the different main files (forms of one file count once).
    mains = [f for f in pool if f.category == MAIN]
    primary = primary_file(pool) or pool[0]
    alternatives = choices(mains or pool)
    if primary not in alternatives:      # the primary is a form of one of them: that one is the default
        primary = next((a for a in alternatives if primary.file_id in same(a)), alternatives[0])

    #    A main file in your language: instead of the original when it's a whole file, with it
    #    when it's only the translated part.
    own_with = []
    theirs = [a for a in alternatives if own(a)]
    if theirs and len(theirs) < len(alternatives):
        whole = [a for a in theirs if not _TRANSLATES.search(a.name) and _size(a) * 2 >= _size(primary)]
        own_with = [a for a in theirs if a not in whole]
        if whole:
            alternatives = whole
            primary = whole[0]
            reasons.append(f"{setup.language.capitalize()} (your language)")
        else:
            alternatives = [a for a in alternatives if a not in theirs]
            if primary not in alternatives:
                primary = alternatives[0]

    #    A second main file that is an add-on to the first ("... Bodyslide Patches") goes with
    #    it when it's for you; it is never taken instead of it.
    #    So is one named "Optional ...", whatever section it is in.
    #    A mod in numbered parts is its parts; its other main files go with them the same way.
    needed = [a for a in alternatives if a.category == MAIN and not _OPTIONAL.search(a.name)]
    if needed and primary not in needed and _OPTIONAL.search(primary.name):
        primary = next((a for a in needed if a.is_primary), needed[0])
    named_main = [a for a in needed if re.search(r"\bmain\b", a.name, re.I)]
    if len(named_main) == 1 and not any(f.is_primary for f in mains) and _rank(named_main[0]) <= _rank(primary):
        primary = named_main[0]          # the author marked none: the newest one is no better guess
    parts = [a for a in alternatives if a.category == MAIN and _PART.search(a.name)]
    if len(parts) >= 2:
        addons = [a for a in alternatives if a.category == MAIN and a not in parts]
        if primary not in parts:
            primary = parts[0]
    else:
        parts = []
        addons = [a for a in alternatives if a is not primary and a.category == MAIN and (
                  _ADDON.search(a.name) and not _ADDON.search(primary.name)
                  or _OPTIONAL.search(a.name) and not _OPTIONAL.search(primary.name))]
    #    So is one that is only a piece of another ("Foo ESL" with just the plugin).
    same_name = [a for a in alternatives if a.category == MAIN and variant_key(a) == variant_key(primary)]
    if not parts and _is_variant_kind(primary) and same_name:
        primary = max([primary] + [a for a in same_name if _whole_and_part(a, primary)], key=_size)
    addons += [a for a in same_name if a not in addons and a is not primary and _is_variant_kind(a)
               and _size(a) < _size(primary)]
    alternatives = [a for a in alternatives if a not in addons]

    if parts:
        # "Part 1", "Part 2"...: one mod in pieces, not a choice - unless there are pieces for
        # different bodies ("CBBE Part 1", "UNP Part 1"): then one set of them.
        says = {a.file_id: recognise(a.name) for a in parts}
        splits = {k for k in {k for pairs in says.values() for k, _ in pairs}
                  if len({frozenset(v for kk, v in pairs if kk == k) for pairs in says.values()} - {frozenset()}) > 1}
        sets: dict[frozenset, list[FileOption]] = {}
        for a in parts:
            sets.setdefault(frozenset(p for p in says[a.file_id] if p[0] in splits), []).append(a)
        if len(sets) == 1:
            decision = Decision([a.file_id for a in parts], True, f"all {len(parts)} parts")
        else:
            groups = list(sets.values())
            one = decide_one([Opt(i, _PART.sub(" ", g[0].name).strip(" -_()") or g[0].name, primary in g)
                              for i, g in enumerate(groups)], answers)
            decision = Decision([a.file_id for a in groups[one.picked[0]]], one.certain, one.reason, one.passed_over)
    else:
        ends_as: dict[int, FileOption] = {}         # two that come down to the same file are one
        for a in sorted(alternatives, key=lambda a: a is not primary):
            ends_as.setdefault(formed(a.file_id)[0], a)
        alternatives = [a for a in alternatives if a in ends_as.values()]
        decision = decide_one([_as_opt(a, a is primary, by_id[fid]) for a in alternatives
                               for fid, rep in ends_as.items() if rep is a], answers, _brand(current))
    main = by_id[decision.picked[0]]
    selected = []
    for fid in decision.picked:
        selected += formed(fid)
    sized = [by_id[fid] for fid in selected if fid not in decision.picked]
    by_size = bool(texture and sized and any(texture_siblings(f, files) or texture_sizes(f) != texture_sizes(main) for f in sized))
    taken = set()
    for fid in selected + [main.file_id]:
        taken |= same(by_id[fid])
    for a in alternatives:
        taken |= same(a)                 # the other main files are alternatives, not extras

    # 3. Optional and misc files, each on its own merits.
    if decision.certain and decision.reason not in ("the only one",):
        reasons.insert(0, decision.reason)
    if texture and (by_size or any(len(texture_sizes(by_id[f])) == 1 and texture_siblings(by_id[f], files)
                                   and f"{next(iter(texture_sizes(by_id[f]))):g}K" == texture for f in selected)):
        if label("texture", texture) not in " ".join(reasons):
            reasons.append(label("texture", texture))
    main_says = frozenset(recognise(main.name) | _as_opt(main, False).extra)
    extras = [f for f in pool if f.file_id not in taken and f.category in (OPTIONAL, MISC)] if mains else []
    for group, is_main in ((extras, False), (addons, True)):
        if not group:
            continue
        each = decide_each([_as_opt(r, False) for r in choices(group)], answers, default_on=lambda o: False,
                           already=main_says)
        for fid in each.picked:
            selected += formed(fid)
        if each.reason:
            reasons.append(each.reason)
        if is_main and each.passed_over:
            checks.append("also a main file, not taken: " + ", ".join(each.passed_over[:3]))
    left_off = [f for f in current if f.category in (OPTIONAL, MISC) and f.file_id not in selected
                and f not in own_extras]

    selected = list(dict.fromkeys(prefer_variants(files, selected, loose)))

    # 4. Update files newer than the main file, when they're for what was picked.
    if setup.updates == "take":
        picked_main = by_id[selected[0]] if selected else main
        newer = [f for f in pool if f.category == UPDATE and f.uploaded > picked_main.uploaded
                 and f.file_id not in selected and not _FOR_ANOTHER_MOD(f.name)
                 and goes_with(_as_opt(f, False), answers, main_says)]
        newer = _updates_for(newer, [by_id[fid] for fid in selected], [f for f in current if f.category == MAIN],
                             texture, loose)
        # Several that only say they need the main file ("Foo Red", "Foo Blue"): one of them.
        pieces = [f for f in newer if only_part(f) and not _UPDATE_NAME.search(f.name)]
        if len(choices(pieces)) > 1:
            one = decide_one([_as_opt(f, f.is_primary) for f in choices(pieces)], answers)
            newer = [f for f in newer if f not in pieces or f.file_id in one.picked]
            if not one.certain:
                checks.append(one.reason.removeprefix("author's default - "))
        selected += [f.file_id for f in newer]

    # 5. Files in your language: the one there is; several to pick from are yours to choose.
    selected += prefer_variants(files, [f.file_id for f in own_with], loose)
    theirs = choices(own_extras)
    if len(theirs) == 1 or (theirs and own_with):
        selected += prefer_variants(files, [f.file_id for f in theirs[:1]], loose)
    elif theirs:
        checks.append(f"your language: {len(theirs)} {setup.language.capitalize()} files to choose from "
                      f"({_names(theirs)})")
    if (own_with or len(theirs) == 1) and not any("your language" in r for r in reasons):
        reasons.append(f"{setup.language.capitalize()} (your language)")
    selected = list(dict.fromkeys(selected))
    checks += [f"{by_id[fid].name}: {by_id[fid].fit.note or 'its name can be read as for another game version'}"
               for fid in selected if by_id[fid].fit.unsure]

    why = "; ".join(dict.fromkeys(r for r in reasons if r)) or \
        ("only one main file" if len(alternatives) == 1 else "picked by your setup")
    if decision.certain and not checks:
        if left_off and len(alternatives) == 1 and not reasons:
            why += f" - {len(left_off)} optional file(s) left off"
        return Choice(selected, False, why + note, by="setup")
    if not decision.certain:
        # The Status column reads "? <what to check> · author's default".
        check = decision.reason.removeprefix("author's default - ")
        if len(decision.passed_over) > 1 and "more)" not in check:
            check += " - not taken: " + ", ".join(decision.passed_over[:3]) + \
                (f" and {len(decision.passed_over) - 3} more" if len(decision.passed_over) > 3 else "")
        checks.insert(0, check)
        why = "author's default"
    return Choice(selected, setup.when_unsure == "ask", why + note, check="; ".join(checks), by="setup")


def _auto_pick(files, current, selected, target, note) -> "Choice | None":
    """Your auto-pick settings: leave extras off, follow your word preferences, and only ask
    when there are several different main files. None = ask as usual."""
    by_id = {f.file_id: f for f in files}
    pool = list(current)
    left_off = ""
    if target.skip_extras:
        extras = [f for f in current if extra_kind(f)]
        if extras and len(extras) < len(current):
            pool = [f for f in current if f not in extras]
            kinds = sorted({extra_kind(f) for f in extras})
            left_off = f" ({len(extras)} {'/'.join(k + 's' if k != 'old' else 'old files' for k in kinds)} left off)"
            selected[:] = [fid for fid in selected if by_id.get(fid) not in extras] or \
                prefer_variants(files, [real_choices(pool, files)[0].file_id])
    reps = real_choices(pool, files)
    if len(reps) > 1 and (target.prefer or target.avoid):
        scored = sorted(((word_score(r, target.prefer, target.avoid), r) for r in reps),
                        key=lambda t: -t[0])
        if scored[0][0] > scored[1][0] and scored[0][0] >= 0:
            best = scored[0][1]
            pick = prefer_variants(files, prefer_texture(files, [best.file_id], target.texture))
            words = [w for w in target.prefer if word_score(best, [w], [])] or ["not " + w for w in target.avoid]
            selected[:] = pick
            reps = [best]
            if not target.only_real_choices:
                return Choice(pick, True, f"picked by your words ({', '.join(words[:3])})" + note)
            return Choice(pick, False, f"picked by your words ({', '.join(words[:3])})" + left_off + note)
    if len(reps) == 1 and target.only_real_choices:
        others = [f for f in pool if f.file_id not in _alike(reps[0], files)]
        why = "only one main file" + (f" - {len(others)} optional file(s) left off" if others else "")
        return Choice(selected, False, why + left_off + note)
    if len(pool) < len(current) and len(pool) == 1:
        return Choice(selected, False, "only one file" + left_off + note)
    return None
