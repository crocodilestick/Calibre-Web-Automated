# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What became of the books an account uploaded: the upload page's list.

An upload is known by the name of its file in the ingest folder,
"new_<user id>_<UTC time>_<original name>" (editbooks.queue_new_book_upload), which no other
upload shares. Its story is in up to three places:

* its ingest job (cwa_jobs in cwa.db), when the job worker runs;
* the ingest folder, where the file stays until it is imported;
* cwa_original_uploads, which names the book each imported file became.
"""

import os
import re
import time
from datetime import datetime, timedelta, timezone

from .. import book_filter, calibre_db, db, libraries, logger
from . import ingest_queue, task_jobs

log = logger.create()

DAY = 24 * 3600
MOST = 500

QUEUED, IMPORTING, FAILED = "queued", "importing", "failed"
DONE = "done"            # in the library
DUPLICATE = "duplicate"  # the library already had it
HELD = "held"            # hidden until an admin approves it
ASKED, DENIED = "asked", "denied"  # a child's upload: a grown-up looks first, or said no
REMOVED = "removed"      # imported, and deleted from the library since

_NAME = re.compile(r"new_\d+_(\d{8}_\d{6}_\d{6})_(.+)", re.S)


def recent(user):
    """[{id, name, at, state, reason, book}] of this account's uploads of the last day, newest
    first. ``reason`` says why an upload failed, ``book`` is {id, title} once the account may
    open it."""
    prefix = f"new_{int(user.id)}_"
    found = {}
    for name in _waiting_files(prefix):
        found[name] = {"state": QUEUED}
    found.update(_from_jobs(prefix))
    _add_recorded_books(prefix, found)

    oldest = datetime.now(timezone.utc) - timedelta(seconds=DAY)
    rows = []
    for name, story in found.items():
        parts = _NAME.fullmatch(name)
        at = _time(parts.group(1)) if parts else None
        if at is None or (at < oldest and story["state"] not in (QUEUED, IMPORTING)):
            continue
        rows.append(dict(story, id=name, name=parts.group(2), at=at))
    rows.sort(key=lambda row: row["id"], reverse=True)
    rows = rows[:MOST]
    _settle(user, rows)
    return [{"id": row["id"], "name": row["name"], "at": row["at"].isoformat(), "state": row["state"],
             "reason": row.get("reason"), "book": row.get("book")} for row in rows]


def _time(text):
    try:
        return datetime.strptime(text, "%Y%m%d_%H%M%S_%f").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _waiting_files(prefix):
    from ..editbooks import get_ingest_dir
    try:
        with os.scandir(get_ingest_dir()) as entries:
            return [e.name for e in entries if e.name.startswith(prefix)
                    and not e.name.endswith((".uploading", ".cwa.json", ".cwa.failed.json"))]
    except OSError as e:
        log.debug("Could not list the ingest folder: %s", e)
        return []


def _from_jobs(prefix):
    """{file name: story} of the uploads that have an ingest job."""
    try:
        jobs = task_jobs.store()
        rows = jobs.con.execute(
            "SELECT id FROM cwa_jobs WHERE kind = ? AND instr(payload, ?) > 0 "
            "AND (created_at > ? OR state IN ('queued', 'running')) ORDER BY id DESC LIMIT ?",
            (ingest_queue.INGEST_KIND, "/" + prefix, time.time() - DAY, MOST)).fetchall()
        found = {}
        for row in rows:
            job = jobs.get(row[0])
            name = os.path.basename(((job and job.payload) or {}).get("path") or "")
            if not name.startswith(prefix):
                continue
            story = _story(job)
            # A second job for a file the first one took has nothing to say.
            if name not in found or found[name].get("reason") == "missing":
                found[name] = story
        return found
    except Exception as e:  # noqa: BLE001 - the files and the import record still tell most of it
        log.warning("Could not read the ingest jobs: %s", e)
        return {}


def _story(job):
    result = job.result if isinstance(job.result, dict) else {}
    if job.state == "queued":
        return {"state": QUEUED}
    if job.state in ("running", "cancel_requested"):
        return {"state": IMPORTING}
    if job.state == "cancelled":
        return {"state": FAILED, "reason": "cancelled"}
    if job.state != "done":
        return {"state": FAILED, "reason": "timeout" if "timeout" in (job.error or "") else "error"}
    if result.get("skipped"):
        return {"state": FAILED, "reason": "missing"}
    if result.get("duplicate"):
        return {"state": DUPLICATE, "book_id": result.get("book_id")}
    if result.get("book_id") is not None:
        return {"state": DONE, "book_id": int(result["book_id"])}
    # Not every import reports its book; cwa_original_uploads may still know it.
    return {"state": FAILED, "reason": "ignored" if result.get("ignored") else "error"}


def _add_recorded_books(prefix, found):
    if found and all(s["state"] in (QUEUED, IMPORTING, DUPLICATE) or "book_id" in s for s in found.values()) \
            and task_jobs.worker_alive():
        return
    import original_uploads
    try:
        with original_uploads._cwa() as cwa:
            rows = cwa.execute("SELECT filename, book_id FROM cwa_original_uploads "
                               "WHERE created_at > datetime('now', '-1 day') AND substr(filename, 1, ?) = ? "
                               "ORDER BY rowid DESC LIMIT ?", (len(prefix), prefix, MOST)).fetchall()
    except Exception as e:  # noqa: BLE001
        log.warning("Could not read the import record: %s", e)
        return
    for name, book_id in rows:
        if "book_id" not in found.get(name, {}) and found.get(name, {}).get("state") != IMPORTING:
            found[name] = {"state": DONE, "book_id": int(book_id)}


def _settle(user, rows):
    """Say what the account may know of each book: only one it may open gets its title and a link."""
    ids = {row["book_id"] for row in rows if row.get("book_id") is not None}
    if not ids:
        return
    calibre_db.ensure_session()
    books = calibre_db.session.query(db.Books.id, db.Books.title).filter(db.Books.id.in_(ids))
    open_to_them = dict(books.filter(calibre_db.not_held()).all())
    with book_filter.whole_library():
        there = {row.id for row in books}
        released = {row.id for row in books.filter(calibre_db.not_held())}
    answers = {}
    if user.limited():
        answers = {row.book_id: ASKED if row.state == libraries.OFFERED else DENIED
                   for row in libraries.own_uploads(user) if row.book_id in there}
    for row in rows:
        book_id = row.get("book_id")
        if book_id is None:
            continue
        if book_id not in there:
            row["state"] = REMOVED
        elif book_id in answers:
            row["state"] = answers[book_id]
        elif book_id not in released:
            row["state"] = HELD
        elif book_id in open_to_them:
            row["book"] = {"id": book_id, "title": open_to_them[book_id]}
