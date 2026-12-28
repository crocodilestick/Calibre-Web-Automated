# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Books people wait for (the Upcoming list): what they are, when they come out, when to look next.

One row per book in cwa.db, however many people want it. Who wants it is in
cwa_external_downloads (``wanted_id``), one row per person, and those rows hold the state: a book
is being looked for while one of them is LOOKING. The logic is in cps/api/upcoming.py.

Standard library only.
"""

import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone

import cwa_external_downloads as downloads
from cwa_paths import paths

TYPED = "typed"  # ``date_source`` of a date a person typed: never overwritten by a provider

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cwa_wanted_books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    title TEXT NOT NULL,
    authors TEXT NOT NULL DEFAULT '[]',
    language TEXT,
    kind TEXT NOT NULL DEFAULT 'ebooks',
    series TEXT,
    series_index TEXT,
    isbns TEXT NOT NULL DEFAULT '[]',
    cover TEXT,
    provider TEXT,
    provider_id TEXT,
    release_date TEXT,
    date_rough INTEGER NOT NULL DEFAULT 0,
    date_source TEXT,
    next_check TEXT,
    next_try TEXT,
    last_try TEXT,
    tries INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    candidate TEXT,
    rejected TEXT NOT NULL DEFAULT '[]',
    release_key TEXT,
    confirmed INTEGER NOT NULL DEFAULT 0,
    grabbed_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cwa_wanted_books_key ON cwa_wanted_books(key);
"""
# authors, isbns: JSON lists. release_date: YYYY-MM-DD; date_rough: only the year is known.
# next_check: when to ask providers for the date again. next_try: when to search the sources.
# candidate: JSON of a find an admin has to judge. rejected: JSON list of release keys never to offer
# again. release_key, confirmed: the release being downloaded, and whether an admin picked it.

_JSON = ("authors", "isbns", "candidate", "rejected")
_FIELDS = ("title", "authors", "language", "series", "series_index", "isbns", "cover", "provider", "provider_id",
           "release_date", "date_rough", "date_source", "next_check", "next_try", "last_try", "tries", "last_error",
           "candidate", "rejected", "release_key", "confirmed", "grabbed_at")


@contextmanager
def _connect():
    with downloads._connect() as con:  # makes the requests table, which the queries below join
        con.executescript(_SCHEMA)
        yield con


def stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return stamp(datetime.now(timezone.utc))


def _row(row):
    if row is None:
        return None
    out = dict(row)
    for name in _JSON:
        out[name] = json.loads(out[name]) if out[name] else None
    return out


def _stored(fields):
    return {k: json.dumps(v) if k in _JSON and v is not None else v for k, v in fields.items()}


def add(*, key, title, authors, kind="ebooks", **fields):
    unknown = set(fields) - set(_FIELDS)
    if unknown:
        raise ValueError("cannot set {}".format(", ".join(sorted(unknown))))
    values = _stored(dict(fields, title=title, authors=list(authors), isbns=list(fields.get("isbns") or [])))
    values.update(key=key, kind=kind, created_at=now())
    with _connect() as con:
        cur = con.execute("INSERT INTO cwa_wanted_books ({}) VALUES ({})".format(
            ", ".join(values), ", ".join("?" * len(values))), list(values.values()))
        return _row(con.execute("SELECT * FROM cwa_wanted_books WHERE id = ?", (cur.lastrowid,)).fetchone())


def get(wanted_id):
    with _connect() as con:
        return _row(con.execute("SELECT * FROM cwa_wanted_books WHERE id = ?", (int(wanted_id),)).fetchone())


def get_many(ids):
    ids = sorted({int(i) for i in ids})
    out = {}
    with _connect() as con:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for row in con.execute("SELECT * FROM cwa_wanted_books WHERE id IN ({})".format(
                    ",".join("?" * len(chunk))), chunk):
                out[row["id"]] = _row(row)
    return out


def update(wanted_id, **fields):
    unknown = set(fields) - set(_FIELDS)
    if unknown:
        raise ValueError("cannot update {}".format(", ".join(sorted(unknown))))
    if fields:
        with _connect() as con:
            con.execute("UPDATE cwa_wanted_books SET {} WHERE id = ?".format(
                ", ".join("{} = ?".format(k) for k in fields)), list(_stored(fields).values()) + [int(wanted_id)])
    return get(wanted_id)


def _open_states():
    return tuple(s for s in downloads.STATES if s not in downloads.FINAL_STATES)


def find_open(key):
    """The book with this key somebody still waits for."""
    states = _open_states()
    with _connect() as con:
        return _row(con.execute(
            "SELECT w.* FROM cwa_wanted_books w WHERE w.key = ? AND EXISTS (SELECT 1 FROM cwa_external_downloads d"
            " WHERE d.wanted_id = w.id AND d.state IN ({})) ORDER BY w.id DESC LIMIT 1".format(
                ",".join("?" * len(states))), (key,) + states).fetchone())


def _due(column, limit):
    """Books somebody is looking for, with ``column`` in the past, and no download under way."""
    busy = tuple(s for s in _open_states() if s not in (downloads.WAITING, downloads.LOOKING))
    with _connect() as con:
        rows = con.execute(
            "SELECT w.* FROM cwa_wanted_books w WHERE w.{0} IS NOT NULL AND w.{0} <= ?"
            " AND EXISTS (SELECT 1 FROM cwa_external_downloads d WHERE d.wanted_id = w.id AND d.state = ?)"
            " AND NOT EXISTS (SELECT 1 FROM cwa_external_downloads d WHERE d.wanted_id = w.id AND d.state IN ({1}))"
            " ORDER BY w.{0}, w.id LIMIT ?".format(column, ",".join("?" * len(busy))),
            (now(), downloads.LOOKING) + busy + (int(limit),)).fetchall()
    return [_row(r) for r in rows]


def due_tries(limit=50):
    return _due("next_try", limit)


def due_checks(limit=50):
    return _due("next_check", limit)


def count_grabbed(since):
    """How many downloads started by themselves since this timestamp."""
    with _connect() as con:
        return con.execute("SELECT COUNT(*) FROM cwa_wanted_books WHERE grabbed_at >= ? AND confirmed = 0",
                           (since,)).fetchone()[0]


def count_candidates():
    """How many finds wait for an admin's "Is this it?"."""
    with _connect() as con:
        return con.execute(
            "SELECT COUNT(*) FROM cwa_wanted_books w WHERE w.candidate IS NOT NULL AND EXISTS"
            " (SELECT 1 FROM cwa_external_downloads d WHERE d.wanted_id = w.id AND d.state = ?)",
            (downloads.LOOKING,)).fetchone()[0]
