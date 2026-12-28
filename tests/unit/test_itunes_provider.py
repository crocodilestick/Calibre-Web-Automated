# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Apple Books provider (iTunes Search API): parsing, store choice, the ISBN check
that drops the unrelated book Apple returns for print ISBNs, and the shared rate
limit that keeps bulk fetches from getting the server's IP refused."""

import pytest

from cps.services.lookups import language_kwargs
from cps.metadata_provider import itunes as itunes_mod
from cps.services import lookups
from cps.metadata_provider.itunes import ITunes, _Budget, _clean_description, _split_authors

pytestmark = pytest.mark.unit

PHM = {
    "kind": "ebook", "trackId": 1526997052, "trackName": "Project Hail Mary",
    "artistName": "Andy Weir", "releaseDate": "2021-05-04T07:00:00Z",
    "genres": ["Adventure Sci-Fi", "Books", "Science Fiction"], "averageUserRating": 4.5,
    "trackViewUrl": "https://books.apple.com/us/book/project-hail-mary/id1526997052?uo=4",
    "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/Publication211/v4/13/fb/63/"
                     "13fb6355/9780593135211.d.jpg/100x100bb.jpg",
    "description": '<b>A lone astronaut</b><br /><br /><script>x()</script><p style="x">must save</p>',
}
UNRELATED = dict(PHM, trackId=1550299566, trackName="The Hill We Climb", artistName="Amanda Gorman",
                 artworkUrl100="https://is1-ssl.mzstatic.com/image/thumb/Publication114/v4/0c/5e/f2/"
                               "0c5e/9780593465288.d.jpg/100x100bb.jpg")


class FakeResponse:
    def __init__(self, status_code=200, results=None):
        self.status_code = status_code
        self._results = results or []

    def json(self):
        return {"resultCount": len(self._results), "results": self._results}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(ITunes, "budget", _Budget(per_minute=100, min_gap=0, pause=300))
    monkeypatch.setattr(ITunes, "_cache", type(ITunes._cache)())
    monkeypatch.setattr(ITunes, "setting", lambda self, key: "auto")


def record(monkeypatch, *responses):
    calls = []
    queue = list(responses)

    def fake_get(url, params=None, timeout=None):
        calls.append({"url": url, "params": dict(params or {})})
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(ITunes.session, "get", fake_get)
    return calls


def test_parses_a_search_result(monkeypatch):
    calls = record(monkeypatch, FakeResponse(results=[PHM]))
    [rec] = ITunes().search("Project Hail Mary Andy Weir", "generic.svg", "en")
    assert calls[0]["url"] == ITunes.SEARCH_URL
    assert calls[0]["params"]["media"] == "ebook" and calls[0]["params"]["country"] == "us"
    assert rec.title == "Project Hail Mary" and rec.authors == ["Andy Weir"]
    assert rec.url == "https://books.apple.com/us/book/project-hail-mary/id1526997052"
    assert rec.cover.endswith("/9780593135211.d.jpg/3000x3000bb.jpg")
    assert rec.identifiers == {"itunes": "1526997052", "isbn": "9780593135211"}
    assert rec.publishedDate == "2021-05-04"
    assert rec.tags == ["Adventure Sci-Fi", "Science Fiction"]
    assert rec.rating == 4
    assert rec.source.id == "itunes"
    assert "<script>" not in rec.description and "style" not in rec.description
    assert rec.description.startswith("<b>A lone astronaut</b><br><br>")


def test_store_follows_book_language(monkeypatch):
    calls = record(monkeypatch, FakeResponse(results=[]))
    ITunes().search("L'Étranger Albert Camus", "", "en", book_language="fra")
    ITunes().search("Der Vorleser", "", "de")
    assert [c["params"]["country"] for c in calls] == ["fr", "de"]


def test_pinned_store_wins(monkeypatch):
    monkeypatch.setattr(ITunes, "setting", lambda self, key: "gb")
    calls = record(monkeypatch, FakeResponse(results=[]))
    ITunes().search("Dune", "", "en", book_language="fra")
    assert calls[0]["params"]["country"] == "gb"


