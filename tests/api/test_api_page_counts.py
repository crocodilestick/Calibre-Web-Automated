# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""calibre 9 page counts on /api/v1 book list rows (books_pages_link)."""

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.unit


@pytest.fixture
def pages_table(api_app):
    """A calibre 9 books_pages_link table: Dune counted, Emma waiting, Dune Messiah failed."""
    from cps import calibre_db
    s = calibre_db.session
    s.execute(text("CREATE TABLE calibre.books_pages_link (book INTEGER PRIMARY KEY, "
                   "pages INTEGER DEFAULT 0 NOT NULL, needs_scan INTEGER NOT NULL DEFAULT 0)"))
    s.execute(text("INSERT INTO calibre.books_pages_link (book, pages) VALUES (1, 412), (2, -2), (3, 0)"))
    s.commit()
    yield
    s.execute(text("DROP TABLE calibre.books_pages_link"))
    s.commit()


def _pages(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {item["id"]: item["pages"] for item in resp.get_json()["items"]}


def test_rows_carry_positive_counts_only(admin_client, pages_table):
    pages = _pages(admin_client.get("/api/v1/books?per_page=50"))
    assert pages[1] == 412
    assert pages[2] is None  # -2: counting failed
    assert pages[3] is None  # 0: not counted yet
    assert pages[4] is None  # no row


def test_older_library_has_no_counts(admin_client):
    pages = _pages(admin_client.get("/api/v1/books?per_page=50"))
    assert pages and all(v is None for v in pages.values())


def test_page_counts_chunks_large_id_lists(api_app, pages_table):
    from cps.api.page_counts import page_counts
    assert page_counts(list(range(1, 2000))) == {1: 412}
    assert page_counts([]) == {}


@pytest.fixture
def counted(pages_table, monkeypatch):
    """As if the library was opened with the table present (HAS_PAGES_TABLE is set at startup)."""
    from cps import db
    monkeypatch.setattr(db, "HAS_PAGES_TABLE", True)


def test_pages_sort_puts_uncounted_books_last(admin_client, counted):
    """#1016: shortest first / longest first; waiting (0) and failed (-2) books sort as uncounted."""
    for sort in ("pagesasc", "pagesdesc"):
        resp = admin_client.get(f"/api/v1/books?sort={sort}&per_page=50")
        assert resp.status_code == 200 and resp.get_json()["sort"] == sort
        ids = [item["id"] for item in resp.get_json()["items"]]
        assert ids[0] == 1  # the only counted book leads both ways


def test_pages_sort_falls_back_without_the_table(admin_client):
    assert admin_client.get("/api/v1/books?sort=pagesasc").get_json()["sort"] != "pagesasc"


def test_pages_rule_and_book_page(admin_client, counted):
    rules = {"condition": "AND", "rules": [
        {"id": "pages", "field": "pages", "type": "integer", "operator": "greater", "value": 100}]}
    data = admin_client.post("/api/v1/magic-shelves/preview", json={"rules": rules}).get_json()
    assert [b["id"] for b in data["books"]] == [1]
    rules["rules"][0].update(operator="less", value=100)
    assert admin_client.post("/api/v1/magic-shelves/preview", json={"rules": rules}).get_json()["count"] == 0
    assert admin_client.get("/api/v1/books/1").get_json()["pages"] == 412
    assert admin_client.get("/api/v1/books/2").get_json()["pages"] is None
