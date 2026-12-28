# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which book's cover stands for a series (per-user view setting series.cover_strategy).

Written by AsherMaximum for Calibre-Web-Automated PR #1381 (issue #753).
"""

from collections import namedtuple

from sqlalchemy import Float, Integer, cast
from sqlalchemy.sql.expression import and_, func

from . import calibre_db, config, db, logger, ub
from .cw_login import current_user

log = logger.create()

SeriesEntry = namedtuple('SeriesEntry', ['book', 'count', 'series'])

SERIES_COVER_STRATEGIES = [
    ('last',               'Last in series'),
    ('first',              'First in series'),
    ('first_unread',       'First unread in series'),
    ('first_unread_whole', 'First unread whole number in series'),
    ('first_whole',        'First whole number in series'),
    ('last_whole',         'Last whole number in series'),
]
VALID_COVER_STRATEGIES = {k for k, _ in SERIES_COVER_STRATEGIES}
DEFAULT_STRATEGY = 'last'


def _finished_book_ids(user_id):
    """Books the user finished: from the calibre "read" column when the server uses one
    (Configuration > read status column), else from the app's own read status."""
    if config.config_read_column:
        try:
            read_column = db.cc_classes[config.config_read_column]
            return (calibre_db.session.query(read_column.book)
                    .filter(read_column.value == True)  # noqa: E712
                    .scalar_subquery())
        except (KeyError, AttributeError, IndexError):
            log.error("Custom Column No.%s does not exist in calibre database", config.config_read_column)
    return (calibre_db.session.query(ub.ReadBook.book_id)
            .filter(ub.ReadBook.user_id == user_id,
                    ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED)
            .scalar_subquery())


def build_series_grid_entries(order, strategy, user_id):
    """
    Return a list of SeriesEntry(book, count, series) for the series grid view.

    Runs two queries:
      1. All (Series, count) visible to the current user — for ordering and badge counts.
      2. One cover Book per series chosen according to *strategy*.

    Falls back to any available book for series where the strategy filter
    yields no candidates (e.g. 'first_unread' when every book is finished).
    """
    if strategy not in VALID_COVER_STRATEGIES:
        strategy = 'last'

    visible = calibre_db.common_filters()
    s_idx_f = cast(db.Books.series_index, Float)    # numeric series_index
    s_idx_i = cast(db.Books.series_index, Integer)

    # ── Step 1: ordered series list + counts ────────────────────────────────
    count_subq = (calibre_db.session.query(
        db.books_series_link.c.series.label('sid'),
        func.count(db.Books.id).label('cnt'),
    ).join(db.Books, db.Books.id == db.books_series_link.c.book)
     .filter(visible)
     .group_by(db.books_series_link.c.series)
     .subquery('series_counts'))

    series_rows = (calibre_db.session.query(db.Series, count_subq.c.cnt)
                   .join(count_subq, db.Series.id == count_subq.c.sid)
                   .order_by(order)
                   .all())

    # ── Step 2: cover book per series ───────────────────────────────────────
    # Extra filters for this strategy
    cover_filters = [visible]

    if strategy in ('first_unread', 'first_unread_whole'):
        cover_filters.append(~db.Books.id.in_(_finished_book_ids(user_id)))

    # Whole-number series_index >= 1 (excludes 0 and fractional parts)
    whole_number = and_(s_idx_i == s_idx_f, s_idx_f >= 1.0)
    if strategy in ('first_whole', 'last_whole', 'first_unread_whole'):
        cover_filters.append(whole_number)

    use_max = strategy in ('last', 'last_whole')
    agg = func.max(s_idx_f) if use_max else func.min(s_idx_f)

    def _cover_query(extra_filters, agg_fn):
        target = (calibre_db.session.query(
            db.books_series_link.c.series.label('sid'),
            agg_fn.label('target_idx'),
        ).join(db.Books, db.Books.id == db.books_series_link.c.book)
         .filter(*extra_filters)
         .group_by(db.books_series_link.c.series)
         .subquery('cover_targets'))

        return (calibre_db.session.query(db.Books, target.c.sid)
                .join(db.books_series_link, db.Books.id == db.books_series_link.c.book)
                .join(target, and_(target.c.sid == db.books_series_link.c.series,
                                   s_idx_f == target.c.target_idx))
                .filter(visible)
                .group_by(target.c.sid)   # resolve ties: keep one book per series
                .all())

    cover_map = {row.sid: row[0] for row in _cover_query(cover_filters, agg)}

    # Fallback: series with no strategy-matching book (e.g. all books finished).
    # first_unread -> first; first_unread_whole -> first_whole; others -> any book.
    missing = [s.id for s, _ in series_rows if s.id not in cover_map]
    if missing:
        if strategy == 'first_unread':
            fb_filters = [visible, db.books_series_link.c.series.in_(missing)]
            for row in _cover_query(fb_filters, func.min(s_idx_f)):
                cover_map.setdefault(row.sid, row[0])
        elif strategy == 'first_unread_whole':
            fb_filters = [visible, whole_number, db.books_series_link.c.series.in_(missing)]
            for row in _cover_query(fb_filters, func.min(s_idx_f)):
                cover_map.setdefault(row.sid, row[0])

        # Final safety net: any book (max ID) for series still without a cover
        still_missing = [s.id for s, _ in series_rows if s.id not in cover_map]
        if still_missing:
            fb_target = (calibre_db.session.query(
                db.books_series_link.c.series.label('sid'),
                func.max(db.Books.id).label('target_id'),
            ).join(db.Books, db.Books.id == db.books_series_link.c.book)
             .filter(visible, db.books_series_link.c.series.in_(still_missing))
             .group_by(db.books_series_link.c.series)
             .subquery('fb_targets'))

            for row in (calibre_db.session.query(db.Books, fb_target.c.sid)
                        .join(fb_target, db.Books.id == fb_target.c.target_id)
                        .filter(visible)
                        .all()):
                cover_map.setdefault(row.sid, row[0])

    return [
        SeriesEntry(book=cover_map[s.id], count=cnt, series=s)
        for s, cnt in series_rows
        if s.id in cover_map
    ]


def user_strategy(user=None):
    """The user's saved strategy, or the default ("last")."""
    user = user or current_user
    try:
        strategy = user.get_view_property('series', 'cover_strategy')
    except AttributeError:
        strategy = None
    return strategy if strategy in VALID_COVER_STRATEGIES else DEFAULT_STRATEGY


def series_cover_books(strategy, user_id):
    """{series id: cover Book} for every series with a visible book."""
    return {entry.series.id: entry.book
            for entry in build_series_grid_entries(db.Series.id, strategy, user_id)}
