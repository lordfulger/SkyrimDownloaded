"""Mod Organizer 2.

Two ways in:

* **handoff** - run ``ModOrganizer.exe nxm://...`` for each file. MO2 (which
  should already be open on your Skyrim instance) downloads it with your Nexus
  login, exactly as if you'd clicked "Mod manager download".
* **direct** - this tool downloads the archive into the instance's downloads
  folder and writes the ``.meta`` file MO2 keeps beside each download, so MO2
  shows it with its Nexus name, version and mod ID. Install from MO2's
  Downloads tab (installers / FOMOD options run there).
"""

from __future__ import annotations

import configparser
import logging
import os
import re
import threading
import time
from pathlib import Path

from ..nexus import ModInfo
from ..selection import FileOption
from .base import ManagerError, Target, env_path

# Nexus game domain -> the gameName MO2 writes in its .meta files.
MO2_GAME_NAMES = {
    "skyrimspecialedition": "SkyrimSE",
    "skyrim": "Skyrim",
    "skyrimvr": "SkyrimVR",
    "enderal": "Enderal",
    "enderalspecialedition": "EnderalSE",
    "fallout4": "Fallout4",
    "fallout4vr": "Fallout4VR",
    "falloutnv": "FalloutNV",
    "newvegas": "FalloutNV",
    "fallout3": "Fallout3",
    "oblivion": "Oblivion",
    "morrowind": "Morrowind",
    "starfield": "Starfield",
}


def global_instances_dir() -> Path | None:
    return env_path("LOCALAPPDATA", "ModOrganizer")


def find_instances() -> list[Path]:
    """Global MO2 instances (the ones MO2 lists in its instance manager)."""
    root = global_instances_dir()
    if not root or not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if (p / "ModOrganizer.ini").is_file())


def _unquoted(value: str) -> str:
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value


def _ini_value(raw: str | None) -> str | None:
    """A value as QSettings writes it: in quotes when it has a comma in it, "\\\\" for a backslash
    and "\\xe4" for a letter that isn't plain ASCII - in a ByteArray, for each of its UTF-8 bytes."""
    if raw is None:
        return None
    value = _unquoted(raw.strip())
    m = re.fullmatch(r"@ByteArray\((.*)\)", value)
    if m:
        value = _unquoted(m.group(1))
    parts = re.split(r'\\(\\|"|x[0-9a-fA-F]+)', value)      # every second one is an escape
    if m:
        whole = b"".join(
            part.encode("utf-8", "replace") if not i % 2 or part[0] != "x" else bytes([int(part[1:], 16) & 0xFF])
            for i, part in enumerate(parts))
        value = whole.decode("utf-8", "replace")
    else:
        value = "".join(part if not i % 2 or part[0] != "x" else chr(int(part[1:], 16) & 0xFFFF)
                        for i, part in enumerate(parts))
    return value or None


_inis: dict[str, tuple] = {}        # path -> ((size, changed), its settings)


def read_instance_ini(path: Path) -> dict[str, str]:
    """"Section/key" -> value. Read once until MO2 writes it again: it is asked for about every
    file of a list, and takes several milliseconds to read."""
    try:
        st = os.stat(path)
    except OSError as err:
        raise ManagerError(f"Can't read {path}: {err}") from None
    stamp = (st.st_size, st.st_mtime_ns)
    known = _inis.get(str(path))
    if known is None or known[0] != stamp:
        known = _inis[str(path)] = (stamp, _read_ini(path))
    return dict(known[1])


def _read_ini(path: Path) -> dict[str, str]:
    parser = configparser.RawConfigParser(strict=False)
    parser.optionxform = str  # keep case
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            parser.read_file(fh)
    except (OSError, configparser.Error) as err:
        raise ManagerError(f"Can't read {path}: {err}") from None
    out: dict[str, str] = {}
    for section in parser.sections():
        for key, raw in parser.items(section):
            value = _ini_value(raw)
            if value is not None:
                out[f"{section}/{key}"] = value
    return out


#: Where a running MO2 listens for links from a second copy of itself (its multiprocess.cpp).
MO2_PIPE = r"\\.\pipe\mo-43d1a3ad-eeb0-4818-97c9-eda5216c29b5"


