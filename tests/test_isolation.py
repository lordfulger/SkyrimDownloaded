"""The tests must never read or write the real app's settings, session, cache or log.

Running the suite on a PC where SkyrimDownloaded is in use once overwrote its settings and
saved session with test data (on Windows, where only the Linux folders were redirected)."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import tests
from skyrimdl import config, logs, nexuscache


class IsolationTests(unittest.TestCase):
    def inside(self, path):
        sandbox = Path(tests.SANDBOX).resolve()
        self.assertIn(sandbox, Path(path).resolve().parents, f"{path} is outside the test sandbox {sandbox}")

    def test_app_data_is_in_the_sandbox_here(self):
        for path in (config.config_dir(), nexuscache.cache_dir(), logs.log_path()):
            self.inside(path)

    def test_app_data_is_in_the_sandbox_on_windows_and_elsewhere(self):
        for platform in ("win32", "linux", "darwin"):
            with mock.patch.object(sys, "platform", platform):
                for path in (config.config_dir(), nexuscache.cache_dir(), logs.log_path()):
                    self.inside(path)

    def test_the_real_folders_are_not_in_the_environment(self):
        for var in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
            self.inside(os.environ[var])


if __name__ == "__main__":
    unittest.main()
