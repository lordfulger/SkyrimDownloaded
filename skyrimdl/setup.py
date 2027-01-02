"""My setup: the player's answers, and recognising what a mod's option *is*.

A file on a mod's Files tab ("Armor - CBBE 3BA 2K") or an option in a mod's installer says,
in the author's own words, which body, which graphics set-up, which screen it is for.
``recognise`` turns those words into (kind, value) pairs; ``wanted`` turns the player's
answers into the values that fit them.

This module imports nothing else from the app: the MO2 add-on carries a copy of it.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields

NO_PREFERENCE = ("", "No preference")

#: What each question may be answered with: field -> [(stored value, what the player sees)].
CHOICES: dict[str, list[tuple[str, str]]] = {
    "cc_content": [NO_PREFERENCE, ("all", "All of it (Anniversary upgrade)"), ("free", "Only the four free ones"),
                   ("none", "None")],
    "aspect": [NO_PREFERENCE, ("16:9", "16:9 (most screens)"), ("16:10", "16:10"), ("21:9", "21:9 ultrawide"),
               ("32:9", "32:9 super ultrawide")],
    "fps": [NO_PREFERENCE, ("60", "60 fps"), ("high", "Higher than 60")],
    "texture": [NO_PREFERENCE, ("1K", "1K"), ("2K", "2K"), ("4K", "4K"), ("8K", "8K")],
    "body_texture": [NO_PREFERENCE, ("1K", "1K"), ("2K", "2K"), ("4K", "4K"),
                     ("8K", "8K")],
    "quality": [NO_PREFERENCE, ("performance", "Performance (lighter files)"), ("quality", "Quality (best looking)")],
    "female_body": [NO_PREFERENCE, ("vanilla", "Vanilla"), ("cbbe", "CBBE"), ("3ba", "CBBE 3BA (3BBB)"),
                    ("bhunp", "BHUNP"), ("unp", "UNP family")],
    "male_body": [NO_PREFERENCE, ("vanilla", "Vanilla"), ("himbo", "HIMBO"), ("sos", "SOS")],
    "physics": [NO_PREFERENCE, ("none", "None"), ("cbpc", "CBPC"), ("smp", "SMP (HDT-SMP / FSMP)"),
                ("both", "CBPC and SMP")],
    "bodyslide": [NO_PREFERENCE, ("yes", "Yes, get BodySlide files"), ("no", "No")],
    "nudity": [NO_PREFERENCE, ("never", "Never nude (underwear)"), ("allowed", "Nude versions are fine")],
    "post": [NO_PREFERENCE, ("enb", "ENB"), ("cs", "Community Shaders"), ("none", "Neither")],
    "parallax": [NO_PREFERENCE, ("yes", "Yes"), ("no", "No")],
    "complex_material": [NO_PREFERENCE, ("yes", "Yes"), ("no", "No")],
    "pbr": [NO_PREFERENCE, ("yes", "Yes"), ("no", "No")],
    "esl": [NO_PREFERENCE, ("yes", "Prefer ESL-flagged plugins")],
    "archive": [NO_PREFERENCE, ("packed", "Packed (BSA)"), ("loose", "Loose files")],
    "language": [NO_PREFERENCE, ("english", "English only"), ("german", "German"), ("french", "French"),
                 ("spanish", "Spanish"), ("italian", "Italian"), ("polish", "Polish"), ("russian", "Russian"),
                 ("portuguese", "Portuguese"), ("chinese", "Chinese"), ("japanese", "Japanese"),
                 ("korean", "Korean")],
    "controls": [NO_PREFERENCE, ("keyboard", "Keyboard and mouse"), ("controller", "Controller"), ("both", "Both")],
    "optional_files": [NO_PREFERENCE, ("off", "Leave optional files off")],
    "updates": [NO_PREFERENCE, ("take", "Take update files newer than the main file"), ("off", "Leave them off")],
    "old_files": [NO_PREFERENCE, ("off", "Leave old, beta and test files off")],
}

#: Not questions with a drop-down: switches, and what the method sets.
_OTHER = {"when_unsure": ("default", "ask")}


@dataclass
class Setup:
    """How this player wants their game. ``""`` is "No preference": the mod's default."""

    cc_content: str = ""
    aspect: str = ""
    fps: str = ""
    texture: str = ""
    body_texture: str = ""
    quality: str = ""
    female_body: str = ""
    male_body: str = ""
    physics: str = ""
    bodyslide: str = ""
    nudity: str = ""
    post: str = ""
    parallax: str = ""
    complex_material: str = ""
    pbr: str = ""
    esl: str = "yes"
    archive: str = "packed"
    language: str = "english"
    controls: str = ""
    optional_files: str = "off"
    updates: str = "take"
    old_files: str = "off"
    tick_patches: bool = True
    add_required: bool = True
    when_unsure: str = "default"   # set by the method (Assisted asks, Automatic doesn't), not asked
    detected: list = field(default_factory=list)   # the fields filled in by detection

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "Setup":
        """Answers saved earlier - or by a newer or older version: what isn't known is dropped."""
        out = cls()
        if not isinstance(data, dict):
            return out
        for f in fields(cls):
            if f.name not in data:
                continue
            value = data[f.name]
            if f.name in CHOICES:
                if isinstance(value, str) and value in {v for v, _ in CHOICES[f.name]}:
                    setattr(out, f.name, value)
            elif f.name in _OTHER:
                if isinstance(value, str) and value in _OTHER[f.name]:
                    setattr(out, f.name, value)
            elif f.name == "detected":
                out.detected = [str(x) for x in value if isinstance(x, str)] if isinstance(value, list) else []
            elif isinstance(value, bool):
                setattr(out, f.name, value)
        return out


