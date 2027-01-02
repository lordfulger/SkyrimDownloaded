"""A small client for the Nexus Mods public API (v1), using your personal API key.

Get the key from https://www.nexusmods.com/settings/api-keys (bottom of the page,
"Personal API Key"). Premium accounts can ask the API for download links
directly; free accounts can't, which is why this tool needs Premium for the
"download it here" mode.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from . import __version__

API_BASE = "https://api.nexusmods.com/v1"
# The v1 API doesn't list a mod's requirements; the v2 GraphQL API does.
REQUIREMENTS_QUERY = """
query modRequirements($modId: Int!, $gameDomainName: String!) {
  modRequirements(modId: $modId, gameDomainName: $gameDomainName) {
    dlcRequirements { gameExpansion { id name } notes }
    nexusRequirements(count: 50) {
      nodes { id gameId modId modName notes url externalRequirement }
    }
  }
}
"""
COLLECTION_QUERY = """
query collectionRevision($slug: String, $domainName: String, $revision: Int) {
  collectionRevision(slug: $slug, domainName: $domainName, revision: $revision, viewAdultContent: true) {
    revisionNumber
    collection { name slug summary game { domainName } }
    modFiles { fileId optional file { fileId modId name version mod { name } game { domainName } } }
    externalResources { name resourceUrl optional }
  }
}
"""
# The same without DLC, in case Nexus ever stops accepting that part.
REQUIREMENTS_QUERY_NO_DLC = REQUIREMENTS_QUERY.replace(
    "    dlcRequirements { gameExpansion { id name } notes }\n", "")
# Nexus's current form: requirements hang off the mod (looked up by game id).
MOD_REQUIREMENTS_QUERY = """
query modReqs($modId: ID!, $gameId: ID!) {
  mod(modId: $modId, gameId: $gameId) {
    modRequirements {
      dlcRequirements { gameExpansion { id name } notes }
      nexusRequirements(count: 50) {
        nodes { id gameId modId modName notes url externalRequirement }
      }
    }
  }
}
"""
MOD_REQUIREMENTS_QUERY_NO_DLC = MOD_REQUIREMENTS_QUERY.replace(
    "      dlcRequirements { gameExpansion { id name } notes }\n", "")
#: Nexus's numeric game ids (the v2 API needs them to look up a mod).
GAME_IDS = {"skyrimspecialedition": 1704, "skyrim": 110, "skyrimvr": 2531}
APP_NAME = "SkyrimDownloaded"
USER_AGENT = f"{APP_NAME}/{__version__} (Python; mod list downloader)"


class NexusError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status
        self.wait: float | None = None      # how long Nexus says to wait before asking again


class NotPremiumError(NexusError):
    pass


class AuthError(NexusError):
    pass


class StoppedError(NexusError):
    """The user pressed Stop."""


class UnreachableError(NexusError):
    """No answer from Nexus at all (no connection, a time-out)."""


@dataclass
class Account:
    user_id: int
    name: str
    is_premium: bool
    is_supporter: bool
    profile_url: str = ""

    @property
    def kind(self) -> str:
        if self.is_premium:
            return "Premium"
        if self.is_supporter:
            return "Supporter"
        return "Free"


@dataclass
class RateLimit:
    daily_remaining: int | None = None
    hourly_remaining: int | None = None
    daily_limit: int | None = None
    hourly_limit: int | None = None

    def update(self, headers) -> None:
        def num(name):
            value = headers.get(name)
            try:
                return int(value) if value is not None else None
            except ValueError:
                return None
        for attr, name in (
            ("daily_remaining", "X-RL-Daily-Remaining"),
            ("hourly_remaining", "X-RL-Hourly-Remaining"),
            ("daily_limit", "X-RL-Daily-Limit"),
            ("hourly_limit", "X-RL-Hourly-Limit"),
        ):
            value = num(name)
            if value is not None:
                setattr(self, attr, value)

    def describe(self) -> str:
        if self.daily_remaining is None and self.hourly_remaining is None:
            return "unknown"
        return f"{self.daily_remaining} left today, {self.hourly_remaining} left this hour"


@dataclass
class Requirement:
    mod_id: int | None
    name: str
    url: str
    notes: str = ""
    external: bool = False   # not on Nexus (e.g. a download from another site)
    dlc: bool = False        # game content: a DLC or Creation Club / Creations item


@dataclass
class ModInfo:
    game: str
    mod_id: int
    name: str
    version: str = ""
    author: str = ""
    summary: str = ""
    available: bool = True
    status: str = "published"
    adult: bool = False
    picture_url: str = ""
    category_id: int | None = None
    raw: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, game: str, data: dict) -> "ModInfo":
        return cls(
            game=game,
            mod_id=int(data.get("mod_id") or 0),
            name=data.get("name") or f"Mod {data.get('mod_id')}",
            version=str(data.get("version") or ""),
            author=data.get("author") or data.get("uploaded_by") or "",
            summary=data.get("summary") or "",
            available=bool(data.get("available", True)),
            status=data.get("status") or "published",
            adult=bool(data.get("contains_adult_content", False)),
            picture_url=data.get("picture_url") or "",
            category_id=data.get("category_id"),
            raw=data,
        )


def files_path(game: str, mod_id: int) -> str:
    return f"/games/{game}/mods/{int(mod_id)}/files.json"


def file_links(file_updates) -> dict[int, int]:
    """Nexus's record of which file replaced which: {old file id: newer file id}."""
    links = {}
    for u in file_updates or ():
        try:
            links[int(u["old_file_id"])] = int(u["new_file_id"])
        except (KeyError, TypeError, ValueError):
            continue
    return forward_links(links)


