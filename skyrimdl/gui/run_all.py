"""The Automatic method: one Run button does the whole list from My setup.

Look up -> add the mods your mods require -> tick patches -> pick files -> check disk space ->
download -> hand over for installing, without a question. The existing steps do the work; this
answers their questions the way Automatic would and stops only for what it can't fix itself."""

from __future__ import annotations

from .common import *  # noqa: F401,F403

#: How a Run answers the questions the steps would otherwise ask you.
RUN_ANSWERS = {
    "options": True,        # options nobody looked at: use what's ticked
    "other-games": True,    # links for other games: carry on
    "ready": True,          # "Ready?": go
    "installed": True,      # files already installed in MO2: skip them
    "requests": False,      # not enough Nexus requests left: stop
    "space": False,         # not enough disk space: stop
}


class RunMixin:
    _run_stage = ""         # "", "lookup" or "download"
    _run_problem = ""
    _run_info = ""
    _run_notes: list = []
    _run_retried = False
    _run_over: list | None = None       # the downloads of a Run that has had its report
    run_report = None

    # -- questions and messages that a Run answers itself ------------------------------------

    def _ask(self, kind: str, title: str, text: str, *, box=None, **kw) -> bool:
        """A yes/no question: shown as usual, or answered by the method during a Run."""
        if self._run_stage:
            answer = RUN_ANSWERS.get(kind, True)
            log.info("Run: \"%s\" answered %s", title, "yes" if answer else "no (stopping)")
            if not answer:
                self._run_problem = text.split("\n\nStart anyway?")[0].split("\n\nGo ahead anyway?")[0]
            return answer
        return bool((box or messagebox.askyesno)(title, text, parent=self._parent(), **kw))

    def _tell(self, title: str, text: str, error: bool = False) -> None:
        """A message: shown as usual, or kept for the report during a Run."""
        if self._run_stage:
            if error:
                self._run_problem = text
            else:
                self._run_info = text
            return
        (messagebox.showerror if error else messagebox.showinfo)(title, text, parent=self._parent())

    # -- the run ---------------------------------------------------------------------------

    def _run_blocker(self) -> str:
        """What has to be fixed before a Run can start ("" when nothing)."""
        if self.client is None:
            return "Log in to Nexus first (step 1)."
        entries, _ = parse_list(self.list_text.get("1.0", "end-1c"), self.settings.game)
        if not [e for e in entries if e.rule.mode != "skip"]:
            return "Your list has no mods yet: paste Nexus links in step 3 first."
        try:
            target = self._target()
        except ManagerError as err:
            return str(err)
        mode = self.mode_var.get()
        issues = target.problems(mode)
        if issues:
            return "\n\n".join(issues)
        if mode == "direct" and self.client._account and not self.client._account.is_premium:
            return "Downloading here needs a Premium account. Choose 'Mod manager downloads' instead."
        if mode == "handoff" and target.name == "Mod Organizer 2":
            from ..managers.base import process_running
            if process_running("ModOrganizer.exe") is False:
                return ("Mod Organizer 2 isn't open. Open it on your Skyrim setup, then press Run again "
                        "(it does the downloading and installing).")
        return ""

    def run_all(self) -> None:
        """Automatic: the whole list, start to finish."""
        if self._run_stage or self.busy_with_list("running your list"):
            return
        problem = self._run_blocker()
        if problem:
            messagebox.showerror("Run", problem, parent=self._parent())
            return
        target = self._target()
        if target.name == "Mod Organizer 2" and self.install_var.get() and not self._mo2_addon_ready(target):
            return      # the add-on was just added (MO2 needs a restart), or you said no
        if self.run_report is not None and self.run_report.winfo_exists():
            self.run_report.destroy()
        self.run_report = None
        self._run_notes: list[tuple[str, list[str]]] = []
        self._run_problem = self._run_info = ""
        self._run_retried = False
        self._run_stage = "lookup"
        entries, _ = parse_list(self.list_text.get("1.0", "end-1c"), self.settings.game)
        log.info("Run.started: %d mods in the list, %s, %s", len(entries), target.name, self.mode_var.get())
        self.status_var.set("Run: looking up your mods\u2026")
        if not self.lookup():
            self._run_end(self._run_problem or "The lookup couldn't start.")

    def _run_next(self) -> None:
        """A step finished: on to the next one."""
        if self._run_stage != "lookup":
            return
        if not any(p.selected for p in self.plans if not p.error and not p.skipped):
            self._run_end("None of the mods in your list could be looked up.")
            return
        self._run_stage = "download"
        self.status_var.set("Run: starting the downloads\u2026")
        if not self.start():
            self._run_end(self._run_problem)

    def _run_finished(self, jobs) -> bool:
        """Downloads ended during a Run. True when the Run has dealt with it."""
        if not self._run_stage:
            return False
        self._refresh_jobs({id(j) for j in jobs})
        failed = [j for j in jobs if j.state == FAILED]
        if failed and not self._run_retried and not self.cancel.is_set():
            self._run_retried = True
            self.status_var.set(f"Run: trying the {len(failed)} file(s) that didn't work once more\u2026")
            self.retry_failed(failed)
            return True
        self._run_end("")
        return True

    def _run_end(self, problem: str = "") -> None:
        """The Run is over (done, or stopped by something to fix): show the report."""
        if not self._run_stage:
            return
        stage, self._run_stage = self._run_stage, ""
        # Downloads that are still winding down don't get a second "Finished" of their own.
        self._run_over = self.jobs if stage == "download" else None
        report = self.run_summary(problem, got_to_downloads=stage == "download")
        log.info("Run.finished: %s", problem or report[0][1][0] if report[0][1] else "done")
        self.status_var.set("Run stopped: " + problem.split("\n")[0] if problem else "Run finished - see the report.")
        self._fill_tree()
        self.run_report = RunReport(self.root, self, report, stopped=bool(problem))

    def run_summary(self, problem: str, got_to_downloads: bool) -> list[tuple[str, list[str]]]:
        """The report: [(heading, lines)]."""
        out: list[tuple[str, list[str]]] = []
        if problem:
            out.append(("Stopped", [problem, "Fix that and press Run again: what's already done isn't done twice."]))
        jobs = self.jobs if got_to_downloads else []
        counts = summary(jobs) if jobs else {}
        manager = "Mod Organizer 2" if self.manager_var.get() == "mo2" else "Vortex"
        lines = []
        if counts.get(DONE):
            lines.append(f"{counts[DONE]} file(s) downloaded")
        if counts.get(SENT):
            lines.append(f"{counts[SENT]} file(s) sent to {manager}, which downloads them")
        if counts.get(SKIPPED):
            lines.append(f"{counts[SKIPPED]} file(s) were already there")
        if counts.get(STOPPED):
            lines.append(f"{counts[STOPPED]} file(s) stopped before they finished")
        if self._run_info:
            lines.append(self._run_info)
        if jobs and self.install_var.get() and (counts.get(DONE) or counts.get(SENT)):
            if self.manager_var.get() == "mo2":
                lines.append("MO2 installs them by itself as they arrive, in your list's order. Keep MO2 "
                             "open. MO2 will still show its own windows for mods with installer options.")
            else:
                lines.append("Vortex installs them as they arrive (you'll see installer options there).")
        looked = [p for p in self.plans if not p.error and not p.skipped]
        lines.insert(0, f"{len(looked)} mods looked up, {self.setup_summary()}")
        kept = [p for p in looked if p.picked_by == "kept"]
        if kept:
            lines.insert(1, f"{len(kept)} pick(s) kept from before, not decided by your setup "
                            "(My setup\u2026 > Save offers to decide them again)")
        out.append(("Done", lines))
        unchosen = [p for p in looked if p.needs_choice and p.selected]
        if unchosen:
            out.append((f"Used what was ticked ({len(unchosen)})",
                        ["These were still waiting for you to choose; the Run took the files that were ticked."]
                        + [f"\u2022 {p.title}: {p.reason}" for p in unchosen[:60]]
                        + ([f"...and {len(unchosen) - 60} more"] if len(unchosen) > 60 else [])))
        check = [p for p in looked if p.check]
        if check:
            out.append((f"Check these ({len(check)})",
                        ["The app took its best guess for these. Look them over in the list (Show: Check these); "
                         "right-click > Looks right keeps a pick."]
                        + [f"\u2022 {p.title}: {p.check}" for p in check[:60]]
                        + ([f"...and {len(check) - 60} more"] if len(check) > 60 else [])))
        failed = [j for j in jobs if j.state == FAILED]
        if failed:
            out.append((f"Didn't download ({len(failed)})", [f"\u2022 {j.label}: {j.note}" for j in failed[:40]]))
        left = [p for p in self.plans if p.error or (not p.skipped and not p.selected)]
        if left:
            out.append((f"Left out ({len(left)})", [f"\u2022 {p.title}: {p.error or p.reason}" for p in left[:60]]))
        for heading, items in self._run_notes:
            out.append((heading[0].upper() + heading[1:] + f" ({len(items)})", [f"\u2022 {i}" for i in items[:40]]))
        return out


