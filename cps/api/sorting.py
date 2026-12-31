# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""?sort= orders shared by the /api/v1 book lists."""

import re

from flask import request
from sqlalchemy import Integer, String, bindparam, cast, func, select, union_all

from .. import calibre_db, config, db, ub
from ..cw_login import current_user
from ..progress_syncing.models import KOSyncProgress, ReadingSession
from ..shown_rating import shown_rating

DEFAULT_SORT = "new"


def _last_read():
    """When the signed-in user last read the book, on any device: the newest sitting, saved place or
    start. NULL for a book they never opened. Ticking a book off as read is no reading, so a hundred
    old books marked at once stay where they are. The user is looked up when the query runs."""
    reader = bindparam("last_read_user", callable_=lambda: int(current_user.id), type_=Integer)
    state, place, book, pushed = ub.KoboReadingState, ub.KoboBookmark, ub.ReadBook, KOSyncProgress

    def times(document, when):
        # datetime() cuts every time to the same text, so the newest is the largest.
        return select(cast(document, String).label("document"), func.datetime(when).label("read_at"))

    # All of the user's times in one list, which SQLite builds once. Looking each book up in the
    # tables took 12 seconds with 40,000 books: kosync_progress has no index.
    found = union_all(
        times(ReadingSession.book_id, ReadingSession.ended).where(
            ReadingSession.user_id == reader, ReadingSession.book_id.isnot(None)),
        times(state.book_id, place.last_modified).join(place, place.kobo_reading_state_id == state.id).where(
            state.user_id == reader, place.progress_percent > 0),
        # KOReader's own record, kept under the book's id once the file is known.
        times(pushed.document, pushed.timestamp).where(pushed.user_id == reader, pushed.percentage > 0),
        times(book.book_id, book.last_modified).where(
            book.user_id == reader, book.read_status == book.STATUS_IN_PROGRESS)).subquery("found")
    newest = select(found.c.document, func.max(found.c.read_at).label("read_at")) \
        .group_by(found.c.document).subquery("newest")
    return select(newest.c.read_at).where(newest.c.document == cast(db.Books.id, String)) \
        .correlate(db.Books).scalar_subquery()


# web.get_sort_function's options, which can't be called here because it also stores
# the choice in the user's view settings. The hot* orders are left out: they need a
# join on app.db downloads that the list queries lack.
SORT_ORDERS = {
    "new": [db.Books.timestamp.desc()],
    "old": [db.Books.timestamp],
    # Then the books never opened, newest first.
    "lastread": [_last_read().desc(), db.Books.timestamp.desc(), db.Books.id.desc()],
    "abc": [db.Books.sort],
    "zyx": [db.Books.sort.desc()],
    "pubnew": [db.Books.pubdate.desc(), db.Books.series_index],
    "pubold": [db.Books.pubdate, db.Books.series_index],
    "authaz": [db.Books.author_sort.asc(), db.Series.name, db.Books.series_index],
    "authza": [db.Books.author_sort.desc(), db.Series.name.desc(), db.Books.series_index.desc()],
    "seriesasc": [db.Books.series_index.asc()],
    "seriesdesc": [db.Books.series_index.desc()],
    # Unrated books last both ways (0 and 11 are outside the 1-10 scale). Many books share a
    # rating, so the title and id keep the pages apart.
    "ratingdesc": [func.coalesce(shown_rating(), 0).desc(), db.Books.sort, db.Books.id],
    "ratingasc": [func.coalesce(shown_rating(), 11).asc(), db.Books.sort, db.Books.id],
    # calibre 9 page counts; uncounted books last. Only offered when db.HAS_PAGES_TABLE.
    "pagesasc": [db.pages_column().is_(None), db.pages_column().asc()],
    "pagesdesc": [db.pages_column().is_(None), db.pages_column().desc()],
}
PAGES_SORTS = {"pagesasc", "pagesdesc"}
# Series name, then number within it; books without a series last (#1088). Magic shelves
# only: their query joins series for any order that names it, the shared list views don't.
SORT_ORDERS.update({
    "seriesnameasc": [db.Series.name.is_(None), db.Series.sort.asc(), db.Books.series_index.asc()],
    "seriesnamedesc": [db.Series.name.is_(None), db.Series.sort.desc(), db.Books.series_index.desc()],
})
MAGIC_ONLY_SORTS = {"seriesnameasc", "seriesnamedesc"}

# shelf.render_show_shelf's options: the above without series order, plus the shelf's
# own. The classic view rewrites BookShelf.order and the user's stored sort; the API
# only orders the result the same way, so "stored" here is the shelf's manual order.
SHELF_SORT_ORDERS = {key: order for key, order in SORT_ORDERS.items() if not key.startswith("series")}
SHELF_SORT_ORDERS.update({
    "stored": [ub.BookShelf.order.asc()],
    "shelfnew": [ub.BookShelf.date_added.desc()],
    "shelfold": [ub.BookShelf.date_added],
})


# Custom columns with one number per book: "cc<id>desc" and "cc<id>asc".
NUMERIC_COLUMN_TYPES = ("int", "float", "rating")
_COLUMN_SORT = re.compile(r"cc(\d{1,9})(asc|desc)")


def custom_column_order(column_id, descending):
    """Order by a numeric custom column of this library, books without a value last both ways.
    None when there is no such column. A rating of 0 means unrated, as for Calibre's own."""
    column = next((c for c in calibre_db.get_cc_columns(config, filter_config_custom_read=True)
                   if c.id == column_id and c.datatype in NUMERIC_COLUMN_TYPES), None)
    if column is None or column_id not in db.cc_classes:
        return None
    column_class = db.cc_classes[column_id]
    if column.datatype == "rating":
        # Calibre keeps these values once each, with a link table to the books.
        relation = getattr(db.Books, "custom_column_{}".format(column_id))
        value = select(func.nullif(func.max(column_class.value), 0)).where(relation) \
            .correlate(db.Books).scalar_subquery()
    else:
        value = select(func.max(column_class.value)).where(column_class.book == db.Books.id) \
            .correlate(db.Books).scalar_subquery()
    return [(value.desc() if descending else value.asc()).nulls_last(), db.Books.sort, db.Books.id]


def find_order(key, orders=SORT_ORDERS):
    """The order for a sort key: one of `orders` or a numeric custom column. None when unknown."""
    if key in orders:
        return orders[key]
    match = _COLUMN_SORT.fullmatch(key or "")
    return custom_column_order(int(match.group(1)), match.group(2) == "desc") if match else None


def without_missing_pages(key, default=DEFAULT_SORT):
    """Page-count sorts fall back to `default` on libraries without calibre 9's page table."""
    return default if key in PAGES_SORTS and not db.HAS_PAGES_TABLE else key


def stored_sort(view):
    """The sort the user last chose on a classic view, read without changing it."""
    return current_user.get_view_property(view, "stored")


def sort_key(view, default=DEFAULT_SORT):
    """?sort= key into SORT_ORDERS; "stored" means stored_sort(view), unknown keys fall back to default."""
    key = (request.args.get("sort") or default).lower()
    if key == "stored":
        key = stored_sort(view)
    key = without_missing_pages(key, default)
    return key if key not in MAGIC_ONLY_SORTS and find_order(key) is not None else default
