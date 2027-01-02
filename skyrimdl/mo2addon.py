"""The Mod Organizer 2 add-on that installs what SkyrimDownloaded downloaded.

MO2 can't be told from outside to install a download, but an MO2 add-on
(a Python plugin) can. SkyrimDownloaded writes an install plan
(``SkyrimDownloaded-install.json``) into the instance's downloads folder; the
add-on - "SkyrimDownloaded: install downloaded mods" under MO2's Tools menu -
installs those downloads in list order (installer / FOMOD windows still
appear as usual), skips mods already installed, then puts the mods in the
list's order in the left pane and switches them on. By itself it does that
while the rest still downloads: a mod is installed as soon as it and everything
above it in the list has arrived.

The add-on's source is kept here as text so the .exe can copy it into MO2's
``plugins`` folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

PLAN_FILE = "SkyrimDownloaded-install.json"
SKIP_FILE = "SkyrimDownloaded-install.skip.json"
PLUGIN_FILE = "SkyrimDownloaded.py"
STATUS_FILE = "mo2-installing.json"
#: An add-on that hasn't said anything about a plan after this long isn't looking at it.
ADDON_SILENT = 30.0
#: An add-on that stays on one install / stops reporting for this long: a window, or MO2 closed.
ADDON_QUIET = 120.0


#: What the add-on ticked in mods' installers, beside its status file (the same names in it).
OPTIONS_LOG = "mo2-options.txt"
TICKED_FILE = "mo2-ticked.jsonl"


def status_path() -> Path:
    """Where the add-on in MO2 says what it's doing. Not in MO2's downloads folder: MO2
    re-reads its whole downloads list whenever a file in there changes."""
    from .nexuscache import cache_dir
    return cache_dir() / STATUS_FILE


def read_status(plan: dict):
    """What the add-on last said about this plan, or None when it hasn't said anything."""
    try:
        status = json.loads(Path(plan.get("status") or "").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return status if isinstance(status, dict) and status.get("plan") == plan.get("id") else None


def status_text(status, plan: dict, now: float | None = None) -> str:
    """One line for the app's window: how far MO2 is with installing, or why it isn't."""
    import time
    now = time.time() if now is None else now
    if not plan.get("auto_install"):
        return ""
    if not status or status.get("plan") != plan.get("id"):
        try:
            age = now - float(plan.get("id") or 0)
        except ValueError:
            age = ADDON_SILENT + 1
        if age < ADDON_SILENT:
            return ""
        return ("MO2 isn't installing: its add-on hasn't answered - restart Mod Organizer 2 "
                "(close and open it) and keep it open")
    state, total = status.get("state"), status.get("total") or 0
    progress = f"MO2: {status.get('installed') or 0:,} of {total:,} installed"
    quiet = now - float(status.get("at") or 0) > ADDON_QUIET
    if state == "off":
        return ("MO2 isn't installing: it is switched off in MO2 (Settings > Plugins > "
                "SkyrimDownloaded Installer > auto_install)")
    if state == "stopped":
        return progress + " - it stopped with an error (MO2 shows it). Tools > \"SkyrimDownloaded: " \
                          "install downloaded mods\" in MO2 installs the rest"
    if state == "done":
        return progress
    if state == "questions":
        left = status.get("left") or 1
        return f"{progress} - the last {f'{left:,} need' if left > 1 else 'one needs'} you: answer the question in MO2"
    if state == "installing":
        text = f"{progress}, installing {status.get('now') or 'the next one'}"
        return text + " - there may be a window in MO2 waiting for you" if quiet else text
    if quiet:
        return progress + " - MO2 has gone quiet: is it still open?"
    if status.get("waiting_for"):
        if status.get("mode") == "end":
            return f"{progress} - MO2 installs once they've all arrived ({status.get('arrived') or 0:,} here)"
        return f"{progress}, waiting for {status['waiting_for']} to download"
    return progress


#: What the add-on is asked to do besides installing (next to the plan), and its answer (next to its status).
TODO_FILE = "SkyrimDownloaded-do.json"
DID_FILE = "mo2-did.json"


def ask_addon(downloads: Path, do) -> str:
    """Ask the add-on in the open MO2 to do these: [(what, name)] with what "plugin_on",
    "plugin_off", "mod_on", "mod_above" (the other mod), "mod_rename" (the new name), "restore"
    (a profile; the restore point's file) or "refresh" (MO2's F5). Returns what to ask addon_did about."""
    import time
    asked = f"{time.time():.3f}"
    path = status_path().with_name(DID_FILE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    _write_whole(Path(downloads) / TODO_FILE, json.dumps(
        {"id": asked, "at": time.time(), "answer": str(path), "do": [list(step) for step in do]}, indent=1))
    return asked


def addon_did(asked: str):
    """{"done": how many, "failed": [names]} once the add-on has done what it was asked; None before."""
    try:
        answer = json.loads(status_path().with_name(DID_FILE).read_text(encoding="utf-8"))
        if answer.get("id") == asked:
            return {"done": int(answer.get("done") or 0), "failed": list(answer.get("failed") or [])}
    except (OSError, ValueError, AttributeError):
        pass
    return None


def forget_request(downloads: Path, asked: str) -> None:
    """Take a request back that the add-on hasn't got to."""
    path = Path(downloads) / TODO_FILE
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("id") == asked:
            path.unlink()
    except (OSError, ValueError, AttributeError):
        pass


REDONE_FILE = "mo2-redone.json"


def still_to_redo(redo: dict) -> dict:
    """Of {file id: when it was asked to be installed again}, the ones the add-on hasn't done since."""
    try:
        done = json.loads(status_path().with_name(REDONE_FILE).read_text(encoding="utf-8"))
        return {f: at for f, at in redo.items() if float(done.get(str(f)) or 0) < at}
    except (OSError, ValueError, AttributeError, TypeError):
        return dict(redo)


_HEADS: dict = {}   # plan file -> ((size, changed), the plan without its mods)


def plan_head(downloads: Path):
    """The current install plan without its list of mods, or None. (The file is big and this
    is asked every few seconds: it's read again only when it changed.)"""
    path = downloads / PLAN_FILE
    try:
        st = path.stat()
        stamp = (st.st_size, st.st_mtime_ns)
        cached = _HEADS.get(str(path))
        if cached and cached[0] == stamp:
            return cached[1]
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    head = {k: v for k, v in plan.items() if k not in ("mods", "listed", "layout")} if isinstance(plan, dict) else None
    _HEADS[str(path)] = (stamp, head)
    return head


def installing_line(downloads: Path) -> str:
    """One line on how far MO2 is with installing the current plan ("" when there's nothing to say)."""
    head = plan_head(downloads)
    return status_text(read_status(head), head) if head else ""


def _separator(job) -> str:
    return getattr(job, "separator", None) or getattr(job.plan.entry, "section", "") or ""


def _write_whole(path: Path, text: str) -> None:
    """Write a file MO2's add-on reads while it runs: swapped in whole, so it never finds
    half of one (it looks every few seconds, and a plan for a long list is a big file)."""
    new = path.with_name(path.name + ".new")
    new.write_text(text, encoding="utf-8")
    for attempt in range(5):
        try:
            os.replace(new, path)
            return
        except PermissionError:         # Windows: the add-on has the old one open this instant
            time.sleep(0.05 * (attempt + 1))
        except OSError:
            break
    path.write_text(text, encoding="utf-8")
    try:
        new.unlink()
    except OSError:
        pass


#: Files that say a mod is there, as other mods' installers ask about them.
_TELLING = (".esp", ".esm", ".esl", ".dll", ".bsa")


def known_mods(jobs, cache=None, fetch=None, on_progress=None, cancel=None, budget: float = 300.0,
               workers: int = 8, downloads=None, lister=None) -> list:
    """What the list has, for the add-on's installer options: each mod's name and the plugin,
    DLL and BSA files its downloads bring. Those are read from the downloaded archive itself
    when it is in ``downloads`` (its index: nothing is unpacked), else from Nexus's file list
    of it (not an API request) - which Nexus no longer has for files older than mid-2026.
    A mod with a file neither could tell about is marked ``blind``: an option named after it
    then goes by the name. Only those few names are kept on disk (for a year) - a whole file
    list can be thousands of lines. ``budget``: seconds this may take; past it, or when
    stopped, the rest are blind."""
    import time
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from . import installers, listcheck
    from .downloader import safe_file_name
    fetch = fetch or listcheck.fetch_preview
    lister = lister or listcheck.list_archive
    mods: dict = {}
    work: dict = {}         # (address of Nexus's file list, archive's name) -> the mods it is of
    for job in jobs:
        mod_id = job.plan.entry.mod_id
        mods.setdefault(mod_id, {"id": mod_id, "name": job.plan.title, "files": set(), "blind": False})
        url = (getattr(job.option, "raw", None) or {}).get("content_preview_link") or ""
        archive = safe_file_name(str(getattr(job.option, "file_name", "") or "")) if downloads else ""
        work.setdefault((url, archive), set()).add(mod_id)

    year = 365 * 86400
    kept = (lambda key: cache.get(key, max_age=year)) if cache is not None else (lambda key: None)
    keep = cache.put if cache is not None else (lambda key, data: None)
    telling = lambda paths: sorted({base for base in (str(path).replace("\\", "/").rsplit("/", 1)[-1]   # noqa: E731
                                                      for path in paths) if base.lower().endswith(_TELLING)})

    def in_tree(tree) -> list:
        out, stack = [], [tree]
        while stack:
            node = stack.pop()
            for child in node.get("children") or []:
                if child.get("type") == "directory":
                    stack.append(child)
                else:
                    out.append(str(child.get("name") or ""))
        return telling(out)

    stopped = lambda: cancel is not None and cancel.is_set()   # noqa: E731
    deadline = time.monotonic() + budget

    def one(url, archive):
        """The telling names in this file, or None when nothing says."""
        if url and isinstance(kept("preview:names:" + url), list):
            return kept("preview:names:" + url)
        path = key = None
        if archive:
            path = Path(downloads) / archive
            try:
                key = f"preview:archive:{archive}|{path.stat().st_size}"
            except OSError:
                path = None
            else:
                if isinstance(kept(key), list):
                    return kept(key)
        if url:
            whole = kept("preview:" + url)                     # Check list's
            tree = listcheck.as_tree(whole)
            if tree is not None:
                if tree is not whole:                          # kept with every hash by an earlier version
                    keep("preview:" + url, tree)
                keep("preview:names:" + url, in_tree(tree))
                return in_tree(tree)
        if stopped() or time.monotonic() > deadline:
            return None
        if path is not None:
            paths = lister(path)
            if paths is not None:
                keep(key, telling(paths))
                installers.keep_list(path, paths, cache)        # its installer is looked at next
                return telling(paths)
        if url:
            tree = listcheck.as_tree(fetch(url, None))
            if tree is not None:
                keep("preview:names:" + url, in_tree(tree))
                return in_tree(tree)
        return None

    if work and budget > 0 and not stopped():
        pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="file-lists")
        try:
            waiting = {pool.submit(one, url, archive): ids for (url, archive), ids in work.items()}
            for done, future in enumerate(as_completed(waiting), 1):
                try:
                    found = future.result()
                except Exception:
                    found = None
                for mod_id in waiting[future]:
                    if found is None:
                        mods[mod_id]["blind"] = True
                    else:
                        mods[mod_id]["files"] |= set(found)
                if on_progress:
                    on_progress(done, len(waiting))
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    else:
        for mod in mods.values():
            mod["blind"] = True
    out = []
    for mod in mods.values():
        entry = {"id": mod["id"], "name": mod["name"], "files": sorted(mod["files"])}
        if mod["blind"]:
            entry["blind"] = True
        out.append(entry)
    return out


def installer_options(method: str, setup, jobs, cache=None, answers=None, **more):
    """What the plan tells the add-on about installer (FOMOD) options, for a method of
    working: the original way, nothing - MO2 shows each mod's window; assisted, it picks
    and shows the window where it isn't sure; automatic, it picks everything.
    ``answers``: the choices you made yourself (review.Answers.all())."""
    if method == "manual" or setup is None:
        return None
    from dataclasses import replace
    setup = replace(setup, when_unsure="default" if method == "automatic" else "ask")
    return {"setup": setup.to_dict(), "known": known_mods(jobs, cache, **more),
            "answers": answers or {}}


#: The longest name a mod is given in MO2. Windows (and MO2) can't open a file whose whole path
#: is over 259 characters, and the mod's name is part of it.
NAME_MOST = 100


def shorten(name: str, most: int = NAME_MOST) -> str:
    """A mod's name of at most ``most`` characters: what is said twice goes first, then the
    middle. The start (the mod) and the last part (which file of it) are what tells them apart."""
    import re
    if len(name) <= most:
        return name
    parts: list = []
    for part in name.split(" - "):
        if part.strip().lower() not in [p.strip().lower() for p in parts]:
            parts.append(part)

    def cut(text, room):
        if len(text) > room:
            text = text[:room + 1]
            text = text[:text.rfind(" ")] if " " in text[room // 2:] else text[:room]
        return re.sub(r"[\s.,&(\[_-]+$", "", text)

    whole = " - ".join(parts)
    if len(whole) <= most:
        return cut(whole, most)
    last = cut(parts[-1], most - 3 - min(20, most // 2)) if len(parts) > 1 else ""
    first = cut(" - ".join(parts[:-1]) if last else whole, most - len(last) - 3 if last else most)
    return f"{first} - {last}" if last else first


def mo2_name(name: str) -> str:
    """A mod's name as MO2 makes a folder of it: without what Windows doesn't take in a name.
    (The add-on's clean_name is the same.)"""
    import re
    name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", " ".join(name.split())).split()).rstrip(". ")
    return "" if re.fullmatch(r"(?i)con|prn|aux|nul|com[1-9]|lpt[1-9]", name) else name


def write_plan(downloads: Path, jobs, auto_install: bool = False, install_now: bool = False,
               options: dict | None = None, only=None, layout: dict | None = None,
               redo: dict | None = None) -> Path:
    """Write the install plan for these download jobs (list order). With
    ``auto_install`` the add-on installs them by itself, in list order, as they arrive.
    ``install_now`` (the Install mods button): it installs the ones that are downloaded,
    now, and doesn't wait for the others. ``options`` (see installer_options): the add-on
    ticks the mods' installer options itself. ``only``: the file ids to install; ``jobs`` is
    still the whole list, for the names and so that nothing else of it gets replaced.
    ``layout`` (Runner.layout): the separators and which one each of the list's mods goes under,
    also the ones that aren't installed now. ``redo``: {file id: when it was asked} of the ones to
    install again, over themselves, though they are installed."""
    import time
    from .downloader import safe_file_name
    per_mod: dict[int, int] = {}
    for job in jobs:
        per_mod[id(job.plan)] = per_mod.get(id(job.plan), 0) + 1
    mods, taken = [], set()
    for job in jobs:
        # A mod with several files (e.g. main file + patch) becomes one MO2 mod per file,
        # so installing the second doesn't ask to merge/replace the first.
        name = job.plan.title if per_mod[id(job.plan)] == 1 else f"{job.plan.title} - {job.option.name}"
        name = shorten(mo2_name(name)) or f"Mod {job.plan.entry.mod_id}"
        # Each gets a name of its own: MO2 installs under it without asking (two mods with one
        # name would make it ask whether to merge or replace).
        for more in (f" ({job.plan.entry.mod_id})", f" ({job.plan.entry.mod_id}-{job.option.file_id})"):
            if name.lower() not in taken:
                break
            name += more
        taken.add(name.lower())
        mods.append({
            "name": name,
            "mod_id": job.plan.entry.mod_id,
            "file_id": job.option.file_id,
            "file": job.option.name,
            "archive": safe_file_name(job.option.file_name),
            "separator": _separator(job),
        })
        older = job.plan.older_files(job.option.file_id)
        if older:       # what it took the place of on Nexus: installed over that, not next to it
            mods[-1]["replaces"] = older
        if redo and job.option.file_id in redo:
            mods[-1]["redo"] = redo[job.option.file_id]
    path = downloads / PLAN_FILE
    downloads.mkdir(parents=True, exist_ok=True)
    plan = {"format": 1, "id": f"{time.time():.3f}", "auto_install": bool(auto_install),
            "install_now": bool(install_now), "status": str(status_path()), "mods": mods}
    if only is not None:
        plan["listed"] = [{k: m[k] for k in ("mod_id", "file_id", "archive")} for m in mods]
        plan["mods"] = [m for m in mods if m["file_id"] in only]
    if layout:
        plan["layout"] = layout
    if options:
        plan.update(options=True, setup=options.get("setup") or {}, known=options.get("known") or [],
                    answers=options.get("answers") or {})
    try:
        status_path().parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    _write_whole(path, json.dumps(plan, indent=1))
    return path


_giving_up = threading.Lock()


def write_given_up(downloads: Path, file_id: int, damaged: bool = False) -> None:
    """Tell the add-on that this file of the current plan isn't coming (its download failed),
    so it doesn't hold up installing the mods below it. ``damaged``: it is there, but not all
    of it - the add-on doesn't install that one by itself."""
    with open(downloads / PLAN_FILE, encoding="utf-8") as fh:
        found = re.search(r'"id": "([^"]*)"', fh.read(200))     # (write_plan puts it first; the rest is long)
    plan_id = found.group(1) if found else None
    path = downloads / SKIP_FILE
    with _giving_up:            # downloads fail side by side
        try:
            known = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        same = known.get("plan") == plan_id
        files = set(known.get("files") or []) if same else set()
        bad = set(known.get("damaged") or []) if same else set()
        files.add(int(file_id))
        if damaged:
            bad.add(int(file_id))
        _write_whole(path, json.dumps({"plan": plan_id, "files": sorted(files), "damaged": sorted(bad)}))


def plugins_folder(mo2_exe: Path) -> Path:
    return Path(mo2_exe).parent / "plugins"


def install_addon(mo2_exe: Path) -> Path:
    """Copy the add-on into MO2's plugins folder. Returns where it went."""
    folder = plugins_folder(mo2_exe)
    if not folder.is_dir():
        raise FileNotFoundError(f"MO2's plugins folder wasn't found next to {mo2_exe}")
    target = folder / PLUGIN_FILE
    target.write_text(PLUGIN_SOURCE, encoding="utf-8")
    return target


def addon_installed(mo2_exe: Path) -> bool:
    try:
        return (plugins_folder(mo2_exe) / PLUGIN_FILE).read_text(encoding="utf-8") == PLUGIN_SOURCE
    except OSError:
        return False


def addon_out_of_date(mo2_exe: Path) -> bool:
    """The add-on is in MO2, but it's the one of another SkyrimDownloaded version."""
    return (plugins_folder(mo2_exe) / PLUGIN_FILE).is_file() and not addon_installed(mo2_exe)


PLUGIN_SOURCE = r'''"""SkyrimDownloaded installer for Mod Organizer 2.

Tools menu > "SkyrimDownloaded: install downloaded mods" installs the mods
SkyrimDownloaded downloaded for this instance, in the order of your list,
then puts them in that order in the left pane and switches them on.
Installer (FOMOD) options are chosen for you when SkyrimDownloaded's plan says so
(Assisted and Automatic); otherwise their windows appear as usual. An archive that
needs its data folder set gets that done when one folder clearly is the one. Mods
already installed are skipped.
By itself it installs while the rest still downloads: each mod as soon as it and
everything above it in the list has arrived.
Made by SkyrimDownloaded - https://github.com/lordfulger/SkyrimDownloaded
"""

import configparser
import json
import os
import re

import mobase

try:
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton
except ImportError:  # MO2 before 2.5
    try:
        from PyQt5.QtCore import QTimer
        from PyQt5.QtGui import QIcon
        from PyQt5.QtWidgets import QApplication, QMessageBox, QPushButton
    except ImportError:  # outside MO2 (tests)
        QIcon = QApplication = QMessageBox = QPushButton = QTimer = None

import time

STATE_FILE = "SkyrimDownloaded-install.state.json"
SEPARATOR = "_separator"
WAIT_BEFORE_ASKING = 10 * 60  # seconds without a new download before asking about missing ones
ARCHIVES = (".7z", ".zip", ".rar", ".fomod", ".001", ".omod")   # what MO2's installers take
QUICK_INSTALL = ("Simple Installer", "silent")   # MO2's own installer for mods without options
ROUND = 25          # mods installed in one go while downloading; then the downloads are looked at again
LOOK_AGAIN = 15     # with nothing new in the folder, still work it all out every this many looks

PLAN_FILE = "SkyrimDownloaded-install.json"
SKIP_FILE = "SkyrimDownloaded-install.skip.json"
STILL_OFF_FILE = "mo2-still-off.json"
REDONE_FILE = "mo2-redone.json"     # {file id: when it was asked}, next to the status file
TODO_FILE = "SkyrimDownloaded-do.json"
ASKED_LATELY = 3600     # seconds: a request older than this was for an MO2 that wasn't open
TITLE = "SkyrimDownloaded"
TOOL_NAME = "SkyrimDownloaded Installer"
OPTIONS_LOG = "mo2-options.txt"     # what was ticked in each mod's installer, next to the status file
TICKED_FILE = "mo2-ticked.jsonl"    # the same for the app, of every install: one line each

HISTORY_FILE = "mo2-history.txt"    # what every round did, across MO2's restarts
HISTORY_MOST = 2_000_000            # bytes: then the older half goes
QUICK_NOTE = "quick_install_changed"    # kept in MO2's own settings, beside the one it is about

PARTS = @PARTS@


def _load_parts():
    """SkyrimDownloaded's own rules (My setup, deciding, reading a mod's installer): the
    same text the app runs, as three modules of a package made up here."""
    import sys
    import types
    package = types.ModuleType("skyrimdownloaded_parts")
    package.__path__ = []
    sys.modules[package.__name__] = package
    for name in ("setup", "gameversion", "decide", "fomod"):
        module = types.ModuleType(package.__name__ + "." + name)
        module.__package__ = package.__name__
        sys.modules[module.__name__] = module
        exec(compile(PARTS[name], "SkyrimDownloaded-" + name + ".py", "exec"), module.__dict__)
        setattr(package, name, module)
    return package


PARTS_ERROR = ""
try:
    parts = _load_parts()
except Exception as error:      # installer options are then MO2's own windows, as before
    parts = None
    PARTS_ERROR = f"{type(error).__name__}: {error}"

#: Set while this add-on installs: its own installers answer MO2 only then ("run"), and the
#: options installer only when the plan asks for it ("on").
#: "later": a mod that needs a window is put off, "why" says what for.
PICKING = {"on": False, "run": False, "later": False, "why": "", "plan": object(), "notes": []}

#: Files beside a mod's data folder that nobody misses (MO2's Quick Install thinks the same).
BORING = (".txt", ".pdf", ".md", ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".doc", ".docx", ".rtf", ".odt",
          ".htm", ".html", ".url")


class NotSure(Exception):
    """This one is for MO2's own window."""


HISTORY = {"path": None, "held": []}


def history(text):
    """One line in the log of this add-on's own (MO2 starts its log anew each time)."""
    held = HISTORY["held"]
    held.append(time.strftime("%Y-%m-%d %H:%M:%S  ") + " ".join(str(text).split()))
    if not HISTORY["path"]:
        del held[:-200]         # until a list says where it goes
        return
    try:
        with open(HISTORY["path"], "a", encoding="utf-8") as fh:
            fh.write("\n".join(held) + "\n")
    except Exception:
        pass
    held.clear()


def history_of(plan):
    """Where the log goes: next to the status file. One that got long loses its older half."""
    if not plan.get("status"):
        return
    path = HISTORY["path"] = os.path.join(os.path.dirname(plan["status"]), HISTORY_FILE)
    try:
        if os.path.getsize(path) > HISTORY_MOST:
            with open(path, "rb") as fh:
                fh.seek(-(HISTORY_MOST // 2), 2)
                fh.readline()
                rest = fh.read()
            with open(path + ".new", "wb") as fh:
                fh.write(rest)
            os.replace(path + ".new", path)
    except OSError:
        pass


def clean_name(name):
    """A mod's name as MO2 makes a folder of it (SkyrimDownloaded's mo2_name)."""
    name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", " ".join(str(name or "").split())).split()).rstrip(". ")
    return "" if re.fullmatch(r"(?i)con|prn|aux|nul|com[1-9]|lpt[1-9]", name) else name


def start_picking(organizer, plan, later=False):
    """From here to stop_picking this add-on is installing, and its own installers answer MO2:
    the one that sets an archive's data folder (unless switched off), and - when the plan says
    so ("options"), with what the list has ("known") and My setup ("setup") - the ones that
    tick a mod's installer options. ``later``: an archive that needs a window of MO2's isn't
    installed now (see _window)."""
    PICKING["on"] = False
    PICKING.update(later=bool(later), why="")
    history_of(plan)
    PICKING["asked"] = bool(plan.get("options"))
    if PICKING.get("plan") != plan.get("id"):
        status = plan.get("status")
        PICKING.update(plan=plan.get("id"), notes=[], logged=False, known=None, setup=None,
                       log=os.path.join(os.path.dirname(status), OPTIONS_LOG) if status else None)

    def wanted(setting):
        try:
            value = organizer.pluginSetting(TOOL_NAME, setting)
            return value is None or bool(value)
        except Exception:
            return True
    PICKING["run"] = True
    PICKING["data"] = wanted("data_folder")
    if parts is None or not plan.get("options") or not wanted("pick_options"):
        return
    if PICKING.get("known") is None:
        PICKING.update(known=parts.fomod.Known(plan.get("known") or []),
                       setup=parts.setup.Setup.from_dict(plan.get("setup") or {}))
    PICKING["answers"] = plan.get("answers") or {}
    PICKING["on"] = True


def stop_picking():
    PICKING["on"] = PICKING["run"] = PICKING["later"] = False


def _window(mod, why):
    """This one needs a window of MO2's: what its installer here answers. While those wait for
    the end, the install is cancelled (the list goes on with the next mod, and comes back to
    this one); else it is left to MO2, which then shows its window."""
    if PICKING.get("later"):
        PICKING["why"] = why
        return mobase.InstallResult.CANCELED
    _note(mod, "window", why=why)
    return mobase.InstallResult.NOT_ATTEMPTED


def _note(mod, how, why="", patches=0, unsure=(), picks=(), where="", left=(), packages=()):
    """Remember what was done about one mod's install, and write it down.
    ``how``: "picked" (installer options), "data" (its data folder was set), "packages"
    (its packages were chosen) or "window" (left to MO2's own window)."""
    PICKING.setdefault("notes", []).append({"mod": mod, "how": how, "why": why, "patches": patches,
                                            "unsure": list(unsure), "where": where, "left": list(left)})
    path = PICKING.get("log")
    if not path:
        return
    try:
        ticked = {"ticked": {p.where: list(p.picked) for p in picks}} if how == "picked" else {}
        with open(os.path.join(os.path.dirname(path), TICKED_FILE), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(ticked, mod=mod), ensure_ascii=False) + "\n")
    except Exception:
        pass
    lines = []
    if not PICKING.get("logged"):
        lines.append("What SkyrimDownloaded decided while MO2 installed your list, mod by mod (the last run).\n"
                     "(?) = left as the author or MO2's window has it, without knowing better.\n")
    extra = f"   [{patches} for mods in your list]" if patches else ""
    if how == "picked":
        lines.append(f"{mod}{extra}")
        for pick in picks:
            names = ", ".join(pick.picked) or "nothing"
            lines.append(f"    {pick.step or 'Options'} > {pick.group or 'Options'}: {names}   - {pick.reason}"
                         + ("" if pick.certain else "  (?)"))
        lines += [f"    note: {text}" for text in unsure if not any(text.endswith(p.reason) for p in picks)]
    elif how == "data":
        lines.append(f"{mod}   data folder: {where}")
        if left:
            lines.append("    not installed (outside it): " + ", ".join(left))
            if any(name.lower().endswith((".dll", ".exe")) for name in left):
                lines.append("    ! programs and DLLs beside a data folder usually belong in the game folder, "
                             "not in a mod: copy them there yourself")
    elif how == "packages":
        lines.append(f"{mod}   packages{extra}")
        lines += [f"    {name}: {'installed' if took else 'left out'}   - {reason}" + ("" if sure else "  (?)")
                  for name, took, reason, sure in packages]
    else:
        lines.append(f"{mod}   -> MO2's own window: {why}")
    if not PICKING.get("logged"):
        try:
            os.replace(path, path.replace(".txt", "-old.txt"))      # the run before this one
        except OSError:
            pass
    try:
        with open(path, "a" if PICKING.get("logged") else "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        PICKING["logged"] = True
    except OSError:
        pass


def _data_folders(tree, valid, deep=8):
    """The folders of an archive that look like the game's Data folder, each the topmost of
    its branch: [(path, folder)], the nearest to the top first."""
    found, level = [], [("", tree)]
    for _ in range(deep):
        below = []
        for path, folder in level:
            for i in range(len(folder)):
                entry = folder[i]
                if not entry.isDir():
                    continue
                where = path + entry.name()
                if valid(entry):
                    found.append((where, entry))
                else:
                    below.append((where + "/", entry))
        level = below
        if not level:
            break
    return found


def _files(folder):
    """[(path inside the folder, entry)] of every file in it."""
    out = []

    def see(parent, entry):
        if not entry.isDir():
            out.append(((parent + entry.name()).replace("\\", "/"), entry))
        return mobase.IFileTree.CONTINUE

    folder.walk(see, "/")
    return out


def _build(tree, items):
    """A new tree for MO2 with these files of the archive: [(where it goes, entry)], a later
    one replacing an earlier one in the same place. Believed only if every file came out
    where it was meant to go, and nothing else is there."""
    placed = {}
    for where, entry in items:
        placed[where.lower()] = (where, entry)
    policy = getattr(mobase.IFileTree, "InsertPolicy", mobase.IFileTree).REPLACE
    new = tree.createOrphanTree()
    for where, entry in placed.values():
        new.copy(entry, where.replace("/", "\\"), policy)
    if {path.lower() for path, _ in _files(new)} != set(placed):
        raise RuntimeError("the files didn't come out as laid out")
    return new


def _installer_file(tree):
    """(the archive's fomod/ModuleConfig.xml, the folder everything sits in), found the way
    MO2's own installer finds it: at the top, or inside the one folder that holds it all."""
    base = []
    for _ in range(10):
        folder = tree.find("fomod")
        if folder is not None and folder.isDir():
            entry = folder.find("ModuleConfig.xml")
            if entry is not None and entry.isFile():
                wizard = tree.find("wizard.txt")
                return entry, "/".join(base), wizard is not None and wizard.isFile()
            return None, "/".join(base), False
        if len(tree) == 1 and tree[0].isDir():
            base.append(tree[0].name())
            tree = tree[0]
        else:
            break
    return None, "", False


def _own_installer(tree):
    """What an archive brings that MO2 has a window for, in words, or ""."""
    for _ in range(10):
        folder = tree.find("fomod")
        if folder is not None and folder.isDir():
            if folder.find("ModuleConfig.xml") is not None:
                return "it has options to choose from"
            if folder.find("script.cs") is not None or folder.find("script.xml") is not None:
                return "it has an installer script"
        if tree.find("wizard.txt") is not None:
            return "it has a BAIN wizard"
        if len(tree) != 1 or not tree[0].isDir():
            break
        tree = tree[0]
    return ""


_PLAN = {}      # path -> (which file it was, what it says): 2 MB for a long list, looked at every few seconds


def read_plan_file(downloads):
    path = os.path.join(downloads, PLAN_FILE)
    stat = os.stat(path)
    stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    if _PLAN.get(path, (None,))[0] == stamp:
        return _PLAN[path][1]
    with open(path, encoding="utf-8") as fh:
        plan = json.load(fh)
    again = [entry for entry in plan.get("mods") or () if entry.get("redo")]
    done = redone(plan) if again else {}
    for entry in again:         # done already, for this plan or the one before it
        if float(done.get(str(entry.get("file_id"))) or 0) >= float(entry["redo"]):
            del entry["redo"]
    _PLAN.clear()
    if not any(entry.get("redo") for entry in again):       # (those change while they're done)
        _PLAN[path] = (stamp, plan)
    return plan


def redone(plan, entry=None):
    """{file id: when it was asked} of the mods installed again over themselves. ``entry``: one more."""
    done = {}
    path = os.path.join(os.path.dirname(plan.get("status") or ""), REDONE_FILE)
    try:
        with open(path, encoding="utf-8") as fh:
            done = dict(json.load(fh))
    except Exception:
        pass
    if entry is not None and plan.get("status"):
        done[str(entry.get("file_id"))] = entry["redo"]
        try:
            with open(path + ".new", "w", encoding="utf-8") as fh:
                json.dump(done, fh)
            os.replace(path + ".new", path)
        except OSError:
            pass
    return done


def read_plan(downloads):
    return read_plan_file(downloads).get("mods") or []


def done_plans(downloads):
    try:
        with open(os.path.join(downloads, STATE_FILE), encoding="utf-8") as fh:
            return set(json.load(fh).get("done") or [])
    except Exception:
        return set()


def given_up(downloads, plan_id):
    """File ids of this plan that SkyrimDownloaded stopped waiting for (the download failed)."""
    try:
        with open(os.path.join(downloads, SKIP_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
        return set(int(f) for f in data.get("files") or []) if data.get("plan") == plan_id else set()
    except Exception:
        return set()


def damaged(downloads, plan_id):
    """File ids of this plan whose download isn't the size Nexus gives: not installed by itself."""
    try:
        with open(os.path.join(downloads, SKIP_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
        return set(int(f) for f in data.get("damaged") or []) if data.get("plan") == plan_id else set()
    except Exception:
        return set()


def waiting_for(steps, gone=()):
    """The steps whose download is still expected."""
    return [s for s in steps if not s[1] and int(s[0].get("file_id") or 0) not in gone]


def ready_steps(steps, gone=()):
    """What can be installed now without leaving the list's order: everything above the
    first download that is still on its way."""
    ready = []
    for step in steps:
        if not step[1]:
            if int(step[0].get("file_id") or 0) in gone:
                continue
            break
        ready.append(step)
    return ready


def installable(archive):
    """Is this download something MO2 can install as a mod? A tool's .exe, a .pdf... isn't:
    MO2 only says the file format isn't supported."""
    return str(archive).lower().endswith(ARCHIVES)


def hide_download(archive):
    """Hide an installed download in MO2's Downloads tab: removed=true in its .meta, which is
    what MO2's own "hide" does (MO2 hides by itself only what is installed from that tab).
    The file stays where it is; "Un-Hide All" in that tab brings the entry back."""
    meta = archive + ".meta"
    info = _read_meta(meta)
    if info is None or info[2]:
        return False
    try:
        with open(meta, "rb") as fh:
            data = fh.read()
        end = b"\r\n" if b"\r\n" in data else b"\n"
        lines = data.split(end)
        for i, line in enumerate(lines):
            if line.strip().lower().startswith(b"removed="):
                lines[i] = b"removed=true" + line[len(line.rstrip()):]      # the line's own ending stays
                break
        else:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += [b"removed=true", b""]
        with open(meta + ".new", "wb") as fh:
            fh.write(end.join(lines))
        os.replace(meta + ".new", meta)
        return True
    except Exception:
        return False


def one_round(steps, most):
    """The steps up to the ``most``-th one that still has to be installed."""
    left = most
    for i, step in enumerate(steps):
        if step[1] and not step[2]:
            left -= 1
            if left < 0:
                return steps[:i]
    return steps


def write_status(plan, **what):
    """Tell SkyrimDownloaded how far this is. The plan says where (never the downloads
    folder: MO2 re-reads all its downloads when a file in there changes)."""
    path = plan.get("status")
    if not path:
        return
    try:
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump(dict(what, plan=plan.get("id"), at=time.time()), fh)
        os.replace(path + ".new", path)
    except Exception:
        pass


def mark_done(downloads, plan_id):
    done = done_plans(downloads) | {plan_id}
    with open(os.path.join(downloads, STATE_FILE), "w", encoding="utf-8") as fh:
        json.dump({"done": sorted(done)}, fh)


def still_off(plan, names=None):
    """The mods installed but not switched on yet: kept in a file next to the status, for when
    MO2 is closed in between. ``names``: write these down instead."""
    if not plan.get("status"):
        return []
    path = os.path.join(os.path.dirname(plan["status"]), STILL_OFF_FILE)
    try:
        if names is None:
            with open(path, encoding="utf-8") as fh:
                return [str(name) for name in json.load(fh)]
        if names:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(names, fh)
        elif os.path.exists(path):
            os.remove(path)
    except Exception:
        pass
    return []


def separator_name(title):
    """The mod name of the separator called ``title``: it is a folder, so without what Windows
    doesn't take in a name."""
    name = " ".join(re.sub(r'[<>:"/\\\\|?*\x00-\x1f]+', " ", str(title or "")).split()).rstrip(". ")
    return name + SEPARATOR if name else ""


def make_separators(organizer, names):
    """Create these separators in MO2. They are in its mod list once it has refreshed."""
    for name in names:
        try:
            if organizer.createMod(mobase.GuessedString(name)) is not None:
                continue
        except Exception:
            pass
        # Else by hand: a separator is just an empty mod folder whose name ends in "_separator".
        folder = os.path.join(organizer.modsPath(), name)
        os.makedirs(folder, exist_ok=True)
        meta = os.path.join(folder, "meta.ini")
        if not os.path.exists(meta):
            with open(meta, "w", encoding="utf-8") as fh:
                fh.write("[General]\nmodid=0\nversion=\nnewestVersion=\ncategory=\ninstallationFile=\n")
    try:
        organizer.refresh()
    except Exception:
        pass


def _priority(mod_list, name):
    try:
        return mod_list.priority(name)
    except Exception:
        return -1


def _left_pane(organizer, mod_list):
    """Mods (and separators) from the top of the left pane down (lowest priority first).
    Without MO2's own: the overwrite folder and backups have no place of their own."""
    at = {}
    for name in mod_list.allMods():
        place = _priority(mod_list, name)
        if place >= 0 and not _is(_get_mod(organizer, mod_list, name), "isOverwrite", "isBackup"):
            at[name] = place
    return sorted(at, key=at.get)


def _is(mod, *what):
    for ask in what:
        try:
            if getattr(mod, ask)():
                return True
        except Exception:
            pass
    return False


def _keep(order):
    """The longest run of these numbers that already goes up: everything else moves around it."""
    import bisect
    ends, at, before = [], [], [None] * len(order)
    for i, n in enumerate(order):
        j = bisect.bisect_left(ends, n)
        before[i] = at[j - 1] if j else None
        if j == len(ends):
            ends.append(n)
            at.append(i)
        else:
            ends[j], at[j] = n, i
    kept, i = set(), at[-1] if at else None
    while i is not None:
        kept.add(order[i])
        i = before[i]
    return kept


def put_in_order(mod_list, now, wanted):
    """Make the left pane ``wanted`` (it is ``now``), with as few moves as it takes."""
    place = {name: i for i, name in enumerate(now)}
    kept = _keep([place[name] for name in wanted])
    now, last = list(now), None
    for name in wanted:
        if place[name] not in kept:
            now.remove(name)
            to = now.index(last) + 1 if last is not None else 0
            now.insert(to, name)
            mod_list.setPriority(name, to)      # MO2 takes it out and puts it in there, too
        last = name


def keep_order(organizer):
    """Copy the order as it is, under the name MO2 gives its own backups of it: the restore
    button above the left pane lists it."""
    try:
        import shutil
        path = os.path.join(organizer.profilePath(), "modlist.txt")
        shutil.copyfile(path, path + time.strftime(".%Y_%m_%d_%H_%M_%S"))
        return True
    except Exception:
        return False


def _the_games_own(name):
    """The game's own: DLC, Creation Club and files MO2 doesn't manage."""
    return name.startswith(("DLC: ", "Creation Club: ", "Unmanaged: "))


def arrange(organizer, plan, mod_names, new_names=None, layout=None, downloads=None):
    """Put the mods under the list's separators, in the list's order.

    The newly installed ones, and when the layout says ``organize`` also every mod that isn't
    under a separator yet (one that isn't in the list goes under a separator of its own, last).
    What is under a separator stays there, and so do the game's own (DLC, Creation Club). A
    missing separator is made where the list has it among the ones that are there.
    Returns (how many mods that were there already got a place, was the old order kept)."""
    mod_list = organizer.modList()
    if layout is None:      # (a plan from before 1.24)
        layout = {"organize": False, "mods": plan, "separators": list(dict.fromkeys(
            e.get("separator") for e in plan if e.get("separator")))}
    organize = bool(layout.get("organize"))
    new = [n for n in dict.fromkeys(mod_names if new_names is None else new_names) if n]
    entry_of = {name: entry for entry, name in zip(plan, mod_names) if name}

    listed = layout.get("mods") or []
    by_file, by_archive, by_mod = {}, {}, {}
    for i, e in enumerate(listed):
        by_file.setdefault((int(e.get("mod_id") or 0), int(e.get("file_id") or 0)), i)
        if e.get("archive"):
            by_archive.setdefault(str(e["archive"]).lower(), i)
        by_mod.setdefault(int(e.get("mod_id") or 0), i)
    places = {}

    def place(name):
        """Where the list has this mod (its place in it), or None."""
        if name not in places:
            at = None
            entry = entry_of.get(name)
            if entry is not None:
                at = by_file.get((int(entry.get("mod_id") or 0), int(entry.get("file_id") or 0)))
            if at is None:
                mod_id, files, archive = mod_source(_get_mod(organizer, mod_list, name), downloads)
                at = min((by_file[(mod_id, f)] for f in files if (mod_id, f) in by_file), default=None)
                if at is None and archive:
                    at = by_archive.get(archive)
                if at is None and mod_id:
                    at = by_mod.get(mod_id)     # another version of it
            places[name] = at
        return places[name]

    pane = _left_pane(organizer, mod_list)
    new = [n for n in new if n in pane]
    is_new = set(new)
    todo = list(new)        # what gets a place now
    if organize:
        for name in pane:
            if name.endswith(SEPARATOR):
                break
            if name not in is_new and not _the_games_own(name) \
                    and not _is(_get_mod(organizer, mod_list, name), "isForeign"):
                todo.append(name)
    where = {}              # mod -> its separator
    for name in todo:
        at = place(name)
        where[name] = separator_name(listed[at].get("separator") if at is not None else
                                     layout.get("own") if organize else "")
    if not todo:
        return 0, False

    # The separators that are needed, and aren't there.
    order = [n for n in dict.fromkeys(separator_name(t) for t in [*(layout.get("separators") or ()),
                                                                 layout.get("own") or ""]) if n]
    have = {n.lower(): n for n in pane if n.endswith(SEPARATOR)}
    order = [have.get(n.lower(), n) for n in order]
    where = {name: have.get(sep.lower(), sep) for name, sep in where.items()}
    needed = set(where.values())
    made = [n for n in order if n in needed and n.lower() not in have]
    if made:
        make_separators(organizer, made)
        pane = _left_pane(organizer, mod_list)
        made = [n for n in made if n in pane]

    # The left pane as blocks: what is above the first separator, then each separator's mods.
    moving = set(todo) | set(made)
    top, blocks = [], []
    for name in pane:
        if name in moving:
            continue
        if name.endswith(SEPARATOR):
            blocks.append([name])
        else:
            (blocks[-1] if blocks else top).append(name)
    for sep in made:
        at = {block[0]: i for i, block in enumerate(blocks)}
        i = order.index(sep)
        after = next((at[s] for s in order[i + 1:] if s in at), None)
        before = next((at[s] for s in reversed(order[:i]) if s in at), None)
        blocks.insert(after if after is not None else before + 1 if before is not None else len(blocks), [sep])
    block_of = {block[0]: block for block in blocks}

    far = len(listed)
    groups = {}
    for name in todo:
        groups.setdefault(where[name], []).append(name)
    for sep, names in groups.items():
        block = block_of.get(sep)
        if block is None:       # no separator: at the very bottom
            (blocks[-1] if blocks else top).extend(names)
            continue
        names.sort(key=lambda n: far if place(n) is None else place(n))     # (the others as they were)
        there = [(place(n), n) for n in block[1:]]
        there = [(at, n) for at, n in there if at is not None and separator_name(
            listed[at].get("separator")).lower() == sep.lower()]
        for name in names:
            at = place(name)
            above = [n for p, n in there if at is not None and p <= at]
            if above:
                i = block.index(above[-1]) + 1
            elif there and at is not None:
                i = 1
            else:
                i = len(block)
            block.insert(i, name)
            if at is not None:
                there.append((at, name))
                there.sort(key=lambda t: t[0])

    settled = sum(1 for n in todo if n not in is_new and where[n] in block_of)
    kept = keep_order(organizer) if settled else False
    put_in_order(mod_list, pane, top + [n for block in blocks for n in block])
    return settled, kept


_META_CACHE = {}  # .meta path -> ((size, changed), what it says); they're looked at every few seconds


def _read_meta(path):
    """(mod id, file id, hidden) of a download's .meta, or None when it's unreadable or paused.
    Hidden: MO2 writes removed=true for a download you hid - or that it hid after installing it."""
    parser = configparser.RawConfigParser(strict=False)
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            parser.read_file(fh)
        mod_id = int(parser.get("General", "modID"))
        file_id = int(parser.get("General", "fileID"))
        flags = {k: parser.get("General", k, fallback="false").strip().lower() for k in ("paused", "removed")}
    except Exception:
        return None
    if flags["paused"] == "true":
        return None
    return mod_id, file_id, flags["removed"] == "true"


def scan_downloads(downloads):
    """[((mod_id, file_id), archive name, hidden)] from the .meta files MO2 keeps beside downloads."""
    found = []
    files, metas = set(), []
    with os.scandir(downloads) as entries:
        for item in entries:
            name = item.name
            if not name.lower().endswith(".meta"):
                files.add(name)
            elif ".unfinished" not in name.lower():     # those are still downloading (or paused)
                try:
                    stat = item.stat()
                    metas.append((name, item.path, (stat.st_size, stat.st_mtime_ns)))
                except OSError:
                    pass
    seen = set()
    for name, path, stamp in metas:
        seen.add(path)
        cached = _META_CACHE.get(path)
        if cached is None or cached[0] != stamp:
            cached = _META_CACHE[path] = (stamp, _read_meta(path))
        if cached[1] is not None and name[:-5] in files:
            found.append((cached[1][:2], name[:-5], cached[1][2]))
    prefix = os.path.join(downloads, "")
    for path in [p for p in _META_CACHE if p.startswith(prefix) and p not in seen]:
        del _META_CACHE[path]
    return found


def meta_index(downloads, hidden=False):
    """{(mod_id, file_id): archive name} of the downloads. ``hidden``: the hidden ones instead."""
    return {key: archive for key, archive, hid in scan_downloads(downloads) if hid == hidden}


def _known_meta(path):
    """_read_meta, read again only when the file changed."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    stamp = (stat.st_size, stat.st_mtime_ns)
    if _META_CACHE.get(path, (None,))[0] != stamp:
        _META_CACHE[path] = (stamp, _read_meta(path))
    return _META_CACHE[path][1]


def growing(downloads):
    """How much of the downloads on their way is here: MO2's own and SkyrimDownloaded's."""
    total = 0
    for folder, ending in ((downloads, ".unfinished"), (os.path.join(downloads, ".skyrimdl-partial"), ".part")):
        try:
            for name in os.listdir(folder):
                if name.lower().endswith(ending):
                    # (asked of the file itself: the folder's own listing is behind while it is written)
                    total += os.stat(os.path.join(folder, name)).st_size
        except OSError:
            pass
    return total


def find_installed(organizer, found):
    """A function that says as which mod a download of the list is installed: (its entry, its
    archive) -> the mod's name or None. Known by the archive it came from, by another copy of
    that download (MO2 calls the second one "1_..."), or by the Nexus file in the mod's own
    meta.ini. ``found``: see scan_downloads. MO2's backups of mods don't count."""
    by_archive, by_file, copies = {}, {}, {}
    mod_list = organizer.modList()
    for name in mod_list.allMods():
        mod = _get_mod(organizer, mod_list, name)
        if not mod or name.endswith(SEPARATOR) or _is(mod, "isBackup"):
            continue
        try:
            source = os.path.basename(mod.installationFile() or "")
        except Exception:
            source = ""
        if source:
            by_archive[source.lower()] = name
        folder = _mod_folder(mod)
        for key in _read_mod(os.path.join(folder, "meta.ini"))[2] if folder else ():
            by_file.setdefault(key, name)
    for key, archive, _ in found:
        copies.setdefault(key, []).append(archive.lower())

    def where(entry, archive):
        key = _key(entry)
        for copy in (str(archive).lower(), *copies.get(key, ())):
            if copy in by_archive:
                return by_archive[copy]
        return by_file.get(key)
    return where


def _key(entry):
    return int(entry.get("mod_id") or 0), int(entry.get("file_id") or 0)


def make_steps(organizer, downloads, plan):
    """What to do: [(entry, archive or None, already_installed)] in list order."""
    found = scan_downloads(downloads)
    shown = {key: archive for key, archive, hid in found if not hid}
    hidden = {key: archive for key, archive, hid in found if hid}
    where = find_installed(organizer, found)
    steps = []
    for entry in plan:
        # A hidden download is still a download: hidden once installed, as a rule (by this
        # add-on, or by MO2's own "hide downloads after installation").
        archive = shown.get(_key(entry)) or hidden.get(_key(entry))
        if archive is None and os.path.isfile(os.path.join(downloads, entry.get("archive") or "")):
            archive = entry["archive"]
        steps.append((entry, archive, bool(archive) and not entry.get("redo") and where(entry, archive) is not None))
    return steps


#: The mod being installed over an older version of itself: MO2's "Mod Exists" box is
#: answered with Replace while this is set.
REPLACING = {"now": False}
PLUGIN_FILES = (".esp", ".esm", ".esl")


def _mod_folder(mod):
    try:
        return str(mod.absolutePath())
    except Exception:
        return ""


_MOD_CACHE = {}     # meta.ini path -> ((size, changed), what it says): thousands, looked at every round


def _read_mod(path):
    """(Nexus mod id, {its file ids}, {(the page each is from, file id)}) in an installed mod's
    meta.ini: one merged from several pages has files of each."""
    try:
        stat = os.stat(path)
        stamp = (stat.st_size, stat.st_mtime_ns)
        if _MOD_CACHE.get(path, (None,))[0] == stamp:
            return _MOD_CACHE[path][1]
        mod_id, pairs = 0, set()
        parser = configparser.RawConfigParser(strict=False)
        with open(path, encoding="utf-8", errors="replace") as fh:
            parser.read_file(fh)
        mod_id = int(parser.get("General", "modid", fallback="0").strip('"') or 0)
        lines = dict(parser.items("installedFiles")) if parser.has_section("installedFiles") else {}
        for key, value in lines.items():
            if key.replace("/", "\\").endswith("\\fileid") and int(value) > 0:
                pairs.add((int(lines.get(key[:-len("fileid")] + "modid") or 0) or mod_id, int(value)))
        _MOD_CACHE[path] = (stamp, (mod_id, frozenset(f for _, f in pairs), frozenset(pairs)))
        return _MOD_CACHE[path][1]
    except Exception:
        return 0, frozenset(), frozenset()


def mod_source(mod, downloads=None):
    """(Nexus mod id, {its file ids}, its archive's name) of an installed mod, from its meta.ini -
    which doesn't always have the file id: then from its download's .meta, if that is still there."""
    mod_id, files, _ = _read_mod(os.path.join(_mod_folder(mod), "meta.ini"))
    try:
        archive = os.path.basename(str(mod.installationFile() or "").replace("\\", "/"))
    except Exception:
        archive = ""
    if archive and not files and downloads:
        meta = _known_meta(os.path.join(downloads, archive + ".meta"))
        if meta and meta[1] > 0 and mod_id in (0, meta[0]):
            mod_id, files = meta[0], {meta[1]}
    return mod_id, files, archive.lower()


def plugins_of(mod):
    try:
        return {name for name in os.listdir(_mod_folder(mod)) if name.lower().endswith(PLUGIN_FILES)}
    except OSError:
        return set()


def older_mods(organizer, plan, downloads=None):
    """{index in the plan: [installed mods that are an older version of it]}: the plan says which
    Nexus files each of its files took the place of."""
    wanted = {}
    for i, entry in enumerate(plan):
        for old in entry.get("replaces") or ():
            wanted[(int(entry.get("mod_id") or 0), int(old))] = i
    found = {}
    if wanted:
        mod_list = organizer.modList()
        for name in mod_list.allMods():
            mod = _get_mod(organizer, mod_list, name)
            if name.endswith(SEPARATOR) or _is(mod, "isBackup"):
                continue
            mod_id, files, _ = mod_source(mod, downloads)
            for i in {wanted[(mod_id, f)] for f in files if (mod_id, f) in wanted}:
                # A mod that also holds the newer file (merged into it) isn't an older one.
                if int(plan[i].get("file_id") or 0) not in files:
                    found.setdefault(i, []).append(name)
    return found


def _get_mod(organizer, mod_list, name):
    get = getattr(mod_list, "getMod", None)
    return get(name) if get else organizer.getMod(name)


def holds_others(mod, entry, downloads=None):
    """The Nexus files this mod holds that the one being installed doesn't take the place of:
    something was merged into it, and installing over it would take that away."""
    own = {int(entry.get("file_id") or 0), *(int(f) for f in entry.get("replaces") or ())}
    return set(mod_source(mod, downloads)[1]) - own


def _top(mod):
    """What is in a mod's folder, each with its number on the disk: another one is another file."""
    found = set()
    try:
        with os.scandir(_mod_folder(mod)) as entries:
            for item in entries:
                if item.name.lower() != "meta.ini":
                    found.add((item.name, item.inode()))
    except OSError:
        pass
    return found


def may_replace(mod, entry, plan, downloads=None):
    """Whether an installed mod that has the name this one gets can make way for it: it comes
    from the same Nexus page and isn't another file the list installs, or there is nothing in
    it. Any other mod is the user's to decide about."""
    mod_id, files, archive = mod_source(mod, downloads)
    try:
        empty = not [name for name in os.listdir(_mod_folder(mod)) if name.lower() != "meta.ini"]
    except OSError:
        return False
    if empty:
        return True
    if not mod_id or mod_id != int(entry.get("mod_id") or 0):
        return bool(archive) and archive == str(entry.get("archive") or "").lower()
    others = [e for e in plan if e is not entry and e.get("file_id") != entry.get("file_id")]
    if len(holds_others(mod, entry, downloads)) > 1:
        return False        # merged
    return not (files & {int(e.get("file_id") or 0) for e in others}
                or archive in {str(e.get("archive") or "").lower() for e in others if e.get("archive")})


def is_on(mod_list, name):
    try:
        return bool(int(mod_list.state(name)) & 2)      # mobase.ModState.ACTIVE
    except Exception:
        return False


def switch_mods_on(organizer, names):
    """Switch these mods on all at once: for each time it is asked, MO2 reads its whole plugin list
    again, twice. Returns the plugins to switch on afterwards: one that two of these mods bring is
    left off by MO2, which takes it for one you had already."""
    names = list(dict.fromkeys(names))
    if not names:
        return []
    mod_list = organizer.modList()
    brought, left = {}, []
    for name in names:
        for plugin in plugins_of(_get_mod(organizer, mod_list, name)):
            brought.setdefault(plugin.lower(), []).append(plugin)
    for plugins in brought.values():
        if len(plugins) > 1 and plugin_state(organizer, plugins[0]) == int(mobase.PluginState.MISSING):
            left.append(plugins[0])
    try:
        mod_list.setActive(names, True)
    except Exception:           # an MO2 that only takes them one by one
        pass
    for name in names:
        if not is_on(mod_list, name):
            try:
                mod_list.setActive(name, True)
            except Exception:
                pass
    return left


def plugin_state(organizer, name):
    try:
        return int(organizer.pluginList().state(name))
    except Exception:
        return None


def run(organizer, downloads, steps, ask_continue=lambda message: True, set_order=True, finish=True,
        on_install=lambda entry: None, hide=False, replace=True, plan=None, listed=None,
        new_plugins=lambda names: None, layout=None, after_install=lambda name: None, all_on=lambda: None,
        put_off=None, on_redone=lambda entry: None, left_off=()):
    """Install the steps, then order and enable the mods. Returns a summary dict.
    Only the mods just installed are switched on, and ``left_off``: those an earlier round didn't
    get to. ``finish=False`` is one round while the rest downloads: MO2 isn't asked to refresh.
    ``replace``: a newer version takes the older one's place in MO2, under the name and in
    the place that one has; ``plan`` is then everything being installed and ``listed`` the
    whole list, when that is more. ``new_plugins`` is told the
    plugins such an update brought along (MO2 leaves those off), and those that were on before.
    ``after_install`` is told each
    new mod that is to be switched on (None: one that stays as it was), ``all_on`` when they are.
    ``put_off`` is told (entry, archive, why) of each that wasn't installed, and the list goes on
    without asking; None: you're there to answer."""
    installed, skipped, missing, failed, names, replaced, earlier, lost = [], [], [], [], [], [], [], []
    whole = [entry for entry, _, _ in steps] if plan is None else plan
    here = {id(entry): i for i, entry in enumerate(whole)}
    mod_list = organizer.modList()
    found = scan_downloads(downloads)
    where = find_installed(organizer, found)
    # Windows and MO2 take "lux" and "Lux" for the same mod.
    called = {name.lower(): name for name in mod_list.allMods()}
    step_names = []
    stopped = False
    to_do = sum(1 for _, a, done in steps if a and not done)
    older = older_mods(organizer, whole, downloads) if replace and to_do else {}
    stay = set()            # updated where they are, on or off as they were
    began, spent, held = time.time(), 0.0, 0
    history(f"Round: {to_do} to install, {sum(1 for s in steps if s[2])} there already, {len(called)} in MO2")
    for entry, archive, already in steps:
        if stopped or not archive:
            if not archive:
                missing.append(entry.get("file") or entry.get("name"))
            step_names.append(None)
            continue
        if already:
            skipped.append(archive)
            step_names.append(where(entry, archive))
            continue
        on_install(entry)
        name = clean_name(entry.get("name"))
        before = older.get(here.get(id(entry)), ())
        again = where(entry, archive) if entry.get("redo") else None
        if again:           # asked to install it once more: over itself, whatever it is called
            before = [again]
            mod = _get_mod(organizer, mod_list, again)
            if holds_others(mod, entry, downloads) or not may_replace(mod, entry, listed or whole, downloads):
                failed.append(archive)      # merged with another file, which would be lost
                history(f"{again}: not installed again, it holds other files too")
                on_redone(entry)
                step_names.append(None)
                continue
        update = bool(before)
        if update:          # the one with that name if there are more, else the first
            before = [n for n in before if not holds_others(_get_mod(organizer, mod_list, n), entry, downloads)] or before
            name = next((n for n in before if n.lower() == name.lower()), before[0])
        name = called.get(name.lower(), name)
        taken = name.lower() in called
        there = _get_mod(organizer, mod_list, name) if (replace or again) and taken else None
        was_on, had, known, were_on, content, why = False, set(), set(), set(), set(), ""
        if there is not None:
            merged = update and bool(holds_others(there, entry, downloads))
            REPLACING["now"] = not merged and (update or may_replace(there, entry, listed or whole, downloads))
            was_on, had, known = is_on(mod_list, name), plugins_of(there), mod_source(there, downloads)[1]
            content = _top(there)
            if was_on:
                were_on = {p.lower() for p in had if plugin_state(organizer, p) == int(mobase.PluginState.ACTIVE)}
            if merged:
                why = (f"{name} also holds other files that were merged into it, and an update in its place "
                       "would take those away")
        if put_off is not None and not REPLACING["now"] and taken:
            why = why or "another mod has that name"        # MO2 would ask what to do about it
            put_off(entry, archive, why)
            held += 1
            history(f"{name}: put off, {why}")
            step_names.append(None)
            continue
        PICKING["why"], error, shown = "", "", len(PICKING.get("notes") or ())
        started = time.time()
        try:
            mod = organizer.installMod(os.path.join(downloads, archive), name)
        except Exception as err:
            mod, error = None, str(err) or type(err).__name__
        finally:
            over, REPLACING["now"] = REPLACING["now"], False
        took = time.time() - started
        spent += took
        if mod is None and content - _top(there):
            lost.append(name)       # MO2 takes the old one away before it unpacks the new one
            history(f"{name}: the version that was there is gone, the new one couldn't be installed over it")
        if mod is not None and (over or update and there is not None) and mod.name() == name:
            if over:                    # (else you had MO2 merge it, or replace it, yourself)
                replaced.append(name)
            if not update and known and max(known) > int(entry.get("file_id") or 0):
                earlier.append(name)    # Nexus numbers its files in the order they're uploaded
            if update or known:         # not what an install cut short left behind
                stay.add(name)
                if was_on:              # (one of yours that was off stays off)
                    off = {p.lower() for p in had} - were_on
                    new_plugins(sorted(p for p in plugins_of(mod) if p.lower() not in off))
        if mod is None and put_off is not None:
            why = PICKING.get("why") or "it couldn't be installed"
            put_off(entry, archive, why)
            held += 1
            history(f"{name}: put off after {took:.1f} s, {error or why}")
            step_names.append(None)
            continue
        if mod is None:
            failed.append(archive)
            history(f"{name}: not installed after {took:.1f} s, {error or 'cancelled or failed in MO2'}")
            if entry.get("redo"):
                on_redone(entry)        # you were there: it isn't tried again behind your back
            step_names.append(None)
            if not ask_continue(f"{entry.get('name')} wasn't installed (cancelled or failed). Carry on with the rest?"):
                stopped = True
            continue
        windows = [n["why"] for n in (PICKING.get("notes") or [])[shown:] if n.get("how") == "window"]
        history(f"{mod.name()}: installed in {took:.1f} s, "
                + (f"MO2's own window ({windows[0]})" if windows else "by itself") + (", over the old one" if over else ""))
        installed.append(archive)
        called[mod.name().lower()] = mod.name()
        if entry.get("redo"):
            on_redone(entry)
        step_names.append(mod.name())
        after_install(None if mod.name() in stay else mod.name())
    names = [n for n in dict.fromkeys(step_names) if n]
    new = set()
    for (e, archive, already), name in zip(steps, step_names):
        if name and not already and name not in stay:
            new.add(name)
    organized, kept = 0, False
    started = time.time()
    if set_order:
        organized, kept = arrange(organizer, [e for e, _, _ in steps], step_names, [n for n in names if n in new],
                                  layout, downloads)
    arranged = time.time()

    def switch_on():
        refreshed = time.time()
        new_plugins(switch_mods_on(organizer, [n for n in names if n in new] + list(left_off)))
        all_on()
        history(f"Round done in {time.time() - began:.0f} s: installing {spent:.1f}, arranging {arranged - started:.1f}, "
                f"waiting for MO2's refresh {refreshed - arranged:.1f}, switching on {time.time() - refreshed:.1f}. "
                f"{len(installed)} installed, {held} put off, {len(failed)} failed")

    after_refresh(organizer, switch_on)
    if hide:        # all at once: MO2 re-reads its whole downloads list when a .meta changes
        showing = {archive for _, archive, hid in found if not hid}
        for archive in installed + [a for a in skipped if a in showing]:
            hide_download(os.path.join(downloads, archive))
    if finish:
        try:
            organizer.refresh()
        except Exception:
            pass
    return {"installed": installed, "skipped": skipped, "missing": missing, "failed": failed, "ordered": names,
            "stopped": stopped, "replaced": replaced, "earlier": earlier, "lost": lost,
            "organized": organized, "order_kept": kept}


#: MO2 is refreshing in the background after each install. A mod switched on meanwhile has
#: plugins MO2 doesn't know yet: it says "Plugin not found: X.esp" in a box you have to close,
#: and leaves that plugin off. So switching on waits for MO2 to say it has finished.
WAITING = {"pending": [],           # [(since when, what to do)]: the next mods wait for these
           "working": False}        # they are being switched on right now
REFRESH_AT = 3                      # looks: a plugin still not there then is one MO2 missed. It skips a refresh
                                    # while it is at one, so a mod replaced meanwhile is only half read
WAIT_FOR_REFRESH = 120.0            # seconds; an MO2 that never says it has finished isn't waited for longer
NOT_FOUND = "Plugin not found: "
#: MO2 2.5.2 says this when a master plugin's own master is the last of the new plugins it reads:
#: it counts one place past the end of its list. The order comes out right all the same, but
#: until it is saved the box is back with every refresh, and everything waits for its OK.
NOT_RESTORED = "failed to restore load order for "
NOT_INSTALLED = ("None of the available installer plugins were able to handle that archive",
                 "Something went wrong while installing this mod")
INI_TWEAKS = "This mod contains ini tweaks."
NO_CATEGORY = "This Nexus category has not yet been mapped."


def after_refresh(organizer, work):
    """Do this once MO2 isn't refreshing: now, if it isn't."""
    def done():
        if entry in WAITING["pending"]:         # once only
            WAITING["pending"].remove(entry)
            WAITING["working"] = True
            try:
                work()
            finally:
                WAITING["working"] = False

    entry = (time.time(), done)
    WAITING["pending"].append(entry)
    try:
        organizer.onNextRefresh(done, True)
    except Exception:       # an MO2 that can't say when: now, as before
        done()


def _version():
    try:
        return mobase.VersionInfo(1, 0, 0, mobase.ReleaseType.FINAL)
    except Exception:
        return mobase.VersionInfo("1.0.0")


class SkyrimDownloadedInstaller(mobase.IPluginTool):
    def __init__(self):
        super().__init__()
        self._organizer = None
        self._parent = None

    def init(self, organizer):
        self._organizer = organizer
        self._busy = False
        self._timer = None
        self._seen = (None, -1, 0.0)   # (plan id, downloads present, when that changed)
        self._asked = set()
        self._broken = set()           # plan ids whose automatic install stopped with an error
        self._tried = {}               # plan id -> archives whose install was cancelled or failed
        self._tally = {}               # plan id -> what the rounds so far installed / couldn't
        self._looked = None            # (what the folder looked like, what that came to)
        self._looks = 0
        self._said = (None, 0.0)       # the last status written, and when
        self._going = None             # plan id being installed to the end, a round at a time
        self._unfound = []             # plugins MO2 said it couldn't find: switched on afterwards
        self._unfound_tries = {}
        self._pressed = 0              # how often its "Plugin not found" box was closed for you
        self._did = None               # the last request of SkyrimDownloaded's that was done
        self._calm = None       # the request for a restore point that was there last time
        self._later = {}               # plan id -> {archive: (name, why)}: they need you, so they're last
        self._asking = None            # the plan whose mods that need you have their turn
        self._reordered = 0            # ...and its "failed to restore load order" box
        self._resumed = False          # mods MO2 was closed on have been seen to
        self._misplaced = set()        # the plugins that was about, until the order is saved
        self._past = False             # nothing has come for a while: the ones that have don't wait for it
        self._question = None          # the plan that was asked about, and the box
        self._open = []                # boxes nothing waits for
        try:                           # before MO2's window is there: it can show that box while it starts
            if QTimer is not None:
                self._ok_timer = QTimer()
                self._ok_timer.timeout.connect(self._press_ok)
                self._ok_timer.start(100)
        except Exception:
            pass
        try:
            organizer.onUserInterfaceInitialized(lambda window: (self._quick_install_back(), self._start_watching()))
        except Exception:
            pass
        return True

    # -- automatic mode: install by itself once everything has downloaded --------

    def _auto_enabled(self):
        try:
            value = self._organizer.pluginSetting(self.name(), "auto_install")
            return value is None or bool(value)
        except Exception:
            return True

    def _start_watching(self):
        if QTimer is None or self._timer is not None:
            return
        self._timer = QTimer()
        self._timer.timeout.connect(self._poll)
        self._timer.start(4000)

    def _press_ok(self):
        """Should MO2 still put up its "Plugin not found" box while this add-on is installing
        or switching mods on: press OK, and remember the plugin to switch it on afterwards.
        Its "failed to restore load order" box: OK, whenever it comes up - MO2 shows it while it
        starts as well, and there is nothing to put right (NOT_RESTORED).
        And its "Mod Exists" box, when a newer version goes over the older one: Replace.
        While the mods that need you are put off, also what MO2 says when a mod can't be
        installed (that one gets its turn at the end), and No to setting up a mod's INI tweaks
        (they stay in the mod: double-click it > INI Files), and Proceed when it doesn't know a
        Nexus category (the mod just gets none).
        No other box is touched."""
        if REPLACING["now"] and QApplication is not None:
            try:
                box = QApplication.activeModalWidget()
                if box is not None and box.metaObject().className() == "QueryOverwriteDialog":
                    button = box.findChild(QPushButton, "replaceBtn")
                    if button is not None:
                        history("MO2's Mod Exists box: Replace")
                        button.click()
                        return
            except Exception:
                pass
        if QApplication is None:
            return
        try:
            box = QApplication.activeModalWidget()
            if box is None or not isinstance(box, QMessageBox):
                return
            text = str(box.text())
            if text.startswith(NOT_RESTORED):
                self._reordered += 1
                self._misplaced.add(text[len(NOT_RESTORED):].strip())
                history(f"MO2's box: OK ({text})")
                box.accept()
                return
            if PICKING.get("run") and PICKING.get("later"):
                if text.startswith(NOT_INSTALLED):
                    history(f"MO2's box: OK ({text})")
                    box.accept()
                    return
                if text.startswith(NO_CATEGORY):
                    role = getattr(QMessageBox, "ButtonRole", QMessageBox).YesRole
                    for button in box.buttons():
                        if box.buttonRole(button) == role:
                            history(f"MO2's box: Proceed ({text})")
                            button.click()
                            return
                    return
                if text.startswith(INI_TWEAKS):
                    history(f"MO2's box: No ({text})")
                    box.button(getattr(QMessageBox, "StandardButton", QMessageBox).No).click()
                    return
            if not (PICKING.get("run") or WAITING["pending"] or WAITING["working"]) or not text.startswith(NOT_FOUND):
                return
            self._unfound.append(text[len(NOT_FOUND):].strip())
            self._pressed += 1
            history(f"MO2's box: OK ({text})")
            box.accept()
        except Exception:
            pass

    def _switch_on_left(self, plan):
        """Once after MO2 starts: the mods it was closed on before they were switched on. It may
        show such a mod as on while its plugins are off, so those are switched on by name."""
        if self._resumed:
            return
        self._resumed = True
        left = still_off(plan)

        def switch_on():
            mod_list = self._organizer.modList()
            mods = {name: _get_mod(self._organizer, mod_list, name) for name in left}
            switch_mods_on(self._organizer, [name for name in left if mods[name] is not None])
            for name in left:
                self._unfound.extend(sorted(plugins_of(mods[name])))
            still_off(plan, [])

        if left:
            after_refresh(self._organizer, switch_on)

    def _save_order(self):
        """After a "failed to restore load order" box: have MO2 save the order it came to, by
        putting that plugin where it is. Until then every install brings the box back."""
        names, self._misplaced = sorted(self._misplaced), set()
        for name in names:
            try:
                plugins = self._organizer.pluginList()
                place = plugins.priority(name)
                if place >= 0:
                    plugins.setPriority(name, place)
            except Exception:
                pass

    def _switch_on_unfound(self):
        """The plugins MO2 couldn't find when their mod was switched on: once it knows them,
        switch them on, as it would have. One it still doesn't know is tried again later
        (for a few minutes)."""
        names, self._unfound = list(dict.fromkeys(self._unfound)), []
        switched, again = [], False
        for name in names:
            try:
                plugins = self._organizer.pluginList()
                state = int(plugins.state(name))
                if state == int(mobase.PluginState.INACTIVE):
                    plugins.setState(name, mobase.PluginState.ACTIVE)
                    switched.append(name)
                elif state == int(mobase.PluginState.MISSING):
                    self._unfound_tries[name] = self._unfound_tries.get(name, 0) + 1
                    again = again or self._unfound_tries[name] == REFRESH_AT
                    if self._unfound_tries[name] < 60:
                        self._unfound.append(name)
            except Exception:
                pass
        self._save_plugins(switched)
        if again:
            try:
                self._organizer.refresh()
            except Exception:
                pass

    def _save_plugins(self, switched):
        """Have MO2 write down which plugins are on. Switching one from an add-on doesn't do that,
        and the next refresh then puts it back; moving one does, also to the place it has."""
        for name in switched:
            try:
                plugins = self._organizer.pluginList()
                place = plugins.priority(name)
                if place >= 0 and plugins.setPriority(name, place):
                    return
            except Exception:
                pass

    def _do_asked(self):
        """What SkyrimDownloaded asks for besides installing (its ask_addon)."""
        path = os.path.join(self._organizer.downloadsPath(), TODO_FILE)
        if not os.path.isfile(path):
            return
        try:
            with open(path, encoding="utf-8") as fh:
                asked = json.load(fh)
        except Exception:
            return
        if asked.get("id") == self._did:
            return
        if any(step[0] in ("restore", "refresh") for step in asked.get("do") or ()) and not self._quiet(asked.get("id")):
            return          # the next time round
        self._did = asked.get("id")
        try:
            os.remove(path)
        except OSError:
            pass
        if time.time() - float(asked.get("at") or 0) > ASKED_LATELY:
            return
        done, failed, switched = 0, [], []
        mod_list, plugins = self._organizer.modList(), self._organizer.pluginList()
        mods = set(mod_list.allMods())
        asked_on, switched_on = [step[1] for step in asked.get("do") or () if step[0] == "mod_on"], set()
        for step in asked.get("do") or ():
            what, name = step[0], step[1]
            try:
                state = int(plugins.state(name)) if what.startswith("plugin") else None
                if what == "mod_on" and name in mods:
                    if name not in switched_on:
                        names = [n for n in asked_on if n in mods]
                        switched_on.update(names)
                        self._unfound.extend(switch_mods_on(self._organizer, names))
                elif what == "mod_above" and name in mods and step[2] in mods:
                    place = mod_list.priority(step[2])
                    if mod_list.priority(name) < place:
                        mod_list.setPriority(name, place)       # the later one wins
                elif what == "restore" and name == self._organizer.profileName():
                    self._restore(step[2])
                elif what == "refresh":
                    self._organizer.refresh(True)
                elif what == "mod_rename" and name in mods and step[2] not in mods:
                    mod_list.renameMod(mod_list.getMod(name), step[2])
                    mods.discard(name)
                    mods.add(step[2])
                elif what == "plugin_on":
                    if state == int(mobase.PluginState.MISSING):
                        self._unfound.append(name)      # its mod was off: MO2 is about to find it
                    else:
                        plugins.setState(name, mobase.PluginState.ACTIVE)
                        switched.append(name)
                elif what == "plugin_off" and state != int(mobase.PluginState.MISSING):
                    plugins.setState(name, mobase.PluginState.INACTIVE)
                    switched.append(name)
                else:
                    raise LookupError(name)
                done += 1
            except Exception:
                failed.append(name)
        self._save_plugins(switched)
        answer = asked.get("answer")
        if answer:
            try:
                with open(answer + ".new", "w", encoding="utf-8") as fh:
                    json.dump({"id": asked.get("id"), "done": done, "failed": failed}, fh)
                os.replace(answer + ".new", answer)
            except OSError:
                pass

    def _quiet(self, asked):
        """Whether MO2 can be told to read its lists again: it has had the time to write its last
        change (it waits a moment with that), and isn't going through the mods."""
        if self._calm != asked:
            self._calm = asked
            return False
        now = []
        try:
            self._organizer.onNextRefresh(lambda: now.append(True), True)
        except Exception:
            return True
        return bool(now)

    def _restore(self, point):
        """Put a restore point's lists (a .zip of the profile's own files) back, and have MO2
        read them instead of saving its own."""
        import zipfile
        profile = self._organizer.profilePath()
        with zipfile.ZipFile(point) as z:
            files = {name: z.read(name) for name in z.namelist() if name.endswith(".txt") and "/" not in name}

        def write(only=None):
            for name, data in files.items():
                if only is None or name in only:
                    path = os.path.join(profile, name)
                    with open(path + ".new", "wb") as fh:
                        fh.write(data)
                    os.replace(path + ".new", path)

        write()
        self._organizer.refresh(False)
        # MO2 reads the plugins once it has gone through the mods, which takes a while: in case
        # it wrote its own list in the meantime, once more just before that.
        self._organizer.onNextRefresh(lambda: write(("plugins.txt", "loadorder.txt", "lockedorder.txt")), False)

    def _while_downloading(self):
        try:
            value = self._organizer.pluginSetting(self.name(), "while_downloading")
            return value is None or bool(value)
        except Exception:
            return True

    def _todo(self, plan_id, steps):
        """The steps left to try: not the installs that were cancelled or failed before, and
        not the downloads that aren't mods (a tool's .exe), nor the mods that need you, until
        it's their turn."""
        tried = set(self._tried.get(plan_id) or ())
        if self._asking != plan_id:
            tried |= set(self._later.get(plan_id) or ())
        return [s for s in steps if not (s[1] and (s[1].lower() in tried or not installable(s[1])))]

    def _skip_quick_install(self):
        """Turn off MO2's Quick Install window (a name and OK) for these installs: the name in
        its box is the one from the list anyway. True when it was switched and has to be put back."""
        try:
            wanted = self._organizer.pluginSetting(self.name(), "quick_install")
            if not (wanted is None or bool(wanted)):
                return False
            was = self._organizer.pluginSetting(*QUICK_INSTALL)
            if was is None or str(was).lower() not in ("false", "0"):
                return False            # already off, or this MO2 has no such setting
            try:                        # should MO2 be closed before it is put back
                self._organizer.setPersistent(self.name(), QUICK_NOTE, True)
            except Exception:
                pass
            self._organizer.setPluginSetting(QUICK_INSTALL[0], QUICK_INSTALL[1], True)
            return True
        except Exception:
            return False

    def _show_quick_install(self):
        """Installs you start yourself in MO2 show that window as before."""
        try:
            self._organizer.setPluginSetting(QUICK_INSTALL[0], QUICK_INSTALL[1], False)
            self._organizer.setPersistent(self.name(), QUICK_NOTE, False)
        except Exception:
            pass

    def _quick_install_back(self):
        """When MO2 starts: it was closed (or crashed) while that window was off."""
        try:
            if str(self._organizer.persistent(self.name(), QUICK_NOTE, False)).lower() in ("true", "1"):
                self._show_quick_install()
        except Exception:
            pass

    def _questions_last(self):
        try:
            value = self._organizer.pluginSetting(self.name(), "questions_last")
            return value is None or bool(value)
        except Exception:
            return True

    def _hide_installed(self):
        try:
            value = self._organizer.pluginSetting(self.name(), "hide_installed")
            return value is None or bool(value)
        except Exception:
            return True

    def _replace_older(self):
        try:
            value = self._organizer.pluginSetting(self.name(), "replace_older")
            return value is None or bool(value)
        except Exception:
            return True

    def _say(self, plan, **what):
        """Report to SkyrimDownloaded: when something changed, and every half minute."""
        key = (plan.get("id"), sorted(what.items()))
        if key != self._said[0] or time.time() - self._said[1] > 30:
            self._said = (key, time.time())
            write_status(plan, **what)

    def _counts(self, steps, gone):
        waiting = waiting_for(steps, gone)
        first = waiting[0][0] if waiting else {}
        return {"total": len(steps), "arrived": sum(1 for s in steps if s[1]),
                "installed": sum(1 for s in steps if s[2]),
                "waiting_for": first.get("file") or first.get("name") or ""}

    def _look(self, downloads, plan):
        """What there is to do. Worked out again only when the downloads folder changed
        (thousands of downloads, looked at every few seconds)."""
        plan_id = plan.get("id")
        gone, bad = given_up(downloads, plan_id), damaged(downloads, plan_id)
        try:
            names = hash(frozenset(e.name for e in os.scandir(downloads)))
        except OSError:
            names = None
        seen = (plan_id, names, frozenset(gone), frozenset(bad), len(self._tried.get(plan_id) or ()),
                len(self._later.get(plan_id) or ()), self._while_downloading())
        self._looks += 1
        if self._looked and self._looked[0] == seen and self._looks % LOOK_AGAIN:
            return self._looked[1]
        steps = make_steps(self._organizer, downloads, plan.get("mods") or [])
        counts = self._counts(steps, gone)

        def some(these):    # (a damaged one isn't installed by itself)
            return any(s[1] and not s[2] and _key(s[0])[1] not in bad for s in self._todo(plan_id, these))
        look = {"counts": counts, "waiting": bool(counts["waiting_for"]),
                "ready": some(ready_steps(steps, gone)), "here": some(steps)}
        self._looked = (seen, look)
        return look

    def check_auto(self, now=None):
        """What automatic mode should do now: None, "install" (everything that's coming has
        arrived: install the rest and finish), "some" (install what's ready, the rest is
        still downloading) or "ask"."""
        now = time.time() if now is None else now
        if self._busy:
            return None
        downloads = self._organizer.downloadsPath()
        try:
            plan = read_plan_file(downloads)
        except Exception:
            return None
        plan_id = plan.get("id")
        if plan_id and self._going == plan_id:
            return "install"        # started: also by hand, from the Tools menu
        if not plan.get("auto_install") or not plan_id or plan_id in self._broken \
                or plan_id in done_plans(downloads):
            return None
        if plan.get("install_now"):
            return "install"        # (asked for in SkyrimDownloaded: also with automatic installing off)
        if not self._auto_enabled():
            self._say(plan, state="off")
            return None
        look = self._look(downloads, plan)
        present = look["counts"]["arrived"]
        came = (present, growing(downloads) if look["waiting"] else 0)
        if self._seen[:2] != (plan_id, came):
            self._seen = (plan_id, came, now)
            self._take_back_question()
        if not look["waiting"]:
            return "install"
        # Nothing has come for a while: the ones that are here don't wait for those above them.
        self._past = now - self._seen[2] > WAIT_BEFORE_ASKING
        if self._while_downloading() and (look["ready"] or self._past and look["here"]):
            return "some"
        self._say(plan, state="waiting", mode="list order" if self._while_downloading() else "end",
                  **look["counts"])
        if present and self._past and plan_id not in self._asked:
            return "ask"
        return None

    def _poll(self):
        plan = {}
        pending = WAITING["pending"]
        if WAITING["working"]:      # called from inside a box of MO2's, halfway through
            return
        if pending:         # MO2 is still refreshing after the last mods: they are switched on first
            if time.time() - pending[0][0] < WAIT_FOR_REFRESH:
                return
            for _, done in list(pending):
                done()
        if not self._resumed and not self._busy:
            try:
                self._switch_on_left(read_plan_file(self._organizer.downloadsPath()))
            except Exception:
                pass            # no list yet
            if WAITING["pending"]:
                return
        if self._unfound and not self._busy:
            self._switch_on_unfound()
        if not self._busy:
            try:
                self._do_asked()
            except Exception:
                pass
        try:
            action = self.check_auto()
            if action is None:
                return
            downloads = self._organizer.downloadsPath()
            plan = read_plan_file(downloads)
            if action == "ask":
                self._ask_to_finish(plan.get("id"))
                if self._going != plan.get("id"):
                    return
            self._install(downloads, plan, finish=action != "some", rounds=True)
        except Exception as err:  # never let the timer die quietly - and say it once, not every 4 seconds
            self._broken.add(plan.get("id"))
            self._going = None
            try:
                self._say(plan, state="stopped", **self._counts(
                    make_steps(self._organizer, self._organizer.downloadsPath(), plan.get("mods") or []), ()))
            except Exception:
                pass
            history(f"Stopped by an error: {type(err).__name__}: {err}")
            try:
                self._tell(f"Automatic install stopped: {err}\n\nTools > "
                           "\"SkyrimDownloaded: install downloaded mods\" installs the rest by hand.", "warning")
            except Exception:
                pass

    def _install(self, downloads, plan, finish=True, rounds=False):
        """Install the plan's downloads. ``finish=False``: only what's ready while the rest
        still downloads (list order is kept), with no summary until the last round.
        A round installs ROUND mods at most, so MO2 isn't tied up for an hour: the timer
        comes round again for the next ones."""
        self._busy = True
        try:
            plan_id = plan.get("id")
            gone = given_up(downloads, plan_id)
            steps = make_steps(self._organizer, downloads, plan.get("mods") or [])
            counts = self._counts(steps, gone)
            not_mods = [s[1] for s in steps if s[1] and not s[2] and not installable(s[1])]
            if not finish:
                steps = [s for s in steps if s[1]] if self._past else ready_steps(steps, gone)
            steps = self._todo(plan_id, steps)
            bad = damaged(downloads, plan_id) if rounds else ()
            left_out = [s[1] for s in steps if s[1] and not s[2] and int(s[0].get("file_id") or 0) in bad]
            steps = [s for s in steps if s[1] not in left_out]
            self._going = None
            later = self._later.setdefault(plan_id, {})
            last = self._questions_last() and self._asking != plan_id      # the ones that need you, that is
            for_later, reasons = [], {}
            if last and finish and later and not any(s[1] and not s[2] for s in steps):
                last = False            # everything else is in
                if self._their_turn(plan, later, counts):
                    self._asking = plan_id
                    steps = [s for s in self._todo(plan_id, make_steps(self._organizer, downloads,
                                                                      plan.get("mods") or []))
                             if s[1] not in left_out]
                else:
                    for_later, reasons = [name for name, _ in later.values()], dict(later.values())
            if rounds and sum(1 for s in steps if s[1] and not s[2]) > ROUND:
                if finish:
                    self._going = plan_id       # the next rounds carry on to the end
                steps, finish = one_round(steps, ROUND), False
            done = [counts["installed"]]

            def on_install(entry):
                self._say(plan, state="installing", now=entry.get("name") or "",
                          **dict(counts, installed=done[0]))
                done[0] += 1

            self._switch_on_left(plan)
            off = still_off(plan)       # a round that broke off didn't get to these
            left_off = list(off)

            def after_install(name):
                self._save_order()
                if name:
                    off.append(name)
                    still_off(plan, off)

            def put_off(entry, archive, why):
                later[archive.lower()] = (entry.get("name") or archive, why)
                done[0] -= 1

            switched = self._skip_quick_install()
            start_picking(self._organizer, plan, later=last)
            try:
                result = run(self._organizer, downloads, steps, ask_continue=self._ask, finish=finish,
                             on_install=on_install, hide=self._hide_installed(),
                             replace=self._replace_older(), plan=plan.get("mods") or [], listed=plan.get("listed"),
                             new_plugins=self._unfound.extend, layout=plan.get("layout"),
                             after_install=after_install, all_on=lambda: still_off(plan, []),
                             put_off=put_off if last else None,
                             on_redone=lambda entry: redone(plan, entry), left_off=left_off)
            finally:
                stop_picking()
                if switched:
                    self._show_quick_install()
            self._looked = None
            self._tried.setdefault(plan_id, set()).update(a.lower() for a in result["failed"])
            tally = self._tally.setdefault(plan_id, {"installed": [], "failed": [], "replaced": [], "earlier": [],
                                                       "lost": [], "organized": 0, "order_kept": False})
            earlier = set(tally["installed"])
            tally["installed"] += result["installed"]
            tally["failed"] += result["failed"]
            tally["replaced"] += result["replaced"]
            tally["earlier"] += result["earlier"]
            tally["lost"] = [n for n in dict.fromkeys(tally["lost"] + result["lost"]) if n not in result["ordered"]]
            tally["organized"] += result["organized"]
            tally["order_kept"] = tally["order_kept"] or result["order_kept"]
            after = self._counts(make_steps(self._organizer, downloads, plan.get("mods") or []), gone)
            if finish and last and later:
                self._going, finish = plan_id, False    # their turn, when MO2 has taken in the others
            if finish or result["stopped"]:
                mark_done(downloads, plan_id)
                self._tally.pop(plan_id, None)
                self._later.pop(plan_id, None)
                self._asking = self._going = None       # ("No" to carrying on: no next round either)
                self._say(plan, state="done", **after)
                history(f"List done: {len(tally['installed'])} installed, {len(tally['failed'])} failed"
                        + ("".join(f"; left for later: {name} ({why})" for name, why in reasons.items())))
                notes = PICKING.get("notes") or [] if PICKING.get("plan") == plan_id else []
                PICKING["notes"] = []
                pressed, self._pressed = self._pressed, 0
                reordered, self._reordered = self._reordered, 0
                self._report(dict(result, installed=tally["installed"], failed=tally["failed"], pressed=pressed, reordered=reordered,
                                  left_out=left_out, for_later=for_later, reasons=reasons, lost=tally["lost"], not_mods=not_mods, options=notes,
                                  replaced=tally["replaced"], earlier=tally["earlier"],
                                  organized=tally["organized"], order_kept=tally["order_kept"],
                                  doubles=self._doubles(plan.get("mods") or [], downloads),
                                  options_log=PICKING.get("log") if PICKING.get("logged") else None,
                                  skipped=[a for a in result["skipped"] if a not in earlier]))
            else:
                self._say(plan, state="waiting", mode="list order", **after)
        finally:
            self._busy = False

    def _their_turn(self, plan, later, counts):
        """Everything else is installed: now the mods that need you, if you're there."""
        self._say(plan, state="questions", left=len(later), **counts)
        named = [f"{name} ({why})" for name, why in later.values()]
        one = len(named) == 1
        return self._ask(f"Everything else in your list is installed. {'1 mod needs' if one else f'{len(named)} mods need'} "
                         "you: MO2 shows the window of " + ("it" if one else "each, one after the other") + ".\n\n"
                         + "\n".join(named[:15]) + (f"\nand {len(named) - 15} more" if len(named) > 15 else "")
                         + "\n\nGo through " + ("it" if one else "them") + " now? (No: left out for now. Install mods in "
                         "SkyrimDownloaded comes back to " + ("it" if one else "them") + ".)")

    def _doubles(self, plan, downloads):
        """Older versions still installed as a mod of their own, next to the newer one."""
        try:
            here = set()
            mod_list = self._organizer.modList()
            older = older_mods(self._organizer, plan, downloads)
            if not older:
                return []
            for name in mod_list.allMods():
                mod_id, files, _ = mod_source(_get_mod(self._organizer, mod_list, name), downloads)
                here |= {(mod_id, f) for f in files}
            return sorted({name for i, names in older.items() for name in names
                           if (int(plan[i].get("mod_id") or 0), int(plan[i].get("file_id") or 0)) in here})
        except Exception:
            return []

    def _report(self, result):
        lines = [f"Installed: {len(result['installed'])}", f"Already installed: {len(result['skipped'])}"]
        if result.get("replaced"):
            lines.append(f"Of those, {len(result['replaced'])} replaced the version that was there: "
                         + ", ".join(result["replaced"][:10])
                         + (f" and {len(result['replaced']) - 10} more" if len(result["replaced"]) > 10 else ""))
        if result.get("earlier"):
            lines.append("Your list picks an earlier upload of these than the one that was installed, so that is "
                         f"what you have now: {', '.join(result['earlier'][:10])}")
        if result.get("doubles"):
            lines.append("An older version is still installed next to the newer one (right-click it > Remove Mod): "
                         + ", ".join(result["doubles"][:10]))
        if result["failed"]:
            lines.append(f"Not installed: {', '.join(result['failed'][:10])}")
        if result.get("for_later"):
            reasons = result.get("reasons") or {}
            lines.append("Left for later, they need you: "
                         + ", ".join(name + (f" ({reasons[name]})" if reasons.get(name) else "")
                                     for name in result["for_later"][:10])
                         + (f" and {len(result['for_later']) - 10} more" if len(result["for_later"]) > 10 else "")
                         + ". Install mods in SkyrimDownloaded comes back to them.")
        if result.get("lost"):
            lines.append("These lost the version you had: MO2 takes it away before it unpacks the new one, and "
                         f"that failed. Install them again: {', '.join(result['lost'][:10])}"
                         + (f" and {len(result['lost']) - 10} more" if len(result["lost"]) > 10 else ""))
        if result["missing"]:
            lines.append(f"Not downloaded yet: {', '.join(str(m) for m in result['missing'][:10])}")
        if result.get("not_mods"):
            lines.append("Not mods, so left in the downloads folder for you to run or unpack yourself: "
                         f"{', '.join(result['not_mods'][:10])}")
        if result.get("left_out"):
            lines.append("Left alone, the download isn't the size Nexus gives for it (delete it in the "
                         f"Downloads tab and download it again): {', '.join(result['left_out'][:10])}")
        notes = result.get("options") or []
        picked = [n for n in notes if n["how"] == "picked"]
        shown = [n for n in notes if n["how"] == "window"]
        placed = [n for n in notes if n["how"] == "data"]
        packs = [n for n in notes if n["how"] == "packages"]
        if placed:
            beside = sum(1 for n in placed if n.get("left"))
            lines.append(f"\nData folder set without a window for {len(placed)} mod(s)"
                         + (f"; {beside} of them have files beside it that were not installed (programs or "
                            "DLLs for the game folder, say - the file below names them)" if beside else "") + ".")
        if packs:
            lines.append(f"{'' if placed else chr(10)}Packages chosen without a window for {len(packs)} mod(s): "
                         f"the core of each, and {sum(n['patches'] for n in packs)} for mods in your list.")
        if picked:
            unsure = sum(len(n["unsure"]) for n in picked)
            lines.append(f"\nInstaller options chosen without a window for {len(picked)} mod(s): "
                         f"{sum(n['patches'] for n in picked)} ticked because they go with mods in your list"
                         + (f", {unsure} choice(s) left as the author set them" if unsure else "") + ".")
        if shown:
            lines.append(f"MO2's own window was used for {len(shown)}: "
                         + "; ".join(f"{n['mod']} ({n['why']})" for n in shown[:5])
                         + (f" and {len(shown) - 5} more" if len(shown) > 5 else ""))
        if result.get("pressed"):
            lines.append(f"\nMO2's \"Plugin not found\" box came up {result['pressed']} time(s): OK was pressed "
                         "for you, and those plugins were switched on afterwards.")
        if result.get("reordered"):
            lines.append(f"\nMO2's \"failed to restore load order\" box came up {result['reordered']} time(s): OK was "
                         "pressed for you. It does no harm.")
        if PICKING.get("asked") and PARTS_ERROR:
            lines.append("\nInstaller options couldn't be chosen here, so MO2's own windows were used "
                         f"({PARTS_ERROR}).")
        if notes and result.get("options_log"):
            lines.append(f"What was decided, mod by mod: {result['options_log']}")
        if result.get("organized"):
            lines.append(f"\n{result['organized']} mod(s) you already had were put under the separators."
                         + (" The order as it was is kept: the restore button above the left pane brings it back."
                            if result.get("order_kept") else ""))
        lines.append("\nThe mods are under their separators in the left pane, in your list's order. "
                     "Run LOOT next to sort the plugins.")
        self._tell("\n".join(lines))

    def name(self):
        return TOOL_NAME

    def author(self):
        return "SkyrimDownloaded"

    def description(self):
        return "Installs the mods SkyrimDownloaded downloaded, in your list's order, then orders and enables them."

    def version(self):
        return _version()

    def isActive(self):  # MO2 before 2.4
        return True

    def settings(self):
        try:
            return [mobase.PluginSetting("auto_install", "Install SkyrimDownloaded's downloads by themselves", True),
                    mobase.PluginSetting("while_downloading", "Install while the rest still downloads: each mod "
                                         "as soon as it and everything above it in your list has arrived "
                                         "(off: once they've all arrived)", True),
                    mobase.PluginSetting("quick_install", "Skip MO2's Quick Install window (a name and OK) for "
                                         "mods without installer options: the name from your list is used",
                                         True),
                    mobase.PluginSetting("questions_last", "Leave the mods that need you (an installer window, a "
                                         "question) until everything else in your list is installed", True),
                    mobase.PluginSetting("hide_installed", "Hide a download in the Downloads tab once its mod "
                                         "is installed (the file stays; Un-Hide All brings it back)", True),
                    mobase.PluginSetting("replace_older", "Install a newer version over the older one, in its "
                                         "place, without asking (Merge / Replace / Rename)", True),
                    mobase.PluginSetting("data_folder", "Set an archive's data folder without MO2's window, when "
                                         "one folder in it clearly is the one (off: MO2's window, as always)",
                                         True),
                    mobase.PluginSetting("pick_options", "Choose a mod's installer options (FOMOD) without its "
                                         "window: what goes with the mods in your list and with My setup, "
                                         "else what the author ticked (off: MO2's window, as always)", True)]
        except Exception:
            return []

    def displayName(self):
        return "SkyrimDownloaded: install downloaded mods"

    def tooltip(self):
        return self.description()

    def icon(self):
        return QIcon() if QIcon else None

    def setParentWidget(self, widget):
        self._parent = widget

    def _ask(self, text):
        buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No \
            if hasattr(QMessageBox, "StandardButton") else QMessageBox.Yes | QMessageBox.No
        began = time.time()
        history(f"Asked: {text}")
        answer = QMessageBox.question(self._parent, TITLE, text, buttons)
        yes = QMessageBox.StandardButton.Yes if hasattr(QMessageBox, "StandardButton") else QMessageBox.Yes
        history(f"Answered {'Yes' if answer == yes else 'No'} after {time.time() - began:.0f} s")
        return answer == yes

    def _box(self, text, icon, answered=None):
        """Show a box nothing waits for: the list goes on behind it, and so does the next one.
        ``answered``: it is a Yes/No question, and this is told the answer."""
        buttons = getattr(QMessageBox, "StandardButton", QMessageBox)
        box = QMessageBox(self._parent)
        box.setIcon(getattr(getattr(QMessageBox, "Icon", QMessageBox), icon.capitalize()))
        box.setWindowTitle(TITLE)
        box.setText(text)
        box.setStandardButtons(buttons.Yes | buttons.No if answered else buttons.Ok)
        box.setModal(False)
        began = time.time()

        def closed(*_):
            if box not in self._open:
                return
            self._open.remove(box)
            yes = bool(answered) and box.clickedButton() == box.button(buttons.Yes)
            history(("Answered " + ("Yes" if yes else "No") if answered else "Closed") + f" after {time.time() - began:.0f} s")
            if answered:
                answered(yes)
        box.finished.connect(closed)
        self._open.append(box)
        box.show()
        history(("Asked: " if answered else "Shown: ") + text)
        return box

    def _tell(self, text, icon="information"):
        try:
            self._box(text, icon)
        except Exception:
            getattr(QMessageBox, icon)(self._parent, TITLE, text)

    def _ask_to_finish(self, plan_id):
        """Nothing has come for a while: whether to leave it at what is here."""
        self._asked.add(plan_id)
        text = "Some of SkyrimDownloaded's downloads haven't arrived for a while. " + (
            "The ones that have are installed. Finish now, without the rest? (No: each is still installed when it "
            "arrives.)" if self._while_downloading() else "Install the ones that have, now?")

        def answered(yes):
            self._question = None
            if yes:
                self._going = plan_id
        try:
            self._question = (plan_id, self._box(text, "question", answered))
        except Exception:
            answered(self._ask(text))

    def _take_back_question(self):
        """Downloads are coming again: nothing to ask (for now)."""
        if self._question is None:
            return
        (plan_id, box), self._question = self._question, None
        self._asked.discard(plan_id)
        if box in self._open:
            self._open.remove(box)
            history("Taken back: downloads are coming again")
        try:
            box.close()
        except Exception:
            pass

    def display(self):
        downloads = self._organizer.downloadsPath()
        try:
            plan = read_plan(downloads)
        except Exception:
            QMessageBox.information(self._parent, TITLE, "Nothing to install yet: download your list with "
                                    "SkyrimDownloaded first (it leaves an install plan in the downloads folder).")
            return
        steps = make_steps(self._organizer, downloads, plan)
        todo = [s for s in steps if s[1] and not s[2] and installable(s[1])]
        missing = [s for s in steps if not s[1]]
        text = f"{len(todo)} mod(s) to install in your list's order"
        if len(steps) - len(todo) - len(missing):
            text += f", {len(steps) - len(todo) - len(missing)} already installed"
        if missing:
            text += f", {len(missing)} not downloaded yet"
        text += (".\n\nInstaller options are chosen for you if SkyrimDownloaded was set to (Assisted or "
                 "Automatic); otherwise the mods' installer windows appear as usual. Afterwards the mods are put under their "
                 "separators in the left pane, in your list's order, and switched on.\n\nStart?")
        if not todo and not steps:
            return
        if not self._ask(text):
            return
        plan = read_plan_file(downloads)
        self._tried.pop(plan.get("id"), None)       # asked for by hand: try the cancelled ones again
        self._later.pop(plan.get("id"), None)
        self._install(downloads, plan)


class SkyrimDownloadedOptions(getattr(mobase, "IPluginInstallerSimple", object)):
    """MO2 asks this installer before its own FOMOD one. While SkyrimDownloaded's add-on is
    installing, it ticks a mod's installer options itself and hands MO2 the files, laid out
    as MO2's installer would. Whatever it isn't sure about it leaves alone ("not attempted"):
    MO2 then shows its own window, as it always did."""

    def __init__(self):
        super().__init__()
        self._organizer = None

    def init(self, organizer):
        self._organizer = organizer
        return True

    def name(self):
        return "SkyrimDownloaded Installer Options"

    def author(self):
        return "SkyrimDownloaded"

    def description(self):
        return "Chooses installer (FOMOD) options for the mods SkyrimDownloaded installs."

    def version(self):
        return _version()

    def isActive(self):  # MO2 before 2.4
        return True

    def settings(self):
        return []

    def priority(self):
        return 150          # before MO2's FOMOD (110) and BAIN wizard (120) installers

    def isManualInstaller(self):
        return False

    def isArchiveSupported(self, tree):
        try:
            if PICKING.get("run") and PICKING.get("later") and _own_installer(tree):
                return True         # picked here, or put off
        except Exception:
            pass
        return self._mine(tree)

    def _mine(self, tree):
        try:
            if not PICKING.get("on"):
                return False
            entry, _, wizard = _installer_file(tree)
            if entry is None:
                return False
            if wizard:      # also a BAIN wizard: MO2's wizard installer goes first if you set it so
                preferred = self._organizer.pluginSetting("BAIN Wizard Installer", "prefer_fomod")
                if preferred is not None and not bool(preferred):
                    return False
            return True
        except Exception:
            return False

    def install(self, name, tree, version, nexus_id):
        mod = str(name)
        if not self._mine(tree):
            return _window(mod, _own_installer(tree))
        try:
            new, what = self._pick(tree, nexus_id)
        except Exception as error:
            if parts is not None and isinstance(error, parts.fomod.Unsure):
                return _window(mod, str(error))
            return _window(mod, f"{type(error).__name__}: {error}")
        _note(mod, "picked", **what)
        return new

    def _file_state(self, name):
        """A file an installer asks about: "Active", "Inactive" or "Missing"."""
        where = [part for part in re.split(r"[\\/]+", name) if part]
        if not where:
            return "Missing"
        base = where[-1]
        if base.lower().endswith((".esp", ".esm", ".esl")):
            try:
                state = int(self._organizer.pluginList().state(base))
                if state == int(mobase.PluginState.ACTIVE):
                    return "Active"
                if state == int(mobase.PluginState.INACTIVE):
                    return "Inactive"
            except Exception:
                pass
            return "Missing"
        # Any other file (a DLL, say): is it in the game's Data folder as MO2 shows it to the game?
        # MO2's own installer only looks if its "use_any_file" setting is on, and otherwise calls
        # every such file missing; looking is what the installer's author meant.
        try:
            if self._organizer.findFiles("/".join(where[:-1]), lambda f: re.split(r"[\\/]", f)[-1].lower()
                                         == base.lower()):
                return "Active"
        except Exception:
            pass
        return "Missing"

    def _versions(self):
        out = {}
        try:
            version = self._organizer.managedGame().gameVersion()
            out["game"] = str(version.canonicalString() if hasattr(version, "canonicalString") else version)
        except Exception:
            pass
        try:
            try:
                extender = self._organizer.gameFeatures().gameFeature(mobase.ScriptExtender)
            except AttributeError:      # MO2 before 2.5.2
                extender = self._organizer.managedGame().feature(mobase.ScriptExtender)
            out["fose"] = str(extender.getExtenderVersion()) if extender else "not installed"
        except Exception:
            pass
        return out

    def _pick(self, tree, nexus_id):
        fomod = parts.fomod
        entry, base, _ = _installer_file(tree)
        if entry is None:
            raise fomod.Unsure("it has no installer file")
        path = self._manager().extractFile(entry, True)
        if not path:
            raise fomod.Unsure("its installer file couldn't be unpacked")
        with open(path, "rb") as handle:
            installer = fomod.parse(handle.read())
        setup = PICKING["setup"]
        try:
            own = int(nexus_id or 0)
        except (TypeError, ValueError):
            own = 0
        entries, paths, folders = {}, [], []

        def see(parent, entry):
            path = (parent + entry.name()).replace("\\", "/")
            if entry.isDir():
                folders.append(path)
            else:
                paths.append(path)
                entries[path.lower()] = entry
            return mobase.IFileTree.CONTINUE

        tree.walk(see, "/")
        for something in (False, True):     # nothing of it? Then its first choice, rather than that
            result = fomod.choose(installer, self._file_state, PICKING["known"], setup, own_id=own,
                                  versions=self._versions(), something=something,
                                  answers=(PICKING.get("answers") or {}).get(str(own)))
            if result.unsure and setup.when_unsure == "ask":
                raise fomod.Unsure("not sure about " + result.unsure[0])
            placed, missing = fomod.lay_out(result.files, paths, base, folders)
            if placed or missing:
                break
        if missing:
            raise fomod.Unsure("the archive doesn't have what its installer names: " + ", ".join(missing[:3]))
        if not placed:
            raise fomod.Unsure("nothing of it would be installed with what was chosen")
        new = _build(tree, [(where, entries[source.lower()]) for where, source in placed.values()])
        return new, {"patches": result.patches, "unsure": result.unsure, "picks": result.picks}


class SkyrimDownloadedDataFolder(getattr(mobase, "IPluginInstallerSimple", object)):
    """MO2 asks this installer after its Quick Install (archives that are fine as they are)
    and before the windows where you would sort an archive out by hand. While
    SkyrimDownloaded's add-on is installing:
    - an archive with one folder that looks like the game's Data folder, somewhere inside:
      that folder becomes the mod ("Set as data directory", done for you);
    - an archive of numbered packages (BAIN: "00 Core", "10 Some Patch"), when the plan has
      installer options chosen for you: the core, and the packages named after a mod of
      your list.
    Anything else it leaves alone, and MO2 shows its own window."""

    def __init__(self):
        super().__init__()
        self._organizer = None

    def init(self, organizer):
        self._organizer = organizer
        return True

    def name(self):
        return "SkyrimDownloaded Data Folder"

    def author(self):
        return "SkyrimDownloaded"

    def description(self):
        return "Sets the data folder of the archives SkyrimDownloaded installs."

    def version(self):
        return _version()

    def isActive(self):  # MO2 before 2.4
        return True

    def settings(self):
        return []

    def priority(self):
        return 45           # after MO2's Quick Install (50), before its BAIN (40) and manual (0) windows

    def isManualInstaller(self):
        return False

    def _valid(self):
        """The game's own test for "this folder looks like a Data folder", or None."""
        try:
            checker = self._organizer.gameFeatures().gameFeature(mobase.ModDataChecker)
        except AttributeError:      # MO2 before 2.5.2
            checker = self._organizer.managedGame().feature(mobase.ModDataChecker)
        if checker is None:
            return None
        good = mobase.ModDataChecker.CheckReturn.VALID
        return lambda folder: checker.dataLooksValid(folder) == good

    def _data_name(self):
        try:
            return str(self._organizer.managedGame().dataDirectory().dirName()).lower() or "data"
        except Exception:
            return "data"

    def _plan(self, tree):
        """("data", [(path, folder)]) | ("packages", [(path, folder), ...]) | None: not this one's."""
        if not (PICKING.get("run") and PICKING.get("data")):
            return None
        valid = self._valid()
        if valid is None or valid(tree) or _installer_file(tree)[0] is not None:
            return None
        found = _data_folders(tree, valid)
        if len(found) == 1:
            return "data", found
        if len(found) > 1 and PICKING.get("on") and len({path.rpartition("/")[0] for path, _ in found}) == 1:
            return "packages", found
        return None

    def isArchiveSupported(self, tree):
        if PICKING.get("run") and PICKING.get("later"):
            return True             # past MO2's Quick Install there are only windows
        try:
            return self._plan(tree) is not None
        except Exception:
            return False

    def install(self, name, tree, version, nexus_id):
        mod = str(name)
        try:
            new, what = self._place(tree, nexus_id)
        except Exception as error:
            return _window(mod, str(error) if isinstance(error, NotSure) else f"{type(error).__name__}: {error}")
        _note(mod, **what)
        return new

    def _place(self, tree, nexus_id):
        plan = self._plan(tree)
        if plan is None:
            raise NotSure("its data folder can't be told")
        kind, found = plan
        if kind == "data":
            where, folder = found[0]
            if not folder.isDir() or not _files(folder):
                raise NotSure("its data folder is empty")
            left = sorted(path for path, _ in _files(tree)
                          if not path.lower().startswith(where.lower() + "/")
                          and not path.lower().endswith(BORING))
            # Files beside a folder named Data are for the game folder, as the author laid them
            # out. Beside any other folder they may as well be part of the mod: your call.
            if left and folder.name().lower() != self._data_name():
                raise NotSure(f"besides {where} it has {', '.join(left[:3])}"
                              + (f" and {len(left) - 3} more" if len(left) > 3 else ""))
            if len(left) > 12:
                left = left[:12] + [f"and {len(left) - 12} more"]
            return folder, {"how": "data", "where": where, "left": left}
        return self._packages(tree, found, nexus_id)

    def _packages(self, tree, found, nexus_id):
        """Numbered packages: the ones MO2's own window ticks (names starting "00") and the
        ones named after a mod of the list; later packages go over earlier ones, as there."""
        known, setup = PICKING["known"], PICKING["setup"]
        try:
            own = int(nexus_id or 0)
        except (TypeError, ValueError):
            own = 0
        chosen, lines, unsure, patches = [], [], [], 0
        for _, folder in found:
            name = folder.name()
            if name[:2] == "00":
                chosen.append(folder)
                lines.append((name, True, "the core, as MO2's window ticks it", True))
                continue
            verdict, titles = known.names(name, own, True) if setup.tick_patches else (None, [])
            if verdict == "yes":
                chosen.append(folder)
                patches += 1
                lines.append((name, True, f"for {', '.join(titles)} (in your list)", True))
            elif verdict == "no":
                lines.append((name, False, f"for a setup without {', '.join(titles)}", True))
            else:
                unsure.append(f"{name}: left out - couldn't tell whether you want it")
                lines.append((name, False, "couldn't tell whether you want it", False))
        if not any(took and reason.startswith("the core") for _, took, reason, _ in lines):
            raise NotSure("it has packages to choose from and none is marked as the core")
        if unsure and setup.when_unsure == "ask":
            raise NotSure("not sure about " + unsure[0])
        new = _build(tree, [item for folder in chosen for item in _files(folder)])
        return new, {"how": "packages", "patches": patches, "unsure": unsure, "packages": lines}


def createPlugins():
    plugins = [SkyrimDownloadedInstaller()]
    if hasattr(mobase, "IPluginInstallerSimple"):
        for make in ([SkyrimDownloadedOptions] if parts is not None else []) + [SkyrimDownloadedDataFolder]:
            try:
                plugins.append(make())
            except Exception:
                pass
    return plugins
'''

from .addonparts import PARTS as _PARTS  # noqa: E402  (the text of the modules it carries)

PLUGIN_SOURCE = PLUGIN_SOURCE.replace("@PARTS@", repr(_PARTS))
