# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The three Nextcloud Notes requests KOReader's exporter makes, answered by CWA.

In KOReader: Export highlights -> Choose formats and services -> Nextcloud Notes, with
CWA's ``<root>/kosync/notes`` as the "Nextcloud URL", the CWA username and a sync
password. KOReader then calls, under ``<url>/index.php/apps/notes/api/v1/``:

* ``GET notes?category=<c>`` to find an existing note by its title,
* ``POST notes`` with ``{title, content, category}`` for a new book,
* ``PUT notes/<id>`` with the same body for a book it has sent before.

It accepts only status 200 with a JSON body. Highlights are parsed and matched to a
book in progress_syncing.highlights. See plugins/exporter.koplugin/target/nextcloud.lua
in KOReader for the client side.
"""

from flask import g, jsonify, request
from sqlalchemy.exc import SQLAlchemyError

from ... import csrf, logger
from .. import highlights
from ..sync_password import note_use
from .kosync import (ERROR_UNAUTHORIZED_USER, KOSyncError, _require_kosync_enabled, authenticate_user,
                     handle_sync_error, kosync)

log = logger.create()

BASE = "/kosync/notes/index.php/apps/notes/api/v1/notes"


def _note_json(note, content=None):
    modified = int(note.modified.timestamp())
    data = {
        "id": note.id,
        "etag": "{}-{}".format(note.id, modified),
        "readonly": False,
        "title": note.title,
        "category": note.category,
        "favorite": False,
        "modified": modified,
    }
    if content is not None:
        data["content"] = content
    return data


def _signed_in():
    """(user, None) or (None, error response). Nextcloud clients use HTTP Basic."""
    blocked = _require_kosync_enabled()
    if blocked:
        return None, blocked
    try:
        user = authenticate_user()
    except KOSyncError as e:
        return None, handle_sync_error(e)
    if not user:
        resp, status = handle_sync_error(KOSyncError(ERROR_UNAUTHORIZED_USER, "Unauthorized"))
        resp.headers["WWW-Authenticate"] = 'Basic realm="CWA"'
        return None, (resp, status)
    note_use(g.get("kosync_password"))
    return user, None


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, "Expected a JSON object"
    title, content = data.get("title"), data.get("content", "")
    category = data.get("category") or ""
    if not isinstance(title, str) or not title.strip() or len(title) > highlights.MAX_TITLE:
        return None, "title must be text"
    if not isinstance(content, str) or len(content.encode("utf-8")) > highlights.MAX_CONTENT:
        return None, "content must be text, at most 2 MB"
    if not isinstance(category, str) or len(category) > highlights.MAX_TITLE:
        return None, "category must be text"
    return {"title": title.strip(), "content": content, "category": category}, None


@csrf.exempt
@kosync.route(BASE, methods=["GET"])
def notes_list():
    user, error = _signed_in()
    if error:
        return error
    category = request.args.get("category")
    try:
        notes = highlights.list_notes(user.id, category)
    except SQLAlchemyError as e:
        log.error("Could not list KOReader notes: %s", e)
        return jsonify({"message": "Database error"}), 500
    return jsonify([_note_json(n) for n in notes])


def _save(user, note_id=None):
    body, problem = _body()
    if problem:
        return jsonify({"message": problem}), 400
    try:
        note = highlights.save_note(user.id, note_id=note_id, **body)
    except SQLAlchemyError as e:
        log.error("Could not save KOReader highlights: %s", e)
        return jsonify({"message": "Database error"}), 500
    if note is None:
        return jsonify({"message": "Note not found"}), 404
    log.info("KOReader highlights for %r from %s: %d, book %s", note.title, user.name,
             note.highlights, note.book_id)
    return jsonify(_note_json(note, body["content"]))


@csrf.exempt
@kosync.route(BASE, methods=["POST"])
def notes_create():
    user, error = _signed_in()
    if error:
        return error
    return _save(user)


@csrf.exempt
@kosync.route(BASE + "/<int:note_id>", methods=["PUT"])
def notes_update(note_id):
    user, error = _signed_in()
    if error:
        return error
    return _save(user, note_id)
