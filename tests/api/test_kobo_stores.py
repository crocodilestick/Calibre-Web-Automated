# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Kobo stores: each store added in Settings > Metadata is a provider of its own, next to
the Kobo provider that picks a store by language."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
URL = "/api/v1/cwa/settings"


@pytest.fixture
def client(admin_client):
    before = admin_client.get(URL).get_json()["settings"]
    yield admin_client
    admin_client.patch(URL, json={k: before[k] for k in ("metadata_kobo_stores", "metadata_amazon_stores")})


def _kobo(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {p["id"]: p["name"] for p in resp.get_json()["metadata_providers"] if p["id"].startswith("kobo")}


def test_none_are_added_by_default(client):
    data = client.get(URL)
    assert data.get_json()["settings"]["metadata_kobo_stores"] == ""
    assert _kobo(data) == {"kobo": "Kobo"}


def test_added_stores_join_the_provider_that_follows_the_language(client):
    from cps import search_metadata
    assert _kobo(client.patch(URL, json={"metadata_kobo_stores": "br ca-fr"})) == {
        "kobo": "Kobo", "kobo_br": "Kobo Brazil", "kobo_ca_fr": "Kobo Canada (French)"}
    assert {c.__id__: c.store for c in search_metadata.cl if c.__id__.startswith("kobo")} == {
        "kobo": None, "kobo_br": "br", "kobo_ca_fr": "ca-fr"}
    # saving something else keeps them
    assert "kobo_br" in _kobo(client.patch(URL, json={"metadata_amazon_stores": "de"}))
    assert _kobo(client.patch(URL, json={"metadata_kobo_stores": ""})) == {"kobo": "Kobo"}


@pytest.mark.parametrize("value, fragment", [("br nope", "unknown Kobo store nope"),
                                             ("br,de", "separate stores with spaces")])
def test_bad_store_lists_are_refused(client, value, fragment):
    resp = client.patch(URL, json={"metadata_kobo_stores": value})
    assert resp.status_code == 400 and fragment in resp.get_data(as_text=True)


def test_the_web_app_offers_the_same_stores():
    from cps.metadata_provider.amazon import AMAZON_DOMAINS
    from cps.metadata_provider.kobo import KOBO_STORES
    text = (Path(__file__).parents[2] / "frontend/src/lib/cwa-settings.ts").read_text(encoding="utf-8")
    amazon = re.search(r"AMAZON_DOMAINS = \[(.*?)\]", text, re.S).group(1)
    kobo = re.search(r"KOBO_STORES: Record<string, string> = \{(.*?)\}", text, re.S).group(1)
    assert re.findall(r"'(.*?)'", amazon) == list(AMAZON_DOMAINS)
    assert re.findall(r"'?([a-z-]+)'?: '(.*?)'", kobo) == [(k, v[2]) for k, v in KOBO_STORES.items()]