def send_to_running(message: str, pipe: str = MO2_PIPE, timeout: float = 15.0,
                    lead: float = 0.1, nudge: float = 0.3) -> bool | None:
    """Give a link straight to the MO2 that is running, the way ``ModOrganizer.exe nxm://...``
    does - but stay connected until MO2 has read it.

    MO2's own second copy writes the link and leaves at once. A busy MO2 then finds nothing
    to read, shows "failed to receive data from secondary process" and drops the link.

    Timing matters as well. MO2 takes what is already in the pipe when it picks the
    connection up, then waits up to 5 seconds for *more* before it reads the link - frozen
    all that time. So the link is written a moment after connecting (``lead``), when an idle
    MO2 is already waiting for it. If MO2 was busy and the link got there first, a little
    more is sent every so often (after ``nudge`` seconds) to end its wait: a "#" and dots,
    which MO2's link reader ignores.

    True: MO2 read the link. False: it was written, but MO2 didn't answer in time.
    None: no MO2 is listening (not running, or not Windows) - start it the usual way."""
    try:
        import _winapi
    except ImportError:
        return None
    log = logging.getLogger("skyrimdl")
    deadline = time.monotonic() + 5.0
    handle = None
    while handle is None:
        try:
            _winapi.WaitNamedPipe(pipe, 1000)
            handle = _winapi.CreateFile(pipe, _winapi.GENERIC_READ | _winapi.GENERIC_WRITE, 0, _winapi.NULL,
                                        _winapi.OPEN_EXISTING, 0, _winapi.NULL)
        except FileNotFoundError:
            return None
        except OSError as err:
            # Busy with another link: try again for a few seconds.
            if getattr(err, "winerror", None) not in (_winapi.ERROR_PIPE_BUSY, _winapi.ERROR_SEM_TIMEOUT) \
                    or time.monotonic() > deadline:
                log.info("MO2's link pipe couldn't be opened: %s", err)
                return None
    try:
        time.sleep(lead)
        try:
            _winapi.WriteFile(handle, message.encode("utf-8"))
        except OSError as err:
            log.info("writing a link to MO2 failed: %s", err)
            return None
        # MO2 closes its end once it has read the link.
        start = time.monotonic()
        more, again = b"#", start + nudge
        while time.monotonic() - start < timeout:
            try:
                _winapi.PeekNamedPipe(handle, 0)
                if time.monotonic() >= again:
                    _winapi.WriteFile(handle, more)
                    more, again = b".", time.monotonic() + 0.1
            except OSError:
                return True
            time.sleep(0.01)
        return False
    finally:
        _winapi.CloseHandle(handle)


