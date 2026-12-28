# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Endpoint shapes follow Calibre-Web NextGen's /api/v1/search
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""Search and typeahead suggestions.

Search runs calibre_db.get_search_results, which shows archived books too; suggestions mirror
web.get_*_json.
"""

import json
import re

from flask import jsonify, request
from flask_babel import get_locale
from sqlalchemy import case
from sqlalchemy.sql.expression import and_, func, or_

from . import api_v1, api_error, paging
from .list_filter import list_filter
from .serializers import author_name, cover_url_for, serialize_pagination
from .page_counts import serialize_rows_with_pages
from .sorting import SORT_ORDERS, sort_key
from .. import calibre_db, config, constants, db, isoLanguages
from ..cw_login import current_user
from ..helper import tags_filters
from ..libraries import follows_library
from ..pagination import Pagination
from ..string_helper import strip_whitespaces
from ..usermanagement import login_required_if_no_ano

SUGGEST_KINDS = {
    "authors": (db.Authors, ('|', ',')),
    "publishers": (db.Publishers, ('|', ',')),
    "series": (db.Series, ('', '')),
}

_SERIES_JOIN = (db.books_series_link, db.Books.id == db.books_series_link.c.book, db.Series)


def _paged_response(rows, total, page, per_page, sort):
    result = serialize_pagination(Pagination(page, per_page, total), serialize_rows_with_pages(rows))
    result["sort"] = sort
    return jsonify(result)


@api_v1.route("/search")
@login_required_if_no_ano
@follows_library
def search_books():
    page, per_page = paging()
    sort = sort_key("search")
    term = strip_whitespaces(request.args.get("q") or "")
    if not term:
        return _paged_response([], 0, page, per_page, sort)
    entries, total, __ = calibre_db.get_search_results(term, config, (page - 1) * per_page,
                                                       [SORT_ORDERS[sort]], per_page, *_SERIES_JOIN, db_filter=list_filter())
    return _paged_response(entries, total, page, per_page, sort)


def _language_suggestions(query):
    # Same matching as web.get_languages_json: prefix matches first, topped up with
    # substring matches to five. Like the classic endpoint it lists every known
    # language, not only those in the library.
    names = isoLanguages.get_language_names(get_locale()) or {}
    matches = [(code, name) for code, name in names.items() if name.lower().startswith(query)]
    if len(matches) < 5:
        matches.extend(item for item in names.items() if query in item[1].lower() and item not in matches)
    return [{"id": code, "name": name} for code, name in matches[:5]]


@api_v1.route("/search/suggest")
@login_required_if_no_ano
def search_suggest():
    """Typeahead for the classic edit and search forms' inputs; ?kind=authors|tags|series|publishers|languages."""
    kind = (request.args.get("kind") or "").lower()
    query = request.args.get("q") or ""
    if kind == "languages":
        return jsonify({"kind": kind, "items": _language_suggestions(query.lower())})
    if kind == "tags":
        items = calibre_db.get_typeahead(db.Tags, query, tag_filter=tags_filters())
    elif kind in SUGGEST_KINDS:
        database, replace = SUGGEST_KINDS[kind]
        items = calibre_db.get_typeahead(database, query, replace)
    else:
        return api_error("invalid_parameter", "kind must be one of authors, tags, series, publishers, languages", 400)
    return jsonify({"kind": kind, "items": json.loads(items)})


# Quick search: the live results under the top search bar. One request answers every
# library type, each capped to a few rows, so typing stays fast on large libraries.
QUICK_KINDS = ("books", "authors", "series", "tags", "publishers")
QUICK_MAX_LIMIT = 20

