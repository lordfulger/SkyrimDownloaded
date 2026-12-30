"""Is there a newer SkyrimDownloaded? Asks GitHub for the latest release."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from dataclasses import dataclass

from . import __version__

PORTABLE_NAME = "SkyrimDownloaded.exe"         # the single .exe, runs from anywhere
# The installer. Named so it sorts after the single .exe: versions before 1.17 update from
# the first .exe of a release.
SETUP_NAME = "SkyrimDownloadedSetup.exe"
LATEST_URL = "https://api.github.com/repos/lordfulger/SkyrimDownloaded/releases/latest"
RELEASES_PAGE = "https://github.com/lordfulger/SkyrimDownloaded/releases/latest"


@dataclass
class NewVersion:
    version: str
    page: str
    exe_url: str = ""
    sha256: str = ""         # GitHub publishes each release file's checksum
    size: int | None = None
    setup_url: str = ""      # the installer (SkyrimDownloadedSetup.exe), for installed copies
    setup_sha256: str = ""
    setup_size: int | None = None


def parse(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version or "")[:3]) or (0,)


class CheckFailed(RuntimeError):
    """GitHub couldn't be asked (offline, blocked, rate-limited...)."""


def _from_releases_page(current: str, timeout: float) -> NewVersion | None:
    """Fallback without GitHub's API (which allows 60 checks an hour per connection):
    github.com/<repo>/releases/latest redirects to the newest release's page."""
    req = urllib.request.Request(RELEASES_PAGE, method="HEAD",
                                 headers={"User-Agent": f"SkyrimDownloaded/{current}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final = resp.geturl()
    m = re.search(r"/releases/tag/(v?[\d.]+)", final)
    if not m:
        raise CheckFailed(f"unexpected releases page {final}")
    tag = m.group(1)
    if parse(tag) <= parse(current):
        return None
    base = RELEASES_PAGE.rsplit("/latest", 1)[0]
    return NewVersion(tag.lstrip("v"), f"{base}/tag/{tag}", f"{base}/download/{tag}/{PORTABLE_NAME}",
                      setup_url=f"{base}/download/{tag}/{SETUP_NAME}")


def check(url: str = LATEST_URL, current: str = __version__, timeout: float = 10.0,
          fallback: bool = True) -> NewVersion | None:
    """The newer release, or None if this is the latest. Raises CheckFailed (with the
    reason) if GitHub couldn't be asked at all."""
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": f"SkyrimDownloaded/{current}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as err:
        if getattr(err, "code", None) == 404:
            raise CheckFailed("GitHub says the SkyrimDownloaded project isn't there - it's probably "
                              "set to private, so the app can't see its releases") from None
        api_error = getattr(err, "reason", None) or err
        if not fallback:
            raise CheckFailed(f"GitHub didn't answer: {api_error}") from None
        try:
            return _from_releases_page(current, timeout)
        except Exception as err2:
            raise CheckFailed(f"GitHub didn't answer ({api_error}; {getattr(err2, 'reason', None) or err2})") from None
    tag = str(data.get("tag_name") or "")
    if not tag or data.get("draft") or data.get("prerelease") or parse(tag) <= parse(current):
        return None
    assets = data.get("assets") or []
    named = lambda name: next((a for a in assets if str(a.get("name", "")).lower() == name.lower()), None)
    asset = named(PORTABLE_NAME) or next((a for a in assets if str(a.get("name", "")).lower().endswith(".exe")
                                          and "setup" not in str(a.get("name", "")).lower()), {}) or {}
    setup = named(SETUP_NAME) or next((a for a in assets if "setup" in str(a.get("name", "")).lower()), {})
    sha = lambda a: str(a.get("digest") or "").split(":", 1)[1] if str(a.get("digest") or "").startswith("sha256:") else ""
    return NewVersion(tag.lstrip("v"), data.get("html_url") or RELEASES_PAGE,
                      asset.get("browser_download_url") or "", sha(asset), asset.get("size"),
                      setup.get("browser_download_url") or "", sha(setup), setup.get("size"))


# -- updating the .exe in place ------------------------------------------------------

def clean_env() -> dict:
    """Environment for programs this app starts, without the packed .exe's own settings.

    The .exe unpacks itself to a temporary folder and notes it in environment variables;
    a program started with those - above all a new SkyrimDownloaded.exe after an update -
    would look for its files in that folder, which is gone once this app closes
    ("Failed to load Python DLL ... python312.dll").
    """
    import os
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("_PYI_", "_MEIPASS")) and k not in ("TCL_LIBRARY", "TK_LIBRARY")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # tells a PyInstaller program it's started fresh
    return env


def running_exe() -> Path | None:
    """The .exe this is running from (None when running from source)."""
    return Path(sys.executable) if getattr(sys, "frozen", False) else None


def is_installed() -> bool:
    """Running from an installed copy (the installer puts its uninstaller next to the exe)?"""
    exe = running_exe()
    return bool(exe and (exe.parent / "unins000.exe").is_file())


def cache_folder() -> Path:
    from .nexuscache import cache_dir
    folder = cache_dir() / "updates"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def setup_url_for(version: str) -> str:
    """Where this version's installer is on GitHub."""
    base = RELEASES_PAGE.rsplit("/latest", 1)[0]
    return f"{base}/download/v{version}/{SETUP_NAME}"


def download_setup(found: NewVersion, folder: Path, progress=None, cancel=None) -> Path:
    """Download the installer and check it (checksum when GitHub gives one)."""
    from .downloader import download
    safe = "".join(c for c in str(found.version) if c.isalnum() or c in ".-") or "new"
    dest = folder / f"SkyrimDownloadedSetup-{safe}.exe"
    partial = folder / ".skyrimdl-partial"
    try:
        path = download([found.setup_url], dest, partial_dir=partial, expected_size=found.setup_size,
                        progress=progress, cancel=cancel)
    finally:
        try:
            partial.rmdir()
        except OSError:
            pass
    data = path.read_bytes()
    if found.setup_sha256 and hashlib.sha256(data).hexdigest().lower() != found.setup_sha256.lower():
        path.unlink()
        raise ValueError("The downloaded installer didn't match its checksum, so it wasn't used. Try again.")
    if not data.startswith(b"MZ") or len(data) < 1_000_000:
        path.unlink()
        raise ValueError("The download wasn't a complete installer, so it wasn't used.")
    return path


INSTALL_SCRIPT = r"""@echo off
rem SkyrimDownloaded updater: wait for the app to close, then run the new installer.
set "SETUP=%~1"
set "PID=%~2"
set "APP=%~4"
rem The folder the app runs from now. Without it the installer goes where it installed last
rem time, which is the wrong place once the folder has been moved.
set "DIR=%~5"
set /a TRIES=0
:wait
tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul
if errorlevel 1 goto run
set /a TRIES+=1
if %TRIES% GEQ 60 goto run
ping -n 2 127.0.0.1 >nul
goto wait
:run
if "%~3"=="silent" (
  "%SETUP%" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL /DIR="%DIR%"
  if not "%APP%"=="" start "" "%APP%"
) else (
  "%SETUP%"
)
del "%SETUP%" >nul 2>&1
del "%~f0" >nul 2>&1
"""


def start_install(setup: Path, pid: int, *, silent: bool = True):
    """Run the installer once this app has closed. Silent for updates: it installs over the
    folder this app runs from (not where it was installed first - the folder may have been
    moved) and the app is reopened when it's done. With its windows for a first install."""
    script = Path(tempfile.gettempdir()) / f"skyrimdl-install-{pid}.cmd"
    script.write_text(INSTALL_SCRIPT.replace("\n", "\r\n"), encoding="ascii")
    flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    app = running_exe() if silent else None  # reopened once the silent update is done
    inner = f'"{script}" "{setup}" {int(pid)} ' + ("silent" if silent else "manual") \
        + (f' "{app}" "{app.parent}"' if app else "")
    return subprocess.Popen(f'cmd.exe /d /s /c "{inner}"', close_fds=True, env=clean_env(),
                            creationflags=flags if sys.platform == "win32" else 0)


def can_write(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".skyrimdl-write-test"
        probe.write_text("x")
        probe.unlink()
        return True
    except OSError:
        return False


def update_target(current: Path) -> Path:
    """Where the new version goes: over the current .exe if its folder can be written to,
    otherwise %LOCALAPPDATA%\\SkyrimDownloaded\\app."""
    if can_write(current.parent):
        return current
    from .nexuscache import cache_dir
    return cache_dir() / "app" / "SkyrimDownloaded.exe"


def download_update(found: NewVersion, folder: Path, progress=None, cancel=None) -> Path:
    """Download the new .exe next to where it will go, and check its checksum."""
    from .downloader import download
    safe = "".join(c for c in str(found.version) if c.isalnum() or c in ".-") or "new"
    dest = folder / f"SkyrimDownloaded.update-{safe}.exe"  # per version: never resume another one's part
    partial = folder / ".skyrimdl-partial"
    try:
        path = download([found.exe_url], dest, partial_dir=partial,
                        expected_size=found.size, progress=progress, cancel=cancel)
    finally:
        try:
            partial.rmdir()  # only if empty
        except OSError:
            pass
    data = path.read_bytes()
    if found.sha256:
        if hashlib.sha256(data).hexdigest().lower() != found.sha256.lower():
            path.unlink()
            raise ValueError("The downloaded update didn't match its checksum, so it wasn't used. Try again.")
    elif not data.startswith(b"MZ") or len(data) < 1_000_000:
        path.unlink()  # no checksum to go by, and it isn't a program: don't put it in place
        raise ValueError("The download wasn't a complete SkyrimDownloaded.exe, so it wasn't used.")
    return path


SWAP_SCRIPT = r"""@echo off
rem SkyrimDownloaded updater: wait for the app to close, put the new version in place, start it.
set "NEW=%~1"
set "OLD=%~2"
set "PID=%~3"
set /a TRIES=0
:wait
tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul
if errorlevel 1 goto copy
set /a TRIES+=1
if %TRIES% GEQ 60 goto copy
ping -n 2 127.0.0.1 >nul
goto wait
:copy
set /a TRIES=0
:retry
copy /Y "%NEW%" "%OLD%" >nul 2>&1
if not errorlevel 1 goto started
set /a TRIES+=1
if %TRIES% GEQ 30 goto fail
ping -n 2 127.0.0.1 >nul
goto retry
:started
del "%NEW%" >nul 2>&1
if "%~4"=="nostart" goto end
start "" "%OLD%"
goto end
:fail
if "%~4"=="nostart" goto end
start "" "%NEW%"
:end
del "%~f0" >nul 2>&1
"""


def start_swap(new_exe: Path, target: Path, pid: int, *, start_after: bool = True):
    """Hand over to a small script that replaces the .exe once this app has closed."""
    script = Path(tempfile.gettempdir()) / f"skyrimdl-update-{pid}.cmd"
    script.write_text(SWAP_SCRIPT.replace("\n", "\r\n"), encoding="ascii")
    flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    # One command line, quoted the way cmd.exe wants: /s strips just the outer pair of quotes, so
    # paths with spaces (C:\Users\John Smith\AppData\Local\Temp) survive.
    inner = f'"{script}" "{new_exe}" "{target}" {int(pid)}' + ("" if start_after else " nostart")
    command = f'cmd.exe /d /s /c "{inner}"'
    return subprocess.Popen(command, close_fds=True, env=clean_env(),
                            creationflags=flags if sys.platform == "win32" else 0)
