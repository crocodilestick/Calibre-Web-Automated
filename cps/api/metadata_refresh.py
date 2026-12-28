# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Fetch the metadata of chosen books again, see how each one went, and undo it.

POST /books/bulk/refresh             start a run over the selected books
GET  /metadata/refreshes             your runs (an admin sees everyone's) and what to offer for a new one
GET  /metadata/refreshes/<id>        one run, a page of its books and what changed on them
POST /metadata/refreshes/<id>/stop   leave out the books not looked up yet
POST /metadata/refreshes/<id>/undo   put back what the run changed on some of its books

The worker does the lookups (scripts/cwa_metadata_jobs.py). Which books were chosen and how
they went is kept by cps/services/metadata_refresh.py, the changes by metadata_history.py.
"""

import json
from datetime import datetime, timezone

from flask import jsonify, request
from sqlalchemy.exc import IntegrityError, InvalidRequestError, OperationalError

from . import api_v1, api_error, paging
from .bulk import MAX_BULK_IDS, _book_ids
from .metadata import _UndoFailed, _check_edit, _fetch_json, undo_fetch
from .serializers import serialize_book_list_item, serialize_pagination
from .. import calibre_db, db, logger
from ..cw_login import current_user
from ..metadata_match import FIELDS
from ..pagination import Pagination
from ..services import metadata_history as history
from ..services import metadata_refresh as refresh

log = logger.create()

UNDO_BOOKS = 25      # per request; the page asks again until it is through
GROUPS = ("changed", "unmatched", "same", "unanswered", "waiting")
_GROUP_OF = {
    history.APPLIED: "changed", history.NO_MATCH: "unmatched", history.UNSURE: "unmatched",
    history.NOTHING_NEW: "same", history.SKIPPED: "same", refresh.GONE: "same",
    history.NO_ANSWER: "unanswered",
}


def _visible(book_ids):
    """{id: book} for the ones this account sees, like get_filtered_book for each."""
    return {b.id: b for b in calibre_db.session.query(db.Books).filter(db.ids_in(db.Books.id, book_ids))
            .filter(calibre_db.common_filters(allow_show_archived=True)).all()}


def _settings():
    from cwa_db import CWA_DB
    return CWA_DB().get_cwa_settings()


def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat() if seconds else None


def _being_done():
    """The ids of the runs the worker has a job for. A run without one was given up."""
    from ..services import task_jobs
    jobs = task_jobs._jobs_module()
    return {job.payload.get("run") for job in
            task_jobs.store().list(kind=jobs.METADATA_REFRESH_KIND, states=jobs.ACTIVE_STATES)}


def _run_json(run, active):
    return {"id": run["id"], "started_at": _iso(run["started_at"]), "started_by": run["user_name"],
            "mode": "replace" if run["replaces"] else "fill", "fields": run["fields"],
            "total": run["total"], "waiting": run["waiting"] or 0, "changed": run["changed"] or 0,
            "running": run["running"] and run["id"] in active}


def _own_run(run_id):
    """(run, None), or (None, error response)."""
    denied = _check_edit()
    if denied:
        return None, denied
    run = refresh.get(run_id)
    if run is None or not (current_user.role_admin() or run["user_id"] == int(current_user.id)):
        return None, api_error("not_found", "There is no such run", 404)
    return run, None


@api_v1.route("/books/bulk/refresh", methods=["POST"])
def bulk_refresh():
    """{"book_ids": [...], "mode": "fill" or "replace", "fields": [...]}"""
    denied = _check_edit()
    if denied:
        return denied
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_request", "Expected a JSON object", 400)
    book_ids = _book_ids(data.get("book_ids"))
    if book_ids is None:
        return api_error("invalid_book_ids",
                         "book_ids must be a non-empty list of at most {} book ids".format(MAX_BULK_IDS), 400)
    if data.get("mode") not in ("fill", "replace"):
        return api_error("invalid_mode", "mode must be fill or replace", 400)
    fields = data.get("fields")
    if not isinstance(fields, list) or not fields or not all(isinstance(f, str) and f in FIELDS for f in fields):
        return api_error("invalid_fields", "fields must list one or more of: " + ", ".join(FIELDS), 400)
    from .. import metadata_helper
    from ..services import task_jobs
    if not task_jobs.worker_alive():
        return api_error("no_worker", "The background worker isn't running, so nothing can be fetched", 503)
    if not metadata_helper._active_providers(_settings()):
        return api_error("no_providers", "No metadata provider is switched on in the settings", 409)
    seen = _visible(book_ids)
    chosen = [(i, str(seen[i].uuid or "")) for i in book_ids if i in seen]
    if not chosen:
        return api_error("not_found", "None of these books was found", 404)
    run_id = refresh.create(int(current_user.id), current_user.name, chosen, set(fields), data["mode"] == "replace")
    jobs = task_jobs._jobs_module()
    task_jobs.store().enqueue(jobs.METADATA_REFRESH_KIND, {"run": run_id}, lane=jobs.LANE_FETCH, priority=-5,
                              created_by=current_user.name)
    log.info("User %s fetches the metadata of %s book(s) again (%s: %s)", current_user.name, len(chosen),
             data["mode"], ", ".join(fields))
    return jsonify({"run": _run_json(refresh.get(run_id), _being_done())}), 202


@api_v1.route("/metadata/refreshes")
def metadata_refreshes():
    """``fields``: what automatic fetching may touch, to start from. ``removes_duplicates``: a
    book whose new title and author make it a second copy will be removed by the duplicate settings."""
    denied = _check_edit()
    if denied:
        return denied
    from ..metadata_helper import enabled_fields
    from ..services import task_jobs
    settings, active = _settings(), _being_done()
    enabled = enabled_fields(settings)
    return jsonify({
        "available": task_jobs.worker_alive(),
        "fields": [name for name in FIELDS if name in enabled],
        "removes_duplicates": bool(settings.get("duplicate_auto_resolve_enabled", 0)),
        "runs": [_run_json(r, active) for r in refresh.runs(None if current_user.role_admin() else int(current_user.id))],
    })


def _closest(row):
    found = json.loads(row["closest"]) if row["closest"] else None
    result = (found or {}).get("result") or {}
    if not result.get("title"):
        return None
    return {"title": result["title"], "authors": result.get("authors") or [], "provider": found.get("provider")}


def _can_undo(row):
    return bool(row["outcome"] == history.APPLIED and row["changes"] and row["latest"] and not row["undone_at"])


def _book_json(row, book):
    changes = []
    if row["changes"] and not row["undone_at"]:
        fetch = {"id": row["fetch_id"], "fetched_at": 0, "providers": [], "changes": json.loads(row["changes"])}
        changes = _fetch_json(fetch, book)["changes"]
    return {"book": serialize_book_list_item(book), "outcome": row["outcome"], "changes": changes,
            "undone": bool(row["undone_at"]), "can_undo": _can_undo(row), "closest": _closest(row)}


@api_v1.route("/metadata/refreshes/<int:run_id>")
def metadata_refresh(run_id):
    """``show`` limits the books to one group. ``undoable`` and ``again`` (no answer, or never
    looked up) are ids from all pages, for the buttons that act on all of them."""
    run, error = _own_run(run_id)
    if error:
        return error
    show = request.args.get("show", "all")
    if show != "all" and show not in GROUPS:
        return api_error("invalid_filter", "show must be all or one of: " + ", ".join(GROUPS), 400)
    rows = refresh.books(run_id)
    seen = _visible([r["book_id"] for r in rows])
    rows = [r for r in rows if r["book_id"] in seen and str(seen[r["book_id"]].uuid or "") == r["book_uuid"]]
    groups = [(_GROUP_OF.get(r["outcome"], "waiting"), r) for r in rows]
    counts = {"all": len(rows), **{g: sum(1 for group, _row in groups if group == g) for g in GROUPS}}
    shown = [r for group, r in groups if show in ("all", group)]
    page, per_page = paging()
    out = _run_json(run, _being_done())
    body = serialize_pagination(Pagination(page, per_page, len(shown)),
                                [_book_json(r, seen[r["book_id"]]) for r in shown[(page - 1) * per_page:page * per_page]])
    return jsonify({**body, "run": out, "counts": counts,
                    "undoable": [r["book_id"] for r in rows if _can_undo(r)],
                    "again": [] if out["running"] else
                    [r["book_id"] for group, r in groups if group in ("unanswered", "waiting")]})


@api_v1.route("/metadata/refreshes/<int:run_id>/stop", methods=["POST"])
def metadata_refresh_stop(run_id):
    """The book being looked up is finished, the rest is left out."""
    _run, error = _own_run(run_id)
    if error:
        return error
    refresh.stop(run_id)
    return jsonify({"run": _run_json(refresh.get(run_id), _being_done())})


@api_v1.route("/metadata/refreshes/<int:run_id>/undo", methods=["POST"])
def metadata_refresh_undo(run_id):
    """{"book_ids": [...]}. ``kept`` counts the books where a field stayed because somebody
    edited it since, or because the old cover is gone."""
    _run, error = _own_run(run_id)
    if error:
        return error
    data = request.get_json(silent=True)
    ids = _book_ids(data.get("book_ids")) if isinstance(data, dict) else None
    if ids is None or len(ids) > UNDO_BOOKS:
        return api_error("invalid_book_ids", "book_ids must be a list of 1 to {} book ids".format(UNDO_BOOKS), 400)
    rows = {r["book_id"]: r for r in refresh.books(run_id)}
    done, kept, failed = [], 0, []
    for book_id in ids:
        book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
        change = history.latest_change(book.id, book.uuid) if book and book_id in rows else None
        if change is None or change["id"] != rows[book_id]["fetch_id"]:
            failed.append({"id": book_id, "message": "There is no such change to undo"})
            continue
        try:
            kept += bool(undo_fetch(book, change))
            done.append(book_id)
        except (_UndoFailed, InvalidRequestError, OperationalError, IntegrityError) as exc:
            calibre_db.session.rollback()
            log.error("Could not undo the metadata fetch of book %s: %s", book_id, exc)
            failed.append({"id": book_id, "message": "The book could not be saved"})
    return jsonify({"done": done, "kept": kept, "failed": failed})
