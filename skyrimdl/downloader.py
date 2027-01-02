"""Download one file with resume, retries and progress."""

from __future__ import annotations

import errno
import http.client
import os
import re
import shutil
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from .nexus import USER_AGENT

CHUNK = 1024 * 1024
ProgressFn = Callable[[int, int | None], None]  # (bytes done, total or None)


class Cancelled(Exception):
    pass


class DownloadError(RuntimeError):
    pass


def safe_file_name(name: str) -> str:
    bad = '<>:"/\\|?*'
    cleaned = "".join("_" if c in bad or ord(c) < 32 else c for c in name).strip(" .")
    return cleaned or "download"


def disk_full(err: BaseException) -> bool:
    return isinstance(err, OSError) and (err.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1))
                                         or getattr(err, "winerror", None) in (39, 112))


_archives: dict[str, tuple] = {}        # path -> ((size, changed), what archive_state said)


def archive_state(path: Path, name: str = "") -> str:
    """Is this archive all there, by what it says itself about where it ends? Nexus's number for
    a file's size is wrong at times. "whole", "cut" (its end is missing), "no archive" (only its
    name says so) or "unknown" (.rar and others don't say). Read once, until the file changes."""
    st = os.stat(path)
    stamp = (st.st_size, st.st_mtime_ns)
    known = _archives.get(str(path))
    if known is None or known[0] != stamp:
        try:
            known = (stamp, _archive_state(path, st.st_size, name or Path(path).name))
        except OSError:         # something has it open this moment
            return "unknown"
        _archives[str(path)] = known
    return known[1]


def _archive_state(path: Path, size: int, name: str) -> str:
    with open(path, "rb") as fh:
        head = fh.read(32)
        if head.startswith(b"7z\xbc\xaf\x27\x1c"):
            # Its first 32 bytes say where its list of files is, which is the last thing in it.
            # (Zeros: it was never finished.)
            start, length = (int.from_bytes(head[i:i + 8], "little") for i in (12, 20))
            return "whole" if length and size >= 32 + start + length else "cut"
        if head.startswith((b"PK\3\4", b"PK\5\6")):
            fh.seek(max(0, size - 22 - 0xFFFF))         # its last record, with a comment behind it at most
            tail = fh.read()
            at = tail.rfind(b"PK\5\6")
            if at < 0 or at + 22 > len(tail) or at + 22 + int.from_bytes(tail[at + 20:at + 22], "little") > len(tail):
                return "cut"
            # It follows the list of files, or it is the end of another zip inside this one.
            # (Big ones have one more record between the two, or count round at 4 GB.)
            end = sum(int.from_bytes(tail[i:i + 4], "little") for i in (at + 12, at + 16))
            right = (size - len(tail) + at - end) % 2 ** 32 == 0 or tail[max(0, at - 20):at].startswith(b"PK\6\7")
            return "whole" if right else "unknown"
    if head.startswith(b"Rar!") or Path(name).suffix.lower() not in (".7z", ".zip", ".rar"):
        return "unknown"
    return "no archive"


def download(urls: list[str] | str, dest: Path, *, partial_dir: Path,
             expected_size: int | None = None, progress: ProgressFn | None = None,
             cancel: threading.Event | None = None, retries: int = 5,
             timeout: float = 60.0) -> Path:
    """Fetch ``urls`` (the next one after each failure) to ``dest``. Raises DownloadError when it
    doesn't come through, and OSError when it can't be saved here.

    The file is written to ``partial_dir`` first and moved into place only when
    complete, so a mod manager watching the folder never sees half a file.
    Stopping and starting again picks up where it left off.
    """
    if isinstance(urls, str):
        urls = [urls]
    partial_dir.mkdir(parents=True, exist_ok=True)
    part = partial_dir / (dest.name + ".part")
    last_error: Exception | None = None
    attempt = 0
    left = list(urls)       # the next one to ask is first
    saving = False          # (an OSError from a full disk isn't the connection's)

    while attempt <= retries:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        url = left[0]
        have = part.stat().st_size if part.exists() else 0
        if expected_size and have == expected_size:
            break
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if have and status != 206:
                    have = 0  # server ignored the range: start over
                length = resp.headers.get("Content-Length")
                total = expected_size if length is None else have + int(length)     # the server knows best
                mode = "ab" if have else "wb"
                done = have
                if progress:
                    progress(done, total)
                saving = True
                with open(part, mode) as out:
                    while True:
                        saving = False
                        if cancel is not None and cancel.is_set():
                            raise Cancelled()
                        chunk = resp.read(CHUNK)
                        saving = True
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
                saving = False
            size = part.stat().st_size
            if total and size < total:
                raise DownloadError(f"connection dropped at {size} of {total} bytes")
            if expected_size and size < expected_size and archive_state(part, dest.name) != "whole":
                part.unlink()       # all the server has, and it isn't the file
                raise DownloadError(f"got {size} bytes, Nexus says the file is {expected_size}")
            break
        except Cancelled:
            raise
        except urllib.error.HTTPError as err:
            last_error = err
            if err.code == 416 and part.exists():  # nothing after what is here
                whole = re.search(r"/(\d+)\s*$", err.headers.get("Content-Range") or "")
                if whole and int(whole.group(1)) == have:
                    break
                part.unlink()       # (another file's, then: start over)
            elif err.code in (401, 403, 404, 410):
                left.pop(0)     # link expired or mirror refused: not that one again
                if not left:
                    raise DownloadError(f"the download server refused the file ({err.code})") from None
        except (urllib.error.URLError, socket.timeout, ConnectionError, TimeoutError, ssl.SSLError,
                http.client.HTTPException, DownloadError) as err:
            last_error = err
        except OSError as err:
            if saving or disk_full(err):
                raise
            last_error = err
        if url is left[0]:
            left.append(left.pop(0))    # down or too busy: the next one meanwhile
        attempt += 1
        if attempt <= retries:
            _sleep(min(2 ** attempt, 30), cancel)
    else:
        raise DownloadError(f"download failed after {retries} retries: {last_error}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    try:
        os.replace(part, dest)
    except OSError:
        shutil.move(str(part), str(dest))  # different drive
    return dest


def _sleep(seconds: float, cancel: threading.Event | None) -> None:
    if cancel is None:
        time.sleep(seconds)
    elif cancel.wait(seconds):
        raise Cancelled()
