# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Amazon stores: each store added in Settings > Metadata is a provider of its own."""

import json
import sqlite3

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def stores(admin_client):
    before = admin_client.get("/api/v1/cwa/settings").get_json()["settings"]
    yield admin_client
    admin_client.patch("/api/v1/cwa/settings", json={"metadata_amazon_stores": before["metadata_amazon_stores"]})


def _ids():
    from cps import search_metadata
    return {c.__id__: c for c in search_metadata.cl}


def test_every_store_is_its_own_provider_and_none_is_special(stores):
    resp = stores.patch("/api/v1/cwa/settings", json={"metadata_amazon_stores": "co.uk de co.uk it"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    listed = {p["id"]: p["name"] for p in resp.get_json()["metadata_providers"]}
    assert {k: v for k, v in listed.items() if k.startswith("amazon")} == {
        "amazon_co_uk": "Amazon.co.uk", "amazon_de": "Amazon.de", "amazon_it": "Amazon.it"}
    assert _ids()["amazon_de"].store == "de"
    names = {p["id"] for p in stores.get("/api/v1/metadata/providers").get_json()["providers"]}
    assert {"amazon_co_uk", "amazon_de", "amazon_it"} <= names and "amazon" not in names

    resp = stores.patch("/api/v1/cwa/settings", json={"metadata_amazon_stores": "it"})
    listed = {p["id"] for p in resp.get_json()["metadata_providers"]}
    assert "amazon_de" not in listed and "amazon_it" in listed and "amazon_de" not in _ids()

    resp = stores.patch("/api/v1/cwa/settings", json={"metadata_amazon_stores": ""})
    assert not [p for p in resp.get_json()["metadata_providers"] if p["id"].startswith("amazon")]


@pytest.mark.parametrize("value, fragment", [("de nope", "unknown Amazon store nope"),
                                             ("de,it", "separate stores with spaces")])
def test_bad_store_lists_are_refused(stores, value, fragment):
    resp = stores.patch("/api/v1/cwa/settings", json={"metadata_amazon_stores": value})
    assert resp.status_code == 400 and fragment in resp.get_data(as_text=True)


def test_upgrade_keeps_the_chosen_store_and_its_place(tmp_path):
    """A 4.x cwa.db chose one store for the "amazon" provider: it becomes amazon_<store>."""
    from scripts.cwa_db import CWA_DB
    db = CWA_DB.__new__(CWA_DB)
    db.con = sqlite3.connect(tmp_path / "cwa.db")
    db.cur = db.con.cursor()
    db.cur.execute("CREATE TABLE cwa_settings (metadata_amazon_domain TEXT, metadata_provider_hierarchy TEXT,"
                   " metadata_providers_enabled TEXT, metadata_amazon_stores TEXT)")
    db.cur.execute("INSERT INTO cwa_settings VALUES ('co.uk', '[\"google\",\"amazon\",\"ibdb\"]',"
                   " '{\"amazon\": false}', 'com')")
    db.migrate_amazon_store()
    stores_, order, enabled = db.cur.execute(
        "SELECT metadata_amazon_stores, metadata_provider_hierarchy, metadata_providers_enabled FROM cwa_settings").fetchone()
    assert stores_ == "co.uk"
    assert json.loads(order) == ["google", "amazon_co_uk", "ibdb"]
    assert json.loads(enabled) == {"amazon_co_uk": False}


def test_upgrade_turns_amazon_fr_into_a_store(api_app, tmp_path, monkeypatch):
    from cps.services import community_providers as cp
    monkeypatch.setenv("CWA_METADATA_PROVIDERS_DIR", str(tmp_path))
    added = []
    monkeypatch.setattr(cp, "_add_amazon_store", added.append)
    monkeypatch.setattr(cp, "install", lambda pid: pytest.fail("amazon_fr must not be installed"))
    result = cp.migrate_moved_builtins({"metadata_provider_hierarchy": '["amazon_fr","google"]'}, [], {})
    assert added == ["fr"] and result["done"] and result["installed"] == []
