"""Deciding between a mod's options from the player's answers (My setup).

Works on plain (id, text) options, so the same rules pick files on a mod's Files tab and,
in the MO2 add-on, options in a mod's installer. Imports only ``setup``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, NamedTuple

from .setup import Setup, recognise, wanted


class Opt(NamedTuple):
    """One alternative. ``extra``: (kind, value) pairs the caller worked out itself
    (texture size, ESL, packed or loose, whether it's for a mod in the list)."""
    id: object
    text: str
    default: bool = False
    extra: frozenset = frozenset()


@dataclass
class Decision:
    picked: list
    certain: bool
    reason: str
    passed_over: list = field(default_factory=list)   # texts of the alternatives not taken


#: Kinds that add to an option's fit but never rule it out (the nearest one is still usable).
SOFT = {"texture", "esl", "archive"}

_VALUE_NAMES = {
    "3ba": "CBBE 3BA", "cbbe": "CBBE", "bhunp": "BHUNP", "unp": "UNP", "vanilla": "vanilla", "himbo": "HIMBO",
    "sos": "SOS", "smp": "SMP", "cbpc": "CBPC", "enb": "ENB", "cs": "Community Shaders", "parallax": "parallax",
    "complex": "complex material", "pbr": "PBR", "plain": "no parallax", "controller": "controller",
    "keyboard": "keyboard", "performance": "performance", "quality": "quality", "never": "never nude",
    "allowed": "nude", "packed": "packed (BSA)", "loose": "loose files",
}
_WHY = {
    "female_body": "your body", "male_body": "your body", "physics": "your physics", "post": "your graphics",
    "surface": "your graphics", "aspect": "your screen", "fps": "your frame rate", "controls": "your controls",
    "quality": "your preference", "nudity": "your preference", "texture": "your texture size",
    "archive": "your preference",
}


def label(kind: str, value: str) -> str:
    """The words for a reason: "CBBE 3BA (your body)"."""
    if kind == "bodyslide":
        return "BodySlide files (you asked for them)"
    if kind == "esl":
        return "ESL (your preference)"
    if kind == "post" and value == "none":
        return "no ENB (your graphics)"
    if kind == "physics" and value == "none":
        return "no physics (your physics)"
    return f"{_VALUE_NAMES.get(value, value)} ({_WHY.get(kind, 'your setup')})"


def answers(setup: Setup) -> dict[str, tuple]:
    """Every kind the player answered -> the values that fit, best first."""
    out = dict(wanted(setup))
    if setup.texture:
        out["texture"] = (setup.texture,)
    if setup.esl == "yes":
        out["esl"] = ("yes",)
    if setup.archive:
        out["archive"] = (setup.archive,)
    return out


_VANILLA = re.compile(r"(?<![A-Za-z])vanilla(?![A-Za-z])", re.I)


def _pairs(options: list[Opt]) -> list[frozenset]:
    """What each option states. A bare "Vanilla" next to options that name a body is the
    vanilla body ("Shiny Leather 3BA-CBBE" / "Shiny Leather Vanilla")."""
    stated = [recognise(o.text) | o.extra for o in options]
    for body in ("female_body", "male_body"):
        if any(k == body for pairs in stated for k, _ in pairs):
            for i, o in enumerate(options):
                if not any(k == body for k, _ in stated[i]) and _VANILLA.search(o.text) \
                        and not any(k in ("female_body", "male_body") for k, _ in stated[i]):
                    stated[i] = stated[i] | {(body, "vanilla")}
    return stated


def _fit(pairs: frozenset, want: dict[str, tuple]) -> tuple[bool, list[tuple[str, str]], int]:
    """(ruled out, the answers it matches, how far from the best values)."""
    matched, distance, out = [], 0, False
    for kind, fitting in want.items():
        values = {v for k, v in pairs if k == kind}
        if not values:
            continue
        hits = [v for v in fitting if v in values]
        if hits:
            matched.append((kind, hits[0]))
            distance += fitting.index(hits[0])
        elif kind not in SOFT:
            out = True
    return out, matched, distance


def _short(text: str, limit: int = 60) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def decide_one(options: list[Opt], setup: Setup) -> Decision:
    """Exactly one of these alternatives."""
    if not options:
        return Decision([], True, "nothing to pick")
    if len(options) == 1:
        return Decision([options[0].id], True, "the only one")
    want = answers(setup)
    stated = _pairs(options)
    fits = [_fit(p, want) for p in stated]
    default = next((o for o in options if o.default), options[0])
    left = [(o, f) for o, f in zip(options, fits) if not f[0]]
    if not left:
        asked = sorted({label(k, v[0]) for k, v in want.items() if v and k not in SOFT
                        and any(kk == k for p in stated for kk, _ in p)})
        return Decision([default.id], False,
                        "author's default - none of them fits your setup (" + ", ".join(asked[:3]) + ")",
                        [_short(o.text) for o in options if o is not default])
    if len(left) == 1:
        only, (_, matched, _) = left[0]
        why = ", ".join(label(k, v) for k, v in matched) or "the only one that fits your setup"
        return Decision([only.id], True, why, [])
    best = max((len(m), -d) for _, (_, m, d) in left)
    top = [(o, f) for o, f in left if (len(f[1]), -f[2]) == best]
    if len(top) == 1 and best[0] > 0:
        o, (_, matched, _) = top[0]
        return Decision([o.id], True, ", ".join(label(k, v) for k, v in matched), [])
    pick = default if any(o is default for o, _ in top) else top[0][0]
    others = [_short(o.text) for o, _ in top if o is not pick]
    names = " from ".join([_short(pick.text, 40)] + [_short(t, 40) for t in others[:1]])
    more = f" (and {len(others) - 1} more)" if len(others) > 1 else ""
    return Decision([pick.id], False, f"author's default - couldn't tell {names}{more}", others)


def decide_each(options: list[Opt], setup: Setup, default_on: Callable[[Opt], bool],
                already: frozenset = frozenset()) -> Decision:
    """Independent on/off things (optional files; "pick any" installer groups). ``already``:
    what the mod's main file states - an extra only counts for saying more than that (on
    CBBE's own page every file says "CBBE")."""
    want = answers(setup)
    stated = [p - already for p in _pairs(options)] if options else []
    fits = [_fit(p, want) for p in stated]
    picked, reasons = [], []
    for i, (o, pairs, (out, matched, distance)) in enumerate(zip(options, stated, fits)):
        in_list = {v for k, v in pairs if k == "mod_in_list"}
        if "yes" in in_list:
            picked.append(o.id)
            reasons.append("for a mod in your list")
        elif "no" in in_list or out:
            continue
        elif matched:
            # On, unless another option here answers the same question better.
            kinds = {k for k, _ in matched}
            better = any(j != i and not fits[j][0] and {k for k, _ in fits[j][1]} >= kinds
                         and (len(fits[j][1]), -fits[j][2]) > (len(matched), -distance)
                         for j in range(len(options)))
            if not better:
                picked.append(o.id)
                reasons.append(", ".join(label(k, v) for k, v in matched))
        elif default_on(o):
            picked.append(o.id)
    return Decision(picked, True, "; ".join(dict.fromkeys(reasons)), [])
