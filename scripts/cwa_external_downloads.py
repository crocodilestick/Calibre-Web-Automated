# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Books requested from a download source (cps/api/download_sources.py) and what became of them.

One row per request, in cwa.db so both the web app and ingest_processor.py can reach it.
The web app adds the row and keeps the download state fresh; the ingest processor fills
in ``book_id`` (or an error) when a file arrives with an ``"import"`` sidecar manifest
naming the row's ``client_ref``.

Stdlib only, like the other scripts: no Flask, no ``cps`` package import.
"""

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from cwa_paths import paths

# Request states, in the order a request moves through them.
WAITING = "waiting_approval"  # an admin has to approve it before the source hears of it
LOOKING = "looking"  # on the Upcoming list: CWA searches the sources for it (cps/api/upcoming.py)
QUEUED = "queued"
DOWNLOADING = "downloading"
TRANSFERRING = "transferring"
IMPORTING = "importing"
IN_LIBRARY = "in_library"
FAILED = "failed"
DECLINED = "declined"  # by an admin; ``error`` holds their reason, if they gave one
CANCELLED = "cancelled"  # by the person who asked or an admin
STATES = (WAITING, LOOKING, QUEUED, DOWNLOADING, TRANSFERRING, IMPORTING, IN_LIBRARY, FAILED, DECLINED,
          CANCELLED)
FINAL_STATES = (IN_LIBRARY, FAILED, DECLINED, CANCELLED)
IDLE_STATES = FINAL_STATES + (WAITING, LOOKING)  # nothing to ask a source about

CLIENT_REF_PREFIX = "cwa:"
# ``source`` of a book somebody asked for by title because no source had it. It stays WAITING until
# the book turns up in the library or an admin declines it. A book on the Upcoming list (``wanted_id``)
# has this source too, except while a source is downloading it.
ASKED = ""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cwa_external_downloads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_ref TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    authors TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'ebooks',
    remote_id TEXT,
    state TEXT NOT NULL DEFAULT 'queued',
    progress REAL,
    eta_seconds INTEGER,
    book_id INTEGER,
    error TEXT,
    send_to_ereader INTEGER NOT NULL DEFAULT 0,
    delivered INTEGER NOT NULL DEFAULT 0,
    pushed_at TEXT,
    files TEXT,
    isbn TEXT,
    started_at TEXT,
    delivered_at TEXT,
    note TEXT,
    after_book_id INTEGER,
    wanted_id INTEGER,
    libraries TEXT,
    notified TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cwa_external_downloads_user ON cwa_external_downloads(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_cwa_external_downloads_state ON cwa_external_downloads(state);
"""

_COLUMNS = ("id", "client_ref", "source", "user_id", "user_name", "source_id", "title", "authors", "kind",
            "remote_id", "state", "progress", "eta_seconds", "book_id", "error", "send_to_ereader", "delivered",
            "pushed_at", "files", "isbn", "started_at", "delivered_at", "note",
            "after_book_id", "wanted_id", "libraries", "notified", "created_at", "updated_at")

# Columns added after the first release of the table: name -> definition.
_ADDED_COLUMNS = {
    "send_to_ereader": "INTEGER NOT NULL DEFAULT 0",  # email the book to the requester once imported
    "delivered": "INTEGER NOT NULL DEFAULT 0",  # post-import steps (shelf, e-reader) done
    "pushed_at": "TEXT",  # unused since 5.0 (sources no longer push); kept for old tables
    "remote_id": "TEXT",  # the source's own id for the request
    "files": "TEXT",  # JSON list of the file names the source delivered, to find the imported book
    "isbn": "TEXT",  # sent to the source, which for a waiting request happens on approval
    "started_at": "TEXT",  # when the source was asked, which can be days after created_at
    "delivered_at": "TEXT",  # when the source said the file was delivered
    "note": "TEXT",  # what the person asking wrote (ASKED requests)
    "after_book_id": "INTEGER",  # newest book when it was asked for: only later ones can be it
    "wanted_id": "INTEGER",  # the book on the Upcoming list (cwa_wanted_books) this person waits for
    "libraries": "TEXT",  # JSON list of the libraries it goes into, NULL for the asker's own
    "notified": "TEXT",  # the last stage dealt with by cps/services/notifications.py
}


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _db_path():
    return os.path.join(paths.cwa_db_dir(), "cwa.db")


