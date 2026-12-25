"""Step 3: the mod list, looking mods up, missing requirements."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .dialogs import ChoiceDialog, CompatDialog, RequirementsDialog, UpdatesDialog


def running_now(app) -> bool:
    """A Run (Automatic) is in progress."""
    return bool(getattr(app, "_run_stage", ""))


class ListMixin:
    def _read_list(self, path: Path) -> None:
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as err:
            messagebox.showerror("SkyrimDownloaded", f"Can't read {path}:\n{err}", parent=self._parent())
            return
        self.list_path = path
        self.list_label.set(str(path))
        self.list_text.delete("1.0", "end")
        self.list_text.insert("1.0", text)

    def open_list(self) -> None:
        if self.busy_with_list("opening another list"):
            return
        current = self.list_text.get("1.0", "end-1c").strip()
        if current and not self._list_is_saved():
            answer = messagebox.askyesnocancel(
                "Open list", "The list in the window has changes that aren't saved to a file.\n\n"
                "Yes: save them first\nNo: open another list anyway", parent=self._parent())
            if answer is None:
                return
            if answer:
                self.save_list()
                if not self._list_is_saved():
                    return  # saving was cancelled
        path = filedialog.askopenfilename(title="Open mod list",
                                          filetypes=[("Text files", "*.txt *.md *.csv"), ("All files", "*")])
        if path:
            self._read_list(Path(path))

    def save_list(self) -> None:
        path = filedialog.asksaveasfilename(title="Save mod list", defaultextension=".txt",
                                            filetypes=[("Text files", "*.txt")])
        if path:
            try:
                Path(path).write_text(self.list_text.get("1.0", "end-1c"), encoding="utf-8")
            except OSError as err:
                messagebox.showerror("Save mod list", f"Couldn't save it there: {err}", parent=self._parent())
                return
            self.list_path = Path(path)
            self.list_label.set(path)
            self.status_var.set(f"Saved the list to {path}.")

    def _list_is_saved(self) -> bool:
        if not self.list_path or not self.list_path.is_file():
            return False
        try:
            on_disk = self.list_path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            return False
        return on_disk.rstrip() == self.list_text.get("1.0", "end-1c").rstrip()

    def import_collection(self) -> None:
        """Start (or add to) the list from a Nexus Collection's link."""
        if self.busy_with_list("starting from a collection"):
            return
        if self.client is None:
            messagebox.showinfo("Collection", "Log in first.", parent=self._parent())
            return
        from tkinter import simpledialog
        link = simpledialog.askstring(
            "Start from a Nexus Collection",
            "Paste the collection's link (from its page on Nexus Mods):", parent=self._parent())
        if not link:
            return
        parsed = collections.parse_link(link)
        if not parsed:
            messagebox.showerror("Collection", "That doesn't look like a link to a Nexus Collection "
                                 "(\u2026nexusmods.com/games/skyrimspecialedition/collections/abc123).",
                                 parent=self._parent())
            return
        game, slug, revision = parsed
        client = self.client
        self.status_var.set("Getting the collection from Nexus\u2026")
        self.new_operation()

        def work():
            data = client.collection(slug, game, revision)
            self.events.put(("collection", (data, game)))
        self._background(work)

    def build_from_mo2(self) -> None:
        """Make the list from your MO2 setup: the profile's mods in order, under its separators,
        with the exact files installed."""
        if self.busy_with_list("building the list from MO2"):
            return
        from .. import mo2import
        try:
            target = make_target("mo2", self.settings.game, **{k: v.get().strip() for k, v in self.path_vars.items()})
            instance = target.instance_dir
        except ManagerError:
            instance = None
        if not instance or not (instance / "ModOrganizer.ini").is_file():
            messagebox.showinfo("Build from MO2", "Pick your MO2 instance in step 2 first (Find automatically "
                                "can do it).", parent=self._parent())
            return
        profiles = mo2import.profile_names(instance)
        if not profiles:
            messagebox.showinfo("Build from MO2", f"No profiles found in {mo2import.profiles_dir(instance)}.",
                                parent=self._parent())
            return
        profile = mo2import.current_profile(instance)
        if len(profiles) > 1:
            profiles.sort(key=lambda n: n != profile)
            profile = pick_one(self.root, "Build from MO2", "Which MO2 profile?", profiles,
                               lambda n: n + ("   (the one MO2 has open)" if n == mo2import.current_profile(instance) else ""))
            if not profile:
                return
        built = mo2import.build_list(instance, target.mods_dir(), self.settings.game, profile)
        if not built.mods and not built.off:
            messagebox.showinfo("Build from MO2", f"The profile \"{profile}\" has no mods from Nexus.",
                                parent=self._parent())
            return
        text = built.text
        current = self.list_text.get("1.0", "end-1c").strip()
        if current:
            answer = messagebox.askyesnocancel(
                "Build from MO2", f"Found {built.mods} mods from Nexus in \"{profile}\".\n\n"
                "Yes: add them to your current list\nNo: replace your list with them", parent=self._parent())
            if answer is None:
                return
            if answer:
                text = current + "\n\n" + text
        self.list_text.delete("1.0", "end")
        self.list_text.insert("1.0", text)
        self.list_path = None
        self.list_label.set(f"(from MO2 profile {profile})")
        extra = []
        if built.off:
            extra.append(f"{built.off} switched off in MO2 are in the list as comments")
        if built.not_nexus:
            extra.append(f"{built.not_nexus} not from Nexus are noted as comments")
        self.status_var.set(f"Built the list from MO2: {built.mods} mods, {built.separators} separators"
                            + (" (" + "; ".join(extra) + ")" if extra else "") + ". Press Look up mods next.")
        log.info("Built list from MO2 profile %s: %d mods", profile, built.mods)

    def _collection_loaded(self, data, game) -> None:
        text, count = collections.to_list(data, game)
        name = (data.get("collection") or {}).get("name") or "the collection"
        current = self.list_text.get("1.0", "end-1c").strip()
        if current:
            answer = messagebox.askyesnocancel(
                "Collection", f"{name} has {count} mods.\n\nYes: add them to your current list\n"
                "No: replace your list with them", parent=self._parent())
            if answer is None:
                return
            if answer:
                text = current + "\n\n" + text
        self.list_text.delete("1.0", "end")
        self.list_text.insert("1.0", text)
        self.list_path = None
        self.list_label.set(f"(from the collection {name})")
        self.status_var.set(f"Added {count} mods from {name}. Change the list if you like, then Look up mods.")
        log.info("Imported collection %s (%d mods)", name, count)

    def lookup(self) -> bool | None:
        """Look the list up on Nexus. True when the lookup started."""
        if self.client is None:
            messagebox.showinfo("SkyrimDownloaded", "Log in with your API key first.", parent=self._parent())
            return
        entries, problems = parse_list(self.list_text.get("1.0", "end-1c"), self.settings.game)
        if problems and self._run_stage:
            if not any(h.startswith("lines") for h, _ in self._run_notes):
                self._run_notes.append(("lines in the list that couldn't be read", problems[:40]))
        elif problems:
            messagebox.showwarning("Problems in the list", "\n".join(problems[:20]), parent=self._parent())
        if not entries:
            messagebox.showinfo("SkyrimDownloaded", "No Nexus links or mod numbers in the list.", parent=self._parent())
            return
        warning = sharing.version_warning(sharing.list_meta(self.list_text.get("1.0", "end-1c")),
                                          self._target_game())
        if warning and not self._run_stage:
            messagebox.showinfo("Shared list", warning, parent=self._parent())
        self._offer_shared_setup(self.list_text.get("1.0", "end-1c"))
        others = sorted({e.game for e in entries if e.game != self.settings.game})
        if others and not self._ask(
                "other-games", "Other games", "Some links are for other games (" + ", ".join(others)
                + "). Your mod manager may refuse them. Carry on?"):
            return
        self._list_was_saved = self._list_is_saved()
        store = choices_path(self.list_path) if self._list_was_saved else None
        from ..config import remembered_picks
        remembered, hand = ({}, set()) if self.fresh_var.get() else \
            remembered_picks(store, with_setup=self.settings.method != "manual")
        if not self.fresh_var.get():  # keep what was ticked in this window
            remembered.update({p.entry.key: list(p.selected) for p in self.plans
                               if p.chosen_by_user and not p.needs_choice and not p.error})
            hand |= {p.entry.key for p in self.plans if p.picked_by == "hand"}
            hand -= {p.entry.key for p in self.plans if p.picked_by == "kept"}
        client = self.client
        client.refresh = self.refresh_var.get()
        needed = client.estimate_lookup([(e.game, e.mod_id) for e in entries if e.rule.mode != "skip"])
        if not self._requests_ok(needed, f"Looking up {len(entries)} mods"):
            client.refresh = False
            return
        self._save_settings()
        target = self._target_game()
        made, saved = client.requests_made, client.requests_saved

        def work():
            try:
                plans = resolve(client, entries, remembered=remembered, target=target, hand=hand,
                                on_progress=lambda d, t, p: self.events.put(("lookup-progress", (d, t))))
            finally:
                client.refresh = False
            self._lookup_cost = (client.requests_made - made, client.requests_saved - saved)
            self.events.put(("plans", plans))
        self.refresh_var.set(False)
        self.new_operation()
        self._background(work)
        return True

    def _offer_shared_setup(self, text: str) -> None:
        """A shared list can carry its author's My setup answers: offer them, once per list."""
        shared = sharing.shared_setup(text)
        if shared is None or self.settings.method == "manual" or self._run_stage:
            return
        mine = self.settings.get_setup()
        line = json.dumps(shared.to_dict(), sort_keys=True)
        if line == getattr(self, "_shared_setup_seen", "") or not sharing.setup_differs(mine, shared):
            return
        self._shared_setup_seen = line
        if messagebox.askyesno("Shared list", "This list comes with its author's My setup answers (body, "
                               "graphics, texture size...).\n\nUse them? Yours are kept where they didn't "
                               "answer. You can change them under My setup.", parent=self._parent()):
            merged = sharing.merge_setup(mine, shared)
            self.settings.set_setup(merged)
            self.texture_var.set(merged.texture or NO_TEXTURE_PREF)

    def _check_requirements(self) -> None:
        client, plans = self.client, list(self.plans)

        if self.cancel.is_set():  # Stop was pressed during the lookup: skip the checks
            return

        def work():
            missing, checked = missing_requirements(client, plans)
            if self.cancel.is_set():
                return
            # Also look for patch files for other mods in the list (no pop-up: they're just ticked).
            report = compat.check(plans, client)
            self.events.put(("requirements", (missing, checked, report)))
        self._background(work)

    def _patch_key(self, plan, fid) -> str:
        return f"{plan.entry.key}:{fid}"

    def auto_tick_patches(self, report) -> int:
        """Tick patch files meant for other mods in the list (e.g. EasyNPC's files for
        Pandorable / Interesting NPCs when those are in the list too), unless you unticked them."""
        declined = self.__dict__.setdefault("patch_declined", set())
        ticked = 0
        setup = self._target_game().setup
        if setup is not None and not setup.tick_patches:   # My setup > Patching: switched off
            return 0
        for plan, fid in compat.patches_to_tick(
                report, skip=lambda p, f: self._patch_key(p, f) in declined,
                texture=self._target_game().texture):
            compat.tick_patch(plan, fid)  # a "DynDOLOD version" main file replaces the plain one
            ticked += 1
            if "patches" not in plan.reason:
                plan.reason = (plan.reason + " + " if plan.reason else "") + "patches for mods in your list"
        return ticked

    # -- requirements: what each mod needs, and adding what's missing ------------

    def requirement_rows(self, plan: ModPlan) -> list[dict]:
        """A mod's requirements on Nexus, each with a link and whether it's in the list."""
        key = f"req:{plan.entry.game}/{plan.entry.mod_id}"
        reqs = (self.client._cache.get(key) if self.client else None) or self._req_cache.get(key) or []
        if not reqs:
            # Looked up on an earlier run: it's in the saved answers on this PC (no request).
            try:
                from ..nexus import Requirement
                from ..nexuscache import shared
                saved = shared().get(key)
                reqs = [Requirement(**r) for r in saved] if saved else []
            except Exception:
                reqs = []
        listed = self._listed_mods()
        rows = []
        for r in reqs:
            url = r.url or (f"https://www.nexusmods.com/{plan.entry.game}/mods/{r.mod_id}" if r.mod_id else "")
            if r.dlc:
                status = "dlc"
            elif r.external or not r.mod_id:
                status = "outside"
            else:
                status = "listed" if (plan.entry.game, r.mod_id) in listed else "missing"
            rows.append({"name": r.name, "url": url, "notes": r.notes, "status": status,
                         "needed_by": plan.title, "optional": compat.optional_note(r.notes)})
        return rows

    def _listed_mods(self) -> set:
        """(game, mod id) of every mod in the list, including ones added but not looked up yet."""
        entries, _ = parse_list(self.list_text.get("1.0", "end-1c"), self.settings.game)
        return {(e.game, e.mod_id) for e in entries} | {(p.entry.game, p.entry.mod_id) for p in self.plans}

    def add_requirement_to_list(self, url: str, needed_by: str) -> bool:
        """Add a required mod to the list (looked up once the current window closes)."""
        added = self.add_to_list([(url, f"required by {needed_by[:80]}")], "# Added requirements")
        if added:
            self.declined.add(url)
            self._pending_lookup = True
            log.info("Added requirement %s (needed by %s)", url, needed_by)
        return bool(added)

    def add_to_list(self, items: list, header: str) -> int:
        """Add mods (url, comment) to the end of the list under ``header``; ones already in
        the list are left out. Returns how many were added."""
        listed = self._listed_mods()
        new = []
        for url, comment in items:
            entries, _ = parse_list(url, self.settings.game)
            if entries and (entries[0].game, entries[0].mod_id) not in listed:
                listed.add((entries[0].game, entries[0].mod_id))
                new.append((url, comment))
        if not new:
            return 0
        body = self.list_text.get("1.0", "end-1c").rstrip("\n")
        if header not in body:
            body += f"\n\n{header}"
        for url, comment in new:
            body += f"\n{url}    # {comment}" if comment else f"\n{url}"
        self.list_text.delete("1.0", "end")
        self.list_text.insert("1.0", body + "\n")
        self.list_text.see("end")
        if self.list_path and getattr(self, "_list_was_saved", False):
            try:
                self.list_path.write_text(self.list_text.get("1.0", "end-1c"), encoding="utf-8")
            except OSError:
                pass
        names = ", ".join(u.rstrip("/").rsplit("/", 1)[-1] for u, _ in new[:3])
        self.status_var.set(f"Added {len(new)} mod(s) to the list ({names}{'...' if len(new) > 3 else ''}) "
                            "- they're looked up next.")
        return len(new)

    def lookup_if_added(self) -> bool:
        """Look the list up again if requirements were added (cheap: the rest is saved)."""
        if getattr(self, "_pending_lookup", False):
            self._pending_lookup = False

            def go():
                if self.busy:  # downloads or another lookup: wait for them
                    self.root.after(3000, go)
                elif not self.lookup() and getattr(self, "_run_stage", ""):
                    # (a Run never waits on a lookup that didn't start: it ends and says why)
                    self._run_end(self._run_problem or "Your list couldn't be looked up again.")
            self.root.after(50, go)
            return True
        return False

    def _requirements_done(self, missing, checked, report=None) -> None:
        ticked = 0
        if report is not None:
            self.compat = report
            ticked = self.auto_tick_patches(report)
            self._fill_tree()
            if ticked:
                log.info("Ticked %d patch files for mods in the list", ticked)
        waiting = sum(1 for p in self.plans if p.needs_choice and not p.error)
        self.status_var.set(f"{len(self.plans)} mods looked up"
                            + (f", {waiting} have options to choose" if waiting else "")
                            + ("" if checked else " (couldn't check requirements)")
                            + (f" \u00b7 ticked {ticked} patch file(s) for mods in your list (\u2605)" if ticked else "")
                            + (f" \u00b7 {self.setup_summary()}" if self.setup_summary() else ""))
        new = [m for m in missing if m.link not in self.declined]
        target = self._target_game()
        setup = target.setup
        # My setup: mods your mods require are added by themselves (optional ones never are).
        from ..engine import requirements_to_add
        auto, new = requirements_to_add(new, bool(setup is not None and setup.add_required), setup)
        added = 0
        for m in auto:
            added += bool(self.add_requirement_to_list(m.link, ", ".join(m.needed_by)))
        if added and running_now(self):
            self._run_notes.append(("required mods added to your list", [m.requirement.name for m in auto]))
        if added:
            log.info("Added %d required mod(s) to the list: %s", added,
                     ", ".join(m.requirement.name for m in auto))
            self.status_var.set(f"Added {added} mod(s) your mods require "
                                f"({', '.join(m.requirement.name for m in auto[:3])}"
                                f"{'...' if len(auto) > 3 else ''}) - looking them up.")
        running = bool(getattr(self, "_run_stage", ""))
        if new and not running:        # optional ones, other sites, DLC: shown (not during a Run)
            dlg = RequirementsDialog(self.root, new)
            dlg.wait_window()
            self.declined.update(m.link for m in new)  # don't ask about these again
            for m in dlg.chosen:
                self.add_requirement_to_list(m.link, ", ".join(m.needed_by))
        elif new:
            self._run_notes.append(("not added (optional, one of several, not for your setup, another site, or DLC)",
                                    [f"{m.requirement.name} - for {', '.join(m.needed_by)[:60]}" for m in new]))
            self.declined.update(m.link for m in new)
        if self.lookup_if_added():
            return
        if running:
            self._run_next()
            return
        if waiting:
            self.root.after(50, self.walk_choices)


