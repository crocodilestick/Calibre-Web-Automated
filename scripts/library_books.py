# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which libraries an imported book goes into, and who added it.

The web app's side is cps/libraries.py, the tables are cps.ub.Library, LibraryBook and
BookAdded. The import processes write them here, so this is standard library plus cwa_paths
only: the batch worker imports it without the web app.

Where a file goes:

* a web upload, a web story or a download request names its libraries in the ".cwa.json"
  manifest ("libraries": ids, "uploaded_by": user id). Another adult's own library gets an
  offer they accept first, unless they always accept from this person. What a child uploads
  is offered to the child's own library, for an adult to answer, unless that is off;
* a file below /cwa-book-ingest/<name>/ goes into the library with that name. A person's own
  library uses the account's name. Spaces, underscores, hyphens and dots may differ;
* anything else is a loose book: it goes into every adult's own library, unless an
  administrator turned that off.

Shared libraries with rules pick up matching books by themselves; nothing is written for that.
"""
from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from typing import Iterable, NamedTuple, Optional

ADDED, REMOVED, OFFERED, DECLINED = "added", "removed", "offered", "declined"
LOOSE, FOLDER, WEB = "loose", "folder", "web"

ROLE_ADMIN, ROLE_ANONYMOUS = 1, 32


class Place(NamedTuple):
    """Where one imported file goes."""
    libraries: tuple = ()       # ids that get the book
    offers: tuple = ()          # ids whose owner is asked first
    user_id: Optional[int] = None  # who added it
    via: str = LOOSE


def folder_key(name) -> str:
    """How a library's name and a folder's are compared: any case, any Unicode form (macOS
    writes accents its own way)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", str(name or "")).casefold()).strip()


def _named(known: list, folder: str):
    """The library a folder is meant for: the one with its name, else the only one whose name
    differs just in spaces, underscores, hyphens or dots (Young_Readers for Young Readers)."""
    key = folder_key(folder)
    exact = next((lib for lib in known if lib[1] == key), None)
    if exact:
        return exact
    bare = _bare(key)
    near = [lib for lib in known if bare and _bare(lib[1]) == bare]
    return near[0] if len(near) == 1 else None


def _bare(key: str) -> str:
    return re.sub(r"[\s_.-]+", "", key)


def subfolder(filepath: str, ingest_dir: str) -> Optional[str]:
    """The first folder below the ingest folder, or None for a file at its top."""
    try:
        relative = os.path.relpath(os.path.normpath(filepath), os.path.normpath(ingest_dir))
    except (ValueError, TypeError):
        return None
    parts = relative.split(os.sep)
    if len(parts) < 2 or parts[0] in ("", ".", ".."):
        return None
    return parts[0]


def ids(value) -> Optional[list]:
    """The library ids of a manifest, or None when it names none."""
    if not isinstance(value, list):
        return None
    return [i for i in value if isinstance(i, int) and not isinstance(i, bool)]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def highest_book_id(metadata_db: str) -> int:
    with closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=10)) as con:
        return con.execute("SELECT COALESCE(MAX(id), 0) FROM books").fetchone()[0]


def _read(app_db: str):
    return closing(sqlite3.connect(f"file:{app_db}?mode=ro", uri=True, timeout=10))


def _libraries(con) -> list:
    """[(id, folder key, owner id or None, owner is a child)]"""
    return [(row[0], folder_key(row[2] if row[1] is not None else row[3]), row[1], bool(row[4])) for row in con.execute(
        "SELECT l.id, l.owner_id, u.name, l.name, u.is_child FROM library l LEFT JOIN user u ON u.id = l.owner_id "
        "WHERE l.owner_id IS NULL OR u.id IS NOT NULL")]


class Lookup:
    """app.db kept open with its libraries read, for the many files of one batch: opening it
    twice for each file took a third of a big import's time. Use it on one thread."""

    def __init__(self, app_db: str):
        self.con, self.known = None, []
        try:
            self.con = sqlite3.connect(f"file:{app_db}?mode=ro", uri=True, timeout=10)
            self.known = _libraries(self.con)
        except sqlite3.Error:  # place() and is_library_folder() try by themselves then
            self.close()

    def close(self) -> None:
        if self.con is not None:
            self.con.close()
            self.con = None


@contextmanager
def _opened(app_db: str, lookup: Optional[Lookup] = None):
    """(connection, libraries), from ``lookup`` when it has them."""
    if lookup is not None and lookup.con is not None:
        yield lookup.con, lookup.known
    else:
        with _read(app_db) as con:
            yield con, _libraries(con)


