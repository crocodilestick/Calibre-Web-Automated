# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The database side of "Restore Calibre database" (cps/admin.py: restore_calibre_db).

metadata.db and app.db are in WAL mode and open in every web worker, so the newest changes can
be in the -wal file alone, and a file swapped under those connections gets mixed up with the old
-wal. Everything here goes through SQLite's own backup instead of copying or renaming files.
"""

import os
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

HELPER = Path(__file__).with_name("restore_helper.py")
REBUILD_TIMEOUT = 4 * 3600     # calibre reads and writes every book


def back_up_database(source, target):
    """Copy a database with the changes that are still in its -wal file."""
    try:
        with closing(sqlite3.connect(source, timeout=30)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
    except sqlite3.DatabaseError:       # damaged: keep the files as they are
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(source + suffix):
                shutil.copy2(source + suffix, target + suffix)


def is_healthy(database):
    try:
        with closing(sqlite3.connect(database, timeout=30)) as con:
            return con.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        return False


def rebuild(calibre_debug, books_dir, out_dir, env):
    """Rebuild metadata.db from the metadata.opf files in books_dir, in the empty folder out_dir.
    Returns (the new file, or None when it failed, and what calibre said)."""
    # The override would point calibre's scratch library at the live metadata.db.
    env = {name: value for name, value in env.items() if name != "CALIBRE_OVERRIDE_DATABASE_PATH"}
    result = subprocess.run([calibre_debug, "-e", str(HELPER), books_dir, out_dir], env=env, text=True,
                            encoding="utf-8", errors="replace", capture_output=True, timeout=REBUILD_TIMEOUT)
    rebuilt = os.path.join(out_dir, "metadata.db")
    done = result.returncode == 0 and is_healthy(rebuilt)
    return rebuilt if done else None, (result.stdout or "") + (result.stderr or "")


def left_out(live, rebuilt, books_dir):
    """The book folders that hold books and are not in the rebuilt database: calibre skips a folder
    without a readable metadata.opf. While the live database can be read, only its own books count,
    so a leftover folder of a deleted book does not."""
    found = set(_book_paths(rebuilt))
    if is_healthy(live):
        candidates = _book_paths(live)
    else:
        candidates = [str(folder.relative_to(books_dir)) for folder in Path(books_dir).glob("*/* ([0-9]*)")]
    return sorted(path for path in candidates if path not in found and _holds_a_book(os.path.join(books_dir, path)))


def _book_paths(database):
    with closing(sqlite3.connect(database, timeout=30)) as con:
        return [path for path, in con.execute("SELECT path FROM books")]


def has_books(database):
    return bool(_book_paths(database))


def _holds_a_book(folder):
    try:
        return any(entry.is_file() and entry.name not in ("cover.jpg", "metadata.opf")
                   for entry in os.scandir(folder))
    except OSError:
        return False


def replace_contents(rebuilt, live):
    """Put the rebuilt database into the live file. Open connections see the new content after their
    next read. False when the live file was too damaged for that and had to be emptied first: open
    connections are of no use then, so the server has to restart."""
    try:
        _copy_into(rebuilt, live)
        return True
    except sqlite3.DatabaseError:
        for suffix in ("-wal", "-shm"):
            if os.path.exists(live + suffix):
                os.remove(live + suffix)
        os.truncate(live, 0)
        _copy_into(rebuilt, live)
        return False


def _copy_into(source, target):
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target, timeout=60)) as dst:
        src.backup(dst)
