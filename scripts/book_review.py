# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Review list: which books ingest added, and which of them are hidden until approved.

Ingest writes one row per book into app.db's ``book_review`` table once the books are
in the library (one transaction per batch). The Review page (cps/api/review.py) reads the
rows, and what the automatic metadata fetch did from its own change log
(cps/services/metadata_history.py); the table itself is cps.ub.BookReview.

The list is best effort: a book is imported whether or not its row could be written, so
errors are logged and swallowed. Standard library plus cwa_paths only, because the batch
worker imports it without the web app.

Holding new books ("Hold new books for review") is not best effort. A row can only be
written once the book has its id, and by then the book is in the library, so begin_import()
first saves a floor: the highest book id before the import. Until settle_import() removes
it, every book above the floor is hidden (CalibreDB.not_held), and books that got their row
under a floor are marked ``held`` and stay hidden until an admin approves them. When the
floor can't be saved nothing may be imported, and when an import dies in between, the floor
stays and the next import or start gives its books their rows.
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional

from cwa_paths import paths

FOLDER, UPLOAD, REQUEST = "folder", "upload", "request"

# editbooks._get_ingest_path names web uploads new_<user id>_<date>_<time>_<microseconds>_<name>
_UPLOAD_NAME = re.compile(r"^new_(\d+)_\d{8}_\d{6}_\d{6}_(.+)$", re.DOTALL)


def origin(path: str, ingest_dir: str, uploaded_by: Optional[int] = None,
           client_ref: Optional[str] = None) -> dict:
    """Where an ingested file came from: {source, uploaded_by, uploader, client_ref, filename}."""
    name = os.path.basename(path)
    upload = _UPLOAD_NAME.match(name)
    if upload:
        name = upload.group(2)
        uploaded_by = uploaded_by if uploaded_by is not None else int(upload.group(1))
    result = {"source": FOLDER, "uploaded_by": uploaded_by, "uploader": None,
              "client_ref": client_ref, "filename": name}
    if client_ref:
        result["source"] = REQUEST
    elif uploaded_by is not None:
        result["source"] = UPLOAD
    else:
        import library_books
        result["uploader"] = library_books.subfolder(path, ingest_dir)
    return result


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chunks(values: list, size: int = 500):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _app_db():
    # mode=rw: never create an empty app.db the web app would then trip over
    return sqlite3.connect(f"file:{paths.app_db_path()}?mode=rw", uri=True, timeout=10)


def record_imports(entries: Iterable[dict], metadata_db: str) -> int:
    """Put imported books on the Review list. Each entry is origin() plus ``book_id`` and
    ``merged`` (the file joined a book that was already there). Returns rows written.

    A book still waiting keeps its row when a second file joins it; a reviewed book that
    gets another file waits again.
    Books above the import floor are held.
    """
    by_book = {}
    for entry in entries:
        known = by_book.setdefault(int(entry["book_id"]), dict(entry))
        known["merged"] = bool(known.get("merged") and entry.get("merged"))
    if not by_book or not os.path.exists(paths.app_db_path()):
        return 0
    try:
        ids = sorted(by_book)
        uuids, known_rows = {}, {}
        with closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=10)) as lib:
            for chunk in _chunks(ids):
                uuids.update(lib.execute(
                    f"SELECT id, uuid FROM books WHERE id IN ({','.join('?' * len(chunk))})", chunk))
        with closing(_app_db()) as con, con:
            floor = _floor(con)
            for chunk in _chunks(ids):
                known_rows.update((row[0], row[1:]) for row in con.execute(
                    "SELECT book_id, book_uuid, reviewed_at, filename FROM book_review "
                    f"WHERE book_id IN ({','.join('?' * len(chunk))})", chunk))
            fresh = [b for b in ids if uuids.get(b)
                     and not (b in known_rows and known_rows[b][0] == uuids[b] and known_rows[b][1] is None)]
            unsourced = [b for b in set(ids) - set(fresh) if b in known_rows and known_rows[b][2] is None]
            now = _utc_now()
            con.executemany(
                "INSERT OR REPLACE INTO book_review "
                "(book_id, book_uuid, added_at, source, uploaded_by, uploader, client_ref, filename, merged, held) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(b, uuids[b], now, e["source"], e["uploaded_by"], e["uploader"], e["client_ref"],
                  e["filename"], int(e["merged"]), int(floor is not None and b > floor[0]))
                 for b in fresh for e in (by_book[b],)])
            # settle_import() listed these after a crash without knowing where they came from
            con.executemany(
                "UPDATE book_review SET source = ?, uploaded_by = ?, uploader = ?, client_ref = ?, filename = ? "
                "WHERE book_id = ?",
                [(e["source"], e["uploaded_by"], e["uploader"], e["client_ref"], e["filename"], b)
                 for b in unsourced for e in (by_book[b],)])
        return len(fresh)
    except (sqlite3.Error, OSError) as e:
        print(f"[book-review] could not add {len(by_book)} book(s) to the Review list: {e}", flush=True)
        return 0


# --- holding new books back ------------------------------------------------------------

class HoldError(Exception):
    """New books are to be held for review, but that could not be arranged: import nothing."""


HOLD_SETTING = "hold_new_books"


def hold_enabled() -> bool:
    """The "Hold new books for review" setting. Raises HoldError when it can't be read."""
    path = paths.cwa_db_path()
    if not os.path.exists(path):
        return False
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)) as con:
            columns = {row[1] for row in con.execute("PRAGMA table_info(cwa_settings)")}
            if HOLD_SETTING not in columns:
                return False
            row = con.execute(f"SELECT {HOLD_SETTING} FROM cwa_settings LIMIT 1").fetchone()
            return bool(row and row[0])
    except sqlite3.Error as e:
        raise HoldError(f"could not read whether new books are held for review: {e}") from e