# -- recognising what an option is ---------------------------------------------------------

#: kind -> value -> the ways mod authors write it. Matched as whole words, any letter case,
#: unless a form is in CASE_SENSITIVE. Spaces in a form also match "-", "_" or nothing.
KINDS: dict[str, dict[str, list[str]]] = {
    "cc": {
        "yes": ["Creation Club", "CC", "CC content", "Anniversary Edition content", "AE content", "AE CC"],
    },
    "female_body": {
        "3ba": ["3BA", "3BBB", "CBBE 3BA", "3BAv2"],
        "cbbe": ["CBBE", "CBBE SE", "CBBE SSE", "Caliente"],
        "bhunp": ["BHUNP", "UUNP Next", "BH UNP"],
        "unp": ["UNP", "UNPB", "UUNP", "UNPCM", "7B", "7BO", "SeveNBase"],
        "vanilla": ["vanilla body", "vanilla bodies", "vanilla female", "vanilla shape"],
    },
    "male_body": {
        "himbo": ["HIMBO"],
        "sos": ["SOS", "Schlongs", "Schlongs of Skyrim"],
        "vanilla": ["vanilla male"],
    },
    "physics": {
        "smp": ["SMP", "HDT SMP", "hdtSMP", "FSMP", "HDT"],
        "cbpc": ["CBPC"],
        "none": ["no physics", "non physics", "without physics", "no SMP", "no hdtSMP", "no HDT", "non SMP",
                 "without SMP"],
    },
    "bodyslide": {
        "yes": ["BodySlide", "Body Slide", "BS files", "BodySlides"],
    },
    "nudity": {
        "never": ["never nude", "nevernude", "underwear", "SFW", "non nude"],
        "allowed": ["nude", "NSFW"],
    },
    "post": {
        "enb": ["ENB", "ENB Light", "ENBL", "for ENB"],
        "cs": ["Community Shaders", "CS version", "CS patch", "CS compatible", "for CS", "CS only"],
        "none": ["no ENB", "non ENB", "without ENB", "ENB less", "ENBless", "vanilla lighting"],
    },
    "surface": {
        "parallax": ["Parallax"],
        "complex": ["Complex Material", "Complex Materials", "CM"],
        "pbr": ["PBR", "True PBR"],
        "plain": ["no parallax", "non parallax", "without parallax"],
        "no_pbr": ["no PBR", "non PBR", "without PBR"],
    },
    "aspect": {
        "16:9": ["16:9", "16x9", "1920x1080", "2560x1440", "3840x2160"],
        "16:10": ["16:10", "16x10", "1920x1200", "2560x1600"],
        "21:9": ["21:9", "21x9", "ultrawide", "ultra wide", "ultra widescreen", "2560x1080", "3440x1440"],
        "32:9": ["32:9", "32x9", "super ultrawide", "5120x1440", "3840x1080"],
    },
    "fps": {
        "60": ["60 fps", "60fps"],
        "high": ["120 fps", "120fps", "144 fps", "144fps", "high fps", "uncapped"],
    },
    "controls": {
        "controller": ["gamepad", "game pad", "controller version", "controller layout", "controller support",
                       "for controller", "for controllers", "xbox", "dualshock", "dualsense"],
        "keyboard": ["keyboard", "KBM", "mouse and keyboard", "keyboard and mouse"],
    },
    "quality": {
        "performance": ["performance", "performance version", "lite", "light version", "low end", "potato",
                        "low res"],
        "quality": ["quality version", "high quality", "HQ", "ultra", "ultra quality", "high res", "full quality"],
    },
}

