# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The next books in the library's series, as announced on Hardcover.

One row per series of the library in cwa_series, one per announced book in cwa_series_news, however
many people see them. What a person chose (follow a series, turn one off, hide a book) is kept by
user. The logic is in cps/api/series_news.py.

Standard library only.
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from cwa_paths import paths

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cwa_series (
    series_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    hardcover_id INTEGER,
    looked_up TEXT,
    checked TEXT
);
CREATE TABLE IF NOT EXISTS cwa_series_news (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id INTEGER NOT NULL,
    provider_id TEXT NOT NULL,
    title TEXT NOT NULL,
    authors TEXT NOT NULL DEFAULT '[]',
    position REAL NOT NULL,
    cover TEXT,
    release_date TEXT,
    date_rough INTEGER NOT NULL DEFAULT 0,
    date_source TEXT,
    date_checked TEXT,
    found TEXT NOT NULL,
    known INTEGER NOT NULL DEFAULT 0,
    told INTEGER NOT NULL DEFAULT 0,
    UNIQUE (series_id, provider_id)
);
CREATE TABLE IF NOT EXISTS cwa_series_choices (
    user_id INTEGER NOT NULL,
    series_id INTEGER NOT NULL,
    follow INTEGER NOT NULL,
    PRIMARY KEY (user_id, series_id)
);
CREATE TABLE IF NOT EXISTS cwa_series_hidden (
    user_id INTEGER NOT NULL,
    provider_id TEXT NOT NULL,
    PRIMARY KEY (user_id, provider_id)
);
CREATE TABLE IF NOT EXISTS cwa_series_state (name TEXT PRIMARY KEY, value TEXT);
"""
# series_id is Calibre's. hardcover_id: the same series there; NULL with looked_up set means it wasn't
# found. checked: when its next books were last asked for. known: the book was there at the first check
# of its series, so it is no news. told: people have had their message, or never get one.


@contextmanager
def _connect():
    """A connection for one ``with`` block: committed when it ends well, and always closed."""
    os.makedirs(paths.cwa_db_dir(), exist_ok=True)
    con = sqlite3.connect(os.path.join(paths.cwa_db_dir(), "cwa.db"), timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(_SCHEMA)
        with con:
            yield con
    finally:
        con.close()


def stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return stamp(datetime.now(timezone.utc))


def state(name):
    with _connect() as con:
        row = con.execute("SELECT value FROM cwa_series_state WHERE name = ?", (name,)).fetchone()
        return row["value"] if row else None


def set_state(name, value):
    with _connect() as con:
        con.execute("INSERT OR REPLACE INTO cwa_series_state VALUES (?, ?)", (name, value))


# ---- the library's series ------------------------------------------------------------

def sync(names):
    """Make cwa_series the library's series, {id: name}. A renamed one is looked up again."""
    with _connect() as con:
        have = {r["series_id"]: r["name"] for r in con.execute("SELECT series_id, name FROM cwa_series")}
        gone = [(i,) for i in have if i not in names]
        for table in ("cwa_series", "cwa_series_news", "cwa_series_choices"):
            con.executemany("DELETE FROM {} WHERE series_id = ?".format(table), gone)
        con.executemany("INSERT INTO cwa_series (series_id, name) VALUES (?, ?)",
                        [(i, n) for i, n in names.items() if i not in have])
        con.executemany("UPDATE cwa_series SET name = ?, looked_up = NULL WHERE series_id = ?",
                        [(n, i) for i, n in names.items() if i in have and have[i] != n])


def series():
    with _connect() as con:
        return {r["series_id"]: dict(r) for r in con.execute("SELECT * FROM cwa_series")}


def set_match(matches):
    """{series id: its id on Hardcover, or None when it isn't there}"""
    with _connect() as con:
        con.executemany("UPDATE cwa_series SET hardcover_id = ?, looked_up = ? WHERE series_id = ?",
                        [(h, now(), i) for i, h in matches.items()])


# ---- announced books -----------------------------------------------------------------

def _news(row):
    return dict(row, authors=json.loads(row["authors"]))


