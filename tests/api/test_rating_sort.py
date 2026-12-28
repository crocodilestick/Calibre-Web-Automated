# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""By the stars a book's page shows: ?sort=ratingdesc and ratingasc (unrated books last), and the Best rated lists."""

import base64
import json
from xml.etree import ElementTree

import pytest
from sqlalchemy import text

from conftest import user_id

pytestmark = pytest.mark.unit


def ids(client, path, sort, **params):
    answer = client.get(path, query_string={"sort": sort, "per_page": 50, **params})
    assert answer.status_code == 200, answer.get_data(as_text=True)
    data = answer.get_json()
    assert data["sort"] == sort
    return [b["id"] for b in data.get("books", data)["items"]]


def shown(client, book_id):
    """The stars under the title, as the book's page picks them."""
    book = client.get(f"/api/v1/books/{book_id}").get_json()
    return book["reviews"]["average"] or book["rating"] or None


@pytest.fixture
def rated(api_app, admin_client):
    """Calibre rates books 1 (5 stars), 2 (3 stars) and 4 (0); readers overrule it on 1 and rate 3."""
    from cps import calibre_db, ub
    con = calibre_db.session
    before = [tuple(row) for row in con.execute(text("SELECT book, rating FROM calibre.books_ratings_link"))]
    known = [tuple(row) for row in con.execute(text("SELECT id, rating FROM calibre.ratings"))]
    uuids = dict(tuple(row) for row in con.execute(text("SELECT id, uuid FROM calibre.books")))
    me = user_id(ub, "admin")

    def link(rows):
        con.execute(text("DELETE FROM calibre.books_ratings_link"))
        for book, rating in rows:
            con.execute(text("INSERT INTO calibre.books_ratings_link (book, rating) VALUES (:b, :r)"),
                        {"b": book, "r": rating})

    def review(book, rating, user=me, uuid=None, shared=True):
        ub.session.add(ub.ReaderReview(user_id=user, book_id=book, book_uuid=uuid or uuids[book],
                                       rating=rating, text="", shared=shared))

    def rows(ratings):
        con.execute(text("DELETE FROM calibre.ratings"))  # each number may be there once, and other tests leave some
        for row_id, rating in ratings:
            con.execute(text("INSERT INTO calibre.ratings (id, rating) VALUES (:i, :r)"), {"i": row_id, "r": rating})

    rows([(110, 10), (106, 6), (100, 0)])
    link([(1, 110), (2, 106), (4, 100)])
    con.commit()
    review(1, 3)
    review(3, 9)
    review(2, 1, shared=False)  # its writer's alone
    review(4, 10, uuid="another library's book 4")
    review(5, None)  # words only
    review(5, 10, user=99999)  # the account is gone
    ub.session.commit()
    yield
    ub.session.query(ub.ReaderReview).delete()
    ub.session.commit()
    rows(known)  # first: a link needs its rating
    link(before)
    con.commit()


def test_follows_the_stars_on_the_book_page(admin_client, rated):
    down = ids(admin_client, "/api/v1/books", "ratingdesc")
    up = ids(admin_client, "/api/v1/books", "ratingasc")
    assert down[:3] == [3, 2, 1]
    assert up[:3] == [1, 2, 3]
    assert down[3:] == up[3:] and {4, 5} <= set(down[3:])
    stars = [shown(admin_client, i) for i in down]
    assert stars[:3] == [9, 6, 3] and not any(stars[3:])


def test_pages_neither_repeat_nor_skip_books(admin_client, rated):
    everything = ids(admin_client, "/api/v1/books", "ratingdesc")
    paged = []
    for page in range(1, len(everything) + 1):
        paged += ids(admin_client, "/api/v1/books", "ratingdesc", per_page=1, page=page)
    assert paged == everything


def rated_ids(client, operator, value=None):
    rules = {"rules": [{"id": "rating", "operator": operator, "value": value}]}
    return sorted(ids(client, "/api/v1/books", "abc", filter=json.dumps(rules)))