def _floor(con) -> Optional[tuple]:
    """(highest book id before the import, library uuid) while an import is under way, else None."""
    return con.execute("SELECT book_id, library FROM book_review_floor WHERE id = 1").fetchone()


def _library_uuid(lib) -> str:
    row = lib.execute("SELECT uuid FROM library_id LIMIT 1").fetchone()
    return row[0] if row else ""


def _library(metadata_db: str):
    return closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=10))


def begin_import(metadata_db: str) -> bool:
    """Call right before books are added. With holding on, hides every book from here on until
    settle_import(). Returns whether books are held; raises HoldError when they should be and
    can't, in which case nothing may be imported."""
    held = hold_enabled()
    if not held and not os.path.exists(paths.app_db_path()):
        return False
    try:
        with closing(_app_db()) as con, con:
            _settle(con, metadata_db)  # what an import that died left behind
            if held:
                with _library(metadata_db) as lib:
                    highest = lib.execute("SELECT COALESCE(MAX(id), 0) FROM books").fetchone()[0]
                    con.execute("INSERT INTO book_review_floor (id, book_id, library) VALUES (1, ?, ?)",
                                (highest, _library_uuid(lib)))
    except (sqlite3.Error, OSError) as e:
        if held:
            raise HoldError(f"could not hold new books for review: {e}") from e
        print(f"[book-review] could not check for an interrupted import: {e}", flush=True)
    return held


def settle_import(metadata_db: str) -> bool:
    """Call after record_imports(), and at start: gives every book above the floor its row,
    held, and removes the floor. When it fails the books stay hidden until the next call."""
    if not os.path.exists(paths.app_db_path()):
        return True
    try:
        with closing(_app_db()) as con, con:
            _settle(con, metadata_db)
        return True
    except (sqlite3.Error, OSError) as e:
        print(f"[book-review] could not finish holding new books for review, they stay hidden: {e}", flush=True)
        return False


def _settle(con, metadata_db: str) -> None:
    # On the first start after an upgrade the ingest worker can be here before the web server
    # has added the table. No import has saved a floor then.
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'book_review_floor'").fetchone():
        return
    floor = _floor(con)
    if floor is None:
        return
    with _library(metadata_db) as lib:
        # A floor from another library says nothing about this one's ids.
        above = lib.execute("SELECT id, uuid FROM books WHERE id > ?", (floor[0],)).fetchall() \
            if _library_uuid(lib) == floor[1] else []
    listed = dict(con.execute("SELECT book_id, book_uuid FROM book_review WHERE book_id > ?", (floor[0],)))
    now = _utc_now()
    con.executemany("INSERT OR REPLACE INTO book_review (book_id, book_uuid, added_at, source, merged, held) "
                    "VALUES (?, ?, ?, ?, 0, 1)",
                    [(book_id, book_uuid, now, FOLDER) for book_id, book_uuid in above
                     if listed.get(book_id) != book_uuid])
    con.execute("DELETE FROM book_review_floor")


def is_held(book_id: int) -> bool:
    """Whether the book is hidden until an admin approves it. Unreadable counts as held."""
    if not os.path.exists(paths.app_db_path()):
        return False
    try:
        with closing(_app_db()) as con:
            floor = _floor(con)
            return (floor is not None and int(book_id) > floor[0]) or con.execute(
                "SELECT 1 FROM book_review WHERE book_id = ? AND held = 1", (int(book_id),)).fetchone() is not None
    except sqlite3.OperationalError as e:
        if "no such" in str(e):  # an app.db this version of the web app has not opened yet
            return False
        print(f"[book-review] could not check whether book {book_id} is held: {e}", flush=True)
        return True


def hold_one(book_id: int, book_uuid: str) -> bool:
    """Hide one book until an admin approves it, whatever the setting says."""
    try:
        with closing(_app_db()) as con, con:
            cur = con.execute("UPDATE book_review SET held = 1, reviewed_at = NULL, reviewed_by = NULL "
                              "WHERE book_id = ? AND book_uuid = ?", (int(book_id), book_uuid))
            if not cur.rowcount:
                con.execute("INSERT OR REPLACE INTO book_review (book_id, book_uuid, added_at, source, merged, held) "
                            "VALUES (?, ?, ?, ?, 0, 1)", (int(book_id), book_uuid, _utc_now(), REQUEST))
        return True
    except (sqlite3.Error, OSError) as e:
        print(f"[book-review] could not hold book {book_id}: {e}", flush=True)
        return False


KEEP_DAYS = 30


def clean(metadata_db: str, days: int = KEEP_DAYS) -> int:
    """Drop rows that arrived (or were reviewed) more than ``days`` ago and rows whose book
    has left the library. A held book's row stays: dropping it would
    show the book. Returns rows dropped."""
    now = datetime.now(timezone.utc)
    old = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    # A row younger than an hour may be newer than the list of books read below.
    settled = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with closing(_app_db()) as con:
            rows = con.execute("SELECT id, book_id, book_uuid, COALESCE(reviewed_at, added_at), added_at, held "
                               "FROM book_review").fetchall()
        if not rows:
            return 0
        with closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=10)) as lib:
            books = dict(lib.execute("SELECT id, uuid FROM books"))
        drop = [(row_id,) for row_id, book_id, book_uuid, touched, added, held in rows
                if (touched < old and not held) or (added < settled and books.get(book_id) != book_uuid)]
        with closing(_app_db()) as con, con:
            con.executemany("DELETE FROM book_review WHERE id = ?", drop)
        return len(drop)
    except (sqlite3.Error, OSError) as e:
        print(f"[book-review] could not clean up the Review list: {e}", flush=True)
        return 0

