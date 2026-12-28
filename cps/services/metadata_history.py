# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What automatic metadata fetching did to each book (cwa_metadata_fetches in cwa.db).

One row per attempt: the outcome, the providers used and, when the book changed, every
field's old and new value with the provider it came from. The book page shows the latest
change and can undo it, and the run over books with gaps skips books it already tried.

A change is ``{"field", "old", "new", "provider"}``, plus ``"undone": true`` once put back. Values are plain JSON: text, a list
for authors and tags, ``{"name", "index"}`` for a series, 0-10 for a rating, a dict for
identifiers and true/false for a cover. Long descriptions keep their old text whole and the
new one as a hash and a preview, since the book itself holds it.
"""

import hashlib
import json
import os
import shutil
import sqlite3
import time

from cps import paths as cwa_paths

APPLIED = "applied"          # the book changed
NOTHING_NEW = "nothing_new"  # found, but nothing to add
NO_MATCH = "no_match"
UNSURE = "unsure"            # only a possible match
NO_ANSWER = "no_answer"      # a provider was down or refused; worth another try
SKIPPED = "skipped"          # the "skip books whose description contains" text

FROM_FILE = "file"           # source of a repair: values put back from the book's file

TRIED_DAYS = 30              # how long a book counts as tried
KEEP_COVER_DAYS = 30
KEEP_APPLIED = 3             # changes kept per book
PREVIEW = 400


def _connect():
    con = sqlite3.connect(cwa_paths.cwa_db_path(), timeout=30)
    con.row_factory = sqlite3.Row
    return con


# ── replaced covers ───────────────────────────────────────────────────────
def _covers_dir():
    return cwa_paths.config_path("metadata_undo")


def kept_cover(book_id):
    return os.path.join(_covers_dir(), "{}.jpg".format(int(book_id)))


def keep_cover(book_id, cover_file):
    """Copy a cover that is about to be replaced, so Undo can bring it back. The copy counts
    once settle_cover says that the cover was replaced. Copies are dropped after KEEP_COVER_DAYS."""
    folder = _covers_dir()
    try:
        os.makedirs(folder, exist_ok=True)
        cutoff = time.time() - KEEP_COVER_DAYS * 86400
        for entry in os.scandir(folder):
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                os.remove(entry.path)
        shutil.copyfile(cover_file, kept_cover(book_id) + ".new")
        return True
    except OSError:
        return False


def settle_cover(book_id, replaced):
    """After keep_cover: keep the copy, or drop it when the book still has that cover. An older
    copy then stays, for the change it belongs to."""
    copy = kept_cover(book_id) + ".new"
    try:
        if replaced:
            os.replace(copy, kept_cover(book_id))
        else:
            os.remove(copy)
        return replaced
    except OSError:
        return False


# ── values ────────────────────────────────────────────────────────────────
def snapshot(book):
    """The book's fetchable fields as plain values."""
    def names(items):
        return [(getattr(i, "name", "") or "").replace("|", ",") for i in (items or [])]

    pubdate = getattr(book, "pubdate", None)
    series = names(getattr(book, "series", None))
    ratings = getattr(book, "ratings", None) or []
    comments = getattr(book, "comments", None) or []
    return {
        "title": getattr(book, "title", "") or "",
        "authors": names(getattr(book, "authors", None)),
        "description": (comments[0].text or "") if comments else "",
        "cover": bool(getattr(book, "has_cover", False)),
        "publisher": (names(getattr(book, "publishers", None)) or [""])[0],
        "published_date": pubdate.strftime("%Y-%m-%d") if pubdate and pubdate.year > 101 else "",
        "series": {"name": series[0], "index": str(getattr(book, "series_index", "") or "")} if series else None,
        "tags": names(getattr(book, "tags", None)),
        "rating": (ratings[0].rating or None) if ratings else None,
        "identifiers": {i.type: i.val for i in (getattr(book, "identifiers", None) or [])},
    }


def _digest(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:32]