def several(app_db: str) -> bool:
    """Whether there is more than one library."""
    try:
        with _read(app_db) as con:
            return con.execute("SELECT count(*) FROM library").fetchone()[0] > 1
    except sqlite3.Error:  # no app.db yet, or one from before libraries
        return False


def is_library_folder(app_db: str, folder: str, ingest_dir: str, lookup: Optional[Lookup] = None) -> bool:
    """Whether this folder, directly below the ingest folder, belongs to a library. It stays
    when it is empty."""
    folder = os.path.normpath(folder)
    if os.path.dirname(folder) != os.path.normpath(ingest_dir):
        return False
    try:
        with _opened(app_db, lookup) as (_con, known):
            return _named(known, os.path.basename(folder)) is not None
    except sqlite3.Error:
        return False  # an app.db from before libraries


def place(app_db: str, filepath: str, ingest_dir: str, uploaded_by: Optional[int] = None,
          libraries: Optional[Iterable[int]] = None, lookup: Optional[Lookup] = None) -> Place:
    """Where this file goes. ``uploaded_by`` and ``libraries`` come from its manifest."""
    folder = subfolder(filepath, ingest_dir) if uploaded_by is None else None
    try:
        with _opened(app_db, lookup) as (con, known):
            if uploaded_by is not None:
                return _chosen(con, known, int(uploaded_by), libraries)
            if folder:
                person = con.execute("SELECT id FROM user WHERE lower(name) = lower(?)", (folder,)).fetchone()
                found = _named(known, folder)
                if found and person and found[1] != folder_key(folder):
                    found = None  # an account's own name beats a library's near miss
                if found:
                    return Place((found[0],), (), found[2], FOLDER)
                if person:  # personal libraries are off: only remember whose it is
                    return Place((), (), person[0], FOLDER)
            if con.execute("SELECT 1 FROM library_settings WHERE loose_to_all = 0").fetchone():
                return Place()
            return Place(tuple(lib[0] for lib in known if lib[2] is not None and not lib[3]))
    except (sqlite3.Error, ValueError, TypeError) as e:
        print(f"[libraries] could not read the libraries, the book goes into none: {e}", flush=True)
        return Place(user_id=uploaded_by, via=WEB if uploaded_by is not None else LOOSE)


def _chosen(con, known: list, user_id: int, wanted: Optional[Iterable[int]]) -> Place:
    if con.execute("SELECT 1 FROM user WHERE id = ? AND is_child = 1 AND check_uploads = 1", (user_id,)).fetchone():
        return Place((), tuple(lib[0] for lib in known if lib[2] == user_id), user_id, WEB)
    if wanted is None:  # an app that doesn't ask: the person's own library
        return Place(tuple(lib[0] for lib in known if lib[2] == user_id), (), user_id, WEB)
    trusted = {row[0] for row in con.execute("SELECT user_id FROM library_trust WHERE from_user_id = ?", (user_id,))}
    wanted = {int(i) for i in wanted}
    adds, offers = [], []
    for library_id, _key, owner, child in known:
        if library_id in wanted:
            asks = owner is not None and owner != user_id and not child and owner not in trusted
            (offers if asks else adds).append(library_id)
    return Place(tuple(adds), tuple(offers), user_id, WEB)


_UPSERT = ("INSERT INTO library_book (library_id, book_id, book_uuid, state, by_user_id, via, at) "
           "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(library_id, book_id) DO ")
_REPLACE = ("UPDATE SET book_uuid = excluded.book_uuid, state = excluded.state, by_user_id = excluded.by_user_id, "
            "via = excluded.via, at = excluded.at WHERE library_book.book_uuid != excluded.book_uuid ")


def write(con, library_id: int, book_id: int, book_uuid: str, state: str, by: Optional[int], via: str) -> None:
    """Put a book into a library or offer it. Somebody's "no" is kept unless a person now says
    otherwise: a loose file changes nothing, and an offer never touches a book that is in or was
    declined. Only a child who uploads a declined book again is asking anew."""
    row = (library_id, book_id, book_uuid, state, by, via, now())
    if state == ADDED and via != LOOSE:
        con.execute(_UPSERT + _REPLACE + "OR library_book.state != 'added'", row)
    elif state == OFFERED:
        starts = con.execute("SELECT 1 FROM library WHERE id = ? AND starts_until >= ? AND NOT EXISTS "
                             "(SELECT 1 FROM library_book WHERE library_id = ? AND book_id = ?)",
                             (library_id, book_id, library_id, book_id)).fetchone()
        if not starts:
            con.execute(_UPSERT + _REPLACE + "OR library_book.state = 'removed' OR (library_book.state = 'declined' "
                        "AND excluded.by_user_id = (SELECT owner_id FROM library WHERE id = excluded.library_id))", row)
    else:
        con.execute(_UPSERT + _REPLACE, row)


