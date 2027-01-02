"""Light plugins: the window that shows which regular plugins can be light, and marks them."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .. import lightplugins
from ..managers.base import process_running
from ..plugincount import REGULAR_LIMIT

TITLE = "Light plugins"


class LightMixin:
    def light_plugins(self) -> None:
        if self.busy_with_list("looking at your plugins"):
            return
        if self.manager_var.get() != "mo2":
            self._tell(TITLE, "This is about the plugins that are on in Mod Organizer 2: pick it in step 2 first.")
            return
        try:
            target = self._target()
            instance, mods_dir = target.instance_dir, target.mods_dir()
        except ManagerError as err:
            self._tell(TITLE, str(err), error=True)
            return
        if not instance or not mods_dir:
            self._tell(TITLE, "Pick your MO2 folder in step 2 first.")
            return
        cancel, said, game = self.new_operation(), [0.0], self._target_game().version
        self.status_var.set("Looking at your plugins\u2026")

        def say(done, total):
            if time.monotonic() - said[0] > 0.3:
                said[0] = time.monotonic()
                self.events.put(("status", f"Looking in your plugins: {done:,} of {total:,}"))

        def work():
            self.events.put(("light", (lightplugins.check(instance, mods_dir, game=game, on_progress=say, cancel=cancel),)))
        self._background(work)

    def _light_done(self, report) -> None:
        self.status_var.set(LightDialog.verdict(report))
        window = getattr(self, "_light_window", None)
        if window is not None and window.winfo_exists():
            window.show(report)
            window.lift()
        else:
            self._light_window = LightDialog(self.root, self, report)

    def _mo2_rereads(self, window, text: str) -> None:
        """An open MO2 shows the plugins as they were: have its add-on read them again."""
        if process_running("ModOrganizer.exe") is not True:
            window.say(text)
            return
        try:
            target = self._target()
            if not mo2addon.addon_installed(target.exe()):
                raise ManagerError("the add-on isn't there, or from another version")
            downloads = target.downloads_dir()
            asked = mo2addon.ask_addon(downloads, [("refresh", "")])
        except (OSError, ManagerError) as err:
            log.info("having MO2 read the plugins again: %s", err)
            window.say(text + " Press F5 in MO2 to see it there.")
            return
        window.say(text + " Asked MO2 to read them again\u2026")
        self._wait_for_reread(window, text, downloads, asked, time.monotonic() + self.FIX_PATIENCE)

    def _wait_for_reread(self, window, text, downloads, asked, until) -> None:
        answer = mo2addon.addon_did(asked)
        if answer is None and window.winfo_exists() and time.monotonic() <= until:
            self.root.after(500, lambda: self._wait_for_reread(window, text, downloads, asked, until))
            return
        if answer is None:
            mo2addon.forget_request(downloads, asked)
        if window.winfo_exists():
            window.say(text + (" MO2 shows it in a moment." if answer and not answer["failed"] else
                               " Press F5 in MO2 to see it there."))


class LightDialog(tk.Toplevel):
    def __init__(self, master, app, report):
        super().__init__(master)
        self.app = app
        self.title(TITLE)
        remember_size(self, "light", "1100x680")
        self.head = ttk.Label(self, style="Title.TLabel")
        self.head.pack(anchor="w", padx=12, pady=(12, 0))
        self.note = ttk.Label(self, style="Muted.TLabel", wraplength=1050, justify="left")
        self.note.pack(anchor="w", padx=12)
        btns = ttk.Frame(self)
        btns.pack(side="bottom", fill="x", padx=12, pady=(0, 12))
        self.said = ttk.Label(self, wraplength=1050, justify="left")
        self.said.pack(side="bottom", anchor="w", padx=12, pady=(0, 6))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=12, pady=8)
        self.tree = ttk.Treeview(body, columns=("mod", "why", "more"), selectmode="extended")
        for column, title, width in (("#0", "Plugin", 280), ("mod", "Mod in MO2", 220), ("why", "Why", 380),
                                     ("more", "", 150)):
            self.tree.heading(column, text=title, anchor="w")
            self.tree.column(column, width=width, stretch=column == "why")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        AutoScroll(self.tree)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._selected())
        self.all_btn = ttk.Button(btns, text="Make them light", style="Accent.TButton", command=self.mark_all)
        self.all_btn.pack(side="left")
        self.some_btn = ttk.Button(btns, text="Make selected light", command=self.mark_selected)
        self.some_btn.pack(side="left", padx=6)
        self.back_btn = ttk.Button(btns, text="Back to regular", command=self.back)
        self.back_btn.pack(side="left")
        self.file_btn = ttk.Button(btns, text="Pick another file\u2026", command=self.pick_file)
        self.file_btn.pack(side="left", padx=6)
        self.page_btn = ttk.Button(btns, text="Open mod page", command=self.open_page)
        self.page_btn.pack(side="left")
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Look again", command=app.light_plugins).pack(side="right", padx=6)
        self.show(report)
        if getattr(master, "_theme", None):
            master._theme.paint(self)

    @staticmethod
    def verdict(report) -> str:
        text = f"{report.regular:,} regular plugin{'' if report.regular == 1 else 's'} on; the game loads {REGULAR_LIMIT}"
        ready = len(report.of("ready"))
        if ready:
            text += f". {ready:,} can be light, which leaves {report.after:,}"
        if report.over:
            text += f": {'still ' if ready else ''}{report.over:,} too many"
        return text

    def show(self, report) -> None:
        self.report = report
        self.head.configure(text=self.verdict(report) + ".")
        note = (f"MO2 profile \u201c{report.profile}\u201d, {report.light:,} light plugins on. Making a plugin light changes one mark in "
                "its file and nothing else. An update of the mod brings its own file: look again after updating.")
        if report.over:
            note += (" For the rest: pick the light version where a mod has one, switch plugins off, or compact them in xEdit "
                     "(smallest first below).")
        if report.stopped:
            note = "Stopped before everything was looked at. " + note
        self.note.configure(text=note)
        self.rows: dict = {}
        self.tree.delete(*self.tree.get_children())
        for kind, (title, about) in lightplugins.KINDS.items():
            mine = []
            for r in report.of(kind):
                plan = self.app.plan_of_mod(r.mod_id) if kind in ("xedit", "full", "no") else None
                opt = lightplugins.light_version(plan) if plan else None
                mine.append((opt is None, r, f"has \u201c{opt.name}\u201d" if opt else ""))
            if not mine:
                continue
            group = self.tree.insert("", "end", text=f"{title} ({len(mine):,})", values=("", about, ""),
                                     open=kind != "made")
            for _, r, more in sorted(mine, key=lambda m: m[0]):
                row = self.tree.insert(group, "end", text=r.plugin, values=(r.mod, r.why, more))
                self.rows[row] = r
        ready = len(report.of("ready"))
        self.all_btn.configure(text=f"Make {ready:,} light" if ready else "Make them light", state="normal" if ready else "disabled")
        self.say("")
        self._selected()

    def say(self, text: str) -> None:
        self.said.configure(text=text)

    def selected(self) -> list:
        """The selected plugins; a heading stands for all of its."""
        out = []
        for row in self.tree.selection():
            out += [self.rows[r] for r in ((row,) if row in self.rows else self.tree.get_children(row))]
        return list({id(r): r for r in out}.values())

    def _selected(self) -> None:
        picked = self.selected()
        one = picked[0] if len(picked) == 1 else None
        if one:
            self.say(f"{one.plugin}: {one.why}.")
        able = lambda yes: "normal" if yes else "disabled"  # noqa: E731
        self.some_btn.configure(state=able(any(r.kind in ("ready", "risk") for r in picked)))
        self.back_btn.configure(state=able(any(r.kind == "made" for r in picked)))
        self.file_btn.configure(state=able(one and self.app.plan_of_mod(one.mod_id)))
        self.page_btn.configure(state=able(one and one.mod_id))

    def mark_all(self) -> None:
        self._mark(self.report.of("ready"))

    def mark_selected(self) -> None:
        self._mark([r for r in self.selected() if r.kind in ("ready", "risk")])

    def _mark(self, rows: list) -> None:
        if not rows or self._game_runs():
            return
        risky = sum(r.kind == "risk" for r in rows)
        if not messagebox.askokcancel(
                TITLE, f"Make {len(rows):,} plugin{'' if len(rows) == 1 else 's'} light?\n\nDo this before you start a new game: "
                "in a save made with them as they are now, what these mods added is lost or broken.\n\n"
                + (f"{risky:,} of them carry a risk: see why in the list.\n\n" if risky else "")
                + "You can set them back here.", parent=self):
            return
        done, failed = lightplugins.mark(rows)
        self._done(done, failed, -len(done), "light now")

    def back(self) -> None:
        rows = [r for r in self.selected() if r.kind == "made"]
        if not rows or self._game_runs():
            return
        done, failed = lightplugins.unmark(rows)
        self._done(done, failed, len(done), "regular again")

    def _game_runs(self) -> bool:
        if process_running("SkyrimSE.exe"):
            self.say("Close the game first: it has these files open.")
            return True
        return False

    def _done(self, done: list, failed: list, more: int, what: str) -> None:
        self.report.regular += more
        self.report.light -= more
        self.report.sort()
        self.show(self.report)
        text = f"{len(done):,} {what}."
        if failed:
            text += f" Not {len(failed):,}: " + "; ".join(f"{name} ({why})" for name, why in failed[:3]) \
                + ("\u2026" if len(failed) > 3 else ".")
        if done:
            self.app._mo2_rereads(self, text)
        else:
            self.say(text)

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
            webbrowser.open(f"https://www.nexusmods.com/{self.app.settings.game}/mods/{picked[0].mod_id}?tab=files")
