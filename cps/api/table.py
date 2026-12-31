# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The classic books table (/table) as JSON: editable rows, cell and bulk edits.

Mirrors web.books_table / list_books / update_table_settings and editbooks.edit_list_book /
edit_selected_books / table_xchange_author_title. Cell and bulk edits run through the same
translation and edit steps as PATCH /api/v1/books/<id> (edit.py), so side effects (folder
renames, metadata dirty marking, kobo resync, CWA change log) are identical. Editors only,
like the classic table's edit controls.
"""

import re
import time
from html import unescape

from flask import jsonify, request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import OperationalError, IntegrityError, InterfaceError, InvalidRequestError
from sqlalchemy.orm.exc import StaleDataError

from . import api_v1, api_error, paging
from . import edit as api_edit
from . import books as api_books
from .serializers import calibre_date, cover_url_for
from .sorting import custom_column_order
from .. import calibre_db, config, db, editbooks, helper, logger, ub
from ..cw_login import current_user
from ..libraries import follows_library
from ..usermanagement import login_required_if_no_ano

try:
    from sqlalchemy.orm.attributes import flag_modified
except ImportError:  # pragma: no cover
    flag_modified = None

log = logger.create()

MAX_BULK_IDS = 500
BASE_COLUMNS = ("title", "sort", "author_sort", "authors", "series", "series_index", "tags", "publishers",
                "languages", "comments", "pubdate", "rating", "timestamp")
# Shown when the user has never saved a choice (the classic table's defaults hide the sort fields).
DEFAULT_HIDDEN = {"sort", "author_sort", "comments", "pubdate", "rating"}
_TAG_RE = re.compile(r"<[^>]+>")


def _can_edit():
    return current_user.role_edit() or current_user.role_admin()


def _forbidden():
    return api_error("forbidden", "You are not allowed to edit books", 403)


def _cc_columns():
    return calibre_db.get_cc_columns(config, filter_config_custom_read=True)


def _column_defs(cc):
    defs = [{"key": key, "custom": False} for key in BASE_COLUMNS]
    for column in cc:
        entry = {"key": "custom_column_{}".format(column.id), "custom": True, "id": column.id,
                 "label": column.name, "datatype": column.datatype, "is_multiple": bool(column.is_multiple)}
        if column.datatype == "enumeration":
            entry["enum_values"] = column.get_display_dict().get("enum_values") or []
        defs.append(entry)
    return defs


def editable_columns(book):
    """The library's custom columns for the edit page, with this book's values as PATCH takes them."""
    cc = calibre_db.get_cc_columns(config, filter_config_custom_read=True)
    return [{**d, "value": _cc_value(book, column)}
            for d, column in zip((d for d in _column_defs(cc) if d["custom"]), cc)]


def _visibility(cc):
    stored = (current_user.view_settings or {}).get("table", {}) if hasattr(current_user, "view_settings") else {}
    result = {}
    for d in _column_defs(cc):
        value = stored.get(d["key"]) if isinstance(stored, dict) else None
        if value is None:
            result[d["key"]] = d["key"] not in DEFAULT_HIDDEN
        else:
            result[d["key"]] = value is True or str(value).lower() == "true"
    return result


def _excerpt(html, length=160):
    text = re.sub(r"\s+", " ", unescape(_TAG_RE.sub(" ", html or ""))).strip()
    return text if len(text) <= length else text[:length].rstrip() + "…"


def _cc_value(book, column):
    values = getattr(book, "custom_column_{}".format(column.id), None) or []
    if not isinstance(values, list):
        values = [values]
    raw = [getattr(v, "value", None) for v in values]
    if column.datatype == "datetime":
        raw = [calibre_date(v) for v in raw]
    if column.is_multiple:
        return [v for v in raw if v is not None]
    return raw[0] if raw else None


def _row(book, cc):
    comments = (book.comments[0].text if book.comments else "") or ""
    ratings = book.ratings or []
    series = (book.series or [None])[0]
    row = {
        "id": book.id,
        "title": book.title,
        "sort": book.sort,
        "author_sort": book.author_sort,
        "authors": [a.name.replace("|", ",") for a in db._ordered_authors(book)],
        "series": series.name if series else "",
        "series_index": book.series_index,
        "tags": [t.name for t in api_books._visible_tags(book.tags)],
        "publishers": book.publishers[0].name if book.publishers else "",
        "languages": [lang.lang_code for lang in book.languages],
        "comments": comments,
        "comments_excerpt": _excerpt(comments),
        "pubdate": calibre_date(book.pubdate),
        "rating": int(ratings[0].rating) if ratings and ratings[0].rating else None,
        # Date added to the library; read-only (#1342)
        "timestamp": calibre_date(book.timestamp),
        "cover_url": cover_url_for(book, "sm"),
    }
    for column in cc:
        row["custom_column_{}".format(column.id)] = _cc_value(book, column)
    return row


def _min_linked(link_table, target, column):
    return (select(func.min(column)).select_from(link_table.join(target))
            .where(link_table.c.book == db.Books.id).correlate(db.Books).scalar_subquery())


def _sort_expression(field):
    if field in ("title", "sort"):
        return db.Books.sort
    simple = {"author_sort": db.Books.author_sort, "series_index": db.Books.series_index,
              "pubdate": db.Books.pubdate, "timestamp": db.Books.timestamp, "id": db.Books.id,
              "last_modified": db.Books.last_modified}
    if field in simple:
        return simple[field]
    linked = {
        "authors": (db.books_authors_link, db.Authors, db.Authors.sort),
        "series": (db.books_series_link, db.Series, db.Series.sort),
        "tags": (db.books_tags_link, db.Tags, db.Tags.name),
        "publishers": (db.books_publishers_link, db.Publishers, db.Publishers.name),
        "languages": (db.books_languages_link, db.Languages, db.Languages.lang_code),
        "rating": (db.books_ratings_link, db.Ratings, db.Ratings.rating),
    }
    if field in linked:
        return _min_linked(*linked[field])
    return None


def _search_filter(term, cc):
    expressions = [db.text_matches(db.Books.title, term),
                   db.Books.authors.any(db.text_matches(db.Authors.name, term)),
                   db.Books.tags.any(db.text_matches(db.Tags.name, term)),
                   db.Books.series.any(db.text_matches(db.Series.name, term)),
                   db.Books.publishers.any(db.text_matches(db.Publishers.name, term))]
    for c in cc:
        if c.datatype not in ("datetime", "rating", "bool", "int", "float"):
            expressions.append(getattr(db.Books, "custom_column_" + str(c.id)).any(
                db.text_matches(db.cc_classes[c.id].value, term)))
    return or_(*expressions)


@api_v1.route("/table")
@login_required_if_no_ano
@follows_library
def table_rows():
    if not _can_edit():
        return _forbidden()
    calibre_db.create_functions(config)
    page, per_page = paging()
    sort = request.args.get("sort", "timestamp")
    order = (request.args.get("order") or "").lower()
    column = re.fullmatch(r"custom_column_(\d{1,9})", sort)
    ascending = custom_column_order(int(column.group(1)), False) if column else None
    expression = _sort_expression(sort)
    if expression is None and ascending is None:
        return api_error("invalid_sort", "Unknown sort field", 400)
    if order not in ("asc", "desc"):
        order = "desc" if sort in ("timestamp", "last_modified", "pubdate") else "asc"
    cc = _cc_columns()
    base = calibre_db.session.query(db.Books).filter(calibre_db.common_filters(allow_show_archived=True))
    total_unfiltered = base.count()
    term = (request.args.get("q") or "").strip()
    query = base.filter(_search_filter(term, cc)) if term else base
    total = query.count() if term else total_unfiltered
    if column:
        ordered = custom_column_order(int(column.group(1)), order == "desc")
    else:
        ordered = [expression.asc() if order == "asc" else expression.desc(), db.Books.id.asc()]
    books = query.order_by(*ordered).offset((page - 1) * per_page).limit(per_page).all()
    return jsonify({
        "items": [_row(b, cc) for b in books],
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_unfiltered": total_unfiltered,
        "pages": max(1, -(-total // per_page)),
        "sort": sort,
        "order": order,
        "columns": _column_defs(cc),
        "visible": _visibility(cc),
    })


class _Invalid(Exception):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field
        self.message = message


def _translate(changes):
    """Table field names -> (PATCH /books payload, direct sort/author_sort values)."""
    if not isinstance(changes, dict) or not changes:
        raise _Invalid("changes", "Expected a non-empty object of field: value")
    payload, direct = {}, {}
    plain = {"title": "title", "authors": "authors", "series": "series", "series_index": "series_index",
             "tags": "tags", "publishers": "publisher", "languages": "languages", "comments": "description",
             "pubdate": "pubdate", "rating": "rating"}
    for field, value in changes.items():
        if field in plain:
            if field == "publishers" and isinstance(value, list):
                value = value[0] if value else ""
            payload[plain[field]] = value
        elif field in ("sort", "author_sort"):
            if not isinstance(value, str):
                raise _Invalid(field, "Expected a string")
            if not value.strip():  # the book would sort before everything, as on the edit page
                raise _Invalid(field, "Expected a non-empty string")
            direct[field] = value.strip()
        elif field.startswith("custom_column_") and field[len("custom_column_"):].isdigit():
            payload.setdefault("custom_columns", {})[field[len("custom_column_"):]] = value
        else:
            raise _Invalid(field, "Unknown or read-only field")
    return payload, direct


def _invalid_response(e):
    field = e.field
    if field == "publisher":
        field = "publishers"
    elif field == "description":
        field = "comments"
    elif field.startswith("custom_columns."):
        field = "custom_column_" + field.split(".", 1)[1]
    return jsonify({"error": {"code": "invalid_field", "field": field,
                              "message": "{}: {}".format(field, e.message)}}), 400


def _edit_one(book, payload, direct):
    """Apply one book's changes and commit. Returns an error (code, message) or None."""
    request_start = time.monotonic()
    to_save = api_edit._form_values(dict(payload), book)  # raises api_edit._Invalid
    try:
        modify_date = False
        if to_save:
            modify_date, error = api_edit._apply_edit(book, to_save)
            if error:
                api_edit._rollback()
                return "update_failed", str(error)
        if "sort" in direct and direct["sort"] != book.sort:
            book.sort = direct["sort"]
            modify_date = True
        if "author_sort" in direct and direct["author_sort"] != book.author_sort:
            book.author_sort = direct["author_sort"]
            modify_date = True
        if not to_save and not modify_date:
            return None
        editbooks.commit_book_edit(book, to_save, modify_date, request_start)
    except (ValueError, OperationalError, IntegrityError, StaleDataError, InterfaceError,
            InvalidRequestError) as e:
        log.error_or_exception("Database or Value error: {}".format(e))
        api_edit._rollback()
        return "database_error", "Database error while saving the book"
    except Exception:
        api_edit._rollback()
        raise
    if modify_date:
        editbooks._queue_duplicate_scan_after_change([book.id])
    return None