def resend(con, library_id: int, book_id: int) -> None:
    """A book that joins a library is older than the last sync of the Kobos that follow the
    library, so they are told to take it (kobo_withheld_book)."""
    con.execute(
        "INSERT OR IGNORE INTO kobo_withheld_book (user_id, book_id) SELECT DISTINCT k.user_id, ? FROM kobo_synced_books k "
        "WHERE k.user_id IN (SELECT owner_id FROM library WHERE id = ? UNION "
        "SELECT user_id FROM library_access WHERE library_id = ?) AND NOT EXISTS "
        "(SELECT 1 FROM kobo_synced_books s WHERE s.user_id = k.user_id AND s.book_id = ?)",
        (book_id, library_id, library_id, book_id))


def record(app_db: str, metadata_db: str, entries: Iterable[dict]) -> None:
    """Put imported books into their libraries. Each entry: ``book_id``, ``place`` and
    ``existing`` (the file joined a book that was here before, or is a copy of one).

    A child's upload that lands on an existing book adds nothing by itself: the book may be one
    they are not to see, and a file with the right title must not be a way to it. An adult who
    checks the child's uploads is still asked.

    Raises sqlite3.Error; the books are then in no library, which hides them from children and
    from everybody's own library, and adopt() picks them up."""
    entries = [e for e in entries if e.get("book_id") is not None]
    if not entries or not os.path.exists(app_db):
        return
    ids = sorted({int(e["book_id"]) for e in entries})
    uuids = {}
    with closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=30)) as lib:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            uuids.update(lib.execute(f"SELECT id, uuid FROM books WHERE id IN ({','.join('?' * len(chunk))})", chunk))
    with closing(sqlite3.connect(f"file:{app_db}?mode=rw", uri=True, timeout=30)) as con, con:
        children = {row[0] for row in con.execute("SELECT id FROM user WHERE is_child = 1")}
        for entry in entries:
            book_id, where, existing = int(entry["book_id"]), entry["place"], bool(entry.get("existing"))
            book_uuid = uuids.get(book_id)
            if not book_uuid:
                continue
            if not existing:
                con.execute("INSERT OR REPLACE INTO book_added (book_id, book_uuid, user_id, via, at) "
                            "VALUES (?, ?, ?, ?, ?)", (book_id, book_uuid, where.user_id, where.via, now()))
            elif where.via == WEB and where.user_id in children:
                where = where._replace(libraries=())
            for library_id in where.libraries:
                write(con, library_id, book_id, book_uuid, ADDED, where.user_id, where.via)
                if existing:
                    resend(con, library_id, book_id)
            for library_id in where.offers:
                write(con, library_id, book_id, book_uuid, OFFERED, where.user_id, where.via)


def adopt(app_db: str, metadata_db: str, min_age: int = 600) -> int:
    """Treat books nobody recorded as loose ones: added with desktop calibre, or by an import
    that died halfway. Books younger than ``min_age`` seconds may still be in the middle of
    one. Returns how many."""
    with closing(sqlite3.connect(f"file:{app_db}?mode=ro", uri=True, timeout=10)) as con:
        row = con.execute("SELECT adopt_after FROM library_settings").fetchone()
        if row is None or row[0] is None:
            return 0
        known = {r[0]: r[1] for r in con.execute("SELECT book_id, book_uuid FROM book_added WHERE book_id > ?", (row[0],))}
    with closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=30)) as lib:
        # last_modified: calibre lets people set the date a book was added
        new = [book_id for book_id, book_uuid in lib.execute(
            "SELECT id, uuid FROM books WHERE id > ? AND datetime(last_modified) < datetime('now', ?)",
            (row[0], f"-{int(min_age)} seconds")) if known.get(book_id) != book_uuid]
    if new:
        where = place(app_db, "", "")
        record(app_db, metadata_db, [{"book_id": b, "place": where} for b in new])
    return len(new)
