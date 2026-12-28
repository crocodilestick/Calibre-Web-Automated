# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Bring another Calibre library into this one: Settings > Libraries > Another Calibre library.

This half looks at the other library and never writes into it, so a read-only mount is fine.
scripts/cwa_merge_jobs.py does the copying, through calibre itself. Standard library plus cwa_paths.
"""

import os
import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager

from cwa_paths import paths

JOB_KIND = "library_merge"
_SQLITE_FILES = ("metadata.db", "metadata.db-wal", "metadata.db-shm", "metadata.db-journal")


class MergeError(ValueError):
    """Why this folder can't be brought in, for the page."""


def books_dir() -> str:
    """Where CWA's book files are: another folder than metadata.db's in a split library."""
    if paths._app_db_setting("config_calibre_split"):
        return paths._app_db_setting("config_calibre_split_dir") or paths.library_dir()
    return paths.library_dir()


def _refuse(folder: str) -> None:
    if not folder or not os.path.isabs(folder) or not os.path.isdir(folder):
        raise MergeError("CWA can’t find this folder. In Docker it has to be mounted into the container first.")
    database = os.path.join(folder, "metadata.db")
    if not os.path.isfile(database):
        raise MergeError("This isn’t a Calibre library: there is no metadata.db in it.")
    if not os.access(database, os.R_OK):
        raise MergeError("CWA isn’t allowed to read this library. Give the user it runs as (PUID and PGID) access.")
    if os.path.samefile(database, paths.metadata_db_path()) or (
            os.path.isdir(books_dir()) and os.path.samefile(folder, books_dir())):
        raise MergeError("This is the library CWA already uses.")
    if paths._app_db_setting("config_use_google_drive"):
        raise MergeError("This doesn’t work with a library on Google Drive.")


def _snapshot(folder: str, target: str) -> None:
    """Copy metadata.db with the changes still in its -wal."""
    source = os.path.join(folder, "metadata.db")
    try:
        with closing(sqlite3.connect(f"file:{_quoted(source)}?mode=ro", uri=True, timeout=30)) as src, \
                closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
    except sqlite3.Error:
        # SQLite can't open a database in WAL mode in a read-only folder
        for suffix in ("", "-wal", "-journal"):
            if os.path.exists(target + suffix):
                os.remove(target + suffix)
            if os.path.exists(source + suffix):
                shutil.copyfile(source + suffix, target + suffix)
    try:
        with closing(sqlite3.connect(target)) as con:
            con.execute("SELECT id, uuid, title, path FROM books LIMIT 1").fetchone()
            if con.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("damaged")
    except sqlite3.Error:
        raise MergeError("The metadata.db in this folder is damaged. Open the library in Calibre and run "
                         "“Check library” first.") from None


def _quoted(path: str) -> str:
    return path.replace("%", "%25").replace("?", "%3f").replace("#", "%23")


@contextmanager
def open_library(folder: str):
    """A stand-in for the other library: a folder with a copy of its metadata.db and links to its
    book folders. calibre writes into every library it opens, and upgrades old databases."""
    _refuse(folder)
    base = paths.conversion_tmp_dir()
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        base = None
    with tempfile.TemporaryDirectory(prefix="cwa-merge-", dir=base) as work:
        _snapshot(folder, os.path.join(work, "metadata.db"))
        for name in os.listdir(folder):
            if name not in _SQLITE_FILES and not name.startswith("."):
                os.symlink(os.path.join(folder, name), os.path.join(work, name))
        yield work


def _columns(con) -> dict:
    return {label: (name, datatype, bool(multiple)) for label, name, datatype, multiple in con.execute(
        "SELECT label, name, datatype, is_multiple FROM custom_columns WHERE mark_for_delete = 0")}


def _books(con) -> list:
    """[(id, uuid, title and authors as compared here, path)]"""
    authors = {}
    for book_id, name in con.execute("SELECT l.book, a.name FROM books_authors_link l JOIN authors a ON a.id = l.author"):
        authors.setdefault(book_id, set()).add(name.casefold())
    return [(book_id, uuid, ((title or "").casefold().strip(), frozenset(authors.get(book_id, ()))), path)
            for book_id, uuid, title, path in con.execute("SELECT id, uuid, title, path FROM books ORDER BY id")]


def book_ids(library: str) -> list:
    with closing(sqlite3.connect(os.path.join(library, "metadata.db"))) as con:
        return [book_id for book_id, in con.execute("SELECT id FROM books ORDER BY id")]


def titles(library: str, ids: list) -> dict:
    with closing(sqlite3.connect(os.path.join(library, "metadata.db"))) as con:
        return dict(con.execute(f"SELECT id, title FROM books WHERE id IN ({','.join('?' * len(ids))})", ids))


def _cover_size(book_folder: str):
    """None when the book's folder isn't there. One question per book as a rule: on a network
    share each one takes its time."""
    try:
        return os.stat(os.path.join(book_folder, "cover.jpg")).st_size
    except OSError:
        return 0 if os.path.isdir(book_folder) else None


def look(folder: str) -> dict:
    """What bringing this library in would do. ``here`` is close to what calibre will say, which
    also sees through small differences in a title. Raises MergeError."""
    with open_library(folder) as library, closing(sqlite3.connect(os.path.join(library, "metadata.db"))) as con, \
            closing(sqlite3.connect(f"file:{_quoted(paths.metadata_db_path())}?mode=ro", uri=True, timeout=30)) as ours:
        theirs = _books(con)
        mine = _books(ours)
        uuids, names = {b[1] for b in mine}, {b[2] for b in mine}
        size = con.execute("SELECT COALESCE(SUM(uncompressed_size), 0) FROM data").fetchone()[0]
        covers = [_cover_size(os.path.join(folder, b[3])) for b in theirs]
        columns, have = _columns(con), _columns(ours)
        return {
            "folder": folder,
            "books": len(theirs),
            "here": sum(1 for b in theirs if b[1] in uuids or b[2] in names),
            "missing_files": covers.count(None),
            "bytes": size + sum(c or 0 for c in covers),
            "free": shutil.disk_usage(books_dir()).free,
            "new_columns": sorted(c[0] for label, c in columns.items() if label not in have),
            # the same lookup name for something else: calibre leaves these values out
            "other_columns": sorted(c[0] for label, c in columns.items() if label in have and c[1:] != have[label][1:]),
        }
