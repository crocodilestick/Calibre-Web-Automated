# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which CWA release is newest, and is it newer than the one running.

Two ways to find out:
  * once a day the leader web worker asks calibre-web-automated.org (start_worker), or GitHub
    when that doesn't answer. The result drives the notice admins see. The site counts these
    checks to estimate how many installs there are; it is sent nothing about this one.
  * Settings > Updates asks GitHub for the releases and their notes, cached for a few hours.
With "Check for new versions every day" off neither happens until someone presses "Check again".
"""

import json
import os
import re
import threading
import time

import requests

from . import constants, logger
from . import paths as cwa_paths

try:
    import bleach
    import markdown2
except ImportError:  # both are in requirements.txt; without them the notes stay plain text
    bleach = markdown2 = None

log = logger.create()

RELEASES_URL = "https://api.github.com/repos/crocodilestick/calibre-web-automated/releases"
RELEASES_PAGE = "https://github.com/crocodilestick/calibre-web-automated/releases"
LATEST_URL = "https://updates.calibre-web-automated.org/latest"
IMAGE = "crocodilestick/calibre-web-automated"
CHECK_INTERVAL = 6 * 3600       # a successful check is reused this long
RETRY_INTERVAL = 15 * 60        # a failed check is retried after this long
DAILY_INTERVAL = 24 * 3600     # between two daily checks
DAILY_RETRY = 3600              # after one that got no answer
FIRST_CHECK_DELAY = 30 * 60     # a new install has this long to turn the check off
TICK_SECONDS = 60
MAX_NOTES = 10                  # releases listed between the installed and the newest one

_VERSION = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)(?:[-.]?([0-9A-Za-z.-]+))?$")
_lock = threading.Lock()
_cache = {"at": 0.0, "ok": False, "releases": [], "error": ""}


def parse_version(value):
    """(major, minor, patch, is_final, pre-release label) or None when it isn't a release number.

    A pre-release (v4.1.0-beta1) sorts before its final release (v4.1.0)."""
    match = _VERSION.match((value or "").strip())
    if not match:
        return None
    major, minor, patch, pre = match.groups()
    return int(major), int(minor), int(patch), pre is None, pre or ""


def compare_versions(a, b):
    """-1, 0 or 1 as a is older than, equal to or newer than b; None if either can't be read."""
    pa, pb = parse_version(a), parse_version(b)
    if pa is None or pb is None:
        return None
    return (pa > pb) - (pa < pb)


NOTE_TAGS = {"p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "strong", "b", "em", "i",
             "del", "code", "pre", "blockquote", "a", "table", "thead", "tbody", "tr", "th", "td"}


def notes_html(markdown_text):
    """GitHub release notes (Markdown) as sanitized HTML; links open in a new tab, images are dropped."""
    if not markdown_text or markdown2 is None or bleach is None:
        return ""
    html = markdown2.markdown(markdown_text, extras=["fenced-code-blocks", "tables", "cuddled-lists", "strike"])
    clean = bleach.clean(html, tags=NOTE_TAGS, attributes={"a": ["href", "title"]},
                         protocols={"http", "https", "mailto"}, strip=True)
    return clean.replace("<a ", '<a target="_blank" rel="noopener noreferrer" ')


def _fetch():
    headers = {"Accept": "application/vnd.github+json", "User-Agent": constants.USER_AGENT}
    resp = requests.get(RELEASES_URL, params={"per_page": 30}, headers=headers, timeout=(3, 5))
    resp.raise_for_status()
    releases = []
    for item in resp.json():
        if item.get("draft") or item.get("prerelease") or parse_version(item.get("tag_name")) is None:
            continue
        releases.append({
            "version": item["tag_name"],
            "name": item.get("name") or item["tag_name"],
            "published_at": item.get("published_at"),
            "url": item.get("html_url") or RELEASES_PAGE,
            "notes": item.get("body") or "",
            "notes_html": notes_html(item.get("body") or ""),
        })
    releases.sort(key=lambda r: parse_version(r["version"]), reverse=True)
    return releases


def releases(force=False):
    """Stable releases, newest first, and an error message when the last check failed.

    `force` ignores the cache, but never asks GitHub more than once a minute."""
    now = time.time()
    with _lock:
        age = now - _cache["at"]
        fresh = age < (CHECK_INTERVAL if _cache["ok"] else RETRY_INTERVAL)
        if fresh and not (force and age > 60):
            return list(_cache["releases"]), _cache["error"]
        try:
            found = _fetch()
            _cache.update(at=now, ok=True, releases=found, error="")
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            log.warning("Could not check GitHub for CWA releases: %s", exc)
            # Keep what an earlier check found; only the error is new.
            _cache.update(at=now, ok=False, error="Could not reach GitHub to check for new releases")
        return list(_cache["releases"]), _cache["error"]


