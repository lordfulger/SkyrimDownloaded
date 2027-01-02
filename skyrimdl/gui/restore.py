"""Restore points: the window that lists them and goes back to one, and the points the app
makes by itself before it has MO2 change much."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .. import restore
from ..managers.base import process_running
from ..mo2import import current_profile, profiles_dir

TITLE = "Restore points"


def _n(n: int, what: str) -> str:
    return f"{n:,} {what}{'' if n == 1 else 's'}"


class RestoreMixin:
    def _profile_now(self):
        """(where its restore points are, the MO2 profile's folder), or None without one."""
        try:
            instance = self._target().instance_dir
        except ManagerError:
            return None
        if self.manager_var.get() != "mo2" or not instance:
            return None
        name = current_profile(instance)
        profile = profiles_dir(instance) / name
        return (restore.folder_for(instance, name), profile) if name and profile.is_dir() else None

    def keep_point(self, why: str) -> None:
        """Save how things are, before something big. Never in the way of that."""
        try:
            where = self._profile_now()
            if where:
                restore.save(*where, why)
        except Exception:
            log.exception("making a restore point")

    def restore_points(self) -> None:
        where = self._profile_now()
        if where is None:
            self._tell(TITLE, "This is for a Mod Organizer 2 profile: pick MO2 and its folder in step 2 first.")
            return
        window = getattr(self, "_restore_window", None)
        if window is not None and window.winfo_exists():
            window.show(where)
            window.lift()
        else:
            self._restore_window = RestoreDialog(self.root, self, where)

    def go_back(self, point, where) -> None:
        folder, profile = where
        window = self._restore_window
        open_now = process_running("ModOrganizer.exe") is not False
        try:
            target = self._target()
            downloads = target.downloads_dir()
            plan = mo2addon.plan_head(downloads)
            status = mo2addon.read_status(plan) if plan and open_now else None
            if status is not None and status.get("state") not in ("done", "off", "stopped"):
                window.say("MO2 is still installing your list: go back once that is done (or close MO2 first).")
                return
            if not messagebox.askokcancel(
                    TITLE, f"Go back to {window.when(point)} ({point.why.lower()})?\n\nThis {window.what(point)}.\n\n"
                    "How it is now is saved first, so you can undo this. Mods stay in the version they are in now, "
                    "and nothing is deleted.", parent=window):
                return
            if open_now and not self._mo2_addon_ready(target):
                return
            restore.save(folder, profile, "Before going back", spare=point)
            if not open_now:
                restore.put_back(point, profile)
                window.show(where)
                window.say(f"{window.when(point)} is back: you'll see it when you open MO2.")
                return
            asked = mo2addon.ask_addon(downloads, [("restore", point.profile, str(restore.to_give(point, profile)))])
        except (OSError, ValueError, ManagerError) as err:
            log.warning("going back to a restore point: %s", err)
            messagebox.showerror(TITLE, f"Couldn't go back: {err}", parent=window)
            return
        window.waiting(True)
        self._wait_for_restore(downloads, asked, point, where, time.monotonic() + self.FIX_PATIENCE)

    def _wait_for_restore(self, downloads, asked, point, where, until) -> None:
        window = self._restore_window
        here = window.winfo_exists()
        answer = mo2addon.addon_did(asked)
        if answer is None and here and time.monotonic() <= until:
            self.root.after(500, lambda: self._wait_for_restore(downloads, asked, point, where, until))
            return
        if answer is None:
            mo2addon.forget_request(downloads, asked)       # not done behind your back later on
            said = ("MO2 didn't answer, so nothing was changed. Wait until it has finished what it is doing, or close "
                    "MO2, and try again.")
        elif answer["failed"]:
            said = f"MO2 couldn't do it. Is the profile \u201c{point.profile}\u201d the one that is open in MO2?"
        else:
            said = f"{window.when(point) if here else ''} is back. MO2 reads its lists again, which can take a minute."
        if here:
            window.show(where)
            window.say(said)


class RestoreDialog(tk.Toplevel):
    def __init__(self, master, app, where):
        super().__init__(master)
        self.app = app
        self.title(TITLE)
        remember_size(self, "restore", "860x520")
        self.head = ttk.Label(self, style="Title.TLabel")
        self.head.pack(anchor="w", padx=12, pady=(12, 0))
        ttk.Label(self, style="Muted.TLabel", wraplength=820, justify="left", text=(
            "The order of your mods and plugins, and which are switched on. One is saved by itself before MO2 installs, "
            f"updates or fixes something for you, and before LOOT; the last {restore.KEEP} of those are kept.")
        ).pack(anchor="w", padx=12)
        btns = ttk.Frame(self)
        btns.pack(side="bottom", fill="x", padx=12, pady=(0, 12))
        self.said = ttk.Label(self, wraplength=820, justify="left")
        self.said.pack(side="bottom", anchor="w", padx=12, pady=(0, 6))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=12, pady=8)
        self.tree = ttk.Treeview(body, columns=("why", "mods", "plugins"), selectmode="browse")
        for column, title, width in (("#0", "Saved", 210), ("why", "Why", 330), ("mods", "Mods on", 100),
                                     ("plugins", "Plugins on", 100)):
            self.tree.heading(column, text=title, anchor="w")
            self.tree.column(column, width=width, stretch=column == "why")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        AutoScroll(self.tree)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._selected())
        self.back_btn = ttk.Button(btns, text="Go back to this", style="Accent.TButton", command=self.go_back)
        self.back_btn.pack(side="left")
        self.save_btn = ttk.Button(btns, text="Save one now", command=self.save)
        self.save_btn.pack(side="left", padx=6)
        self.delete_btn = ttk.Button(btns, text="Delete", command=self.delete)
        self.delete_btn.pack(side="left")
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="right")
        self.show(where)
        if getattr(master, "_theme", None):
            master._theme.paint(self)

    @staticmethod
    def when(point) -> str:
        return time.strftime("%d %b %Y, %H:%M", time.localtime(point.when))

    def what(self, point) -> str:
        """What going back to it does, in words."""
        try:
            c = restore.changes(point, self.where[1])
        except (OSError, ValueError) as err:
            log.warning("restore point %s: %s", point.path, err)
            return "puts the order back"
        does = [text for n, text in (
            (len(c.on), f"switches {_n(len(c.on), 'mod')} on"), (len(c.off), f"switches {_n(len(c.off), 'mod')} off"),
            (len(c.plugins_on), f"switches {_n(len(c.plugins_on), 'plugin')} on"),
            (len(c.plugins_off), f"switches {_n(len(c.plugins_off), 'plugin')} off")) if n]
        text = ", ".join(does) + (" and " if does else "") + "puts the order back"
        if c.since:
            text += f". {_n(len(c.since), 'mod')} added since will be off, at the end of the list"
        if c.gone:
            text += f". {_n(len(c.gone), 'mod')} of then {'is' if len(c.gone) == 1 else 'are'} no longer in MO2"
        return text

    def show(self, where) -> None:
        self.where = where
        self.head.configure(text=f"Restore points of the profile \u201c{where[1].name}\u201d")
        self.rows: dict = {}
        self.tree.delete(*self.tree.get_children())
        for point in restore.points(where[0]):
            row = self.tree.insert("", "end", text=self.when(point),
                                   values=(point.why, f"{point.mods:,}", f"{point.plugins:,}"))
            self.rows[row] = point
        self.waiting(False)
        self.say("" if self.rows else "None yet. Save one now, or let the app do it the next time it installs.")

    def waiting(self, on: bool) -> None:
        self._waiting = on
        self._selected()
        self.save_btn.configure(state="disabled" if on else "normal")
        if on:
            self.say("Asked MO2: it does this within a few seconds\u2026")

    def say(self, text: str) -> None:
        self.said.configure(text=text)

    def selected(self):
        return next((self.rows[r] for r in self.tree.selection() if r in self.rows), None)

    def _selected(self) -> None:
        point = self.selected()
        for button in (self.back_btn, self.delete_btn):
            button.configure(state="normal" if point and not self._waiting else "disabled")
        if point and not self._waiting:
            self.say(f"Going back to this one {self.what(point)}.")

    def save(self) -> None:
        try:
            made = restore.save(*self.where, "Saved by you", own=True)
        except OSError as err:
            messagebox.showerror(TITLE, f"Couldn't save it: {err}", parent=self)
            return
        self.show(self.where)
        self.say("Saved." if made else "There are no mods in this profile to save.")

    def delete(self) -> None:
        point = self.selected()
        if point and messagebox.askokcancel(TITLE, f"Delete the restore point of {self.when(point)}? Nothing in MO2 "
                                            "changes.", parent=self):
            try:
                restore.delete(point)
            except OSError as err:
                messagebox.showerror(TITLE, f"Couldn't delete it: {err}", parent=self)
            self.show(self.where)

    def go_back(self) -> None:
        point = self.selected()
        if point:
            self.app.go_back(point, self.where)
