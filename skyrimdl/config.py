"""Settings and your API key, kept between runs.

On Windows the API key is encrypted with your Windows login (DPAPI), so another
user on the PC, or someone who copies the settings file, can't read it.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def config_dir() -> Path:
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "SkyrimDownloaded"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "skyrimdownloaded"


CONFIG_FILE = "settings.json"


@dataclass
class Settings:
    manager: str = "mo2"            # "mo2" or "vortex"
    mode: str = "handoff"           # "handoff" (manager downloads) or "direct" (this tool downloads)
    install: bool = True            # Vortex: install after download
    game: str = "skyrimspecialedition"
    parallel: int = 3               # downloads at once in direct mode
    mo2_instance: str = ""
    mo2_exe: str = ""
    mo2_downloads: str = ""
    vortex_downloads: str = ""
    vortex_exe: str = ""
    last_list: str = ""
    theme: str = "System"           # "System", "Light" or "Dark"
    game_version: str = ""          # e.g. "1.6.1170"; blank = don't filter by version
    game_store: str = "Steam"       # "Steam", "GOG" or "Game Pass"
    auto_separators: bool = True    # MO2: make separators and put every mod under the right one
    method: str = "assisted"        # "manual", "assisted" or "automatic": see README, Three ways to mod
    setup: dict = field(default_factory=dict)   # the My setup answers (setup.Setup.to_dict())
    setup_done: bool = False        # the first-run "answer a few questions?" was shown
    kept_picks: str = ""            # picks from before My setup: "keep", or "" (asked each time until kept)
    auto_pick: bool = True          # (before 1.18) pick files by the rules below instead of asking
    skip_extras: bool = True        # translations, readmes, sources, old/beta files stay unticked
    only_real_choices: bool = True  # ask only when there are several different main files
    prefer_words: str = ""          # comma-separated: "ESL, Desaturated"
    avoid_words: str = ""           # comma-separated: "Loose, Beta"
    window_sizes: dict = field(default_factory=dict)  # pop-up windows' sizes
    choice_page: bool = True        # the mod's Nexus page next to Choose options
    discover_open: bool = False     # the Discover panel on the side
    auto_add_patches: bool = False  # add suggested patches between your mods by themselves
    show_adult: bool = False        # adult mods in Discover
    hidden_suggestions: list = field(default_factory=list)  # mod ids you hid
    texture_size: str = ""          # "1K", "2K", "4K", "8K"; blank = no preference
    check_app_updates: bool = True  # look for a newer SkyrimDownloaded once a day
    # The last login, so opening the app doesn't need to ask Nexus again (saves a request).
    account: dict = field(default_factory=dict)
    # Requests left at the last answer from Nexus: {"daily", "hourly", "time"}.
    rate: dict = field(default_factory=dict)
    last_update_check: float = 0.0
    check_mod_updates: bool = True  # once a day: which mods in the list have new files (1 request)
    recycle_old_downloads: bool = True  # a mod's old download goes to the Recycle Bin once its update is in
    last_mod_update_check: float = 0.0
    newer_mod_ids: list = field(default_factory=list)  # mods marked as having new files
    api_key_protected: str = field(default="", repr=False)

    # -- the API key -------------------------------------------------------

    def key_fingerprint(self, key: str | None = None) -> str:
        import hashlib
        key = self.get_api_key() if key is None else key
        return hashlib.sha256(key.strip().encode()).hexdigest()[:16] if key.strip() else ""

    def get_api_key(self) -> str:
        env = os.environ.get("NEXUS_API_KEY")
        if env:
            return env.strip()
        if not self.api_key_protected:
            return ""
        try:
            return _unprotect(self.api_key_protected)
        except Exception as err:
            import logging
            logging.getLogger("skyrimdl").warning("Couldn't read the saved API key: %s", err)
            return ""

    def set_api_key(self, key: str) -> None:
        self.api_key_protected = _protect(key.strip()) if key.strip() else ""

    def game_target(self):
        """Your game and how files are picked for it, by method: Manual picks nothing for you,
        Assisted asks what My setup can't tell, Automatic takes the author's default."""
        from .gameversion import GameTarget
        from dataclasses import replace
        target = GameTarget.from_settings(self.game_version, self.game_store, self.texture_size)
        if self.method == "manual":
            return replace(target, smart=False)
        setup = replace(self.get_setup(), when_unsure="default" if self.method == "automatic" else "ask")
        return replace(target, setup=setup)

    # -- My setup ----------------------------------------------------------

    def get_setup(self):
        """The answers. Before 1.18 there was only Auto-pick: its settings become answers."""
        from .setup import Setup
        if isinstance(self.setup, dict) and self.setup:
            setup = Setup.from_dict(self.setup)
        else:
            setup = Setup(optional_files="off" if self.skip_extras else "",
                          old_files="off" if self.skip_extras else "")
        setup.texture = self.texture_size if self.texture_size in ("1K", "2K", "4K", "8K") else ""
        return setup

    def set_setup(self, setup) -> None:
        self.setup = setup.to_dict()
        self.texture_size = setup.texture

    def pick_rules(self) -> dict:
        words = lambda text: tuple(w.strip() for w in (text or "").split(",") if w.strip())
        return {"smart": bool(self.auto_pick), "skip_extras": bool(self.skip_extras),
                "only_real_choices": bool(self.only_real_choices),
                "prefer": words(self.prefer_words), "avoid": words(self.avoid_words)}

    def target_paths(self) -> dict[str, str]:
        return {k: getattr(self, k) for k in
                ("mo2_instance", "mo2_exe", "mo2_downloads", "vortex_downloads", "vortex_exe")}

    # -- load / save -------------------------------------------------------

    @classmethod
    def load(cls, folder: Path | None = None) -> "Settings":
        folder = folder or config_dir()
        for name in (CONFIG_FILE, CONFIG_FILE + ".bak"):  # the backup if the file is damaged
            try:
                data = json.loads((folder / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                known = {f.name for f in fields(cls)}
                loaded = cls(**{k: v for k, v in data.items() if k in known})
                if "method" not in data:    # before 1.18: Auto-pick on or off
                    loaded.method = "assisted" if data.get("auto_pick", True) else "manual"
                if loaded.method not in ("manual", "assisted", "automatic"):
                    loaded.method = "assisted"
                if not isinstance(loaded.setup, dict):
                    loaded.setup = {}
                return loaded
        return cls()

    def save(self, folder: Path | None = None) -> Path:
        folder = folder or config_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / CONFIG_FILE
        tmp = path.with_name(f"{CONFIG_FILE}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        # Windows can hold the file for a moment (antivirus, another save): try again.
        for attempt in range(6):
            try:
                if path.exists():
                    try:
                        _copy(path, path.with_name(CONFIG_FILE + ".bak"))
                    except (OSError, ValueError):  # unreadable or damaged: keep the last good backup
                        pass
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 5:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    raise
                time.sleep(0.1 * (attempt + 1))
        return path


def _copy(src: Path, dst: Path) -> None:
    """Keep the last good settings as a backup (only if it reads as settings)."""
    text = src.read_text(encoding="utf-8")
    json.loads(text)
    dst.write_text(text, encoding="utf-8")


def write_whole(path: Path, text: str) -> None:
    """Write a file so that there is never half of one: the new one is swapped in when it is
    complete, and the old one stays when that fails (a full disk, say)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for wait in (0.1, 0.2, 0.3, 0.4, 0.5, None):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:     # Windows: something has the old one open for a moment
                if wait is None:
                    raise
                time.sleep(wait)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def read_when_free(path: Path) -> str:
    """A file's text. Windows can hold a file for a moment (antivirus, a backup): try again."""
    for wait in (0.1, 0.2, 0.3, 0.4, None):
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


