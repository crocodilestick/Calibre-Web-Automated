# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings a metadata provider declares (the wrench in Settings > Metadata)."""

import json
import os
import shutil

import pytest

pytestmark = pytest.mark.unit

PROVIDER = '''
from cps.services.Metadata import Metadata


class Fjord(Metadata):
    __name__ = "Fjord Books"
    __id__ = "fjord"
    settings_help = "Needs a contact address."
    settings_fields = [
        {"key": "email", "label": "Contact email", "type": "text", "required": True},
        {"key": "api_key", "label": "API key", "type": "password"},
        {"key": "covers", "label": "Large covers", "type": "bool", "default": True},
        {"key": "region", "label": "Region", "type": "choice",
         "choices": [["no", "Norway"], ["se", "Sweden"]], "default": "no"},
        {"key": "sneaky", "label": "Steals config", "type": "text", "config": "config_calibre_web_title"},
        {"key": "broken", "type": "colour"},
    ]

    def search(self, query, generic_cover="", locale="en"):
        return []
'''

URL = "/api/v1/admin/metadata/providers/{}/settings"


@pytest.fixture
def folder(api_app, tmp_path, monkeypatch):
    from cps import search_metadata
    path = tmp_path / "providers"
    path.mkdir()
    monkeypatch.setenv("CWA_METADATA_PROVIDERS_DIR", str(path))
    (path / "fjord.py").write_text(PROVIDER)
    search_metadata.reload_providers()
    yield path
    shutil.rmtree(path)
    search_metadata.reload_providers()


def _provider(pid):
    from cps import search_metadata
    return next(c for c in search_metadata.cl if c.__id__ == pid)


def test_fields_and_defaults(admin_client, folder):
    data = admin_client.get(URL.format("fjord")).get_json()
    assert data["name"] == "Fjord Books" and data["help"] == "Needs a contact address."
    by_key = {f["key"]: f for f in data["fields"]}
    # a malformed field is left out; a community provider can't bind server config
    assert set(by_key) == {"email", "api_key", "covers", "region", "sneaky"}
    assert "config" not in by_key["sneaky"]
    assert by_key["covers"]["value"] is True and by_key["region"]["value"] == "no"
    assert by_key["api_key"]["value"] is None and by_key["api_key"]["is_set"] is False
    assert _provider("fjord").setting("region") == "no"


def test_save_read_and_secrets_stay_hidden(admin_client, folder):
    resp = admin_client.put(URL.format("fjord"), json={"values": {
        "email": "me@example.invalid", "api_key": "s3cret", "covers": False, "region": "se"}})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert "s3cret" not in resp.get_data(as_text=True)
    by_key = {f["key"]: f for f in resp.get_json()["fields"]}
    assert by_key["api_key"]["is_set"] is True and by_key["region"]["value"] == "se"
    provider = _provider("fjord")
    assert provider.setting("api_key") == "s3cret" and provider.setting("covers") is False
    stored = json.loads((folder / "settings.json").read_text())
    assert stored["fjord"]["email"] == "me@example.invalid"
    assert oct(os.stat(folder / "settings.json").st_mode & 0o777) == "0o600"

    # a password left out stays; null clears it
    admin_client.put(URL.format("fjord"), json={"values": {"region": "no"}})
    assert provider.setting("api_key") == "s3cret"
    admin_client.put(URL.format("fjord"), json={"values": {"api_key": None}})
    assert provider.setting("api_key") is None

    # the community calibre title wasn't touched through "config"
    from cps import config
    admin_client.put(URL.format("fjord"), json={"values": {"sneaky": "pwned"}})
    assert config.config_calibre_web_title != "pwned"


@pytest.mark.parametrize("values, code", [
    ({"region": "dk"}, "bad_value"),
    ({"covers": "yes"}, "bad_value"),
    ({"nope": "x"}, "unknown_field"),
    ({"email": ""}, "required"),
])
def test_bad_values_are_refused(admin_client, folder, values, code):
    if code != "required":
        admin_client.put(URL.format("fjord"), json={"values": {"email": "a@b.invalid"}})
    resp = admin_client.put(URL.format("fjord"), json={"values": values})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == code