class RunReport(tk.Toplevel):
    """What a Run did, and what's left for you."""

    def __init__(self, master, app, report: list[tuple[str, list[str]]], stopped: bool = False):
        super().__init__(master)
        self.app = app
        self.title("Run stopped" if stopped else "Run finished")
        remember_size(self, "runreport", "820x600")
        ttk.Label(self, text="Run stopped" if stopped else "Run finished", style="Title.TLabel").pack(
            anchor="w", padx=12, pady=(12, 4))
        btns = ttk.Frame(self)
        btns.pack(fill="x", side="bottom", padx=12, pady=10)
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="right")
        if any(heading.startswith("Check these") for heading, _ in report):
            ttk.Button(btns, text="Show Check these in the list", style="Accent.TButton",
                       command=self.show_check_these).pack(side="left")
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=12)
        self.text = tk.Text(body, wrap="word", relief="flat", highlightthickness=1, padx=10, pady=8)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.text.tag_configure("h", font=("TkDefaultFont", 11, "bold"), spacing1=12, spacing3=4)
        for heading, lines in report:
            self.text.insert("end", heading + "\n", "h")
            for line in lines:
                self.text.insert("end", line + "\n")
        self.text.configure(state="disabled")
        self.bind("<Escape>", lambda e: self.destroy())
        if getattr(master, "_theme", None):
            master._theme.paint(self)

    def show_check_these(self) -> None:
        self.app.show_var.set("Check these")
        self.app._fill_tree()
        self.app.root.lift()