# -- protecting the key ------------------------------------------------------

def _protect(text: str) -> str:
    raw = text.encode("utf-8")
    if sys.platform == "win32":
        return "dpapi:" + base64.b64encode(_dpapi(raw, encrypt=True)).decode("ascii")
    return "plain:" + base64.b64encode(raw).decode("ascii")


def _unprotect(stored: str) -> str:
    kind, _, payload = stored.partition(":")
    raw = base64.b64decode(payload)
    if kind == "dpapi":
        return _dpapi(raw, encrypt=False).decode("utf-8")
    return raw.decode("utf-8")


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out))  # UI_FORBIDDEN
    if not ok:
        raise OSError("Windows couldn't " + ("encrypt" if encrypt else "decrypt") + " the API key")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


# -- remembered choices --------------------------------------------------------

def choices_path(list_path: Path) -> Path:
    return list_path.with_name(list_path.name + ".choices.json")


def _saved_mods(path: Path) -> dict:
    """What the choices file says about each mod ({} when there is none yet, or it is damaged).
    OSError when it is there but can't be read: that isn't the same as nothing chosen."""
    try:
        data = json.loads(read_when_free(path))
    except (FileNotFoundError, ValueError):
        return {}
    mods = data.get("mods") if isinstance(data, dict) else None
    return mods if isinstance(mods, dict) else {}


