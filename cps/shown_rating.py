# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The stars under a book's title, for sorting, filtering, magic shelf rules
and the Best rated lists in SQL."""

from sqlalchemy import func, select

from . import db, ub

BEST_RATED_FROM = 8  # 4 stars


def shown_rating():
    """0-10: the average of the readers here, else calibre's rating, NULL without either.
    The average follows api.reader_reviews.summary."""
    review = ub.ReaderReview
    readers = (select(func.avg(review.rating))
               .join(ub.User, ub.User.id == review.user_id)
               .where(review.book_id == db.Books.id, review.book_uuid == db.Books.uuid,
                      review.shared, review.rating > 0)
               .correlate(db.Books).scalar_subquery())
    calibre = (select(func.max(db.Ratings.rating))
               .join(db.books_ratings_link, db.books_ratings_link.c.rating == db.Ratings.id)
               .where(db.books_ratings_link.c.book == db.Books.id, db.Ratings.rating > 0)
               .correlate(db.Books).scalar_subquery())
    return func.coalesce(readers, calibre)


def is_best_rated():
    """Filter for the Best rated list in the app and in OPDS."""
    return shown_rating() >= BEST_RATED_FROM
