"""The MO2 separators made by themselves, and which one a mod goes under.

By what the mod is - its category on Nexus - in the order the kinds are usually loaded: what
comes later wins over what comes before, so patches are last. The numbers are fixed, so a
separator keeps its name when the list grows."""

from __future__ import annotations

import re

from .selection import UPDATE, _FOR_ANOTHER_MOD

#: (separator, its categories on the Skyrim SE site, words in the name of one not in there)
_KINDS = (
    ("TOOLS AND SKSE LIBRARIES", (39, 82), r"utilit|modder|tool|resource"),
    ("BUG FIXES", (95,), r"bug|fix"),
    ("INTERFACE", (42,), r"interface|\bui\b|\bhud\b"),
    ("AUDIO AND MUSIC", (110,), r"audio|sound|music|voice"),
    ("TEXTURES, MODELS AND VISUALS", (29, 62), r"texture|model|visual|graphic|enb|preset"),
    ("LANDSCAPE, PLANTS AND WEATHER", (74,), r"environment|landscape|weather|tree|grass"),
    ("CREATURES AND MOUNTS", (83, 65), r"creature|mount|animal|pet"),
    ("BODIES, FACES AND HAIR", (26,), r"body|face|hair"),
    ("ARMOUR AND CLOTHING", (54, 60), r"armou?r|cloth|accessor"),
    ("WEAPONS AND SHIELDS", (55, 36, 103), r"weapon|shield"),
    ("ITEMS, CRAFTING AND ALCHEMY", (85, 94, 92, 100, 27), r"item|craft|alchem|collect|object"),
    ("ANIMATION", (51,), r"animation"),
    ("GAMEPLAY AND COMBAT", (24, 77, 79, 73, 76, 34, 40),
     r"gameplay|combat|overhaul|skill|level|stealth|race|class|cheat"),
    ("MAGIC", (75, 93, 104), r"magic|spell|enchant|shout"),
    ("IMMERSION", (78,), r"immersi"),
    ("CITIES, BUILDINGS AND PLACES", (53, 22, 67, 90, 88), r"cit(?:y|ies)|town|building|home|location|dungeon"),
    ("QUESTS AND NEW LANDS", (35, 89, 25), r"quest|new land|world|guild|faction"),
    ("NPCS AND FOLLOWERS", (33, 96), r"npc|follower|companion"),
    ("MISCELLANEOUS", (28,), None),
    ("PATCHES", (84,), r"patch"),
)
GROUPS = tuple(f"{i:02d} \u2014 {name}" for i, (name, _, _) in enumerate(_KINDS, 1))
TOOLS, FIXES, MISC, PATCHES = GROUPS[0], GROUPS[1], GROUPS[-2], GROUPS[-1]
#: Mods in MO2 that aren't in the list, and aren't under a separator.
OWN = f"{len(GROUPS) + 1:02d} \u2014 NOT IN THE LIST"

_BY_ID = {i: group for group, (_, ids, _) in zip(GROUPS, _KINDS) for i in ids}
_BY_NAME = [(group, re.compile(words, re.I)) for group, (_, _, words) in zip(GROUPS, _KINDS) if words]
_PATCH = re.compile(r"\bpatch(?:es)?\b", re.I)


def known(category_id) -> bool:
    return not category_id or category_id in _BY_ID


def group_for(plan, option, names: dict) -> str:
    """The separator for this file of a mod. ``names``: {category id: name}, for the ones
    that aren't known here."""
    category = plan.mod.category_id if plan.mod else None
    group = _BY_ID.get(category)
    if group is None:
        name = names.get(category) or ""
        group = next((g for g, words in _BY_NAME if words.search(name)), MISC)
    title = bool(_PATCH.search(plan.title))
    if title:       # a patch for other mods - but "Unofficial Skyrim Patch" is a fix
        return group if group in (TOOLS, FIXES) else PATCHES
    if option is not None and option.category != UPDATE and _PATCH.search(option.name) \
            and _FOR_ANOTHER_MOD(option.name):
        return PATCHES
    return group