@contextmanager
def _connect():
    """A connection for one ``with`` block: committed when it ends well, and always closed. sqlite3's
    own ``with`` leaves it open, and the background checks would pile up open files."""
    os.makedirs(paths.cwa_db_dir(), exist_ok=True)
    con = sqlite3.connect(_db_path(), timeout=30)
    try:
        con.row_factory = sqlite3.Row
        con.executescript(_SCHEMA)
        have = {r[1] for r in con.execute("PRAGMA table_info(cwa_external_downloads)")}
        for name, definition in _ADDED_COLUMNS.items():
            if name not in have:
                con.execute("ALTER TABLE cwa_external_downloads ADD COLUMN {} {}".format(name, definition))
        with con:
            yield con
    finally:
        con.close()


def _row(row):
    return {k: row[k] for k in _COLUMNS} if row else None


def new_client_ref():
    return CLIENT_REF_PREFIX + uuid.uuid4().hex


def add(*, user_id, user_name, source, source_id, title="", authors="", kind="ebooks", client_ref=None,
        send_to_ereader=False, isbn=None, state=QUEUED, note=None, after_book_id=None, wanted_id=None, libraries=None):
    """Record a new request; returns the row."""
    client_ref = client_ref or new_client_ref()
    now = _now()
    with _connect() as con:
        cur = con.execute(
            "INSERT INTO cwa_external_downloads (client_ref, source, user_id, user_name, source_id, title, authors,"
            " kind, state, send_to_ereader, isbn, note, after_book_id, wanted_id, libraries, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (client_ref, source, int(user_id), user_name or "", str(source_id), title or "", authors or "",
             kind or "ebooks", state, 1 if send_to_ereader else 0, isbn or None, note or None, after_book_id,
             wanted_id, json.dumps(libraries) if libraries is not None else None, now, now))
        row = con.execute("SELECT * FROM cwa_external_downloads WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row(row)


def get(request_id):
    with _connect() as con:
        return _row(con.execute("SELECT * FROM cwa_external_downloads WHERE id = ?", (int(request_id),)).fetchone())


def get_by_ref(client_ref):
    with _connect() as con:
        return _row(con.execute("SELECT * FROM cwa_external_downloads WHERE client_ref = ?",
                                (client_ref,)).fetchone())


def list_requests(user_id=None, limit=50, offset=0, active_only=False, waiting=None, but=()):
    """Newest first. ``user_id`` None lists everyone's, a set several people's; ``waiting`` only those nobody has
    answered yet (True), or neither those nor the ones CWA is still looking for (False). ``but`` leaves out these people's.
    Returns (rows, total)."""
    where, args = [], []
    if isinstance(user_id, (set, frozenset)):
        where.append("user_id IN ({})".format(",".join("?" * len(user_id))))
        args.extend(sorted(user_id))
    elif user_id is not None:
        where.append("user_id = ?")
        args.append(int(user_id))
    if but:
        where.append("user_id NOT IN ({})".format(",".join("?" * len(but))))
        args.extend(sorted(but))
    if active_only:
        where.append("state NOT IN ({})".format(",".join("?" * len(IDLE_STATES))))
        args.extend(IDLE_STATES)
    if waiting is not None:
        where.append("state = ?" if waiting else "state NOT IN (?, ?)")
        args.extend((WAITING,) if waiting else (WAITING, LOOKING))
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with _connect() as con:
        total = con.execute("SELECT COUNT(*) FROM cwa_external_downloads" + clause, args).fetchone()[0]
        rows = con.execute("SELECT * FROM cwa_external_downloads" + clause + " ORDER BY id DESC LIMIT ? OFFSET ?",
                           args + [int(limit), int(offset)]).fetchall()
    return [_row(r) for r in rows], total


_UPDATABLE = ("remote_id", "state", "progress", "eta_seconds", "book_id", "error", "pushed_at", "files", "started_at",
              "delivered_at", "source", "source_id", "client_ref", "delivered")


def update(request_id, only_from=None, **fields):
    """Change some of remote_id, state, progress, eta_seconds, book_id, error, pushed_at, files,
    started_at, delivered_at, source, source_id, client_ref, delivered. With ``only_from``, only while the request is
    still in that state. Returns the row."""
    unknown = set(fields) - set(_UPDATABLE)
    if unknown:
        raise ValueError("cannot update {}".format(", ".join(sorted(unknown))))
    if "state" in fields and fields["state"] not in STATES:
        raise ValueError("unknown state {}".format(fields["state"]))
    if fields:
        sets = ", ".join("{} = ?".format(k) for k in fields) + ", updated_at = ?"
        with _connect() as con:
            con.execute("UPDATE cwa_external_downloads SET " + sets + " WHERE id = ? AND state = COALESCE(?, state)",
                        list(fields.values()) + [_now(), int(request_id), only_from])
    return get(request_id)


def record_import(client_ref, book_id=None, error=None):
    """Called by the ingest processor once a requested file has been handled.

    A book id moves the request to in_library; otherwise it fails with ``error``.
    Returns False when no request has that client_ref (a manifest from elsewhere).
    """
    if not client_ref:
        return False
    import cwa_web_stories
    if cwa_web_stories.owns_ref(client_ref):
        return cwa_web_stories.record_import(client_ref, book_id, error)
    with _connect() as con:
        if book_id is not None:
            cur = con.execute("UPDATE cwa_external_downloads SET state = ?, book_id = ?, error = NULL, progress = 1,"
                              " eta_seconds = NULL, updated_at = ? WHERE client_ref = ?",
                              (IN_LIBRARY, int(book_id), _now(), client_ref))
        else:
            cur = con.execute("UPDATE cwa_external_downloads SET state = ?, error = ?, updated_at = ?"
                              " WHERE client_ref = ?",
                              (FAILED, error or "The file could not be imported", _now(), client_ref))
        return cur.rowcount > 0


def count_recent(user_id, seconds):
    """How many requests ``user_id`` made in the last ``seconds``."""
    since = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - seconds, timezone.utc)
    with _connect() as con:
        return con.execute("SELECT COUNT(*) FROM cwa_external_downloads WHERE user_id = ? AND created_at >= ?",
                           (int(user_id), since.strftime("%Y-%m-%dT%H:%M:%SZ"))).fetchone()[0]