class MO2Target(Target):
    name = "Mod Organizer 2"

    def __init__(self, game: str, *, instance: str | Path | None = None,
                 exe: str | Path | None = None, downloads: str | Path | None = None):
        """``instance`` is the instance folder (the one with ModOrganizer.ini), a
        global instance's name, or the MO2 folder for a portable install."""
        super().__init__(game)
        self._instance = Path(instance) if instance else None
        if instance and not self._instance.exists():
            root = global_instances_dir()
            if root and (root / str(instance)).is_dir():
                self._instance = root / str(instance)
        if self._instance and self._instance.is_file():
            self._instance = self._instance.parent  # pointed at ModOrganizer.ini / .exe
        self._exe = Path(exe) if exe else None
        self._downloads = Path(downloads) if downloads else None
        self._metas: dict = {}          # .meta name -> ((size, changed), file id)
        self._by_file: tuple = (0.0, {})  # (when looked, file id -> [finished name, part name])
        self._meta_lock = threading.Lock()

    @property
    def instance_dir(self) -> Path | None:
        if self._instance:
            return self._instance
        if self._exe:  # a portable MO2 keeps its instance next to the exe: that's the one in use
            folder = self._exe if self._exe.is_dir() else self._exe.parent
            if (folder / "ModOrganizer.ini").is_file():
                return folder
        found = find_instances()
        if len(found) == 1:
            return found[0]
        return None

    @property
    def is_portable(self) -> bool:
        inst = self.instance_dir
        return bool(inst and (inst / "ModOrganizer.exe").is_file())

    def settings(self) -> dict[str, str]:
        inst = self.instance_dir
        if not inst:
            return {}
        ini = inst / "ModOrganizer.ini"
        return read_instance_ini(ini) if ini.is_file() else {}

    def downloads_dir(self) -> Path:
        if self._downloads:
            return self._downloads
        inst = self.instance_dir
        if not inst:
            raise ManagerError(
                "Pick your MO2 instance folder (the folder with ModOrganizer.ini). "
                "Global instances live in %LOCALAPPDATA%\\ModOrganizer\\<name>; "
                "portable ones are the folder MO2 is installed in.")
        settings = self.settings()
        base = settings.get("Settings/base_directory") or str(inst)
        base = base.replace("%BASE_DIR%", str(inst))
        downloads = settings.get("Settings/download_directory") or "%BASE_DIR%/downloads"
        downloads = downloads.replace("%BASE_DIR%", base)
        return Path(os.path.expandvars(downloads))

    def mods_dir(self) -> Path | None:
        """MO2's mods folder (where installed mods live)."""
        inst = self.instance_dir
        if not inst:
            return None
        settings = self.settings()
        base = (settings.get("Settings/base_directory") or str(inst)).replace("%BASE_DIR%", str(inst))
        mods = (settings.get("Settings/mod_directory") or "%BASE_DIR%/mods").replace("%BASE_DIR%", base)
        return Path(os.path.expandvars(mods))

    def installed(self) -> dict:
        """What's installed in MO2: {(mod id, file id): version} and {mod id: version}."""
        folder = self.mods_dir()
        return read_installed(folder) if folder else {}

    def exe(self) -> Path:
        candidates = []
        if self._exe:
            candidates.append(self._exe if self._exe.suffix.lower() == ".exe"
                              else self._exe / "ModOrganizer.exe")
        inst = self.instance_dir
        if inst:
            candidates.append(inst / "ModOrganizer.exe")
        for c in candidates:
            if c.is_file():
                return c
        raise ManagerError("Point the tool at ModOrganizer.exe so it can send links to MO2.")

    def handoff_args(self, url: str, install: bool) -> list[str]:
        # MO2 passes the link to the copy that's already running.
        return [str(self.exe()), url]

    def handoff(self, url: str, install: bool = True) -> bool:
        """The link goes straight to the running MO2 and we wait until it has read it. When no
        MO2 is running, ModOrganizer.exe is started with the link as before."""
        wait = self.handoff_gap - (time.monotonic() - self._last_handoff)
        if wait > 0:
            time.sleep(wait)
        taken = send_to_running(url)
        if taken is None:
            self._launch(self.handoff_args(url, install))
            return False
        self._last_handoff = time.monotonic()
        if not taken:
            logging.getLogger("skyrimdl").warning("MO2 didn't answer for a link (is a window open in MO2?)")
        return taken

    def archive_of(self, file_id: int) -> Path | None:
        """The finished download that is this Nexus file, whatever it is called."""
        name = (self._downloads_by_file_id().get(file_id) or (None,))[0]
        return self.downloads_dir() / name if name else None

    def prepare(self, jobs, install: bool = False, now: bool = False, options=None, only=None,
                layout=None, redo=None):
        """Leave an install plan for the SkyrimDownloaded add-on in MO2 (list order).
        With ``install`` the add-on installs them by itself, in that order, as they arrive.
        Returns the jobs in the plan's order."""
        from ..mo2addon import write_plan
        try:
            write_plan(self.downloads_dir(), [j for j in jobs], auto_install=install, install_now=now,
                       options=options, only=only, layout=layout, redo=redo)
        except (OSError, ManagerError):
            if now:
                raise       # the whole point of the call
        return list(jobs)

    def gave_up(self, job) -> None:
        from ..mo2addon import write_given_up
        try:
            write_given_up(self.downloads_dir(), job.option.file_id, damaged=bool(getattr(job, "damaged", False)))
        except (OSError, ValueError, ManagerError):
            pass

    #: How long what was read from the downloads folder is good for (it's asked about each
    #: sent file every second).
    LOOK_EVERY = 1.0

    def _downloads_by_file_id(self) -> dict:
        """file id -> [finished archive, part still downloading], from MO2's .meta files."""
        with self._meta_lock:
            if self._by_file[0] and time.monotonic() - self._by_file[0] < self.LOOK_EVERY:
                return self._by_file[1]
            names, metas = set(), {}
            try:
                with os.scandir(self.downloads_dir()) as entries:
                    for entry in entries:
                        names.add(entry.name)
                        if not entry.name.lower().endswith(".meta"):
                            continue
                        try:
                            st = entry.stat()
                            stamp = (st.st_size, st.st_mtime_ns)
                            old = self._metas.get(entry.name)
                            if old and old[0] == stamp:
                                metas[entry.name] = old
                                continue
                            with open(entry.path, encoding="utf-8", errors="replace") as fh:
                                found = re.search(r"^fileID=(\d+)", fh.read(), re.M)
                            metas[entry.name] = (stamp, int(found.group(1)) if found else 0)
                        except OSError:
                            continue
            except (OSError, ManagerError):
                return {}
            self._metas = metas
            index: dict = {}
            for meta, (_, file_id) in metas.items():
                archive = meta[:-len(".meta")]
                if not file_id or archive not in names:
                    continue
                slot = index.setdefault(file_id, [None, None])
                slot[1 if archive.lower().endswith(".unfinished") else 0] = archive
            self._by_file = (time.monotonic(), index)
            return index

    def find_download(self, option: FileOption) -> tuple[Path | None, Path | None]:
        """MO2 doesn't always save a file under the name Nexus gives for it (it can drop a
        "(1.2.2)" from it, say): its .meta says which Nexus file a download is."""
        done, part = super().find_download(option)
        if done and part:
            return done, part
        try:
            folder = self.downloads_dir()
        except ManagerError:
            return done, part
        named = self._downloads_by_file_id().get(option.file_id) or (None, None)
        if not done and named[0] and (folder / named[0]).is_file():
            done = folder / named[0]
        if not part and named[1] and (folder / named[1]).is_file():
            part = folder / named[1]
        return done, part

    def after_download(self, path: Path, mod: ModInfo, option: FileOption, install: bool) -> str:
        write_meta(path, mod, option, self.game)
        return "in MO2's Downloads tab"