def load_choices(path: Path | None) -> dict[str, list[int]]:
    if not path:
        return {}
    try:
        mods = _saved_mods(path)
    except OSError:
        return {}
    out = {}
    for key, value in mods.items():
        ids = value.get("files") if isinstance(value, dict) else value
        if isinstance(ids, list):
            out[key] = [int(i) for i in ids if str(i).isdigit()]
    return out


def load_choice_owners(path: Path | None) -> dict[str, str]:
    """Who made each saved pick: "hand", "setup", "kept" or "". Files saved before 1.18 don't
    say, so those picks count as "kept" (carried over)."""
    if not path:
        return {}
    try:
        mods = _saved_mods(path)
    except OSError:
        return {}
    return {key: (str(value.get("by")) if isinstance(value, dict) and "by" in value else "kept")
            for key, value in mods.items()}


def remembered_picks(path: Path | None, with_setup: bool) -> tuple[dict[str, list[int]], set[str]]:
    """(the saved picks to bring back on a lookup, which of them were made by hand).

    With My setup in use, picks it made are not brought back: they're decided again from the
    answers as they are now."""
    remembered = load_choices(path)
    owners = load_choice_owners(path)
    if with_setup:
        remembered = {key: files for key, files in remembered.items() if owners.get(key, "kept") in ("hand", "kept")}
    return remembered, {key for key in remembered if owners.get(key) == "hand"}


def forget_kept_picks(path: Path | None) -> None:
    """"Decide everything again": picks carried over from before (and ones saved by 1.17, which
    don't say who made them) stop being brought back by the next lookup. Hand picks stay."""
    if not path:
        return
    try:
        mods = _saved_mods(path)
        for value in mods.values():
            if isinstance(value, dict) and value.get("by", "kept") == "kept":
                value["by"] = "setup"
        if mods:
            write_whole(path, json.dumps({"version": 1, "mods": mods}, indent=2))
    except OSError:
        return


def save_choices(path: Path, plans) -> None:
    """Remember what was picked for each mod (merged with what was saved before). OSError when
    what was saved before can't be read: writing now would lose it."""
    mods = _saved_mods(path)
    for plan in plans:
        if plan.error or plan.skipped:
            continue
        if not plan.selected and (plan.picked_by != "hand" or plan.needs_choice):
            continue                    # (nothing ticked by hand: you left the mod out)
        mods[plan.entry.key] = {
            "mod": plan.title,
            "files": list(plan.selected),
            "names": [o.name for o in plan.selected_options()],
            "by": plan.picked_by,
        }
    write_whole(path, json.dumps({"version": 1, "mods": mods}, indent=2))