def test_filters_and_magic_shelves_go_by_the_same_stars(admin_client, rated):
    everything = sorted(ids(admin_client, "/api/v1/books", "abc"))
    unrated = [i for i in everything if i not in (1, 2, 3)]
    assert rated_ids(admin_client, "greater_or_equal", 6) == [2, 3]
    assert rated_ids(admin_client, "greater", 6) == [3]
    assert rated_ids(admin_client, "less_or_equal", 6) == [1, 2]
    assert rated_ids(admin_client, "is_empty") == unrated
    assert rated_ids(admin_client, "is_not_empty") == [1, 2, 3]
    assert rated_ids(admin_client, "equal", 9) == [3]
    assert rated_ids(admin_client, "not_equal", 9) == [i for i in everything if i != 3]


def test_every_book_list_takes_it(admin_client, rated):
    from cps import calibre_db, db, ub
    author = calibre_db.session.query(db.Books).get(1).authors[0].id
    assert 1 in ids(admin_client, f"/api/v1/browse/authors/{author}/books", "ratingdesc")
    assert ids(admin_client, "/api/v1/browse/ratings/110/books", "ratingdesc") == [1]
    assert ids(admin_client, "/api/v1/lists/unread", "ratingdesc")[:3] == [3, 2, 1]
    assert ids(admin_client, "/api/v1/search", "ratingdesc", q="dune")
    for path in ("lists/read", "lists/archived", "lists/downloads"):
        ids(admin_client, f"/api/v1/{path}", "ratingasc")

    me = user_id(ub, "admin")
    shelf = ub.Shelf(name="Rated", user_id=me, is_public=0)
    shelf.books.extend(ub.BookShelf(book_id=b, order=b) for b in (1, 2, 3, 5))
    magic = ub.MagicShelf(name="Rated", user_id=me, rules={"condition": "AND", "rules": [
        {"id": "title", "field": "title", "type": "string", "operator": "not_equal", "value": "-"}]})
    ub.session.add_all([shelf, magic])
    ub.session.commit()
    try:
        assert ids(admin_client, f"/api/v1/shelves/{shelf.id}", "ratingdesc") == [3, 2, 1, 5]
        assert ids(admin_client, f"/api/v1/magic-shelves/{magic.id}/books", "ratingasc")[:3] == [1, 2, 3]
    finally:
        ub.session.query(ub.MagicShelfCache).delete()
        ub.session.delete(shelf)
        ub.session.delete(magic)
        ub.session.commit()


def opds_titles(client):
    auth = {"Authorization": "Basic " + base64.b64encode(b"admin:admin123").decode()}
    answer = client.get("/opds/rated", headers=auth)
    assert answer.status_code == 200
    atom = "{http://www.w3.org/2005/Atom}"
    return [entry.find(atom + "title").text for entry in ElementTree.fromstring(answer.data).findall(atom + "entry")]


def test_best_rated_has_four_stars_and_up_in_the_app_and_in_opds(admin_client, client, rated):
    from cps import calibre_db, db, ub
    # Calibre gives book 1 five stars, but its readers here don't.
    assert ids(admin_client, "/api/v1/lists/rated", "ratingdesc") == [3]
    review = ub.session.query(ub.ReaderReview).filter_by(book_id=1).one()
    review.rating = 8
    ub.session.commit()
    answer = admin_client.get("/api/v1/lists/rated").get_json()
    assert answer["sort"] == "ratingdesc" and [b["id"] for b in answer["items"]] == [3, 1]
    assert ids(admin_client, "/api/v1/lists/rated", "ratingasc") == [1, 3]
    titles = [calibre_db.session.get(db.Books, i).title for i in (3, 1)]
    assert opds_titles(client) == titles
    review.rating = 7
    ub.session.commit()
    assert ids(admin_client, "/api/v1/lists/rated", "ratingdesc") == [3]
