"""A mod's own installer (FOMOD), read from its downloaded archive: what would it tick with the
mods you have now, and is that installed?"""

from __future__ import annotations

import base64
import re
import subprocess
import sys
import zipfile
import zlib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from . import fomod, listcheck

_CONFIG = "fomod/moduleconfig.xml"
KEEP = 366 * 86400


class Unreadable(Exception):
    """An archive that is damaged, or of a kind that can't be read here."""


@dataclass
class Found:
    data: bytes         # ModuleConfig.xml
    base: str           # the folder in the archive that holds "fomod", with its "/", or ""
    paths: list         # every file in the archive

    @cached_property
    def listing(self) -> fomod.Listing:
        return fomod.Listing(self.paths)

    @cached_property
    def by_name(self) -> dict:
        """{a path in small letters: as the archive has it}"""
        return {path.lower(): path for path in self.paths}


@dataclass
class Missed:
    option: str
    group: str
    why: str
    files: list         # what it would have installed and isn't there


def unpack(path: Path, member: str, run=None, tar: str | None = None, timeout: float = 300.0,
           zip_too: bool = True) -> bytes | None:
    """One file out of an archive."""
    path = Path(path)
    if zip_too and path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                return archive.read(member)
        except Exception:
            pass
    tar = listcheck.TAR if tar is None else tar
    if not tar:
        return None
    # tar takes the name as a pattern: what means something in one, or may not reach it as
    # written (other alphabets), is matched by a wildcard.
    pattern = re.sub(r"[^\x00-\x7f]+", "*", re.sub(r"[\[\]?*\\]", "?", member))
    how = {"capture_output": True, "timeout": timeout, "stdin": subprocess.DEVNULL}
    if sys.platform == "win32":
        how["creationflags"] = 0x08000000
    try:
        done = (run or subprocess.run)([tar, "-xOqf", str(path), pattern], **how)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout or None


def _keys(path: Path) -> tuple[str, str]:
    """What is kept of an archive: its installer ("": it has none), and its list of files."""
    of = f"{path.name}|{path.stat().st_size}"
    return f"preview:installer:{of}", f"preview:paths:{of}"


def _configs(paths: list) -> list:
    return [p for p in paths if p.lower() == _CONFIG or p.lower().endswith("/" + _CONFIG)]


def keep_list(path: Path, paths: list, cache) -> list:
    """Keep what the archive's list says for ``read``, which then needn't list it again. The
    list itself only when there is an installer in it."""
    paths = [p.replace("\\", "/") for p in paths]
    if cache is not None:
        installer, listing = _keys(path)
        if _configs(paths):
            packed = zlib.compress("\n".join(paths).encode("utf-8", "surrogatepass"))
            cache.put(listing, base64.b64encode(packed).decode("ascii"))
        else:
            cache.put(installer, "")
    return paths


def _kept_list(key: str, cache) -> list | None:
    kept = cache.get(key, max_age=KEEP) if cache is not None else None
    try:
        return zlib.decompress(base64.b64decode(kept)).decode("utf-8", "surrogatepass").split("\n") if kept else None
    except (ValueError, TypeError, zlib.error):
        return None


def read(path: Path, cache=None, lister=None, unpacker=None) -> Found | None:
    """The installer in this archive; None when it has none (or isn't there). ``Unreadable`` when
    there is no telling. ``cache`` keeps which archives have none, and the installer and the list
    of files of the others (they don't change)."""
    path = Path(path)
    try:
        key, listing = _keys(path)
    except OSError:
        return None
    kept = cache.get(key, max_age=KEEP) if cache is not None else None
    if kept == "" or path.suffix.lower() not in listcheck.ARCHIVES:
        return None
    paths = _kept_list(listing, cache)
    if paths is None:
        paths = (lister or listcheck.list_archive)(path)
        if paths is None:
            raise Unreadable(path.name)
        paths = keep_list(path, paths, cache)
    configs = _configs(paths)
    if not configs:
        return None
    config = min(configs, key=lambda p: p.count("/"))
    data = base64.b64decode(kept) if isinstance(kept, str) else (unpacker or unpack)(path, config)
    if not data:
        raise Unreadable(path.name)
    if cache is not None and not isinstance(kept, str):
        cache.put(key, base64.b64encode(data).decode("ascii"))
    return Found(data, config[:-len(_CONFIG)], paths)


def missed(found: Found, installed: set, known, setup, file_state, own_id=0, versions=None) -> list:
    """The options that go with a mod you have and aren't installed. ``installed``: the files in
    the mod's folder, in small letters. Only those: what is a matter of taste was decided when it
    was installed, by you or by My setup."""
    try:
        installer = fomod.parse(found.data)
        result = fomod.choose(installer, file_state, known, setup, own_id=own_id, versions=versions or {})
    except fomod.Unsure:
        return []
    except Exception:           # an installer no one can read
        return []
    names = {re.sub(r"\.mohidden$", "", f.rsplit("/", 1)[-1]) for f in installed}     # also in "optional"
    here = {re.sub(r"\.mohidden(?=/|$)", "", f) for f in installed}
    out = []
    for pick in result.picks:
        for option, who in pick.goes_with:
            try:
                placed, _ = fomod.lay_out(option.files, found.listing, found.base)
            except fomod.Unsure:
                continue
            gone = [where for low, (where, _) in placed.items() if low not in here and not (
                low.endswith((".esp", ".esm", ".esl")) and low.rsplit("/", 1)[-1] in names)]
            if gone:
                out.append(Missed(option.name, pick.group, who, sorted(gone)))
    return out
