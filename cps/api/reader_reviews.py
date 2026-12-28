# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Ratings and reviews by the people who use this CWA. (review.py is the Review page, where new
books wait.)

GET    /books/<id>/reviews       {average, count, items}: your own first, then the newest
PATCH  /books/<id>/review        {rating?, text?, shared?}: yours; without stars and text it is deleted
DELETE /books/<id>/review        yours
DELETE /books/<id>/reviews/<id>  anybody's, for administrators

Who may open a book sees its reviews. A review with ``shared`` false, as carried over from
Calibre-Web NextGen, is its writer's alone. Without an account there is only the average.
"""

from datetime import datetime, timezone

from flask import jsonify, request
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from . import api_v1, api_error
from .serializers import iso_datetime
from .. import calibre_db, db, logger, ub
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano

log = logger.create()

MAX_TEXT = 10000


def _signed_in():
    return current_user.is_authenticated and not current_user.is_anonymous


def _visible_book(book_id):
    return (calibre_db.session.query(db.Books.id, db.Books.uuid).filter(db.Books.id == book_id)
            .filter(calibre_db.common_filters(allow_show_archived=True)).first())


def _rows(book):
    """[(review, its writer's name)] this account may see."""
    query = (ub.session.query(ub.ReaderReview, ub.User.name).join(ub.User, ub.User.id == ub.ReaderReview.user_id)
             .filter(ub.ReaderReview.book_id == book.id, ub.ReaderReview.book_uuid == book.uuid))
    me = current_user.id if _signed_in() else None
    rows = [row for row in query.order_by(ub.ReaderReview.updated.desc(), ub.ReaderReview.id.desc())
            if row[0].shared or row[0].user_id == me]
    return sorted(rows, key=lambda row: row[0].user_id != me)


def _summary(rows):
    ratings = [review.rating for review, _name in rows if review.shared and review.rating]
    return {"average": round(sum(ratings) / len(ratings), 2) if ratings else None, "count": len(ratings)}


def summary(book):
    """{average, count} of the shared ratings; average is 0-10 like calibre's, None without any."""
    try:
        return _summary(_rows(book))
    except SQLAlchemyError as e:  # the book's page works without
        ub.session.rollback()
        log.error("Could not read the reviews of book %s: %s", book.id, e)
        return {"average": None, "count": 0}


def _answer(book):
    rows = _rows(book)
    signed_in = _signed_in()
    return jsonify({**_summary(rows), "items": [{
        "id": review.id,
        "name": name,
        "mine": review.user_id == current_user.id,
        "rating": review.rating,
        "text": review.text,
        "shared": bool(review.shared),
        "updated": iso_datetime(review.updated),
    } for review, name in rows] if signed_in else []})


def _own(book_id):
    return ub.session.query(ub.ReaderReview).filter(ub.ReaderReview.user_id == current_user.id,
                                                    ub.ReaderReview.book_id == book_id).first()


def _commit():
    """None when saved, else an error."""
    try:
        ub.session.commit()
        return None
    except IntegrityError:  # two tabs saved the first one at once
        ub.session.rollback()
        return api_error("conflict", "The review was just changed elsewhere. Try again", 409)
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Could not save a review: %s", e)
        return api_error("database_error", "The review could not be saved", 500)


@api_v1.route("/books/<int:book_id>/reviews")
@login_required_if_no_ano
def book_reviews(book_id):
    book = _visible_book(book_id)
    if not book:
        return api_error("not_found", "Book not found", 404)
    return _answer(book)


@api_v1.route("/books/<int:book_id>/review", methods=["PATCH"])
@login_required_if_no_ano
def review_save(book_id):
    if not _signed_in():
        return api_error("unauthorized", "Sign in to rate books", 401)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    changes = {key: body[key] for key in ("rating", "text", "shared") if key in body}
    rating, text = changes.get("rating"), changes.get("text", "")
    if rating is not None and (type(rating) is not int or not 1 <= rating <= 10):
        return api_error("invalid_rating", "The rating must be a number from 1 to 10", 400)
    if not isinstance(text, str) or not isinstance(changes.get("shared", True), bool):
        return api_error("invalid_body", "The review could not be read", 400)
    if len(text.strip()) > MAX_TEXT:
        return api_error("too_long", "The review is too long", 400)
    if "text" in changes:
        changes["text"] = text.strip()
    book = _visible_book(book_id)
    if not book:
        return api_error("not_found", "Book not found", 404)
    row = _own(book.id)
    if row is not None and row.book_uuid != book.uuid:  # about a book of another calibre library
        ub.session.delete(row)
        ub.session.flush()
        row = None
    if row is None:
        row = ub.ReaderReview(user_id=current_user.id, book_id=book.id, book_uuid=book.uuid, text="", shared=True)
        ub.session.add(row)
    for key, value in changes.items():
        setattr(row, key, value)
    row.updated = datetime.now(timezone.utc)
    if not row.rating and not row.text:
        if row in ub.session.new:
            ub.session.expunge(row)
        else:
            ub.session.delete(row)
    return _commit() or _answer(book)


@api_v1.route("/books/<int:book_id>/review", methods=["DELETE"])
@login_required_if_no_ano
def review_delete(book_id):
    if not _signed_in():
        return api_error("unauthorized", "Sign in to rate books", 401)
    book = _visible_book(book_id)
    if not book:
        return api_error("not_found", "Book not found", 404)
    row = _own(book.id)
    if row is not None:
        ub.session.delete(row)
    return _commit() or _answer(book)


@api_v1.route("/books/<int:book_id>/reviews/<int:review_id>", methods=["DELETE"])
@login_required_if_no_ano
def review_remove(book_id, review_id):
    if not current_user.role_admin():
        return api_error("forbidden", "Only an administrator can delete other people's reviews", 403)
    book = _visible_book(book_id)
    row = next((review for review, _name in _rows(book) if review.id == review_id), None) if book else None
    if row is None:
        return api_error("not_found", "Review not found", 404)
    ub.session.delete(row)
    return _commit() or _answer(book)
