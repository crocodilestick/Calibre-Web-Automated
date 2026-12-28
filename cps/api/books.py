# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Endpoint shapes follow Calibre-Web NextGen's /api/v1/books
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""Library list and book detail.

The list mirrors web.render_books_list for the index page and the detail mirrors
web.show_book: the same queries, so permission filters (denied/allowed tags, language,
custom column restrictions, archived books) apply exactly as in the classic UI.
"""

from flask import jsonify
from flask_babel import get_locale

from . import api_v1, api_error, paging
from .list_filter import list_filter
from .serializers import serialize_book_detail, serialize_pagination
from .page_counts import page_counts, serialize_rows_with_pages
from .reading_progress import reading_progress
from .sorting import SORT_ORDERS, sort_key
from .. import calibre_db, config, db, isoLanguages, ub
from ..cw_login import current_user
from ..libraries import follows_library
from ..usermanagement import login_required_if_no_ano

def _visible_tags(tags):
    """Tags shown on the classic detail page: sorted, minus the user's denied or non-allowed ones."""
    tags = sorted(tags, key=lambda tag: tag.name)
    if current_user.is_authenticated:
        allowed = current_user.list_allowed_tags()
        denied = current_user.list_denied_tags()
        if allowed and allowed != ['']:
            tags = [tag for tag in tags if tag.name in allowed]
        if denied and denied != ['']:
            tags = [tag for tag in tags if tag.name not in denied]
    return tags


def _shelf_ids(book_id):
    """Ids of the shelves the sidebar shows this user (own + public) that hold the book."""
    if not current_user.is_authenticated or current_user.is_anonymous:
        return []
    rows = ub.session.query(ub.Shelf.id).join(ub.BookShelf, ub.BookShelf.shelf == ub.Shelf.id) \
        .filter(ub.BookShelf.book_id == book_id,
                ub.shelves_shown(ub.Shelf, current_user)) \
        .distinct().order_by(ub.Shelf.id).all()
    return [row[0] for row in rows]


def _page_count(book_id):
    """Page count from calibre 9's books_pages_link table; None when uncounted or the library predates it."""
    return page_counts([book_id]).get(book_id)


@api_v1.route("/books")
@login_required_if_no_ano
@follows_library
def list_books():
    page, per_page = paging()
    sort = sort_key("newest")
    entries, __, pagination = calibre_db.fill_indexpage(page, per_page, db.Books, list_filter(), SORT_ORDERS[sort],
                                                        True, config.config_read_column,
                                                        db.books_series_link,
                                                        db.Books.id == db.books_series_link.c.book,
                                                        db.Series, random=False)
    result = serialize_pagination(pagination, serialize_rows_with_pages(entries))
    result["sort"] = sort
    return jsonify(result)


def _format_origins(book_ids):
    """{book_id: {FORMAT: ORIGINAL_FORMAT}} for formats CWA converted on import; {} if cwa.db can't be read."""
    try:
        from cwa_db import CWA_DB
        return CWA_DB().format_origins_for_books(book_ids)
    except Exception:
        return {}


@api_v1.route("/books/<int:book_id>")
@login_required_if_no_ano
def get_book(book_id):
    entries = calibre_db.get_book_read_archived(book_id, config.config_read_column, allow_show_archived=True)
    if not entries:
        return api_error("not_found", "Book not found", 404)
    book, read_status, archived = entries
    locale = get_locale()
    for lang in book.languages:
        lang.language_name = isoLanguages.get_language_name(locale, lang.lang_code)
    result = serialize_book_detail(book, read_status=read_status, archived=archived,
                                   custom_column_definitions=calibre_db.get_cc_columns(
                                       config, filter_config_custom_read=True),
                                   # Detail only: list rows skip it to keep pages to one query.
                                   shelf_ids=_shelf_ids(book.id),
                                   format_origins=_format_origins([book.id]).get(book.id, {}))
    # Filtered here rather than on book.tags: assigning the relationship would mark it dirty.
    result["tags"] = [{"id": t.id, "name": t.name} for t in _visible_tags(book.tags)]
    result["pages"] = _page_count(book.id)
    from .libraries import book_libraries
    from .reader_reviews import summary
    result["reviews"] = summary(book)
    result.update(book_libraries(book, current_user))
    if current_user.role_edit() or current_user.role_admin():
        from .table import editable_columns
        result["editable_columns"] = editable_columns(book)
    signed_in = current_user.is_authenticated and not current_user.is_anonymous
    result["progress"] = reading_progress(current_user.id, [book.id]).get(book.id) if signed_in else None
    return jsonify(result)
