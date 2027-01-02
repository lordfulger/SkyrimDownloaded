"""Missed connections: the window that shows what goes together in what you have and isn't
there, and adds it. And "Install again": one mod, from its download, over itself."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .. import connections


def _mods(n: int) -> str:
    return f"{n:,} mod{'' if n == 1 else 's'}"


class ConnectMixin:
    def scan_connections(self) -> None:
        if self.busy_with_list("looking for missed connections"):
            return
        if self.manager_var.get() != "mo2":
            self._tell("Missed connections", "This looks through a Mod Organizer 2 setup: pick it in step 2 first.")
            return
        if not self.plans:
            self._tell("Missed connections", "Look up the mods in your list first.")
            return
        try:
            target = self._target()
            instance, mods_dir, downloads = target.instance_dir, target.mods_dir(), target.downloads_dir()
        except ManagerError as err:
            self._tell("Missed connections", str(err), error=True)
            return
        if not instance or not mods_dir:
            self._tell("Missed connections", "Pick your MO2 folder in step 2 first.")
            return
        game, client, plans, jobs = self._target_game(), self.client, list(self.plans), jobs_for(self.plans)
        declined = set(self.__dict__.get("patch_declined", set()))
        skip = lambda plan, fid: self._patch_key(plan, fid) in declined     # noqa: E731
        cancel = self.new_operation()
        said = [0.0]

        def say(text, always=True):
            if always or time.monotonic() - said[0] > 0.3:
                said[0] = time.monotonic()
                self.events.put(("status", text))

        def work():
            say("Looking at what your mods' Nexus pages have for each other\u2026")
            checked = True
            patches, needs = [], []
            if game.setup is None or game.setup.tick_patches:
                patches = connections.patch_files(compat.check(plans, client), skip=skip, texture=game.texture)
            taken = {(id(plan), fid) for plan, fid, _ in patches}
            patches += [row for row in connections.version_files(plans, game, skip=skip)
                        if (id(row[0]), row[1]) not in taken]
            if client is not None and not cancel.is_set():
                needs, checked = missing_requirements(client, plans)
                needs = [n for n in needs if not compat.optional_note(n.requirement.notes)]
            if cancel.is_set():
                return
            known = mo2addon.known_mods(
                jobs, nexuscache.shared(), downloads=downloads, cancel=cancel,
                on_progress=lambda d, t: say(f"Reading what is in your list's files: {d:,} of {t:,}", False))
            report = connections.scan(
                instance, mods_dir, downloads, jobs, known=known, setup=game.setup, game=game.version,
                patches=patches, requirements=needs, cache=nexuscache.shared(), cancel=cancel,
                find=target.existing,
                on_progress=lambda d, t: say(f"Looking in the installers of your mods: {d:,} of {t:,}", False))
            self.events.put(("connections", (report, checked)))
        self._background(work)

    def _connections_done(self, report, checked: bool = True) -> None:
        self.status_var.set(ConnectDialog.verdict(report) + ".")
        window = getattr(self, "_connect_window", None)
        if window is not None and window.winfo_exists():
            window.show(report, checked)
        else:
            self._connect_window = ConnectDialog(self.root, self, report, checked)

    def add_missed(self, rows) -> None:
        """Get what these rows say is missing."""
        window = self._connect_window
        if not rows or self.busy_with_list("adding these"):
            return
        needs = [r for r in rows if r.kind == "needs"]
        patches = [r for r in rows if r.kind == "patch"]
        again = {r.file_id for r in rows if r.kind == "option"}
        here = {r.file_id for r in rows if r.kind == "install" and r.fix == connections.INSTALL}
        steps = [text for n, text in (
            (len(needs), f"add {_mods(len(needs))} to your list"),
            (len(patches), f"tick {len(patches):,} patch file{'' if len(patches) == 1 else 's'}"),
            (len(again), f"install {_mods(len(again))} again from the download, over itself"),
            (len(here), f"install {len(here):,} downloaded file{'' if len(here) == 1 else 's'}")) if n]
        if steps and not messagebox.askokcancel(
                "Missed connections", f"This will {', '.join(steps)}." + (
                    "\n\nA mod that is installed again keeps its name, its place and whether it is on. Its files are "
                    "replaced, so changes you made inside its folder are lost." if again else ""), parent=window):
            return
        ticked = 0
        now = {p.entry.key: p for p in self.plans}      # a lookup since the scan made new ones
        for r in patches:
            plan = now.get(r.plan.entry.key)
            if plan is not None and r.file_id not in plan.selected and plan.option(r.file_id) is not None:
                compat.tick_patch(plan, r.file_id)
                plan.chosen_by_user = True              # you asked for it: the next lookup keeps it
                self.__dict__.setdefault("patch_declined", set()).discard(self._patch_key(plan, r.file_id))
                ticked += 1
        if ticked:
            self._fill_tree()
            self.save_session()
        added = self.add_to_list(
            [(r.url or f"https://www.nexusmods.com/{self.settings.game}/mods/{r.mod_id}", f"required by {r.mod[:80]}")
             for r in needs], "# Added requirements") if needs else 0
        said = []
        if again or here:
            if self._install_some(again, here):
                said.append("MO2 installs " + " and ".join(
                    text for n, text in ((len(again), f"{_mods(len(again))} again"),
                                         (len(here), f"{len(here):,} downloaded")) if n) + ": keep it open.")
        if added:
            self._pending_lookup = True
            self.lookup_if_added()
            said.append(f"{_mods(added)} added to your list, being looked up now.")
        if ticked or added or any(r.fix == connections.DOWNLOAD and r.kind == "install" for r in rows):
            said.append("Press Start downloads to get what isn't downloaded yet.")
        if window is not None and window.winfo_exists():
            window.say(" ".join(said))

    # -- installing again --------------------------------------------------------

    def redo_mod(self, plan) -> None:
        """Install this mod again, from its download, over itself."""
        if self.busy_with_list("installing a mod again"):
            return
        ids = {o.file_id for o in plan.selected_options()}
        try:
            target = self._target()
        except ManagerError as err:
            self._tell("Install again", str(err), error=True)
            return
        here = {o.file_id for o in plan.selected_options() if target.existing(o)}
        if not here:
            self._tell("Install again", f"{plan.title} isn't in MO2's downloads folder any more (or no file of it is "
                       "ticked). Download it first: Start downloads.")
            return
        some = "" if here == ids else f"\n\n{len(ids - here)} of its files aren't downloaded and are left as they are."
        chosen = ("its installer options are chosen again, with the mods in your list as it is now"
                  if self._installer_options(target) is not None else "its options window comes up again")
        if not messagebox.askokcancel(
                "Install again", f"MO2 installs {plan.title} again from its download, over itself: {chosen}.\n\nIt "
                "keeps its name, its place and whether it is on. Its files are replaced, so changes you made inside "
                f"its folder are lost.{some}", parent=self._parent()):
            return
        if self._install_some(here):
            self.status_var.set(f"MO2 is installing {plan.title} again - keep it open.")

    def _redo_now(self) -> dict:
        """{file id: when it was asked} of the ones MO2 still has to install again."""
        self.redo = mo2addon.still_to_redo(self.__dict__.get("redo") or {})
        return dict(self.redo)

    def _install_some(self, again, others=()) -> bool:
        """Have MO2 install these files (ids) of the list: ``again`` over themselves."""
        try:
            target = self._target()
            if not self._mo2_addon_ready(target):
                return False
            downloads = target.downloads_dir()
        except (OSError, ManagerError) as err:
            self._tell("Mod Organizer 2", str(err), error=True)
            return False
        jobs = jobs_for(self.plans)
        if self._login_needed(jobs):
            return False
        redo = self._redo_now()
        redo.update({fid: time.time() for fid in again})
        self.redo = redo
        # Is MO2 in the middle of the list? Then that goes on, with these in it.
        plan = mo2addon.plan_head(downloads)
        status = mo2addon.read_status(plan) if plan else None
        going = status is not None and status.get("state") not in ("done", "off", "stopped")
        only = None if going else set(redo) | set(others)
        self.keep_point("Before installing again" if again else "Before installing")
        runner = Runner(self.client, target, mode="handoff", install=True, organize=self.separators_var.get(),
                        options=self._installer_options(target), redo=redo)

        def work():
            try:
                runner.install_only(jobs, only=only)
            except (OSError, ManagerError) as err:
                self.events.put(("status", f"Couldn't tell MO2 what to install: {err}"))
        self.new_operation()
        self._background(work)
        return True


class ConnectDialog(tk.Toplevel):
    def __init__(self, master, app, report, checked: bool = True):
        super().__init__(master)
        self.app = app
        self.title("Missed connections")
        remember_size(self, "connect", "1040x640")
        self.head = ttk.Label(self, style="Title.TLabel")
        self.head.pack(anchor="w", padx=12, pady=(12, 0))
        self.note = ttk.Label(self, style="Muted.TLabel", wraplength=980, justify="left")
        self.note.pack(anchor="w", padx=12)
        btns = ttk.Frame(self)
        btns.pack(side="bottom", fill="x", padx=12, pady=(0, 12))
        self.said = ttk.Label(self, wraplength=980, justify="left")
        self.said.pack(side="bottom", anchor="w", padx=12, pady=(0, 6))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=12, pady=8)
        self.tree = ttk.Treeview(body, columns=("mod", "why", "fix"), selectmode="extended")
        for column, title, width in (("#0", "What you could have", 300), ("mod", "Of or for the mod", 230),
                                     ("why", "Why", 290), ("fix", "Fix", 170)):
            self.tree.heading(column, text=title, anchor="w")
            self.tree.column(column, width=width, stretch=column == "why")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        AutoScroll(self.tree)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._selected())
        self.tree.bind("<Double-1>", self._double)
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Scan again", command=app.scan_connections).pack(side="right", padx=6)
        self.all_btn = ttk.Button(btns, style="Accent.TButton", command=lambda: app.add_missed(self.report.missed))
        self.all_btn.pack(side="left")
        self.add_btn = ttk.Button(btns, text="Add selected", command=lambda: app.add_missed(self.selected()))
        self.add_btn.pack(side="left", padx=6)
        self.page_btn = ttk.Button(btns, text="Open mod page", command=self.open_page)
        self.page_btn.pack(side="left")
        self.show(report, checked)
        if getattr(master, "_theme", None):
            master._theme.paint(self)

    @staticmethod
    def verdict(report) -> str:
        found = len(report.missed) - report.count("install")
        waiting = report.count("install")
        bits = [f"{found:,} missed connection{'' if found == 1 else 's'}"] if found else []
        bits += [f"{waiting:,} picked file{'' if waiting == 1 else 's'} not installed yet"] if waiting else []
        text = ", ".join(bits) or "Nothing missed: everything that goes together is there"
        return f"Stopped early. So far: {text[0].lower() + text[1:]}" if report.stopped else text

    def show(self, report, checked: bool = True) -> None:
        self.report = report
        self.head.configure(text=self.verdict(report) + ".")
        note = f"{_mods(report.mods)} of your list are installed in MO2; looked in {report.read:,} of their downloads."
        if report.unread:
            note += f" {report.unread:,} aren't in the downloads folder any more or can't be read, so their installers weren't looked at."
        if not checked:
            note += " Nexus couldn't be asked what the mods require."
        if report.count("install") > 20:
            note += "\nMost useful once everything is installed: scan again then."
        self.note.configure(text=note)
        self.rows: dict = {}
        self.tree.delete(*self.tree.get_children())
        for kind, (title, about) in connections.KINDS.items():
            mine = [r for r in report.missed if r.kind == kind]
            if not mine:
                continue
            group = self.tree.insert("", "end", text=f"{title} ({len(mine):,})", values=("", about, ""),
                                     open=kind != "install" or len(mine) <= 50)
            for r in mine:
                self.rows[self.tree.insert(group, "end", text=r.what, values=(r.mod, r.why, r.fix))] = r
        n = len(report.missed)
        self.all_btn.configure(text=f"Add all {n:,}" if n else "Add all", state="normal" if n else "disabled")
        self.say("")
        self._selected()

    def say(self, text: str) -> None:
        self.said.configure(text=text)

    def selected(self) -> list:
        """The selected rows; a heading stands for all of its rows."""
        out = []
        for row in self.tree.selection():
            out += [self.rows[r] for r in ((row,) if row in self.rows else self.tree.get_children(row))]
        return list({id(r): r for r in out}.values())

    def _selected(self) -> None:
        picked = self.selected()
        one = picked[0] if len(picked) == 1 else None
        if one:
            self.say(f"{one.what} ({one.mod}): {one.why}.")
        self.add_btn.configure(state="normal" if picked else "disabled")
        self.page_btn.configure(state="normal" if one and (one.url or one.mod_id) else "disabled")

    def _double(self, event) -> None:
        row = self.rows.get(self.tree.identify_row(event.y))
        if row is not None:
            self.app.add_missed([row])

    def open_page(self) -> None:
        picked = self.selected()
        if picked:
            r = picked[0]
            webbrowser.open(r.url or f"https://www.nexusmods.com/{self.app.settings.game}/mods/{r.mod_id}?tab=files")
