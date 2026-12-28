# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""One zip with everything a user wants in KOReader's plugins folder.

It always holds the CWA plugin, with this server's address filled in. On request it also
holds other people's plugins and the Night Shelf look. The plugins come unchanged, licence
included, from their authors' GitHub releases: exactly the versions in ADDONS, which were
tried together on a device, checked against their SHA-256 and kept in the config folder.
Newer versions reach the user through each plugin's own updater, for Bookshelf and Bookends once
it is switched on there.

The zip holds plugin folders only. Copying whole ``settings`` or ``fonts`` folders can replace
KOReader's own on a Mac, so the look travels inside the CWA plugin (``extras``), whose
cwalook.lua puts it in place and applies it once the user says yes on the device.

A device that has the CWA plugin gets newer versions of it over Wi-Fi (protocols/plugin_update.py,
cwaupdate.lua): plugin_list() names the files and their checksums. Raise ``version`` in the plugin's
main.lua with every change that ships; a changed file alone is offered too, but only to devices
whose download carried a ``build``.

To raise a version of an add-on: change ADDONS, try the set on a device, then update the wiki page.
"""

import hashlib
import json
import os
import re
import tempfile
import time
import zipfile
from urllib.parse import urlsplit

import requests

from . import constants, logger

log = logger.create()

PLUGIN_FOLDER = "cwasync.koplugin"
KOREADER_DIR = os.path.join(constants.BASE_DIR, "koreader")
PLUGIN_DIR = os.path.join(KOREADER_DIR, "plugins", PLUGIN_FOLDER)

_GITHUB = "https://github.com/"
ADDONS = {
    "zenos": {
        "name": "ZenOS", "version": "4.4.2", "folder": "zenos.koplugin", "size": 5194199,
        "page": _GITHUB + "xZenLabs/zen-os/releases/tag/v4.4.2",
        "url": _GITHUB + "xZenLabs/zen-os/releases/download/v4.4.2/zenos.koplugin.zip",
        "sha256": "a1977c2df40ab3e9e783ced36da465dbe25c9f48a2f7438d22a9ced41a615320",
    },
    "bookshelf": {
        "name": "Bookshelf", "version": "7.0.2", "folder": "bookshelf.koplugin", "size": 5628517,
        "page": _GITHUB + "AndyHazz/bookshelf.koplugin/releases/tag/v7.0.2",
        "url": _GITHUB + "AndyHazz/bookshelf.koplugin/releases/download/v7.0.2/bookshelf.koplugin.zip",
        "sha256": "47df51a5f7ed59ed326f4e1d620b81cfab80ae319b20232939b2fd22a76736d5",
    },
    "bookends": {
        "name": "Bookends", "version": "6.0.1", "folder": "bookends.koplugin", "size": 2719972,
        "page": _GITHUB + "AndyHazz/bookends.koplugin/releases/tag/v6.0.1",
        "url": _GITHUB + "AndyHazz/bookends.koplugin/releases/download/v6.0.1/bookends.koplugin-v6.0.1.zip",
        "sha256": "36fdb7720759a03dfd4681f8a8b81ac919350740a22c10815fab51f105209e08",
    },
}

# What the user can tick, and the plugins each needs. cwalook.lua knows the same names.
PARTS = {"zenos": ("zenos",), "bookshelf": ("bookshelf", "bookends"), "look": ()}


def look_files():
    """Every file of the Night Shelf look: its place in KOReader's folder, and its source."""
    themes = os.path.join(KOREADER_DIR, "themes")
    # Those for black and white screens go in a folder of their own; the plugin puts them on top.
    for root, start in ((themes, ""), (os.path.join(themes, "Greyscale"), "greyscale/")):
        for folder, dirs, files in os.walk(os.path.join(root, "Night Shelf")):
            dirs.sort()
            for name in sorted(files):
                path = os.path.join(folder, name)
                place = os.path.relpath(path, root).replace(os.sep, "/")
                yield start + "settings/bookshelf/ornaments/" + place, path
        page = os.path.join(root, "Night Shelf reading page")
        yield start + "settings/bookends_presets/night_shelf.lua", os.path.join(page, "night_shelf.lua")
    for name in ("Night Shelf.png", "Night Shelf.dark.png"):
        yield "settings/bookends_backgrounds/" + name, os.path.join(themes, "Night Shelf reading page", name)
    for name in ("InstrumentSerif-Regular.ttf", "SpaceGrotesk-Regular.ttf",
                 "LICENSE_INSTRUMENT_SERIF", "LICENSE_SPACE_GROTESK"):
        yield "fonts/" + name, os.path.join(constants.BASE_DIR, "cps", "fonts", name)


