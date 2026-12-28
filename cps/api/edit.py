# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Route shapes follow Calibre-Web NextGen's /api/v1 editing endpoints
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""Book editing, cover, deletion and upload.

Each route runs the same editbooks helpers as the classic edit page, delete buttons and
upload form, with the same roles, so the side effects (folder renames, metadata dirty
marking, kobo resync, the CWA metadata change log, duplicate index refresh, queueing to
the ingest folder) are identical. JSON input is validated up front because those helpers
were written for browser-constrained form values.
"""

import math
import time
from datetime import datetime
from urllib.parse import urlsplit

from flask import Response, request, jsonify
from flask_babel import get_locale
from markupsafe import Markup
from sqlalchemy.exc import OperationalError, IntegrityError, InterfaceError, InvalidRequestError
from sqlalchemy.orm.exc import StaleDataError

from . import api_v1, api_error
from . import books as api_books
from .. import calibre_db, config, db, drawn_cover, helper, isoLanguages, libraries, logger, editbooks
from ..cw_login import current_user
from ..services import uploads
from ..usermanagement import login_required_if_no_ano

log = logger.create()

_EDITABLE_FIELDS = {"title", "authors", "series", "series_index", "tags", "publisher", "languages",
                    "rating", "pubdate", "description", "identifiers", "custom_columns"}


class _Invalid(Exception):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field
        self.message = message


def _forbidden(message):
    return api_error("forbidden", message, 403)


def _book_not_found():
    return api_error("not_found", "Book not found", 404)


def _visible_book(book_id):
    """The book as the classic edit page loads it: None when the user's filters hide it."""
    return calibre_db.get_filtered_book(book_id, allow_show_archived=True)


def _optional_text(payload, field):
    value = payload[field]
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _Invalid(field, "Expected a string")
    return value


def _string_list(payload, field, allow_empty=True):
    value = payload[field]
    if value is None:
        value = []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _Invalid(field, "Expected a list of strings")
    value = [v.strip() for v in value if v.strip()]
    if not value and not allow_empty:
        raise _Invalid(field, "At least one value is required")
    return value


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _date_string(field, value):
    if value is None or value == "":
        return ""
    if not isinstance(value, str):
        raise _Invalid(field, "Expected a date as YYYY-MM-DD")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise _Invalid(field, "Expected a date as YYYY-MM-DD")
    return value


def _custom_column_form_value(column, value, field):
    """The classic edit form's string for a JSON custom column value ('' clears)."""
    if value is None:
        return ""
    if column.is_multiple:
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise _Invalid(field, "Expected a list of strings")
        if any("," in v for v in value):
            raise _Invalid(field, "Values may not contain commas")
        return ",".join(v.strip() for v in value if v.strip())
    datatype = column.datatype
    if datatype == "bool":
        if not isinstance(value, bool):
            raise _Invalid(field, "Expected true, false or null")
        return "True" if value else "False"
    if datatype in ("int", "float", "rating"):
        number = _number(value)
        if number is None:
            raise _Invalid(field, "Expected a number")
        if datatype == "int":
            if number != int(number):
                raise _Invalid(field, "Expected a whole number")
            return str(int(number))
        if datatype == "rating":
            # Stored 0-10 like the book rating; the form sends stars.
            if not 0 <= number <= 10 or number != int(number):
                raise _Invalid(field, "Expected a whole number between 0 and 10")
            return str(number / 2) if number else ""
        return str(number)
    if datatype == "datetime":
        return _date_string(field, value)
    if not isinstance(value, str):
        raise _Invalid(field, "Expected a string")
    if datatype == "enumeration" and value.strip():
        allowed = column.get_display_dict().get("enum_values") or []
        if value.strip() not in allowed:
            raise _Invalid(field, "Expected one of: " + ", ".join(allowed))
    return value


