# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import json

import pytest

from cps.metadata_provider.bokkilden import Bokkilden
from cps.services.bookshop_metadata import isbn10_to_isbn13

pytestmark = pytest.mark.unit

# Trimmed from real produktinfo.json responses. One person gives an object, several give a list.
SNOMANNEN_PRODUCT = {
    "status": "OK",
    "melding": "OK",
    "produktId": 14878540,
    "harProduktbilde": True,
    "produktdetaljer": {
        "bokpost": {
            "produktId": "14878540",
            "isbn": "9788203362446",
            "tittel": {"urlencoded": "Sn%C3%B8mannen", "content": "Snømannen"},
            "aktor": {"rolle": "Forfatter", "navn": "Jo Nesbø", "biografi": "<p>Jo Nesbø er ...</p>"},
            "forlag": "Aschehoug",
            "spraak": "Bokmål",
            "utgivelsesaar": "2017",
            "snittrating": "4.3",
            "produktbeskrivelse": "Førstebetjent Harry Hole har mottatt et anonymt brev.",
            "serie": {
                "serietittel": {"urlencoded": "Harry+Hole", "content": "Harry Hole"},
                "serienummer": "7",
                "serieId": "20001012105825_fridef",
            },
            "thema": [
                {"themaKode": "FH", "content": "Thrillere"},
                {"themaKode": "FFP", "content": "Krim: politi"},
                {"themaKode": "1DNN-NO-XS", "content": "Oslo"},
            ],
            "produktUrl": "/thrillere/snoemannen-jo-nesboe/produkt.do?produktId=14878540",
        }
    },
}

TVUNGET_PRODUCT = {
    "status": "OK",
    "melding": "OK",
    "produktId": 229498762,
    "harProduktbilde": True,
    "produktdetaljer": {
        "bokpost": {
            "produktId": "229498762",
            "isbn": "9788205631724",
            "tittel": {"urlencoded": "Tvunget+til+taushet", "content": "Tvunget til taushet"},
            "aktor": [
                {"rolle": "Forfatter", "navn": "Camilla Läckberg"},
                {"rolle": "Forfatter", "navn": "Anna Bågstam"},
                {"rolle": "Oversetter", "navn": "Lars Nygaard"},
            ],
            "forlag": "Gyldendal",
            "spraak": "Bokmål",
            "utgivelsesaar": "2026",
            "snittrating": "5.0",
            "produktbeskrivelse": "<p>Når Pauline Ek vender tilbake til jobben ...</p>",
            "serie": {
                "serietittel": {"urlencoded": "Spesialenheten", "content": "Spesialenheten"},
                "serienummer": "1",
                "serieId": "20260821115634344",
            },
            "thema": [
                {"themaKode": "FFS", "content": "Krim med kvinnelige hovedpersoner"},
                {"themaKode": "1DNS-SE-AA", "content": "Stockholm"},
                {"themaKode": "5AG", "content": "Interessealder: fra ca. 6 år"},
            ],
            "produktUrl": "/krim-med-kvinnelige-hovedpersoner/tvunget-til-taushet-camilla-laeckberg/produkt.do?produktId=229498762",
        }
    },
}

MINIMAL_PRODUCT = {
    "status": "OK",
    "produktId": 1,
    "harProduktbilde": False,
    "produktdetaljer": {
        "bokpost": {
            "produktId": "1",
            "isbn": "9788200000002",
            "tittel": {"content": "Uten detaljer"},
            "produktUrl": "/boeker/uten-detaljer/produkt.do?produktId=1",
        }
    },
}

NOT_FOUND = {
    "status": "feilet",
    "feilkode": 1000,
    "melding": "java.lang.IllegalStateException: Produkt med ISBN 9788205999999 var null.",
}


def search_result(*product_ids):
    hits = []
    for product_id in product_ids:
        hits.append({"produktId": product_id, "isbn": "", "tittel": "", "produkttype": "Bok"})
    return {"status": "OK", "sokeresultat": hits, "sokeresultat_antall": len(hits)}


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeBookshop:
    """Answers search and product calls from canned payloads and records what was asked."""

    def __init__(self, search=None, products=None):
        self.search = search
        self.products = products or {}
        self.calls = []

    def _answer(self, url, params):
        body = json.loads(params["json"])
        self.calls.append((url.rsplit("/", 1)[-1], body))
        if url == Bokkilden.SEARCH_URL:
            payload = self.search
        else:
            key = body.get("isbn") or body.get("produktId")
            payload = self.products.get(key)
        if payload is None:
            return None
        return FakeResponse(payload)

    def get_search(self, url, params):
        return self._answer(url, params)

    def get_page(self, url, params):
        return self._answer(url, params)


