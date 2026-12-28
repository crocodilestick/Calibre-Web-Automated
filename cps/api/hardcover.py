# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Hardcover review queue and auto-fetch trigger (admin only).

Mirrors the classic routes in cps/admin.py: /admin/hardcover/review-matches,
review-action, review-reject-all and /hardcover_auto_fetch. New here: the matches the
lookup applied by itself, each with an undo, and a stop for a running lookup.
"""

import json
import os
from datetime import datetime

from flask import jsonify, request

from . import api_v1, api_error, paging
from .serializers import serialize_book_list_item, serialize_pagination
from .. import calibre_db, config, db, logger, ub
from ..cw_login import current_user
from ..pagination import Pagination
from ..services import hardcover_ids
from ..usermanagement import login_required_if_no_ano
from .cwa import admin_only

log = logger.create()

_STATUS_NAMES = {0: "waiting", 1: "failed", 2: "running", 3: "finished", 4: "ended", 5: "cancelled"}
_ACTIVE = (0, 2)
_COUNTERS = ("books_processed", "auto_matched", "queued_for_review", "skipped_no_results", "errors")


def _token_available():
    return bool(getattr(config, "config_hardcover_token", None) or os.getenv("HARDCOVER_TOKEN"))


def _https(url):
    if not url:
        return None
    url = str(url)
    if url.startswith("//"):
        url = "https:" + url
    return url.replace("http://", "https://", 1)


def _serialize_match(match, book):
    try:
        results = json.loads(match.hardcover_results) or []
        scores = json.loads(match.confidence_scores) or []
    except (TypeError, ValueError):
        return None
    candidates = []
    for index, result in enumerate(results):
        if not isinstance(result, dict):
            continue
        score = scores[index] if index < len(scores) else None
        candidates.append({
            "id": str(result.get("id", "")),
            "title": result.get("title") or "",
            "authors": result.get("authors") or [],
            "url": result.get("url") or None,
            "cover_url": _https(result.get("cover")),
            "description": result.get("description") or "",
            "series": result.get("series") or None,
            "series_index": result.get("series_index") or None,
            "publisher": result.get("publisher") or None,
            "published_date": result.get("publishedDate") or None,
            "identifiers": result.get("identifiers") or {},
            "confidence": float(score[0]) if isinstance(score, (list, tuple)) and score else None,
            "reason": str(score[1]) if isinstance(score, (list, tuple)) and len(score) > 1 else None,
        })
    return {
        "id": match.id,
        "book_id": match.book_id,
        "book_title": match.book_title,
        "book_authors": match.book_authors,
        "search_query": match.search_query,
        "created_at": match.created_at,
        "book": serialize_book_list_item(book) if book else None,
        "candidates": candidates,
    }


def _pending():
    return ub.session.query(ub.HardcoverMatchQueue).filter(ub.HardcoverMatchQueue.reviewed == 0)


def count_waiting():
    """How many matches wait for an admin, or None when Hardcover isn't in use here."""
    waiting = _pending().count()
    return waiting if waiting or _token_available() else None


@api_v1.route("/admin/hardcover/matches")
@login_required_if_no_ano
@admin_only
def hardcover_matches():
    """Those waiting for an admin, or with ?applied=1 those the lookup applied by itself."""
    page, per_page = paging()
    query = _pending()
    if request.args.get("applied") == "1":
        query = ub.session.query(ub.HardcoverMatchQueue).filter(
            ub.HardcoverMatchQueue.review_action == hardcover_ids.AUTO)
    total = query.count()
    rows = (query.order_by(ub.HardcoverMatchQueue.created_at.desc(), ub.HardcoverMatchQueue.id.desc())
            .offset((page - 1) * per_page).limit(per_page).all())
    ids = {row.book_id for row in rows}
    books = {}
    if ids:
        books = {b.id: b for b in calibre_db.session.query(db.Books).filter(db.Books.id.in_(ids)).all()}
    items = [m for m in (_serialize_match(row, books.get(row.book_id)) for row in rows) if m is not None]
    body = serialize_pagination(Pagination(page, per_page, total), items)
    body["hardcover_configured"] = _token_available()
    return jsonify(body)


def _mark(match, action, selected=None):
    match.reviewed = 1
    match.review_action = action
    if selected is not None:
        match.selected_result_id = str(selected)
    match.reviewed_at = datetime.utcnow().isoformat()
    match.reviewed_by = current_user.name


def _undo(match):
    """Take an ID the lookup wrote off the book again. The match counts as rejected from
    then on, so the next run doesn't bring it back."""
    if match.review_action != hardcover_ids.AUTO:
        return api_error("not_applied", "This match was not applied automatically", 409)
    try:
        identifiers = json.loads(match.hardcover_results)[0].get("identifiers")
        hardcover_ids.remove_identifiers(calibre_db, match.book_id, identifiers)
        calibre_db.session.commit()
        _mark(match, "reject")
        ub.session.commit()
    except Exception as exc:
        calibre_db.session.rollback()
        ub.session.rollback()
        log.error("Error undoing Hardcover match: %s", exc)
        return api_error("undo_failed", str(exc), 500)
    log.info("User %s undid the Hardcover match of book %s", current_user.name, match.book_id)
    return jsonify({"id": match.id, "action": "undo", "book_id": match.book_id})


