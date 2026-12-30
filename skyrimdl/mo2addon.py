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
import shutil
from pathlib import Path

PLAN_FILE = "SkyrimDownloaded-install.json"
SKIP_FILE = "SkyrimDownloaded-install.skip.json"
PLUGIN_FILE = "SkyrimDownloaded.py"
STATUS_FILE = "mo2-installing.json"
#: An add-on that hasn't said anything about a plan after this long isn't looking at it.
ADDON_SILENT = 30.0
#: An add-on that stays on one install / stops reporting for this long: a window, or MO2 closed.
ADDON_QUIET = 120.0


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
    head = {k: v for k, v in plan.items() if k != "mods"} if isinstance(plan, dict) else None
    _HEADS[str(path)] = (stamp, head)
    return head


def installing_line(downloads: Path) -> str:
    """One line on how far MO2 is with installing the current plan ("" when there's nothing to say)."""
    head = plan_head(downloads)
    return status_text(read_status(head), head) if head else ""


def plan_order(jobs: list) -> list:
    """The jobs in the order the plan installs them: list order, or with category separators
    each separator's mods together (in list order), the separators as they first come up."""
    if not any(getattr(j, "by_category", False) for j in jobs):
        return list(jobs)
    first: dict = {}
    for i, job in enumerate(jobs):
        first.setdefault(_separator(job), i)
    return [job for _, job in sorted(enumerate(jobs), key=lambda t: (first[_separator(t[1])], t[0]))]


def _separator(job) -> str:
    return getattr(job, "separator", None) or getattr(job.plan.entry, "section", "") or ""


def write_plan(downloads: Path, jobs, auto_install: bool = False, install_now: bool = False) -> Path:
    """Write the install plan for these download jobs (list order). With
    ``auto_install`` the add-on installs them by itself, in list order, as they arrive.
    ``install_now`` (the Install mods button): it installs the ones that are downloaded,
    now, and doesn't wait for the others."""
    import time
    from .downloader import safe_file_name
    per_mod: dict[int, int] = {}
    for job in jobs:
        per_mod[id(job.plan)] = per_mod.get(id(job.plan), 0) + 1
    mods, taken = [], set()
    for job in plan_order(list(jobs)):
        # A mod with several files (e.g. main file + patch) becomes one MO2 mod per file,
        # so installing the second doesn't ask to merge/replace the first.
        name = job.plan.title if per_mod[id(job.plan)] == 1 else f"{job.plan.title} - {job.option.name}"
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
    path = downloads / PLAN_FILE
    downloads.mkdir(parents=True, exist_ok=True)
    plan = {"format": 1, "id": f"{time.time():.3f}", "auto_install": bool(auto_install),
            "install_now": bool(install_now), "status": str(status_path()), "mods": mods}
    try:
        status_path().parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    path.write_text(json.dumps(plan, indent=1), encoding="utf-8")
    return path


