# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Sorting book lists, shelves and the table by a numeric custom column (cc<id>asc, cc<id>desc)."""

import pytest
from sqlalchemy import text

# Columns 1 (text), 3 (int) and 7 (rating) come from conftest.CUSTOM_COLUMNS.

pytestmark = pytest.mark.unit


@pytest.fixture
def values(admin_client):
    from cps import calibre_db
    calibre_db.ensure_session()
    calibre_db.session.execute(text("DELETE FROM custom_column_3"))
    for book, value in ((1, 300), (2, 900), (3, 20)):
        calibre_db.session.execute(text("INSERT INTO custom_column_3 (book, value) VALUES (:b, :v)"),
                                   {"b": book, "v": value})
    calibre_db.session.commit()
    yield
    calibre_db.session.execute(text("DELETE FROM custom_column_3"))
    calibre_db.session.commit()


def _ids(body):
    return [b["id"] for b in body["items"]]


@pytest.mark.parametrize("sort, first", [("cc3desc", [2, 1, 3]), ("cc3asc", [3, 1, 2])])
def test_books_without_a_value_come_last(admin_client, values, sort, first):
    body = admin_client.get("/api/v1/books?per_page=50&sort=" + sort).get_json()
    assert body["sort"] == sort
    assert _ids(body)[:3] == first and len(_ids(body)) == body["total"] > 3


def test_pages_do_not_overlap(admin_client, values):
    whole = _ids(admin_client.get("/api/v1/books?per_page=50&sort=cc3desc").get_json())
    paged = []
    for page in range(1, len(whole) + 1):
        paged += _ids(admin_client.get("/api/v1/books?per_page=1&page={}&sort=cc3desc".format(page)).get_json())
    assert paged == whole


@pytest.mark.parametrize("sort", ["cc999desc", "cc1desc", "cc3", "ccxdesc", "cc3desc;"])
def test_other_columns_fall_back(admin_client, sort):
    body = admin_client.get("/api/v1/books", query_string={"sort": sort}).get_json()
    assert body["sort"] == "new"


@pytest.mark.parametrize("kind", ["authors", "series", "tags", "publishers", "languages", "ratings", "formats"])
def test_browse_pages(admin_client, values, kind):
    entry = admin_client.get("/api/v1/browse/{}".format(kind)).get_json()["items"][-1]
    body = admin_client.get("/api/v1/browse/{}/{}/books?sort=cc3desc".format(kind, entry["id"])).get_json()
    assert body["sort"] == "cc3desc" and body["total"] == entry["count"] and body["items"]


@pytest.mark.parametrize("order, first", [("desc", [2, 1, 3]), ("asc", [3, 1, 2])])
def test_table(admin_client, values, order, first):
    body = admin_client.get("/api/v1/table?per_page=50&sort=custom_column_3&order=" + order).get_json()
    assert _ids(body)[:3] == first


def test_table_refuses_a_text_column(admin_client):
    assert admin_client.get("/api/v1/table?sort=custom_column_1").status_code == 400


def test_search(admin_client, values):
    body = admin_client.get("/api/v1/search?q=e&per_page=50&sort=cc3desc")
    assert body.status_code == 200 and body.get_json()["sort"] == "cc3desc"


@pytest.fixture
def stars(admin_client):
    """Calibre keeps a rating column's values once each, linked to the books. Book 3 has 0: unrated."""
    from cps import calibre_db
    calibre_db.ensure_session()
    for value_id, value, book in ((1, 6, 1), (2, 10, 2), (3, 0, 3)):
        calibre_db.session.execute(text("INSERT INTO custom_column_7 (id, value) VALUES (:i, :v)"),
                                   {"i": value_id, "v": value})
        calibre_db.session.execute(text("INSERT INTO books_custom_column_7_link (book, value) VALUES (:b, :i)"),
                                   {"b": book, "i": value_id})
    calibre_db.session.commit()
    yield
    calibre_db.session.execute(text("DELETE FROM books_custom_column_7_link"))
    calibre_db.session.execute(text("DELETE FROM custom_column_7"))
    calibre_db.session.commit()


@pytest.mark.parametrize("sort, first", [("cc7desc", [2, 1]), ("cc7asc", [1, 2])])
def test_a_rating_column(admin_client, stars, sort, first):
    body = admin_client.get("/api/v1/books?per_page=50&sort=" + sort).get_json()
    assert body["sort"] == sort
    assert _ids(body)[:2] == first and 3 in _ids(body)[2:]
    assert len(_ids(body)) == len(set(_ids(body))) == body["total"]
