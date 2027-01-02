"""Checks over the whole list before downloading: plugin count, disk space, duplicates,
mods that were replaced or abandoned, and the download size for each texture size."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .selection import (TEXTURE_SIZES, _NO_ESL, CURRENT, says_light, prefer_texture, prefer_variants, texture_sizes)
from .text import bbcode_to_text, nexus_mod_ids

#: Skyrim can load about 254 regular plugins (ESL-flagged ones don't count).
PLUGIN_LIMIT = 254
#: Skyrim.esm, Update.esm, Dawnguard, HearthFires and Dragonborn are always loaded.
BASE_GAME_PLUGINS = 5
#: Installed size is usually bigger than the archive (archives are compressed).
INSTALL_FACTOR = 1.5
OLD_AFTER_YEARS = 4

_PLUGIN = re.compile(r"\.(esp|esm|esl)$", re.I)
#: Said of the mod itself. "Part of my series", "all textures are included in the BSA", "an abandoned
#: house" and "use the left hand instead" aren't; "use <link> instead" is.
_REPLACED = re.compile(
    r"\b(?:no longer (?:supported|maintained|updated|needed|necessary|required)|obsolete|deprecated|"
    r"discontinued|(?:mod|page|project) (?:is|was|has been) (?:now )?abandoned|"
    r"(?:(?:has been|was|is now|now) (?:merged|integrated|included|incorporated) (?:into|in|with)|merged into)"
    r"(?! (?:this|one|a single|the (?:main|bsa|fomod|installer|download))\b)|"
    r"superseded by|replaced by|now part of|use [^\n]{0,80}?/mods/\d+[^\n]{0,20}? instead|"
    r"moved to (?=[^\n]{0,80}?/mods/\d)|(?:mod|page|project) (?:has |was |has been )?moved to|"
    r"new (?:version|page) (?:is )?(?:here|at))\b", re.I)


# -- plugins in an archive (Nexus shows each archive's file list) ----------------------

@dataclass
class Plugin:
    name: str
    light: bool              # .esl, or said to be ESL-flagged
    optional: bool = False   # inside an installer (FOMOD) option: only if you pick it


def preview_plugins(tree: dict) -> list[Plugin]:
    """Plugins in a Nexus content preview (the archive's file list). In an archive with
    an installer (a fomod folder), plugins in sub-folders are options you may not pick."""
    out: list[Plugin] = []
    has_fomod = False

    def walk(node, depth):
        nonlocal has_fomod
        for child in node.get("children") or []:
            name = str(child.get("name") or "")
            if child.get("type") == "directory":
                if name.lower() == "fomod":
                    has_fomod = True
                else:
                    walk(child, depth + 1)
            elif _PLUGIN.search(name):
                out.append(Plugin(name, name.lower().endswith(".esl"), depth > 0))

    walk(tree, 0)
    if not has_fomod:  # no installer: everything in it gets installed
        for p in out:
            p.optional = False
    return out


def _address(url: str) -> str:
    """The address as a browser sends it: Nexus writes these with the file's name as it is,
    spaces and all ("…/3808/Footprints 1.6.1-3808-1-6-1.7z.json"), which can't be sent."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc,
                                    urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=~"),
                                    urllib.parse.quote(parts.query, safe="/%:@!$&'()*+,;=~?"), ""))


def tree_of(paths) -> dict:
    """Paths ("meshes/armor/a.nif") as the tree the rest of this reads: {"children": [
    {"type": "directory", "name": "meshes", "children": [...]}, {"type": "file", "name": ...}]}."""
    root: dict = {"children": []}
    folders: dict = {(): root}
    for path in paths:
        path = str(path or "")
        parts = [part for part in re.split(r"[\\/]+", path) if part]
        if not parts:
            continue
        is_folder = path.endswith(("/", "\\"))
        node, key = root, ()
        for part in (parts if is_folder else parts[:-1]):
            key += (part.lower(),)
            inner = folders.get(key)
            if inner is None:
                inner = folders[key] = {"type": "directory", "name": part, "children": []}
                node["children"].append(inner)
            node = inner
        if not is_folder:
            node["children"].append({"type": "file", "name": parts[-1]})
    return root


def as_tree(data) -> dict | None:
    """Nexus's file list of a download, in one shape. It comes in two: a tree (older files),
    and - for files uploaded since June 2026 - a flat list of every file with its size and
    seven hashes, of which only the paths are kept."""
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("children"), list):
        return data
    files = data.get("files")
    if not isinstance(files, list):
        return None
    return tree_of(item.get("file_path") for item in files if isinstance(item, dict))


#: A host that answers "not found" this many times in a row, and nothing else, isn't asked
#: again for a while: Nexus's older host has had nothing since mid-2026, and a long list has
#: thousands of addresses on it.
GIVE_UP_AFTER = 6
GIVE_UP_FOR = 3600.0
_NOT_THERE: dict[str, list] = {}        # host -> [times in a row, when the last was]