def write_given_up(downloads: Path, file_id: int, damaged: bool = False) -> None:
    """Tell the add-on that this file of the current plan isn't coming (its download failed),
    so it doesn't hold up installing the mods below it. ``damaged``: it is there, but not the
    size Nexus gives for it - the add-on doesn't install that one by itself."""
    plan_id = json.loads((downloads / PLAN_FILE).read_text(encoding="utf-8")).get("id")
    path = downloads / SKIP_FILE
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
    path.write_text(json.dumps({"plan": plan_id, "files": sorted(files), "damaged": sorted(bad)}),
                    encoding="utf-8")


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
Installer (FOMOD) windows appear as usual. Mods already installed are skipped.
By itself it installs while the rest still downloads: each mod as soon as it and
everything above it in the list has arrived.
Made by SkyrimDownloaded - https://github.com/lordfulger/SkyrimDownloaded
"""

import configparser
import json
import os

import mobase

try:
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication, QMessageBox
except ImportError:  # MO2 before 2.5
    try:
        from PyQt5.QtCore import QTimer
        from PyQt5.QtGui import QIcon
        from PyQt5.QtWidgets import QApplication, QMessageBox
    except ImportError:  # outside MO2 (tests)
        QIcon = QApplication = QMessageBox = QTimer = None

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
TITLE = "SkyrimDownloaded"


def read_plan_file(downloads):
    with open(os.path.join(downloads, PLAN_FILE), encoding="utf-8") as fh:
        return json.load(fh)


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


def ensure_separator(organizer, title):
    """The MO2 separator called ``title``: (its mod name, whether it was just made)."""
    name = title + SEPARATOR
    mod_list = organizer.modList()
    if name in mod_list.allMods():
        return name, False
    try:
        created = organizer.createMod(mobase.GuessedString(name))
        if created is not None:
            return created.name(), True
    except Exception:
        pass
    # Fallback: a separator is just an empty mod folder whose name ends in "_separator".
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
    return name, True


def _priority(mod_list, name):
    try:
        return mod_list.priority(name)
    except Exception:
        return mod_list.allMods().index(name)


def _left_pane(mod_list):
    """Mods (and separators) from the top of the left pane down (lowest priority first)."""
    names = [n for n in mod_list.allMods() if _priority(mod_list, n) >= 0]
    return sorted(names, key=lambda n: _priority(mod_list, n))


def _move_after(mod_list, name, anchor):
    """Put ``name`` just below ``anchor`` in the left pane (None: at the very bottom)."""
    order = _left_pane(mod_list)
    if not order:
        return False
    target = _priority(mod_list, order[-1]) if anchor is None else _priority(mod_list, anchor)
    if anchor is not None and _priority(mod_list, name) > target:
        target += 1  # moving up: land after the anchor, not before it
    try:
        return bool(mod_list.setPriority(name, target)) is not False
    except Exception:
        return False


def arrange(organizer, plan, mod_names, new_names=None):
    """Put the newly installed mods in the list's order under the list's separators.

    Mods that were already installed stay where you put them. A separator that already
    exists stays where it is and new mods go after the last mod under it; a new separator
    goes at the bottom. Returns the names moved."""
    mod_list = organizer.modList()
    new_names = set(n for n in (mod_names if new_names is None else new_names) if n)
    moved = []
    current = current_name = None
    for entry, name in zip(plan, mod_names):
        sep = (entry.get("separator") or "").strip()
        if sep and sep != current:
            sep_name, made = ensure_separator(organizer, sep)
            current = sep
            current_name = sep_name
            if made and sep_name in mod_list.allMods():
                _move_after(mod_list, sep_name, None)
                moved.append(sep_name)
        elif not sep:
            current, current_name = None, None
        if not name or name not in new_names or name not in mod_list.allMods():
            continue
        if current_name and current_name in mod_list.allMods():
            order = _left_pane(mod_list)
            i = order.index(current_name)
            j = i + 1
            while j < len(order) and not order[j].endswith(SEPARATOR):
                j += 1
            last = order[j - 1]
            if last != name:
                _move_after(mod_list, name, last)
        else:
            _move_after(mod_list, name, None)
        moved.append(name)
    return moved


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


def meta_index(downloads, hidden=False):
    """{(mod_id, file_id): archive name} from the .meta files MO2 keeps beside downloads.
    ``hidden``: the hidden downloads instead."""
    index = {}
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
        if cached[1] is not None and cached[1][2] == hidden and name[:-5] in files:
            index[cached[1][:2]] = name[:-5]
    prefix = os.path.join(downloads, "")
    for path in [p for p in _META_CACHE if p.startswith(prefix) and p not in seen]:
        del _META_CACHE[path]
    return index


def installed_archives(organizer):
    """Download names already installed as mods."""
    done = set()
    mod_list = organizer.modList()
    for name in mod_list.allMods():
        get = getattr(mod_list, "getMod", None)
        mod = get(name) if get else organizer.getMod(name)
        try:
            source = mod.installationFile() if mod else ""
        except Exception:
            source = ""
        if source:
            done.add(os.path.basename(source).lower())
    return done


def make_steps(organizer, downloads, plan):
    """What to do: [(entry, archive or None, already_installed)] in list order."""
    index = meta_index(downloads)
    hidden = meta_index(downloads, hidden=True)
    installed = installed_archives(organizer)
    steps = []
    for entry in plan:
        key = (int(entry.get("mod_id") or 0), int(entry.get("file_id") or 0))
        # A hidden download is still a download: hidden once installed, as a rule (by this
        # add-on, or by MO2's own "hide downloads after installation").
        archive = index.get(key) or hidden.get(key)
        if archive is None and os.path.isfile(os.path.join(downloads, entry.get("archive") or "")):
            archive = entry["archive"]
        steps.append((entry, archive, bool(archive) and archive.lower() in installed))
    return steps


def run(organizer, downloads, steps, ask_continue=lambda message: True, set_order=True, finish=True,
        on_install=lambda entry: None, hide=False):
    """Install the steps, then order and enable the mods. Returns a summary dict.
    ``finish=False`` is one round of installing while the rest downloads: only the mods
    just installed are switched on, and MO2 isn't asked to refresh."""
    installed, skipped, missing, failed, names = [], [], [], [], []
    mod_list = organizer.modList()
    by_archive = {}
    for name in mod_list.allMods():
        get = getattr(mod_list, "getMod", None)
        mod = get(name) if get else organizer.getMod(name)
        try:
            if mod and mod.installationFile():
                by_archive[os.path.basename(mod.installationFile()).lower()] = name
        except Exception:
            pass
    step_names = []
    stopped = False
    for entry, archive, already in steps:
        if stopped or not archive:
            if not archive:
                missing.append(entry.get("file") or entry.get("name"))
            step_names.append(None)
            continue
        if already:
            skipped.append(archive)
            step_names.append(by_archive.get(archive.lower()))
            continue
        on_install(entry)
        try:
            mod = organizer.installMod(os.path.join(downloads, archive), entry.get("name") or "")
        except Exception:
            mod = None
        if mod is None:
            failed.append(archive)
            step_names.append(None)
            if not ask_continue(f"{entry.get('name')} wasn't installed (cancelled or failed). Carry on with the rest?"):
                stopped = True
            continue
        installed.append(archive)
        step_names.append(mod.name())
    names = [n for n in dict.fromkeys(step_names) if n]
    new = set()
    for (e, archive, already), name in zip(steps, step_names):
        if name and not already:
            new.add(name)
    if set_order:
        arrange(organizer, [e for e, _, _ in steps], step_names, new)
    for name in names:
        if not finish and name not in new:
            continue
        try:
            mod_list.setActive(name, True)
        except Exception:
            pass
    if hide:        # all at once: MO2 re-reads its whole downloads list when a .meta changes
        for archive in installed + skipped:
            hide_download(os.path.join(downloads, archive))
    if finish:
        try:
            organizer.refresh()
        except Exception:
            pass
    return {"installed": installed, "skipped": skipped, "missing": missing, "failed": failed, "ordered": names,
            "stopped": stopped}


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
        try:
            organizer.onUserInterfaceInitialized(lambda window: self._start_watching())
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

    def _while_downloading(self):
        try:
            value = self._organizer.pluginSetting(self.name(), "while_downloading")
            return value is None or bool(value)
        except Exception:
            return True

    def _todo(self, plan_id, steps):
        """The steps left to try: not the installs that were cancelled or failed before, and
        not the downloads that aren't mods (a tool's .exe)."""
        tried = self._tried.get(plan_id) or ()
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
            self._organizer.setPluginSetting(QUICK_INSTALL[0], QUICK_INSTALL[1], True)
            return True
        except Exception:
            return False

    def _hide_installed(self):
        try:
            value = self._organizer.pluginSetting(self.name(), "hide_installed")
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
        gone = given_up(downloads, plan_id)
        try:
            names = hash(frozenset(e.name for e in os.scandir(downloads)))
        except OSError:
            names = None
        seen = (plan_id, names, frozenset(gone), len(self._tried.get(plan_id) or ()), self._while_downloading())
        self._looks += 1
        if self._looked and self._looked[0] == seen and self._looks % LOOK_AGAIN:
            return self._looked[1]
        steps = make_steps(self._organizer, downloads, plan.get("mods") or [])
        counts = self._counts(steps, gone)
        look = {"counts": counts, "waiting": bool(counts["waiting_for"]),
                "ready": any(not s[2] for s in self._todo(plan_id, ready_steps(steps, gone)))}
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
        if not plan.get("auto_install") or not plan_id or plan_id in self._broken \
                or plan_id in done_plans(downloads):
            return None
        if self._going == plan_id or plan.get("install_now"):
            return "install"        # (asked for in SkyrimDownloaded: also with automatic installing off)
        if not self._auto_enabled():
            self._say(plan, state="off")
            return None
        look = self._look(downloads, plan)
        present = look["counts"]["arrived"]
        if self._seen[0] != plan_id or self._seen[1] != present:
            self._seen = (plan_id, present, now)
        if not look["waiting"]:
            return "install"
        if self._while_downloading() and look["ready"]:
            return "some"
        self._say(plan, state="waiting", mode="list order" if self._while_downloading() else "end",
                  **look["counts"])
        if present and now - self._seen[2] > WAIT_BEFORE_ASKING and plan_id not in self._asked:
            return "ask"
        return None

    def _poll(self):
        plan = {}
        try:
            action = self.check_auto()
            if action is None:
                return
            downloads = self._organizer.downloadsPath()
            plan = read_plan_file(downloads)
            if action == "ask":
                self._asked.add(plan.get("id"))
                if not self._ask("Some of SkyrimDownloaded's downloads haven't arrived for a while. "
                                 "Install the ones that have, now?"):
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
            try:
                QMessageBox.warning(self._parent, TITLE, f"Automatic install stopped: {err}\n\nTools > "
                                    "\"SkyrimDownloaded: install downloaded mods\" installs the rest by hand.")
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
                steps = ready_steps(steps, gone)
            steps = self._todo(plan_id, steps)
            bad = damaged(downloads, plan_id) if rounds else ()
            left_out = [s[1] for s in steps if s[1] and not s[2] and int(s[0].get("file_id") or 0) in bad]
            steps = [s for s in steps if s[1] not in left_out]
            self._going = None
            if rounds and sum(1 for s in steps if s[1] and not s[2]) > ROUND:
                if finish:
                    self._going = plan_id       # the next rounds carry on to the end
                steps, finish = one_round(steps, ROUND), False
            done = [counts["installed"]]

            def on_install(entry):
                self._say(plan, state="installing", now=entry.get("name") or "",
                          **dict(counts, installed=done[0]))
                done[0] += 1

            switched = self._skip_quick_install()
            try:
                result = run(self._organizer, downloads, steps, ask_continue=self._ask, finish=finish,
                             on_install=on_install, hide=self._hide_installed())
            finally:
                if switched:            # installs you start yourself in MO2 show it as before
                    try:
                        self._organizer.setPluginSetting(QUICK_INSTALL[0], QUICK_INSTALL[1], False)
                    except Exception:
                        pass
            self._looked = None
            self._tried.setdefault(plan_id, set()).update(a.lower() for a in result["failed"])
            tally = self._tally.setdefault(plan_id, {"installed": [], "failed": []})
            earlier = set(tally["installed"])
            tally["installed"] += result["installed"]
            tally["failed"] += result["failed"]
            after = self._counts(make_steps(self._organizer, downloads, plan.get("mods") or []), gone)
            if finish or result["stopped"]:
                mark_done(downloads, plan_id)
                self._tally.pop(plan_id, None)
                self._say(plan, state="done", **after)
                self._report(dict(result, installed=tally["installed"], failed=tally["failed"],
                                  left_out=left_out, not_mods=not_mods,
                                  skipped=[a for a in result["skipped"] if a not in earlier]))
            else:
                self._say(plan, state="waiting", mode="list order", **after)
        finally:
            self._busy = False

    def _report(self, result):
        lines = [f"Installed: {len(result['installed'])}", f"Already installed: {len(result['skipped'])}"]
        if result["failed"]:
            lines.append(f"Not installed: {', '.join(result['failed'][:10])}")
        if result["missing"]:
            lines.append(f"Not downloaded yet: {', '.join(str(m) for m in result['missing'][:10])}")
        if result.get("not_mods"):
            lines.append("Not mods, so left in the downloads folder for you to run or unpack yourself: "
                         f"{', '.join(result['not_mods'][:10])}")
        if result.get("left_out"):
            lines.append("Left alone, the download isn't the size Nexus gives for it (delete it in the "
                         f"Downloads tab and download it again): {', '.join(result['left_out'][:10])}")
        lines.append("\nThe mods are in your list's order (with its separators) at the bottom of the left pane. "
                     "Run LOOT next to sort the plugins.")
        QMessageBox.information(self._parent, TITLE, "\n".join(lines))

    def name(self):
        return "SkyrimDownloaded Installer"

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
                    mobase.PluginSetting("hide_installed", "Hide a download in the Downloads tab once its mod "
                                         "is installed (the file stays; Un-Hide All brings it back)", True)]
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
        answer = QMessageBox.question(self._parent, TITLE, text, buttons)
        yes = QMessageBox.StandardButton.Yes if hasattr(QMessageBox, "StandardButton") else QMessageBox.Yes
        return answer == yes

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
        text += (".\n\nInstaller windows appear as usual. Afterwards the mods are put in your list's order "
                 "at the bottom of the left pane and switched on.\n\nStart?")
        if not todo and not steps:
            return
        if not self._ask(text):
            return
        plan = read_plan_file(downloads)
        self._tried.pop(plan.get("id"), None)       # asked for by hand: try the cancelled ones again
        self._install(downloads, plan)


def createPlugin():
    return SkyrimDownloadedInstaller()
'''
