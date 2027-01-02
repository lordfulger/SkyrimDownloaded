"""Ready to play?: the window that says what would crash the game or quietly break a mod, and
has the add-on in MO2 put it right."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .. import setupcheck


class ReadyMixin:
    #: How long the add-on gets for a request, in seconds. It looks every 4, but not in the
    #: middle of installing.
    FIX_PATIENCE = 60.0

    def check_setup(self) -> None:
        if self.manager_var.get() != "mo2":
            self._tell("Ready to play?", "This looks through a Mod Organizer 2 setup: pick it in step 2 first.")
            return
        try:
            target = self._target()
            instance, mods_dir, downloads = target.instance_dir, target.mods_dir(), target.downloads_dir()
        except ManagerError as err:
            self._tell("Ready to play?", str(err), error=True)
            return
        if not instance or not mods_dir:
            self._tell("Ready to play?", "Pick your MO2 folder in step 2 first.")
            return
        game = self._target_game().version
        self.status_var.set("Looking through your MO2 setup\u2026")

        def work():
            try:
                known = json.loads((downloads / mo2addon.PLAN_FILE).read_text(encoding="utf-8")).get("known") or []
            except (OSError, ValueError, AttributeError):
                known = []
            try:
                report = setupcheck.check(instance, mods_dir, game, known=known,
                                          on_progress=lambda text: self.events.put(("status", text)))
            except Exception as err:
                log.exception("checking the MO2 setup")
                self.events.put(("status", f"Couldn't check your setup: {err}"))
                return
            plan = mo2addon.plan_head(downloads)
            status = mo2addon.read_status(plan) if plan else None
            going = status is not None and status.get("state") not in ("done", "off", "stopped")
            self.events.put(("setup-checked", (report, mo2addon.status_text(status, plan) if going else "")))
        self._background(work)

    def _setup_checked(self, report, installing: str) -> None:
        self.status_var.set(ReadyDialog.verdict(report))
        window = getattr(self, "_ready_window", None)
        if window is not None and window.winfo_exists():
            window.show(report, installing)
        else:
            self._ready_window = ReadyDialog(self.root, self, report, installing)

    def plan_of_mod(self, mod_id: int):
        """The mod of the list with this Nexus id, when it has files to choose from."""
        return next((p for p in self.plans if p.entry.mod_id == mod_id and not p.error and p.options), None) \
            if mod_id else None

    def fix_setup(self, problems) -> None:
        """Have the add-on do what there is to do about these, then look again."""
        do = setupcheck.to_do(problems)
        if not do:
            return
        kinds = [step[0] for step in do]
        on, off = kinds.count("plugin_on"), kinds.count("plugin_off")
        mods, names = kinds.count("mod_on"), kinds.count("mod_rename")
        above = kinds.count("mod_above")
        steps = [text for n, text in ((above, f"move {above} mod(s) so that the right file wins"), (names, f"give {names} mod(s) a shorter name"),
                                      (mods, f"switch {mods} mod(s) on"), (on, f"switch {on} plugin(s) on"),
                                      (off, f"switch {off} plugin(s) off")) if n]
        window = self._ready_window
        if len(do) > 1 and not messagebox.askokcancel(
                "Ready to play?", f"In MO2: {', '.join(steps)}.\n\nNothing is removed: you can change each of them "
                "back in MO2.", parent=window):
            return
        try:
            target = self._target()
            if not self._mo2_addon_ready(target):
                return
            downloads = target.downloads_dir()
            self.keep_point("Before Ready to play? fixes")
            asked = mo2addon.ask_addon(downloads, do)
        except (OSError, ManagerError) as err:
            messagebox.showerror("Ready to play?", str(err), parent=window)
            return
        window.waiting(True)
        self._wait_for_fix(downloads, asked, time.monotonic() + self.FIX_PATIENCE)

    def _wait_for_fix(self, downloads, asked, until) -> None:
        answer = mo2addon.addon_did(asked)
        window = self._ready_window
        here = window.winfo_exists()
        if answer is not None:
            if answer["failed"] and here:
                window.say(f"MO2 couldn't do {len(answer['failed'])} of them: " + ", ".join(answer["failed"][:5]))
            if here:
                self.root.after(2500, lambda: window.winfo_exists() and self.check_setup())  # MO2 writes its lists
            return
        if time.monotonic() > until or not here:
            mo2addon.forget_request(downloads, asked)       # not done behind your back later on
            if here:
                window.waiting(False)
                window.say("MO2 didn't answer, so nothing was changed. Open it (or wait until it has finished "
                           "installing) and try again.")
            return
        self.root.after(500, lambda: self._wait_for_fix(downloads, asked, until))


class ReadyDialog(tk.Toplevel):
    def __init__(self, master, app, report, installing: str = ""):
        super().__init__(master)
        self.app = app
        self.title("Ready to play?")
        remember_size(self, "ready", "1040x640")
        self.head = ttk.Label(self, style="Title.TLabel")
        self.head.pack(anchor="w", padx=12, pady=(12, 0))
        self.note = ttk.Label(self, style="Muted.TLabel", wraplength=980, justify="left")
        self.note.pack(anchor="w", padx=12)
        btns = ttk.Frame(self)
        btns.pack(side="bottom", fill="x", padx=12, pady=(0, 12))
        self.said = ttk.Label(self, style="Warn.TLabel", wraplength=980, justify="left")
        self.said.pack(side="bottom", anchor="w", padx=12, pady=(0, 6))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=12, pady=8)
        self.tree = ttk.Treeview(body, columns=("mod", "why", "fix"), selectmode="extended")
        for column, title, width in (("#0", "What", 270), ("mod", "Mod in MO2", 210), ("why", "Why", 360),
                                     ("fix", "Fix", 150)):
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
        self.again_btn = ttk.Button(btns, text="Check again", command=app.check_setup)
        self.again_btn.pack(side="right", padx=6)
        self.all_btn = ttk.Button(btns, text="Fix all", style="Accent.TButton", command=self.fix_all)
        self.all_btn.pack(side="left")
        self.fix_btn = ttk.Button(btns, text="Fix selected", command=self.fix_selected)
        self.fix_btn.pack(side="left", padx=6)
        self.file_btn = ttk.Button(btns, text="Pick another file\u2026", command=self.pick_file)
        self.file_btn.pack(side="left")
        self.page_btn = ttk.Button(btns, text="Open mod page", command=self.open_page)
        self.page_btn.pack(side="left", padx=6)
        self.show(report, installing)
        if getattr(master, "_theme", None):
            master._theme.paint(self)

    @staticmethod
    def verdict(report) -> str:
        crash = sum(p.stops for p in report.problems)
        skse = [p.what for p in report.problems if p.kind == "skse"]
        broken = sum(not p.stops for p in report.problems if p.kind in ("damaged", "off", "version", "path"))
        coming = report.count("coming")
        bits = [f"{' and '.join(skse)} not there for your game version"] if skse else []
        if report.count("game"):
            bits.insert(0, "your game folder wasn't found")
        bits += [text for n, text in (
            (crash, f"{crash:,} thing{'s' if crash != 1 else ''} that would stop the game"),
            (broken, f"{broken:,} that {'quietly does' if broken == 1 else 'quietly do'} nothing"),
            (coming, f"{coming:,} waiting for a mod that isn't installed yet")) if n]
        return "Not ready yet: " + ", ".join(bits) if bits else "Ready to play: nothing found that would stop the game"

    def show(self, report, installing: str = "") -> None:
        self.report = report
        self.head.configure(text=self.verdict(report) + ".")
        note = (f"MO2 profile \u201c{report.profile}\u201d: {report.plugins:,} plugins on ({report.regular:,} regular, of "
                "254 the game can load)")
        note += f", {report.dlls:,} SKSE plugins. " if report.dlls_checked else \
            ". Set your game version in step 2 to check the SKSE plugins too. "
        if installing:
            note += f"\n{installing}. Some of this sorts itself out when the rest is in: check again then."
        elif not report.problems:
            note += "Sort with LOOT if you haven't since installing."
        self.note.configure(text=note)
        self.said.configure(text="")
        self.rows: dict = {}
        self.tree.delete(*self.tree.get_children())
        for kind, (title, about) in setupcheck.KINDS.items():
            mine = [p for p in report.problems if p.kind == kind]
            if not mine:
                continue
            group = self.tree.insert("", "end", text=f"{title} ({len(mine):,})", values=("", about, ""),
                                     open=len(mine) <= 400)
            for p in mine:
                fix = p.fix or ("Pick another file" if kind == "version" and self.app.plan_of_mod(p.mod_id) else
                                "Open the mod page" if p.url or (kind == "version" and p.mod_id) else "")
                row = self.tree.insert(group, "end", text=p.what, values=(p.mod, p.why, fix))
                self.rows[row] = p
        self.waiting(False)

    def waiting(self, on: bool) -> None:
        """While MO2 is at it, nothing else can be asked."""
        self._waiting = on
        if on:
            self.say("Asked MO2: it does this within a few seconds\u2026")
        self.again_btn.configure(state="disabled" if on else "normal")
        todo = [p for p in self.report.problems if p.do and p.in_all]
        self.all_btn.configure(text=f"Fix all {len(todo):,}" if todo else "Fix all",
                               state="normal" if todo and not on else "disabled")
        self._selected()

    def say(self, text: str) -> None:
        self.said.configure(text=text)

    def selected(self) -> list:
        """The problems of the selected rows; a heading stands for all of its rows."""
        out = []
        for row in self.tree.selection():
            out += [self.rows[r] for r in ((row,) if row in self.rows else self.tree.get_children(row))]
        return list({id(p): p for p in out}.values())

    def _selected(self) -> None:
        picked = self.selected()
        one = picked[0] if len(picked) == 1 else None
        if one and not self._waiting:
            p = one
            self.say(p.what + (": " if p.kind in ("game", "skse", "limit", "version", "path") else " ")
                     + ("is off: " if p.kind == "off" else "") + p.why + ".")
        able = lambda yes: "normal" if yes and not self._waiting else "disabled"  # noqa: E731
        self.fix_btn.configure(state=able(any(p.do or p.kind == "limit" for p in picked)))
        self.file_btn.configure(state=able(one and self.app.plan_of_mod(one.mod_id)))
        self.page_btn.configure(state=able(one and (one.url or one.mod_id)))

    def _double(self, event) -> None:
        p = self.rows.get(self.tree.identify_row(event.y))
        if p is None or self._waiting:
            return
        if p.kind == "limit":
            self.app.light_plugins()
        elif p.do:
            self.app.fix_setup([p])
        elif p.kind == "version" and self.app.plan_of_mod(p.mod_id):
            self.pick_file()
        elif p.url or p.mod_id:
            self.open_page()

    def fix_selected(self) -> None:
        picked = self.selected()
        if [p.kind for p in picked] == ["limit"]:
            self.app.light_plugins()        # its own window
        else:
            self.app.fix_setup(picked)

    def fix_all(self) -> None:
        self.app.fix_setup([p for p in self.report.problems if p.in_all])

    def pick_file(self) -> None:
        picked = self.selected()
        plan = self.app.plan_of_mod(picked[0].mod_id) if picked else None
        if plan and self.app.busy_with_list("picking another file"):
            self.say("Wait until the current job is done (or press Stop) before picking another file.")
        elif plan:
            self.app.walk_choices([plan], review=True)

    def open_page(self) -> None:
        picked = self.selected()
        if picked:
            p = picked[0]
            webbrowser.open(p.url or f"https://www.nexusmods.com/{self.app.settings.game}/mods/{p.mod_id}?tab=files")
