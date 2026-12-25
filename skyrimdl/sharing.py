"""Share a list with every choice locked in, so someone else gets exactly your setup.

The shared file is an ordinary mod list - each mod's line pins the exact files
you picked (``| file=…``), mods you left out are marked ``| skip``, and lines
starting ``#!`` say which Skyrim it was made for. Open it in SkyrimDownloaded
(or run it with the command line) like any other list.
"""

from __future__ import annotations

import json
import re
import time

from . import __version__
from .gameversion import GameTarget, family, parse_version, version_text

_META = re.compile(r"^\s*#!\s*([A-Za-z][\w-]*)\s*:\s*(.*?)\s*$")


def list_meta(text: str) -> dict[str, str]:
    """``#! key: value`` lines at the top of a shared list."""
    meta = {}
    for line in text.splitlines():
        m = _META.match(line)
        if m:
            meta[m.group(1).lower()] = m.group(2)
    return meta


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("|", "/")).strip()


def shared_setup(text: str):
    """The My setup answers a shared list carries (``#! setup: {...}``), or None."""
    from .setup import Setup
    raw = list_meta(text).get("setup")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return Setup.from_dict(data) if isinstance(data, dict) else None


def _answered(setup) -> dict:
    """The answers a list carries: the ones chosen, not detected, and not left at the default."""
    from .setup import Setup
    blank = Setup()
    return {k: v for k, v in setup.to_dict().items()
            if k not in setup.detected and k not in ("detected", "when_unsure") and v != getattr(blank, k)}


def setup_differs(mine, shared) -> bool:
    """The shared list's answers would change yours."""
    return any(getattr(mine, k) != v for k, v in _answered(shared).items())


def merge_setup(mine, shared):
    """Your answers with the shared list's on top (theirs only where they answered)."""
    from dataclasses import replace
    theirs = _answered(shared)
    return replace(mine, detected=[d for d in mine.detected if d not in theirs], **theirs)


def export_text(plans, target: GameTarget | None, *, title: str = "", setup=None) -> str:
    lines = [
        f"# {title or 'Skyrim mod list'}",
        f"# Made with SkyrimDownloaded {__version__}. Open it in SkyrimDownloaded to get exactly these files",
        "# (each line pins the exact file IDs that were picked).",
    ]
    if target and target.active:
        lines.append(f"#! game-version: {version_text(target.version)}")
        lines.append(f"#! store: {target.store}")
    lines.append(f"#! exported: {time.strftime('%Y-%m-%d')}")
    if setup is not None:
        # The answers that were chosen, not the ones detected on this PC (theirs will differ).
        lines.append("#! setup: " + json.dumps(_answered(setup), separators=(",", ":"), sort_keys=True))
    lines.append("")
    section = ""
    for plan in plans:
        if getattr(plan.entry, "section", "") != section:
            section = plan.entry.section
            # Back to no heading after a heading: say so, or these would land under the last one.
            lines += ["", f"## {section or 'Other mods'}"]
        url = plan.entry.page_url
        name = _clean(plan.title)
        own = _own_note(plan.entry.note, name)
        note = f"   note: {own}" if own else ""
        if plan.error:
            lines.append(f"# {url}   # {name}: {plan.error}")
            continue
        picked = plan.selected_options()
        if plan.skipped or not picked:
            lines.append(f"{url} | skip   # {name} (left out){note}")
            continue
        ids = ",".join(str(o.file_id) for o in picked)
        files = ", ".join(_clean(o.name) for o in picked)
        lines.append(f"{url} | file={ids}   # {name}: {files}{note}")
    return "\n".join(lines) + "\n"


def _own_note(note: str, name: str) -> str:
    """The user's own note, without the "Name: files" an earlier export wrote."""
    note = _clean(note or "")
    if not note or note == name:
        return ""
    if note.startswith(name):
        return note.split("note: ", 1)[1].strip() if "note: " in note else ""
    return note


def version_warning(meta: dict[str, str], target: GameTarget | None) -> str | None:
    """A note when a shared list was made for a different Skyrim than yours."""
    made_for = parse_version(meta.get("game-version"))
    if not made_for:
        return None
    store = meta.get("store") or ""
    if not target or not target.active:
        return (f"This list was made for Skyrim {version_text(made_for)}"
                f"{f' ({store})' if store else ''}. Set your Skyrim version so files that don't "
                "fit yours are flagged.")
    if family(made_for) != target.family or (store and store != target.store) or made_for > target.version:
        return (f"This list was made for Skyrim {version_text(made_for)}{f' ({store})' if store else ''}, "
                f"and yours is {target.describe()}. Files it picked that don't fit your version are "
                "flagged for you to choose again.")
    return None
