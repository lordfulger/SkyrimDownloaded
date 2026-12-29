"""Keep the tests away from the real app: its settings, saved session, cache and log.

Every folder the app keeps its own data in comes from one of these environment variables,
so they are pointed at a throwaway folder before any test (or the app) is imported. Without
this, running the suite on a PC where SkyrimDownloaded is in use overwrote its settings."""
import atexit
import os
import shutil
import tempfile

SANDBOX = tempfile.mkdtemp(prefix="skyrimdl-tests-")
atexit.register(shutil.rmtree, SANDBOX, ignore_errors=True)

for _var, _sub in (("APPDATA", "roaming"), ("LOCALAPPDATA", "local"),
                   ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache")):
    os.environ[_var] = os.path.join(SANDBOX, _sub)
    os.makedirs(os.environ[_var], exist_ok=True)
