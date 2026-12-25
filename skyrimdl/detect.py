"""Answers for My setup that can be worked out instead of asked: the Creation Club content you
own, the body and graphics mods already in your list, your screen's shape, your language."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .setup import CHOICES, Setup

#: The four Creation Club mods everyone has since 1.6 (Fishing, Survival Mode, Rare Curios,
#: Saints & Seducers).
FREE_CC = {"ccbgssse001-fish", "ccqdrsse001-survivalmode", "ccbgssse037-curios", "ccbgssse025-advdsgs"}
ALL_CC_AT_LEAST = 70   # the Anniversary upgrade adds 74

# Nexus mod IDs (Skyrim Special Edition) that answer a question by being in the list.
FEMALE_BODIES = {198: "cbbe", 30174: "3ba", 31126: "bhunp"}
MALE_BODIES = {46311: "himbo"}
CBPC, SMP = {21224}, {57339, 30872}
BODYSLIDE = {201}
ENB_MODS, CS_MODS = {23174, 22574, 21980}, {86492}

_LANGUAGES = {"de": "german", "german": "german", "fr": "french", "french": "french", "es": "spanish",
              "spanish": "spanish", "it": "italian", "italian": "italian", "pl": "polish", "polish": "polish",
              "ru": "russian", "russian": "russian", "pt": "portuguese", "portuguese": "portuguese",
              "zh": "chinese", "chinese": "chinese", "ja": "japanese", "japanese": "japanese",
              "ko": "korean", "korean": "korean", "en": "english", "english": "english"}
_ASPECTS = {"16:9": 16 / 9, "16:10": 16 / 10, "21:9": 21.5 / 9, "32:9": 32 / 9}


def detect(plans, game_dir: Path | None, screen: tuple[int, int] | None, locale_name: str) -> dict[str, str]:
    """field -> value, for what can be known. A question with two possible answers (two body
    mods in the list) is left out, to be asked."""
    found: dict[str, str] = {}
    if game_dir is not None:
        try:
            names = {p.stem.lower() for p in (Path(game_dir) / "Data").iterdir()
                     if p.name.lower().startswith("cc") and p.suffix.lower() in (".esm", ".esl")}
        except OSError:
            names = None
        if names is not None:
            if len(names) >= ALL_CC_AT_LEAST:
                found["cc_content"] = "all"
            elif names & FREE_CC:
                found["cc_content"] = "free"
            else:
                found["cc_content"] = "none"

    ids = {p.entry.mod_id for p in plans if not getattr(p, "error", None)}
    for field, table in (("female_body", FEMALE_BODIES), ("male_body", MALE_BODIES)):
        have = {value for mod_id, value in table.items() if mod_id in ids}
        if have == {"cbbe", "3ba"}:
            have = {"3ba"}             # 3BA is built on CBBE
        if len(have) == 1:
            found[field] = have.pop()
    cbpc, smp = bool(ids & CBPC), bool(ids & SMP)
    if cbpc or smp:
        found["physics"] = "both" if cbpc and smp else "cbpc" if cbpc else "smp"
    if ids & BODYSLIDE:
        found["bodyslide"] = "yes"
    enb, cs = bool(ids & ENB_MODS), bool(ids & CS_MODS)
    if enb != cs:
        found["post"] = "enb" if enb else "cs"

    if screen and screen[0] > 0 and screen[1] > 0:
        ratio = screen[0] / screen[1]
        found["aspect"] = min(_ASPECTS, key=lambda name: abs(_ASPECTS[name] - ratio))

    word = (locale_name or "").replace("-", "_").split("_")[0].split(".")[0].strip().lower()
    if word in _LANGUAGES:
        found["language"] = _LANGUAGES[word]
    return found


def fill(setup: Setup, found: dict[str, str], first: bool = False) -> Setup:
    """Put detected answers into the questions still at "No preference" (and refresh ones
    that were detected before). What the player answered is never touched. A question that
    starts with an answer rather than "No preference" (language: English only) is only
    filled the ``first`` time, before the player has saved My setup."""
    out = replace(setup, detected=list(setup.detected))
    for name, value in found.items():
        if name not in CHOICES or value not in {v for v, _ in CHOICES[name]}:
            continue
        current = getattr(out, name)
        default = getattr(Setup(), name)
        open_ = current == "" or (first and current == default)
        if (open_ and name not in out.detected) or name in out.detected:
            if current != value or name not in out.detected:
                setattr(out, name, value)
            if name not in out.detected:
                out.detected.append(name)
    return out