def plugin_files(look=False):
    """Every file of the CWA plugin: its place in the plugin's folder, and its source. Without
    extras/setup.json, which is each device's own, and the .digest file that the image build adds:
    it holds the build date, so every image would look like a new plugin."""
    for folder, dirs, files in os.walk(PLUGIN_DIR):
        dirs.sort()
        for name in sorted(files):
            if name.endswith(".digest"):
                continue
            path = os.path.join(folder, name)
            yield os.path.relpath(path, PLUGIN_DIR).replace(os.sep, "/"), path
    if look:
        for place, path in look_files():
            yield "extras/" + place, path


def plugin_list(look=False):
    """``{version, build, files: [{name, size, sha256}]}``; ``build`` changes with any file."""
    files, build = [], hashlib.sha256()
    for place, path in plugin_files(look):
        with open(path, "rb") as f:
            data = f.read()
        digest = hashlib.sha256(data).hexdigest()
        files.append({"name": place, "size": len(data), "sha256": digest})
        build.update("{}\0{}\n".format(place, digest).encode("utf-8"))
    with open(os.path.join(PLUGIN_DIR, "main.lua"), encoding="utf-8") as f:
        version = re.search(r'^\s*version = "([0-9.]+)"', f.read(), re.M)
    return {"version": version.group(1), "build": build.hexdigest()[:16], "files": files}


def _cache_dir():
    return os.path.join(constants.CONFIG_DIR, "koreader_plugins")


def _cached(addon_id):
    """The kept download of an add-on, or None when it is missing or damaged."""
    addon = ADDONS[addon_id]
    path = os.path.join(_cache_dir(), "{}-{}.zip".format(addon_id, addon["version"]))
    try:
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None
    return path if digest == addon["sha256"] else None


def _download(addon_id):
    addon, folder = ADDONS[addon_id], _cache_dir()
    os.makedirs(folder, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    handle, part = tempfile.mkstemp(prefix=addon_id + "-", suffix=".part", dir=folder)
    try:
        with os.fdopen(handle, "wb") as out, \
                requests.get(addon["url"], stream=True, timeout=(5, 30),
                             headers={"User-Agent": "calibre-web-automated"}) as response:
            response.raise_for_status()
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > addon["size"]:
                    break
                digest.update(chunk)
                out.write(chunk)
        if size != addon["size"] or digest.hexdigest() != addon["sha256"]:
            raise ValueError("the file is not the one that was tested")
        name = "{}-{}.zip".format(addon_id, addon["version"])
        os.replace(part, os.path.join(folder, name))
    finally:
        if os.path.exists(part):
            os.remove(part)
    _tidy(folder, addon_id, name)


def _tidy(folder, addon_id, name):
    """Remove earlier versions, and what a stopped server left half done."""
    for old in os.listdir(folder):
        path = os.path.join(folder, old)
        try:
            if (old.startswith(addon_id + "-") and old.endswith(".zip") and old != name) \
                    or (old.endswith(".part") and time.time() - os.path.getmtime(path) > 3600):
                os.remove(path)
        except OSError as e:  # another request was faster
            log.debug("KOReader plugin copy %s: %s", old, e)


def fetch(parts):
    """Have the plugins of these parts ready. Returns the ids of those that could not be had."""
    missing = []
    for part in parts:
        for addon_id in PARTS[part]:
            if _cached(addon_id):
                continue
            try:
                _download(addon_id)
            except (requests.RequestException, OSError, ValueError) as e:
                log.warning("Could not get %s for KOReader: %s", ADDONS[addon_id]["name"], e)
                missing.append(addon_id)
    return missing


def _address(server_url):
    """The address to fill in, or None when only this computer can open it."""
    host = urlsplit(server_url).hostname or ""
    return None if host in ("localhost", "::1") or host.startswith("127.") else server_url


def build(server_url, parts=()):
    """The zip as an open temporary file. A plugin that fetch() could not get is left out."""
    out = tempfile.TemporaryFile()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        look = "look" in parts
        for place, path in plugin_files(look):
            z.write(path, PLUGIN_FOLDER + "/" + place)
        z.writestr(PLUGIN_FOLDER + "/extras/setup.json", json.dumps(
            {"server": _address(server_url), "parts": list(parts), "build": plugin_list(look)["build"]}))
        for part in parts:
            for addon_id in PARTS[part]:
                source = _cached(addon_id)
                if not source:
                    continue
                with zipfile.ZipFile(source) as addon:
                    for entry in addon.infolist():
                        z.writestr(entry, addon.read(entry), zipfile.ZIP_DEFLATED)
    out.seek(0)
    return out
