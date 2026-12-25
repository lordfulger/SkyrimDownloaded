"""Deciding between a mod's options from the player's answers (My setup).

Works on plain (id, text) options, so the same rules pick files on a mod's Files tab and,
in the MO2 add-on, options in a mod's installer. Imports only ``setup``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, NamedTuple

from .setup import Setup, neutral, recognise, wanted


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
    passed_over: list = field(default_factory=list)   # texts of what wasn't taken though nothing ruled it out


#: Forms of one thing (the nearest one is still usable): they choose between options that fit
#: equally well otherwise, and never rule one out or switch an optional file on.
SOFT = {"texture", "esl", "archive"}

_VALUE_NAMES = {
    "3ba": "CBBE 3BA", "cbbe": "CBBE", "bhunp": "BHUNP", "unp": "UNP", "vanilla": "vanilla", "himbo": "HIMBO",
    "sos": "SOS", "smp": "SMP", "cbpc": "CBPC", "enb": "ENB", "cs": "Community Shaders", "parallax": "parallax",
    "complex": "complex material", "pbr": "PBR", "plain": "no parallax", "no_pbr": "no PBR", "controller": "controller",
    "keyboard": "keyboard", "performance": "performance", "quality": "quality", "never": "never nude",
    "allowed": "nude", "packed": "packed (BSA)", "loose": "loose files",
}
_WHY = {
    "female_body": "your body", "male_body": "your body", "physics": "your physics", "post": "your graphics",
    "surface": "your graphics", "aspect": "your screen", "fps": "your frame rate", "controls": "your controls",
    "quality": "your preference", "nudity": "your preference", "texture": "your texture size",
    "cc": "you own it",
    "archive": "your preference",
}


def label(kind: str, value: str) -> str:
    """The words for a reason: "CBBE 3BA (your body)"."""
    if kind == "bodyslide":
        return "BodySlide files (you asked for them)"
    if kind == "esl":
        return "ESL (your preference)"
    if kind == "cc":
        return "Creation Club content (you own it)"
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


class _Fit(NamedTuple):
    out: bool                 # contradicts an answer
    matched: list             # (kind, value) answers it fits, the ones that decide
    distance: int             # how far from the best values
    soft: list                # (kind, value) forms it fits (texture size, ESL, packed)

    @property
    def rank(self) -> tuple:
        return (len(self.matched), -self.distance, len(self.soft))


def _fit(pairs: frozenset, want: dict[str, tuple], skip: dict[str, frozenset] | None = None) -> _Fit:
    matched, soft, distance, out = [], [], 0, False
    for kind, fitting in want.items():
        values = {v for k, v in pairs if k == kind} - (skip or {}).get(kind, frozenset())
        if not values:
            continue
        hits = [v for v in fitting if v in values]
        if kind in SOFT:
            if hits:
                soft.append((kind, hits[0]))
        elif hits:
            matched.append((kind, hits[0]))
            distance += fitting.index(hits[0])
        else:
            out = True
    return _Fit(out, matched, distance, soft)


def goes_with(option: Opt, setup: Setup, already: frozenset = frozenset()) -> bool:
    """Whether something that belongs to an already-picked file (an update, a hotfix) is for
    this player: what it says beyond ``already`` must be nothing, or all fit the answers."""
    want = answers(setup)
    skip = neutral(setup)
    pairs = {(k, v) for k, v in (recognise(option.text) | option.extra) - already
             if k not in SOFT and v not in skip.get(k, ())}
    if not pairs:
        return True
    fit = _fit(frozenset(pairs), want)
    return not fit.out and {k for k, _ in pairs} <= {k for k, _ in fit.matched}


def _short(text: str, limit: int = 60) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def _why(fit: _Fit) -> str:
    return ", ".join(label(k, v) for k, v in fit.matched + fit.soft)


def decide_one(options: list[Opt], setup: Setup) -> Decision:
    """Exactly one of these alternatives."""
    if not options:
        return Decision([], True, "nothing to pick")
    if len(options) == 1:
        return Decision([options[0].id], True, "the only one")
    want = answers(setup)
    skip = neutral(setup)
    stated = _pairs(options)
    fits = [_fit(p, want, skip) for p in stated]
    default = next((o for o in options if o.default), options[0])
    left = [(o, f) for o, f in zip(options, fits) if not f.out]
    if not left:
        asked = sorted({label(k, v[0]) for k, v in want.items() if v and k not in SOFT
                        and any(kk == k for p in stated for kk, _ in p)})
        return Decision([default.id], False,
                        "author's default - none of them fits your setup (" + ", ".join(asked[:3]) + ")",
                        [_short(o.text) for o in options if o is not default])
    if len(left) == 1:
        only, fit = left[0]
        if fit.matched or fit.soft or only is default:
            return Decision([only.id], True, _why(fit) or "the only one that fits your setup", [])
        # It says nothing itself and isn't what the author would give you: taken, but to check.
        return Decision([only.id], False, f"the only one not for something else: {_short(only.text, 40)}",
                        [_short(o.text) for o in options if o is not only])
    best = max(f.rank for _, f in left)
    top = [(o, f) for o, f in left if f.rank == best]
    if len(top) == 1 and (best[0] > 0 or best[2] > 0):
        o, fit = top[0]
        return Decision([o.id], True, _why(fit), [])
    pick = default if any(o is default for o, _ in top) else top[0][0]
    others = [_short(o.text) for o, _ in top if o is not pick]
    names = " from ".join([_short(pick.text, 40)] + [_short(t, 40) for t in others[:1]])
    more = f" (and {len(others) - 1} more)" if len(others) > 1 else ""
    return Decision([pick.id], False, f"author's default - couldn't tell {names}{more}", others)


def decide_each(options: list[Opt], setup: Setup, default_on: Callable[[Opt], bool],
                already: frozenset = frozenset()) -> Decision:
    """Independent on/off things (optional files; "pick any" installer groups). ``already``:
    what the mod's main file states - an extra only counts for saying more than that (on
    CBBE's own page every file says "CBBE"). A texture size, ESL or BSA in the name never
    switches one on."""
    want = answers(setup)
    skip = neutral(setup)
    stated = [p - already for p in _pairs(options)] if options else []
    fits = [_fit(p, want, skip) for p in stated]
    picked, reasons = [], []
    for i, (o, pairs, fit) in enumerate(zip(options, stated, fits)):
        in_list = {v for k, v in pairs if k == "mod_in_list"}
        if "yes" in in_list:
            picked.append(o.id)
            reasons.append("for a mod in your list")
        elif "no" in in_list or fit.out:
            continue
        elif fit.matched:
            # On, unless another option here answers the same question better.
            kinds = {k for k, _ in fit.matched}
            better = any(j != i and not fits[j].out and {k for k, _ in fits[j].matched} >= kinds
                         and fits[j].rank > fit.rank for j in range(len(options)))
            if not better:
                picked.append(o.id)
                reasons.append(", ".join(label(k, v) for k, v in fit.matched))
        elif default_on(o):
            picked.append(o.id)
    undecided = [_short(o.text) for o, fit in zip(options, fits) if o.id not in picked and not fit.out]
    return Decision(picked, True, "; ".join(dict.fromkeys(reasons)), undecided)