def _fresh_row(book_id, cc):
    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
    return _row(book, cc) if book else None


@api_v1.route("/table/<int:book_id>", methods=["PATCH"])
@login_required_if_no_ano
def table_edit_cell(book_id):
    if not _can_edit():
        return _forbidden()
    changes = request.get_json(silent=True)
    if not isinstance(changes, dict):
        return api_error("invalid_request", "Expected a JSON object", 400)
    calibre_db.create_functions(config)
    book = api_edit._visible_book(book_id)
    if not book:
        return api_error("not_found", "Book not found", 404)
    try:
        payload, direct = _translate(changes)
        error = _edit_one(book, payload, direct)
    except (_Invalid, api_edit._Invalid) as e:
        return _invalid_response(e)
    if error:
        return api_error(error[0], error[1], 500)
    return jsonify(_fresh_row(book_id, _cc_columns()))


def _book_ids(value):
    if not isinstance(value, list) or not value or len(value) > MAX_BULK_IDS:
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in value):
        return None
    return list(dict.fromkeys(value))


@api_v1.route("/table/bulk", methods=["POST"])
@login_required_if_no_ano
def table_bulk_edit():
    if not _can_edit():
        return _forbidden()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_request", "Expected a JSON object", 400)
    book_ids = _book_ids(data.get("book_ids"))
    if book_ids is None:
        return api_error("invalid_book_ids",
                         "book_ids must be a non-empty list of at most {} book ids".format(MAX_BULK_IDS), 400)
    changes = data.get("changes")
    # List fields named in "append" are added to each book's values instead of replacing them (#1240).
    append = data.get("append") or []
    if not isinstance(append, list) or not all(isinstance(k, str) for k in append):
        return api_error("invalid_request", "append must be a list of field names", 400)
    append = [k for k in append if isinstance(changes, dict) and isinstance(changes.get(k), list)]
    try:
        payload, direct = _translate(changes)
    except _Invalid as e:
        return _invalid_response(e)
    calibre_db.create_functions(config)
    cc = _cc_columns()
    ok, failed = [], []
    for book_id in book_ids:
        book = api_edit._visible_book(book_id)
        if not book:
            failed.append({"id": book_id, "code": "not_found", "message": "Book not found"})
            continue
        try:
            book_payload, book_direct = payload, direct
            if append:
                current = _row(book, cc)
                merged = dict(changes)
                for key in append:
                    have = current.get(key) or []
                    have = have if isinstance(have, list) else [have] if have else []
                    seen = {str(v).lower() for v in have}
                    merged[key] = list(have) + [v for v in changes[key] if str(v).lower() not in seen]
                book_payload, book_direct = _translate(merged)
            error = _edit_one(book, book_payload, book_direct)
        except (api_edit._Invalid, _Invalid) as e:
            # Validation does not depend on the book, so every book would fail the same way.
            return _invalid_response(e)
        if error:
            failed.append({"id": book_id, "code": error[0], "message": error[1]})
        else:
            ok.append(book_id)
    rows = [r for r in (_fresh_row(i, cc) for i in ok) if r]
    return jsonify({"ok": ok, "failed": failed, "rows": rows})


