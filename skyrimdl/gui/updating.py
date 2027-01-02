"""Update mods: newer files of the mods in the list, downloaded and installed by one button -
and clearing away the downloads they took the place of."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .. import oldfiles


MONTH = 27 * 86400      # Nexus tells in one answer which mods changed this last month (with room to spare)


def files_known_lately(plan) -> bool:
    """This mod's files were read from Nexus this last month: that one answer covers it."""
    age = nexuscache.shared().age(files_path(plan.entry.game, plan.entry.mod_id))
    return age is not None and age < MONTH


class UpdatingMixin:
    _update_left = None         # while an update runs: what it left to you, and how it installs
    _run_as = None              # {"plan": the whole list, "only": ids}: trying failed ones again keeps it

    def update_mods(self) -> None:
        """Look for newer files that fit your game, download them, and have MO2 install each
        over the version you have."""
        if self._run_stage or self.busy_with_list("updating mods"):
            return
        if not self.plans or self.client is None:
            self._tell("Update mods", "Log in first." if self.client is None else
                       "Look up the mods in your list first.")
            return
        problem = self._run_blocker()
        if problem:
            self._tell("Update mods", problem.replace("press Run again", "press Update mods again"), error=True)
            return
        target = self._target()
        if target.name == "Mod Organizer 2" and not self._mo2_addon_ready(target):
            return
        client, plans, game = self.client, list(self.plans), self.settings.game
        usable = [p for p in plans if p.mod and not p.error and not p.skipped and p.selected]
        # Longer ago than a month without a look: then the mods whose files were read before that
        # have to be asked about one by one.
        month = time.time() - self.settings.last_mod_update_check < MONTH
        self.status_var.set("Asking Nexus which of your mods have newer files\u2026")
        self.new_operation()

        def work():
            learn_links(plans, nexuscache.shared())
            old = set() if month else {id(p) for p in usable if not files_known_lately(p)}
            if len(old) < len(usable):
                updates.newer_on_nexus(usable, client.updated_mods(game, "1m"))
            todo = [p for p in usable if p.newer_files or updates.behind(p) or id(p) in old]
            self.events.put(("update-todo", (todo, not month)))
        self._background(work)

    def _update_check(self, todo, everything: bool) -> None:
        """``everything``: with these, all of the list is known up to now."""
        if self.cancel.is_set():
            return
        if not todo:
            self._update_go([], [], [], everything)
            return
        if not self._requests_ok(2 * len(todo), f"Checking {len(todo)} mods for updates"):
            self.status_var.set("Update mods: not started.")
            return
        client, game = self.client, self._target_game()
        cancel = self.new_operation()
        before = [(p, p.options) for p in todo]

        def work():
            found, errors = updates.check_updates(
                client, todo, game,
                progress=lambda d, t: self.events.put(("status", f"Update mods: checked {d} of {t} mods")))
            if not cancel.is_set():
                # A mod that was checked has a new list of files: the others keep their mark.
                done = [p for p, files in before if p.options is not files]
                self.events.put(("update-mods", (done, found, errors, everything)))
        self._background(work)

    def _update_go(self, checked, found, errors, everything: bool = False) -> None:
        """The newer files are known: take the ones that fit, download and install them."""
        for p in checked:
            p.newer_files = False
        if everything and not errors:
            self.settings.last_mod_update_check = time.time()
        go, left = updates.ready(found)
        for u in left:
            u.plan.newer_files = u.new is not None      # still marked: there is something to look at
        self.settings.newer_mod_ids = sorted({p.entry.mod_id for p in self.plans if p.newer_files})
        self._save_settings()
        notes = []
        if left:
            notes.append(f"Left to you ({len(left)}; Check for updates shows them):\n"
                         + "\n".join(f"\u2022 {u.label}" for u in left[:8])
                         + (f"\n...and {len(left) - 8} more" if len(left) > 8 else ""))
        if errors:
            notes.append("Couldn't check:\n" + "\n".join(errors[:5]))
        if not go:
            self._fill_tree()
            self.status_var.set("No updates to install.")
            self._tell("Update mods", "\n\n".join(
                ["No newer files that fit your game." if left else "Your mods are up to date." if not errors else
                 "Nothing newer for the mods that could be checked."] + notes))
            return
        updates.apply(go)
        self._fill_tree()
        new = {u.new.file_id for u in go}
        added = {u.new.file_id for u in go if u.adds}
        whole = jobs_for(self.plans)
        jobs = [j for j in whole if j.option.file_id in new]
        target = self._target()
        short = [sp for sp in self._space_for(target, jobs, install=True) if not sp.enough]
        if short and not self._ask(
                "space", "Not enough disk space", "Not enough disk space for the updates.\n" +
                "\n".join(f"{sp.folder}: needs about {human_size(sp.need)}, {human_size(sp.free)} free"
                          for sp in short) + "\n\nStart anyway?", icon="warning"):
            self.status_var.set(f"{len(go)} file(s) switched to the newer version, not downloaded.")
            return
        log.info("Update mods: %s", "; ".join(u.label for u in go))
        self.jobs = jobs
        self._map_job_rows()
        self.progress.configure(maximum=sum(j.option.approx_bytes or 0 for j in jobs) or 1, value=0)
        self.new_operation()
        runner = self._runner(target, True)     # here, not in work(): it reads the window's settings

        def work():
            install, plan, only = self._update_how(target, jobs, whole, added)
            self._run_as = {"plan": plan, "only": only, "install": install}
            self._update_left = (len({id(j.plan) for j in jobs}), notes, install, only)
            runner.install = install
            runner.run(jobs, plan=plan, only=only)
            self.events.put(("finished", jobs))
            self._sweep(target)
        self._background(work)

    def _update_how(self, target, jobs, whole, added=()):
        """(install them?, the manager's plan, which files of it). Installed mods are updated
        right away. One that isn't installed yet only has its download swapped: it is installed
        with the rest of the list. ``added``: files that go with the one you have (a hotfix), so
        they count as installed when that one is. While MO2 is still installing the list, the list stays its plan."""
        if target.name != "Mod Organizer 2":
            return True, jobs, None
        head = mo2addon.plan_head(target.downloads_dir()) or {}
        status = mo2addon.read_status(head) or {}
        if head.get("auto_install") and status.get("state") in ("installing", "waiting"):
            return True, whole, None
        installed = target.installed()

        def takes_over(job):
            fid = job.option.file_id
            files = list(job.plan.older_files(fid))
            for other in job.plan.selected if fid in added else ():
                if other != fid:
                    files += [other, *job.plan.older_files(other)]
            return any(oldfiles.is_installed(target, job.plan, old, installed) for old in files)
        now = {j.option.file_id for j in jobs if takes_over(j)}
        return (True, whole, now) if now else (False, whole, None)

    def _update_finished(self, jobs) -> bool:
        """The end of an update, in its own words. True when it was one."""
        if self._update_left is None:
            return False
        (mods, notes, install, only), self._update_left = self._update_left, None
        self._refresh_jobs({id(j) for j in jobs})
        failed = [j for j in jobs if j.state == FAILED]
        stopped = sum(1 for j in jobs if j.state == STOPPED)
        here = [j for j in jobs if j.state in (DONE, SENT, SKIPPED)]
        vortex = self.manager_var.get() != "mo2"
        lines = [f"{mods} mod{'s have' if mods != 1 else ' has'} a newer version that fits your game: "
                 f"{len(here)} of {len(jobs)} file{'s' if len(jobs) != 1 else ''} downloaded."]
        waiting = len(jobs) - len(only) if only is not None else 0 if install else len(jobs)
        if vortex:
            lines.append("Vortex installs them (it asks what to do with the version you have).")
        elif install:
            lines.append("MO2 installs each over the version you have, in its place. Keep MO2 open.")
        if waiting and not vortex:
            lines.append(f"{waiting} of them {'are' if waiting != 1 else 'is'}n't installed in MO2 yet: the newer file "
                         "is what gets installed when you press Install mods.")
        if stopped:
            lines.append(f"{stopped} stopped before the end: Update mods or Start downloads carries on.")
        self.status_var.set(f"Update mods: {len(here)} of {len(jobs)} file(s) downloaded.")
        text = "\n\n".join(lines + notes)
        if failed:
            text += "\n\nThese didn't work:\n" + "\n".join(f"\u2022 {j.label}: {j.note}" for j in failed[:15])
            if messagebox.askyesno("Update mods", text + f"\n\nTry the {len(failed)} that didn't work again?",
                                   parent=self._parent()):
                self._update_left = (mods, notes, install, only)
                self.retry_failed(failed)
            return True
        messagebox.showinfo("Update mods", text, parent=self._parent())
        return True

    # -- the downloads that were replaced ----------------------------------------------------

    def _sweep(self, target) -> None:
        """Old versions' downloads to the Recycle Bin, once their newer version is here (and
        installed, when the old one was). Off the window's thread."""
        if not self.settings.recycle_old_downloads or target.name != "Mod Organizer 2":
            return
        try:
            plans = list(self.plans)
            learn_links(plans, nexuscache.shared())
            gone = oldfiles.sweep(target, plans)
        except Exception:
            log.exception("moving old versions' downloads to the Recycle Bin")
            return
        if gone:
            self.events.put(("swept", len(gone)))

    def _swept(self, count: int) -> None:
        self.status_var.set(f"Moved {count} old version{'s' if count != 1 else ''} of your mods from the "
                            "downloads folder to the Recycle Bin.")

    def _sweep_when_installed(self, folder, plan_id) -> None:
        """MO2 has finished a plan: what it replaced can go."""
        if not plan_id or self.busy or not self.plans or getattr(self, "_swept_plan", None) == plan_id:
            return
        status = mo2addon.read_status(mo2addon.plan_head(folder) or {}) or {}
        if status.get("state") != "done":
            return
        self._swept_plan = plan_id
        try:
            target = self._target()
        except ManagerError:
            return
        threading.Thread(target=self._sweep, args=(target,), daemon=True).start()

    def _recycle_toggled(self) -> None:
        self.settings.recycle_old_downloads = self.recycle_var.get()
        self._save_settings()