#: Forms that mean something else unless written exactly like this.
CASE_SENSITIVE = {"SOS", "CM", "HQ", "HDT", "ENB", "ENBL", "SFW", "7B", "CC"}
#: A value that cancels another when both match the same spot ("Non-ENB" is not "ENB").
_NEGATES = [(("post", "none"), ("post", "enb")), (("physics", "none"), ("physics", "smp")),
            (("surface", "plain"), ("surface", "parallax")), (("surface", "no_pbr"), ("surface", "pbr")),
            (("nudity", "never"), ("nudity", "allowed"))]
_SEP = r"[\s\-_.]*"


def _pattern(form: str, case_sensitive: bool) -> re.Pattern:
    ratio = re.fullmatch(r"(\d+)[:x](\d+)", form)
    if ratio:  # "16:9" is also written 16x9, 16-9, 16_9, 16/9; "1920x1080" also 1920 x 1080
        body = ratio.group(1) + r"\s*[:x\-_/]\s*" + ratio.group(2)
    else:
        body = _SEP.join(re.escape(part) for part in re.split(r"[\s\-]+", form.strip()) if part)
    if form == "ultra":
        body += r"(?![\s\-_]*wide)"       # "Ultra Widescreen" is a screen shape, not a quality
    if form == "CC":
        body += r"(?!')"                  # "CC's HQ Mines" is an author's name
    # A whole word: not glued to a letter or digit ("Elite" is not "lite"; "unpacked" is not "UNP").
    # And not "not lite".
    return re.compile(r"(?<![A-Za-z0-9])(?<!not )(?<!not-)" + body + r"(?![A-Za-z0-9])",
                      0 if case_sensitive else re.I)


#: (kind, value, pattern, a part of it that a name must have: looking for that first is much faster)
_COMPILED: list[tuple[str, str, re.Pattern, str]] = [
    (kind, value, _pattern(form, form in CASE_SENSITIVE), max(re.split(r"[\s\-:x]+", form.lower()), key=len))
    for kind, values in KINDS.items() for value, forms in values.items() for form in forms
]
# "SoS - The Wilds" / "Sounds of Skyrim" is a sound mod, not the body.
_SOUNDS_OF_SKYRIM = re.compile(r"sounds of skyrim|\bSoS\s+-\s", re.I)
# "Quality World Map", "Controller for X": a mod's own name, not a variant of it.
_NOT_A_VARIANT = re.compile(r"\bquality world map\b", re.I)


_SEEN: dict[str, frozenset] = {}


def recognise(text: str) -> frozenset:
    """The (kind, value) pairs a file name or option name states. Empty when it says nothing."""
    if not text:
        return frozenset()
    if text in _SEEN:
        return _SEEN[text]
    if len(_SEEN) > 50000:
        _SEEN.clear()
    result = _SEEN[text] = _recognise(text)
    return result


