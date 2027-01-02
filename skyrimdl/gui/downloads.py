"""Downloading / sending files to the mod manager."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .dialogs import ChoiceDialog, CompatDialog, UpdatesDialog


class DownloadMixin:
    def start(self) -> bool | None:
        """Download (or hand over) what's ticked. True when it started. During a Run
        (Automatic) its questions are answered by the method: see run_all._ask."""
        if not self.plans:
            self._tell("SkyrimDownloaded", "Look up the mods in your list first.")
            return
        if self.client is None:
            self._tell("SkyrimDownloaded", "Log in to Nexus first (step 1).", error=True)
            return
        waiting = [p for p in self.plans if p.needs_choice and not p.error]
        if waiting and not self._ask(
                "options", "Options not chosen",
                f"{len(waiting)} mods have options you haven't looked at "
                "(highlighted). Use the ticked files for them?"):
            self.walk_choices()
            return
        try:
            target = self._target()
        except ManagerError as err:
            self._tell("SkyrimDownloaded", str(err), error=True)
            return
        mode = self.mode_var.get()
        issues = target.problems(mode)
        if issues:
            self._tell("SkyrimDownloaded", "\n\n".join(issues), error=True)
            return
        if mode == "direct" and self.client and self.client._account and not self.client._account.is_premium:
            self._tell("SkyrimDownloaded", "Downloading here needs a Premium account. "
                       "Choose 'Mod manager downloads' instead.", error=True)
            return
        mo2_auto = target.name == "Mod Organizer 2" and self.install_var.get()
        if mo2_auto and not self._mo2_addon_ready(target):
            return
        if mode == "handoff":
            if target.name == "Vortex":
                how = " and installs it (you'll see installer options there)." if self.install_var.get() else "."
            elif mo2_auto:
                how = (". The SkyrimDownloaded add-on in MO2 installs them while the rest still downloads, in "
                       "your list's order: each mod as soon as it and everything above it has arrived. It puts "
                       "them under separators and switches them on. Mods that need you (an installer "
                       "window) wait until everything else is in.")
            else:
                how = "."
            if not self._ask(
                    "ready", "Ready?", f"Open {target.name} on your Skyrim setup now, then press OK.\n\n"
                    f"Each file is sent to {target.name} in your list's order, which downloads it with your "
                    f"Nexus login{how}\n\nA few download at a time: the next is sent as soon as one finishes, "
                    "and each shows as done here when it arrives.", box=messagebox.askokcancel):
                return
        self._save_settings()
        self._keep_choices(everything=True)
        self.jobs = jobs_for(self.plans)
        if not self.jobs:
            self._tell("SkyrimDownloaded", "No files ticked.", error=True)
            return
        if target.name != "Mod Organizer 2":
            return self._start_these(target, {})
        # What is installed already? That is read from each mod's folder: off the window's thread.
        self.status_var.set("Reading what is installed in MO2\u2026")
        cancel, jobs = self.new_operation(), self.jobs

        def look():
            self.events.put(("installed", (target, self._installed_in_mo2(target), jobs, cancel)))
        self._background(look)
        return True

    def _installed_read(self, target, installed, jobs, cancel) -> None:
        """start(), once it's known what MO2 has."""
        if cancel.is_set() or jobs is not self.jobs:
            return
        if not self._start_these(target, installed):
            self.status_var.set("Not started.")
            if self._run_stage:
                self._run_end(self._run_problem)

    def _start_these(self, target, installed: dict) -> bool | None:
        """Download self.jobs, without the ones that are installed. True when it started."""
        # Already installed in MO2 (the same file)? Don't get it again.
        have = [j for j in self.jobs if (j.plan.entry.mod_id, j.option.file_id) in installed.get("files", {})]
        if have and self._ask(
                "installed", "Already installed",
                f"{len(have)} of the {len(self.jobs)} files are already installed in MO2 (the same file "
                "from Nexus).\n\nSkip them?"):
            if self._run_stage:
                self._run_notes.append(("already installed in MO2, not downloaded again",
                                        [j.label for j in have]))
            skip = {id(j) for j in have}
            self.jobs = [j for j in self.jobs if id(j) not in skip]
            if not self.jobs:
                self._tell("SkyrimDownloaded", "Everything ticked is already installed.")
                return
        # Room on the drives?
        short = [sp for sp in self._space_for(target, self.jobs, have=installed) if not sp.enough]
        if short and not self._ask(
                "space", "Not enough disk space",
                "Not enough disk space.\n" +
                "\n".join(f"{sp.folder}: needs about {human_size(sp.need)}, {human_size(sp.free)} free"
                          for sp in short) + "\n\nStart anyway?", icon="warning"):
            return
        self._map_job_rows()
        for row, plan in self._row_plan.items():  # show each file's progress
            self.tree.item(row, open=bool(plan.selected) and not plan.error)
        total = sum(j.option.approx_bytes or 0 for j in self.jobs) or 1
        self.progress.configure(maximum=total, value=0)
        self.new_operation()
        self._run_as = self._update_left = None     # not an update (one that broke off could be left here)
        runner = self._runner(target, self.install_var.get())
        jobs = self.jobs
        if runner.install:
            self.keep_point("Before downloading and installing")

        def work():
            runner.run(jobs)
            self.events.put(("finished", jobs))
            self._sweep(target)
        self._background(work)
        return True

    def _runner(self, target, install: bool) -> Runner:
        return Runner(self.client, target, mode=self.mode_var.get(), install=install,
                      parallel=self.settings.parallel,
                      on_event=lambda job: self.events.put(("job", job)), cancel=self.cancel,
                      organize=target.name == "Mod Organizer 2" and self.separators_var.get(),
                      listed=jobs_for(self.plans),
                      options=self._installer_options(target), redo=self._redo_now())

    def _installer_options(self, target):
        """For a run: what its install plan tells MO2's add-on about the mods' installer
        (FOMOD) options - None for Vortex and for the original way, where MO2 shows each
        mod's own window. Called with the run's jobs, off the window's thread."""
        setup = self._target_game().setup
        if setup is None or target.name != "Mod Organizer 2":
            return None
        method = self.settings.method
        listed = jobs_for(self.plans)       # the whole list, also what is installed already

        def options(jobs):
            said = [0.0]

            def progress(done, total):
                if total > 40 and time.monotonic() - said[0] > 0.5:
                    said[0] = time.monotonic()
                    self.events.put(("status", "Reading what is in your list's files, for the mods' installer "
                                     f"options: {done:,} of {total:,}"))
            try:
                downloads = target.downloads_dir()      # what is downloaded says itself what is in it
            except Exception:
                downloads = None
            return mo2addon.installer_options(method, setup, list(listed) + list(jobs), nexuscache.shared(),
                                              on_progress=progress, cancel=self.cancel, downloads=downloads,
                                              answers=review.Answers().all())
        return options

    def _installed_in_mo2(self, target) -> dict:
        if target.name != "Mod Organizer 2":
            return {}
        try:
            return target.installed()
        except Exception:
            log.exception("reading MO2's installed mods")
            return {}

    def _space_for(self, target, jobs, install: bool | None = None, have: dict | None = None) -> list:
        """Disk space for these downloads (and for installing them, with MO2). ``have``: what is
        installed, when that was read just now."""
        from .. import listcheck, oldfiles
        try:
            downloads = target.downloads_dir()
        except ManagerError:
            downloads = None
        install = self.install_var.get() if install is None else install
        mods = target.mods_dir() if hasattr(target, "mods_dir") and install else None
        have = {} if not mods else self._installed_in_mo2(target) if have is None else have
        done = {id(j.option) for j in jobs if have and oldfiles.is_installed(target, j.plan, j.option.file_id, have)}

        class _Plan:  # just the files of these jobs
            def __init__(self, opts):
                self._opts, self.error, self.skipped = opts, None, False

            def selected_options(self):
                return self._opts
        return listcheck.space_needed([_Plan([j.option for j in jobs])], downloads, mods,
                                      already=lambda o: bool(target.existing(o)), installed=lambda o: id(o) in done)

    def _map_job_rows(self) -> None:
        rows = {(id(plan), fid): row for row, (plan, fid) in self._row_option.items()}
        at = ((id(job), rows.get((id(job.plan), job.option.file_id))) for job in self.jobs)
        self._job_rows.clear()
        self._job_rows.update((job, row) for job, row in at if row)

    def install_now(self) -> None:
        """Install mods: MO2 installs the list's files that are already downloaded, in the
        list's order. Nothing is downloaded."""
        if self.busy_with_list("installing"):
            return
        if self.manager_var.get() != "mo2":
            self._tell("Install mods", "Vortex installs each download by itself (Install after download, in "
                       "step 2), so there is nothing to start here. This button is for Mod Organizer 2.")
            return
        if not self.plans:
            self._tell("SkyrimDownloaded", "Look up the mods in your list first.")
            return
        try:
            target = self._target()
        except ManagerError as err:
            self._tell("SkyrimDownloaded", str(err), error=True)
            return
        if not self._mo2_addon_ready(target):
            return
        jobs = jobs_for(self.plans)
        if self._login_needed(jobs):
            return
        here = sum(1 for job in jobs if target.existing(job.option))
        if not here:
            self._tell("Install mods", "None of your list's files are in MO2's downloads folder yet: "
                       "download them first (Start downloads).")
            return
        options = self._installer_options(target)
        windows = ("mods with installer options show their options window at the end" if options is None else
                   "installer options are chosen for you (what goes with the mods in your list and with My "
                   "setup)" + ("" if self.settings.method == "automatic" else
                               ", and where that isn't clear the mod's own options window comes at the end"))
        if not messagebox.askokcancel(
                "Install mods", f"{here:,} of your list's {len(jobs):,} files are in MO2's downloads folder.\n\n"
                "MO2 installs them now, in your list's order, puts them under separators, a few at a time. "
                f"The ones already installed are skipped; {windows}. "
                "Nothing is downloaded.\n\nOpen MO2 on your Skyrim setup and keep it open, then "
                "press OK. How far it is shows above the progress bar.", parent=self._parent()):
            return
        runner = Runner(self.client, target, mode="handoff", install=True,
                        organize=self.separators_var.get(), options=options, redo=self._redo_now())

        self.keep_point("Before installing")

        def work():
            self._sweep(target)
            try:
                runner.install_only(jobs)
            except (OSError, ManagerError) as err:
                self.events.put(("status", f"Couldn't tell MO2 what to install: {err}"))
                return
            self.events.put(("status", f"MO2 is installing the {here:,} downloaded files of your list - keep it open."))
        self.new_operation()
        self._background(work)

    def show_mo2_installing(self, force: bool = False) -> None:
        """How far MO2 is with installing, above the progress bar (its add-on reports it) - and
        when the add-on doesn't answer, what to do about it."""
        now = time.monotonic()
        if not force and now - getattr(self, "_mo2_looked", 0.0) < 3.0:
            return
        self._mo2_looked = now
        text, plan_id = "", None
        if self.manager_var.get() == "mo2":
            paths = (self.manager_var.get(),) + tuple(sorted((k, v.get().strip()) for k, v in self.path_vars.items()))
            if getattr(self, "_mo2_folder", (None, None))[0] != paths:
                try:
                    self._mo2_folder = (paths, self._target().downloads_dir())
                except (ManagerError, OSError):
                    self._mo2_folder = (paths, None)
            folder = self._mo2_folder[1]
            if folder:
                text = mo2addon.installing_line(folder)
                plan_id = (mo2addon.plan_head(folder) or {}).get("id")
                self._sweep_when_installed(folder, plan_id)
        if text != self.mo2_var.get():
            self.mo2_var.set(text)
            if text:
                self.mo2_label.pack(side="bottom", fill="x", after=self.go_row, padx=10, pady=(0, 2))
            else:
                self.mo2_label.pack_forget()
        if text.startswith("MO2 isn't installing") and getattr(self, "_mo2_warned", None) != plan_id \
                and not self._run_stage:    # (a Run isn't held up: it's said when that is over)
            self._mo2_warned = plan_id      # once for each download run
            self._later(lambda: messagebox.showwarning(
                "Install in MO2", text + ".\n\nThe downloads carry on meanwhile; "
                "MO2 installs what has arrived once it's back.", parent=self._parent()))

    def _login_needed(self, jobs) -> bool:
        """True (and says so) when MO2's separators can't be worked out without Nexus: a mod in a
        category the app doesn't know, and nobody logged in."""
        from .. import separators
        if self.client is not None or not self.separators_var.get() or all(
                j.plan.entry.section or not j.plan.mod or separators.known(j.plan.mod.category_id) for j in jobs):
            return False
        self._tell("Install mods", "Log in to Nexus first (step 1): it says which separator some of your mods go "
                   "under. Or switch off Organize under separators in step 2.", error=True)
        return True

    def _mo2_addon_ready(self, target) -> bool:
        """Installing in MO2 needs the SkyrimDownloaded add-on: offer to add it."""
        try:
            exe = target.exe()
        except ManagerError:
            messagebox.showerror("Install in MO2", "Point the tool at ModOrganizer.exe in step 2 first.",
                                 parent=self._parent())
            return False
        if mo2addon.addon_installed(exe):
            return True
        if mo2addon.addon_out_of_date(exe):
            question = ("The SkyrimDownloaded add-on in MO2 is from another version of SkyrimDownloaded. "
                        "Update it now?\n\n(MO2 has to be restarted once after updating it.)")
        else:
            question = ("Installing in MO2 is done by the SkyrimDownloaded add-on, which isn't in "
                        "MO2 yet. Add it now?\n\n(MO2 has to be restarted once after adding it.)")
        if not messagebox.askyesno("Install in MO2", question, parent=self._parent()):
            return False
        try:
            mo2addon.install_addon(exe)
        except OSError as err:
            messagebox.showerror("Install in MO2", f"Couldn't add it: {err}", parent=self._parent())
            return False
        self._manager_changed()
        messagebox.showinfo("Install in MO2", "Added. Restart Mod Organizer 2 now (close and open it), "
                            "then press Start downloads again.", parent=self._parent())
        return False

    def _refresh_jobs(self, ids: set[int]) -> None:
        for job in self.jobs:
            if id(job) not in ids:
                continue
            row = self._job_rows.get(id(job))
            if not row or not self.tree.exists(row):
                continue
            if job.state == WORKING and job.total_bytes:
                pct = 100 * job.done_bytes // max(job.total_bytes, 1)
                text = f"downloading {pct}% of {human_size(job.total_bytes)}"
                if job.speed:
                    text += f" \u00b7 {human_size(job.speed)}/s \u00b7 {human_time(job.seconds_left)} left"
            else:
                text = job.note or job.state
            self.tree.set(row, "status", text)
            if job.state in (DONE, SENT, SKIPPED):
                self.tree.item(row, tags=("done",))
            elif job.state == FAILED:
                self.tree.item(row, tags=("error",))
        done_bytes = finished = speed = left = 0
        for j in self.jobs:             # once through: this runs for every bit of progress
            state = j.state
            if state in (WORKING, QUEUED):
                left += max(0, (j.total_bytes or 0) - j.done_bytes)
            else:
                finished += 1
            if state == WORKING:
                speed += j.speed
            if state == SENT:
                done_bytes += j.option.approx_bytes or 0
            elif state != QUEUED and state != FAILED:
                done_bytes += min(j.done_bytes, j.total_bytes or j.done_bytes)
        self.progress.configure(value=done_bytes)
        status = f"{finished} of {len(self.jobs)} files"
        if speed:
            status += f" \u00b7 {human_size(speed)}/s \u00b7 about {human_time(left / speed)} left"
        self.status_var.set(status)

    def _finished(self, jobs: list[Job]) -> None:
        if jobs is self._run_over:
            self._run_over = None
            self._refresh_jobs({id(j) for j in jobs})
            self.status_var.set("Stopped. Run carries on where it left off.")
            return
        if self._run_finished(jobs):     # a Run (Automatic): retried once, then its report
            return
        if self._update_finished(jobs):
            return
        counts = summary(jobs)
        self._refresh_jobs({id(j) for j in jobs})
        text = ", ".join(f"{n} {state}" for state, n in counts.items())
        self.status_var.set("Finished: " + text)
        failed = [j for j in jobs if j.state == FAILED]
        msg = "Finished: " + text
        if failed:
            msg += "\n\nThese didn't work:\n" + "\n".join(f"• {j.label}: {j.note}" for j in failed[:15])
        if self.manager_var.get() == "mo2" and self.install_var.get() and (counts.get(DONE) or counts.get(SENT)):
            msg += ("\n\nMO2 installs them by itself as they arrive, in your list's order with its "
                    "separators, and shows a summary when the last one is in. Keep MO2 open - how far "
                    "it is shows above the progress bar.")
        elif self.manager_var.get() == "mo2" and (counts.get(DONE) or counts.get(SENT)):
            msg += ("\n\nTo install them all in your list's order: in MO2, Tools (puzzle piece) > "
                    "\"SkyrimDownloaded: install downloaded mods\"" + ("" if self.addon_btn.cget("text").endswith("\u2713")
                    else " - add it first with \"Add installer to MO2\" in step 2") + ". Or install them one by "
                    "one from MO2's Downloads tab.")
        if failed:
            if messagebox.askyesno("SkyrimDownloaded", msg + f"\n\nTry the {len(failed)} that didn't work again?",
                                   parent=self._parent()):
                self.retry_failed(failed)
            return
        messagebox.showinfo("SkyrimDownloaded", msg, parent=self._parent())

    def retry_failed(self, failed) -> None:
        """Send / download just the files that didn't work (finished ones are skipped anyway)."""
        try:
            target = self._target()
        except ManagerError as err:
            self._tell("SkyrimDownloaded", str(err), error=True)
            if self._run_stage:
                self._run_end(self._run_problem)
            return
        for job in failed:
            job.state, job.note, job.done_bytes = QUEUED, "trying again", 0
        self.new_operation()
        again = self._run_as or {}
        runner = self._runner(target, again.get("install", self.install_var.get()))

        def work():
            runner.run(failed, plan=again.get("plan", self.jobs), only=again.get("only"))
            self.events.put(("finished", self.jobs))
            self._sweep(target)
        self._background(work)

    def stop(self) -> None:
        self.stop_all()
        if self._run_stage:
            self._run_end("You pressed Stop.")
        self.status_var.set("Stopping…")