def count_waiting():
    """How many requests an admin still has to approve or decline."""
    with _connect() as con:
        return con.execute("SELECT COUNT(*) FROM cwa_external_downloads WHERE state = ?", (WAITING,)).fetchone()[0]


def find_waiting(user_id, source, source_id, kind):
    """This user's request for the same item, when it still waits for an admin."""
    with _connect() as con:
        return _row(con.execute("SELECT * FROM cwa_external_downloads WHERE user_id = ? AND source = ?"
                                " AND source_id = ? AND kind = ? AND state = ?",
                                (int(user_id), source, str(source_id), kind, WAITING)).fetchone())


def list_asked(user_id=None):
    """Open requests for a book by title and books on the Upcoming list, oldest first; ``user_id``
    None for everyone's."""
    with _connect() as con:
        rows = con.execute("SELECT * FROM cwa_external_downloads WHERE source = ? AND state IN (?, ?)"
                           " AND (? IS NULL OR user_id = ?) ORDER BY id",
                           (ASKED, WAITING, LOOKING, user_id, user_id)).fetchall()
    return [_row(r) for r in rows]


def list_wanted(wanted_id=None, user_id=None, states=None):
    """Requests for books on the Upcoming list, oldest first."""
    where, args = ["wanted_id IS NOT NULL"], []
    for column, value in (("wanted_id", wanted_id), ("user_id", user_id)):
        if value is not None:
            where.append(column + " = ?")
            args.append(int(value))
    if states is not None:
        where.append("state IN ({})".format(",".join("?" * len(states))))
        args.extend(states)
    with _connect() as con:
        return [_row(r) for r in con.execute(
            "SELECT * FROM cwa_external_downloads WHERE " + " AND ".join(where) + " ORDER BY id", args)]


def remove(request_id, states):
    """Forget a request, if it is still in one of ``states``. True when it was."""
    with _connect() as con:
        return con.execute("DELETE FROM cwa_external_downloads WHERE id = ? AND state IN ({})".format(
            ",".join("?" * len(states))), [int(request_id)] + list(states)).rowcount > 0


def move(request_id, from_states, state, error=None, book_id=None):
    """Change the state only if it is still one of ``from_states``, so of two admins acting on the
    same request one wins. Returns the row, or None when it had already moved on."""
    with _connect() as con:
        cur = con.execute("UPDATE cwa_external_downloads SET state = ?, error = ?, book_id = ?, updated_at = ?"
                          " WHERE id = ? AND state IN ({})".format(",".join("?" * len(from_states))),
                          [state, error, book_id, _now(), int(request_id)] + list(from_states))
        moved = cur.rowcount > 0
    return get(request_id) if moved else None