@api_v1.route("/admin/hardcover/matches/<int:match_id>", methods=["POST"])
@login_required_if_no_ano
@admin_only
def hardcover_match_action(match_id):
    payload = request.get_json(silent=True) if request.data else {}
    if not isinstance(payload, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    action = payload.get("action")
    if action not in ("accept", "reject", "skip", "undo"):
        return api_error("invalid_action", "action must be accept, reject, skip or undo", 400)

    match = ub.session.query(ub.HardcoverMatchQueue).filter(ub.HardcoverMatchQueue.id == match_id).first()
    if not match:
        return api_error("not_found", "Match not found", 404)
    if action == "undo":
        return _undo(match)
    if match.reviewed:
        return api_error("already_reviewed", "This match was already reviewed", 409)

    if action != "accept":
        _mark(match, action)
        ub.session.commit()
        log.info("User %s %sed Hardcover match for book %s", current_user.name, action, match.book_id)
        return jsonify({"id": match.id, "action": action})

    try:
        results = json.loads(match.hardcover_results) or []
    except (TypeError, ValueError):
        return api_error("invalid_match", "Stored match data is unreadable", 500)
    result_id = payload.get("result_id")
    if result_id is None:
        selected = results[0] if results else None
    else:
        selected = next((r for r in results if isinstance(r, dict) and str(r.get("id")) == str(result_id)), None)
    if not selected:
        return api_error("result_not_found", "Selected result not found", 400)

    book = calibre_db.session.query(db.Books).filter(db.Books.id == match.book_id).first()
    if not book:
        return api_error("book_not_found", "Book not found", 404)

    try:
        hardcover_ids.write_identifiers(calibre_db, match.book_id, selected.get("identifiers"))
        calibre_db.session.commit()
        _mark(match, "accept", selected.get("id"))
        ub.session.commit()
    except Exception as exc:
        calibre_db.session.rollback()
        ub.session.rollback()
        log.error("Error applying Hardcover ID: %s", exc)
        return api_error("apply_failed", str(exc), 500)

    log.info("User %s accepted Hardcover match for book %s", current_user.name, match.book_id)
    return jsonify({"id": match.id, "action": "accept", "result_id": str(selected.get("id")),
                    "book_id": match.book_id})


@api_v1.route("/admin/hardcover/matches/reject-all", methods=["POST"])
@login_required_if_no_ano
@admin_only
def hardcover_reject_all():
    try:
        count = _pending().update({
            ub.HardcoverMatchQueue.reviewed: 1,
            ub.HardcoverMatchQueue.review_action: "reject",
            ub.HardcoverMatchQueue.reviewed_at: datetime.utcnow().isoformat(),
            ub.HardcoverMatchQueue.reviewed_by: current_user.name,
        }, synchronize_session=False)
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise
    log.info("User %s rejected all pending Hardcover matches (%s)", current_user.name, count)
    return jsonify({"count": count})


def _latest_task():
    from ..services.worker import WorkerThread
    found = None
    # A run in another web worker is read from its status file, which has the counts.
    for queued in WorkerThread.get_instance().tasks_added_here:
        if queued.task.__class__.__name__ == "TaskAutoHardcoverID":
            found = queued
    return found


def _status_body():
    queued = _latest_task()
    shared = hardcover_ids.load_status()      # the run may live in another web worker
    task = None
    if queued is not None and (shared is None or (queued.added and queued.added.isoformat() > str(shared.get("added")))):
        t = queued.task
        shared = dict({name: getattr(t, name, 0) for name in _COUNTERS}, stat=t.stat, progress=t.progress, error=t.error,
                      user=queued.user, added=queued.added.isoformat() if queued.added else None)
        running = shared["stat"] in _ACTIVE
    else:
        running = shared is not None and hardcover_ids.running()
    if shared is not None:
        stat = shared.get("stat")
        if stat in _ACTIVE and not running:
            stat = 4                            # its web worker was restarted
        task = {
            "status": _STATUS_NAMES.get(stat, "unknown"),
            "progress": round(float(shared.get("progress") or 0), 3),
            "error": shared.get("error") or None,
            "user": shared.get("user"),
            "added": shared.get("added"),
            **{name: shared.get(name) or 0 for name in _COUNTERS},
        }
    return {
        "hardcover_configured": _token_available(),
        "running": bool(running),
        "pending_matches": _pending().count(),
        "task": task,
    }


@api_v1.route("/admin/hardcover/auto-fetch")
@login_required_if_no_ano
@admin_only
def hardcover_auto_fetch_status():
    return jsonify(_status_body())


@api_v1.route("/admin/hardcover/auto-fetch", methods=["POST"])
@login_required_if_no_ano
@admin_only
def hardcover_auto_fetch_start():
    if not _token_available():
        return api_error("hardcover_not_configured",
                         "No Hardcover token available. Set HARDCOVER_TOKEN or add it in Settings > Metadata (the wrench next to Hardcover).",
                         400)
    if _status_body()["running"]:
        return api_error("already_running", "A Hardcover auto-fetch task is already queued or running", 409)

    from cwa_db import CWA_DB
    from ..tasks.auto_hardcover_id import TaskAutoHardcoverID
    from ..services.worker import WorkerThread

    settings = CWA_DB().get_cwa_settings()
    task = TaskAutoHardcoverID(
        min_confidence=float(settings.get("hardcover_auto_fetch_min_confidence", 0.85)),
        user=current_user.name,
    )
    WorkerThread.add(current_user.name, task, hidden=False)
    log.info("Hardcover auto-fetch task manually triggered by %s", current_user.name)
    return jsonify(_status_body()), 202


@api_v1.route("/admin/hardcover/auto-fetch", methods=["DELETE"])
@login_required_if_no_ano
@admin_only
def hardcover_auto_fetch_stop():
    if hardcover_ids.running():
        hardcover_ids.request_stop()
    return jsonify(_status_body())
