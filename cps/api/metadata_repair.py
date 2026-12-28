# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Find and repair books that hold another book's metadata (admin only). The rules are in
cps/services/metadata_repair.py; a repair is saved like an edit and can be undone on the
book's page."""

import time

from flask import jsonify, request
from sqlalchemy.exc import SQLAlchemyError

from . import api_v1, api_error
from . import edit as api_edit
from .bulk import _book_ids
from .cwa import admin_only
from .serializers import cover_url_for
from .. import calibre_db, config, db, editbooks, logger
from ..cw_login import current_user
from ..services import metadata_history as history
from ..services import metadata_repair as repair
from ..usermanagement import login_required_if_no_ano

log = logger.create()

SCAN_BOOKS = 100      # per request; the page asks again until it is through
REPAIR_BOOKS = 50


def _removes_duplicates():
    from cwa_db import CWA_DB
    return bool(CWA_DB().get_cwa_settings().get("duplicate_auto_resolve_enabled", 0))


def _no_files():
    if config.config_use_google_drive:
        return api_error("google_drive", "This needs the book files on this server, not on Google Drive", 409)
    return None


@api_v1.route("/admin/metadata/repair")
@login_required_if_no_ano
@admin_only
def metadata_repair_scan():
    """The next books after id ``after`` that don't match their file. ``next`` is where to go
    on, or null at the end. ``kept`` counts those left out because an admin marked them as
    correct. ``removes_duplicates``: a repaired book that turns out to be a
    second copy will be removed by the duplicate settings."""
    denied = _no_files()
    if denied:
        return denied
    after = request.args.get("after", 0, type=int)
    books = (calibre_db.session.query(db.Books).filter(db.Books.id > after)
             .order_by(db.Books.id).limit(SCAN_BOOKS).all())
    items, unreadable, kept, backups = [], 0, 0, {}
    for book in books:
        found, readable = repair.plan_for(book, config.get_book_path(), backups)
        unreadable += not readable
        if not found:
            continue
        now = history.snapshot(book)
        if history.is_kept(book.id, str(book.uuid or ""), now):
            kept += 1
        else:
            items.append({"book_id": book.id, "title": book.title, "authors": now["authors"],
                          "cover_url": cover_url_for(book, "sm") if book.has_cover else None,
                          "reasons": found.reasons, "changes": found.changes})
    return jsonify({"removes_duplicates": _removes_duplicates(), "items": items, "checked": len(books), "unreadable": unreadable, "kept": kept,
                    "total": calibre_db.session.query(db.Books).count(),
                    "next": books[-1].id if len(books) == SCAN_BOOKS else None})


@api_v1.route("/admin/metadata/repair/kept", methods=["POST"])
@login_required_if_no_ano
@admin_only
def metadata_repair_keep():
    """{"id": 1}: the book is right as it is, so leave it off the list. A new title or author
    brings it back."""
    payload = request.get_json(silent=True)
    ids = _book_ids([payload.get("id")]) if isinstance(payload, dict) else None
    if not ids:
        return api_error("invalid_id", "id must be a book id", 400)
    book = calibre_db.get_book(ids[0])
    if not book:
        return api_error("not_found", "Book not found", 404)
    history.keep_as_is(book.id, str(book.uuid or ""), history.snapshot(book))
    return jsonify({"kept": 1})


@api_v1.route("/admin/metadata/repair/kept", methods=["DELETE"])
@login_required_if_no_ano
@admin_only
def metadata_repair_unkeep():
    """List the book ``id`` again, or without one all that were marked as correct."""
    book_id = None
    if "id" in request.args:
        book_id = request.args.get("id", type=int)
        if not book_id:
            return api_error("invalid_id", "id must be a book id", 400)
    return jsonify({"kept": history.forget_kept(book_id)})


def _repair(book_id):
    """Repair one book. Returns an error message or None."""
    started = time.monotonic()
    book = calibre_db.get_book(book_id)
    if not book:
        return "Book not found"
    found, readable = repair.plan_for(book, config.get_book_path())
    if not readable:
        return "The book's file can't be read"
    if not found:
        return None           # repaired meanwhile
    before, uuid = history.snapshot(book), str(book.uuid or "")
    calibre_db.create_functions(config)
    try:
        to_save = api_edit._form_values(repair.edits(found.changes), book)
        changed_fields = dict(to_save)
        modified, error = api_edit._apply_edit(book, to_save)
        if error:
            api_edit._rollback()
            return str(error)
        editbooks.commit_book_edit(book, changed_fields, modified, started)
    except api_edit._Invalid as exc:
        api_edit._rollback()
        return "{}: {}".format(exc.field, exc.message)
    except (SQLAlchemyError, ValueError) as exc:
        api_edit._rollback()
        log.error("Could not repair the metadata of book %s: %s", book_id, exc)
        return "Database error while saving the book"
    book = calibre_db.get_book(book_id)
    calibre_db.session.expire(book)      # a new description only shows once re-read
    changes = history.changes_between(before, history.snapshot(book),
                                      {c["field"]: repair.SOURCE_NAME for c in found.changes})
    if changes:
        history.record(book_id, uuid, book.title, history.FROM_FILE, history.APPLIED, [repair.SOURCE_NAME], changes)
    return None


@api_v1.route("/admin/metadata/repair", methods=["POST"])
@login_required_if_no_ano
@admin_only
def metadata_repair_run():
    """{"ids": [...], "lookup": true, "covers": [...]}: put the file's values back, then look the
    books up again in the background for what is missing now. Those in ``covers`` get a new
    cover as well, when a match has one."""
    denied = _no_files()
    if denied:
        return denied
    payload = request.get_json(silent=True)
    ids = _book_ids(payload.get("ids")) if isinstance(payload, dict) else None
    if ids is None or len(ids) > REPAIR_BOOKS:
        return api_error("invalid_ids", "ids must be a list of 1 to {} book ids".format(REPAIR_BOOKS), 400)
    covers = _book_ids(payload["covers"]) if payload.get("covers") else []
    if covers is None or not set(covers) <= set(ids):
        return api_error("invalid_covers", "covers must be a list of ids that are in ids too", 400)
    done, failed = [], []
    for book_id in ids:
        message = _repair(book_id)
        if message:
            failed.append({"id": book_id, "message": message})
        else:
            done.append(book_id)
    looking_up = False
    if done:
        editbooks._queue_duplicate_scan_after_change(done)
        if payload.get("lookup"):
            from ..services import task_jobs
            jobs = task_jobs._jobs_module()
            lookup = {"book_ids": done}
            if set(covers) & set(done):
                lookup["covers"] = [i for i in covers if i in done]
            task_jobs.store().enqueue(jobs.METADATA_REPAIR_KIND, lookup, lane=jobs.LANE_FETCH,
                                      created_by=current_user.name)
            looking_up = task_jobs.worker_alive()
    return jsonify({"done": done, "failed": failed, "looking_up": looking_up})