NEXUS_DOMAINS = {v.lower(): k for k, v in MO2_GAME_NAMES.items()}


def nexus_domain(game_name: str, default: str) -> str:
    """The Nexus site a mod came from, from MO2's gameName= (\"SkyrimSE\" -> skyrimspecialedition)."""
    return NEXUS_DOMAINS.get((game_name or "").strip().strip('"').lower(), default)


def read_installed(mods_dir: Path) -> dict:
    """Read each installed mod's meta.ini. Returns {"files": {(mod id, file id): version},
    "mods": {mod id: version}, "names": {mod id: folder name}, "archives": {the download each was
    installed from, in small letters}}."""
    files: dict = {}
    mods: dict = {}
    names: dict = {}
    archives: set = set()
    try:
        folders = [d for d in Path(mods_dir).iterdir() if d.is_dir()]
    except OSError:
        return {"files": files, "mods": mods, "names": names, "archives": archives}
    for d in folders:
        try:
            text = (d / "meta.ini").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        general = _section(text, "General")
        try:
            mod_id = int(general.get("modid", "0").strip('"') or 0)
        except ValueError:
            mod_id = 0
        version = general.get("version", "").strip('"')
        archive = re.split(r"[\\/]+", general.get("installationfile", "").strip('"'))[-1]
        if archive:
            archives.add(archive.lower())
        if mod_id > 0:
            mods[mod_id] = version
            names[mod_id] = d.name
        for key, value in _section(text, "installedFiles").items():
            if key.endswith("\\fileid") or key.endswith("/fileid"):
                prefix = key[: -len("fileid")]
                try:
                    fid = int(value)
                    mid = int(_section(text, "installedFiles").get(prefix + "modid", mod_id) or mod_id)
                except ValueError:
                    continue
                if mid > 0 and fid > 0:
                    files[(mid, fid)] = version
    return {"files": files, "mods": mods, "names": names, "archives": archives}


def _section(text: str, name: str) -> dict:
    out, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            inside = line[1:-1].lower() == name.lower()
            continue
        if inside and "=" in line:
            k, _, v = line.partition("=")
            out[k.strip().lower()] = v.strip()
    return out


def _q(value: object) -> str:
    """A QSettings ini string. Quoted so commas aren't read as a list."""
    text = str(value)
    text = text.replace("\\", "\\\\").replace('"', '\\"')
    text = text.replace("\r\n", "\n").replace("\n", "\\n").replace("\t", "\\t")
    return f'"{text}"'


def write_meta(archive: Path, mod: ModInfo, option: FileOption, game: str) -> Path:
    """Write ``<archive>.meta`` the way MO2 does for its own Nexus downloads."""
    lines = [
        "[General]",
        f"gameName={MO2_GAME_NAMES.get(game, game)}",
        f"modID={mod.mod_id}",
        f"fileID={option.file_id}",
        f"url={_q(f'https://www.nexusmods.com/{game}/mods/{mod.mod_id}?tab=files&file_id={option.file_id}')}",
        f"name={_q(option.name)}",
        f"description={_q(option.description)}",
        f"modName={_q(mod.name)}",
        f"version={_q(option.version or mod.version)}",
        f"newestVersion={_q(mod.version)}",
        f"fileCategory={option.category}",
        f"category={mod.category_id or 0}",
        "repository=Nexus",
        "installed=false",
        "uninstalled=false",
        "paused=false",
        "removed=false",
        "",
    ]
    meta = archive.with_name(archive.name + ".meta")
    meta.write_text("\r\n".join(lines), encoding="utf-8", newline="")   # (as is: no \r\r\n on Windows)
    return meta
