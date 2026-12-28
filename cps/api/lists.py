# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Archived, hot, best rated, discover, read, unread and downloaded book lists.

Each mirrors its web.render_*_books helper: the same queries, sidebar checks and
permission filters. Two deliberate differences: the classic hot and download views
delete download rows for books the current user cannot see (which also wipes them for
everyone else); a GET here changes nothing. And the classic views store the chosen
sort in the user's view settings; here ?sort= only orders the result.
"""

from flask import abort, jsonify, request
from sqlalchemy.sql.expression import and_, func
from sqlalchemy.sql.functions import coalesce

from . import api_v1, api_error, paging
from .serializers import serialize_pagination
from .page_counts import serialize_rows_with_pages
from .sorting import SORT_ORDERS, sort_key
from .. import calibre_db, config, constants, db, ub
from ..cw_login import current_user
from ..libraries import follows_library
from ..pagination import Pagination
from ..shown_rating import is_best_rated
from ..usermanagement import login_required_if_no_ano

_SERIES_JOIN = (db.books_series_link, db.Books.id == db.books_series_link.c.book, db.Series)

HOT_ORDERS = {
    "hotdesc": func.count(ub.Downloads.book_id).desc(),
    "hotasc": func.count(ub.Downloads.book_id).asc(),
}


def _fill(page, per_page, db_filter, order, *join):
    entries, __, pagination = calibre_db.fill_indexpage(page, per_page, db.Books, db_filter, order,
                                                        True, config.config_read_column, *join, random=False)
    return entries, pagination


def _archived(page, per_page):
    sort = sort_key("archived")
    ids = [row.book_id for row in ub.session.query(ub.ArchivedBook)
           .filter(ub.ArchivedBook.user_id == int(current_user.id))
           .filter(ub.ArchivedBook.is_archived == True).all()]  # noqa: E712
    entries, __, pagination = calibre_db.fill_indexpage_with_archived_books(
        page, db.Books, per_page, db.Books.id.in_(ids), SORT_ORDERS[sort], True, True, config.config_read_column,
        *_SERIES_JOIN)
    return entries, pagination, sort, {}


def _read_filter(are_read):
    if not config.config_read_column:
        if are_read:
            return and_(ub.ReadBook.user_id == int(current_user.id),
                        ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED)
        return coalesce(ub.ReadBook.read_status, 0) != ub.ReadBook.STATUS_FINISHED
    try:
        column = db.cc_classes[config.config_read_column]
    except (KeyError, AttributeError, IndexError):
        return None
    if are_read:
        return column.value == True  # noqa: E712
    return coalesce(column.value, False) != True  # noqa: E712


def _read_list(are_read):
    def run(page, per_page):
        db_filter = _read_filter(are_read)
        if db_filter is None:
            return None
        sort = sort_key("read" if are_read else "unread")
        entries, pagination = _fill(page, per_page, db_filter, SORT_ORDERS[sort], *_SERIES_JOIN)
        return entries, pagination, sort, {}
    return run


def _discover(page, per_page):
    if not current_user.check_visibility(constants.SIDEBAR_RANDOM):
        abort(404)
    db_filter = True
    if (request.args.get("unread") or "").lower() in ("1", "true", "yes"):
        # #598: leave out books the user has finished.
        db_filter = _read_filter(False)
        if db_filter is None:
            db_filter = True
    entries, __ = _fill(1, per_page, db_filter, [func.randomblob(2)])
    return entries, Pagination(1, per_page, len(entries)), "random", {}


def _hot(page, per_page):
    if not current_user.check_visibility(constants.SIDEBAR_HOT):
        abort(404)
    sort = (request.args.get("sort") or "hotdesc").lower()
    if sort not in HOT_ORDERS:
        sort = "hotdesc"
    ranked = [row[0] for row in ub.session.query(ub.Downloads.book_id).group_by(ub.Downloads.book_id)
              .order_by(HOT_ORDERS[sort], ub.Downloads.book_id)]
    # Page through the books this user sees, or pages would have gaps and the total be too high.
    inside = {i for (i,) in calibre_db.session.query(db.Books.id).filter(calibre_db.common_filters())}
    ranked = [book_id for book_id in ranked if book_id in inside]
    total = len(ranked)
    ids = ranked[per_page * (page - 1):per_page * page]
    entries = []
    if ids:
        rows = (calibre_db.generate_linked_query(config.config_read_column, db.Books)
                .filter(calibre_db.common_filters()).filter(db.Books.id.in_(ids)).all())
        by_id = {row.Books.id: row for row in rows}
        entries = [by_id[book_id] for book_id in ids if book_id in by_id]
    return entries, Pagination(page, per_page, total), sort, {}


def _rated(page, per_page):
    if not current_user.check_visibility(constants.SIDEBAR_BEST_RATED):
        abort(404)
    sort = sort_key("rated", "ratingdesc")
    entries, pagination = _fill(page, per_page, is_best_rated(), SORT_ORDERS[sort], *_SERIES_JOIN)
    return entries, pagination, sort, {}


def _downloads(page, per_page):
    if not current_user.check_visibility(constants.SIDEBAR_DOWNLOAD):
        abort(404)
    uid = request.args.get("user_id", type=int)
    if uid is None or uid == current_user.id:
        uid = current_user.id
    elif not current_user.role_admin():
        return api_error("forbidden", "Only admins can view another user's downloads", 403)
    user = ub.session.query(ub.User).filter(ub.User.id == uid).first()
    if not user:
        abort(404)
    sort = sort_key("download")
    entries, pagination = _fill(page, per_page, ub.Downloads.user_id == uid, SORT_ORDERS[sort],
                                *_SERIES_JOIN, ub.Downloads, db.Books.id == ub.Downloads.book_id)
    return entries, pagination, sort, {"user": {"id": user.id, "name": user.name}}


KINDS = {
    "archived": _archived,
    "hot": _hot,
    "rated": _rated,
    "discover": _discover,
    "read": _read_list(True),
    "unread": _read_list(False),
    "downloads": _downloads,
}


@api_v1.route("/lists/<kind>")
@login_required_if_no_ano
@follows_library
def book_list(kind):
    if kind not in KINDS:
        return api_error("not_found", "Unknown list", 404)
    page, per_page = paging()
    result = KINDS[kind](page, per_page)
    if result is None:
        return api_error("read_column_missing",
                         "The custom column configured for read status does not exist", 409)
    if not isinstance(result, tuple) or len(result) != 4:
        return result  # an api_error response
    entries, pagination, sort, extra = result
    body = serialize_pagination(pagination, serialize_rows_with_pages(entries))
    body.update({"kind": kind, "sort": sort, **extra})
    return jsonify(body)


@api_v1.route("/lists/downloads/users")
@login_required_if_no_ano
def download_users():
    """web.download_list: users with their download counts, admins only."""
    if not (current_user.check_visibility(constants.SIDEBAR_DOWNLOAD) and current_user.role_admin()):
        abort(404)
    rows = (ub.session.query(ub.User, func.count(ub.Downloads.book_id).label("count"))
            .join(ub.Downloads).group_by(ub.Downloads.user_id).order_by(ub.User.name.asc()).all())
    return jsonify({"items": [{"id": u.id, "name": u.name, "count": count} for u, count in rows]})
