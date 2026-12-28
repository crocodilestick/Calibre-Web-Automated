# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Kobo provider searches the country store that sells the book's language (#1427):
the US/English store holds few French or German books."""

import pytest

from cps.services.lookups import language_kwargs
from cps.metadata_provider.kobo import Kobo

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("lang, store", [
    ("fra", ("fr", "fr")), ("fre", ("fr", "fr")), ("fr", ("fr", "fr")), ("fr_CA", ("fr", "fr")),
    ("deu", ("de", "de")), ("ja", ("jp", "ja")), ("jpn", ("jp", "ja")),
    ("eng", ("us", "en")), ("en", ("us", "en")), (None, ("us", "en")), ("xx", ("us", "en")),
])
def test_store_for_language(lang, store):
    assert Kobo._store_for(lang) == store


def _capture_urls(monkeypatch):
    kobo = Kobo()
    seen = []

    class Resp:
        status_code = 200
        text = "<html></html>"

        def raise_for_status(self):
            pass

    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        seen.append((url, headers or {}))
        return Resp()

    monkeypatch.setattr(kobo, "_get", fake_get)
    return kobo, seen


def test_book_language_beats_an_english_ui(monkeypatch):
    kobo, seen = _capture_urls(monkeypatch)
    kobo.search("Le Petit Prince", locale="en", book_language="fra")
    search = [u for u, _ in seen if "/search?" in u]
    assert search[0].startswith("https://www.kobo.com/fr/fr/search")
    assert seen[-1][1]["accept-language"].startswith("fr-FR")


def test_english_book_keeps_the_ui_locale_store(monkeypatch):
    kobo, seen = _capture_urls(monkeypatch)
    kobo.search("Dune", locale="de", book_language="eng")
    search = [u for u, _ in seen if "/search?" in u]
    assert search[0].startswith("https://www.kobo.com/de/de/search")


def test_only_providers_that_take_a_language_get_it():
    class Old:
        def search(self, query, generic_cover="", locale="en"):
            return []

    assert language_kwargs(Kobo(), "fra") == {"book_language": "fra"}
    assert language_kwargs(Old(), "fra") == {}
    assert language_kwargs(Kobo(), None) == {}


@pytest.mark.parametrize("query, encoded", [
    ("A última batalha", "A+%C3%BAltima+batalha"),  # Kobo answers 400 to raw accents
    ("Tom & Jerry #1", "Tom+%26+Jerry+%231"),       # would end the query early
    ("変身", "%E5%A4%89%E8%BA%AB"),
])
def test_the_query_is_encoded_for_the_url(monkeypatch, query, encoded):
    kobo, seen = _capture_urls(monkeypatch)
    kobo.search(query, locale="pt")
    assert [u for u, _ in seen if "/search?" in u] == [
        f"https://www.kobo.com/pt/pt/search?query={encoded}&fcmedia=Book"]


def _added_store(monkeypatch, store):
    from cps.metadata_provider import kobo as module
    monkeypatch.setattr(module, "get_stores", lambda: [store])
    (cls,) = module.extra_providers()
    return cls()


def test_an_added_store_ignores_the_language(monkeypatch):
    kobo = _added_store(monkeypatch, "br")
    assert (kobo.__id__, kobo.__name__) == ("kobo_br", "Kobo Brazil")
    detail = '<h1 data-testid="title">A última batalha</h1><a href="/br/pt/author/x">C. S. Lewis</a><div data-testid="synopsis">O fim de Nárnia.</div>'
    seen = []

    class Resp:
        status_code = 200

        def __init__(self, text):
            self.text = text

        def raise_for_status(self):
            pass

    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        seen.append((url, headers or {}))
        return Resp(detail if "/ebook/" in url else '<a href="/br/pt/ebook/a-ultima-batalha">x</a>')

    monkeypatch.setattr(kobo, "_get", fake_get)
    (book,) = kobo.search("A última batalha", locale="en", book_language="fra")
    assert [u for u, _ in seen[1:]] == [
        "https://www.kobo.com/br/pt/search?query=A+%C3%BAltima+batalha&fcmedia=Book",
        "https://www.kobo.com/br/pt/ebook/a-ultima-batalha"]
    assert all(h["accept-language"].startswith("pt-BR") for _, h in seen)
    assert (book.source.id, book.source.description) == ("kobo_br", "Kobo Brazil")


def test_a_blocked_store_does_not_fall_back_to_another_one(monkeypatch):
    kobo = _added_store(monkeypatch, "br")
    seen = []

    class Blocked:
        status_code = 403
        text = ""

    monkeypatch.setattr(kobo, "_get", lambda url, **kw: seen.append(url) or Blocked())
    assert kobo.search("Dune") == []
    assert [u for u in seen if "/search?" in u] == ["https://www.kobo.com/br/pt/search?query=Dune&fcmedia=Book"]


@pytest.mark.parametrize("label, is_book", [
    ("Book 3 -", True), ("Livro 1 -", True), ("Libro 2 -", True), ("Buch 4 -", True), ("Livre 5 -", True),
    ("Livre audio 5 -", False), ("Audiobook 3 -", False), ("Audiolivro 1 -", False), ("Hörbuch 4 -", False),
])
def test_series_numbers_are_read_in_each_language(label, is_book):
    assert bool(Kobo.BOOK_DT_PREFIX_RE.search(label)) is is_book


class _Page:
    def __init__(self, status_code=200, text="", headers=None):
        self.status_code, self.text, self.headers = status_code, text, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


_CHALLENGE = _Page(403, "<title>Challenged | Kobo.com</title>", {"cf-mitigated": "challenge"})
_RESULTS = _Page(text='<a href="/us/en/ebook/dune">Dune</a>')


@pytest.mark.parametrize("search, detail, reason", [
    (_CHALLENGE, None, "blocked"),
    (_Page(403, "<script>window._cf_chl_opt = {}</script>"), None, "blocked"),
    (_RESULTS, _CHALLENGE, "blocked"),             # the check came up between the two pages
    (_Page(403, "Forbidden"), None, "HTTP 403"),
    (_Page(503), None, "HTTP 503"),
    (_Page(text="<html></html>"), None, None),     # answered: no such book
])
def test_a_search_without_an_answer_says_why(monkeypatch, search, detail, reason):
    from cps.services import lookups
    kobo = Kobo()
    monkeypatch.setattr(kobo, "_get", lambda url, **kw: detail if "/ebook/" in url else search)
    out = lookups.run_lookups([("kobo", lambda: kobo.search("Dune"))], deadline=10)
    assert out.done == {"kobo": []} and not out.failed
    assert out.refused.get("kobo") == (lookups.BLOCKED if reason == "blocked" else reason)
    assert out.answered("kobo") is (reason is None)