def changes_between(before, after, sources, new_cover=False, cover_kept=False):
    """The fields that differ, with the provider each new value came from."""
    out = []
    for name, provider in sources.items():
        old, new = before[name], after[name]
        if name == "cover":
            if new_cover:
                out.append({"field": name, "old": old, "new": True, "kept": cover_kept, "provider": provider})
        elif old != new:
            change = {"field": name, "old": old, "new": new, "provider": provider}
            if name == "description":
                change.update(new=new[:PREVIEW], digest=_digest(new))
            out.append(change)
    return out


def still_as_fetched(change, current):
    """Whether the book still holds what the fetch wrote (False once someone edited it)."""
    name = change["field"]
    if name == "description":
        return _digest(current[name]) == change.get("digest")
    if name == "cover":
        return bool(current[name])
    return current[name] == change["new"]


# ── rows ──────────────────────────────────────────────────────────────────
def record(book_id, book_uuid, title, source, outcome, providers=(), changes=(), matches=(), closest=None):
    """Store one attempt. ``matches`` are the results used, ``{"provider", "grade", "reason",
    "title"}``; ``closest`` the nearest one when none was sure enough, with all its values
    under "result" (reasons: see metadata_match.judge). Older attempts that changed nothing are dropped, and so are all
    but the last few changes. Returns the row's id."""
    con = _connect()
    try:
        with con:
            con.execute("DELETE FROM cwa_metadata_fetches WHERE book_id = ? AND outcome != ?", (book_id, APPLIED))
            if any(c["field"] == "cover" and c.get("kept") for c in changes):
                _forget_older_covers(con, book_id)
            row_id = con.execute(
                "INSERT INTO cwa_metadata_fetches (book_id, book_uuid, title, fetched_at, source, outcome,"
                " providers, changes, matches, closest) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (book_id, book_uuid or "", title or "", time.time(), source, outcome,
                 json.dumps(list(providers)), json.dumps(list(changes)), json.dumps(list(matches), default=str),
                 json.dumps(closest, default=str) if closest else None)).lastrowid
            con.execute(
                "DELETE FROM cwa_metadata_fetches WHERE book_id = ? AND outcome = ? AND id NOT IN"
                " (SELECT id FROM cwa_metadata_fetches WHERE book_id = ? AND outcome = ?"
                "  ORDER BY id DESC LIMIT ?)", (book_id, APPLIED, book_id, APPLIED, KEEP_APPLIED))
        return row_id
    finally:
        con.close()


def _forget_older_covers(con, book_id):
    """One replaced cover is kept per book, so earlier changes can't bring theirs back."""
    for row in con.execute("SELECT id, changes FROM cwa_metadata_fetches WHERE book_id = ? AND outcome = ?",
                           (book_id, APPLIED)).fetchall():
        changes = json.loads(row["changes"])
        kept = [c for c in changes if c["field"] == "cover" and c.get("kept")]
        if kept:
            kept[0]["kept"] = False
            con.execute("UPDATE cwa_metadata_fetches SET changes = ? WHERE id = ?", (json.dumps(changes), row["id"]))


def book_uuid(book_id):
    """The uuid the library has for a book, "" when it is gone."""
    library = _library()
    try:
        row = library.execute("SELECT uuid FROM books WHERE id = ?", (book_id,)).fetchone()
        return (row[0] or "") if row else ""
    finally:
        library.close()


def _library():
    path = str(cwa_paths.metadata_db_path()).replace("?", "%3f")
    return sqlite3.connect("file:{}?mode=ro".format(path), uri=True, timeout=30)


def latest_change(book_id, book_uuid):
    """The newest change to this book that was not undone, or None. The uuid keeps a row
    from another library with the same book id out."""
    con = _connect()
    try:
        row = con.execute(
            "SELECT * FROM cwa_metadata_fetches WHERE book_id = ? AND book_uuid = ? AND outcome = ?"
            " AND undone_at IS NULL ORDER BY id DESC LIMIT 1", (book_id, book_uuid or "", APPLIED)).fetchone()
    except sqlite3.OperationalError:      # no table yet
        return None
    finally:
        con.close()
    if row is None:
        return None
    return dict(row, providers=json.loads(row["providers"]), changes=json.loads(row["changes"]))


