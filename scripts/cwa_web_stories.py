# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Web stories people follow: one row per story in cwa.db.

A story starts WAITING, is downloaded by the job worker, goes through the ingest folder like any
other new book (IMPORTING), and is FOLLOWING once that book is in the library. From then on it is
checked once a day (scripts/cwa_story_jobs.py). The API is cps/api/web_stories.py.

Standard library only.
"""

import json
import time
import uuid

import cwa_external_downloads as downloads
from cwa_jobs import LANE_STORY

WAITING, IMPORTING, FOLLOWING, PAUSED, FAILED = "waiting", "importing", "following", "paused", "failed"

JOB_KIND = "web_story"
# The calibre plugin that knows the story sites. Everything here is off without it.
PLUGIN = "FanFicFare"
_REF = "story-"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cwa_web_stories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_ref TEXT NOT NULL UNIQUE,
    url TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL DEFAULT '',
    libraries TEXT,
    adult INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'waiting',
    title TEXT NOT NULL DEFAULT '',
    authors TEXT NOT NULL DEFAULT '',
    site TEXT NOT NULL DEFAULT '',
    chapters INTEGER,
    finished INTEGER NOT NULL DEFAULT 0,
    book_id INTEGER,
    book_uuid TEXT,
    error TEXT,
    error_code TEXT,
    next_check REAL NOT NULL DEFAULT 0,
    checked_at REAL,
    updated_at REAL,
    created_at REAL NOT NULL
);
"""
# url: as the site writes it once the story was found. libraries: JSON list of ids. user_*: who
# added it. finished: the author marked it complete. next_check, checked_at, updated_at (last new chapters), created_at: unix time.

_FIELDS = {"url", "adult", "state", "title", "authors", "site", "chapters", "finished", "book_id", "book_uuid",
           "error", "error_code", "next_check", "checked_at", "updated_at"}


class _connect:
    def __enter__(self):
        self._open = downloads._connect()
        con = self._open.__enter__()
        con.execute(_SCHEMA)
        if "libraries" not in {row[1] for row in con.execute("PRAGMA table_info(cwa_web_stories)")}:
            con.execute("ALTER TABLE cwa_web_stories ADD COLUMN libraries TEXT")
        return con

    def __exit__(self, *exc):
        return self._open.__exit__(*exc)


def add(url, *, user_id, user_name="", libraries=None, adult=False):
    now = time.time()
    with _connect() as con:
        cur = con.execute("INSERT INTO cwa_web_stories (client_ref, url, user_id, user_name, libraries,"
                          " adult, next_check, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                          (_REF + uuid.uuid4().hex, url, int(user_id), user_name or "",
                           json.dumps(libraries) if libraries is not None else None, int(adult), now, now))
        return dict(con.execute("SELECT * FROM cwa_web_stories WHERE id = ?", (cur.lastrowid,)).fetchone())


def get(story_id):
    with _connect() as con:
        row = con.execute("SELECT * FROM cwa_web_stories WHERE id = ?", (int(story_id),)).fetchone()
    return dict(row) if row else None


def find(url, but=None):
    """The story with this address, other than the one with id ``but``."""
    with _connect() as con:
        row = con.execute("SELECT * FROM cwa_web_stories WHERE url = ? AND id IS NOT ? ORDER BY id", (url, but)).fetchone()
    return dict(row) if row else None


def entries(user_id=None):
    """Newest first; ``user_id`` None for everyone's."""
    with _connect() as con:
        rows = con.execute("SELECT * FROM cwa_web_stories WHERE ? IS NULL OR user_id = ? ORDER BY id DESC",
                           (user_id, user_id)).fetchall()
    return [dict(r) for r in rows]


def due(now=None):
    """Stories to download or check now, longest waiting first."""
    with _connect() as con:
        rows = con.execute("SELECT * FROM cwa_web_stories WHERE state IN (?, ?) AND next_check <= ? ORDER BY next_check",
                           (WAITING, FOLLOWING, time.time() if now is None else now)).fetchall()
    return [dict(r) for r in rows]


def update(story_id, only_in=None, **fields):
    """Change a story. With ``only_in``, only while it is in one of those states. True if it was changed."""
    unknown = set(fields) - _FIELDS
    if unknown:
        raise ValueError("cannot set {}".format(", ".join(sorted(unknown))))
    states = tuple(only_in or ())
    where = " AND state IN ({})".format(", ".join("?" * len(states))) if states else ""
    with _connect() as con:
        cur = con.execute("UPDATE cwa_web_stories SET {} WHERE id = ?{}".format(
            ", ".join(f"{name} = ?" for name in fields), where), (*fields.values(), int(story_id), *states))
        return cur.rowcount > 0


def remove(story_id):
    with _connect() as con:
        return con.execute("DELETE FROM cwa_web_stories WHERE id = ?", (int(story_id),)).rowcount > 0


def hand_over(user_id, heir_id, heir_name):
    """The account is being deleted: its stories, and their books, stay followed by ``heir_id``."""
    with _connect() as con:
        con.execute("UPDATE cwa_web_stories SET user_id = ?, user_name = ?, libraries = NULL WHERE user_id = ?",
                    (int(heir_id), heir_name or "", int(user_id)))


def owns_ref(client_ref):
    return str(client_ref or "").startswith(_REF)


def record_import(client_ref, book_id=None, error=None):
    """Ingest is done with a story's file: remember the book it became, or why there is none."""
    changes = {"state": FAILED, "error_code": "import", "error": error or "The book could not be imported"}
    if book_id is not None:
        changes = {"state": FOLLOWING, "error_code": None, "error": None, "book_id": int(book_id)}
    with _connect() as con:
        cur = con.execute("UPDATE cwa_web_stories SET {} WHERE client_ref = ?".format(
            ", ".join(f"{name} = ?" for name in changes)), (*changes.values(), client_ref))
        return cur.rowcount > 0


def followed_books():
    """The ids of the books that followed stories keep up to date."""
    with _connect() as con:
        return {row[0] for row in con.execute("SELECT book_id FROM cwa_web_stories WHERE book_id IS NOT NULL")}


def replace_book(from_id, to_id):
    """New chapters of a story go to book ``to_id``, which takes the place of ``from_id``."""
    with _connect() as con:
        con.execute("UPDATE cwa_web_stories SET book_id = ?, book_uuid = NULL WHERE book_id = ?",
                    (int(to_id), int(from_id)))


def queue(store, story_id):
    """Have the job worker download or check this story, unless that is queued already."""
    return store.enqueue(JOB_KIND, {"id": int(story_id)}, lane=LANE_STORY, dedupe_key=f"{JOB_KIND}:{int(story_id)}",
                         max_attempts=2, created_by="web-stories")
