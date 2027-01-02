"""Step 4: the files list, the Nexus info panel, choosing options."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .dialogs import ChoiceDialog, CompatDialog, UpdatesDialog


class PlanMixin:
    def _matches(self, plan: ModPlan, query: str) -> bool:
        show = self.show_var.get() if hasattr(self, "show_var") else SHOW_FILTERS[0]
        if show != SHOW_FILTERS[0]:
            keep = {
                "Still to choose": plan.needs_choice and not plan.error,
                "Check these": bool(plan.check) and not plan.error,
                "Problems (errors, warnings)": bool(plan.error) or id(plan) in getattr(self, "_warned", ()),
                "New files on Nexus": plan.newer_files,
                "Left out": not plan.error and (plan.skipped or not plan.selected),
                "Patches ticked by the app": "patches for mods in your list" in plan.reason
                                             or "suggested patch" in plan.reason,
            }.get(show, True)
            if not keep:
                return False
        if not query:
            return True
        text = " ".join([plan.title, plan.mod.author if plan.mod else "", plan.entry.note,
                         str(plan.entry.mod_id)] + [o.name for o in plan.options]).lower()
        return all(word in text for word in query.lower().split())

    def plan_status(self, plan: ModPlan) -> str:
        """The Status column for a mod: a problem, what's waiting for you, or why it was picked.
        A pick the app wasn't sure of starts with "?" and says what to check."""
        if plan.error:
            return plan.error
        if plan.skipped:
            return "skipped in the list"
        if plan.needs_choice:
            return "Choose files: " + plan.reason
        if plan.check:
            return f"? {plan.check} \u00b7 {plan.reason}"
        return plan.reason

    def setup_summary(self) -> str:
        """"12 decided by your setup, 3 to check" (nothing in Manual)."""
        if self.settings.method == "manual":
            return ""
        decided = [p for p in self.plans if p.picked_by == "setup" and not p.needs_choice and not p.error]
        return f"{len(decided)} decided by your setup, {sum(1 for p in decided if p.check)} to check"

    def looks_right(self, plan: ModPlan) -> None:
        """You looked at a pick the app wasn't sure of and it's fine: it's yours now."""
        reason = plan.reason
        plan.chosen_by_user = True       # by hand from here on; clears what was to check
        plan.needs_choice = False
        plan.reason = reason + " - you said it looks right"
        self._refresh_row(plan)
        self.save_session()

    def _refresh_row(self, plan: ModPlan) -> None:
        if hasattr(self, "show_var") and self.show_var.get() == "Check these":
            self._fill_tree()            # it leaves the Check these list
            return
        for row, p in self._row_plan.items():
            if p is plan:
                self.tree.item(row, tags=())
                self.tree.set(row, "status", self.plan_status(plan))
        self._update_plan_summary()

    def choices_to_walk(self, show_all: bool | None = None) -> tuple[list, int]:
        """(the mods Choose options steps through, where it starts).

        Only the mods that need you - or, with ``show_all`` (and always in Manual), every mod
        with more than one file. Mods skipped for now come last."""
        if show_all is None:
            show_all = self.settings.method == "manual"
        pool = [p for p in self.plans if not p.error and not p.skipped and
                (p.needs_choice or (show_all and len(visible_options(p.options)) > 1))]
        later = [p for p in pool if p.reason.startswith("skipped for now")]
        put_off = {id(p) for p in later}        # (comparing whole mods takes seconds with hundreds of them)
        plans = [p for p in pool if id(p) not in put_off] + later
        waiting = [i for i, p in enumerate(plans) if p.needs_choice]
        start = waiting[0] if waiting else 0
        key = getattr(self, "choose_start", "")  # "Start from" in Choose options
        marked = [i for i, p in enumerate(plans) if p.entry.key == key]
        if marked:
            start = marked[0]
        return plans, start

    # -- Ctrl+F ------------------------------------------------------------------

    def find(self, event=None):
        """Ctrl+F: in the mod list (section 3) it opens that list's Find box; anywhere else,
        the Search box above the mods (section 4). Text you selected in the list is searched for."""
        try:
            if event is not None and event.widget.winfo_toplevel() is not self.root:
                return None  # a pop-up window handles its own Ctrl+F
        except (AttributeError, tk.TclError):
            pass
        focus = self.root.focus_get()
        in_list = focus in (self.list_text, self.list_find_entry)
        picked = ""
        try:
            if focus is self.list_text and self.list_text.tag_ranges("sel"):
                picked = self.list_text.get("sel.first", "sel.last").strip()
        except tk.TclError:
            pass
        var, entry = ((self.list_find_var, self.list_find_entry) if in_list
                      else (self.filter_var, self.search_entry))
        if picked and "\n" not in picked:
            var.set(picked)
        entry.focus_set()
        entry.select_range(0, "end")
        entry.icursor("end")
        return "break"

    # -- Find in the mod list (section 3) -------------------------------------------

    def _highlight_list(self) -> int:
        """Mark every match in the mod list. Returns how many."""
        text = self.list_text
        text.tag_remove("found", "1.0", "end")
        text.tag_remove("found_now", "1.0", "end")
        query = self.list_find_var.get().strip()
        if not query:
            self.list_find_note.set("")
            return 0
        count, start = 0, "1.0"
        length = tk.IntVar()
        while True:
            at = text.search(query, start, "end", nocase=True, count=length)
            if not at or not length.get():
                break
            end = f"{at}+{length.get()}c"
            text.tag_add("found", at, end)
            count += 1
            start = end
        text.tag_raise("found_now")
        self.list_find_note.set(f"{count} found" if count else "not found")
        return count

    def list_find_changed(self) -> None:
        if self._highlight_list():
            self.list_find_next(first=True)

    def list_find_next(self, event=None, back: bool = False, first: bool = False):
        """The next match in the mod list (back: the one before)."""
        text = self.list_text
        ranges = text.tag_ranges("found")
        if not ranges and self.list_find_var.get().strip():
            self._highlight_list()
            ranges = text.tag_ranges("found")
        if not ranges:
            return "break"
        starts = [str(ranges[i]) for i in range(0, len(ranges), 2)]
        ends = [str(ranges[i]) for i in range(1, len(ranges), 2)]
        now = text.tag_ranges("found_now")
        if first or not now or str(now[0]) not in starts:
            i = len(starts) - 1 if back else 0
        else:
            i = (starts.index(str(now[0])) + (-1 if back else 1)) % len(starts)
        text.tag_remove("found_now", "1.0", "end")
        text.tag_add("found_now", starts[i], ends[i])
        text.mark_set("insert", starts[i])
        text.see(starts[i])
        self.list_find_note.set(f"{i + 1} of {len(starts)}")
        return "break"

    def find_first_mod(self, event=None):
        """Enter in the Search box: select the first mod shown."""
        rows = list(self._row_plan)
        if rows:
            self.tree.selection_set(rows[0])
            self.tree.focus(rows[0])
            self.tree.see(rows[0])
        return "break"

    def _filter_changed(self) -> None:
        if getattr(self, "_filter_job", None):
            self.root.after_cancel(self._filter_job)
        self._filter_job = self.root.after(250, self._fill_tree)  # wait for a pause in typing

    def _insert_row(self, parent: str, text: str, values: tuple, tags: tuple = (), open: bool = False) -> str:
        """tree.insert, without the work ttk does on each value (half the time with thousands of mods)."""
        return str(self.tree.tk.call(str(self.tree), "insert", parent, "end", "-text", text, "-values", values,
                                     "-tags", tags, "-open", bool(open)))

    def bulk(self, action: str) -> None:
        """Apply one change to every mod shown (all of them, or the ones matching the search)."""
        if self.busy_with_list("changing every mod"):
            return
        if action in ("expand", "collapse"):
            for row in self._row_plan:
                self.tree.item(row, open=action == "expand")
            return
        query = self.filter_var.get().strip()
        targets = [p for p in self.plans if not p.error and not p.skipped and self._matches(p, query)]
        before_all = [(p, list(p.selected), p.needs_choice, p.reason, (p.picked_by, p.check)) for p in targets]
        suggestions = self.compat.suggestions() if self.compat else {}
        if action == "patches" and not suggestions:
            messagebox.showinfo("Bulk actions", "No suggested patches yet - press Check compatibility first.",
                                parent=self._parent())
            return
        want = self._target_game().texture
        picks: dict = {}
        if action == "patches":
            for p, fid in compat.patches_to_tick(self.compat, texture=want):
                picks.setdefault(id(p), []).append(fid)
        if action == "texture" and not want:
            messagebox.showinfo("Bulk actions", "Pick a texture size first (Textures:, next to Your Skyrim).",
                                parent=self._parent())
            return
        changed = 0
        for plan in targets:
            before = list(plan.selected)
            if action == "patches":  # one per mod it's for, one texture size
                for fid in picks.get(id(plan), []):
                    compat.tick_patch(plan, fid)
            elif action == "no-optional":
                plan.selected = [f for f in plan.selected if (o := plan.option(f)) is None or o.category != 3]
            elif action == "version":
                plan.selected = [f for f in plan.selected if (o := plan.option(f)) is None or not o.fit.hidden]
            elif action == "texture":
                plan.selected = prefer_variants(plan.options, prefer_texture(plan.options, plan.selected, want))
            elif action == "main-only":
                mains = [f for f in plan.selected if (o := plan.option(f)) is not None and o.category == 1]
                plan.selected = mains or plan.selected  # never leave a mod with nothing
            if plan.selected != before:
                changed += 1
                plan.needs_choice = False
                plan.reason = "your choice" if plan.selected else "nothing ticked - mod left out"
                plan.chosen_by_user = True
        if changed:
            self._undo = [t for t in before_all if t[0].selected != t[1]]  # Bulk actions > Undo / Ctrl+Z
        self._fill_tree()
        where = f" (mods matching \u201c{query}\u201d)" if query else ""
        self.status_var.set(f"Changed {changed} mod(s){where}." + (" Ctrl+Z (in the list) undoes it." if changed else ""))

    def undo_bulk(self, event=None):
        """Put back what the last bulk action changed."""
        undo = getattr(self, "_undo", None)
        if not undo or self.busy:
            self.status_var.set("Nothing to undo." if not undo else "Wait for the current job to finish first.")
            return "break"
        for plan, selected, needs_choice, reason, (picked_by, check) in undo:
            plan.selected, plan.needs_choice, plan.reason = selected, needs_choice, reason
            plan.picked_by, plan.check = picked_by, check
        self._undo = None
        self._fill_tree()
        self.status_var.set(f"Undid the last bulk action ({len(undo)} mods back as they were).")
        return "break"

    def _fill_tree(self) -> None:
        self.save_session()
        if getattr(self, "_filter_job", None):      # typing in Search was about to do this
            self.root.after_cancel(self._filter_job)
        self._filter_job = None
        # Keep your place: which mods were open, which row was picked, how far down you were.
        was_open = {p.entry.key for r, p in self._row_plan.items() if self.tree.exists(r) and self.tree.item(r, "open")}
        picked = [self._row_plan.get(r) or (self._row_option.get(r) or (None,))[0] for r in self.tree.selection()]
        picked_key = picked[0].entry.key if picked and picked[0] is not None else None
        rebuilt = bool(self._row_plan)
        top = self.tree.yview()[0] if rebuilt else 0.0
        self.tree.delete(*self.tree.get_children())
        self._row_option.clear()
        self._row_plan.clear()
        self._job_rows.clear()
        query = self.filter_var.get().strip() if hasattr(self, "filter_var") else ""
        filtered = bool(query) or (hasattr(self, "show_var") and self.show_var.get() != SHOW_FILTERS[0])
        mods_shown = 0
        section = None
        # Worked out once, not once per mod (that was slow with hundreds of mods).
        all_warns = self.compat.warnings() if self.compat else {}
        self._warned = set(all_warns)
        all_suggested = self.compat.suggestions() if self.compat else {}
        for plan in self.plans:
            if not self._matches(plan, query):
                continue
            mods_shown += 1
            if plan.entry.section and plan.entry.section != section:
                section = plan.entry.section  # the list's "## ..." heading = an MO2 separator
                self.tree.insert("", "end", text=f"\u2500\u2500 {section} \u2500\u2500", tags=("section",))
            tags = ("error",) if plan.error else ("choose",) if plan.needs_choice else \
                ("off",) if plan.skipped else ()
            status = self.plan_status(plan)
            if plan.newer_files and not plan.error:
                status = "\u2b06 new files on Nexus \u00b7 " + status
            warns = all_warns.get(id(plan))
            if warns and not plan.error:
                status = "\u26a0 " + "; ".join(warns[:2]) + " \u00b7 " + status
            suggested = all_suggested.get(id(plan), {})
            author = f"  by {plan.mod.author}" if plan.mod and plan.mod.author else ""
            row = self._insert_row("", f"{plan.title}{author}",
                                   ("", "", plan.mod.version if plan.mod else "", "", status), tags,
                                   open=query or plan.needs_choice or plan.entry.key in was_open)
            self._row_plan[row] = plan
            shown = set()
            for opt in visible_options(plan.options, self.old_var.get(), self.other_var.get()):
                on = opt.file_id in plan.selected
                child = self._insert_row(row, opt.name, (ON if on else OFF, opt.category_label, opt.version,
                                                         opt.size_text, file_status(opt, suggested.get(opt.file_id))),
                                         () if on else ("off",))
                self._row_option[child] = (plan, opt.file_id)
                shown.add(opt.file_id)
            # Selected files that are hidden (e.g. an old version linked in the list).
            for fid in plan.selected:
                opt = plan.option(fid)
                if opt and fid not in shown:
                    child = self._insert_row(row, opt.name, (ON, opt.category_label, opt.version, opt.size_text, ""))
                    self._row_option[child] = (plan, fid)
        self._update_plan_summary()
        if hasattr(self, "filter_note"):
            self.filter_note.set(f"showing {mods_shown} of {len(self.plans)} mods" if filtered else "")
        if rebuilt:
            for row, plan in self._row_plan.items():
                if plan.entry.key == picked_key:
                    self._reselected = row      # (see _show_details)
                    self.tree.selection_set(row)
                    self.tree.focus(row)        # the keyboard and Open mod page go by this one
                    break
            self.tree.update_idletasks()
            self.tree.yview_moveto(top)
        if getattr(self, "jobs", None):
            self._map_job_rows()  # download progress keeps showing in the new rows

    def _update_plan_summary(self) -> None:
        jobs = jobs_for(self.plans)
        size = sum(j.option.approx_bytes or 0 for j in jobs)
        self.plan_var.set(f"{len(jobs)} files, about {human_size(size)}")

    def _tree_click(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_column(event.x) == "#1":
            self._toggle(row)

    def _tree_double(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if row in self._row_option:
            if self.tree.identify_column(event.x) != "#1":  # single click there already toggled
                self._toggle(row)
        elif row:
            self.open_page()

    def _toggle(self, row: str) -> None:
        if self.busy or row not in self._row_option:
            return
        plan, fid = self._row_option[row]
        suggested = self.compat.suggestions().get(id(plan), {}) if self.compat else {}
        declined = self.__dict__.setdefault("patch_declined", set())
        if fid in plan.selected:
            plan.selected.remove(fid)
            if fid in suggested:
                declined.add(self._patch_key(plan, fid))  # don't tick it again by itself
        else:
            plan.selected.append(fid)
            declined.discard(self._patch_key(plan, fid))
        on = fid in plan.selected
        self.tree.set(row, "get", ON if on else OFF)
        self.tree.item(row, tags=() if on else ("off",))
        self._mark_chosen(plan)
        self._update_plan_summary()
        self.save_session()

    def _mark_chosen(self, plan: ModPlan) -> None:
        plan.needs_choice = False
        plan.reason = "your choice" if plan.selected else "nothing ticked - mod left out"
        plan.chosen_by_user = True
        for row, p in self._row_plan.items():
            if p is plan:
                self.tree.item(row, tags=())
                self.tree.set(row, "status", plan.reason)

    def _show_details(self, _event=None) -> None:
        """Show the Nexus page info for the mod (or file) clicked in the list."""
        row = self.tree.focus()
        if _event is not None and row == getattr(self, "_reselected", None):
            # Selected again after the list was filled again: it's on show, so keep your place in it.
            self._reselected = None
            if getattr(self, "_info_shown", None) is self._row_plan.get(row):
                return
        if row in self._row_option:
            plan, fid = self._row_option[row]
            self._render_info(plan, plan.option(fid))
        elif row in self._row_plan:
            self._render_info(self._row_plan[row], None)

    def _render_info(self, plan: ModPlan, opt) -> None:
        self._info_shown = plan
        self._info_plan = plan if opt is None else None  # a picture arriving late only goes to its own mod
        t = self.info
        c = self.theme.colors
        t.configure(state="normal")
        t.delete("1.0", "end")
        for tag in list(self._links):
            t.tag_delete(tag)
        self._links.clear()
        t.tag_configure("title", font=("TkDefaultFont", 13, "bold"), spacing3=2)
        t.tag_configure("h", font=("TkDefaultFont", 10, "bold"), spacing1=8, spacing3=2)
        t.tag_configure("meta", foreground=c["muted"])
        t.tag_configure("warn", foreground=c["error"])
        t.tag_configure("good", foreground=c["done"])
        t.tag_configure("link", foreground=c["accent"], underline=True)

        def put(text: str, *tags: str) -> None:
            t.insert("end", text, tags)

        def link(text: str, url: str) -> None:
            tag = f"link{len(self._links)}"
            self._links[tag] = url
            t.insert("end", text, ("link", tag))
            t.tag_bind(tag, "<Button-1>", lambda e, u=url: webbrowser.open(u))
            t.tag_bind(tag, "<Enter>", lambda e: t.configure(cursor="hand2"))
            t.tag_bind(tag, "<Leave>", lambda e: t.configure(cursor="arrow"))

        mod = plan.mod
        raw = mod.raw if mod else {}
        if mod and mod.picture_url and not opt:
            t.mark_set("picture", "end-1c")
            t.mark_gravity("picture", "left")
            put("\n")
            self._load_picture(plan, mod.picture_url)
        if opt:
            put(opt.name + "\n", "title")
            bits = [opt.category_label + " file"]
            if opt.version:
                bits.append(f"v{opt.version}")
            bits.append(opt.size_text)
            if opt.uploaded:
                bits.append("uploaded " + time.strftime("%d %b %Y", time.localtime(opt.uploaded)))
            put(" \u00b7 ".join(bits) + "\n", "meta")
            if opt.fit.note and opt.fit.status != "unknown":
                put(("\u2713 " if not opt.fit.hidden else "\u26a0 ") + opt.fit.note + "\n",
                    "warn" if opt.fit.hidden else "good")
            why = (self.compat.suggestions().get(id(plan), {}).get(opt.file_id) if self.compat else None)
            if why:
                put(f"\u2605 Suggested patch: {why}\n", "good")
            put("\n" + (opt.description or "No description for this file.") + "\n")
            put("\nPart of\n", "h")
        put((mod.name if mod else plan.title) + "\n", "h" if opt else "title")
        if mod:
            meta = []
            if mod.author:
                meta.append(f"by {mod.author}")
            if mod.version:
                meta.append(f"version {mod.version}")
            if raw.get("updated_timestamp"):
                meta.append("updated " + time.strftime("%d %b %Y", time.localtime(int(raw["updated_timestamp"]))))
            put(" \u00b7 ".join(meta) + "\n", "meta")
            counts = []
            if raw.get("endorsement_count") is not None:
                counts.append(f"{int(raw['endorsement_count']):,} endorsements")
            if raw.get("mod_downloads") is not None:
                counts.append(f"{int(raw['mod_downloads']):,} downloads")
            if counts:
                put(" \u00b7 ".join(counts) + "\n", "meta")
        link("Open on Nexus \u2197", plan.entry.page_url)
        put("   ")
        link("Files tab \u2197", plan.entry.page_url + "?tab=files")
        put("\n")
        if plan.error:
            put(f"\n\u26a0 {plan.error}\n", "warn")
        if plan.entry.note:
            put(f"\nYour note: {plan.entry.note}\n", "meta")
        if self.compat:
            notes = self.compat.notes_for(plan)
            if notes:
                put("\nLinks with your other mods\n", "h")
                for n in notes[:12]:
                    put(f"\u2022 {n}\n")
        rows = self.requirement_rows(plan) if mod else []
        if rows:
            put("\nRequires (from Nexus)\n", "h")
            for r in rows:
                put("\u2022 ")
                if r["url"]:
                    link(r["name"], r["url"])
                else:
                    put(r["name"])
                mark, tag = {"listed": ("in your list", "good"), "missing": ("not in your list", "warn"),
                             "dlc": ("DLC / Creation - make sure you have it", "meta"),
                             "outside": ("not on Nexus - get it yourself", "meta")}[r["status"]]
                if r.get("optional") and r["status"] in ("listed", "missing"):
                    mark, tag = mark + ", optional", "meta"
                put(f"  ({mark})", tag)
                if r["status"] == "missing":
                    put("  ")
                    tag_name = f"add{len(self._links)}"
                    self._links[tag_name] = r["url"]
                    t.insert("end", "Add to list", ("link", tag_name))

                    def add(_e, url=r["url"], p=plan):
                        self.add_requirement_to_list(url, p.title)
                        self._render_info(p, opt)
                        self.lookup_if_added()
                    t.tag_bind(tag_name, "<Button-1>", add)
                    t.tag_bind(tag_name, "<Enter>", lambda e: t.configure(cursor="hand2"))
                    t.tag_bind(tag_name, "<Leave>", lambda e: t.configure(cursor="arrow"))
                put("\n")
        if mod and not opt:
            if mod.summary:
                put("\nSummary\n", "h")
                put(bbcode_to_text(mod.summary) + "\n")
            desc = bbcode_to_text(str(raw.get("description") or ""))
            if desc:
                put("\nDescription\n", "h")
                put(desc + "\n")
        t.configure(state="disabled")
        t.yview_moveto(0)

    def _load_picture(self, plan: ModPlan, url: str) -> None:
        """Fetch the mod's picture in the background and put it at the top of the panel."""
        cache = self.__dict__.setdefault("_pictures", {})
        self._info_plan = plan
        if url in cache:
            self._show_picture(plan, url, cache[url])
            return

        def work():
            self.events.put(("picture", (plan, url, pictures.fetch(url))))
        threading.Thread(target=work, daemon=True).start()

    def _show_picture(self, plan: ModPlan, url: str, data) -> None:
        cache = self.__dict__.setdefault("_pictures", {})
        cache[url] = data
        if getattr(self, "_info_plan", None) is not plan or not data:
            return  # the panel moved on to another mod, or there's no picture
        width = max(120, self.info.winfo_width() - 30)
        photo = pictures.to_photo(data, width)
        if photo is None:
            return
        self._info_photo = photo  # keep a reference, or Tk drops the image
        t = self.info
        try:
            t.configure(state="normal")
            t.image_create("picture", image=photo)
            t.configure(state="disabled")
        except tk.TclError:
            pass

    def _focused_plan(self) -> ModPlan | None:
        row = self.tree.focus()
        if row in self._row_option:
            return self._row_option[row][0]
        return self._row_plan.get(row)

    def open_page(self) -> None:
        plan = self._focused_plan()
        if plan:
            webbrowser.open(plan.entry.page_url + "?tab=files")

    def _set_choose_start(self, plan, quiet: bool = False) -> None:
        """Where Choose options opens: set by Start from, then moved along by Next. None:
        back to the first mod still waiting."""
        self.choose_start = plan.entry.key if plan is not None else ""
        if not quiet and plan is not None:
            self.status_var.set(f"Choose options starts from {plan.title} and continues from where you get to.")
        self.save_session()

    # -- the three methods, and My setup ---------------------------------------------------

    def _show_method(self) -> None:
        method = self.method_var.get()
        self.method_note_var.set(METHOD_NOTES.get(method, ""))
        self.setup_btn.configure(state="disabled" if method == "manual" else "normal")
        if method == "automatic":
            self.run_btn.pack(side="right", padx=(0, 6), after=self.lookup_btn)
        else:
            self.run_btn.pack_forget()

    def _method_changed(self) -> None:
        if self.settings.method == self.method_var.get():
            return
        if self.busy_with_list("changing how mods are picked"):
            self.method_var.set(self.settings.method)
            return
        self.settings.method = self.method_var.get()
        self._show_method()
        before = sum(1 for p in self.plans if p.needs_choice and not p.error)

        def done():
            after = sum(1 for p in self.plans if p.needs_choice and not p.error)
            if self.plans:
                self.status_var.set(f"{dict(METHODS)[self.settings.method]}: {after} mods left to choose "
                                    f"(was {before}).")
        self._version_changed(then=done)      # re-picks what you didn't pick by hand

    def open_setup(self) -> None:
        """The My setup questions; saving applies the answers to the looked-up mods."""
        from dataclasses import replace
        from .. import detect
        from .setup_window import SetupWindow
        if self.busy_with_list("changing your setup"):
            return
        import locale
        try:
            language = locale.getlocale()[0] or ""
        except (ValueError, TypeError):
            language = ""
        screen = (self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        found = detect.detect(self.plans, getattr(self, "_game_dir", None), screen, language)
        target = self._target_game()
        current = replace(self.settings.get_setup(), texture=target.texture)
        win = SetupWindow(self.root, current, found, game=target.describe() if target.active else "",
                          first=not self.settings.setup_done)
        win.wait_window()
        self.settings.setup_done = True
        if win.result is None:
            self._save_settings()
            return
        self.settings.set_setup(win.result)
        self.texture_var.set(win.result.texture or NO_TEXTURE_PREF)
        self._save_settings()
        self.apply_setup_now()

    def apply_setup_now(self) -> None:
        """Decide every looked-up mod again from the answers (hand picks stay)."""
        from ..engine import apply_setup, has_list_rule
        target = self._target_game()
        self._last_target = self._target_key(target)
        if target.setup is None or not self.plans:
            self.status_var.set("My setup saved.")
            return
        kept = [p for p in self.plans if p.picked_by == "kept" and not p.error and not p.skipped
                and p.options and not has_list_rule(p.entry)]
        keep = True
        if kept and self.settings.kept_picks != "keep":
            answer = messagebox.askyesnocancel(
                "My setup", f"Keep the {len(kept)} picks already made, or decide everything again from your "
                "answers?\n\nYes keeps them.\nNo decides them again from your answers.\n\n"
                "Picks you make by hand from now on are always kept.", parent=self._parent())
            keep = answer is not False
            if answer is True:
                self.settings.kept_picks = "keep"       # asked once
                self._save_settings()
            elif answer is False:
                # Or the next lookup would bring the old picks straight back.
                saved = self._plans_file or (self.list_path if self._list_was_saved and self._plans_here else None)
                if saved:
                    from ..config import forget_kept_picks
                    forget_kept_picks(choices_path(saved))
        plans = self.plans

        def decide():
            decided = to_check = 0
            for at in range(0, len(plans), 100):
                self._say_picking(at, len(plans))
                some = apply_setup(plans[at:at + 100], target, keep_kept=keep)
                decided, to_check = decided + some[0], to_check + some[1]
            return decided, to_check

        def done(answer):
            if self.compat is not None:
                self.auto_tick_patches(self.compat)  # re-picking dropped the ticked patches
            self._fill_tree()
            self.save_session()
            if answer:
                self.status_var.set(f"{answer[0]} decided by your setup, {answer[1]} to check")
        self._decide(decide, done)

    def _offer_setup(self) -> None:
        """Once, on the first start with My setup: offer the questions."""
        if self.settings.setup_done:
            return
        self.settings.setup_done = True
        self._save_settings()
        if self.settings.method == "manual":
            return
        if messagebox.askyesno("My setup", "Answer a few questions about your setup so mods can be picked "
                               "for you?\n\n(Your body, texture size, ENB or Community Shaders and so on. "
                               "You can do it later with the My setup button.)", parent=self._parent()):
            self.open_setup()

    def choose_from_here(self, plan) -> None:
        """Choose options again, starting at this mod (and on through the rest)."""
        if self.busy_with_list("choosing options"):
            return
        with_options = [p for p in self.plans if not p.error and not p.skipped and len(visible_options(p.options)) > 1]
        if plan not in with_options:
            with_options = [p for p in self.plans if not p.error and not p.skipped and p.options]
        if plan not in with_options:
            return
        self.walk_choices(plans=with_options, start=with_options.index(plan))

    def _tree_menu(self, event) -> None:
        row = self.tree.identify_row(event.y)
        plan = self._row_plan.get(row) or (self._row_option.get(row) or (None,))[0]
        if plan is None:
            return
        self.tree.selection_set(row)
        self.tree.focus(row)
        menu = tk.Menu(self.tree, tearoff=False)
        menu.add_command(label=f"Choose options from here ({plan.title[:40]})",
                         command=lambda: self._later(self.choose_from_here, plan))
        if plan.check and not plan.error:
            menu.add_command(label="Looks right (keep this pick)", command=lambda: self.looks_right(plan))
        menu.add_command(label="Open mod page", command=lambda: webbrowser.open(plan.entry.page_url))
        if self.manager_var.get() == "mo2" and plan.selected and not plan.error:
            menu.add_command(label="Install again in MO2 (redo this mod)\u2026", command=lambda: self.redo_mod(plan))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def walk_choices(self, plans: list | None = None, review: bool = False, start: int = 0,
                     show_all: bool | None = None) -> None:
        """Step through the mods that need you, one at a time, like a collection install.

        Opens at the first mod still waiting for a choice (where you left off); mods skipped
        for now come last. "Show all mods" in the window walks every mod with options instead.
        Once every mod has been chosen, the mods are checked for links with each other."""
        own_list = plans is None
        if own_list:
            if show_all is None:
                show_all = self.settings.method == "manual"
            plans, start = self.choices_to_walk(show_all)
        if not plans:
            if review:
                return
            if own_list and self.settings.method != "manual" and not show_all:
                self.status_var.set("Nothing needs you: every mod was decided by your setup or by you.")
                if any(len(visible_options(p.options)) > 1 for p in self.plans if not p.error and not p.skipped) \
                        and messagebox.askyesno(
                            "Choose options", "Nothing needs you: every mod was decided by your setup or by you."
                            "\n\nGo through every mod with options anyway?", parent=self._parent()):
                    self.walk_choices(show_all=True)
                return
            messagebox.showinfo("SkyrimDownloaded", "No mods with options to choose.", parent=self._parent())
            return
        report = self.compat
        dlg = ChoiceDialog(self.root, plans, self.old_var.get(), self.other_var.get(),
                           suggestions=report.suggestions() if report else {},
                           warnings=report.warnings() if report else {},
                           title="Review linked mods" if review else "Choose options", start=start,
                           requirement_rows=self.requirement_rows,
                           add_requirement=self.add_requirement_to_list,
                           texture=self._target_game().texture, settings=self.settings,
                           start_from=self._set_choose_start, start_key=getattr(self, "choose_start", ""),
                           show_all=show_all)   # None (a review, "from here"): no Show all tick
        dlg.wait_window()
        self._keep_choices()
        if report:  # suggested patches unticked in the window stay unticked
            declined = self.__dict__.setdefault("patch_declined", set())
            suggested = report.suggestions()
            for plan in plans:
                for fid in suggested.get(id(plan), {}):
                    (declined.discard if fid in plan.selected else declined.add)(self._patch_key(plan, fid))
        if dlg.reopen is not None:      # "Show all mods" was ticked or unticked: same mod, other list
            wanted, at = dlg.reopen
            again, first = self.choices_to_walk(wanted)
            place = {id(p): i for i, p in enumerate(self.plans)}
            here = [i for i, p in enumerate(again) if p is at]
            if here:
                first = here[0]
            elif again:                  # not in the shorter list: the next one that is
                after = [i for i, p in enumerate(again) if place[id(p)] > place.get(id(at), -1)]
                first = after[0] if after else first
            if again:
                self._fill_tree()
                self.walk_choices(plans=again, start=first, show_all=wanted)
                return
        self._fill_tree()
        if self.lookup_if_added():  # requirements were added from the window: look them up
            return
        if review:
            return
        left = [p for p in self.plans if p.needs_choice and not p.error]
        if left:
            self.status_var.set(f"Paused with {len(left)} mod(s) still to choose - "
                                "Choose options\u2026 carries on where you left off.")
        else:
            self.status_var.set("All options chosen. Press Check compatibility to see how your mods "
                                "relate to each other, or Start downloads.")