def store(series_id, books):
    """What Hardcover lists now for a series: new books come in, dropped ones go. A date a second
    source gave stays."""
    with _connect() as con:
        first = con.execute("SELECT checked FROM cwa_series WHERE series_id = ?", (series_id,)).fetchone()
        if first is None:
            return
        have = {r["provider_id"]: r for r in con.execute("SELECT * FROM cwa_series_news WHERE series_id = ?", (series_id,))}
        for book in books:
            old = have.pop(book["provider_id"], None)
            values = dict(book, authors=json.dumps(book["authors"]))
            if old is None:
                values.update(series_id=series_id, found=now(), known=int(first["checked"] is None))
                con.execute("INSERT INTO cwa_series_news ({}) VALUES ({})".format(
                    ", ".join(values), ", ".join("?" * len(values))), list(values.values()))
                continue
            if old["date_source"] not in (None, book["date_source"]):
                for name in ("release_date", "date_rough", "date_source"):
                    del values[name]
            con.execute("UPDATE cwa_series_news SET {} WHERE id = ?".format(
                ", ".join("{} = ?".format(k) for k in values)), list(values.values()) + [old["id"]])
        con.executemany("DELETE FROM cwa_series_news WHERE id = ?", [(r["id"],) for r in have.values()])
        con.execute("UPDATE cwa_series SET checked = ? WHERE series_id = ?", (now(), series_id))


def news(series_id=None):
    """Every announced book, or one series'; the next volume first."""
    where, values = ("WHERE series_id = ?", (series_id,)) if series_id is not None else ("", ())
    with _connect() as con:
        return [_news(r) for r in con.execute(
            "SELECT * FROM cwa_series_news {} ORDER BY series_id, position, id".format(where), values)]


def get(news_id):
    with _connect() as con:
        row = con.execute("SELECT * FROM cwa_series_news WHERE id = ?", (news_id,)).fetchone()
        return _news(row) if row else None


def announced(provider_id):
    """When a book was first listed as not out yet, or None."""
    with _connect() as con:
        return con.execute("SELECT MIN(found) FROM cwa_series_news WHERE provider_id = ?",
                           (str(provider_id),)).fetchone()[0]


def undated_check(before):
    """The book whose date was looked at longest ago, before ``before``, or None."""
    with _connect() as con:
        row = con.execute("SELECT * FROM cwa_series_news WHERE date_checked IS NULL OR date_checked < ?"
                          " ORDER BY date_checked IS NOT NULL, date_checked, release_date IS NULL, id LIMIT 1",
                          (before,)).fetchone()
        return _news(row) if row else None


def date_checked(news_id, changes=None):
    values = dict(changes or {}, date_checked=now())
    with _connect() as con:
        con.execute("UPDATE cwa_series_news SET {} WHERE id = ?".format(
            ", ".join("{} = ?".format(k) for k in values)), list(values.values()) + [news_id])


def untold():
    """The news nobody has had a message about, now marked as told: a message is tried once."""
    with _connect() as con:
        rows = [_news(r) for r in con.execute("SELECT * FROM cwa_series_news WHERE told = 0 AND known = 0"
                                              " ORDER BY release_date IS NULL, release_date, id")]
        con.execute("UPDATE cwa_series_news SET told = 1 WHERE told = 0")
        return rows


# ---- what people chose ---------------------------------------------------------------

def choices(user_id):
    """{series id: True (follows it) or False (turned it off)}"""
    with _connect() as con:
        return {r["series_id"]: bool(r["follow"]) for r in con.execute(
            "SELECT series_id, follow FROM cwa_series_choices WHERE user_id = ?", (user_id,))}


def choose(user_id, series_id, follow):
    with _connect() as con:
        con.execute("INSERT OR REPLACE INTO cwa_series_choices VALUES (?, ?, ?)", (user_id, series_id, int(follow)))


def hidden(user_id):
    """The books this person isn't interested in."""
    with _connect() as con:
        return {r[0] for r in con.execute("SELECT provider_id FROM cwa_series_hidden WHERE user_id = ?", (user_id,))}


def hide(user_id, provider_id, on=True):
    with _connect() as con:
        con.execute("INSERT OR IGNORE INTO cwa_series_hidden VALUES (?, ?)" if on else
                    "DELETE FROM cwa_series_hidden WHERE user_id = ? AND provider_id = ?", (user_id, provider_id))


def forget_user(user_id):
    with _connect() as con:
        con.execute("DELETE FROM cwa_series_choices WHERE user_id = ?", (user_id,))
        con.execute("DELETE FROM cwa_series_hidden WHERE user_id = ?", (user_id,))
