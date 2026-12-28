# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Community metadata providers: one-file providers kept in a separate repository and
installed from Settings > Metadata instead of being shipped with CWA.

The repository publishes ``index.json``::

    {"schema": 1, "providers": [{
        "id": "bokkilden", "name": "Bokkilden", "description": "...",
        "languages": ["nb"], "regions": ["NO"], "author": "...", "homepage": "...",
        "version": "1.0.0", "api_version": 1, "min_cwa": "5.0.0",
        "url": "https://raw.githubusercontent.com/<owner>/<repo>/<commit>/providers/bokkilden/provider.py",
        "sha256": "...", "broken": false, "broken_reason": ""}]}

Installing downloads the file from ``url`` (which must live in the same repository as
the index), checks its sha256 against the index, checks it compiles, and writes it to
``<config>/metadata_providers/<id>.py``. ``installed.json`` in that folder records what
came from where. Every web worker and the job worker reload their provider list when the
"metadata_providers" generation counter moves (cps/search_metadata.py).

A provider runs inside CWA with the app's own rights, like a calibre plugin: only files
reviewed in the community repository can be installed, pinned by commit and hash.
"""

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from urllib.parse import urlparse

from .. import logger

log = logger.create()

DEFAULT_INDEX_URL = "https://raw.githubusercontent.com/crocodilestick/cwa-metadata-providers/main/index.json"
GENERATION = "metadata_providers"
INDEX_SCHEMA = 1
MANIFEST = "installed.json"
MAX_FILE_BYTES = 256 * 1024
MAX_INDEX_BYTES = 2 * 1024 * 1024
INDEX_TTL = 600  # seconds an index fetch is reused
INDEX_COPY = "index-cache.json"  # last good index, so a cold start shows the list at once
ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

_lock = threading.Lock()
_index_cache = {}  # url -> (fetched_at, data)
_refreshing = set()  # urls with a background fetch running


class ProviderError(Exception):
    """A problem to show the admin as is."""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status


def index_url():
    return (os.environ.get("CWA_PROVIDER_INDEX_URL") or DEFAULT_INDEX_URL).strip()


def providers_dir():
    env = os.environ.get("CWA_METADATA_PROVIDERS_DIR")
    if env:
        return env
    from .. import paths
    return paths.config_path("metadata_providers")


def builtin_ids():
    """Module names of the providers shipped in cps/metadata_provider."""
    from .. import constants
    folder = os.path.join(constants.BASE_DIR, "cps", "metadata_provider")
    try:
        return {f[:-3] for f in os.listdir(folder) if f.endswith(".py") and f != "__init__.py"}
    except OSError:
        return set()


def api_version():
    from .Metadata import METADATA_API_VERSION
    return METADATA_API_VERSION


def _version_tuple(text):
    parts = [int(x) for x in re.findall(r"\d+", str(text or ""))[:3]]
    return tuple(parts + [0] * (3 - len(parts)))


def running_version():
    try:
        from .. import constants
        return str(constants.INSTALLED_VERSION or "")
    except Exception:
        return ""


def cwa_too_old(min_cwa, running=None):
    """True when the running CWA is older than min_cwa. A dev build (v0.0.0 or no
    version) counts as new enough."""
    running = running_version() if running is None else running
    have = _version_tuple(running)
    if have == (0, 0, 0):
        return False
    return have < _version_tuple(min_cwa)


def _allowed_prefix(url):
    """Files may only come from the repository the index lives in."""
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if parsed.hostname == "raw.githubusercontent.com" and len(parts) >= 2:
        return f"{parsed.scheme}://{parsed.netloc}/{parts[0]}/{parts[1]}/"
    return f"{parsed.scheme}://{parsed.netloc}/"


def _check_url(url, index):
    parsed = urlparse(url or "")
    if parsed.scheme != "https" and parsed.hostname not in _LOCAL_HOSTS:
        raise ProviderError("bad_url", "Provider files must be downloaded over https")
    if not url.startswith(_allowed_prefix(index)):
        raise ProviderError("bad_url", "Provider file is not in the community repository")


def _fetch(url, limit):
    import requests
    response = requests.get(url, timeout=(5, 20), stream=True,
                            headers={"User-Agent": "calibre-web-automated"})
    response.raise_for_status()
    data = b""
    for chunk in response.iter_content(65536):
        data += chunk
        if len(data) > limit:
            raise ProviderError("too_large", "Download is larger than expected")
    return data


def _valid_entry(entry):
    if not isinstance(entry, dict):
        return False
    if not isinstance(entry.get("id"), str) or not ID_RE.match(entry["id"]):
        return False
    if not isinstance(entry.get("url"), str) or not isinstance(entry.get("sha256"), str):
        return False
    return bool(re.fullmatch(r"[0-9a-f]{64}", entry["sha256"].lower()))


def _copy_path():
    return os.path.join(providers_dir(), INDEX_COPY)


def _read_copy(url):
    """The index saved by the last good fetch of url, or None."""
    try:
        with open(_copy_path(), "r", encoding="utf-8") as fh:
            saved = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(saved, dict) or saved.get("url") != url or not isinstance(saved.get("index"), dict):
        return None
    providers = saved["index"].get("providers")
    return {"providers": [e for e in providers if _valid_entry(e)]} if isinstance(providers, list) else None


def _write_copy(url, result):
    folder = providers_dir()
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".index-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"url": url, "index": result}, fh)
        os.replace(tmp, _copy_path())
    except OSError as exc:
        log.debug("Could not save the community provider index: %s", exc)


def forget_index():
    """Drop the cached index, in memory and on disk: the next read fetches it again."""
    with _lock:
        _index_cache.clear()
    try:
        os.remove(_copy_path())
    except OSError:
        pass


def _download_index(url):
    try:
        raw = _fetch(url, MAX_INDEX_BYTES)
        data = json.loads(raw.decode("utf-8"))
    except ProviderError:
        raise
    except Exception as exc:
        log.warning("Could not read the community provider index %s: %s", url, exc)
        raise ProviderError("index_unavailable", "Couldn't reach the community provider list. Try again later.", 502)
    if not isinstance(data, dict) or int(data.get("schema") or 0) != INDEX_SCHEMA:
        raise ProviderError("index_schema", "The community provider list has a format this CWA doesn't know. Update CWA.", 502)
    result = {"providers": [e for e in data.get("providers") or [] if _valid_entry(e)]}
    with _lock:
        _index_cache[url] = (time.monotonic(), result)
    _write_copy(url, result)
    return result


def _refresh_in_background(url):
    with _lock:
        if url in _refreshing:
            return
        _refreshing.add(url)

    def run():
        try:
            _download_index(url)
        except ProviderError:
            pass  # already logged; the saved copy stays in use
        finally:
            with _lock:
                _refreshing.discard(url)
    threading.Thread(target=run, name="community-index", daemon=True).start()


def fetch_index(force=False, stale_ok=False):
    """The community index as {"providers": [...]}; entries that don't validate are left
    out. Raises ProviderError when it can't be read.

    With stale_ok, an index older than INDEX_TTL (or the copy saved on disk by an earlier
    run) is returned at once and a fresh one is fetched in the background, so opening
    the settings page never waits on GitHub once the list was read before."""
    url = index_url()
    now = time.monotonic()
    with _lock:
        cached = _index_cache.get(url)
    if cached and not force and now - cached[0] < INDEX_TTL:
        return cached[1]
    if stale_ok and not force:
        stale = cached[1] if cached else _read_copy(url)
        if stale is not None:
            if not cached:
                with _lock:
                    # counts as old: the background fetch below replaces it
                    _index_cache.setdefault(url, (now - INDEX_TTL, stale))
            _refresh_in_background(url)
            return stale
    return _download_index(url)


def read_manifest():
    try:
        with open(os.path.join(providers_dir(), MANIFEST), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_atomic(path, data):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_manifest(manifest):
    _write_atomic(os.path.join(providers_dir(), MANIFEST),
                  json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"))


def installed_files():
    """{id: path} of every provider file in the community folder, whether or not the
    manifest knows it (an admin may drop one in by hand)."""
    folder = providers_dir()
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return {}
    out = {}
    for name in names:
        stem = name[:-3]
        if name.endswith(".py") and ID_RE.match(stem):
            out[stem] = os.path.join(folder, name)
    return out


def _notify():
    from . import generation
    generation.bump(GENERATION)


def install(provider_id):
    """Download, verify and install one provider from the index. Returns its manifest row."""
    if not isinstance(provider_id, str) or not ID_RE.match(provider_id):
        raise ProviderError("invalid_id", "Unknown provider")
    if provider_id in builtin_ids():
        raise ProviderError("conflict", "A built-in provider already has this name", 409)
    entry = next((e for e in fetch_index(force=True)["providers"] if e["id"] == provider_id), None)
    if entry is None:
        raise ProviderError("not_found", "This provider isn't in the community list", 404)
    if entry.get("retired"):
        raise ProviderError("retired", str(entry["retired"]), 409)
    if entry.get("broken"):
        raise ProviderError("broken", f"Marked broken in the community list: {entry.get('broken_reason') or 'no reason given'}", 409)
    if int(entry.get("api_version") or 1) != api_version():
        raise ProviderError("incompatible", "This provider was written for a different CWA provider interface", 409)
    if cwa_too_old(entry.get("min_cwa")):
        raise ProviderError("incompatible", f"Needs CWA {entry.get('min_cwa')} or newer", 409)
    _check_url(entry["url"], index_url())
    try:
        data = _fetch(entry["url"], MAX_FILE_BYTES)
    except ProviderError:
        raise
    except Exception as exc:
        log.warning("Could not download provider %s: %s", provider_id, exc)
        raise ProviderError("download_failed", "Couldn't download the provider. Try again later.", 502)
    digest = hashlib.sha256(data).hexdigest()
    if digest != entry["sha256"].lower():
        raise ProviderError("hash_mismatch", "The downloaded file doesn't match the community list; nothing was installed", 502)
    try:
        compile(data, f"{provider_id}.py", "exec")
    except SyntaxError as exc:
        raise ProviderError("invalid_file", f"The provider file doesn't compile: {exc}", 502)
    with _lock:
        _write_atomic(os.path.join(providers_dir(), f"{provider_id}.py"), data)
        manifest = read_manifest()
        row = {"version": str(entry.get("version") or ""), "sha256": digest, "url": entry["url"],
               "name": str(entry.get("name") or provider_id), "installed_at": int(time.time())}
        manifest[provider_id] = row
        _write_manifest(manifest)
    log.info("Installed community metadata provider %s %s", provider_id, row["version"])
    _notify()
    return row


def remove(provider_id):
    if not isinstance(provider_id, str) or not ID_RE.match(provider_id):
        raise ProviderError("invalid_id", "Unknown provider")
    path = os.path.join(providers_dir(), f"{provider_id}.py")
    with _lock:
        manifest = read_manifest()
        if not os.path.exists(path) and provider_id not in manifest:
            raise ProviderError("not_found", "This provider isn't installed", 404)
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        manifest.pop(provider_id, None)
        _write_manifest(manifest)
    log.info("Removed community metadata provider %s", provider_id)
    _notify()


def overview(force=False):
    """What the settings card shows: the index merged with what is installed."""
    manifest = read_manifest()
    files = installed_files()
    error = None
    try:
        entries = fetch_index(force=force, stale_ok=True)["providers"]
    except ProviderError as exc:
        entries, error = [], str(exc)
    builtins = builtin_ids()
    rows = []
    seen = set()
    for e in entries:
        pid = e["id"]
        seen.add(pid)
        mine = manifest.get(pid)
        installed = pid in files
        retired = str(e.get("retired") or "")
        if retired and not installed:
            continue  # its job moved into CWA itself; nothing to offer
        version = str(e.get("version") or "")
        incompatible = None
        if int(e.get("api_version") or 1) != api_version():
            incompatible = "Written for a different provider interface"
        elif cwa_too_old(e.get("min_cwa")):
            incompatible = f"Needs CWA {e.get('min_cwa')} or newer"
        elif pid in builtins:
            incompatible = "Same name as a built-in provider"
        rows.append({
            "id": pid, "name": str(e.get("name") or pid), "description": str(e.get("description") or ""),
            "languages": list(e.get("languages") or []), "regions": list(e.get("regions") or []),
            "author": str(e.get("author") or ""), "homepage": str(e.get("homepage") or ""),
            "version": version, "installed": installed,
            "installed_version": (mine or {}).get("version") if installed else None,
            "update_available": bool(installed and mine and mine.get("sha256") != e["sha256"].lower()),
            "broken": bool(e.get("broken")), "broken_reason": str(e.get("broken_reason") or ""),
            # why it is no longer needed (e.g. CWA does this itself now); not an error
            "retired": retired,
            "incompatible": incompatible, "listed": True,
        })
    for pid in files:
        if pid in seen:
            continue
        mine = manifest.get(pid) or {}
        rows.append({
            "id": pid, "name": str(mine.get("name") or pid), "description": "", "languages": [], "regions": [],
            "author": "", "homepage": "", "version": mine.get("version") or "", "installed": True,
            "installed_version": mine.get("version") or None, "update_available": False,
            "broken": False, "broken_reason": "", "retired": "", "incompatible": None,
            # installed by hand, or since taken out of the list
            "listed": False,
        })
    rows.sort(key=lambda r: (not r["installed"], r["name"].lower()))
    return {"index_url": index_url(), "folder": providers_dir(), "error": error, "providers": rows}


# Providers that were built into CWA before 5.0 and now live in the community repository.
# Google Scholar was dropped outright (it needed the scholarly package, no longer shipped).
MOVED_BUILTINS = (
    "amazon_fr", "amazonjp", "bnf", "databazeknih", "dnb", "douban", "leslibraires",
    "leslibraires_ca", "litres", "lubimyczytac", "placedeslibraires",
)
MIGRATION_MARKER = ".moved-builtins.json"
# Install failures worth retrying on the next start (offline, index not reachable yet).
_RETRY_CODES = {"download_failed", "index_unavailable", "not_found"}
_MAX_ATTEMPTS = 20  # starts; then give up so an offline install doesn't retry forever


def _hierarchy_ids(cwa_settings):
    raw = (cwa_settings or {}).get("metadata_provider_hierarchy")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return set()
    return {str(x) for x in raw} if isinstance(raw, (list, tuple)) else set()


def _explicitly_on_ids(view_settings_rows):
    """Providers some user switched back on by hand ({"metadata": {"dnb": true}})."""
    on = set()
    for vs in view_settings_rows:
        meta = (vs or {}).get("metadata") if isinstance(vs, dict) else None
        if isinstance(meta, dict):
            on.update(k for k, v in meta.items() if v is True)
    return on


def moved_builtins_in_use(cwa_settings, view_settings_rows, enabled_map):
    """The moved providers this install was using: in the auto-fetch order, or switched on
    by a user, and not turned off for everyone by the admin."""
    wanted = (_hierarchy_ids(cwa_settings) | _explicitly_on_ids(view_settings_rows)) & set(MOVED_BUILTINS)
    return sorted(p for p in wanted if (enabled_map or {}).get(p, True) is not False)


def migrate_moved_builtins(cwa_settings=None, view_settings_rows=None, enabled_map=None):
    """Once per install, on upgrade to 5.0: install from the community list every moved
    provider that was in use, so nobody silently loses a source. Fresh installs have none
    in use and install nothing. Network failures are retried on the next start.
    Returns {"installed": [...], "pending": [...], "failed": {...}} or None when done before."""
    marker = os.path.join(providers_dir(), MIGRATION_MARKER)
    try:
        with open(marker, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    if state.get("done"):
        return None
    if cwa_settings is None or view_settings_rows is None or enabled_map is None:
        cwa_settings, view_settings_rows, enabled_map = _read_usage()
    todo = state.get("pending") if "pending" in state else moved_builtins_in_use(
        cwa_settings, view_settings_rows, enabled_map)
    stores_added = False
    if "amazon_fr" in todo:
        # Amazon.fr is the built-in Amazon parser on amazon.fr: add that store as its own
        # provider (same id, so its place in the order and its switches carry over).
        todo = [p for p in todo if p != "amazon_fr"]
        try:
            _add_amazon_store("fr")
            stores_added = True
        except Exception as exc:
            log.warning("Could not add amazon.fr as a provider: %s", exc)
    installed, pending, failed = list(state.get("installed", [])), [], dict(state.get("failed", {}))
    already = set(read_manifest()) | set(installed_files())
    for pid in todo:
        if pid in already:
            installed.append(pid)
            continue
        try:
            install(pid)
            installed.append(pid)
        except ProviderError as exc:
            if exc.code in _RETRY_CODES:
                pending.append(pid)
            else:
                failed[pid] = str(exc)
            log.warning("Could not install moved metadata provider %s: %s", pid, exc)
        except Exception as exc:  # never let this break startup
            pending.append(pid)
            log.warning("Could not install moved metadata provider %s: %s", pid, exc)
    attempts = int(state.get("attempts", 0)) + 1
    result = {"done": not pending or attempts >= _MAX_ATTEMPTS, "attempts": attempts, "installed": sorted(set(installed)), "pending": pending, "failed": failed}
    try:
        os.makedirs(providers_dir(), exist_ok=True)
        _write_atomic(marker, json.dumps(result, indent=1).encode("utf-8"))
    except OSError as exc:
        log.warning("Could not record the provider migration: %s", exc)
    if installed or stores_added:
        try:  # this process bumped the generation itself, so it won't notice on its own
            from .. import search_metadata
            search_metadata.reload_providers()
        except Exception as exc:
            log.warning("Could not reload metadata providers: %s", exc)
    if result["installed"] or pending:
        log.info("Moved metadata providers: installed %s, retrying later %s",
                 result["installed"] or "none", pending or "none")
    return result


def _add_amazon_store(domain):
    import sys
    from .. import paths as cwa_paths
    from ..metadata_provider.amazon import parse_store_list
    if cwa_paths.scripts_dir() not in sys.path:
        sys.path.insert(1, cwa_paths.scripts_dir())
    from cwa_db import CWA_DB  # type: ignore
    db = CWA_DB()
    stores = parse_store_list(db.cwa_settings.get("metadata_amazon_stores"))
    if domain not in stores:
        db.update_cwa_settings({"metadata_amazon_stores": " ".join(stores + [domain])})
        _notify()


def _read_usage():
    import sys
    from .. import paths as cwa_paths, ub
    if cwa_paths.scripts_dir() not in sys.path:
        sys.path.insert(1, cwa_paths.scripts_dir())
    from cwa_db import CWA_DB  # type: ignore
    from ..cwa_functions import parse_metadata_providers_enabled
    settings = CWA_DB().cwa_settings or {}
    enabled = parse_metadata_providers_enabled(settings.get("metadata_providers_enabled", "{}"))
    session = ub.get_new_session_instance() if hasattr(ub, "get_new_session_instance") else ub.session
    try:
        rows = [r[0] for r in session.query(ub.User.view_settings).all()]
    finally:
        if session is not ub.session:
            session.close()
    return settings, rows, enabled
