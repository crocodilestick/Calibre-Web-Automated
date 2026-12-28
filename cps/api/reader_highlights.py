# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Highlights made in the web reader.

POST   /books/<id>/highlights   {format, cfi, text, color, note?, chapter?, fraction?}
PATCH  /highlights/<id>         {color?, note?, restore?}; restore: true undoes a delete
DELETE /highlights/<id>

They are the same reader_annotation rows the sync APIs serve, so KOReader (cwasync plugin)
and Readest get them, and highlights those apps made can be changed here. Kobo highlights
and the notes KOReader's exporter sends belong to the device and are read-only.
GET /books/<id>/highlights (koreader.py) lists them all.

In a PDF ``cfi`` is a page and the characters on it: see highlights.pdf_place.
"""

from flask import g, jsonify, request
from sqlalchemy.exc import SQLAlchemyError

from . import api_v1, api_error
from .reader import _book_and_format, _can_save
from .. import logger, ub
from ..cw_login import current_user
from ..progress_syncing.highlights import annotation_item, cfi_format, pdf_place
from ..progress_syncing.models import READ_ONLY_SOURCES, ReaderAnnotation
from ..usermanagement import login_required_if_no_ano

log = logger.create()

# foliate-js's names, which Readest uses and the KOReader plugin translates.
COLORS = ("yellow", "green", "blue", "violet", "red")
DEVICE = "Web reader"


def _start():
    """The sync API's store functions, acting for the signed-in user; or an error."""
    if not _can_save():
        return None, api_error("unauthorized", "Sign in to highlight", 401)
    from ..progress_syncing.protocols import reader_sync
    reader_sync._ensure_table()
    g.sync_user = current_user._get_current_object()
    return reader_sync, None


def _body(keys):
    """The named keys of the request's JSON object, or an error."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return None, api_error("invalid_body", "Expected a JSON object", 400)
    if body.get("color") is not None and body["color"] not in COLORS:
        return None, api_error("invalid_color", "color must be one of " + ", ".join(COLORS), 400)
    return {k: body[k] for k in keys if body.get(k) is not None}, None


def _commit(what):
    """None when saved, else an error."""
    try:
        ub.session.commit()
        return None
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Reader: could not %s: %s", what, e)
        return api_error("database_error", "The highlight could not be saved", 500)


def _in_other_format(sync, book_id, fmt, data):
    """(row, status) or (None, message), like reader_sync._create, for a file whose CFIs
    mean nothing to other apps."""
    if fmt == "PDF":
        cfi = data.pop("cfi")
        if not pdf_place(cfi):
            return None, "cfi must be a place in the PDF, such as page:12:340-385"
        values, err = sync._fields(data, partial=True)
        values = values and {**values, "kind": data["kind"]}
    else:
        values, err = sync._fields(data, partial=False)
        cfi = values and values.pop("cfi")
    if err:
        return None, err
    now = sync._now()
    row = (ub.session.query(ReaderAnnotation)
           .filter(ReaderAnnotation.user_id == g.sync_user.id, ReaderAnnotation.book_id == book_id,
                   ReaderAnnotation.source.notin_(READ_ONLY_SOURCES), ReaderAnnotation.kind == values["kind"],
                   ReaderAnnotation.format == fmt, ReaderAnnotation.format_cfi == cfi)
           .order_by(ReaderAnnotation.deleted.isnot(None), ReaderAnnotation.id.desc()).first())
    status = 200
    if row is None:
        row = ReaderAnnotation(user_id=g.sync_user.id, book_id=book_id, cfi="", format=fmt, format_cfi=cfi,
                               created=now)
        ub.session.add(row)
        status = 201
    elif row.deleted is not None:
        row.note = ""
    for key, value in values.items():
        setattr(row, key, value)
    row.updated, row.deleted = now, None
    return row, status


@api_v1.route("/books/<int:book_id>/highlights", methods=["POST"])
@login_required_if_no_ano
def highlight_create(book_id):
    sync, err = _start()
    if err:
        return err
    data, err = _body(("format", "cfi", "text", "color", "note", "chapter", "fraction"))
    if err:
        return err
    fmt = data.pop("format", None)
    found, err = _book_and_format(book_id, fmt if isinstance(fmt, str) else None)
    if err:
        return err
    book, fmt = found
    if not isinstance(data.get("text"), str) or not data["text"].strip():
        return api_error("invalid_highlight", "text must be the highlighted words", 400)
    if "cfi" not in data:
        return api_error("invalid_highlight", "cfi must be the place of the words", 400)
    fraction = data.pop("fraction", None)
    if fraction is not None and (isinstance(fraction, bool) or not isinstance(fraction, (int, float))
                                 or not 0 <= fraction <= 1):
        return api_error("invalid_fraction", "fraction must be a number from 0 to 1", 400)
    data = {"color": COLORS[0], **data, "kind": "highlight", "style": "highlight", "device": DEVICE}
    main = cfi_format({d.format.upper() for d in book.data})
    try:
        if fmt == main:
            row, status = sync._create(book_id, data, sync._Book(book_id))
        else:
            row, status = _in_other_format(sync, book_id, fmt, data)
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Reader: could not save a highlight in book %s: %s", book_id, e)
        return api_error("database_error", "The highlight could not be saved", 500)
    if row is None:
        return api_error("invalid_highlight", status, 400)
    if fraction is not None:
        row.position = round(fraction * 100, 4)  # the book page lists highlights in reading order
    err = _commit("save a highlight")
    return err or (jsonify(annotation_item(row, fmt, main)), status)


def _own(sync, highlight_id, deleted_too=False):
    row = sync._own_annotation(highlight_id)
    if row is None or row.kind != "highlight" or (row.deleted is not None and not deleted_too):
        return None
    return row


@api_v1.route("/highlights/<int:highlight_id>", methods=["PATCH"])
@login_required_if_no_ano
def highlight_update(highlight_id):
    sync, err = _start()
    if err:
        return err
    data, err = _body(("color", "note", "restore"))
    if err:
        return err
    restore = data.pop("restore", False) is True
    row = _own(sync, highlight_id, deleted_too=restore)
    if row is None:
        return api_error("not_found", "Highlight not found", 404)
    values, message = sync._fields(data, partial=True)
    if message:
        return api_error("invalid_highlight", message, 400)
    for key, value in values.items():
        setattr(row, key, value)
    row.updated, row.deleted = sync._now(), None
    err = _commit("change a highlight")
    return err or jsonify({"id": row.id, "color": row.color or None, "note": row.note or None})


@api_v1.route("/highlights/<int:highlight_id>", methods=["DELETE"])
@login_required_if_no_ano
def highlight_delete(highlight_id):
    sync, err = _start()
    if err:
        return err
    row = _own(sync, highlight_id)
    if row is None:
        return api_error("not_found", "Highlight not found", 404)
    row.deleted = row.updated = sync._now()  # kept, so other devices learn of it
    err = _commit("delete a highlight")
    return err or ("", 204)