def still_repaired(book_id, book_uuid, current):
    """Whether the book has the title and authors its last repair gave it. Its file may say
    otherwise until it is rewritten. ``current`` is a snapshot."""
    con = _connect()
    try:
        row = con.execute(
            "SELECT changes, undone_at FROM cwa_metadata_fetches WHERE book_id = ? AND book_uuid = ? AND source = ?"
            " ORDER BY id DESC LIMIT 1", (book_id, book_uuid or "", FROM_FILE)).fetchone()
    except sqlite3.OperationalError:      # no table yet
        return False
    finally:
        con.close()
    if row is None or row["undone_at"]:
        return False
    named = [c for c in json.loads(row["changes"]) if c["field"] in ("title", "authors")]
    return bool(named) and all(not c.get("undone") and still_as_fetched(c, current) for c in named)


# ── books marked as correct on the repair page ────────────────────────────
def _named(current):
    return json.dumps([current["title"], current["authors"]])


def keep_as_is(book_id, book_uuid, current):
    """Leave this book out of the repairs while it has the title and authors of ``current``."""
    con = _connect()
    try:
        with con:
            con.execute("INSERT OR REPLACE INTO cwa_metadata_repair_kept (book_id, book_uuid, named) VALUES (?, ?, ?)",
                        (book_id, book_uuid or "", _named(current)))
    finally:
        con.close()


def forget_kept(book_id=None):
    """List a kept book again, or all of them. Returns how many there were."""
    con = _connect()
    try:
        with con:
            if book_id is None:
                return con.execute("DELETE FROM cwa_metadata_repair_kept").rowcount
            return con.execute("DELETE FROM cwa_metadata_repair_kept WHERE book_id = ?", (book_id,)).rowcount
    finally:
        con.close()


def is_kept(book_id, book_uuid, current):
    con = _connect()
    try:
        row = con.execute("SELECT named FROM cwa_metadata_repair_kept WHERE book_id = ? AND book_uuid = ?",
                          (book_id, book_uuid or "")).fetchone()
    except sqlite3.OperationalError:      # no table yet
        return False
    finally:
        con.close()
    return bool(row) and row["named"] == _named(current)


def mark_undone(row_id, fields=None):
    """Note that a change was undone, or only ``fields`` of it."""
    con = _connect()
    try:
        with con:
            if fields is not None:
                row = con.execute("SELECT changes FROM cwa_metadata_fetches WHERE id = ?", (row_id,)).fetchone()
                changes = json.loads(row["changes"]) if row else []
                for change in changes:
                    if change["field"] in fields:
                        change["undone"] = True
                con.execute("UPDATE cwa_metadata_fetches SET changes = ? WHERE id = ?", (json.dumps(changes), row_id))
                if not all(change.get("undone") for change in changes):
                    return
            con.execute("UPDATE cwa_metadata_fetches SET undone_at = ? WHERE id = ?", (time.time(), row_id))
    finally:
        con.close()


def mark_redone(row_id, fields):
    """Note that ``fields`` of an undone change were put on the book again."""
    con = _connect()
    try:
        with con:
            row = con.execute("SELECT changes, undone_at FROM cwa_metadata_fetches WHERE id = ?", (row_id,)).fetchone()
            if row is None:
                return
            changes = json.loads(row["changes"])
            for change in changes:
                if change["field"] in fields:
                    change.pop("undone", None)
                elif row["undone_at"]:        # undone in one go, so not noted field by field
                    change["undone"] = True
            con.execute("UPDATE cwa_metadata_fetches SET changes = ?, undone_at = NULL WHERE id = ?",
                        (json.dumps(changes), row_id))
    finally:
        con.close()


def attempts(book_ids, with_changes=True):
    """``{book id: [attempt, ...]}``, oldest first, undone ones included. Without the changes
    and the closest result it is cheap enough for thousands of books. Repairs of old books are
    no part of what happened to a new one, so they are left out."""
    columns = "id, book_id, book_uuid, fetched_at, outcome, matches"
    if with_changes:
        columns += ", providers, changes, closest, undone_at"
    ids, out = [int(i) for i in book_ids], {}
    con = _connect()
    try:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for row in con.execute("SELECT {} FROM cwa_metadata_fetches WHERE book_id IN ({})"
                                   " AND source NOT IN ('file', 'repair') ORDER BY id".format(
                    columns, ",".join("?" * len(chunk))), chunk):
                attempt = dict(row)
                for name in ("matches", "providers", "changes", "closest"):
                    if name in attempt:
                        attempt[name] = json.loads(attempt[name]) if attempt[name] else None
                out.setdefault(row["book_id"], []).append(attempt)
    except sqlite3.OperationalError:      # no table yet
        return {}
    finally:
        con.close()
    return out


