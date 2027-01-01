"""The old version's download, once a newer version has taken its place.

MO2 keeps every archive it ever downloaded, so each update of a mod leaves the one before it
in the downloads folder. Which file took which one's place is known exactly: Nexus links them
(ModPlan.newer_than). The old ones go to Windows' Recycle Bin, not for good."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger("skyrimdl")


def is_installed(target, plan, file_id: int, installed: dict) -> bool:
    """Is this file of the mod installed in MO2? ``installed``: target.installed(). MO2 doesn't
    always note the file id with a mod; then its archive's name tells."""
    if (plan.entry.mod_id, file_id) in installed.get("files", {}):
        return True
    archive = target.archive_of(file_id)
    return archive is not None and archive.name.lower() in installed.get("archives", ())


def find(target, plans) -> list[Path]:
    """The downloads a newer one in the list has taken the place of: the newer one is here,
    whole, and the old one isn't installed (any more) or picked too."""
    out: list[Path] = []
    installed = None
    for plan in plans:
        if plan.error or plan.skipped:
            continue
        for option in plan.selected_options():
            for old in plan.older_files(option.file_id):
                archive = target.archive_of(old)
                if archive is None or archive in out:
                    continue
                new = target.existing(option)
                if new is None or new == archive:
                    continue
                if installed is None:
                    installed = target.installed()
                if not is_installed(target, plan, old, installed):
                    out.append(archive)
    return out


def sweep(target, plans, recycle=None) -> list[Path]:
    """Move them (and MO2's .meta beside each) to the Recycle Bin. Returns the ones moved."""
    old = find(target, plans) if hasattr(target, "archive_of") else []
    if not old:
        return []
    paths = []
    for archive in old:
        paths += [p for p in (archive, archive.with_name(archive.name + ".meta")) if p.exists()]
    (recycle or to_recycle_bin)(paths)
    gone = [archive for archive in old if not archive.exists()]
    for archive in old:
        log.info("Old version's download %s: %s", "moved to the Recycle Bin" if archive in gone else
                 "couldn't be moved", archive.name)
    return gone


def to_recycle_bin(paths: list[Path]) -> None:
    """Windows' own "delete to the Recycle Bin". A file it has no room for there is asked about
    by Windows, never deleted without a word. Elsewhere nothing is deleted."""
    if sys.platform != "win32" or not paths:
        return
    import ctypes
    from ctypes import wintypes

    class Operation(ctypes.Structure):
        _pack_ = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 1
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p),
                    ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort), ("aborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("title", ctypes.c_void_p)]
    delete = 3
    # undo (= Recycle Bin), no "are you sure", no progress or error windows, warn before losing one
    flags = 0x0040 | 0x0010 | 0x0004 | 0x0400 | 0x4000
    for i in range(0, len(paths), 100):
        names = ctypes.create_unicode_buffer("\0".join(str(Path(p).absolute()) for p in paths[i:i + 100]) + "\0")
        operation = Operation(None, delete, ctypes.cast(names, ctypes.c_void_p), None, flags, False, None, None)
        result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
        if result:
            log.warning("Moving old downloads to the Recycle Bin: Windows answered %#x", result)
