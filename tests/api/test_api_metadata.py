# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1 online metadata lookup. Providers are faked; no network is touched."""

import pytest


class _FakeProvider:
    def __init__(self, pid, name, records=None, fail=False):
        self.__id__ = pid
        self.__name__ = name
        self.records = records or []
        self.fail = fail
        self.calls = []

    def search(self, query, generic_cover="", locale="en"):
        self.calls.append(query)
        if self.fail:
            raise RuntimeError("boom")
        return self.records


def _record(title, source_id, **extra):
    from cps.services.Metadata import MetaRecord, MetaSourceInfo
    return MetaRecord(id="x1", title=title, authors=["Frank Herbert"], url="https://example.test/b",
                      source=MetaSourceInfo(id=source_id, description=source_id.title(), link="https://example.test"),
                      **extra)


@pytest.fixture
def fake_providers(api_app, monkeypatch):
    from cps.api import metadata as api_meta
    good = _FakeProvider("alpha", "Alpha", [_record(
        "Dune", "alpha", cover="https://example.test/c.jpg", description="<p>Desert</p>", series="Dune",
        series_index=1, identifiers={"isbn": "9780441013593"}, publisher="Ace", publishedDate="1965-08-01",
        rating=4, languages=["English"], tags=["Sci-Fi", "sci-fi ", "Sci-Fi"])])
    other = _FakeProvider("beta", "Beta", [_record("Dune (Beta)", "beta")])
    broken = _FakeProvider("gamma", "Gamma", fail=True)
    provs = [good, other, broken]
    monkeypatch.setattr(api_meta, "_providers", lambda: provs)
    monkeypatch.setattr(api_meta, "_global_enabled", lambda: {})
    yield {p.__id__: p for p in provs}
    from cps import ub
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    settings = dict(admin.view_settings or {})
    settings.pop("metadata", None)
    admin.view_settings = settings
    ub.session.commit()


@pytest.mark.unit
class TestMetadataApi:
    def test_requires_login(self, client, fake_providers):
        assert client.get("/api/v1/metadata/providers").status_code == 401

    def test_requires_edit_role(self, reader_client, fake_providers):
        assert reader_client.get("/api/v1/metadata/providers").status_code == 403
        assert reader_client.post("/api/v1/metadata/search", json={"query": "dune"}).status_code == 403

    def test_list_providers(self, admin_client, fake_providers):
        resp = admin_client.get("/api/v1/metadata/providers")
        assert resp.status_code == 200
        body = resp.get_json()["providers"]
        assert [p["id"] for p in body] == ["alpha", "beta", "gamma"]
        assert all(p["active"] and p["globally_enabled"] for p in body)
        assert body[0]["name"] == "Alpha"

    def test_search_normalizes_and_survives_failures(self, admin_client, fake_providers):
        resp = admin_client.post("/api/v1/metadata/search", json={"query": "Dune Herbert"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["failed"] == ["gamma"] and body["blocked"] == []
        assert sorted(r["provider"] for r in body["results"]) == ["alpha", "beta"]
        dune = next(r for r in body["results"] if r["provider"] == "alpha")
        assert dune["title"] == "Dune"
        assert dune["authors"] == ["Frank Herbert"]
        assert dune["cover_url"] == "https://example.test/c.jpg"
        assert dune["series"] == "Dune" and dune["series_index"] == 1
        assert dune["identifiers"] == {"isbn": "9780441013593"}
        assert dune["publisher"] == "Ace" and dune["publishedDate"] == "1965-08-01"
        assert dune["rating"] == 4 and dune["tags"] == ["Sci-Fi"]  # repeats are dropped
        assert dune["languages"] == ["eng"]
        assert dune["source"]["id"] == "alpha"
        beta = next(r for r in body["results"] if r["provider"] == "beta")
        assert beta["cover_url"] is None  # the generic placeholder is dropped
        assert fake_providers["alpha"].calls == ["Dune Herbert"]

    def test_a_provider_without_an_answer_is_not_no_match(self, admin_client, fake_providers, monkeypatch):
        """Google over its limit or Hardcover with a bad token: an empty list and a reason."""
        fake_providers["beta"].records = []
        fake_providers["beta"].last_error = "HTTP 401"
        body = admin_client.post("/api/v1/metadata/search", json={"query": "dune"}).get_json()
        assert "beta" in body["failed"] and "alpha" not in body["failed"]

    def test_names_the_edit_page_can_save(self, admin_client, fake_providers):
        from cps.api.metadata import _distinct
        assert _distinct(["Fiction, General", "general"], ",") == ["Fiction", "General"]
        assert _distinct(["Ann Writer & Bob Writer", None], "&") == ["Ann Writer", "Bob Writer"]

    def test_a_blocked_provider_is_reported(self, admin_client, fake_providers, monkeypatch):
        from cps.services import lookups
        monkeypatch.setattr(fake_providers["beta"], "search", lambda *a, **k: lookups.gave_no_answer(lookups.BLOCKED) or [])
        body = admin_client.post("/api/v1/metadata/search", json={"query": "dune"}).get_json()
        assert body["blocked"] == ["beta"] and "beta" not in body["failed"]
        assert body["results"], "the other providers still answer"

    def test_search_validation(self, admin_client, fake_providers):
        assert admin_client.post("/api/v1/metadata/search", json={}).status_code == 400
        assert admin_client.post("/api/v1/metadata/search", json={"query": "  "}).status_code == 400
        assert admin_client.post("/api/v1/metadata/search",
                                 json={"query": "x", "providers": "alpha"}).status_code == 400

    def test_search_explicit_providers(self, admin_client, fake_providers):
        body = admin_client.post("/api/v1/metadata/search", json={"query": "dune", "providers": ["beta"]}).get_json()
        assert body["providers"] == ["beta"]
        assert [r["provider"] for r in body["results"]] == ["beta"]
        assert fake_providers["alpha"].calls == []

    def test_toggle_provider_persists_and_filters_search(self, admin_client, fake_providers):
        resp = admin_client.patch("/api/v1/metadata/providers/alpha", json={"active": False})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["active"] is False
        listed = {p["id"]: p["active"] for p in admin_client.get("/api/v1/metadata/providers").get_json()["providers"]}
        assert listed == {"alpha": False, "beta": True, "gamma": True}
        body = admin_client.post("/api/v1/metadata/search", json={"query": "dune"}).get_json()
        assert "alpha" not in body["providers"]
        assert fake_providers["alpha"].calls == []

    def test_toggle_validation(self, admin_client, fake_providers):
        assert admin_client.patch("/api/v1/metadata/providers/nope", json={"active": True}).status_code == 404
        assert admin_client.patch("/api/v1/metadata/providers/alpha", json={"active": "yes"}).status_code == 400

    def test_globally_disabled_provider_is_skipped(self, admin_client, fake_providers, monkeypatch):
        from cps.api import metadata as api_meta
        monkeypatch.setattr(api_meta, "_global_enabled", lambda: {"beta": False})
        listed = {p["id"]: p["globally_enabled"]
                  for p in admin_client.get("/api/v1/metadata/providers").get_json()["providers"]}
        assert listed["beta"] is False
        body = admin_client.post("/api/v1/metadata/search", json={"query": "dune", "providers": ["beta"]}).get_json()
        assert body["providers"] == [] and body["results"] == []