def _form_values(payload, book):
    """Translate a PATCH body into the classic edit form's keys and value formats."""
    unknown = sorted(set(payload) - _EDITABLE_FIELDS)
    if unknown:
        raise _Invalid(unknown[0], "Unknown or read-only field")
    to_save = {}
    if "title" in payload:
        title = payload["title"]
        if not isinstance(title, str) or not title.strip():
            raise _Invalid("title", "Expected a non-empty string")
        to_save["title"] = title
    if "authors" in payload:
        authors = _string_list(payload, "authors", allow_empty=False)
        if any("&" in a for a in authors):
            raise _Invalid("authors", "Author names may not contain '&'")
        to_save["authors"] = " & ".join(authors)
    if "series" in payload:
        to_save["series"] = _optional_text(payload, "series")
    if "series_index" in payload:
        # Emptied, as when a book is taken out of its series: calibre's default.
        number = 1.0 if payload["series_index"] is None else _number(payload["series_index"])
        if number is None or number < 0:
            raise _Invalid("series_index", "Expected a non-negative number")
        to_save["series_index"] = str(number)
    if "tags" in payload:
        tags = _string_list(payload, "tags")
        current = [t.name for t in book.tags]
        # Online sources gave some books tags with a comma; those may stay.
        if any("," in t and t not in current for t in tags):
            raise _Invalid("tags", "Tags may not contain commas")
        # Tags this user may not see are kept, or saving the ones they do see would drop them.
        shown = {t.id for t in api_books._visible_tags(book.tags)}
        given = {t.casefold() for t in tags}
        tags += [t.name for t in book.tags if t.id not in shown and t.name.casefold() not in given]
        to_save["tags"] = tags
    if "publisher" in payload:
        to_save["publisher"] = _optional_text(payload, "publisher")
    if "languages" in payload:
        codes = [c.lower() for c in _string_list(payload, "languages")]
        codes = [isoLanguages.get_lang3(c) or c if len(c) == 2 else c for c in codes]
        unknown_codes = []
        isoLanguages.get_valid_language_codes_from_code(get_locale(), list(codes), unknown_codes)
        if unknown_codes:
            raise _Invalid("languages", "Unknown language code: " + ", ".join(unknown_codes))
        to_save["languages"] = ",".join(codes)
    if "rating" in payload:
        rating = payload["rating"]
        if rating is None:
            to_save["rating"] = ""
        else:
            number = _number(rating) if not isinstance(rating, str) else None
            if number is None or number != int(number) or not 0 <= number <= 10:
                raise _Invalid("rating", "Expected a whole number between 0 and 10, or null")
            # The form sends stars; edit_book_ratings stores them doubled.
            to_save["rating"] = str(number / 2) if number else ""
    if "pubdate" in payload:
        to_save["pubdate"] = _date_string("pubdate", payload["pubdate"])
    if "description" in payload:
        to_save["comments"] = _optional_text(payload, "description")
    if "identifiers" in payload:
        identifiers = payload["identifiers"]
        if identifiers is None:
            identifiers = {}
        if not isinstance(identifiers, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in identifiers.items()):
            raise _Invalid("identifiers", "Expected an object of type: value strings")
        for row, (id_type, id_val) in enumerate(identifiers.items()):
            to_save["identifier-type-{}".format(row)] = id_type
            to_save["identifier-val-{}".format(row)] = id_val
        to_save["identifiers"] = True
    if "custom_columns" in payload:
        values = payload["custom_columns"]
        if not isinstance(values, dict):
            raise _Invalid("custom_columns", "Expected an object of column id: value")
        columns = {c.id: c for c in calibre_db.session.query(db.CustomColumns)
                   .filter(db.CustomColumns.datatype.notin_(db.cc_exceptions)).all()}
        for key, value in values.items():
            field = "custom_columns.{}".format(key)
            try:
                column = columns[int(key)]
            except (KeyError, ValueError):
                raise _Invalid(field, "Unknown or read-only custom column")
            to_save["custom_column_{}".format(column.id)] = _custom_column_form_value(column, value, field)
    return to_save