def pending(book_ids):
    """Those of ``book_ids`` whose fetch after import is still waiting or running. A later
    retry, for a provider that did not answer, doesn't count."""
    wanted = {int(i) for i in book_ids}
    con = _connect()
    try:
        rows = con.execute("SELECT payload FROM cwa_jobs WHERE kind = 'metadata_fetch'"
                           " AND state IN ('queued', 'running', 'cancel_requested') AND not_before <= ?",
                           (time.time(),)).fetchall()
    except sqlite3.OperationalError:      # no worker has run yet
        return set()
    finally:
        con.close()
    return wanted & {int(i) for row in rows for i in json.loads(row["payload"]).get("book_ids") or []}


def tried_since(book_ids, since):
    """Those of ``book_ids`` with an attempt after ``since``."""
    ids = [int(i) for i in book_ids]
    con = _connect()
    try:
        rows = con.execute("SELECT DISTINCT book_id FROM cwa_metadata_fetches WHERE fetched_at >= ?", (since,))
        return {r["book_id"] for r in rows} & set(ids)
    finally:
        con.close()


# ── books with gaps ───────────────────────────────────────────────────────
# Series and rating are left out: most books have no series, and a book without a rating is
# not incomplete. Fetching still fills them on the way.
GAPS = {
    "cover": "COALESCE(b.has_cover, 0) = 0",
    "description": "NOT EXISTS (SELECT 1 FROM comments c WHERE c.book = b.id AND TRIM(COALESCE(c.text, '')) != '')",
    "authors": "NOT EXISTS (SELECT 1 FROM books_authors_link l JOIN authors a ON a.id = l.author"
               " WHERE l.book = b.id AND LOWER(a.name) != 'unknown')",
    "publisher": "NOT EXISTS (SELECT 1 FROM books_publishers_link l WHERE l.book = b.id)",
    "published_date": "COALESCE(b.pubdate, '0101') < '0102'",
    "tags": "NOT EXISTS (SELECT 1 FROM books_tags_link l WHERE l.book = b.id)",
}


def books_with_gaps(enabled, since=None):
    """Ids of the library's books that lack one of the ``enabled`` fields and were not tried
    lately, nor had any of a fetch undone. A run passes when it began as ``since``: however long it
    takes, it doesn't come back to a book. Newest books first."""
    wanted = [sql for name, sql in GAPS.items() if name in enabled]
    if not wanted:
        return []
    now = time.time()
    con = _connect()
    try:
        rows = con.execute(
            "SELECT book_id, book_uuid FROM cwa_metadata_fetches WHERE undone_at IS NOT NULL"
            " OR changes LIKE '%\"undone\": true%' OR source NOT IN ('file', 'refresh') AND (fetched_at >= ?"
            " OR fetched_at >= CASE outcome WHEN ? THEN ? ELSE ? END)",
            (now if since is None else since, NO_ANSWER, now - 3600, now - TRIED_DAYS * 86400))
        tried = {(r["book_id"], r["book_uuid"]) for r in rows}
    finally:
        con.close()
    library = _library()
    try:
        rows = library.execute("SELECT b.id, b.uuid FROM books b WHERE {} ORDER BY b.id DESC".format(
            " OR ".join("({})".format(sql) for sql in wanted))).fetchall()
    finally:
        library.close()
    return [book_id for book_id, uuid in rows if (book_id, uuid or "") not in tried]


def run_totals(source, since):
    """``{"tried", "filled"}`` for a run that started at ``since``."""
    con = _connect()
    try:
        row = con.execute(
            "SELECT COUNT(DISTINCT book_id) AS tried, COUNT(DISTINCT CASE WHEN outcome = ? THEN book_id END) AS filled"
            " FROM cwa_metadata_fetches WHERE source = ? AND fetched_at >= ?", (APPLIED, source, since)).fetchone()
        return {"tried": row["tried"], "filled": row["filled"]}
    finally:
        con.close()
