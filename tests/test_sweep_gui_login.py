"""Logging in and out: what the button in step 1 says and does. Drives the real window against
the fake Nexus server; needs tkinter and a display."""

import functools
import unittest
from unittest import mock

from tests import test_run_all as base
from tests.fake_nexus import FREE_KEY, GOOD_KEY
from tests.test_run_all import HAVE_TK

CONNECTED, LOG_IN, CANCEL = ("\u2713 Connected", "TButton"), ("Log in with Nexus", "Accent.TButton"), "Cancel"


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class LoginTests(unittest.TestCase):
    setUp, pump = base.RunAllTests.setUp, base.RunAllTests.pump

    def app(self):
        from skyrimdl.nexus import NexusClient
        for name, new in (("skyrimdl.gui.account.NexusClient", functools.partial(NexusClient, base_url=self.fake.base)),
                          ("webbrowser.open", lambda *a, **k: True)):
            patch = mock.patch(name, new)
            patch.start()
            self.addCleanup(patch.stop)
        app, root, _ = base.RunAllTests.app(self, "assisted")
        app.logout()
        return app, root

    def button(self, app):
        return app.nexus_btn.cget("text"), str(app.nexus_btn.cget("style")) or "TButton"

    def log_in(self, app, root, key=GOOD_KEY):
        app.key_var.set(key)
        app.login()
        self.assertTrue(self.pump(root, lambda: "Checking" not in app.account_var.get(), limit=10))

    def test_logged_in_says_connected_and_logged_out_offers_the_login(self):
        app, root = self.app()
        self.assertEqual(self.button(app), LOG_IN)
        root.update()
        width = app.nexus_btn.winfo_width()
        self.log_in(app, root)
        self.assertEqual(self.button(app), CONNECTED)
        self.assertLessEqual(abs(app.nexus_btn.winfo_width() - width), 4)       # the row doesn't jump
        app.logout()
        self.assertEqual(self.button(app), LOG_IN)
        self.assertEqual(app.account_var.get(), "Logged out")

    def test_the_login_of_last_time_says_connected(self):
        app, root = self.app()
        self.log_in(app, root)
        app.client = None
        app._login_refused = True
        app.login(quiet=True)                   # as on opening the app: no question to Nexus
        self.assertEqual(self.button(app), CONNECTED)

    def test_a_refused_key_offers_the_login(self):
        app, root = self.app()
        self.log_in(app, root, "no-such-key")
        self.assertIn("Login failed", app.account_var.get())
        self.assertEqual(self.button(app), LOG_IN)
        self.log_in(app, root)
        self.assertEqual(self.button(app), CONNECTED)
        self.log_in(app, root, "no-such-key")       # (also when an earlier one worked)
        self.assertEqual(self.button(app), LOG_IN)

    def test_after_no_connection_it_connects(self):
        from skyrimdl.nexus import NexusError
        app, root = self.app()
        with mock.patch("skyrimdl.nexus.NexusClient.validate", side_effect=NexusError("no internet")):
            self.log_in(app, root)
        self.assertEqual(self.button(app), LOG_IN)
        self.assertIn("trying again", app.account_var.get())
        app.login(quiet=True)
        self.assertTrue(self.pump(root, lambda: app.account_var.get().startswith("Logged in"), limit=10))
        self.assertEqual(self.button(app), CONNECTED)

    def test_cancel_with_an_account_goes_back_to_it(self):
        app, root = self.app()
        app.nexus_login()
        self.assertEqual(self.button(app)[0], CANCEL)
        app.nexus_btn.invoke()
        self.assertEqual((self.button(app), app.account_var.get()), (LOG_IN, "Not logged in"))
        self.log_in(app, root)
        who = app.account_var.get()
        self.assertTrue(who.startswith("Logged in as"))
        app.nexus_login()
        self.assertEqual(self.button(app)[0], CANCEL)
        app.nexus_btn.invoke()
        self.assertEqual((self.button(app), app.account_var.get()), (CONNECTED, who))

    def test_connected_shows_a_menu_and_starts_nothing(self):
        app, root = self.app()
        self.log_in(app, root)
        shown = []
        with mock.patch.object(app.account_menu, "tk_popup", lambda x, y, *a: shown.append((x, y))):
            app.nexus_btn.invoke()
        self.assertEqual(shown, [(app.nexus_btn.winfo_rootx(),
                                  app.nexus_btn.winfo_rooty() + app.nexus_btn.winfo_height())])
        self.assertFalse(app._watching_clipboard)
        menu = app.account_menu
        app.theme.apply("Dark")
        self.assertEqual(str(menu.cget("background")), app.theme.colors["field"])
        self.assertEqual([menu.entrycget(i, "label") for i in range(menu.index("end") + 1)],
                         ["Log in with another account", "Log out"])
        menu.invoke("Log in with another account")
        self.assertTrue(app._watching_clipboard)
        app.nexus_btn.invoke()
        menu.invoke("Log out")
        self.assertIsNone(app.client)
        self.assertEqual(self.button(app), LOG_IN)

    def test_another_account_from_the_browser(self):
        app, root = self.app()
        self.log_in(app, root)
        app.nexus_login()
        from skyrimdl.nexus import NexusClient
        client = NexusClient(FREE_KEY, base_url=self.fake.base)
        app._clipboard_login_done(FREE_KEY, client, client.validate())
        self.assertIs(app.client, client)
        self.assertEqual(self.button(app), CONNECTED)
        self.assertNotIn("Premium)", app.account_var.get())

    # -- the timers and the questions after it ------------------------------------------------

    def test_the_first_try_doesnt_end_the_second(self):
        app, root = self.app()
        with mock.patch("skyrimdl.gui.account.CLIPBOARD_WAIT_MS", 400):
            app.nexus_login()
            app.nexus_login()                       # Cancel
            with mock.patch("skyrimdl.gui.account.CLIPBOARD_WAIT_MS", 60_000):
                app.nexus_login()                   # and once more
            self.pump(root, lambda: False, limit=0.8)
        self.assertTrue(app._watching_clipboard, app.account_var.get())

    def test_my_setup_is_offered_after_this_login_too(self):
        app, root = self.app()
        app.settings.setup_done = False
        app.nexus_login()
        from skyrimdl.nexus import NexusClient
        client = NexusClient(GOOD_KEY, base_url=self.fake.base)
        app._clipboard_login_done(GOOD_KEY, client, client.validate())
        self.assertTrue(self.pump(root, lambda: self.boxes, limit=3))
        self.assertEqual(self.boxes[0][1][0], "My setup")


if __name__ == "__main__":
    unittest.main()