@api_v1.route("/table/<int:book_id>/swap-title-author", methods=["POST"])
@login_required_if_no_ano
def table_swap_title_author(book_id):
    if not _can_edit():
        return _forbidden()
    calibre_db.create_functions(config)
    book = api_edit._visible_book(book_id)
    if not book:
        return api_error("not_found", "Book not found", 404)
    request_start = time.monotonic()
    old_title = book.title
    author_names = [a.name.replace("|", ",") for a in (calibre_db.order_authors([book]) or book.authors)]
    try:
        title_change = editbooks.handle_title_on_edit(book, " ".join(author_names))
        input_authors, author_change = editbooks.handle_author_on_edit(book, old_title)
        modify_date = bool(title_change or author_change)
        if modify_date:
            error = helper.update_dir_structure(book.id, config.get_book_path(), input_authors[0])
            if error:
                api_edit._rollback()
                return api_error("update_failed", str(error), 500)
        to_save = {"title": book.title, "authors": " & ".join(a.name for a in book.authors)} if modify_date else {}
        editbooks.commit_book_edit(book, to_save, modify_date, request_start)
    except (ValueError, OperationalError, IntegrityError, StaleDataError, InterfaceError,
            InvalidRequestError) as e:
        log.error_or_exception("Database error: {}".format(e))
        api_edit._rollback()
        return api_error("database_error", "Database error while saving the book", 500)
    if modify_date:
        editbooks._queue_duplicate_scan_after_change([book.id])
    return jsonify(_fresh_row(book_id, _cc_columns()))