@pytest.fixture
def bookshop(monkeypatch):
    def install(**answers):
        fake = FakeBookshop(**answers)
        monkeypatch.setattr(Bokkilden, "bookshop", fake)
        return fake

    return install


def test_isbn10_to_isbn13():
    assert isbn10_to_isbn13("820336244X") == "9788203362446"
    assert isbn10_to_isbn13("9788203362446") == "9788203362446"


def test_search_by_isbn_fetches_the_product_directly(bookshop):
    fake = bookshop(products={"9788203362446": SNOMANNEN_PRODUCT})

    [match] = Bokkilden().search("isbn: 978-82-03-36244-6")

    assert fake.calls == [("produktinfo.json", {"butikkId": "AK", "mediumType": "W", "isbn": "9788203362446"})]
    assert match.title == "Snømannen"


def test_search_by_isbn10_asks_for_isbn13(bookshop):
    fake = bookshop(products={"9788203362446": SNOMANNEN_PRODUCT})

    Bokkilden().search("82-03-36244-x")

    assert fake.calls[0][1]["isbn"] == "9788203362446"


def test_product_with_single_author_becomes_meta_record(bookshop):
    bookshop(products={"9788203362446": SNOMANNEN_PRODUCT})

    [match] = Bokkilden().search("9788203362446")

    assert match.id == "9788203362446"
    assert match.authors == ["Jo Nesbø"]
    assert match.url == "https://www.bokkilden.no/thrillere/snoemannen-jo-nesboe/produkt.do?produktId=14878540"
    assert match.cover == "https://www.bokkilden.no/servlet/VisBildeServlet?produktId=14878540&width=1200&format=jpg"
    assert match.description == "Førstebetjent Harry Hole har mottatt et anonymt brev."
    assert match.publisher == "Aschehoug"
    assert match.publishedDate == "2017-01-01"
    assert match.rating == 4
    assert match.languages == ["Norwegian Bokmål"]
    assert (match.series, match.series_index) == ("Harry Hole", 7.0)
    assert match.tags == ["Thrillere", "Krim: politi", "Oslo"]
    assert match.identifiers == {"isbn": "9788203362446"}
    assert match.source.id == "bokkilden"


def test_translators_are_not_authors_and_qualifier_tags_are_skipped(bookshop):
    bookshop(products={"9788205631724": TVUNGET_PRODUCT})

    [match] = Bokkilden().search("9788205631724")

    assert match.authors == ["Camilla Läckberg", "Anna Bågstam"]
    assert match.tags == ["Krim med kvinnelige hovedpersoner", "Stockholm"]
    assert (match.series, match.series_index) == ("Spesialenheten", 1.0)


def test_missing_optional_fields_fall_back_to_defaults(bookshop):
    bookshop(products={"9788200000002": MINIMAL_PRODUCT})

    [match] = Bokkilden().search("9788200000002", generic_cover="generic.svg")

    assert match.title == "Uten detaljer"
    assert match.authors == []
    assert match.description == ""
    assert match.publishedDate == ""
    assert match.rating == 0
    assert match.languages == []
    assert (match.series, match.series_index) == (None, 0)
    assert match.tags == []
    assert match.cover == "generic.svg"


def test_unknown_isbn_returns_empty_list(bookshop):
    bookshop(products={"9788205999999": NOT_FOUND})

    assert Bokkilden().search("9788205999999") == []


def test_search_by_text_fetches_each_hit_in_order(bookshop):
    fake = bookshop(
        search=search_result(229498762, 14878540),
        products={229498762: TVUNGET_PRODUCT, 14878540: SNOMANNEN_PRODUCT},
    )

    matches = Bokkilden().search("  krim  ")

    assert fake.calls[0] == ("sok.json", {"butikkId": "AK", "mediumType": "W", "soketekst": "krim"})
    assert [match.title for match in matches] == ["Tvunget til taushet", "Snømannen"]


def test_search_by_text_fetches_at_most_five_products(bookshop):
    fake = bookshop(search=search_result(1, 2, 3, 4, 5, 6, 7), products={})

    Bokkilden().search("krim")

    product_calls = [call for call in fake.calls if call[0] == "produktinfo.json"]
    assert len(product_calls) == 5


def test_search_without_hits_returns_empty_list(bookshop):
    fake = bookshop(search=search_result())

    assert Bokkilden().search("zzqqxx") == []
    assert len(fake.calls) == 1


def test_network_error_returns_empty_list(bookshop):
    bookshop(search=None)

    assert Bokkilden().search("krim") == []


def test_inactive_provider_makes_no_requests(bookshop):
    fake = bookshop(products={"9788203362446": SNOMANNEN_PRODUCT})
    provider = Bokkilden()
    provider.set_status(False)

    assert provider.search("9788203362446") == []
    assert fake.calls == []
