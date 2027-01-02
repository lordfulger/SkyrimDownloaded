"""What every mod manager target can do."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

from ..downloader import archive_state, safe_file_name
from ..nexus import ModInfo
from ..selection import FileOption

PARTIAL_DIR_NAME = ".skyrimdl-partial"
IS_WINDOWS = sys.platform == "win32"


class ManagerError(RuntimeError):
    pass


def nxm_url(game: str, mod_id: int, file_id: int, *, key: str | None = None,
            expires: int | None = None, user_id: int | None = None) -> str:
    url = f"nxm://{game}/mods/{int(mod_id)}/files/{int(file_id)}"
    if key and expires:
        params = {"key": key, "expires": int(expires)}
        if user_id:
            params["user_id"] = int(user_id)
        url += "?" + urlencode(params)
    return url


def env_path(var: str, *parts: str) -> Path | None:
    base = os.environ.get(var)
    return Path(base, *parts) if base else None


class Target:
    """A place downloads go, and a mod manager that can take them."""

    name = "mod manager"
    #: Shortest gap between links sent to the manager.
    handoff_gap = 0.25
    #: Each link starts the manager's exe, which passes it to the running manager and exits.
    #: Waiting for that (up to this long) paces the links to how fast the manager takes them.
    handoff_wait = 15.0
    #: How many downloads to keep going in the manager at once (handoff mode).
    in_flight = 4
    #: A link whose download isn't seen starting is sent again.
    resends = True

    def __init__(self, game: str):
        self.game = game
        self._last_handoff = 0.0

    # -- where files go ---------------------------------------------------

    def downloads_dir(self) -> Path:
        raise NotImplementedError

    def partial_dir(self) -> Path:
        return self.downloads_dir() / PARTIAL_DIR_NAME

    def find_download(self, option: FileOption) -> tuple[Path | None, Path | None]:
        """This file in the downloads folder: (the finished archive, the part still downloading)."""
        try:
            folder = self.downloads_dir()
        except ManagerError:
            return None, None
        name = safe_file_name(option.file_name)
        done, part = folder / name, folder / (name + ".unfinished")
        return (done if done.is_file() else None), (part if part.is_file() else None)

    @staticmethod
    def _complete(path: Path, option: FileOption) -> bool:
        """Is this download all there? Its size says so, or else the archive itself: the size
        Nexus gives isn't always right, so only a file that is too small, or that says itself
        that its end is missing, is a download that went wrong."""
        size = path.stat().st_size
        if option.size_bytes and size == option.size_bytes:
            return True
        state = archive_state(path)
        if option.size_matches(size):
            return state != "cut"
        return state == "whole" or (state == "unknown" and size > (option.approx_bytes or 0))

    def _sized(self, option: FileOption) -> tuple[Path | None, bool]:
        done = self.find_download(option)[0]
        try:
            return done, bool(done) and self._complete(done, option)
        except OSError:
            return None, False

    def existing(self, option: FileOption) -> Path | None:
        """The archive if it's already in the downloads folder (all of it)."""
        done, right = self._sized(option)
        return done if right else None

    def wrong_size(self, option: FileOption) -> Path | None:
        """The archive if it's in the downloads folder but not all of it
        (a download that went wrong: the manager would only ask whether to download it again)."""
        done, right = self._sized(option)
        return done if done and not right else None

    def problems(self, mode: str) -> list[str]:
        """Things to fix before starting (missing folders, missing exe...)."""
        issues = []
        try:
            folder = self.downloads_dir()
            if mode == "direct" and not folder.exists():
                try:
                    folder.mkdir(parents=True, exist_ok=True)
                except OSError as err:
                    issues.append(f"Can't create the downloads folder {folder}: {err}")
        except ManagerError as err:
            issues.append(str(err))
        if mode == "handoff":
            try:
                self.exe()
            except ManagerError as err:
                issues.append(str(err))
        return issues

    # -- talking to the manager ------------------------------------------

    def exe(self) -> Path:
        raise NotImplementedError

    def handoff_args(self, url: str, install: bool) -> list[str]:
        raise NotImplementedError

    def handoff(self, url: str, install: bool = True) -> bool:
        """Ask the mod manager to download (and maybe install) an nxm:// link itself.
        True when the manager confirmed it took the link; False when that isn't known."""
        self._launch(self.handoff_args(url, install))
        return False

    def prepare(self, jobs, install: bool = False, now: bool = False, options=None, only=None,
                layout=None, redo=None):
        """Called before downloads start (MO2 writes its install plan here). May return the
        jobs in the order the manager will install them in. ``now``: nothing is downloaded,
        the manager is to install what it has (the Install mods button). ``only``: the file
        ids to install, out of ``jobs`` (updating a few mods of a list). ``layout``: where the
        whole list's mods go in the manager (Runner.layout). ``redo``: {file id: when it was asked} of the files to
        install again over themselves."""

    def gave_up(self, job) -> None:
        """Called when a file's download failed for good (MO2's installer stops waiting for it)."""

    def after_download(self, path: Path, mod: ModInfo, option: FileOption,
                       install: bool) -> str:
        """Called when this tool finished downloading a file. Returns a status note."""
        return "in the downloads folder"

    def _launch(self, args: list[str]) -> None:
        wait = self.handoff_gap - (time.monotonic() - self._last_handoff)
        if wait > 0:
            time.sleep(wait)
        try:
            from ..appupdate import clean_env
            kwargs = {"close_fds": True, "env": clean_env(), "stdin": subprocess.DEVNULL,
                      "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if IS_WINDOWS:
                kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
            proc = subprocess.Popen(args, **kwargs)
        except OSError as err:
            self._last_handoff = time.monotonic()
            raise ManagerError(f"Couldn't start {args[0]}: {err}") from None
        if self.handoff_wait:
            try:  # it hands the link to the running manager and exits; the first one may BE the manager
                proc.wait(timeout=self.handoff_wait)
            except subprocess.TimeoutExpired:
                pass
        self._last_handoff = time.monotonic()

    def download_state(self, option: FileOption) -> str:
        """Where the manager is with a file it was sent: "done" (in the downloads folder),
        "downloading" (an .unfinished file is there) or "" (not started yet / not seen)."""
        done, right = self._sized(option)
        if right:
            return "done"       # whatever else is next to it (a second copy that got stuck, say)
        if self.find_download(option)[1]:
            return "downloading"
        return "done" if done else ""


def process_running(image: str) -> bool | None:
    """Is a program with this file name (e.g. "ModOrganizer.exe") running? None when that
    can't be told (not Windows, or the check failed)."""
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return image.lower() in out.lower()