def _apply_edit(book, to_save):
    """The field steps of editbooks.do_edit_book, limited to the fields sent.

    Returns (modify_date, error message or None).
    """
    modify_date = False
    title_change = author_change = False
    input_authors = [author.name for author in db._ordered_authors(book)]
    if "title" in to_save:
        title_change = editbooks.handle_title_on_edit(book, to_save["title"])
    if "authors" in to_save:
        new_input_authors, author_change = editbooks.handle_author_on_edit(book, to_save["authors"])
        if author_change:
            input_authors = new_input_authors
    if "rating" in to_save:
        modify_date |= editbooks.edit_book_ratings(to_save, book)
    if "series_index" in to_save:
        modify_date |= editbooks.edit_book_series_index(to_save["series_index"], book)
    if "comments" in to_save:
        modify_date |= bool(editbooks.edit_book_comments(Markup(to_save["comments"]).unescape(), book))
    if to_save.pop("identifiers", False):
        modification, __ = editbooks.modify_identifiers(editbooks.identifier_list(to_save, book),
                                                        book.identifiers, calibre_db.session)
        modify_date |= modification
    modify_date |= editbooks.edit_book_tags(to_save.get("tags"), book)
    modify_date |= editbooks.edit_book_series(to_save.get("series"), book)
    modify_date |= editbooks.edit_book_publisher(to_save.get("publisher"), book)
    modify_date |= editbooks.edit_book_languages(to_save.get("languages"), book, from_codes=True)
    modify_date |= editbooks.edit_all_cc_data(book.id, book, to_save)
    if "pubdate" in to_save:
        new_pubdate = (datetime.strptime(to_save["pubdate"], "%Y-%m-%d") if to_save["pubdate"]
                       else db.Books.DEFAULT_PUBDATE)
        # The classic form always resubmits the date; only count a real change here.
        if book.pubdate is None or book.pubdate.replace(tzinfo=None) != new_pubdate.replace(tzinfo=None):
            modify_date = True
        book.pubdate = new_pubdate
    # Last: a field above that can't be saved is rolled back, but moved files would stay moved.
    if title_change or author_change:
        error = helper.update_dir_structure(book.id, config.get_book_path(), input_authors[0])
        if error:
            return False, error
        modify_date = True
    return modify_date, None


def _rollback():
    try:
        calibre_db.session.rollback()
    except Exception:  # noqa: BLE001 - the session may already be gone
        pass


@api_v1.route("/books/<int:book_id>", methods=["PATCH"])
@login_required_if_no_ano
def edit_book(book_id):
    if not (current_user.role_edit() or current_user.role_admin()):
        return _forbidden("You are not allowed to edit books")
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return api_error("invalid_request", "Expected a JSON object", 400)
    request_start = time.monotonic()
    calibre_db.create_functions(config)
    book = _visible_book(book_id)
    if not book:
        return _book_not_found()
    # Title sort and author sort are set as given, after any title/author change (#1168).
    payload = dict(payload)
    sorts = {}
    for field, column in (("title_sort", "sort"), ("author_sort", "author_sort")):
        if field in payload:
            value = payload.pop(field)
            if not isinstance(value, str) or not value.strip():
                return jsonify({"error": {"code": "invalid_field", "field": field,
                                          "message": "{}: Expected a non-empty string".format(field)}}), 400
            sorts[column] = value.strip()
    try:
        to_save = _form_values(payload, book)
    except _Invalid as e:
        return jsonify({"error": {"code": "invalid_field", "field": e.field,
                                  "message": "{}: {}".format(e.field, e.message)}}), 400
    if not to_save and not sorts:
        return api_books.get_book(book_id)
    try:
        modify_date, error = _apply_edit(book, to_save) if to_save else (False, None)
        if error:
            _rollback()
            return api_error("update_failed", str(error), 500)
        for column, value in sorts.items():
            if getattr(book, column) != value:
                setattr(book, column, value)
                modify_date = True
        if not to_save and not modify_date:
            return api_books.get_book(book_id)
        editbooks.commit_book_edit(book, to_save, modify_date, request_start)
    except (ValueError, OperationalError, IntegrityError, StaleDataError, InterfaceError,
            InvalidRequestError) as e:
        log.error_or_exception("Database or Value error: {}".format(e))
        _rollback()
        return api_error("database_error", "Database error while saving the book", 500)
    except Exception:
        _rollback()
        raise
    if modify_date:
        editbooks._queue_duplicate_scan_after_change([book.id])
    return api_books.get_book(book_id)