def test_search_takes_book_language():
    assert language_kwargs(ITunes(), "fra") == {"book_language": "fra"}


def test_isbn_lookup_keeps_matching_book(monkeypatch):
    calls = record(monkeypatch, FakeResponse(results=[PHM]))
    [rec] = ITunes().search("isbn:978-0-593-13521-1", "", "en")
    assert calls[0]["url"] == ITunes.LOOKUP_URL and calls[0]["params"]["isbn"] == "9780593135211"
    assert rec.title == "Project Hail Mary"


def test_isbn_lookup_drops_unrelated_book(monkeypatch):
    # Apple answers a print ISBN it doesn't sell with some other book.
    record(monkeypatch, FakeResponse(results=[UNRELATED]))
    assert ITunes().search("9780593135204", "", "en") == []


def test_isbn10_is_checked_as_isbn13(monkeypatch):
    record(monkeypatch, FakeResponse(results=[PHM]))
    assert ITunes()._cover_isbn(PHM) == "9780593135211"
    assert itunes_mod._isbn13("0593135210") == "9780593135211"


def test_isbn_falls_back_to_us_store(monkeypatch):
    calls = record(monkeypatch, FakeResponse(results=[]), FakeResponse(results=[PHM]))
    [rec] = ITunes().search("9780593135211", "", "de")
    assert [c["params"]["country"] for c in calls] == ["de", "us"]
    assert rec.title == "Project Hail Mary"


def test_refusal_pauses_provider(monkeypatch):
    calls = record(monkeypatch, FakeResponse(status_code=403))
    assert ITunes().search("Dune", "", "en") == []
    assert ITunes().search("Emma", "", "en") == []
    assert len(calls) == 1


def test_answers_are_cached(monkeypatch):
    calls = record(monkeypatch, FakeResponse(results=[PHM]))
    ITunes().search("Project Hail Mary", "", "en")
    ITunes().search("Project Hail Mary", "", "en")
    assert len(calls) == 1


def test_budget_spaces_and_caps_calls(monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(itunes_mod.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(itunes_mod.time, "sleep", lambda s: clock.__setitem__("now", clock["now"] + s))
    budget = _Budget(per_minute=3, min_gap=2.0)
    assert budget.acquire(10) and budget.acquire(10) and budget.acquire(10)
    assert clock["now"] == 1004.0
    # The window is full until the first call is a minute old: too long to wait.
    assert not budget.acquire(10)
    assert budget.acquire(60)
    assert clock["now"] >= 1060.0


def test_skips_when_no_slot_soon(monkeypatch):
    monkeypatch.setattr(ITunes, "budget", _Budget(per_minute=1, min_gap=0))
    monkeypatch.setattr(ITunes, "MAX_WAIT", 0.0)
    calls = record(monkeypatch, FakeResponse(results=[PHM]))
    ITunes().search("Dune", "", "en")
    assert ITunes().search("Emma", "", "en") == []
    assert len(calls) == 1
    # Automatic fetching tries again later instead of noting "no match".
    outcome = lookups.run_lookups([("itunes", lambda: ITunes().search("Emma", "", "en"))])
    assert outcome.done["itunes"] == [] and not outcome.answered("itunes")


def test_inactive_provider_does_nothing(monkeypatch):
    calls = record(monkeypatch, FakeResponse(results=[PHM]))
    p = ITunes()
    p.set_status(False)
    assert p.search("Dune") == []
    assert calls == []


def test_split_authors():
    assert _split_authors("Douglas Preston & Lincoln Child") == ["Douglas Preston", "Lincoln Child"]
    assert _split_authors("A, B & C") == ["A", "B", "C"]
    assert _split_authors(None) == []


def test_clean_description_keeps_basic_markup():
    assert _clean_description('<i>x</i><a href="y">z</a>') == "<i>x</i>z"
