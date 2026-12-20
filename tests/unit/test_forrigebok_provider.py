# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import pytest
import requests

from cps.metadata_provider import forrigebok
from cps.metadata_provider.forrigebok import ForrigeBok

pytestmark = pytest.mark.unit

SNOMANNEN_WORK = {
    "id": "1229429",
    "simplifiedPresentationMetadata": {
        "title": "Snømannen",
        "subtitle": None,
        "authors": ["Jo Nesbø"],
        "description": "Det er november og årets første snø har falt i Oslo.",
        "coverImage": "https://media.aja.bs.no/work-cover/thumbnail.jpg",
        "genre": ["Krim", "Romaner"],
        "about": ["Oslo", "Harry Hole (fiktiv person)", "Krim"],
        "originalYear": "2007",
    },
    "publications": [
        {
            "id": "0520835",
            "isbn": "9788203362446",
            "title": "Snømannen",
            "subtitle": None,
            "coverImage": "https://media.aja.bs.no/edition-cover/thumbnail.jpg",
            "datePublished": "2017",
            "language": "Norsk (bokmål)",
            "type": "bok",
        },
        {
            "id": "0600001",
            "isbn": "9780099520276",
            "title": "The snowman",
            "subtitle": None,
            "coverImage": None,
            "datePublished": "2010",
            "language": "engelsk",
            "type": "bok",
        },
    ],
    "appealTerms": [],
}


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload if payload is not None else {"total": 0, "works": []}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error", response=self)

    def json(self):
        return self.payload


@pytest.fixture
def contact_email(monkeypatch):
    monkeypatch.setenv("FORRIGEBOK_CONTACT_EMAIL", "books@example.org")


def record_requests(monkeypatch, response):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append({"url": url, "params": params, "headers": headers})
        return response

    monkeypatch.setattr(forrigebok.requests, "get", fake_get)
    return calls


def test_search_without_contact_email_skips_the_request(monkeypatch):
    monkeypatch.delenv("FORRIGEBOK_CONTACT_EMAIL", raising=False)
    calls = record_requests(monkeypatch, FakeResponse())

    assert ForrigeBok().search("Snømannen") == []
    assert calls == []


def test_search_sends_client_identifier_with_stripped_email(monkeypatch):
    monkeypatch.setenv("FORRIGEBOK_CONTACT_EMAIL", "books@example.org\n")
    calls = record_requests(monkeypatch, FakeResponse())

    ForrigeBok().search("Snømannen")

    assert calls[0]["headers"] == {"client-identifier": "Calibre-Web Automated (books@example.org)"}


def test_search_by_title_sends_truncated_query(monkeypatch, contact_email):
    calls = record_requests(monkeypatch, FakeResponse())
    long_query = "Jo Nesbø " + "x" * 60

    ForrigeBok().search(long_query)

    assert calls[0]["params"] == {"query": long_query[:50]}


@pytest.mark.parametrize(
    "query, expected_isbn",
    [
        ("9788203362446", "9788203362446"),
        ("978-82-03-36244-6", "9788203362446"),
        ("82 03 36244 x", "820336244X"),
    ],
)
def test_search_by_isbn_sends_isbn_parameter(monkeypatch, contact_email, query, expected_isbn):
    calls = record_requests(monkeypatch, FakeResponse())

    ForrigeBok().search(query)

    assert calls[0]["params"] == {"isbn": expected_isbn}


def test_search_by_title_returns_work_metadata_without_edition_details(monkeypatch, contact_email):
    record_requests(monkeypatch, FakeResponse(payload={"total": 1, "works": [SNOMANNEN_WORK]}))

    [match] = ForrigeBok().search("Snømannen")

    assert match.id == "1229429"
    assert match.title == "Snømannen"
    assert match.authors == ["Jo Nesbø"]
    assert match.url == "https://nestebok.no/verk/1229429"
    assert match.description == "Det er november og årets første snø har falt i Oslo."
    assert match.cover == "https://media.aja.bs.no/work-cover/thumbnail.jpg"
    assert match.tags == ["Krim", "Romaner", "Oslo", "Harry Hole (fiktiv person)"]
    assert match.publishedDate == "2007-01-01"
    assert match.identifiers == {"forrigebok": "1229429"}
    assert match.languages == []
    assert match.source.id == "forrigebok"


def test_search_by_isbn_adds_matching_edition_details(monkeypatch, contact_email):
    record_requests(monkeypatch, FakeResponse(payload={"total": 1, "works": [SNOMANNEN_WORK]}))

    [match] = ForrigeBok().search("978-82-03-36244-6")

    assert match.identifiers == {"forrigebok": "1229429", "isbn": "9788203362446"}
    assert match.languages == ["Norwegian Bokmål"]
    assert match.cover == "https://media.aja.bs.no/edition-cover/thumbnail.jpg"
    assert match.publishedDate == "2017-01-01"


def test_search_by_isbn_keeps_original_year_when_edition_year_is_not_plain(monkeypatch, contact_email):
    work = {
        "id": "44",
        "simplifiedPresentationMetadata": {"title": "Diktsamling", "originalYear": "1999"},
        "publications": [{"isbn": "9788200000002", "datePublished": "© 2019"}],
    }
    record_requests(monkeypatch, FakeResponse(payload={"total": 1, "works": [work]}))

    [match] = ForrigeBok().search("9788200000002")

    assert match.publishedDate == "1999-01-01"


def test_search_by_isbn_keeps_work_cover_when_edition_has_none(monkeypatch, contact_email):
    record_requests(monkeypatch, FakeResponse(payload={"total": 1, "works": [SNOMANNEN_WORK]}))

    [match] = ForrigeBok().search("9780099520276")

    assert match.languages == ["English"]
    assert match.cover == "https://media.aja.bs.no/work-cover/thumbnail.jpg"


def test_missing_cover_and_year_fall_back_to_defaults(monkeypatch, contact_email):
    work = {
        "id": "42",
        "simplifiedPresentationMetadata": {"title": "Uten omslag", "authors": None, "originalYear": None},
        "publications": [],
    }
    record_requests(monkeypatch, FakeResponse(payload={"total": 1, "works": [work]}))

    [match] = ForrigeBok().search("Uten omslag", generic_cover="generic.svg")

    assert match.cover == "generic.svg"
    assert match.authors == []
    assert match.tags == []
    assert match.publishedDate == ""


def test_unknown_language_name_gives_no_language(monkeypatch, contact_email):
    work = {
        "id": "43",
        "simplifiedPresentationMetadata": {"title": "Bildebok"},
        "publications": [{"isbn": "9788200000001", "language": "uten språklig innhold"}],
    }
    record_requests(monkeypatch, FakeResponse(payload={"total": 1, "works": [work]}))

    [match] = ForrigeBok().search("9788200000001")

    assert match.languages == []


@pytest.mark.parametrize("status_code", [403, 500])
def test_http_error_returns_empty_list(monkeypatch, contact_email, status_code):
    record_requests(monkeypatch, FakeResponse(status_code=status_code))

    assert ForrigeBok().search("Snømannen") == []


def test_network_error_returns_empty_list(monkeypatch, contact_email):
    def fail(*args, **kwargs):
        raise requests.ConnectionError("connection refused")

    monkeypatch.setattr(forrigebok.requests, "get", fail)

    assert ForrigeBok().search("Snømannen") == []


def test_inactive_provider_returns_empty_list(monkeypatch, contact_email):
    calls = record_requests(monkeypatch, FakeResponse())
    provider = ForrigeBok()
    provider.set_status(False)

    assert provider.search("Snømannen") == []
    assert calls == []
