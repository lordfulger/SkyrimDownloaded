"""Logging in to Nexus and the theme."""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .dialogs import ChoiceDialog, CompatDialog, UpdatesDialog


class AccountMixin:
    _clip_giveup = _clip_poll = None        # the timers of a Log in with Nexus that waits for the key

    _login_refused = False      # Nexus said no to the key

    def _connected(self) -> bool:
        return self.client is not None and not self._login_refused

    def _show_login(self) -> None:
        """What the button in step 1 says. Every way in and out of an account ends here."""
        text, style = ("Cancel", "Accent.TButton") if self._watching_clipboard else \
            ("\u2713 Connected", "TButton") if self._connected() else ("Log in with Nexus", "Accent.TButton")
        self.nexus_btn.configure(text=text, style=style)

    def _show_account(self) -> None:
        acct = self.client._account
        self.account_var.set(f"Logged in as {acct.name} ({acct.kind})" if acct else "Logged in")
        self._show_login()

    def _login_pressed(self) -> None:
        """Log in (or cancel that); once connected, a menu, so a click never starts a new login."""
        if self._watching_clipboard or not self._connected():
            self.nexus_login()
            return
        button = self.nexus_btn
        try:
            self.account_menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            self.account_menu.grab_release()

    def nexus_login(self) -> None:
        """Open Nexus's key page and log in as soon as the key is copied."""
        if self._watching_clipboard:
            self._stop_clipboard_watch("Not logged in")
            return
        webbrowser.open(API_KEY_PAGE)
        self._watching_clipboard = True
        self._clip_seen = set()
        self._show_login()
        self.account_var.set("In your browser: log in to Nexus if asked, then click Copy next to "
                             "your Personal API Key (or select it and press Ctrl+C)\u2026")
        self._clip_giveup = self.root.after(CLIPBOARD_WAIT_MS, lambda: self._stop_clipboard_watch(
            "Gave up waiting for the key - try again"))
        self._poll_clipboard()

    def _poll_clipboard(self) -> None:
        if not self._watching_clipboard:
            return
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:
            text = ""
        if text and text not in self._clip_seen and _KEY_SHAPE.match(text):
            self._clip_seen.add(text)
            self._try_clipboard_key(text)
        self._clip_poll = self.root.after(700, self._poll_clipboard)

    def _try_clipboard_key(self, key: str) -> None:
        def work():
            try:
                client = NexusClient(key, disk_cache=nexuscache.shared())
                acct = client.validate()
            except NexusError:
                return  # not a key (or not this one): keep waiting
            self.events.put(("clipboard-login", (key, client, acct)))
        threading.Thread(target=work, daemon=True).start()

    def _clipboard_login_done(self, key, client, acct) -> None:
        if not self._watching_clipboard:
            return
        self.client, self._login_refused = client, False
        self._stop_clipboard_watch("")
        self._remember_account(key, acct)
        self.key_var.set(key)
        self._save_settings()
        try:  # don't leave the key sitting on the clipboard
            self.root.clipboard_clear()
        except tk.TclError:
            pass
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        if not acct.is_premium:
            messagebox.showwarning("SkyrimDownloaded", "This account isn't Premium. Nexus only gives "
                                   "download links to tools for Premium accounts.", parent=self._parent())
        if not self.settings.setup_done:
            self.root.after(600, self._offer_setup)

    def _stop_clipboard_watch(self, message: str) -> None:
        """Stop waiting for a key. ``message`` is for when nobody is logged in."""
        self._watching_clipboard = False
        for job in (self._clip_giveup, self._clip_poll):    # or they'd end the next try early
            if job:
                self.root.after_cancel(job)
        self._clip_giveup = self._clip_poll = None
        if self._connected():
            self._show_account()
        else:
            self.account_var.set(message)
            self._show_login()

    def logout(self) -> None:
        self.client, self._login_refused = None, False
        self._stop_clipboard_watch("Logged out")
        self.key_var.set("")
        self.settings.set_api_key("")
        self.settings.account = {}
        self.settings.rate = {}
        self._save_settings()

    def _login_ok(self, key, acct) -> None:
        self._remember_account(key, acct)
        self._login_refused = False
        self._show_account()
        self._save_settings()  # keep the login now, not only when the app closes
        log.info("Logged in as %s", acct.name)
        if not self.settings.setup_done:
            self.root.after(600, self._offer_setup)

    def _login_failed(self, why: str) -> None:
        self._login_refused = True
        self.account_var.set(f"Login failed: {why}")
        self._show_login()

    def _login_retry(self, why: str) -> None:
        self.account_var.set("Couldn't reach Nexus to log in - trying again in a minute "
                             "(your key is kept)")
        if not getattr(self, "_login_retry_job", None):
            def again():
                self._login_retry_job = None
                if self.client is None and self.key_var.get().strip():
                    self.login(quiet=True)
            self._login_retry_job = self.root.after(60_000, again)

    def _theme_changed(self) -> None:
        self.theme.apply(self.theme_var.get())
        self.settings.theme = self.theme_var.get()
        self._save_settings()

    def _remember_account(self, key: str, acct) -> None:
        from dataclasses import asdict
        self.settings.account = dict(asdict(acct), key=self.settings.key_fingerprint(key))

    def _login_from_saved(self, key: str) -> bool:
        """Log in from the last login, without asking Nexus (no request used).
        The key is still checked by Nexus with the first real request."""
        from ..nexus import Account
        saved = dict(self.settings.account or {})
        if not saved or saved.pop("key", None) != self.settings.key_fingerprint(key):
            return False
        try:
            acct = Account(**saved)
        except TypeError:
            return False
        client = NexusClient(key, disk_cache=nexuscache.shared())
        client._account = acct
        rate = self.settings.rate or {}
        if rate and time.strftime("%Y-%m-%d", time.gmtime(rate.get("time", 0))) == time.strftime("%Y-%m-%d", time.gmtime()):
            client.rate.daily_remaining = rate.get("daily")
            client.rate.hourly_remaining = rate.get("hourly")
        self.client, self._login_refused = client, False
        self._show_account()
        return True

    def login(self, quiet: bool = False) -> None:
        key = self.key_var.get().strip()
        if not key:
            if not quiet:
                messagebox.showinfo("SkyrimDownloaded",
                                    "Paste your personal API key from Nexus Mods first.\n\n"
                                    "It's at the bottom of " + API_KEY_PAGE, parent=self._parent())
            return
        if quiet and self._login_from_saved(key):
            return  # no request to Nexus just for opening the app

        def work():
            try:
                client = NexusClient(key, disk_cache=nexuscache.shared())
                acct = client.validate()
            except AuthError as err:
                log.warning("Login refused: %s", err)
                self.events.put(("login-refused", str(err)))
                return
            except NexusError as err:
                # Nexus didn't answer (no internet, Nexus down, too many requests): the key may
                # be fine, so keep it and try again in a minute.
                log.warning("Couldn't reach Nexus to log in: %s", err)
                self.events.put(("login-retry", str(err)))
                return
            self.client = client
            self.events.put(("login-ok", (key, acct)))
            if not acct.is_premium and not quiet:
                self.events.put(("error", "This account isn't Premium. Nexus only gives "
                                          "download links to tools for Premium accounts."))
        self.account_var.set("Checking…")
        threading.Thread(target=work, daemon=True).start()
        self._save_settings()

