"""Build a mod list from an MO2 setup: the profile's mods in left-pane order, under their
separators, with the exact files that are installed."""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .managers.mo2 import _section, read_instance_ini

SEPARATOR = "_separator"


def deep(path, windows: bool | None = None) -> str:
    """The path, spelled so that Windows also shows what is past its 260 characters."""
    windows = sys.platform == "win32" if windows is None else windows
    text = str(path)
    if not windows or text.startswith("\\\\"):
        return text
    return "\\\\?\\" + text.replace("/", "\\")


def _folder(instance: Path, setting: str, name: str) -> Path:
    """One of the folders that MO2's settings can put elsewhere."""
    settings = read_instance_ini(instance / "ModOrganizer.ini") if (instance / "ModOrganizer.ini").is_file() else {}
    base = (settings.get("Settings/base_directory") or str(instance)).replace("%BASE_DIR%", str(instance))
    folder = (settings.get(f"Settings/{setting}") or f"%BASE_DIR%/{name}").replace("%BASE_DIR%", base)
    return Path(os.path.expandvars(folder))


def profiles_dir(instance: Path) -> Path:
    return _folder(instance, "profiles_directory", "profiles")


def overwrite_dir(instance: Path) -> Path:
    return _folder(instance, "overwrite_directory", "overwrite")


def current_profile(instance: Path) -> str:
    settings = read_instance_ini(instance / "ModOrganizer.ini") if (instance / "ModOrganizer.ini").is_file() else {}
    return settings.get("General/selected_profile") or "Default"


def profile_names(instance: Path) -> list[str]:
    try:
        return sorted(d.name for d in profiles_dir(instance).iterdir() if (d / "modlist.txt").is_file())
    except OSError:
        return []


def read_modlist(profile: Path) -> list[tuple[str, bool]]:
    """(mod name, switched on) from top to bottom of MO2's left pane. modlist.txt is stored
    the other way round (highest priority first); game/DLC entries (*) are left out."""
    try:
        return read_modlist_text((profile / "modlist.txt").read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        return []


def read_modlist_text(text: str) -> list[tuple[str, bool]]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line[0] not in "+-":
            continue
        out.append((line[1:], line[0] == "+"))
    out.reverse()
    return out


@dataclass
class Built:
    text: str
    mods: int = 0
    off: int = 0
    not_nexus: int = 0
    separators: int = 0


def build_list(instance: Path, mods_dir: Path, game: str, profile: str | None = None,
               include_off: bool = False) -> Built:
    """The list text for an MO2 profile."""
    profile = profile or current_profile(instance)
    entries = read_modlist(profiles_dir(instance) / profile)
    built = Built("")
    lines = [f"# Built from MO2 profile \"{profile}\" on {time.strftime('%Y-%m-%d')}", ""]
    for name, on in entries:
        if name.endswith(SEPARATOR):
            title = name[: -len(SEPARATOR)].strip()
            lines += ["", f"## {title}"]
            built.separators += 1
            continue
        try:
            text = (Path(mods_dir) / name / "meta.ini").read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        general = _section(text, "General")
        try:
            mod_id = int(general.get("modid", "0").strip('"') or 0)
        except ValueError:
            mod_id = 0
        pages = {mod_id: []}        # one merged from several pages has files of each
        installed = _section(text, "installedFiles")
        for key, value in installed.items():
            if key.endswith("fileid"):
                try:
                    page = int(installed.get(key[: -len("fileid")] + "modid") or 0)
                    if int(value) > 0:
                        pages.setdefault(page if page > 0 else mod_id, []).append(int(value))
                except ValueError:
                    pass
        comment = f"    # {name}"
        if mod_id <= 0:
            lines.append(f"# not from Nexus: {name}")
            built.not_nexus += 1
            continue
        from .managers.mo2 import nexus_domain
        domain = nexus_domain(general.get("gamename", ""), game)  # e.g. an LE mod in an SE setup
        found = [f"https://www.nexusmods.com/{domain}/mods/{page}"
                 + (" | file=" + ",".join(str(f) for f in dict.fromkeys(files)) if files else "")
                 for page, files in pages.items()]
        if not on:
            built.off += 1
            if not include_off:
                lines += [f"# (off in MO2) {line}{comment}" for line in found]
                continue
        lines += [line + comment for line in found]
        built.mods += 1
    built.text = "\n".join(lines).strip() + "\n"
    return built
