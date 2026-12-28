# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Hardcover lookups by edition id or ISBN (#1265), with requests mocked."""

import pytest

from cps.metadata_provider import hardcover
from cps.metadata_provider.hardcover import Hardcover

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("query, expected", [
    ("hardcover-id:123", ("book", 123)),
    ("hardcover-edition:456", ("edition", 456)),
    ("HARDCOVER-EDITION: 456", ("edition", 456)),
    ("9780441013593", ("isbn", "9780441013593")),
    ("978-0-441-01359-3", ("isbn", "9780441013593")),
    ("isbn:0441013597", ("isbn", "0441013597")),
    ("isbn: 080442957x", ("isbn", "080442957X")),
    ("Dune Frank Herbert", ("text", "Dune Frank Herbert")),
    ("hardcover-edition:abc", ("text", "hardcover-edition:abc")),
    ("12345", ("text", "12345")),
])
def test_lookup_kind(query, expected):
    assert Hardcover._lookup_kind(query) == expected


BOOK = {"id": 7, "slug": "dune", "description": "Spice", "book_series": [{"position": 1, "series": {"name": "Dune"}}],
        "cached_tags": [], "editions": [{"id": 456, "title": "Dune", "isbn_13": "9780441013593",
                                         "reading_format_id": 1, "image": {"url": "https://img/x.jpg"},
                                         "language": {"code3": "eng"}, "publisher": {"name": "Ace"},
                                         "contributions": [{"author": {"name": "Frank Herbert"}}]}]}


class _Resp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


@pytest.fixture
def posts(monkeypatch):
    sent, replies = [], []

    def fake_post(url, json=None, **kw):
        sent.append(json)
        return _Resp(replies.pop(0))

    monkeypatch.setattr(hardcover.requests, "post", fake_post)
    monkeypatch.setattr(hardcover, "current_user", type("U", (), {"hardcover_token": "tok"})())
    return sent, replies


def test_isbn_returns_that_edition(posts):
    sent, replies = posts
    replies.append({"data": {"books": [BOOK]}})
    records = Hardcover().search("978-0-441-01359-3")
    assert sent[0]["query"] == Hardcover.ISBN_QUERY and sent[0]["variables"] == {"query": "9780441013593"}
    assert len(records) == 1
    assert records[0].identifiers["hardcover-edition"] == 456
    assert records[0].identifiers["isbn"] == "9780441013593"
    assert records[0].publisher == "Ace" and records[0].series == "Dune"


def test_unknown_isbn_falls_back_to_text_search(posts):
    sent, replies = posts
    replies += [{"data": {"books": []}}, {"data": {"search": {"results": {"hits": []}}}}]
    assert Hardcover().search("9780000000002") == []
    assert [s["query"] for s in sent] == [Hardcover.ISBN_QUERY, Hardcover.SEARCH_QUERY]
    assert sent[1]["variables"] == {"query": "9780000000002"}


def test_edition_id_sends_an_int(posts):
    sent, replies = posts
    replies.append({"data": {"books": [BOOK]}})
    records = Hardcover().search("hardcover-edition:456")
    assert sent[0]["query"] == Hardcover.SINGLE_EDITION_QUERY and sent[0]["variables"] == {"query": 456}
    assert [r.title for r in records] == ["Dune"]


@pytest.mark.parametrize("query", [Hardcover.SINGLE_EDITION_QUERY, Hardcover.ISBN_QUERY])
def test_queries_are_balanced(query):
    assert query.count("{") == query.count("}") and query.count("(") == query.count(")")


# ── many ISBNs at once, and Hardcover's limits ────────────────────────────

def test_many_isbns_in_one_request(posts):
    sent, replies = posts
    replies.append({"data": {"books": [dict(BOOK, users_count=900)]}})
    records = Hardcover().search_isbns(["9780441013593", "0441013597"])
    assert len(sent) == 1 and sent[0]["variables"] == {"isbns": ["9780441013593", "0441013597"]}
    assert [(r.identifiers["hardcover-edition"], r.readers) for r in records] == [(456, 900)]


def test_what_is_left_today_and_a_refusal(monkeypatch):
    reply = hardcover.requests.Response()
    reply.status_code, reply._content = 200, b'{"data": {"books": []}}'
    reply.headers["RateLimit"] = '"Free";r=9;t=1, "daily";r=1234;t=3600'
    monkeypatch.setattr(hardcover, "current_user", type("U", (), {"hardcover_token": "tok"})())
    monkeypatch.setattr(hardcover.requests, "post", lambda *a, **k: reply)
    provider = Hardcover()
    assert provider.search_isbns(["9780441013593"]) == [] and provider.last_error is None
    assert provider.daily_left == 1234 and provider.retry_after is None
    reply.status_code = 429
    reply.headers["Retry-After"] = "3"
    assert provider.search("Dune") == [] and provider.retry_after == 3
    assert provider.last_error == "Hardcover's request limit is used up"


def test_isbn10():
    from cps.services.hardcover_ids import isbn10
    assert isbn10("9780441013593") == "0441013597" and isbn10("9780804429573") == "080442957X"
    assert isbn10("9791032305690") == ""


def test_many_titles_in_one_request(posts):
    sent, replies = posts
    replies.append({"data": {"books": [{
        "id": 7, "title": "Emma", "slug": "emma", "users_count": 5000, "release_date": "1815-12-23",
        "image": None, "book_series": [], "contributions": [{"author": {"name": "Jane Austen"}}, {"author": None}]}]}})
    [record] = Hardcover().search_titles(["Dune", "Emma"], ["Frank Herbert", "Jane Austen"])
    assert len(sent) == 1
    assert sent[0]["variables"] == {"titles": ["Dune", "Emma"], "authors": ["Frank Herbert", "Jane Austen"]}
    assert (record.id, record.title, record.authors, record.readers) == (7, "Emma", ["Jane Austen"], 5000)
    assert record.identifiers == {"hardcover-id": 7, "hardcover-slug": "emma"}


def test_spellings():
    from cps.metadata_match import Book
    from cps.services.hardcover_ids import spellings
    titles, authors = spellings(Book(title="Ender's Game: Special (Ender, #1)", authors=["J. R. R. Tolkien"], isbn="9780441013593"))
    assert {"Ender's Game", "Ender\u2019s Game", "Ender's Game: Special", "Ender's Game: Special (Ender, #1)"} <= titles
    assert "9780441013593" not in titles
    assert authors == {"J. R. R. Tolkien", "J.R.R. Tolkien"}
    assert spellings(Book(title="Unknown", authors=["Someone"])) == (set(), set())


def test_the_book_itself_comes_before_its_study_guides(posts):
    _sent, replies = posts

    def hit(title, readers, *authors):
        return {"document": {"id": title, "title": title, "users_count": readers, "author_names": list(authors)}}
    replies.append({"data": {"search": {"results": {"hits": [
        hit("Frank Herbert's Dune: A Study Guide", 3, "Someone"), hit("Dune", 40, "Frank Herbert"),
        hit("God Emperor of Dune", 900, "Frank Herbert"), hit("Dune", 18000, "Frank Herbert", "Frank Herbert")]}}}})
    found = Hardcover().search("Dune Frank Herbert")
    assert [(r.title, r.readers) for r in found] == [
        ("Dune", 18000), ("Dune", 40), ("Frank Herbert's Dune: A Study Guide", 3), ("God Emperor of Dune", 900)]
    assert found[0].authors == ["Frank Herbert"]