def checked_at():
    return _cache["at"] or None


def daily_check_wanted():
    """The switch in Settings > Updates."""
    try:
        import sys
        if cwa_paths.scripts_dir() not in sys.path:
            sys.path.insert(1, cwa_paths.scripts_dir())
        from cwa_db import CWA_DB
        return bool(CWA_DB().cwa_settings["cwa_update_notifications"])
    except Exception as exc:  # can't tell, so don't ask anybody
        log.debug("Could not read the update check setting: %s", exc)
        return False


def _daily_file():
    return cwa_paths.config_path(".cwa_update_check.json")


def _read_daily():
    """{"at": when the last daily check started, "ok": it got an answer, "version": the newest it found}"""
    try:
        with open(_daily_file(), encoding="utf-8") as f:
            saved = json.load(f)
        return {"at": float(saved["at"]), "ok": bool(saved["ok"]), "version": str(saved["version"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"at": 0.0, "ok": False, "version": ""}


def _write_daily(state):
    """False when it can't be saved."""
    tmp = _daily_file() + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, _daily_file())
        return True
    except OSError as exc:
        log.warning("Could not save the update check: %s", exc)
        return False


def _ask_site():
    # No version in the User-Agent: the site only counts.
    resp = requests.get(LATEST_URL, headers={"User-Agent": "Calibre-Web-Automated"}, timeout=(3, 5))
    resp.raise_for_status()
    version = resp.json()["version"]
    if parse_version(version) is None:
        raise ValueError("not a version: %r" % (version,))
    return version


def _is_release(version):
    return parse_version(version) is not None and version.lstrip("vV") != "0.0.0"


def daily_check():
    """Ask for the newest version if a day has passed. True when it asked."""
    if not _is_release(constants.INSTALLED_VERSION) or not daily_check_wanted():
        return False
    state = _read_daily()
    age = time.time() - state["at"]
    if 0 <= age < (DAILY_INTERVAL if state["ok"] else DAILY_RETRY):
        return False
    # Saved before asking, so a container that keeps restarting doesn't ask (and count) each time.
    # A config folder that can't be written would ask every minute, so it doesn't ask at all.
    if not _write_daily({**state, "at": time.time(), "ok": True}):
        return False
    try:
        version = _ask_site()
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        log.info("calibre-web-automated.org did not answer the update check, asking GitHub: %s", exc)
        found, error = releases()
        version = found[0]["version"] if found and not error else ""
    _write_daily({"at": time.time(), "ok": bool(version), "version": version or state["version"]})
    return True


_worker = None


def start_worker():
    """Run daily_check() in this process, the one that leads the web workers."""
    global _worker
    if _worker is not None and _worker.is_alive():
        return _worker

    def loop():
        if not _read_daily()["at"]:
            time.sleep(FIRST_CHECK_DELAY)
        while True:
            try:
                daily_check()
            except Exception as exc:  # never let a bad check stop the worker
                log.warning("The update check failed: %s", exc)
            time.sleep(TICK_SECONDS)

    _worker = threading.Thread(target=loop, name="cwa-update-check", daemon=True)
    _worker.start()
    return _worker


def notice():
    """What the daily check knows, for the notice admins see. Asks nobody."""
    latest = _read_daily()["version"]
    installed = constants.INSTALLED_VERSION
    newer = _is_release(installed) and compare_versions(latest, installed) == 1
    return {"update_available": newer, "latest_version": latest}


def status(force=False):
    """Installed and newest version, the verdict, and the notes of every release in between.

    state is one of: update_available, up_to_date, ahead (a dev or pre-release build newer
    than the newest release), unknown_installed (no release number baked in, e.g. a source
    install), check_failed (GitHub never answered, so there is nothing to compare with) or
    checks_off (the daily check is off and nobody pressed "Check again" yet).
    """
    installed = constants.INSTALLED_VERSION
    if force or daily_check_wanted():
        found, error = releases(force)
    else:
        with _lock:
            found, error = list(_cache["releases"]), _cache["error"]
    # What the daily check found is still better than nothing.
    latest = found[0]["version"] if found else _read_daily()["version"]

    installed_ok = _is_release(installed)
    if not latest:
        state = "check_failed" if checked_at() else "checks_off"
    elif not installed_ok:
        state = "unknown_installed"
    else:
        order = compare_versions(latest, installed)
        state = "update_available" if order > 0 else "ahead" if order < 0 else "up_to_date"

    newer = []
    if state == "update_available":
        newer = [r for r in found if compare_versions(r["version"], installed) > 0][:MAX_NOTES]
    return {
        "state": state,
        "update_available": state == "update_available",
        "current_version": installed if installed_ok else "",
        "latest_version": latest,
        "checked_at": checked_at(),
        "error": error,
        "releases": newer,
        "releases_url": RELEASES_PAGE,
        "image": IMAGE,
    }
