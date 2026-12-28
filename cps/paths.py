# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Every filesystem location CWA uses, in one place.

Standard library only: the automation scripts load this file without
importing the ``cps`` package (and with it Flask). Use
``scripts/cwa_paths.py`` from there.

Each location resolves in this order, first hit wins:

1. a ``CWA_*`` environment variable (or an older alias such as
   ``CALIBRE_DBPATH``, ``CWA_DB_PATH`` or ``WATCH_FOLDER``)
2. a stored setting: for the library, ``app.db`` (Settings, written by
   ``cwa-auto-library`` too)
3. an old ``dirs.json`` beside the code, if one is still there: deprecated,
   no longer shipped or written, read until CWA 5.1 (cwa_init warns)
4. the Docker default

Inside the Docker image every default matches the old hard-coded value, so
nothing moves for existing installs. Values are read on each call, so a test
or a long-running process sees environment changes; none of the lookups is
expensive.
"""

import json
import os
import re
import shutil
import sqlite3
import tempfile

# The code root: the directory that holds cps/ and scripts/.
# In the image this is /app/calibre-web-automated.
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DOCKER_APP_DIR = "/app/calibre-web-automated"

DEFAULT_CONFIG_DIR = "/config"
DEFAULT_LIBRARY_DIR = "/calibre-library"
DEFAULT_INGEST_DIR = "/cwa-book-ingest"
DEFAULT_ORIGINALS_DIR = "/cwa-originals"


def _env(*names):
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def in_docker_layout():
    """True when the code sits where the image puts it."""
    return os.path.realpath(APP_DIR) == DOCKER_APP_DIR


def app_dir():
    return APP_DIR


def scripts_dir():
    return os.path.join(APP_DIR, "scripts")


def config_dir():
    """app.db, cwa.db, logs, processed_books/, user_profiles.json, ingest state."""
    return _env("CWA_CONFIG_DIR", "CALIBRE_DBPATH") or DEFAULT_CONFIG_DIR


def config_path(*parts):
    return os.path.join(config_dir(), *parts)


def app_db_path():
    # CWA_APP_DB_PATH is honoured as ingest_processor always did.
    return _env("CWA_APP_DB_PATH") or config_path("app.db")


def cwa_db_dir():
    # CWA_DB_PATH is the older name and points at the directory, not the file.
    return _env("CWA_DB_PATH") or config_dir()


def cwa_db_path():
    return os.path.join(cwa_db_dir(), "cwa.db")


def processed_books_dir(*parts):
    return config_path("processed_books", *parts)


def dirs_json_path():
    return _env("CWA_DIRS_JSON") or os.path.join(APP_DIR, "dirs.json")


def _dirs_json():
    try:
        with open(dirs_json_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _app_db_setting(column):
    path = app_db_path()
    if not os.path.isfile(path):
        return None
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute(f"SELECT {column} FROM settings LIMIT 1").fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    if row and row[0]:
        return str(row[0]).strip() or None
    return None


def library_dir():
    """The Calibre library (the folder holding metadata.db)."""
    # The admin setting wins; cwa-auto-library writes it on every boot.
    return (_env("CWA_LIBRARY_DIR")
            or _app_db_setting("config_calibre_dir")
            or (_dirs_json().get("calibre_library_dir") or "").strip()
            or DEFAULT_LIBRARY_DIR)


def library_mount_dir():
    """Where cwa-auto-library searches for a library (the mounted volume).

    Unlike library_dir(), this ignores stored settings: the stored value is
    the answer of the last search, not where to search.
    """
    return _env("CWA_LIBRARY_DIR") or DEFAULT_LIBRARY_DIR


def empty_library_dir():
    """The blank app.db and metadata.db shipped with the code."""
    return os.path.join(APP_DIR, "empty_library")


def metadata_db_path():
    return os.path.join(library_dir(), "metadata.db")


def ingest_dir():
    """The watched ingest folder."""
    return (_env("CWA_INGEST_DIR", "WATCH_FOLDER")
            or (_dirs_json().get("ingest_folder") or "").strip()
            or DEFAULT_INGEST_DIR)


def originals_dir():
    """The folder CWA imports copies from and never changes: the one the admin set or mounted,
    else default_originals_dir(). CWA creates only the default: a set folder that is missing is
    a mount that failed, and /cwa-originals without a mount is lost with the container."""
    chosen = _env("CWA_ORIGINALS_DIR")
    if chosen:
        return chosen
    return DEFAULT_ORIGINALS_DIR if os.path.isdir(DEFAULT_ORIGINALS_DIR) else default_originals_dir()


def default_originals_dir():
    """In the config folder, because every install has that one mounted."""
    return config_path("originals")


def conversion_tmp_dir():
    return (_env("CWA_TMP_DIR")
            or (_dirs_json().get("tmp_conversion_dir") or "").strip()
            or config_path(".cwa_conversion_tmp"))


def state_dir():
    """Files CWA writes for itself (notices, metadata change logs).

    In the image these live beside the code (/app, /app/calibre-web-automated)
    and reset when the image updates; elsewhere they go under the config dir.
    """
    env = _env("CWA_STATE_DIR")
    if env:
        return env
    if in_docker_layout():
        return os.path.dirname(DOCKER_APP_DIR)  # /app
    return config_path(".cwa")


def metadata_change_logs_dir():
    if _env("CWA_STATE_DIR") or not in_docker_layout():
        return os.path.join(state_dir(), "metadata_change_logs")
    return os.path.join(APP_DIR, "metadata_change_logs")


def metadata_temp_dir():
    if _env("CWA_STATE_DIR") or not in_docker_layout():
        return os.path.join(state_dir(), "metadata_temp")
    return os.path.join(APP_DIR, "metadata_temp")


def runtime_dir():
    """Locks, the internal API token, marker files. /tmp in the image."""
    return _env("CWA_RUNTIME_DIR") or tempfile.gettempdir()


def runtime_path(name):
    return os.path.join(runtime_dir(), name)


def release_file(name):
    """Version files baked into the image, e.g. ``CWA_RELEASE``."""
    return os.path.join(_env("CWA_RELEASE_DIR") or "/app", name)


def calibre_config_dir():
    """calibre's own settings folder: plugins/, customize.py.json, tweaks. The same one for
    every calibre CWA starts, so a plugin works on import and on Convert alike."""
    return _env("CALIBRE_CONFIG_DIRECTORY") or config_path(".config", "calibre")


def calibre_env(base=None):
    """Environment for calibre tools: HOME under the config dir, calibre's settings folder
    (calibre_config_dir) and, when running as root, Qt WebEngine's --no-sandbox, without
    which Chromium refuses to start and EPUB to PDF conversion fails (#1247). Setting that
    variable replaces the arguments calibre passes itself, so its --disable-gpu has to be
    repeated, or the conversion aborts on a machine without a GPU."""
    env = dict(os.environ if base is None else base)
    env["HOME"] = config_dir()
    if not env.get("CALIBRE_CONFIG_DIRECTORY"):
        env["CALIBRE_CONFIG_DIRECTORY"] = calibre_config_dir()
    flags = env.get("QTWEBENGINE_CHROMIUM_FLAGS", "").split()
    if hasattr(os, "geteuid") and os.geteuid() == 0 and "--no-sandbox" not in flags:
        flags.append("--no-sandbox")
    if flags:
        if "--disable-gpu" not in flags:
            flags.append("--disable-gpu")
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(flags)
    return env


_CONVERT_ARG_RE = re.compile(r"(--[\w-]+)(?:(\s(?:(\".+\")|(?:.+?)))(?:\s|$))?",
                             re.IGNORECASE | re.UNICODE)


def parse_convert_args(raw):
    """Split the admin's "Calibre E-Book Converter Settings" into ebook-convert
    arguments, the way the web app's manual conversion does."""
    args = []
    for flag, value, _quoted in _CONVERT_ARG_RE.findall(raw or ""):
        args.append(flag.strip())
        if value:
            args.append(value.strip().strip('"'))
    return args


def no_stock_cover_args(target):
    """For a book without a cover, calibre draws its ribbon cover into the EPUB it makes, and
    CWA then took that for the book's own. Only calibre's EPUB output knows this option."""
    return ["--no-default-epub-cover"] if str(target).rsplit(".", 1)[-1].lower() == "epub" else []


COMIC_FORMATS = ("cbz", "cbr", "cb7", "cbc")
# ebook-convert's switches for comic pages. An admin who set one of them decides.
_COMIC_SWITCHES = {"--colors", "--comic-image-size", "--despeckle", "--disable-trim", "--dont-grayscale",
                   "--dont-normalize", "--dont-sharpen", "--keep-aspect-ratio", "--landscape", "--no-process",
                   "--output-format", "--wide", "--right2left", "--no-sort"}


def comic_args(source, extra=()):
    """Comic pages go into the new book as they are. Left to itself, calibre turns them grey,
    trims them and squeezes them to the size of an old e-reader's screen. Only calibre's comic
    input knows the switch. extra: the admin's own arguments."""
    if str(source).rsplit(".", 1)[-1].lower() not in COMIC_FORMATS or _COMIC_SWITCHES & set(extra):
        return []
    return ["--no-process"]


def calibre_convert_args(target="", source=""):
    """Extra ebook-convert arguments for the automatic converters (ingest auto-convert,
    library converter): the admin setting (#1098), no stock cover, and comics in full quality.
    target: the new file, source: the one it is made from."""
    extra = parse_convert_args(_app_db_setting("config_calibre"))
    return no_stock_cover_args(target) + comic_args(source, extra) + extra


# Where CWA looks for calibre besides PATH: what `cwa install-calibre` (and the
# Settings > Server card) unpacks into, the image's copy, calibre's own default.
CALIBRE_DIRS = ("/app/calibre", "/opt/calibre")
KEPUBIFY_PATHS = ("/usr/bin/kepubify", "/usr/local/bin/kepubify",
                  "/opt/kepubify/kepubify-linux-64bit", "/opt/kepubify/kepubify-linux-arm64")
# unrar first: unar 1.10.8 (Debian 13) fails partway through comic-sized RAR5 files
# (tested 2026-12-21: 8 of 40 pages read where unrar read all 40), and every new CBR is RAR5.
RAR_TOOLS = ("unrar", "unar")
RAR_DIRS = ("/usr/bin", "/usr/local/bin")


def _executable(path):
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def calibre_install_dir():
    """Where `cwa install-calibre` puts calibre: <config>/.cwa/calibre on a pip install."""
    return _env("CWA_CALIBRE_INSTALL_DIR") or os.path.join(state_dir(), "calibre")


def _calibre_known_dirs():
    yield calibre_install_dir()
    yield from CALIBRE_DIRS


def calibre_dir(legacy=None):
    """The folder holding calibre's tools (calibredb, ebook-convert, ebook-meta), or "".

    Detected on every call, so installing calibre while CWA runs needs no restart and
    no setting: CWA_CALIBRE_DIR, else calibredb on PATH, else CWA's own install dir,
    /app/calibre or /opt/calibre. ``legacy`` is a folder an older CWA stored in its
    settings; it is used only when nothing else is found, so a stale value can never
    win over a working calibre.
    """
    env = _env("CWA_CALIBRE_DIR")
    if env:
        return env
    found = shutil.which("calibredb")
    if found:
        return os.path.dirname(found)
    for base in _calibre_known_dirs():
        if _executable(os.path.join(base, "calibredb")):
            return base
    if legacy and _executable(os.path.join(legacy, "calibredb")):
        return legacy
    return ""


def find_calibre_tool(name, legacy=None):
    """Full path of a calibre tool, or "" when there is none. The tool is taken from
    the same folder as calibredb, so the converter can never drift away from it."""
    base = calibre_dir(legacy)
    if base and _executable(os.path.join(base, name)):
        return os.path.join(base, name)
    found = shutil.which(name)
    if found:
        return found
    for base in _calibre_known_dirs():
        if _executable(os.path.join(base, name)):
            return os.path.join(base, name)
    return ""


def calibre_bin(name):
    """Full path of a Calibre tool (calibredb, ebook-convert, ebook-polish...).

    As find_calibre_tool(), but falls back to the bare name so the error names
    the missing tool.
    """
    env = _env("CWA_CALIBRE_DIR")
    if env:
        return os.path.join(env, name)
    return find_calibre_tool(name) or name


def kepubify_path(legacy=None):
    """kepubify, or "": CWA_KEPUBIFY_PATH, PATH, then the usual install places."""
    env = _env("CWA_KEPUBIFY_PATH")
    if env:
        return env
    found = shutil.which("kepubify")
    if found:
        return found
    for candidate in (os.path.join(calibre_install_dir(), "kepubify"),) + KEPUBIFY_PATHS:
        if _executable(candidate):
            return candidate
    return legacy if _executable(legacy) else ""


def rar_tool_path(legacy=None):
    """unrar or unar (CBR comics), or "": CWA_UNRAR_PATH, PATH, then /usr/bin, /usr/local/bin."""
    env = _env("CWA_UNRAR_PATH")
    if env:
        return env
    for name in RAR_TOOLS:
        found = shutil.which(name)
        if found:
            return found
    for base in RAR_DIRS:
        for name in RAR_TOOLS:
            if _executable(os.path.join(base, name)):
                return os.path.join(base, name)
    return legacy if _executable(legacy) else ""


def tool_bin(name, env_var):
    """kepubify, unrar: an explicit env var, else PATH, else the bare name."""
    if name == "kepubify":
        return kepubify_path() or name
    return _env(env_var) or shutil.which(name) or name
