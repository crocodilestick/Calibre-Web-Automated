# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Ratings and reviews on a book's page: who sees them, and what happens to them when books
and accounts go. The household is in test_libraries.py: Secret Diary (5) is not the kid's."""

from datetime import datetime, timedelta, timezone

import pytest

from conftest import user_id
from test_libraries import _add, _get, admin, as_client, home, kid, sam  # noqa: F401
from test_restricted_books import HIDDEN

pytestmark = pytest.mark.unit

BOOK = 1


@pytest.fixture(autouse=True)
def clean(api_app):
    yield
    from cps import ub
    ub.session.rollback()
    ub.session.query(ub.ReaderReview).delete()
    ub.session.commit()


def save(client, book=BOOK, status=200, **body):
    answer = client.patch(f"/api/v1/books/{book}/review", json=body)
    assert answer.status_code == status, answer.get_data(as_text=True)
    return answer.get_json()


def seen(client, book=BOOK):
    answer = client.get(f"/api/v1/books/{book}/reviews")
    assert answer.status_code == 200
    return answer.get_json()


def test_everybody_who_may_open_the_book_sees_it(admin, sam):  # noqa: F811
    save(admin, rating=8, text="  Good.\n\nReally. ")
    save(sam, rating=5)
    found = seen(sam)
    assert (found["average"], found["count"]) == (6.5, 2)
    assert [(r["name"], r["mine"], r["rating"], r["text"]) for r in found["items"]] == [
        ("sam", True, 5, ""), ("admin", False, 8, "Good.\n\nReally.")]
    assert sam.get(f"/api/v1/books/{BOOK}").get_json()["reviews"] == {"average": 6.5, "count": 2}


def test_a_book_that_is_not_yours_keeps_its_reviews_to_itself(admin, kid):  # noqa: F811
    mine = save(admin, book=HIDDEN, text="secret")["items"][0]["id"]
    assert kid.get(f"/api/v1/books/{HIDDEN}/reviews").status_code == 404
    save(kid, book=HIDDEN, status=404, rating=2)
    assert kid.delete(f"/api/v1/books/{HIDDEN}/review").status_code == 404
    assert kid.delete(f"/api/v1/books/{HIDDEN}/reviews/{mine}").status_code == 403


def test_one_change_leaves_the_rest_and_nothing_left_deletes_it(sam):  # noqa: F811
    save(sam, text="Words first")
    assert save(sam, rating=10)["items"][0]["text"] == "Words first"
    assert save(sam, text="")["items"][0]["rating"] == 10
    assert save(sam, rating=None) == {"average": None, "count": 0, "items": []}
    assert save(sam, text="   ")["items"] == []
    save(sam, rating=4)
    assert sam.delete(f"/api/v1/books/{BOOK}/review").get_json()["items"] == []


def test_an_unshared_one_is_its_writers_alone(admin, sam):  # noqa: F811
    save(sam, rating=2, text="for me", shared=False)
    assert seen(sam)["items"][0]["shared"] is False and seen(sam)["count"] == 0
    assert seen(admin)["items"] == []
    save(sam, rating=4)  # stars don't share it
    assert seen(admin)["items"] == []
    save(sam, shared=True)
    assert [r["text"] for r in seen(admin)["items"]] == ["for me"]


@pytest.mark.parametrize("body", [{"rating": 0}, {"rating": 11}, {"rating": 4.5}, {"rating": True}, {"rating": "8"},
                                  {"text": 5}, {"text": None}, {"text": "x" * 10001}, {"shared": "no"}, []])
def test_nonsense_is_refused(sam, body):  # noqa: F811
    assert sam.patch(f"/api/v1/books/{BOOK}/review", json=body).status_code == 400
    assert seen(sam)["items"] == []


def test_only_an_administrator_deletes_someone_elses(admin, sam):  # noqa: F811
    theirs = save(admin, text="mine")["items"][0]["id"]
    assert sam.delete(f"/api/v1/books/{BOOK}/reviews/{theirs}").status_code == 403
    his = save(sam, text="rude")["items"][0]["id"]
    assert admin.delete(f"/api/v1/books/2/reviews/{his}").status_code == 404
    left = admin.delete(f"/api/v1/books/{BOOK}/reviews/{his}").get_json()["items"]
    assert [r["name"] for r in left] == ["admin"]


def test_a_visitor_gets_the_average_only(api_app, sam, monkeypatch):  # noqa: F811
    from cps import config
    save(sam, rating=8, text="hello")
    monkeypatch.setattr(config, "config_anonbrowse", 1)
    visitor = api_app.test_client()
    assert seen(visitor) == {"average": 8.0, "count": 1, "items": []}
    save(visitor, status=401, rating=2)
    assert visitor.delete(f"/api/v1/books/{BOOK}/review").status_code == 401


def test_a_review_of_another_calibre_librarys_book_is_not_shown(sam):  # noqa: F811
    from cps import ub
    save(sam, rating=8, text="another book")
    ub.session.query(ub.ReaderReview).update({"book_uuid": "other"})
    ub.session.commit()
    assert seen(sam)["items"] == []
    assert [(r["rating"], r["text"]) for r in save(sam, rating=6)["items"]] == [(6, "")]


def test_merging_two_copies_keeps_the_newer_one(api_app):
    from cps import calibre_db, db, ub
    from cps.reader_data import _move_reviews
    uuids = dict(calibre_db.session.query(db.Books.id, db.Books.uuid).filter(db.Books.id.in_((1, 2))).all())
    now = datetime.now(timezone.utc)
    admin_id, reader_id = user_id(ub, "admin"), user_id(ub, "reader")
    for user, book, text, age in ((admin_id, 1, "old", 2), (admin_id, 2, "new", 1), (reader_id, 1, "only", 5)):
        ub.session.add(ub.ReaderReview(user_id=user, book_id=book, book_uuid=uuids[book], text=text,
                                       updated=now - timedelta(days=age)))
    ub.session.commit()
    _move_reviews(ub.session, 1, 2)
    ub.session.commit()
    left = ub.session.query(ub.ReaderReview).filter(ub.ReaderReview.book_id == 2)
    assert {(r.user_id, r.text, r.book_uuid) for r in left} == {(admin_id, "new", uuids[2]), (reader_id, "only", uuids[2])}
    ub.session.query(ub.ReaderReview).filter_by(user_id=admin_id, book_id=2).one().updated = now - timedelta(days=9)
    ub.session.commit()
    # and the other way round, when the copy that goes has the newer one
    ub.session.query(ub.ReaderReview).filter_by(user_id=admin_id, book_id=1).one()
    _move_reviews(ub.session, 1, 2)
    ub.session.commit()
    assert ub.session.query(ub.ReaderReview).filter_by(user_id=admin_id, book_id=2).one().text == "old"
