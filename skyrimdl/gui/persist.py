"""Settings, and saving / restoring the work in progress."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .dialogs import ChoiceDialog, CompatDialog, UpdatesDialog


class PersistMixin:
    _corrected: list = []       # mods whose pick was put right on opening, until you were asked

    def _load_settings(self) -> None:
        s = self.settings
        # Fill these in first: logging in below saves settings, which reads them.
        self.version_var.set(gameversion.preset_label(s.game_version))
        self.store_var.set(s.game_store if s.game_store in gameversion.STORES else "Steam")
        WINDOW_SIZES.update({k: v for k, v in (s.window_sizes or {}).items() if isinstance(v, str)})
        self.texture_var.set(s.texture_size if s.texture_size in TEXTURE_SIZES else NO_TEXTURE_PREF)
        self.method_var.set(s.method)
        self._show_method()
        self._last_target = self._target_key(self._target_game())
        self.key_var.set(s.get_api_key())
        self.manager_var.set(s.manager if s.manager in ("mo2", "vortex") else "mo2")
        self.mode_var.set(s.mode if s.mode in ("handoff", "direct") else "handoff")
        self.install_var.set(s.install)
        self.separators_var.set(bool(s.auto_separators))
        for key, var in self.path_vars.items():
            var.set(getattr(s, key, ""))
        for var in self.path_vars.values():
            var.trace_add("write", lambda *a: self._update_where())
        self._manager_changed()
        if self.list_path and self.list_path.is_file():
            self._read_list(self.list_path)
        if self.key_var.get():
            self.login(quiet=True)
        # Fill in whatever's still blank from a quick look around (registry, usual places).
        self._restore_session()
        self.find_folders(deep=False)
        if not s.game_version:
            self.root.after(300, lambda: self.detect_game(quiet=True))

    def _save_settings(self) -> None:
        s = self.settings
        s.manager = self.manager_var.get()
        s.mode = self.mode_var.get()
        s.install = self.install_var.get()
        s.auto_separators = self.separators_var.get()
        for key, var in self.path_vars.items():
            setattr(s, key, var.get().strip())
        if self.key_var.get().strip():  # an empty box doesn't wipe the saved key (Log out does)
            s.set_api_key(self.key_var.get())
        s.theme = self.theme_var.get()
        if self.client is not None and self.client.rate.daily_remaining is not None:
            s.rate = {"daily": self.client.rate.daily_remaining, "hourly": self.client.rate.hourly_remaining,
                      "time": time.time()}
        s.game_version = gameversion.version_text(self._target_game().version)
        s.game_store = self.store_var.get()
        s.window_sizes = dict(WINDOW_SIZES)
        s.texture_size = self._target_game().texture
        s.last_list = str(self.list_path) if self.list_path else ""
        try:
            s.save()
        except OSError as err:
            log.warning("Couldn't save the settings: %s", err)

    def save_session(self, now: bool = False, wait: bool = False) -> None:
        """Save the work in progress (a moment after each change, and on close)."""
        if self._restoring:
            return
        if self._save_job:
            try:
                self.root.after_cancel(self._save_job)
            except tk.TclError:
                pass
            self._save_job = None
        if not now:
            self._save_job = self.root.after(1200, lambda: self.save_session(now=True))
            return
        reqs = dict(self._req_cache)
        if self.client:
            reqs.update({k: v for k, v in list(self.client._cache.items())
                         if k.startswith("req:") and v is not None})
        try:
            sash = round(self.sash_fraction, 3)
        except tk.TclError:
            sash = None
        data = session.snapshot(
            list_text=self.list_text.get("1.0", "end-1c"),
            list_path=str(self.list_path or ""), plans=self.plans, report=self.compat,
            requirements=reqs, declined=self.declined,
            ui={"show_other": self.other_var.get(), "show_old": self.old_var.get(),
                "patch_declined": sorted(self.__dict__.get("patch_declined", set())),
                "choose_start": getattr(self, "choose_start", ""),
                "plans_file": str(self._plans_file or ""), "plans_here": self._plans_here,
                "redo": {str(k): v for k, v in (self.__dict__.get("redo") or {}).items()},
                "geometry": self.root.geometry(), "maximized": self.is_maximized(), "sash": sash})
        if wait:
            self._write_session(data)
            return
        # Writing a big session takes a moment: do it off the window's thread, newest wins.
        if getattr(self, "_session_q", None) is None:
            self._session_q = queue.Queue()
            threading.Thread(target=self._session_write_loop, daemon=True, name="session-writer").start()
        self._session_q.put(data)

    def _session_write_loop(self) -> None:
        while True:
            data = self._session_q.get()
            while True:  # skip to the newest copy if several queued up
                try:
                    data = self._session_q.get_nowait()
                except queue.Empty:
                    break
            self._write_session(data)

    def _write_session(self, data) -> None:
        lock = self.__dict__.setdefault("_session_lock", threading.Lock())
        with lock:
            try:
                session.write(self.session_file, data)
            except OSError as err:
                log.warning("Couldn't save the session: %s", err)
                self.events.put(("status", f"Couldn't save your progress: {err}"))

    def save_progress(self) -> None:
        self.save_session(now=True)
        self.status_var.set("Progress saved - it'll all be here next time you open the app.")

    def _list_edited(self, _event=None) -> None:
        if self.list_text.edit_modified():
            self.list_text.edit_modified(False)
            self.save_session()
            if getattr(self, "list_find_var", None) is not None and self.list_find_var.get().strip():
                self._highlight_list()  # keep the Find marks right as the list changes

    def _restore_session(self) -> None:
        restored = session.load(self.session_file)
        if not restored or restored.empty:
            self._restoring = False
            return
        self._restoring = True
        try:
            self.list_text.delete("1.0", "end")
            self.list_text.insert("1.0", restored.list_text)
            self.list_text.edit_modified(False)
            if restored.list_path:
                self.list_path = Path(restored.list_path)
                self.list_label.set(restored.list_path)
            self.plans, self._picks_kept = restored.plans, None
            if "plans_here" in restored.ui:
                self._plans_here = bool(restored.ui["plans_here"])
                self._plans_file = Path(restored.ui["plans_file"]) if restored.ui.get("plans_file") else None
            else:       # a session from before this was kept
                listed = {e.key for e in parse_list(restored.list_text, self.settings.game)[0]}
                self._plans_here = all(p.entry.key in listed for p in self.plans)
                self._plans_file = self.list_path if self._plans_here and self._list_is_saved() else None
            threading.Thread(target=learn_links, args=(list(self.plans), nexuscache.shared()), daemon=True).start()
            for plan in self.plans:  # work out the version fit again for the current game
                annotate(plan.options, self._target_game())
            mended = updates.mend(self.plans, self._target_game())
            if mended:
                log.info("Picks moved from an old file to the current one: %s", "; ".join(p.title for p in mended))
            self._corrected = [p for p in mended if p.selected]
            self.compat = restored.report
            self._req_cache = {k: v for k, v in restored.requirements.items()}
            self.declined = restored.declined
            self.patch_declined = set(restored.ui.get("patch_declined") or [])
            self.choose_start = str(restored.ui.get("choose_start") or "")
            self.redo = {int(k): float(v) for k, v in (restored.ui.get("redo") or {}).items()}
            ui = restored.ui
            self.other_var.set(bool(ui.get("show_other")))
            self.old_var.set(bool(ui.get("show_old")))
            if ui.get("maximized", True):
                self.maximize()  # full screen unless you un-maximized it last time
            elif ui.get("geometry"):
                self._want_max = False
                try:
                    self.root.geometry(ui["geometry"])
                except tk.TclError:
                    pass
            if ui.get("sash"):
                sash = float(ui["sash"])
                # Older versions saved pixels; now it's a share of the height.
                self.sash_fraction = sash if 0 < sash < 1 else 0.33
                self._sash_ready = False
                self._place_sash()
            self._fill_tree()
        finally:
            self._restoring = False
        waiting = sum(1 for p in self.plans if p.needs_choice and not p.error)
        msg = f"Welcome back - restored your work from {restored.when}"
        if self.plans:
            msg += f" ({len(self.plans)} mods" + (f", {waiting} still to choose" if waiting else "") + ")"
        msg += "."
        if self._corrected:
            self.save_session()         # corrected once, and said once
            n = len(self._corrected)
            msg += (f" {n} file pick{' was' if n == 1 else 's were'} corrected for your game version: "
                    "Start downloads gets what isn't there yet.")
            self.root.after(1500, self._offer_corrected)
        self.status_var.set(msg)

    def _offer_corrected(self) -> None:
        """Once, when picks were corrected on opening and the list was downloaded before: MO2
        waits for files nobody has asked for yet."""
        if not self._corrected:
            return
        if self._in_the_way() or self._run_stage or (self.client is None and self.key_var.get().strip()):
            self.root.after(2000, self._offer_corrected)        # looking around, logging in, a window is open
            return
        here = {id(p) for p in self.plans}
        mine, self._corrected = [p for p in self._corrected if id(p) in here], []
        try:
            target = self._target()
            folder = target.downloads_dir()
            wanted = [j for j in jobs_for(mine) if not target.existing(j.option)]
            before = mo2addon.plan_head(folder) is not None or any(
                target.existing(j.option) for j in jobs_for(self.plans))
        except (ManagerError, OSError):
            return
        if not wanted or not before:
            return
        n = len(wanted)
        if messagebox.askyesno(
                "Corrected files", f"{n} file{' was' if n == 1 else 's were'} corrected for your game version and "
                f"{'isn' if n == 1 else 'aren'}'t downloaded yet.\n\nStart downloads now?", parent=self._parent()):
            self.start()

    def start_over(self) -> None:
        if self.busy_with_list("starting over"):
            return
        if (self.plans or self.list_text.get("1.0", "end-1c").strip()) and not messagebox.askyesno(
                "Start over", "Clear the mod list, the looked-up mods and your choices?\n\n"
                "(A list you saved to a file stays on disk.)", parent=self._parent()):
            return
        self._keep_choices()
        self._restoring = True
        try:
            self.plans, self.compat, self.jobs = [], None, []
            self._undo, self._plans_file, self._plans_here = None, None, True
            self._req_cache, self.declined = {}, set()
            self.list_text.delete("1.0", "end")
            self.list_path = None
            self.list_label.set("(type or paste links below)")
            self._fill_tree()
            self.info.configure(state="normal")
            self.info.delete("1.0", "end")
            self.info.configure(state="disabled")
        finally:
            self._restoring = False
        session.clear(self.session_file)
        self.status_var.set("Started over.")