def _recognise(text: str) -> frozenset:
    found: set[tuple[str, str]] = set()
    spots: dict[tuple[str, str], list[tuple[int, int]]] = {}
    lower = text.lower()
    for kind, value, pattern, part in _COMPILED:
        if part not in lower:
            continue
        for m in pattern.finditer(text):
            found.add((kind, value))
            spots.setdefault((kind, value), []).append(m.span())
    if ("male_body", "sos") in found and _SOUNDS_OF_SKYRIM.search(text):
        found.discard(("male_body", "sos"))
    # "Male Body - Vanilla Body": the vanilla body of whichever sex the name says.
    if ("female_body", "vanilla") in found and re.search(r"(?<![A-Za-z])males?(?![A-Za-z])|\bmen\b", text, re.I) \
            and not re.search(r"female|women", text, re.I):
        found.discard(("female_body", "vanilla"))
        found.add(("male_body", "vanilla"))
    if _NOT_A_VARIANT.search(text):
        found = {p for p in found if p[0] != "quality"}
    # "Non-ENB": the "no" form covers the bare word at the same spot, so only the "no" counts.
    # ("No ENB Light" too: every place the word stands is part of a "no".)
    for negative, positive in _NEGATES:
        if negative in found and positive in found:
            covered = all(any(s < b and a < e for a, b in spots[negative]) for s, e in spots[positive])
            if covered:
                found.discard(positive)
    # "CBBE 3BA" is 3BA; plain CBBE only counts when it's named apart from it ("3BA-CBBE", "CBBE and 3BA").
    if ("female_body", "3ba") in found and ("female_body", "cbbe") in found:
        apart = any(not any(a <= s and e <= b for a, b in spots[("female_body", "3ba")])
                    and not re.match(r"[\s\-_.]*3B", text[e:e + 4], re.I)
                    for s, e in spots[("female_body", "cbbe")])
        if not apart:
            found.discard(("female_body", "cbbe"))
    # "BHUNP" contains no separate "UNP"; "BHUNP-UNP" does (whole-word matching already handles it).
    return frozenset(found)


def wanted(setup: Setup) -> dict[str, tuple]:
    """For each kind the player answered: the values that fit, the best first."""
    out: dict[str, tuple] = {}
    if setup.cc_content == "all":
        out["cc"] = ("yes",)
    elif setup.cc_content == "none":
        out["cc"] = ()                   # nothing fits: files for Creation Club content are left off
    if setup.female_body:
        out["female_body"] = ("3ba", "cbbe") if setup.female_body == "3ba" else (setup.female_body,)
    if setup.male_body:
        out["male_body"] = (setup.male_body,)
    if setup.physics:
        out["physics"] = ("cbpc", "smp") if setup.physics == "both" else (setup.physics,)
    if setup.bodyslide == "yes":
        out["bodyslide"] = ("yes",)
    elif setup.bodyslide == "no":
        out["bodyslide"] = ()            # nothing fits: BodySlide files are left off
    if setup.nudity:
        out["nudity"] = (setup.nudity,)
    if setup.post:
        out["post"] = (setup.post,)
    # Parallax, complex material, PBR: three questions, one kind. A "yes" fits its files, a
    # "no" fits the files that say they're without it; an unanswered one is neither (neutral()).
    asked = (("parallax", setup.parallax, "plain"), ("complex", setup.complex_material, ""),
             ("pbr", setup.pbr, "no_pbr"))
    if any(answer for _, answer, _ in asked):
        out["surface"] = tuple(name for name, answer, _ in asked if answer == "yes") + \
            tuple(without for _, answer, without in asked if answer == "no" and without)
    if setup.aspect:
        out["aspect"] = (setup.aspect,)
    if setup.fps:
        out["fps"] = (setup.fps,)
    if setup.controls and setup.controls != "both":
        out["controls"] = (setup.controls,)
    if setup.quality:
        out["quality"] = (setup.quality,)
    return out


def neutral(setup: Setup) -> dict[str, frozenset]:
    """Values that neither fit nor contradict: the questions of a kind left at No preference
    while another question of that kind was answered."""
    out: set[str] = set()
    if not (setup.parallax or setup.complex_material or setup.pbr):
        return {}
    for value, answer, without in (("parallax", setup.parallax, "plain"), ("complex", setup.complex_material, ""),
                                   ("pbr", setup.pbr, "no_pbr")):
        if not answer:
            out |= {value, without} - {""}
    return {"surface": frozenset(out)} if out else {}