def forward_links(links: dict[int, int]) -> dict[int, int]:
    """These links, each from the older file to the newer. Some are the wrong way round on Nexus:
    the current file "replaced" by one uploaded before it and archived since. Nexus numbers its
    files as they are uploaded, so the higher number is the newer one."""
    out = {old: new for old, new in links.items() if old < new}
    for old, new in links.items():
        if new < old:
            out.setdefault(new, old)
    return out


class NexusClient:
    def __init__(self, api_key: str, *, base_url: str = API_BASE, timeout: float = 30.0,
                 max_retries: int = 4, disk_cache=None, refresh: bool = False):
        """``disk_cache`` (a nexuscache.DiskCache) keeps answers between runs; with
        ``refresh`` everything is asked once more, whatever is known (and saved again)."""
        if not api_key or not api_key.strip():
            raise AuthError("No Nexus API key. Paste your personal API key first.")
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.graphql_url = re.sub(r"/v1$", "", self.base_url) + "/v2/graphql"
        self.timeout = timeout
        self.max_retries = max_retries
        self._out_until = 0.0  # no requests left: until when to stop asking
        self.rate = RateLimit()
        self._cache: dict[str, object] = {}
        self._lock = threading.Lock()
        self._account: Account | None = None
        self._v2_down_until = 0.0   # no answers about requirements: until when not to wait for one
        self.disk_cache = disk_cache
        self._renewed: set[str] = set()     # asked again since ``refresh`` was switched on
        self._old_reqs: set[str] = set()    # requirements to ask again: their mod was refreshed
        self.refresh = refresh
        self.requests_made = 0    # v1 API requests sent (these count against the limit)
        self.requests_saved = 0   # answered from what was saved earlier
        self.cancel = None        # a threading.Event: when set, requests stop ("Stop" button)

    @property
    def refresh(self) -> bool:
        return self._refresh

    @refresh.setter
    def refresh(self, on: bool) -> None:
        self._refresh = bool(on)
        self._renewed = set()

    def _may_reuse(self, key: str) -> bool:
        return not self._refresh or key in self._renewed

    # -- plumbing ---------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {
            "apikey": self.api_key,
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "Application-Name": APP_NAME,
            "Application-Version": __version__,
            "Protocol-Version": "1.0.0",
        }

    def _get(self, path: str, params: dict | None = None, *, cache: bool = True, form: dict | None = None,
             fresh: bool = False):
        """GET (or POST ``form``) a Nexus API path; JSON back. ``fresh``: asked whatever is known
        already, which is only replaced once there is an answer."""
        if form is not None:
            cache = False
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        if cache and not fresh and self._may_reuse(url):
            with self._lock:
                if url in self._cache:
                    self.requests_saved += 1
                    return self._cache[url]
            if self.disk_cache is not None and not params:
                data = self.disk_cache.get(path)
                if data is not None:
                    with self._lock:
                        self._cache[url] = data
                        self.requests_saved += 1
                    return data
        if time.time() < self._out_until:  # the allowance is used up: don't wait on every mod
            raise NexusError("Out of Nexus API requests for now (" + self.rate.describe()
                             + "). Try again in an hour.", 429)
        attempt = 0
        while True:
            attempt += 1
            self._check_stop()
            if form is not None:
                headers = dict(self._headers(), **{"Content-Type": "application/x-www-form-urlencoded"})
                req = urllib.request.Request(url, headers=headers, method="POST",
                                             data=urllib.parse.urlencode(form).encode())
            else:
                req = urllib.request.Request(url, headers=self._headers())
            with self._lock:
                self.requests_made += 1
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    self.rate.update(resp.headers)
                    body = resp.read()
                data = json.loads(body.decode("utf-8") or "null")
                if cache:
                    with self._lock:
                        self._cache[url] = data
                        self._renewed.add(url)
                    if self.disk_cache is not None and not params:
                        self.disk_cache.put(path, data)
                return data
            except urllib.error.HTTPError as err:
                self.rate.update(err.headers or {})
                message = _error_message(err)
                if err.code == 401:
                    raise AuthError("Nexus says the API key isn't valid. " + message, 401) from None
                if err.code == 429:
                    used_up = self.rate.daily_remaining == 0 and self.rate.hourly_remaining == 0
                    if used_up or attempt > self.max_retries:
                        if used_up:
                            self._out_until = time.time() + 300  # look again in 5 minutes
                        raise NexusError(
                            "Out of Nexus API requests for now (" + self.rate.describe()
                            + "). Try again in an hour.", 429) from None
                    self._wait(_retry_after(err, attempt))
                    continue
                if err.code >= 500 and attempt <= self.max_retries:
                    self._wait(2 ** attempt)
                    continue
                if cache and err.code in (404, 410):    # that is an answer too: it's gone
                    self._forget(path)
                raise NexusError(f"Nexus API {err.code}: {message}", err.code) from None
            except (urllib.error.URLError, socket.timeout, ConnectionError, TimeoutError,
                    http.client.HTTPException, json.JSONDecodeError) as err:
                if attempt <= self.max_retries:
                    self._wait(2 ** attempt)
                    continue
                reason = getattr(err, "reason", err)
                raise NexusError(f"Can't reach Nexus Mods: {reason}") from None

    def _check_stop(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise StoppedError("stopped")

    def _wait(self, seconds: float) -> None:
        """Wait before retrying - but not if Stop is pressed meanwhile."""
        if self.cancel is not None:
            if self.cancel.wait(seconds):
                raise StoppedError("stopped")
        else:
            time.sleep(seconds)

    def _forget(self, path: str) -> None:
        with self._lock:
            self._cache.pop(self.base_url + path, None)
        if self.disk_cache is not None:
            self.disk_cache.forget(path)

    def is_saved(self, game: str, mod_id: int) -> bool:
        """Is this mod's page and Files tab saved from an earlier lookup (so free to look up)?"""
        if self.disk_cache is None or self.refresh:
            return False
        return (self.disk_cache.has(f"/games/{game}/mods/{int(mod_id)}.json")
                and self.disk_cache.has(f"/games/{game}/mods/{int(mod_id)}/files.json"))

    def estimate_lookup(self, keys: list[tuple[str, int]]) -> int:
        """About how many API requests looking these mods up will use."""
        return sum(0 if self.is_saved(g, m) else 2 for g, m in keys)

    # -- endpoints --------------------------------------------------------

    def validate(self) -> Account:
        data = self._get("/users/validate.json", cache=False)
        self._account = Account(
            user_id=int(data.get("user_id") or 0),
            name=data.get("name") or "?",
            is_premium=bool(data.get("is_premium")),
            is_supporter=bool(data.get("is_supporter")),
            profile_url=data.get("profile_url") or "",
        )
        return self._account

    @property
    def account(self) -> Account:
        return self._account or self.validate()

    def mod(self, game: str, mod_id: int, *, fresh: bool = False) -> ModInfo:
        path = f"/games/{game}/mods/{int(mod_id)}.json"
        if not self._may_reuse(self.base_url + path):
            self._old_reqs.add(f"req:{game}/{mod_id}")
        return ModInfo.from_api(game, self._get(path, fresh=fresh))

    def categories(self, game: str) -> dict[int, str]:
        """{category id: name} for a game's mods (one request, then saved)."""
        data = self._get(f"/games/{game}.json") or {}
        return {int(c["category_id"]): str(c.get("name") or "") for c in data.get("categories") or []
                if c.get("category_id") is not None}

    def updated_mods(self, game: str, period: str = "1w") -> list[dict]:
        """Mods updated in the last day / week / month ("1d", "1w", "1m"): one request for
        the whole game - [{"mod_id", "latest_file_update", "latest_mod_activity"}]."""
        data = self._get(f"/games/{game}/mods/updated.json", {"period": period}, cache=False)
        return list(data or [])

    def track(self, game: str, mod_id: int) -> None:
        """Track a mod on Nexus (the site then tells you about its updates)."""
        self._get("/user/tracked_mods.json", {"domain_name": game}, form={"mod_id": int(mod_id)})

    def endorse(self, game: str, mod_id: int, version: str = "") -> None:
        self._get(f"/games/{game}/mods/{int(mod_id)}/endorse.json", form={"version": version or ""})

    def files(self, game: str, mod_id: int) -> list[dict]:
        return self.files_and_updates(game, mod_id)[0]

    def files_and_updates(self, game: str, mod_id: int, *, fresh: bool = False) -> tuple[list[dict], list[dict]]:
        """The Files tab, plus Nexus's record of which file replaced which
        (``file_updates``: old_file_id -> new_file_id)."""
        data = self._get(files_path(game, mod_id), fresh=fresh) or {}
        return list(data.get("files") or []), list(data.get("file_updates") or [])

    def download_links(self, game: str, mod_id: int, file_id: int, *,
                       key: str | None = None, expires: int | None = None) -> list[str]:
        """Return CDN URLs for a file, best first.

        Premium accounts need no ``key``/``expires``. Those come from an
        ``nxm://`` link made by clicking "Mod manager download" on the site.
        """
        try:
            data = self._get(
                f"/games/{game}/mods/{int(mod_id)}/files/{int(file_id)}/download_link.json",
                {"key": key, "expires": expires} if key else None, cache=False)
        except NexusError as err:
            if err.status == 403:
                raise NotPremiumError(
                    "Nexus only gives download links to Premium accounts (or to links "
                    "you click on the site). Check your key belongs to your Premium account.",
                    403) from None
            if err.status == 404:
                raise NexusError("That file is gone from Nexus (deleted or hidden).", 404) from None
            raise
        urls = []
        for item in data or []:
            uri = item.get("URI") if isinstance(item, dict) else None
            if uri:
                urls.append(_safe_url(uri))
        if not urls:
            raise NexusError("Nexus returned no download link for that file.")
        return urls


    def requirements(self, game: str, mod_id: int) -> list[Requirement] | None:
        """The mod's "Requirements" list (other mods, and DLC / Creations), or None
        if Nexus couldn't say."""
        cache_key = f"req:{game}/{mod_id}"
        if cache_key not in self._old_reqs and self._may_reuse(cache_key):
            with self._lock:
                if cache_key in self._cache:
                    return self._cache[cache_key]
            if self.disk_cache is not None:
                saved = self.disk_cache.get(cache_key)
                if saved is not None:
                    out = [Requirement(**r) for r in saved]
                    with self._lock:
                        self._cache[cache_key] = out
                    return out
        if self.cancel is not None and self.cancel.is_set():
            return None
        attempts = []
        if game in GAME_IDS:
            ids = {"modId": str(int(mod_id)), "gameId": str(GAME_IDS[game])}
            attempts += [(MOD_REQUIREMENTS_QUERY, ids, "mod"), (MOD_REQUIREMENTS_QUERY_NO_DLC, ids, "mod")]
        old = {"modId": int(mod_id), "gameDomainName": game}  # the older form of the API
        attempts += [(REQUIREMENTS_QUERY, old, "modRequirements"), (REQUIREMENTS_QUERY_NO_DLC, old, "modRequirements")]
        try:
            data = self._ask_requirements(attempts)
        except StoppedError:
            return None
        if data is None:
            return None
        out = []
        for node in ((data.get("nexusRequirements") or {}).get("nodes") or []):
            try:
                mid = node.get("modId")
                url = node.get("url") or ""
                external = bool(node.get("externalRequirement"))
                if mid in (None, "", 0, "0"):
                    # An "outside" requirement that's really a Nexus mod page: treat it as that mod.
                    m = re.search(r"nexusmods\.com/" + re.escape(game) + r"/mods/(\d+)", url)
                    if m:
                        mid, external = m.group(1), False
                out.append(Requirement(
                    mod_id=int(mid) if mid not in (None, "", 0, "0") else None,
                    name=node.get("modName") or "?",
                    url=url,
                    notes=node.get("notes") or "",
                    external=external,
                ))
            except (TypeError, ValueError, AttributeError):
                continue
        for node in data.get("dlcRequirements") or []:
            try:
                name = ((node.get("gameExpansion") or {}).get("name") or "").strip()
            except AttributeError:
                continue
            if name:
                out.append(Requirement(mod_id=None, name=name, url="", notes=node.get("notes") or "",
                                       external=True, dlc=True))
        with self._lock:
            self._cache[cache_key] = out
            self._renewed.add(cache_key)
            self._old_reqs.discard(cache_key)
        if self.disk_cache is not None:
            from dataclasses import asdict
            self.disk_cache.put(cache_key, [asdict(r) for r in out])
        return out

    def _ask_requirements(self, forms) -> dict | None:
        """The answer to the first of these forms of the question that Nexus takes. When it is
        busy or out of reach, it is asked again a little later - not for each mod of a long list."""
        tries = 0
        while True:
            tries += 1
            busy = None
            for query, variables, field_name in forms:
                try:
                    data = self._graphql(query, variables, field_name, raise_errors=True)
                except StoppedError:
                    raise
                except NexusError as err:
                    if err.status == 429 or isinstance(err, UnreachableError):
                        busy = err
                        break           # (asking in other words doesn't help)
                    if (err.status or 0) >= 500:
                        busy = err
                    continue
                if data is not None and field_name == "mod":
                    data = data.get("modRequirements") if isinstance(data.get("modRequirements"), dict) else None
                if data is not None:
                    return data
            if busy is None or time.time() < self._v2_down_until:
                return None
            if tries > (3 if busy.status == 429 else 1):
                self._v2_down_until = time.time() + 120
                return None
            self._wait(2.0 if busy.wait is None else busy.wait)

    def collection(self, slug: str, game: str | None = None, revision: int | None = None) -> dict:
        """A Nexus Collection's mod files (latest published revision unless one is given)."""
        data = self._graphql(COLLECTION_QUERY, {"slug": slug, "domainName": game, "revision": revision},
                             "collectionRevision", raise_errors=True)
        if not data:
            raise NexusError("Nexus didn't return that collection.")
        return data

    def _graphql(self, query: str, variables: dict, field: str, raise_errors: bool = False):
        """One field of a v2 answer, or None if the query failed."""
        self._check_stop()
        body = json.dumps({"query": query, "variables": variables}).encode()
        headers = dict(self._headers(), **{"Content-Type": "application/json"})
        req = urllib.request.Request(self.graphql_url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            if raise_errors:
                failed = NexusError(f"Nexus API {err.code}: {_error_message(err)}", err.code)
                failed.wait = _retry_after(err, 1) if err.code == 429 else None
                raise failed from None
            return None
        except Exception as err:
            if raise_errors:
                raise UnreachableError(f"Can't reach Nexus Mods: {err}") from None
            return None
        result = (data.get("data") or {}).get(field)
        if not isinstance(result, dict) and raise_errors and data.get("errors"):
            message = "; ".join(str(e.get("message")) for e in data["errors"][:3])
            raise NexusError(f"Nexus: {message}", 404 if "not found" in message.lower() else None)
        return result if isinstance(result, dict) else None


def _error_message(err: urllib.error.HTTPError) -> str:
    try:
        body = err.read().decode("utf-8", "replace")
        data = json.loads(body)
        if isinstance(data, dict):
            return str(data.get("message") or data.get("error") or body)[:300]
        return body[:300]
    except Exception:
        return err.reason if isinstance(err.reason, str) else str(err.code)


def _retry_after(err: urllib.error.HTTPError, attempt: int) -> float:
    value = (err.headers or {}).get("Retry-After")
    try:
        return min(float(value), 120.0)
    except (TypeError, ValueError):
        return min(5.0 * attempt, 60.0)


def _safe_url(uri: str) -> str:
    """CDN links sometimes contain spaces or non-ASCII file names."""
    parts = urllib.parse.urlsplit(uri)
    path = urllib.parse.quote(parts.path, safe="/%~!$&'()*+,;=:@")
    query = urllib.parse.quote(parts.query, safe="=&%~!$'()*+,;:@/?")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))