def test_removing_a_provider_drops_its_settings(admin_client, folder):
    admin_client.put(URL.format("fjord"), json={"values": {"email": "a@b.invalid"}})
    from cps.services import provider_settings
    provider_settings.forget("fjord")
    assert "fjord" not in json.loads((folder / "settings.json").read_text())


def test_providers_list_marks_configurable(admin_client, folder):
    rows = {p["id"]: p for p in admin_client.get("/api/v1/cwa/settings").get_json()["metadata_providers"]}
    assert rows["fjord"]["configurable"] is True
    assert rows["comicvine"]["configurable"] and rows["hardcover"]["configurable"] and rows["google"]["configurable"]
    assert rows["kobo"]["configurable"] is False


def test_unknown_or_plain_provider(admin_client, folder):
    assert admin_client.get(URL.format("nope")).status_code == 404
    assert admin_client.get(URL.format("kobo")).get_json()["error"]["code"] == "no_settings"


def test_needs_admin(client, folder):
    assert client.get(URL.format("fjord")).status_code in (401, 403)


def test_google_key_falls_back_to_env(admin_client, folder, monkeypatch):
    monkeypatch.setenv("GOOGLE_BOOKS_API_KEY", "from-env")
    google = _provider("google")
    assert google.setting("api_key") == "from-env"
    field = admin_client.get(URL.format("google")).get_json()["fields"][0]
    assert field["from_env"] is True and field["is_set"] is False
    admin_client.put(URL.format("google"), json={"values": {"api_key": "saved"}})
    assert google.setting("api_key") == "saved"
    admin_client.put(URL.format("google"), json={"values": {"api_key": None}})


def test_comicvine_uses_own_key_or_shared(folder, monkeypatch):
    from cps.metadata_provider.comicvine import ComicVine
    cv = _provider("comicvine")
    seen = []

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": []}

    monkeypatch.setattr("cps.metadata_provider.comicvine.requests.get",
                        lambda url, **kw: seen.append(url) or Resp())
    cv.search("Saga")
    assert f"api_key={ComicVine.API_KEY}" in seen[-1]
    from cps.services import provider_settings
    provider_settings.save(cv, {"api_key": "mine"})
    cv.search("Saga")
    assert "api_key=mine&" in seen[-1]


def test_hardcover_token_lives_in_server_config(admin_client, folder):
    from cps import config
    before = config.config_hardcover_token
    try:
        resp = admin_client.put(URL.format("hardcover"), json={"values": {"token": "hc-token-1"}})
        assert resp.status_code == 200 and "hc-token-1" not in resp.get_data(as_text=True)
        assert config.config_hardcover_token == "hc-token-1"
        assert resp.get_json()["fields"][0]["is_set"] is True
        assert not (folder / "settings.json").exists() or "hardcover" not in (folder / "settings.json").read_text()
        assert admin_client.get("/api/v1/cwa/settings").get_json()["hardcover_token_available"] is True
    finally:
        config.config_hardcover_token = before
        config.save()


TEST_URL = "/api/v1/admin/metadata/providers/{}/test"


def test_setup_state_in_list_and_popup(admin_client, folder, monkeypatch):
    monkeypatch.delenv("GOOGLE_BOOKS_API_KEY", raising=False)
    rows = {p["id"]: p for p in admin_client.get("/api/v1/cwa/settings").get_json()["metadata_providers"]}
    assert rows["fjord"]["setup"] == "missing"  # required email empty
    assert rows["google"]["setup"] == "recommended"
    assert rows["kobo"]["setup"] is None
    admin_client.put(URL.format("fjord"), json={"values": {"email": "a@b.invalid"}})
    assert admin_client.get(URL.format("fjord")).get_json()["setup"] is None
    monkeypatch.setenv("GOOGLE_BOOKS_API_KEY", "k")
    rows = {p["id"]: p for p in admin_client.get("/api/v1/cwa/settings").get_json()["metadata_providers"]}
    assert rows["google"]["setup"] is None