def _is_http_url(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc)


@api_v1.route("/books/<int:book_id>/cover", methods=["POST"])
@login_required_if_no_ano
def set_cover(book_id):
    # The classic edit page needs edit rights, and its cover upload and cover URL
    # both check role_edit itself.
    if not current_user.role_edit():
        return _forbidden("You are not allowed to change covers")
    request_start = time.monotonic()
    book = _visible_book(book_id)
    if not book:
        return _book_not_found()
    to_save = {}
    modify_date = refresh_thumbnail = False
    cover_file = request.files.get("cover")
    if cover_file is not None:
        if not cover_file.filename:
            return api_error("invalid_field", "cover: No file was uploaded", 400)
        ok, message = helper.save_cover_with_thumbnail_update(cover_file, book.path, book.id)
        if not ok:
            return api_error("invalid_cover", str(message), 400)
        book.has_cover = 1
        modify_date = True
    else:
        payload = request.get_json(silent=True)
        url = payload.get("url") if isinstance(payload, dict) else None
        if not isinstance(url, str) or not url.strip():
            return api_error("invalid_request", "Send a multipart file \"cover\" or JSON {\"url\": ...}", 400)
        url = url.strip()
        to_save["cover_url"] = url
        if url.endswith('/static/generic_cover.svg'):
            # Removing a cover is a change: the metadata change log (and so the
            # enforcer) only follows saves that set modify_date.
            modify_date = bool(book.has_cover)
            book.has_cover = 0
        elif not _is_http_url(url):
            return api_error("invalid_field", "url: Expected an http or https URL", 400)
        else:
            ok, message = helper.save_cover_from_url(url, book.path)
            if not ok:
                return api_error("invalid_cover", str(message), 400)
            book.has_cover = 1
            modify_date = refresh_thumbnail = True
    try:
        editbooks.commit_book_edit(book, to_save, modify_date, request_start, refresh_thumbnail)
    except (OperationalError, IntegrityError, StaleDataError, InterfaceError, InvalidRequestError) as e:
        log.error_or_exception("Database error: {}".format(e))
        _rollback()
        return api_error("database_error", "Database error while saving the cover", 500)
    if modify_date:
        editbooks._queue_duplicate_scan_after_change([book.id])
    return api_books.get_book(book_id)