# kind: (table, link to books, link column, sidebar bit, name separator to show as a comma)
_QUICK_ENTITIES = {
    "authors": (db.Authors, db.books_authors_link, db.books_authors_link.c.author, constants.SIDEBAR_AUTHOR, "|"),
    "series": (db.Series, db.books_series_link, db.books_series_link.c.series, constants.SIDEBAR_SERIES, None),
    "tags": (db.Tags, db.books_tags_link, db.books_tags_link.c.tag, constants.SIDEBAR_CATEGORY, None),
    "publishers": (db.Publishers, db.books_publishers_link, db.books_publishers_link.c.publisher,
                   constants.SIDEBAR_PUBLISHER, None),
}


def _words(term):
    return [w for w in re.split("[, ]+", term) if w] or [term]


def _prefix_first(column, term):
    # Names that start with the term, then names with a word starting with it, then the rest.
    return case((db.text_matches(column, term, start=""), 0),
                (db.text_matches(column, term, start="% "), 1), else_=2)


def _quick_books(term, limit):
    # Every word has to be in one of the authors' names, as in the full search: "doyle arthur".
    match = or_(db.text_matches(db.Books.title, term),
                and_(*[db.Books.authors.any(db.text_matches(db.Authors.name, w)) for w in _words(term)]))
    query = calibre_db.session.query(db.Books).filter(calibre_db.common_filters()).filter(match)
    total = query.count()
    rows = query.order_by(_prefix_first(db.Books.title, term), db.Books.sort).limit(limit).all()
    items = [{
        "id": book.id,
        "title": book.title,
        "authors": [author_name(a) for a in db._ordered_authors(book)],
        "series": book.series[0].name if book.series else None,
        "series_index": book.series_index,
        "cover_url": cover_url_for(book, "sm"),
    } for book in rows]
    return {"items": items, "total": total}


def _quick_entities(kind, term, limit):
    table, link, link_col, __, separator = _QUICK_ENTITIES[kind]
    count = func.count(db.Books.id.distinct()).label("count")
    match = db.text_matches(table.name, term)
    if kind == "authors":  # stored "Tolkien| J.R.R.", and typed either way round
        match = and_(*[db.text_matches(table.name, w) for w in _words(term)])
    query = (calibre_db.session.query(table, count)
             .join(link, table.id == link_col)
             .join(db.Books, db.Books.id == link.c.book)
             .filter(calibre_db.common_filters())
             .filter(match)
             .group_by(table.id))
    if kind == "tags":
        query = query.filter(tags_filters())
    total = query.count()
    rows = query.order_by(_prefix_first(table.name, term), func.lower(table.name)).limit(limit).all()
    items = [{"id": row.id, "name": row.name.replace(separator, ",") if separator else row.name, "count": n}
             for row, n in rows]
    return {"items": items, "total": total}


@api_v1.route("/search/quick")
@login_required_if_no_ano
@follows_library
def quick_search():
    """Live results for the search bar: ?q=term&limit=5&kinds=books,authors,series,tags,publishers.

    Each kind gives its first matches (names starting with the term first) and its total.
    Books match on title or author, like the classic quick search's main fields; the
    other kinds match on name and count only books the user may see. Lists hidden from
    the user's sidebar are left out, as /browse does.
    """
    term = strip_whitespaces(request.args.get("q") or "").lower()
    try:
        limit = int(request.args.get("limit") or 5)
    except ValueError:
        return api_error("invalid_parameter", "limit must be a whole number", 400)
    limit = max(1, min(limit, QUICK_MAX_LIMIT))
    asked = [k for k in (request.args.get("kinds") or ",".join(QUICK_KINDS)).split(",") if k]
    unknown = [k for k in asked if k not in QUICK_KINDS]
    if unknown:
        return api_error("invalid_parameter", "kinds must be among " + ", ".join(QUICK_KINDS), 400)
    result = {"q": term}
    if not term:
        return jsonify(result)
    calibre_db.create_functions()
    for kind in asked:
        if kind == "books":
            result[kind] = _quick_books(term, limit)
        elif current_user.check_visibility(_QUICK_ENTITIES[kind][3]):
            result[kind] = _quick_entities(kind, term, limit)
    return jsonify(result)
