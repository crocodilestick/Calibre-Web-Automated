# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Rate-limit counters shared by every web worker, in a small SQLite file.

Flask-Limiter keeps its counters in memory unless a storage URI is set. With several
gunicorn workers each process would count on its own, so the login limit (and the OPDS
and Kobo limits) would allow N times as many attempts. When no URI is configured and
the server runs more than one web worker, the app points Flask-Limiter at this storage instead:

    cwasqlite:///<state dir>/.cwa-ratelimit.db

Only the fixed-window strategy (Flask-Limiter's default, the one CWA uses) is
supported. Importing this module registers the scheme with the limits library.
"""

import os
import sqlite3
import threading
import time

from limits.storage import Storage

SCHEME = "cwasqlite"
FILE_NAME = ".cwa-ratelimit.db"


def default_uri():
    from . import generation
    return f"{SCHEME}://" + os.path.join(generation.shared_dir(), FILE_NAME)


def wanted():
    """True when the shared storage should replace the in-memory default."""
    from . import web_workers
    return web_workers.several()


class SQLiteStorage(Storage):
    STORAGE_SCHEME = [SCHEME]

    def __init__(self, uri=None, wrap_exceptions=False, **options):
        super().__init__(uri, wrap_exceptions=wrap_exceptions, **options)
        path = (uri or "").split("://", 1)[-1]
        if not path:
            raise ValueError(f"{SCHEME} storage needs a file path, e.g. {SCHEME}:///tmp/limits.db")
        self.path = path
        self._local = threading.local()
        with self._tx() as con:
            con.execute("CREATE TABLE IF NOT EXISTS limits ("
                        "key TEXT PRIMARY KEY, count INTEGER NOT NULL, expires REAL NOT NULL)")

    @property
    def base_exceptions(self):
        return sqlite3.Error

    def _con(self):
        con = getattr(self._local, "con", None)
        if con is None:
            con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
            # Switching a new file to WAL can fail with "database is locked" at once, without
            # waiting on the busy timeout, when several workers start together: retry it.
            for attempt in range(100):
                try:
                    con.execute("PRAGMA journal_mode=WAL")
                    break
                except sqlite3.OperationalError as e:
                    if "locked" not in str(e) or attempt == 99:
                        raise
                    time.sleep(0.1)
            con.execute("PRAGMA synchronous=NORMAL")
            self._local.con = con
        return con

    class _Tx:
        def __init__(self, con):
            self.con = con

        def __enter__(self):
            self.con.execute("BEGIN IMMEDIATE")
            return self.con

        def __exit__(self, exc_type, exc, tb):
            self.con.execute("ROLLBACK" if exc_type else "COMMIT")
            return False

    def _tx(self):
        return self._Tx(self._con())

    def incr(self, key, expiry, amount=1):
        now = time.time()
        with self._tx() as con:
            con.execute("DELETE FROM limits WHERE key=? AND expires<=?", (key, now))
            con.execute("INSERT INTO limits(key, count, expires) VALUES (?, ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET count = count + excluded.count",
                        (key, amount, now + expiry))
            row = con.execute("SELECT count FROM limits WHERE key=?", (key,)).fetchone()
            # Keep the file small: drop other expired windows now and then.
            if int(now) % 60 == 0:
                con.execute("DELETE FROM limits WHERE expires<=?", (now,))
        return int(row[0])

    def get(self, key):
        row = self._con().execute("SELECT count FROM limits WHERE key=? AND expires>?",
                                  (key, time.time())).fetchone()
        return int(row[0]) if row else 0

    def get_expiry(self, key):
        now = time.time()
        row = self._con().execute("SELECT expires FROM limits WHERE key=? AND expires>?",
                                  (key, now)).fetchone()
        return float(row[0]) if row else now

    def check(self):
        try:
            self._con().execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def reset(self):
        with self._tx() as con:
            return con.execute("DELETE FROM limits").rowcount

    def clear(self, key):
        with self._tx() as con:
            con.execute("DELETE FROM limits WHERE key=?", (key,))