@api_v1.route("/books/<int:book_id>/cover/drawn")
@login_required_if_no_ano
def drawn_cover_image(book_id):
    """The cloth cover as a JPEG, for the edit page's "Generate cover". Takes the title and
    author from the form, saved or not, and a colour (its place in the palette). Saves nothing:
    the page uploads it like any image."""
    if not current_user.role_edit():
        return _forbidden("You are not allowed to change covers")
    book = _visible_book(book_id)
    if not book:
        return _book_not_found()
    color = request.args.get("color")
    if color is not None:
        if color not in [str(i) for i in range(len(drawn_cover.PALETTE))]:
            return api_error("invalid_field", "color: Expected a place in the palette", 400)
        color = int(color)
    title, author = drawn_cover.book_text(book)
    image = drawn_cover.draw(book.id, request.args.get("title", title)[:1000],
                             request.args.get("author", author)[:1000], color=color)
    if image is None:
        return api_error("no_font", "This title can't be drawn: it is empty, or no font on the server has its "
                                    "characters", 422)
    return Response(image, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


def _delete(book_id, book_format):
    if not current_user.role_delete_books():
        return _forbidden("You are missing permissions to delete books")
    book = _visible_book(book_id)
    if not book:
        return _book_not_found()
    if book_format and book_format not in [d.format.upper() for d in book.data]:
        return api_error("not_found", "The book has no {} format".format(book_format), 404)
    problem = None if book_format else libraries.delete_problem(book_id, current_user)
    if problem:
        return api_error("in_other_libraries", problem, 409)
    status, message = editbooks.delete_book_or_format(book, book_id, book_format)
    if status != "ok":
        return api_error("delete_failed", str(message), 500)
    if message:
        log.warning("Deleting book %s: %s", book_id, message)
    return "", 204


@api_v1.route("/books/<int:book_id>", methods=["DELETE"])
@login_required_if_no_ano
def delete_book(book_id):
    return _delete(book_id, "")


@api_v1.route("/books/<int:book_id>/formats/<string:fmt>", methods=["DELETE"])
@login_required_if_no_ano
def delete_book_format(book_id, fmt):
    return _delete(book_id, fmt.upper())


@api_v1.route("/upload", methods=["POST"])
@login_required_if_no_ano
def upload_books():
    """Queue new books for the ingest service, as the classic upload form does. The optional form
    field "libraries" lists the ids the books go into, separated by commas (GET /libraries); without
    it they go into the uploader's own library."""
    if not current_user.role_upload():
        return _forbidden("You are not allowed to upload books")
    # The classic UI hides its upload controls when the admin turns uploads off.
    if not config.config_uploading:
        return api_error("uploads_disabled", "Uploading is disabled on this server", 403)
    files = [f for f in request.files.getlist("file") if f and f.filename]
    if not files:
        return api_error("invalid_request", "Send one or more multipart files named \"file\"", 400)
    library_ids = None
    if request.form.get("libraries") is not None:
        try:
            library_ids = libraries.checked_targets(
                current_user, [int(i) for i in request.form["libraries"].split(",") if i.strip()])
        except ValueError as exc:  # libraries.NotATarget is one too
            return api_error("invalid_library", str(exc), 400)
    for uploaded in files:
        error = editbooks.uploaded_file_error(uploaded)
        if error:
            return jsonify({"error": {"code": "invalid_file", "field": "file", "filename": uploaded.filename,
                                      "message": str(error)}}), 400
    try:
        editbooks._ensure_ingest_dir_writable(allow_create=True, check_write=False)
    except PermissionError as e:
        log.error_or_exception("Ingest directory not writable: %s", e)
        return api_error("ingest_unavailable",
                         "Ingest folder is not writable. Check your /cwa-book-ingest volume permissions.", 503)
    queued, ids = [], []
    for uploaded in files:
        try:
            ids.append(editbooks.queue_new_book_upload(uploaded, library_ids))
        except Exception as e:  # noqa: BLE001 - report which file failed and what was queued
            log.error_or_exception("Failed to queue upload for ingest: {}".format(e))
            return jsonify({"error": {"code": "queue_failed", "filename": uploaded.filename,
                                      "message": "Failed to queue upload for processing"},
                            "queued": queued, "ids": ids}), 500
        queued.append(uploaded.filename)
    import book_review
    try:
        held = book_review.hold_enabled()
    except book_review.HoldError:
        held = False
    return jsonify({"status": "queued_for_ingest", "queued": queued, "ids": ids, "held_for_review": held}), 202


@api_v1.route("/uploads")
@login_required_if_no_ano
def recent_uploads():
    """What became of the books this account uploaded in the last day, newest first. "ids" from
    POST /upload are the ids here."""
    if not current_user.role_upload():
        return _forbidden("You are not allowed to upload books")
    return jsonify({"items": uploads.recent(current_user)})