@api_v1.route("/table/settings", methods=["GET", "PUT"])
@login_required_if_no_ano
def table_settings():
    if not _can_edit():
        return _forbidden()
    cc = _cc_columns()
    if request.method == "GET":
        return jsonify({"columns": _column_defs(cc), "visible": _visibility(cc)})
    if current_user.is_anonymous or not current_user.is_authenticated:
        return api_error("unauthorized", "Sign in to save table settings", 401)
    data = request.get_json(silent=True)
    visible = data.get("visible") if isinstance(data, dict) else None
    if not isinstance(visible, dict) or not all(isinstance(v, bool) for v in visible.values()):
        return api_error("invalid_request", "Expected {\"visible\": {column: true|false}}", 400)
    known = {d["key"] for d in _column_defs(cc)}
    unknown = sorted(set(visible) - known)
    if unknown:
        return api_error("invalid_field", "Unknown column: " + unknown[0], 400)
    settings = dict((current_user.view_settings or {}).get("table", {}) or {})
    # Stored as the classic table does ("true"/"false"), so both UIs share the choice.
    settings.update({k: "true" if v else "false" for k, v in visible.items()})
    view_settings = dict(current_user.view_settings or {})
    view_settings["table"] = settings
    current_user.view_settings = view_settings
    try:
        if flag_modified:
            try:
                flag_modified(current_user, "view_settings")
            except (AttributeError, KeyError):
                pass
        ub.session.commit()
    except (InvalidRequestError, OperationalError):
        ub.session.rollback()
        return api_error("database_error", "The settings could not be saved", 500)
    return jsonify({"columns": _column_defs(cc), "visible": _visibility(cc)})
