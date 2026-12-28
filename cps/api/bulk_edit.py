# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Metadata changes and downloads for a selection of books.

POST /books/bulk/summary  what the selected books hold now (tags, series, ... with counts),
                          so the bulk editor can offer "remove tag X (12 books)".
POST /books/bulk/edit     add or remove tags and set authors, series (optionally numbered in
                          selection order), publisher, languages, rating and published date on
                          every selected book. Classic /ajax/editselectedbooks can only replace
                          tags; this keeps each book's other tags. Each book is saved through the
                          same path as PATCH /books/<id> (table._edit_one), one result per book.
GET  /books/bulk/download one zip of the selected books' files (one format per book).
"""

import os
import re
import tempfile
import zipfile

from flask import jsonify, request, send_file

from . import api_v1, api_error
from . import books as api_books
from . import edit as api_edit
from .bulk import MAX_BULK_IDS, _book_ids, _is_user
from .table import _edit_one
from .. import calibre_db, config, db, helper, isoLanguages, logger, ub
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano
from flask_babel import get_locale

log = logger.create()

# Fields set to one value on every book. Values use PATCH /books/<id> shapes.
SET_FIELDS = ("authors", "series", "publisher", "languages", "rating", "pubdate")

# Format picked for a zip when the caller names none (or a book lacks it).
FORMAT_PREFERENCE = ("EPUB", "KEPUB", "AZW3", "MOBI", "PDF", "CBZ", "CBR", "FB2", "TXT")


def _can_edit():
    return current_user.role_edit() or current_user.role_admin()


def _count(rows):
    out = {}
    for name in rows:
        out[name] = out.get(name, 0) + 1
    return [{"name": k, "count": v} for k, v in sorted(out.items(), key=lambda kv: (-kv[1], kv[0].lower()))]


@api_v1.route("/books/bulk/summary", methods=["POST"])
@login_required_if_no_ano
def bulk_summary():
    if not _is_user():
        return api_error("unauthorized", "Authentication required", 401)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_request", "Expected a JSON object", 400)
    book_ids = _book_ids(data.get("book_ids"))
    if book_ids is None:
        return api_error("invalid_book_ids",
                         "book_ids must be a non-empty list of at most {} book ids".format(MAX_BULK_IDS), 400)
    tags, series, publishers, authors, languages, formats = [], [], [], [], [], []
    found = []
    for book_id in book_ids:
        book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
        if not book:
            continue
        found.append(book_id)
        tags += [t.name for t in api_books._visible_tags(book.tags)]
        series += [s.name for s in book.series[:1]]
        publishers += [p.name for p in book.publishers[:1]]
        authors += [a.name.replace("|", ",") for a in book.authors]
        languages += [lang.lang_code for lang in book.languages]
        formats += [d.format for d in book.data]
    names = {}
    for code in set(languages):
        names[code] = isoLanguages.get_language_name(get_locale(), code) or code
    return jsonify({
        "book_ids": found,
        "count": len(found),
        "tags": _count(tags),
        "series": _count(series),
        "publishers": _count(publishers),
        "authors": _count(authors),
        "languages": [dict(row, code=row["name"], name=names[row["name"]]) for row in _count(languages)],
        "formats": _count(formats),
    })


def _names(value, field, commas=False):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise api_edit._Invalid(field, "Expected a list of strings")
    out = []
    for v in value:
        v = v.strip()
        if "," in v and not commas:
            raise api_edit._Invalid(field, "Tags may not contain commas")
        if v and v.lower() not in {o.lower() for o in out}:
            out.append(v)
    return out


# The last number in a title: "One Piece, Vol. 12" -> 12, "Saga #3.5" -> 3.5 (#299).
_TITLE_NUMBER = re.compile(r"(\d+(?:\.\d+)?)(?!.*\d)")


def title_number(title):
    match = _TITLE_NUMBER.search(title or "")
    return float(match.group(1)) if match else None


def _numbering(value):
    """None (keep numbers), "title" (number taken from each title) or the first number of a
    run in selection order."""
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("mode") not in ("keep", "sequential", "title"):
        raise api_edit._Invalid("series_numbering", "Expected {mode: keep|sequential|title, start, step}")
    if value["mode"] == "keep":
        return None
    if value["mode"] == "title":
        return "title"
    start = api_edit._number(value.get("start", 1))
    step = api_edit._number(value.get("step", 1))
    if start is None or start < 0 or step is None or step <= 0:
        raise api_edit._Invalid("series_numbering", "start must be 0 or more and step more than 0")
    return start, step


def _invalid(e):
    return jsonify({"error": {"code": "invalid_field", "field": e.field,
                              "message": "{}: {}".format(e.field, e.message)}}), 400


@api_v1.route("/books/bulk/edit", methods=["POST"])
@login_required_if_no_ano
def bulk_edit():
    if not _is_user():
        return api_error("unauthorized", "Authentication required", 401)
    if not _can_edit():
        return api_error("forbidden", "You are missing permissions to edit books", 403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_request", "Expected a JSON object", 400)
    book_ids = _book_ids(data.get("book_ids"))
    if book_ids is None:
        return api_error("invalid_book_ids",
                         "book_ids must be a non-empty list of at most {} book ids".format(MAX_BULK_IDS), 400)
    fields = data.get("set") or {}
    if not isinstance(fields, dict):
        return api_error("invalid_request", "set must be an object", 400)
    unknown = sorted(set(fields) - set(SET_FIELDS))
    if unknown:
        return _invalid(api_edit._Invalid(unknown[0], "Unknown or read-only field"))
    try:
        add_tags = _names(data.get("add_tags"), "add_tags")
        remove_tags = _names(data.get("remove_tags"), "remove_tags", commas=True)
        numbering = _numbering(data.get("series_numbering"))
    except api_edit._Invalid as e:
        return _invalid(e)
    if not fields and not add_tags and not remove_tags and numbering is None:
        return api_error("nothing_to_change", "Choose at least one change", 400)
    if numbering is not None and fields.get("series") in (None, "") and "series" in fields:
        return _invalid(api_edit._Invalid("series_numbering", "Numbering needs a series"))

    calibre_db.create_functions(config)
    removing = {t.lower() for t in remove_tags}
    ok, failed = [], []
    position = 0
    for book_id in book_ids:
        book = api_edit._visible_book(book_id)
        if not book:
            failed.append({"id": book_id, "code": "not_found", "message": "Book not found"})
            continue
        payload = dict(fields)
        if add_tags or remove_tags:
            current = [t.name for t in api_books._visible_tags(book.tags)]
            kept = [t for t in current if t.lower() not in removing]
            have = {t.lower() for t in kept}
            tags = kept + [t for t in add_tags if t.lower() not in have]
            if tags != current:
                payload["tags"] = tags
        if numbering is not None:
            # Numbered in the order the books were sent (the order they were picked in);
            # books that end up without a series are left unnumbered.
            if payload.get("series") or ("series" not in payload and book.series):
                if numbering == "title":
                    number = title_number(book.title)
                    if number is not None:  # no number in the title: keep the book's own
                        payload["series_index"] = number
                else:
                    payload["series_index"] = numbering[0] + numbering[1] * position
                    position += 1
        if not payload:
            ok.append(book_id)
            continue
        try:
            error = _edit_one(book, payload, {})
        except api_edit._Invalid as e:
            if ok or failed:
                # Validation depends only on the request, so the first book already failed it.
                failed.append({"id": book_id, "code": "invalid_field", "message": e.message})
                continue
            return _invalid(e)
        if error:
            failed.append({"id": book_id, "code": error[0], "message": error[1]})
        else:
            ok.append(book_id)
    return jsonify({"ok": ok, "failed": failed})


def _pick(book, wanted):
    by_format = {d.format.upper(): d for d in book.data}
    if wanted and wanted in by_format:
        return by_format[wanted]
    for fmt in FORMAT_PREFERENCE:
        if fmt in by_format:
            return by_format[fmt]
    return book.data[0] if book.data else None


@api_v1.route("/books/bulk/download")
@login_required_if_no_ano
def bulk_download():
    """A zip with one file per selected book: ?ids=1,2,3&format=epub. Files go out as stored
    (no metadata embedding, unlike single downloads with embedding switched on)."""
    if not _is_user():
        return api_error("unauthorized", "Authentication required", 401)
    if not current_user.role_download():
        return api_error("forbidden", "You are not allowed to download books", 403)
    if config.config_use_google_drive:
        return api_error("not_supported", "Downloading a selection as a zip is not available with Google Drive", 400)
    try:
        ids = [int(v) for v in (request.args.get("ids") or "").split(",") if v.strip()]
    except ValueError:
        ids = []
    book_ids = _book_ids(ids) if ids else None
    if book_ids is None:
        return api_error("invalid_book_ids",
                         "ids must be a comma-separated list of at most {} book ids".format(MAX_BULK_IDS), 400)
    wanted = (request.args.get("format") or "").strip().upper()
    root = config.get_book_path()
    spool = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
    used, added = set(), []
    with zipfile.ZipFile(spool, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
        for book_id in book_ids:
            book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
            data = _pick(book, wanted) if book else None
            if not data:
                continue
            path = os.path.join(root, book.path, "{}.{}".format(data.name, data.format.lower()))
            if not os.path.isfile(path):
                log.warning("Zip download: %s is missing on disk", path)
                continue
            author = db._ordered_authors(book)[0].name.replace("|", ",") if book.authors else ""
            stem = helper.get_valid_filename("{} - {}".format(author, book.title) if author else book.title, False,
                                             chars=96)
            name, n = "{}.{}".format(stem, data.format.lower()), 2
            while name.lower() in used:
                name, n = "{} ({}).{}".format(stem, n, data.format.lower()), n + 1
            used.add(name.lower())
            zf.write(path, name)
            added.append(book_id)
    if not added:
        spool.close()
        return api_error("not_found", "None of these books has a file to download", 404)
    for book_id in added:
        ub.update_download(book_id, int(current_user.id))
    spool.seek(0)
    return send_file(spool, mimetype="application/zip", as_attachment=True,
                     download_name="books-{}.zip".format(len(added)))
