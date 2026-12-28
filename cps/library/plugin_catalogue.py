# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""calibre's own plugin catalogue, the one behind "Get new plugins" in its desktop app.

calibre publishes ``plugins.json.bz2`` and a copy of every plugin zip on one server, whose
certificate is signed by calibre's private CA. Both are therefore fetched with calibre's
downloader, which trusts that CA (plugin_helper.py, op "fetch"). calibre's app sends an
installation id along with these requests; CWA sends nothing of the kind.

Nothing is fetched until an admin opens the browser. The list is kept in the config folder
for a day and used as it is when the server can't be reached.

Of about 300 plugins only a handful act on files, which is all CWA uses calibre for. The
catalogue's category tells them apart; the tables below have the exceptions.
"""

import bz2
import json
import os
import re
import sys
import tempfile
import time

from . import plugin_store
from .plugin_store import PluginError

SERVER = "https://code.calibre-ebook.com/plugins/"
INDEX = "plugins.json.bz2"
COPY_NAME = ".cwa_calibre_catalogue.json"
COPY_VERSION = 3   # rows carry what works in CWA, so raise it when the tables below change
MAX_AGE = 24 * 3600
MAX_INDEX_BYTES = 4 * 1024 * 1024
MAX_JSON_BYTES = 32 * 1024 * 1024
MAX_PLUGIN_BYTES = 100 * 1024 * 1024
FETCH_TIMEOUT = 45.0
DOWNLOAD_TIMEOUT = 180.0

FILE_RE = re.compile(r"^\d+\.zip$")
THREADS = "https://www.mobileread.com/"

# Categories whose plugins calibre runs without its window.
FILE_CATEGORIES = ("File Type", "Conversion Input")
WHY_NOT = {
    "GUI": "Adds to Calibre's desktop window",
    "Editor": "Adds to Calibre's book editor",
    "Store": "Adds a shop to Calibre's desktop window",
    "Device": "Drives an e-reader plugged into Calibre on a computer",
    "Metadata Source": "CWA has its own metadata sources, under Settings > Metadata",
    "Library Closed": "Runs when Calibre's desktop app closes a library",
    "Conversion Output": "Writes a format CWA doesn't convert to",
    "Metadata Reader": "CWA reads this metadata itself",
    "Metadata Writer": "CWA writes this metadata itself",
}
# calibre.customize.ui.BLACKLISTED_PLUGINS in calibre 9.21; it refuses to load these.
BLOCKED = {"iOS reader applications", "KoboTouchExtended", "KePub Input", "Marvin XD", "KePub Metadata Writer",
           "KePub Metadata Reader", "KePub Output"}
# In a file category, but without effect in CWA.
EXCEPTIONS = {
    "Language Cleaner": WHY_NOT["GUI"],
    "Extract RIS Citations": "Reads citation files, which CWA doesn't import",
    "GetFileName": "Its column can only be chosen in Calibre's desktop app",
    "LCPL Input": "Fetches LCP-protected books, which CWA can't open",
}
# Made for calibre's window, but CWA runs the program inside them itself.
FEATURES = {
    "FanFicFare": "Adds a page for following web stories",
}
# How the browser sorts the plugins that do nothing here: they need Calibre's window, or CWA does the job itself.
# Everything else is "other".
COVERED_CATEGORIES = ("Metadata Source", "Metadata Reader", "Metadata Writer")
DESKTOP_CATEGORIES = ("GUI", "Editor", "Store", "Device", "Library Closed")
DESKTOP_EXCEPTIONS = {"GetFileName", "Language Cleaner"}
# What an admin should know before installing.
NOTES = {
    "ACSM Input": "Needs an Adobe account set up in Calibre on a computer. Bring its settings over with your zipped plugins "
                  "folder, or every .acsm file fails.",
}


def _copy_path() -> str:
    return plugin_store._paths().config_path(COPY_NAME)


def _platform() -> str:
    return {"darwin": "osx", "win32": "windows"}.get(sys.platform, "linux")


def _version(value):
    """[1, 2, 0] or "1.2.0" as a tuple that compares; trailing zeros don't count."""
    parts = value if isinstance(value, (list, tuple)) else re.findall(r"\d+", str(value or ""))
    numbers = [int(p) for p in parts]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def _why_not(name: str, category, platforms) -> str:
    """Why the plugin would do nothing here, or "" when it works in CWA."""
    if name in BLOCKED:
        return "Calibre no longer loads this plugin"
    if name in EXCEPTIONS:
        return EXCEPTIONS[name]
    if name in FEATURES:
        return ""
    if category not in FILE_CATEGORIES:
        return WHY_NOT.get(category, "Does nothing outside Calibre's desktop app")
    if platforms and _platform() not in platforms:
        return "Doesn't run on this server's system"
    return ""


