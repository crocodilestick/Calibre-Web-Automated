# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The calibre plugins CWA's calibre uses: which are installed, what they do, and running
the import ones on a book before CWA imports it.

calibre keeps plugins in ``<calibre config>/plugins/*.zip`` and lists them in
``customize.py.json``. A zip that is not in that list is ignored without a word, and a
list calibre cannot parse counts as empty. inventory() has calibre register stray zips,
sets a damaged list aside, and reports every plugin with the reason it does not load.

Asking calibre takes about a second, so the answer is cached until the plugins folder,
the list or calibre changes. Without any plugin (most installs) calibre is never started.

Standard library only: the ingest scripts load this file without the cps package.
"""

from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import json
import re
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from pathlib import Path
from typing import Dict, List, Optional

HELPER = Path(__file__).with_name("plugin_helper.py")
CACHE_NAME = ".cwa_calibre_plugins.json"
CACHE_VERSION = 1
HELPER_TIMEOUT = 120.0
IMPORT_TIMEOUT = 600.0         # plugins may download the book
IMPORT_TIMEOUT_PER_BOOK = 20.0  # on top, for each further book of a batch

MAX_FILES = 5000
MAX_TOTAL_BYTES = 300 * 1024 * 1024

# Formats CWA accepts that calibre reads only with a plugin.
PLUGIN_FORMATS = ("acsm", "kfx", "kfx-zip")

_memory: Dict[str, dict] = {}


class PluginError(Exception):
    """A problem to show the admin as is."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _paths():
    module = sys.modules.get("cps.paths") or sys.modules.get("cwa_paths_impl")
    if module is None:
        spec = importlib.util.spec_from_file_location(
            "cwa_paths_impl", Path(__file__).resolve().parent.parent / "paths.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["cwa_paths_impl"] = module
        spec.loader.exec_module(module)
    return module


def config_folder() -> str:
    return _paths().calibre_config_dir()


def plugins_folder() -> str:
    return os.path.join(config_folder(), "plugins")


def customize_file() -> str:
    return os.path.join(config_folder(), "customize.py.json")


def _cache_file() -> str:
    return _paths().config_path(CACHE_NAME)


def _calibre_debug() -> str:
    return _paths().find_calibre_tool("calibre-debug")


def _stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size]


def _zips() -> List[str]:
    try:
        return sorted(n for n in os.listdir(plugins_folder())
                      if n.lower().endswith(".zip") and not n.startswith("."))
    except OSError:
        return []


def _fingerprint() -> list:
    folder = plugins_folder()
    # Through JSON once, so it compares equal to the copy read back from the cache file.
    return json.loads(json.dumps([CACHE_VERSION, folder, _stamp(customize_file()), _stamp(_calibre_debug() or "/-"),
                                  [[n, _stamp(os.path.join(folder, n))] for n in _zips()]]))


def _listed():
    """(names in customize.py.json, is the file readable). A missing file is fine."""
    try:
        with open(customize_file(), "rb") as fh:
            raw = fh.read()
    except FileNotFoundError:
        return [], True
    except OSError:
        return [], False
    if not raw.strip():
        return [], True
    try:
        data = json.loads(raw.decode("utf-8"))
        return list(data.get("plugins") or {}), True
    except (ValueError, AttributeError):
        return [], False


@contextlib.contextmanager
def _locked():
    """One change to calibre's plugin list at a time, across the web and job processes."""
    path = _paths().runtime_path("cwa_calibre_plugins.lock")
    with open(path, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def _run(request: dict, timeout: float) -> dict:
    tool = _calibre_debug()
    if not tool:
        raise PluginError("no_calibre", "Calibre is not installed", 409)
    with tempfile.TemporaryDirectory(prefix="cwa-plugins-") as work:
        ask, answer = os.path.join(work, "request.json"), os.path.join(work, "reply.json")
        with open(ask, "w", encoding="utf-8") as fh:
            json.dump(request, fh)
        try:
            proc = subprocess.run([tool, "-e", str(HELPER), "--", ask, answer], env=_paths().calibre_env(),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=timeout, text=True, errors="replace")
        except subprocess.TimeoutExpired:
            raise PluginError("timeout", f"Calibre did not answer within {timeout:.0f} seconds", 504)
        except OSError as ex:
            raise PluginError("no_calibre", f"Calibre could not be started: {ex}", 500)
        try:
            with open(answer, encoding="utf-8") as fh:
                reply = json.load(fh)
        except (OSError, ValueError):
            tail = (proc.stdout or "").strip().splitlines()[-1:] or ["no output"]
            raise PluginError("calibre_failed", f"Calibre failed: {tail[0]}", 500)
        reply["output"] = proc.stdout or ""
        return reply


def _set_aside_damaged_list() -> Optional[str]:
    """calibre reads a customize.py.json it can't parse as empty and later overwrites it.
    Keep a copy and start clean; the zips in the folder are registered again."""
    _names, readable = _listed()
    if readable:
        return None
    source = customize_file()
    kept = f"{source}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
    try:
        os.replace(source, kept)
    except OSError as ex:
        return f"customize.py.json can't be read ({ex.strerror}), so Calibre ignores every plugin setting in it."
    return (f"customize.py.json was not valid JSON, so Calibre ignored it. It is kept as {os.path.basename(kept)}, "
            "and the plugins in the folder were registered again. Plugins you had turned off are on again.")


def _store(reply: dict, notice: Optional[str] = None) -> dict:
    data = {"plugins": reply.get("plugins") or [], "problems": reply.get("problems") or [],
            "notice": notice, "error": None}
    entry = {"fingerprint": _fingerprint(), "data": data}
    _memory[_cache_file()] = entry
    try:
        target = _cache_file()
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), prefix=CACHE_NAME + ".")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(entry, fh)
        os.replace(tmp, target)
    except OSError:
        pass   # asked again next time
    return data


def _cached(fingerprint) -> Optional[dict]:
    entry = _memory.get(_cache_file())
    if entry and entry["fingerprint"] == fingerprint:
        return entry["data"]
    try:
        with open(_cache_file(), encoding="utf-8") as fh:
            entry = json.load(fh)
        if entry["fingerprint"] == fingerprint:
            _memory[_cache_file()] = entry
            return entry["data"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def inventory(refresh: bool = False) -> dict:
    """{"plugins": [...], "problems": [{"file", "error"}], "notice": str or None,
    "error": str or None}. Never raises: without an answer from calibre, "error" says why."""
    empty = {"plugins": [], "problems": [], "notice": None, "error": None}
    names, readable = _listed()
    if not names and readable and not _zips():
        return empty
    if not refresh:
        data = _cached(_fingerprint())
        if data is not None:
            return data
    try:
        with _locked():
            if not refresh:
                data = _cached(_fingerprint())   # another process just asked
                if data is not None:
                    return data
            notice = _set_aside_damaged_list()
            reply = _run({"op": "sync"}, HELPER_TIMEOUT)
            if reply.get("error"):
                raise PluginError("calibre_failed", reply["error"], 500)
            return _store(reply, notice)
    except (PluginError, OSError) as ex:
        return dict(empty, error=str(ex))


def _change(request: dict) -> dict:
    with _locked():
        notice = _set_aside_damaged_list()
        reply = _run(request, HELPER_TIMEOUT)
        if reply.get("error") == "not_installed":
            raise PluginError("not_installed", "No plugin with that name is installed", 404)
        if reply.get("error"):
            raise PluginError("calibre_failed", reply["error"], 500)
        data = _store(reply, notice)
    return dict(data, added=reply.get("added") or [])


def update(name: str, *, enabled: Optional[bool] = None, customization: Optional[str] = None) -> dict:
    return _change({"op": "update", "name": name, "enabled": enabled, "customization": customization})


def remove(name: str) -> dict:
    return _change({"op": "remove", "name": name})


# ── installing ────────────────────────────────────────────────────────────
def _is_plugin_zip(path) -> bool:
    try:
        with zipfile.ZipFile(path) as zf:
            return any(n == "__init__.py" for n in zf.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def _safe_parts(name: str) -> Optional[List[str]]:
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or name.startswith("/") or ".." in parts or ":" in parts[0]:
        return None
    return parts


def _settings_root(names: List[str]) -> Optional[List[str]]:
    """The folder inside a zipped calibre settings folder that holds the plugin zips."""
    for name in names:
        parts = _safe_parts(name)
        if parts and parts[-1].lower().endswith(".zip") and len(parts) >= 2 and parts[-2] == "plugins":
            return parts[:-1]
    for name in names:
        parts = _safe_parts(name)
        if parts and parts[-1].lower().endswith(".zip"):
            return parts[:-1]
    return None


def _unpack_folder(path: str, work: str):
    """Split a zipped calibre plugins folder (or the settings folder above it) into
    (plugin zips, [(relative path, settings file)], customize.py.json or None)."""
    plugins, settings, listed = [], [], None
    with zipfile.ZipFile(path) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
            raise PluginError("too_large", "That zip holds more than a Calibre plugins folder should", 413)
        root = _settings_root([i.filename for i in infos])
        if root is None:
            raise PluginError("not_a_plugin", "That zip is neither a Calibre plugin nor a Calibre plugins folder")
        for info in infos:
            parts = _safe_parts(info.filename)
            if parts is None or stat.S_ISLNK(info.external_attr >> 16) or "__MACOSX" in parts \
                    or parts[-1].startswith("._") or parts[-1] == ".DS_Store":
                continue
            if parts[-1] == "customize.py.json" and parts[:-1] in (root, root[:-1]):
                target = os.path.join(work, "customize.py.json")
                listed = target
            elif parts[:len(root)] == root:
                relative = parts[len(root):]
                target = os.path.join(work, "files", *relative)
                if len(relative) == 1 and relative[0].lower().endswith(".zip"):
                    plugins.append(target)
                else:
                    settings.append((os.path.join(*relative), target))
            else:
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return plugins, settings, listed


def _merge_list(path: str) -> None:
    """Take over which plugins were off and their one-line settings from a desktop
    customize.py.json. Its file paths belong to the other computer and are left out."""
    try:
        with open(path, encoding="utf-8") as fh:
            theirs = json.load(fh)
        if not isinstance(theirs, dict):
            return
    except (OSError, ValueError):
        return
    try:
        with open(customize_file(), encoding="utf-8") as fh:
            ours = json.load(fh)
    except (OSError, ValueError):
        ours = {}
    custom = theirs.get("plugin_customization")
    if isinstance(custom, dict):
        ours["plugin_customization"] = {**(ours.get("plugin_customization") or {}), **custom}
    names = set(theirs.get("plugins") or {})
    for key in ("disabled_plugins", "enabled_plugins"):
        value = theirs.get(key)
        if isinstance(value, dict) and isinstance(value.get("__value__"), list):
            mine = (ours.get(key) or {}).get("__value__") or []
            merged = sorted(set(mine) | {n for n in value["__value__"] if n in names})
            ours[key] = {"__class__": "set", "__value__": merged}
    tmp = customize_file() + ".cwa-tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(ours, fh, indent=2)
    os.replace(tmp, customize_file())


def install(files: List[tuple]) -> dict:
    """Install uploads: [(file name, path)]. Each is a plugin zip, a plugin's .json settings
    file, or a zip of a desktop calibre's plugins folder."""
    plugins, settings, lists = [], [], []
    with tempfile.TemporaryDirectory(prefix="cwa-plugin-upload-") as work:
        for n, (name, path) in enumerate(files):
            name = os.path.basename(name.replace("\\", "/"))
            if name.lower() == "customize.py.json":
                lists.append(path)
            elif name.lower().endswith(".json"):
                try:
                    with open(path, encoding="utf-8") as fh:
                        json.load(fh)
                except (OSError, ValueError):
                    raise PluginError("bad_settings", f"{name} is not valid JSON")
                settings.append((name, path))
            elif _is_plugin_zip(path):
                target = os.path.join(work, str(n), name)   # errors name the file they uploaded
                os.makedirs(os.path.dirname(target))
                shutil.copyfile(path, target)
                plugins.append(target)
            elif zipfile.is_zipfile(path):
                try:
                    inside, more, listed = _unpack_folder(path, os.path.join(work, str(n)))
                except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error):
                    # cut short, password protected or packed in a way Python can't read
                    raise PluginError("bad_zip", f"{name} can't be unpacked. Is it damaged or password protected?")
                plugins += inside
                settings += more
                lists += [listed] if listed else []
            else:
                raise PluginError("not_a_plugin", f"{name} is not a Calibre plugin (a .zip) or its settings (a .json)")
        try:
            os.makedirs(plugins_folder(), exist_ok=True)
            with _locked():
                _set_aside_damaged_list()
                for relative, source in settings:
                    target = os.path.join(plugins_folder(), relative)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copyfile(source, target)
                for listed in lists:
                    _merge_list(listed)
        except OSError as ex:
            raise PluginError("read_only", f"CWA can't write to {plugins_folder()} ({ex.strerror})", 409)
        return dict(_change({"op": "add", "paths": plugins}), settings_files=len(settings) + len(lists))


# ── ingest ────────────────────────────────────────────────────────────────
def _active(plugins) -> List[dict]:
    return [p for p in plugins if p["enabled"] and not p["error"]]


def _handles(types, ext) -> bool:
    return ext in types or "*" in types


def runs_on_import(ext: str) -> bool:
    """True when a plugin changes files of this format as they are imported."""
    ext = ext.lower().lstrip(".")
    return any(_handles(p["import_types"], ext) for p in _active(inventory()["plugins"]))


def wants_calibredb(ext: str) -> bool:
    """True when adding this format must go through calibredb, because a plugin acts on the
    finished import: calibre hands it the open library. Plugins that only change the file
    run before CWA's own fast EPUB import (run_imports)."""
    ext = ext.lower().lstrip(".")
    return any(p["after_every_import"] or _handles(p["after_import_types"], ext)
               for p in _active(inventory()["plugins"]))


def can_read(ext: str) -> bool:
    """True when a plugin lets calibre open this format, on import or for a conversion."""
    ext = ext.lower().lstrip(".")
    return any(_handles(p["file_types"], ext) for p in _active(inventory()["plugins"])
               if {"import", "convert", "input"} & set(p["runs"]))


def converts_from(fmt: Optional[str]) -> bool:
    """True for a stored book in a plugin-only format that a plugin can convert."""
    ext = (fmt or "").lower()
    if ext not in PLUGIN_FORMATS:
        return False
    return any(_handles(p["file_types"], ext) for p in _active(inventory()["plugins"])
               if {"convert", "input"} & set(p["runs"]))


def is_on(name: str) -> bool:
    """True when this plugin is installed, turned on and loads."""
    if name + ".zip" not in _zips() and name not in _listed()[0]:
        return False   # spares asking calibre
    return any(p["name"] == name for p in _active(inventory()["plugins"]))


def plugin_file(name: str) -> str:
    """The plugin's zip. In a read-only plugins folder it may have another file name."""
    own = os.path.join(plugins_folder(), name + ".zip")
    if not os.path.exists(own):
        try:
            with open(customize_file(), encoding="utf-8") as fh:
                return json.load(fh)["plugins"][name]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return own


def run_imports(books: List[tuple]) -> dict:
    """Run the import plugins on [(path, folder for a new file)], as calibre does when it
    adds books, in one calibre process: starting it is most of the cost. Returns {"books":
    [{"path": the file to import, "plugins": names that ran} or {"error"}], "output": what
    the plugins printed}."""
    timeout = IMPORT_TIMEOUT + IMPORT_TIMEOUT_PER_BOOK * (len(books) - 1)
    reply = _run({"op": "import", "books": [{"path": path, "out": out} for path, out in books]}, timeout)
    if reply.get("error"):
        raise PluginError("plugin_failed", reply["error"], 500)
    return reply


def run_import(path: str, out: str) -> dict:
    """run_imports() for one book: {"path", "plugins", "output"}."""
    reply = run_imports([(path, out)])
    book = reply["books"][0]
    if book.get("error"):
        raise PluginError("plugin_failed", book["error"], 500)
    return dict(book, output=reply["output"])


# ── DRM ───────────────────────────────────────────────────────────────────
# Encryption that does not stop a reader opening the book (font obfuscation).
_HARMLESS_ALGORITHMS = ("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC")
_MAX_MANIFEST_BYTES = 1024 * 1024


def reject_drm() -> bool:
    """Opt-in: keep EPUBs that are still DRM-protected out of the library."""
    return os.environ.get("CWA_INGEST_REJECT_DRM", "").strip().lower() in ("1", "true", "yes", "on")


def epub_drm_scheme(path: str) -> Optional[str]:
    """Name the DRM on an EPUB, or None when it opens without a key. Only content encryption
    counts: font obfuscation and a leftover rights.xml do not. Never raises: a file that
    can't be read returns None, and calibre reports its own error."""
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "META-INF/encryption.xml" not in names:
                return None
            with z.open("META-INF/encryption.xml") as fh:
                raw = fh.read(_MAX_MANIFEST_BYTES)
    except Exception:  # not a zip, bad deflate stream, I/O error
        return None
    xml = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8", "replace")
    xml = re.sub(r"<!--.*?-->", "", xml, flags=re.DOTALL)
    algorithms = re.findall(r"""<(?:\w+:)?(?:EncryptionMethod|Encryption)\b[^>]*\bAlgorithm\s*=\s*["']([^"']+)""", xml)
    if all(a.startswith(_HARMLESS_ALGORITHMS) for a in algorithms):
        return None
    if "META-INF/rights.xml" in names:
        return "Adobe ADEPT"
    if "META-INF/license.lcpl" in names:
        return "Readium LCP"
    if "META-INF/sinf.xml" in names:
        return "Apple FairPlay"
    return "unknown"
