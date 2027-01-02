"""Unsure choices: the window with the options in mods' installers that nothing could decide,
with the author's words and pictures, to choose yourself. Your answers are kept."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .. import fomod, review

TITLE = "Unsure choices"


class UnsureMixin:
    def review_unsure(self) -> None:
        if self.busy_with_list("looking for unsure choices"):
            return
        if self.manager_var.get() != "mo2":
            self._tell(TITLE, "This is about the installer options of mods in Mod Organizer 2: pick it in step 2 first.")
            return
        if not self.plans:
            self._tell(TITLE, "Look up the mods in your list first.")
            return
        try:
            target = self._target()
            instance, mods_dir, downloads = target.instance_dir, target.mods_dir(), target.downloads_dir()
        except ManagerError as err:
            self._tell(TITLE, str(err), error=True)
            return
        if not instance or not mods_dir:
            self._tell(TITLE, "Pick your MO2 folder in step 2 first.")
            return
        game, jobs, cancel, said = self._target_game(), jobs_for(self.plans), self.new_operation(), [0.0]

        def say(text):
            if time.monotonic() - said[0] > 0.3:
                said[0] = time.monotonic()
                self.events.put(("status", text))

        def work():
            known = mo2addon.known_mods(
                jobs, nexuscache.shared(), downloads=downloads, cancel=cancel,
                on_progress=lambda d, t: say(f"Reading what is in your list's files: {d:,} of {t:,}"))
            report = review.scan(
                instance, mods_dir, downloads, jobs, known=known, setup=game.setup, game=game.version,
                answers=review.Answers().all(), done=review.ticked(), cache=nexuscache.shared(), cancel=cancel, find=target.existing,
                on_progress=lambda d, t: say(f"Looking in the installers of your mods: {d:,} of {t:,}"))
            self.events.put(("unsure", (report,)))
        self._background(work)

    def _unsure_done(self, report) -> None:
        self.status_var.set(UnsureDialog.verdict(report))
        window = getattr(self, "_unsure_window", None)
        if window is not None and window.winfo_exists():
            window.show(report)
        else:
            self._unsure_window = UnsureDialog(self.root, self, report)

    def _unsure_picture(self, window, key, data) -> None:
        if window.winfo_exists():
            window.pictures[key] = data
            window.show_picture(key)


class UnsureDialog(tk.Toplevel):
    def __init__(self, master, app, report):
        super().__init__(master)
        self.app = app
        self.title(TITLE)
        remember_size(self, "unsure", "1160x700")
        self.pictures: dict = {}
        self.photo = None
        self.boxes: list = []
        self._wanted = None
        self.head = ttk.Label(self, style="Title.TLabel")
        self.head.pack(anchor="w", padx=12, pady=(12, 0))
        self.note = ttk.Label(self, style="Muted.TLabel", wraplength=1100, justify="left")
        self.note.pack(anchor="w", padx=12)
        btns = ttk.Frame(self)
        btns.pack(side="bottom", fill="x", padx=12, pady=(0, 12))
        self.said = ttk.Label(self, wraplength=1100, justify="left")
        self.said.pack(side="bottom", anchor="w", padx=12, pady=(0, 6))
        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=12, pady=8)
        left = ttk.Frame(body)
        self.tree = ttk.Treeview(left, columns=("what", "picked", "state"), selectmode="browse")
        for column, title, width in (("#0", "Mod", 190), ("what", "Choice", 170), ("picked", "Picked", 130),
                                     ("state", "", 150)):
            self.tree.heading(column, text=title, anchor="w")
            self.tree.column(column, width=width, stretch=True)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        AutoScroll(self.tree)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._selected())
        body.add(left, weight=3)
        right = ttk.Frame(body)
        body.add(right, weight=2)
        self.picture = ttk.Label(right, anchor="center")
        self.picture.pack(side="bottom", fill="x", pady=(6, 0))
        self.about = tk.Text(right, height=6, width=40, wrap="word", state="disabled", relief="flat",
                             font="TkDefaultFont")
        self.about.pack(side="bottom", fill="x")
        self.asks = ttk.Label(right, wraplength=380, justify="left", font=("TkDefaultFont", 10, "bold"))
        self.asks.pack(anchor="w", padx=(8, 0), pady=(0, 4))
        around = ttk.Frame(right)
        around.pack(fill="both", expand=True, padx=(8, 0))
        canvas = tk.Canvas(around, highlightthickness=0, width=300, yscrollincrement=18)
        bar = ttk.Scrollbar(around, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self.options = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=self.options, anchor="nw")
        self.options.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        wheel_scroll(canvas)
        self.canvas = canvas
        self.value = tk.IntVar(self, value=-1)
        self.install_btn = ttk.Button(btns, text="Install them like this", style="Accent.TButton", command=self.install)
        self.install_btn.pack(side="left")
        self.keep_btn = ttk.Button(btns, text="Fine as it is", command=self.keep)
        self.keep_btn.pack(side="left", padx=6)
        self.forget_btn = ttk.Button(btns, text="Forget my answer", command=self.forget)
        self.forget_btn.pack(side="left")
        self.page_btn = ttk.Button(btns, text="Open mod page", command=self.open_page)
        self.page_btn.pack(side="left", padx=6)
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Look again", command=app.review_unsure).pack(side="right", padx=6)
        self.show(report)
        if getattr(master, "_theme", None):
            master._theme.paint(self)

    @staticmethod
    def verdict(report) -> str:
        n = report.open
        if n:
            return f"{n:,} choice{'' if n == 1 else 's'} nobody could make for you."
        return "All of them are your own choice now." if report.items else "No unsure choices in your mods' installers."

    def show(self, report) -> None:
        self.report, self.answers = report, review.Answers()
        note = ("Options in mods' own installers that your list and My setup say nothing about. They are as the author set "
                "them. What you choose here is kept, and used each time the mod is installed or updated.")
        if report.stopped:
            note += " Stopped early: this is what was found so far."
        if report.unread:
            note += f" {report.unread:,} downloads aren't there any more or can't be read, so those were left out."
        self.note.configure(text=note)
        self.rows: dict = {}        # row -> (item, where)
        self.tree.delete(*self.tree.get_children())
        for item in report.items:
            self._add_rows(item)
        self.say("" if not self.rows else "Click one to see its options.")
        self._refresh()
        self._selected()

    def _add_rows(self, item, at="end") -> None:
        for q in item.questions:
            row = self.tree.insert("", at, text=item.name, values=self._values(item, q))
            self.rows[row] = (item, q.where)
            if at != "end":
                at += 1

    @staticmethod
    def _values(item, q) -> tuple:
        picked = ", ".join(q.options[i].name for i in q.picked) or "nothing"
        state = ("your choice" + (" - not installed like this yet" if item.differs else "")) if q.answered else \
            "not installed yet" if not item.installed else "" if q.known else "can't tell what is installed"
        return q.where, picked, state

    def say(self, text: str) -> None:
        self.said.configure(text=text)

    def _refresh(self) -> None:
        self.head.configure(text=self.verdict(self.report))
        changed = self.changed()
        self.install_btn.configure(text=f"Install {len(changed):,} again like this" if changed else "Install again like this",
                                   state="normal" if changed else "disabled")

    def changed(self) -> list:
        """The installed mods that aren't what you chose."""
        return [item for item in self.report.items if item.installed and item.differs]

    def selected(self):
        """(row, item, question)"""
        for row in self.tree.selection():
            if row in self.rows:
                item, where = self.rows[row]
                q = next((q for q in item.questions if q.where == where), None)
                if q is not None:
                    return row, item, q
        return None, None, None

    def _selected(self) -> None:
        row, item, q = self.selected()
        for box in self.boxes:
            box.destroy()
        self.boxes, self._ticks = [], []
        self.canvas.yview_moveto(0)
        self._tell_about(None, None)
        self.keep_btn.configure(state="normal" if q and not q.answered else "disabled")
        self.forget_btn.configure(state="normal" if q and q.answered else "disabled")
        self.page_btn.configure(state="normal" if q else "disabled")
        self.asks.configure(text=f"{item.name}: {q.where}" if q else "")
        if q is None:
            return
        self.value.set(q.picked[0] if q.one and q.picked else -1)
        for i, choice in enumerate(q.options):
            how = {"text": choice.name or "(no name)", "command": lambda i=i: self._choose(i),
                   "state": "normal" if choice.able else "disabled"}
            if q.one:
                box = ttk.Radiobutton(self.options, variable=self.value, value=i, **how)
            else:
                tick = tk.BooleanVar(self, value=i in q.picked)
                self._ticks.append(tick)
                box = ttk.Checkbutton(self.options, variable=tick, **how)
            box.pack(anchor="w", pady=1)
            box.bind("<Enter>", lambda e, c=choice: self._tell_about(item, c))
            self.boxes.append(box)
        if q.one and q.none:
            box = ttk.Radiobutton(self.options, variable=self.value, value=-1, text="None of them",
                                  command=lambda: self._choose(-1))
            box.pack(anchor="w", pady=1)
            self.boxes.append(box)
        wheel_scroll(self.canvas, *self.boxes, include_target=False)
        first = q.picked[0] if q.picked else 0
        if q.options:
            self._tell_about(item, q.options[first])

    def _choose(self, i: int) -> None:
        row, item, q = self.selected()
        if q is None:
            return
        if q.one:
            picked = [i] if i >= 0 else []
        else:
            picked = [n for n, tick in enumerate(self._ticks) if tick.get()]
        if i >= 0:
            self._tell_about(item, q.options[i])
        self._answer(row, item, q, picked)

    def keep(self) -> None:
        row, item, q = self.selected()
        if q is not None:
            self._answer(row, item, q, q.picked)

    def _answer(self, row, item, q, picked: list) -> None:
        if not picked and not q.none:
            self.say("At least one of these is needed.")
            return
        names = [c.name for c in q.options]
        self._changed(row, item, q.where, lambda: self.answers.put(
            item.plan.entry.mod_id, q.where, [names[n] for n in picked], names))

    def forget(self) -> None:
        row, item, q = self.selected()
        if q is not None:
            self._changed(row, item, q.where, lambda: self.answers.forget(item.plan.entry.mod_id, q.where))
            self._selected()

    def _changed(self, row, item, where, do) -> None:
        """Keep an answer, and show what the mod's choices are now: one can bring up another."""
        try:
            do()
            self.report.again(item, self.answers.all())
        except (OSError, fomod.Unsure) as err:
            log.warning("an answer about %s: %s", item.name, err)
            self.say(f"Couldn't keep that: {err}")
            return
        mine = {r: w for r, (i, w) in self.rows.items() if i is item}
        now = {q.where: q for q in item.questions}
        for r, w in mine.items():
            if w in now:
                self.tree.item(r, values=self._values(item, now[w]))
            elif r != row:
                self.tree.delete(r)
                del self.rows[r]
        new = [q for w, q in now.items() if w not in mine.values()]
        at = self.tree.index(row) + 1
        for q in new:
            r = self.tree.insert("", at, text=item.name, values=self._values(item, q))
            self.rows[r] = (item, q.where)
            at += 1
        self._refresh()
        q = now.get(where)
        self.keep_btn.configure(state="normal" if q and not q.answered else "disabled")
        self.forget_btn.configure(state="normal" if q and q.answered else "disabled")
        self.say("Kept." + (f" This also brings up {len(new)} other choice{'' if len(new) == 1 else 's'} of this mod."
                            if new else ""))

    # -- the author's words and picture

    def _tell_about(self, item, choice) -> None:
        self.about.configure(state="normal")
        self.about.delete("1.0", "end")
        if choice is not None:
            self.about.insert("end", choice.about or "(The author says nothing about it.)")
        self.about.configure(state="disabled")
        key = (item.file_id, choice.image) if choice is not None and choice.image else None
        if key == self._wanted:
            return
        self._wanted = key
        self.photo = None
        self.picture.configure(image="", text="")
        if key is None:
            return
        if key in self.pictures:
            self.show_picture(key)
            return
        self.picture.configure(text="Getting the picture\u2026")
        threading.Thread(target=lambda: self.app.events.put(("unsure-picture", (self, key, item.picture(choice)))),
                         daemon=True).start()

    def show_picture(self, key) -> None:
        if key != self._wanted:
            return
        self.photo = pictures.to_photo(self.pictures.get(key), max(240, self.picture.winfo_width() - 8), 280)
        if self.photo is not None:
            self.picture.configure(image=self.photo, text="")
        else:
            self.picture.configure(image="", text="(The picture can't be shown.)")

    def open_page(self) -> None:
        _, item, _ = self.selected()
        if item is not None:
            webbrowser.open(item.plan.entry.page_url)

    def install(self) -> None:
        changed = self.changed()
        if self.app.busy_with_list("installing these again"):
            self.say("Wait until the downloads are done (or press Stop) before installing these again.")
            return
        if not changed or not messagebox.askokcancel(
                TITLE, f"MO2 installs {len(changed):,} mod{'' if len(changed) == 1 else 's'} again from the download, over "
                "itself, with the options you chose. A mod keeps its name, its place and whether it is on. Its files are "
                "replaced, so changes you made inside its folder are lost.", parent=self):
            return
        if self.app._install_some({item.file_id for item in changed}):
            self.say("MO2 installs them again: keep it open. Look again when it is done.")