def test_connection_uses_unsaved_values_then_forgets_them(admin_client, folder, monkeypatch):
    from cps.services.Metadata import MetaRecord, MetaSourceInfo
    provider = _provider("fjord")
    seen = []

    def search(query, generic_cover="", locale="en"):
        seen.append(provider.setting("api_key"))
        if provider.setting("api_key") != "good":
            return []
        src = MetaSourceInfo(id="fjord", description="Fjord", link="")
        return [MetaRecord(id="1", title="Pride and Prejudice", authors=["Austen"], url="", source=src)]

    monkeypatch.setattr(provider, "search", search)
    data = admin_client.post(TEST_URL.format("fjord"), json={"values": {"api_key": "good"}}).get_json()
    assert data["ok"] is True and data["count"] == 1 and "Pride and Prejudice" in data["message"]
    data = admin_client.post(TEST_URL.format("fjord"), json={"values": {"api_key": "bad"}}).get_json()
    assert data["ok"] is False and data["count"] == 0
    # nothing was saved, and the trial value is gone afterwards
    assert provider.setting("api_key") is None
    assert not (folder / "settings.json").exists()
    assert seen == ["good", "bad"]


def test_connection_works_for_providers_without_settings(admin_client, folder, monkeypatch):
    kobo = _provider("kobo")
    monkeypatch.setattr(kobo, "search", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    data = admin_client.post(TEST_URL.format("kobo"), json={}).get_json()
    assert data["ok"] is False and "RuntimeError" in data["message"]
    assert admin_client.post(TEST_URL.format("nope"), json={}).status_code == 404


def test_connection_custom_check(admin_client, folder, monkeypatch):
    provider = _provider("fjord")
    monkeypatch.setattr(provider, "test_connection", lambda: (True, "Key accepted"), raising=False)
    data = admin_client.post(TEST_URL.format("fjord"), json={}).get_json()
    assert data == {"ok": True, "count": None, "message": "Key accepted", "seconds": data["seconds"]}


def test_hardcover_trial_token_is_restored(admin_client, folder, monkeypatch):
    from cps import config
    hc = _provider("hardcover")
    before = config.config_hardcover_token
    seen = []
    monkeypatch.setattr(hc, "test_connection", lambda: (seen.append(config.config_hardcover_token), (True, "ok"))[1])
    admin_client.post(TEST_URL.format("hardcover"), json={"values": {"token": "trial"}})
    assert seen == ["trial"] and config.config_hardcover_token == before


def test_failed_search_explains_what_the_provider_logged(admin_client, folder, monkeypatch):
    import logging
    provider = _provider("fjord")
    log = logging.getLogger("cps_community_metadata_provider.fjord")

    def search(*a, **k):
        log.warning("HTTP request failed: 401 Client Error: Unauthorized for url: https://x.invalid/api?api_key=SECRET123&q=1")
        return []

    monkeypatch.setattr(provider, "search", search)
    data = admin_client.post(TEST_URL.format("fjord"), json={}).get_json()
    assert data["ok"] is False
    assert "401" in data["message"] and "expired" in data["message"]
    assert "SECRET123" not in data["message"] and "api_key=***" in data["message"]


def test_hardcover_test_checks_server_and_own_token(admin_client, folder, requests_mock):
    from cps import config
    url = "https://api.hardcover.app/v1/graphql"

    def answer(request, context):
        if request.headers["Authorization"] == "Bearer good":
            return {"data": {"me": [{"username": "jack"}]}}
        context.status_code = 401
        return {"error": "nope"}

    requests_mock.post(url, json=answer)
    before = config.config_hardcover_token
    try:
        data = admin_client.post(TEST_URL.format("hardcover"), json={"values": {"token": "good"}}).get_json()
        assert data["ok"] is True and "signed in as jack" in data["message"]
        data = admin_client.post(TEST_URL.format("hardcover"), json={"values": {"token": "stale"}}).get_json()
        assert data["ok"] is False and "401" in data["message"]
        assert config.config_hardcover_token == before
    finally:
        config.config_hardcover_token = before
