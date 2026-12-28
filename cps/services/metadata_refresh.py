# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Fetching metadata again for books somebody chose: the runs and how each book went
(cwa_metadata_refreshes and cwa_metadata_refresh_books in cwa.db).

The list of books is the queue too: one without an outcome is still to do, so a run goes on
where it was after a restart. What changed on a book is in the change log
(metadata_history), which ``fetch_id`` points to.
"""

import json
import time

from . import metadata_history as history

GONE = "gone"            # deleted since
MAX_TRIES = 2            # for a book a provider did not answer for
KEEP_RUNS = 50           # and the changes they made stay on each book's page


def _connect():
    return history._connect()


def create(user_id, user_name, books, fields, replaces):
    """Store a run over ``books``, [(id, uuid)] in the order to do them. Returns its id."""
    con = _connect()
    try:
        with con:
            run = con.execute(
                "INSERT INTO cwa_metadata_refreshes (started_at, user_id, user_name, replaces, fields)"
                " VALUES (?, ?, ?, ?, ?)",
                (time.time(), user_id, user_name, int(replaces), json.dumps(sorted(fields)))).lastrowid
            con.executemany(
                "INSERT INTO cwa_metadata_refresh_books (run_id, position, book_id, book_uuid) VALUES (?, ?, ?, ?)",
                [(run, position, book_id, uuid or "") for position, (book_id, uuid) in enumerate(books)])
            con.execute("DELETE FROM cwa_metadata_refreshes WHERE id <= ?", (run - KEEP_RUNS,))
            con.execute("DELETE FROM cwa_metadata_refresh_books WHERE run_id <= ?", (run - KEEP_RUNS,))
        return run
    finally:
        con.close()


# ── for the worker ────────────────────────────────────────────────────────
def asked_for(run_id):
    from ..metadata_helper import Refresh
    run = get(run_id)
    return Refresh(set(run["fields"]), run["replaces"]) if run else Refresh(set())


def waiting(run_id):
    """[(book id, times tried)] still to do, those a provider owes an answer for last."""
    con = _connect()
    try:
        return [(r["book_id"], r["tries"]) for r in con.execute(
            "SELECT b.book_id, b.tries FROM cwa_metadata_refresh_books b JOIN cwa_metadata_refreshes r ON r.id = b.run_id"
            " WHERE b.run_id = ? AND b.outcome IS NULL AND r.stopped_at IS NULL ORDER BY b.tries, b.position",
            (run_id,))]
    finally:
        con.close()


def still_there(run_id, book_id):
    """Whether the chosen book still exists; its id may belong to another one by now."""
    con = _connect()
    try:
        row = con.execute("SELECT book_uuid FROM cwa_metadata_refresh_books WHERE run_id = ? AND book_id = ?",
                          (run_id, book_id)).fetchone()
    finally:
        con.close()
    return bool(row and row["book_uuid"] and history.book_uuid(book_id) == row["book_uuid"])


def note(run_id, book_id, result):
    """Store how a book went: a FetchResult, or None when it is gone or the fetch broke.
    Returns the outcome of this try."""
    if result is None:
        outcome = history.NO_ANSWER if still_there(run_id, book_id) else GONE
    else:
        outcome = result.outcome
    con = _connect()
    try:
        with con:
            con.execute(
                "UPDATE cwa_metadata_refresh_books SET tries = tries + 1, fetch_id = ?,"
                " outcome = CASE WHEN ? = ? AND tries + 1 < ? THEN NULL ELSE ? END WHERE run_id = ? AND book_id = ?",
                (result.log_id if result else None, outcome, history.NO_ANSWER, MAX_TRIES, outcome, run_id, book_id))
        return outcome
    finally:
        con.close()


# ── for the web app ───────────────────────────────────────────────────────
def _run(row):
    run = dict(row, fields=json.loads(row["fields"]), replaces=bool(row["replaces"]))
    run["running"] = bool(run["waiting"]) and not run["stopped_at"]
    return run


_RUNS = ("SELECT r.*, COUNT(b.book_id) AS total, SUM(b.outcome IS NULL) AS waiting, SUM(b.outcome = 'applied') AS changed"
         " FROM cwa_metadata_refreshes r JOIN cwa_metadata_refresh_books b ON b.run_id = r.id")


def get(run_id):
    con = _connect()
    try:
        row = con.execute(_RUNS + " WHERE r.id = ? GROUP BY r.id", (run_id,)).fetchone()
        return _run(row) if row else None
    finally:
        con.close()


def runs(user_id=None, limit=20):
    """The latest runs, newest first; only those of ``user_id`` when given."""
    con = _connect()
    try:
        return [_run(r) for r in con.execute(
            _RUNS + " WHERE ? IS NULL OR r.user_id = ? GROUP BY r.id ORDER BY r.id DESC LIMIT ?",
            (user_id, user_id, limit))]
    finally:
        con.close()


def books(run_id):
    """Each book of a run in order, with its row of the change log: ``latest`` is False once a
    later fetch changed the book, and only the latest change can be undone."""
    con = _connect()
    try:
        return [dict(r) for r in con.execute(
            "SELECT b.position, b.book_id, b.book_uuid, b.outcome, b.fetch_id, f.changes, f.closest, f.undone_at,"
            " NOT EXISTS (SELECT 1 FROM cwa_metadata_fetches n WHERE n.book_id = b.book_id AND n.id > f.id"
            "  AND n.outcome = 'applied' AND n.undone_at IS NULL) AS latest"
            " FROM cwa_metadata_refresh_books b LEFT JOIN cwa_metadata_fetches f ON f.id = b.fetch_id"
            " WHERE b.run_id = ? ORDER BY b.position", (run_id,))]
    finally:
        con.close()


def stop(run_id):
    con = _connect()
    try:
        with con:
            con.execute("UPDATE cwa_metadata_refreshes SET stopped_at = ? WHERE id = ? AND stopped_at IS NULL",
                        (time.time(), run_id))
    finally:
        con.close()


def is_stopped(run_id):
    con = _connect()
    try:
        row = con.execute("SELECT stopped_at FROM cwa_metadata_refreshes WHERE id = ?", (run_id,)).fetchone()
        return row is None or row["stopped_at"] is not None
    finally:
        con.close()