def replace_book(from_id, to_id):
    """The requests that became book ``from_id`` belong to ``to_id``, which takes its place."""
    with _connect() as con:
        con.execute("UPDATE cwa_external_downloads SET book_id = ? WHERE book_id = ?", (int(to_id), int(from_id)))


def forget_user(user_id):
    """The account is being deleted: nobody waits for its books any more."""
    with _connect() as con:
        con.execute("DELETE FROM cwa_external_downloads WHERE user_id = ?", (int(user_id),))


def now():
    """The timestamp format this table uses."""
    return _now()


def has_open():
    """Whether a source is still working on any request."""
    with _connect() as con:
        row = con.execute("SELECT 1 FROM cwa_external_downloads WHERE state NOT IN ({}) LIMIT 1".format(
            ",".join("?" * len(IDLE_STATES))), IDLE_STATES).fetchone()
    return row is not None


def undelivered(limit=20, book_ids=None):
    """Requests in the library whose post-import steps haven't run yet, oldest first.
    ``book_ids`` asks for all the ones that became these books."""
    with _connect() as con:
        if book_ids is not None:
            wanted = {int(b) for b in book_ids}
            rows = con.execute("SELECT * FROM cwa_external_downloads WHERE state = ? AND delivered = 0"
                               " AND book_id IS NOT NULL ORDER BY id", (IN_LIBRARY,)).fetchall()
            return [_row(r) for r in rows if r["book_id"] in wanted]
        rows = con.execute("SELECT * FROM cwa_external_downloads WHERE state = ? AND delivered = 0"
                           " AND book_id IS NOT NULL ORDER BY id LIMIT ?", (IN_LIBRARY, int(limit))).fetchall()
    return [_row(r) for r in rows]


def requesters(book_ids):
    """{book id: user id} for the ones of ``book_ids`` somebody requested; the first to ask counts."""
    wanted = {int(b) for b in book_ids}
    if not wanted:
        return {}
    with _connect() as con:
        rows = con.execute("SELECT book_id, user_id FROM cwa_external_downloads WHERE state = ?"
                           " AND book_id IS NOT NULL ORDER BY id DESC", (IN_LIBRARY,)).fetchall()
    return {r["book_id"]: r["user_id"] for r in rows if r["book_id"] in wanted}


# What a request's state means to the people waiting for it. NULL: wait and see. A queued request can
# go back to waiting when its source refuses, a book isn't there until its post-import steps ran (it
# may be held for review), and a failed download of an upcoming book is looked for again.
_STAGE = """CASE
    WHEN state = 'waiting_approval' THEN 'waiting'
    WHEN state = 'queued' THEN NULL
    WHEN state = 'in_library' THEN CASE WHEN delivered THEN 'arrived' END
    WHEN state = 'failed' THEN CASE WHEN wanted_id IS NULL THEN 'failed' END
    WHEN state IN ('declined', 'cancelled') THEN state
    ELSE 'active' END"""


def unannounced(limit=50):
    """[(request, stage)] for the requests whose stage isn't the one in ``notified``, oldest first."""
    with _connect() as con:
        rows = con.execute("SELECT *, " + _STAGE + " AS stage FROM cwa_external_downloads"
                           " WHERE stage IS NOT NULL AND stage IS NOT notified ORDER BY id LIMIT ?",
                           (int(limit),)).fetchall()
    return [(_row(r), r["stage"]) for r in rows]


def claim_announcement(request_id, before, stage):
    """Note a request's stage as dealt with; True for exactly one caller, while it is still in it."""
    with _connect() as con:
        return con.execute("UPDATE cwa_external_downloads SET notified = ? WHERE id = ? AND notified IS ?"
                           " AND " + _STAGE + " = ?", (stage, int(request_id), before, stage)).rowcount > 0


def claim_delivery(request_id):
    """Mark a request's post-import steps as taken; True for exactly one caller."""
    with _connect() as con:
        cur = con.execute("UPDATE cwa_external_downloads SET delivered = 1, updated_at = ? WHERE id = ?"
                          " AND delivered = 0 AND state = ?", (_now(), int(request_id), IN_LIBRARY))
        return cur.rowcount > 0


def release_delivery(request_id):
    """Undo claim_delivery so a later call retries the post-import steps."""
    with _connect() as con:
        con.execute("UPDATE cwa_external_downloads SET delivered = 0 WHERE id = ?", (int(request_id),))