def _group(name: str, category, why_not: str) -> str:
    """"works", "desktop", "covered" or "other"."""
    if not why_not:
        return "works"
    if name in BLOCKED:
        return "other"
    if category in COVERED_CATEGORIES:
        return "covered"
    if name in DESKTOP_EXCEPTIONS or category in DESKTOP_CATEGORIES or not category:
        return "desktop"
    return "other"


def parse(raw: bytes) -> list:
    """The catalogue as rows for the browser. Entries that don't look right are left out,
    and so are retired plugins."""
    try:
        reader = bz2.BZ2Decompressor()
        text = reader.decompress(raw, MAX_JSON_BYTES)
        if not reader.eof:
            raise ValueError("too large or cut short")
        data = json.loads(text)
        entries = data.values()
    except (OSError, ValueError, EOFError, AttributeError) as ex:
        raise PluginError("catalogue_unavailable", f"Calibre's plugin list can't be read ({ex})", 502)
    rows = []
    for entry in entries:
        try:
            if entry["deprecated"] or not FILE_RE.match(entry["file"]):
                continue
            name, version = str(entry["name"]), [int(n) for n in entry["version"]]
            link = str(entry.get("thread_url") or "")
            why_not = _why_not(name, entry.get("category"), entry.get("supported_platforms"))
            rows.append({
                "name": name, "title": str(entry.get("index_name") or name).strip(), "file": entry["file"],
                "version": ".".join(map(str, version)), "author": str(entry.get("author") or ""),
                "description": " ".join(str(entry.get("description") or "").split()),
                "updated": str(entry.get("last_modified") or "")[:10], "size": int(entry.get("size") or 0),
                "link": link if link.startswith(THREADS) else "",
                "works": not why_not, "why_not": why_not, "group": _group(name, entry.get("category"), why_not),
                "note": FEATURES.get(name) or NOTES.get(name, ""),
            })
        except (KeyError, TypeError, ValueError):
            continue
    if not rows:
        raise PluginError("catalogue_unavailable", "Calibre's plugin list is empty", 502)
    return sorted(rows, key=lambda r: r["title"].lower())


def _fetch(name: str, target: str, limit: int, timeout: float) -> None:
    reply = plugin_store._run({"op": "fetch", "url": SERVER + name, "path": target, "limit": limit}, timeout)
    if reply.get("error"):
        raise PluginError("catalogue_unavailable", f"Couldn't reach Calibre's plugin server ({reply['error']})", 502)


def _saved():
    try:
        with open(_copy_path(), encoding="utf-8") as fh:
            saved = json.load(fh)
        if saved["version"] == COPY_VERSION and isinstance(saved["plugins"], list):
            return saved
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _save(rows: list) -> dict:
    saved = {"version": COPY_VERSION, "fetched": int(time.time()), "plugins": rows}
    try:
        folder = os.path.dirname(_copy_path())
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=COPY_NAME + ".")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(saved, fh)
        os.replace(tmp, _copy_path())
    except OSError:
        pass   # fetched again next time
    return saved


def catalogue(refresh: bool = False) -> dict:
    """{"plugins": [...], "fetched": unix time, "error": str or None}. An older copy with
    "error" set is better than none; raises PluginError only when there is no copy."""
    saved = _saved()
    if saved and not refresh and 0 <= time.time() - saved["fetched"] < MAX_AGE:
        return dict(saved, error=None)
    try:
        with tempfile.TemporaryDirectory(prefix="cwa-plugin-list-") as work:
            target = os.path.join(work, INDEX)
            _fetch(INDEX, target, MAX_INDEX_BYTES, FETCH_TIMEOUT)
            with open(target, "rb") as fh:
                return dict(_save(parse(fh.read())), error=None)
    except PluginError as ex:
        if saved:
            return dict(saved, error=str(ex))
        raise


def updates(installed: list) -> dict:
    """{installed plugin's name: newer version}, from the copy on disk: never goes online."""
    saved = _saved()
    newest = {row["name"]: row["version"] for row in saved["plugins"]} if saved else {}
    return {p["name"]: newest[p["name"]] for p in installed
            if p["name"] in newest and p["version"] and _version(newest[p["name"]]) > _version(p["version"])}


def install(name: str) -> dict:
    """Download a plugin from the catalogue and install it, or update it."""
    row = next((r for r in catalogue()["plugins"] if r["name"] == name), None)
    if row is None:
        raise PluginError("not_found", "That plugin is not in Calibre's list", 404)
    if not row["works"]:
        raise PluginError("no_effect", f"{row['title']} would do nothing in CWA: {row['why_not']}", 409)
    with tempfile.TemporaryDirectory(prefix="cwa-plugin-download-") as work:
        target = os.path.join(work, "plugin.zip")
        _fetch(row["file"], target, MAX_PLUGIN_BYTES, DOWNLOAD_TIMEOUT)
        data = plugin_store.install([(f"{row['name'].replace('/', '-')}.zip", target)])
    if name not in data["added"]:
        why = data["problems"][0]["error"] if data["problems"] else "Calibre did not accept it"
        raise PluginError("not_installed", f"{row['title']} was not installed: {why}", 409)
    return data