def fetch_preview(url: str, cache=None, timeout: float = 20.0) -> dict | None:
    """An archive's file list from Nexus (not counted as an API request). Kept on disk."""
    if not url:
        return None
    key = "preview:" + url
    if cache is not None:
        saved = cache.get(key, max_age=365 * 86400)
        tree = as_tree(saved)
        if tree is not None:
            if tree is not saved:       # kept whole, hashes and all, by an earlier version
                cache.put(key, tree)
            return tree
    host = urllib.parse.urlsplit(url).netloc.lower()
    gone = _NOT_THERE.get(host)
    if gone and gone[0] >= GIVE_UP_AFTER and time.time() - gone[1] < GIVE_UP_FOR:
        return None
    try:
        req = urllib.request.Request(_address(url), headers={"User-Agent": f"SkyrimDownloaded/{__version__}"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(64 * 1024 * 1024).decode("utf-8") or "null")
    except urllib.error.HTTPError as err:
        if err.code in (404, 410):
            again = _NOT_THERE.get(host)
            if again and again[0] >= GIVE_UP_AFTER:
                again = None            # the while is over, and it still has nothing
            _NOT_THERE[host] = [(again[0] if again else 0) + 1, time.time()]
        return None
    except Exception:
        return None
    _NOT_THERE.pop(host, None)
    tree = as_tree(data)
    if tree is not None and cache is not None:
        cache.put(key, tree)
    return tree


# -- what is in an archive that is already downloaded ---------------------------------------

ARCHIVES = (".zip", ".7z", ".rar")


def _find_tar() -> str:
    """Windows' own tar (bsdtar: it reads .7z, .zip and .rar). Not whichever "tar" comes
    first - Git's, say, reads none of them."""
    if sys.platform == "win32":
        own = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "tar.exe"
        return str(own) if own.is_file() else ""
    return shutil.which("bsdtar") or ""


TAR = _find_tar()


def _files_only(paths) -> list[str]:
    """Without the folders: tar lists a .rar's without the "/" at the end, and face and voice
    files sit in folders named after a plugin ("…/FaceGeom/3DNPC.esp/0001.nif")."""
    folders = set()
    for path in paths:
        parts = path.replace("\\", "/").strip("/").lower().split("/")
        folders.update("/".join(parts[:n]) for n in range(1, len(parts)))
    return [path for path in paths
            if path and not path.endswith(("/", "\\")) and path.replace("\\", "/").strip("/").lower() not in folders]


def _by_tar(path: Path, tar: str, run, timeout: float = 60.0) -> list[str] | None:
    how = {"capture_output": True, "timeout": timeout, "stdin": subprocess.DEVNULL}
    if sys.platform == "win32":
        how["creationflags"] = 0x08000000       # no console window for it
    done = run([tar, "-tf", str(path)], **how)
    if done.returncode != 0:
        # It also says it failed when it merely couldn't write one file's name out (letters
        # from another alphabet): the rest of the list is good. Anything else is a damaged
        # archive, or a kind this tar doesn't read.
        said = [line for line in (done.stderr or b"").decode("utf-8", errors="replace").splitlines() if line.strip()]
        harmless = [line for line in said if "unreadable filename" in line or "Error exit delayed" in line]
        if not done.stdout or not said or len(harmless) != len(said):
            return None
    try:
        text = done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        import locale
        text = done.stdout.decode(locale.getpreferredencoding(False), errors="replace")
    return _files_only([line.strip("\r") for line in text.split("\n")])


def list_archive(path, run=None, tar: str | None = None, timeout: float = 60.0) -> list[str] | None:
    """The files in a downloaded archive (their paths), read from the archive itself - its
    index only, nothing is unpacked. None when it can't be read here."""
    path = Path(path)
    kind = path.suffix.lower()
    try:
        if kind not in ARCHIVES or not path.is_file():
            return None
        if kind == ".zip":
            try:
                with zipfile.ZipFile(path) as archive:
                    return _files_only(archive.namelist())
            except Exception:
                pass                    # a kind of zip Python doesn't read: tar may
        tar = TAR if tar is None else tar
        return _by_tar(path, tar, run or subprocess.run, timeout) if tar else None
    except Exception:
        return None


@dataclass
class PluginCount:
    full: int = 0            # count against the limit
    light: int = 0
    optional: int = 0        # in installer options: may or may not be installed
    unknown_files: int = 0   # files whose contents Nexus doesn't show
    by_mod: list = field(default_factory=list)   # (plan, [Plugin])

    @property
    def total_full(self) -> int:
        return self.full + BASE_GAME_PLUGINS


def count_plugins(plans, fetch=fetch_preview, on_progress=None, cancel=None) -> PluginCount:
    result = PluginCount()
    seen: set = set()
    counted: set = set()
    maybe: set = set()
    picked = []
    for p in plans:
        if p.error or p.skipped:
            continue
        for o in p.selected_options():
            if (p.entry.mod_id, o.file_id) not in seen:
                seen.add((p.entry.mod_id, o.file_id))
                picked.append((p, o))
    for i, (plan, opt) in enumerate(picked):
        if cancel is not None and cancel.is_set():
            break
        if on_progress:
            on_progress(i, len(picked))
        tree = fetch(opt.raw.get("content_preview_link") or "")
        if tree is None:
            result.unknown_files += 1
            continue
        plugins = preview_plugins(tree)
        name = f"{opt.name} {opt.file_name}"
        flagged = says_light(name) or says_light(opt.description or "") and not _NO_ESL.search(name)
        # The same plugin in two files (main file + hotfix, or one patch in two mods) loads once,
        # and so does one in two folders of a file.
        once = []
        for p in plugins:
            low, seen_in = p.name.lower(), maybe if p.optional else counted
            if low not in counted and low not in seen_in:
                seen_in.add(low)
                once.append(p)
        plugins = once
        for p in plugins:
            p.light = p.light or (flagged and p.name.lower().endswith(".esp"))
            if p.optional:
                result.optional += 1
            elif p.light:
                result.light += 1
            else:
                result.full += 1
        if plugins:
            result.by_mod.append((plan, opt, plugins))
    return result


# -- disk space -------------------------------------------------------------------

@dataclass
class Space:
    folder: Path
    need: int
    free: int | None

    @property
    def enough(self) -> bool:
        return self.free is None or self.free >= self.need


def free_space(folder: Path) -> int | None:
    folder = Path(folder)
    for p in [folder, *folder.parents]:
        if p.exists():
            try:
                return shutil.disk_usage(p).free
            except OSError:
                return None
    return None


def space_needed(plans, downloads: Path | None, mods: Path | None, already=lambda opt: False,
                 installed=lambda opt: False) -> list[Space]:
    """Room for the downloads that aren't there ``already``, and for the mods that aren't
    ``installed`` yet, downloaded or not (same drive: both together)."""
    files = [o for p in plans if not p.error and not p.skipped for o in p.selected_options()]
    archives = sum(o.approx_bytes or 0 for o in files if not already(o))
    out = []
    if downloads:
        out.append(Space(Path(downloads), archives, free_space(downloads)))
    if mods:
        unpacked = int(sum(o.approx_bytes or 0 for o in files if not installed(o)) * INSTALL_FACTOR)
        same_drive = downloads and _drive(downloads) == _drive(mods)
        if same_drive:
            out[0].need += unpacked
        else:
            out.append(Space(Path(mods), unpacked, free_space(mods)))
    return out


def _drive(path: Path) -> str:
    p = Path(path)
    return (p.drive or p.anchor or "/").lower()


# -- duplicates, replaced and abandoned mods ------------------------------------------

def duplicates(text: str, game: str) -> list[tuple[str, list[int]]]:
    """Mods that are in the list more than once: (mod key "game/id", line numbers). The lookup
    already merges them into one, so this is just to tidy the list."""
    from .links import ListError, parse_line
    lines: dict[str, list[int]] = {}
    for n, line in enumerate(text.splitlines(), start=1):
        try:
            found = parse_line(line, n, game)
        except ListError:
            continue
        for e in found:
            lines.setdefault(e.key, []).append(n)
    return [(key, nums) for key, nums in lines.items() if len(nums) > 1]


@dataclass
class Retired:
    plan: object
    why: str                  # the words on its page, or how old it is
    links: list = field(default_factory=list)   # mod pages it points to
    updated: float = 0.0


def retired(plans, now: float | None = None) -> list[Retired]:
    """Mods whose page says they've been replaced / merged / are no longer needed,
    and mods that haven't been updated in years."""
    now = now or time.time()
    out = []
    for p in plans:
        if p.error or not p.mod:
            continue
        raw = p.mod.raw or {}
        updated = float(raw.get("updated_timestamp") or 0)
        text = bbcode_to_text(str(raw.get("description") or ""), keep_links=True)
        summary = str(raw.get("summary") or p.mod.summary or "")
        why, links = "", []
        for source in (summary, text[:4000]):  # what's said up front
            m = _REPLACED.search(source)
            if m:
                start = max(0, m.start() - 80)
                why = source[start:m.end() + 120].replace("\n", " ").strip()
                ids = nexus_mod_ids(source[start:m.end() + 300], p.entry.game) - {p.entry.mod_id}
                links = [f"https://www.nexusmods.com/{p.entry.game}/mods/{i}" for i in sorted(ids)]
                break
        old = updated and (now - updated) > OLD_AFTER_YEARS * 365 * 86400
        if why or (old and links):
            out.append(Retired(p, why, links, updated))
        elif old:
            out.append(Retired(p, "", [], updated))
    return out


# -- download size for each texture size -------------------------------------------------

def size_by_texture(plans) -> dict[str, int]:
    """Total size of what's picked now, and if every mod used each texture size."""
    def total(pick):
        return sum((p.option(f).approx_bytes or 0) for p in plans if not p.error and not p.skipped
                   for f in pick(p) if p.option(f))
    out = {"now": total(lambda p: p.selected)}
    for size in TEXTURE_SIZES:
        out[size] = total(lambda p, s=size: prefer_variants(p.options, prefer_texture(p.options, p.selected, s)))
    return out


def textured_mods(plans) -> int:
    """How many mods come in more than one texture size."""
    n = 0
    for p in plans:
        sized = {texture_sizes(o) for o in p.options if o.category in CURRENT and texture_sizes(o)}
        if len(sized) > 1:
            n += 1
    return n
