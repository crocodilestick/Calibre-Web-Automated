# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Amazon providers against recorded pages (tests/fixtures/html), no network.

Fixtures and the cases they cover come from jgoguen's Amazon provider work
(main repo PRs #1116 and #1123)."""

from pathlib import Path
from unittest.mock import patch

import pytest

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent.parent / "fixtures" / "html"


def _html(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class _Response:
    def __init__(self, text, status=200):
        self.text = text
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.exceptions.HTTPError(f"{self.status_code}")


class _Session:
    """Answers the search URL with one page and every product link with another."""

    def __init__(self, search, detail, search_status=200):
        self.search, self.detail, self.search_status = search, detail, search_status
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, headers))
        if "/s?" in url or url.endswith("/s"):
            return _Response(self.search, self.search_status)
        return _Response(self.detail)


@pytest.fixture
def amazon(monkeypatch):
    from cps.metadata_provider import amazon as module

    def make(domain, search="amazon_search_results.html", detail="amazon_all_fields.html", status=200):
        provider = module.Amazon()
        provider.store = domain
        session = _Session(_html(search), _html(detail) if detail.endswith(".html") else detail, status)
        monkeypatch.setattr(provider, "session", session)
        return provider, session
    return make


def test_search_links_skip_non_digital_and_duplicates(amazon):
    provider, session = amazon("com")
    provider.search("elemental")
    detail_urls = [url for url, _ in session.calls[1:]]
    # tracking parameters are stripped, duplicates and non-Kindle links dropped
    assert sorted(detail_urls) == sorted(["https://www.amazon.com/ssdp/ABCDEF",
                                          "https://www.amazon.com/dp/ABCDEF",
                                          "https://www.amazon.com/dp/GHIJKL"])


def test_detail_page_is_parsed(amazon):
    provider, _ = amazon("com")
    record = provider.search("elemental")[0]
    assert record.title == "An Elemental Title"
    assert record.authors == ["Gaia Earth"]
    assert (record.series, record.series_index) == ("True Sol Planets", 3)
    assert record.rating == 4
    assert record.identifiers == {"amazon": "B0DL524V1M", "mobi-asin": "B0DL524V1M"}
    assert record.cover == "https://m.media-amazon.com/images/I/914f54v5PuL._SL1500_.jpg"
    assert "In a world with elements, there are elements!" in record.description
    assert record.url.startswith("https://www.amazon.com/")


def test_the_chosen_store_is_searched_in_its_language(amazon):
    provider, session = amazon("ca", detail="amazon_ca_all_fields.html")
    records = provider.search("elemental")
    assert records and records[0].url.startswith("https://www.amazon.ca/")
    assert session.calls[0][0] == "https://www.amazon.ca/s"
    assert session.calls[0][1]["Accept-Language"].startswith("en-CA")


def test_a_failed_search_page_gives_no_results(amazon):
    provider, _ = amazon("com", status=503)
    assert provider.search("elemental") == []


def test_pages_without_a_product_are_ignored(amazon):
    provider, _ = amazon("com", detail="<html><body><div>No product container</div></body></html>")
    assert provider.search("elemental") == []


def test_description_is_found_past_other_divs(amazon):
    """The fixture puts an unrelated div before the expander, as Amazon sometimes does."""
    provider, _ = amazon("com")
    assert "Whoops" not in provider.search("elemental")[0].description


def test_an_added_store_is_its_own_provider_on_its_own_store(amazon, monkeypatch):
    from cps.metadata_provider import amazon as module
    monkeypatch.setattr(module, "get_stores", lambda: ["ca", "de"])
    classes = module.extra_providers()
    assert [(c().__id__, c().__name__, c().store) for c in classes] == [
        ("amazon_ca", "Amazon.ca", "ca"), ("amazon_de", "Amazon.de", "de")]
    store = classes[0]()
    session = _Session(_html("amazon_search_results.html"), _html("amazon_ca_all_fields.html"))
    monkeypatch.setattr(store, "session", session)
    records = store.search("elemental")
    assert records and records[0].url.startswith("https://www.amazon.ca/")
    assert records[0].source.id == "amazon_ca"
    assert session.calls[0][1] == {"Accept-Language": module.AMAZON_DOMAINS["ca"]}


def test_store_list_setting_is_cleaned():
    from cps.metadata_provider.amazon import parse_store_list, store_provider_id
    assert parse_store_list("de  it de nope co.uk") == ["de", "it", "co.uk"]
    assert parse_store_list(["fr", "es"]) == ["fr", "es"]  # a stored value split on commas
    assert parse_store_list("") == []
    assert store_provider_id("co.uk") == "amazon_co_uk"
