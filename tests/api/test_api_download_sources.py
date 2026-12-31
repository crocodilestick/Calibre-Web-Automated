# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/download-sources, /api/v1/downloads against a fake Library API app.

The fake doubles as a reference for what an app needs to serve to be a CWA download source.
No network.
"""

import json
import os
import sys
from urllib.parse import quote

import pytest

from conftest import login, user_id
from test_libraries import as_client, home  # noqa: F401

pytestmark = pytest.mark.unit

URL = "http://source.test:5000/api/library/v1"
SID = "src1"
KEY = "secret-key"


def _item(iid, title, authors=("Frank Herbert",), **extra):
    item = {"id": iid, "title": title, "authors": list(authors), "series": {"name": "Dune", "index": "1"},
            "formats": ["EPUB", "mobi"], "size": "2.3 MiB", "size_bytes": 2411724, "files": 2,
            "language": "en", "isbn": "", "kind": "ebooks", "description": "<b>Spice</b> sand",
            "badges": [{"label": "Popular", "tone": "accent"}], "stats": [{"label": "Copies", "value": 7}]}
    item.update(extra)
    return item


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.content = json.dumps(payload).encode() if payload is not None else b"x"

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeLibraryApp:
    """A minimal Library API v1 app."""

    def __init__(self):
        self.calls = []
        self.items = [_item("101", "Dune"), _item("102", "Children of Dune"),
                      _item("103", "Pride and Prejudice", ("Jane Austen",), requestable=False,
                            note="Not allowed by this source's rules")]
        self.request_error = None
        self.status = {"state": "downloading", "progress": 0.25, "eta_seconds": 60, "error": None}
        self.key = KEY
        self.options = [{"key": "only_free", "label": "Only free items", "type": "bool", "default": False}]

    def request(self, method, url, json=None, params=None, timeout=None, allow_redirects=None, headers=None):
        assert url.startswith(URL) and allow_redirects is False
        path = url[len(URL):]
        self.calls.append((method, path, json))
        if headers.get("X-API-Key") != self.key:
            return _Resp(401, {"error": "Invalid API key", "code": "auth"})
        if path == "/info":
            return _Resp(200, {"name": "Fake", "version": "1.0", "protocol": 1, "kinds": ["ebooks", "audiobooks"],
                               "scopes": ["both", "title", "author"], "options": self.options})
        if path == "/search":
            return _Resp(200, {"items": self.items, "found": 3, "has_more": False})
        if path == "/requests":
            if self.request_error:
                code, status = self.request_error
                return _Resp(status, {"error": "refused: " + code, "code": code})
            return _Resp(202, {"remote_id": "R-1", "duplicate": False})
        if path.startswith("/requests/"):
            if self.status is None:
                return _Resp(404, {"error": "Unknown request"})
            return _Resp(200, self.status)
        return _Resp(404, {"error": "nope"})


def _configure(config, monkeypatch, sources, secrets):
    monkeypatch.setattr(config, "config_download_sources", json.dumps(sources), raising=False)
    monkeypatch.setattr(config, "config_download_sources_secrets_e", json.dumps(secrets), raising=False)
    monkeypatch.setattr(config, "config_download_uploaders", True, raising=False)
    monkeypatch.setattr(config, "config_download_requested_shelf", True, raising=False)
    monkeypatch.setattr(config, "save", lambda *a, **k: None)


SOURCE = {"id": SID, "kind": "library_api", "name": "Fake", "url": URL, "enabled": True, "options": {},
          "info": {"kinds": ["ebooks", "audiobooks"], "scopes": ["both"],
                   "options": [{"key": "only_free", "label": "Only free items", "type": "bool", "default": False}]}}


@pytest.fixture
def fake(api_app, monkeypatch):
    from cps import config
    from cps.services import download_sources
    app = FakeLibraryApp()
    monkeypatch.setattr(download_sources.requests, "request", app.request)
    _configure(config, monkeypatch, [dict(SOURCE)], {SID: {"key": KEY}})
    import cwa_external_downloads
    with cwa_external_downloads._connect() as con:
        con.execute("DELETE FROM cwa_external_downloads")
    yield app
    with cwa_external_downloads._connect() as con:  # the Review page counts the waiting ones
        con.execute("DELETE FROM cwa_external_downloads")
    # A delivered request puts its book on the requester's Requested shelf; leave none for other tests.
    from cps import ub
    ub.session.rollback()
    for shelf in ub.session.query(ub.Shelf).filter(ub.Shelf.name == "Requested"):
        ub.session.delete(shelf)
    ub.session.commit()


@pytest.fixture
def uploader(api_app):
    """reader, with upload rights for the test."""
    from cps import constants, ub
    user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    before = user.role
    user.role = before | constants.ROLE_UPLOAD
    ub.session.commit()
    yield user
    user.role = before
    ub.session.commit()


def _start(client, **extra):
    body = {"source": SID, "item_id": "102", "title": "Children of Dune", "authors": ["Frank Herbert"]}
    body.update(extra)
    return client.post("/api/v1/downloads", json=body)


class TestAccess:
    def test_unauthenticated(self, client, fake):
        assert client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"}).status_code == 401

    def test_reader_without_upload_forbidden(self, client, fake):
        login(client, "reader")
        assert client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"}).status_code == 403
        body = client.get("/api/v1/download-sources").get_json()
        assert body["can_download"] is False and body["sources"] == []

    def test_uploader_allowed(self, client, fake, uploader):
        login(client, "reader")
        body = client.get("/api/v1/download-sources").get_json()
        assert body["can_download"] is True and [s["id"] for s in body["sources"]] == [SID]
        assert "url" not in body["sources"][0] and "key_set" not in body["sources"][0]
        assert client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"}).status_code == 200

    def test_uploaders_setting_off_limits_to_admins(self, client, fake, uploader, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_download_uploaders", False)
        login(client, "reader")
        assert client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"}).status_code == 403

    def test_disabled_source(self, admin_client, fake, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_download_sources", json.dumps([dict(SOURCE, enabled=False)]))
        assert admin_client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"}).status_code == 404
        assert admin_client.get("/api/v1/download-sources").get_json()["can_download"] is False

    def test_no_sources_at_all(self, admin_client, api_app, monkeypatch):
        from cps import config
        _configure(config, monkeypatch, [], {})
        body = admin_client.get("/api/v1/download-sources").get_json()
        assert body["can_download"] is False and body["sources"] == []
        assert admin_client.get("/api/v1/auth/me").get_json()["features"]["download_sources"] is False

    def test_settings_admin_only(self, client, fake):
        login(client, "reader")
        assert client.get("/api/v1/admin/download-sources").status_code == 403
        assert client.post("/api/v1/admin/download-sources/test", json={}).status_code == 403


class TestSameBook:
    """find_in_library(): is a source's result here already?"""

    @pytest.fixture
    def find(self, api_app):
        from cps import calibre_db, db
        from cps.api import download_sources as api
        book = calibre_db.session.query(db.Books).filter(db.Books.id == 1).one()
        author = book.authors[0]
        before = book.title, author.name

        def look(here, title, by):
            book.title, author.name = here[0], here[1]
            calibre_db.session.commit()
            return api.find_in_library(title, [by], whole_library=True) == 1
        yield look
        calibre_db.session.rollback()
        book.title, author.name = before
        calibre_db.session.commit()

    @pytest.mark.parametrize("here, title, author", [
        (("Мастер и Маргарита", "Михаил Булгаков"), "Мастер и Маргарита", "Булгаков, Михаил"),
        (("Метро 2033", "Дмитрий Глуховский"), "МЕТРО 2033", "Дмитрий Глуховский"),
        (("Ёжик в тумане", "Сергей Козлов"), "Ежик в тумане", "Сергей Козлов"),
        (("Ежик в тумане", "Сергей Козлов"), "Ёжик в тумане", "Сергей Козлов"),
        (("活着", "余华"), "活着（精装）", "余华"),
        (("Les Misérables", "Victor Hugo"), "Les Miserables", "Victor Hugo"),
        (("Ender's Game", "Orson Scott Card"), "Ender’s Game: Special Edition", "Card, Orson Scott"),
    ])
    def test_found_in_any_script(self, find, here, title, author):
        assert find(here, title, author)

    @pytest.mark.parametrize("here, title, author", [
        (("Метро 2033", "Дмитрий Глуховский"), "Город 2033", "Иван Иванов"),
        (("Метро 2033", "Дмитрий Глуховский"), "Город 2033", "Дмитрий Глуховский"),
        (("Метро 2033", "Дмитрий Глуховский"), "Метро 2033", "Иван Иванов"),
        (("活着", "余华"), "活着", "莫言"),
    ])
    def test_another_book_is_not_taken_for_it(self, find, here, title, author):
        assert not find(here, title, author)


class TestSearch:
    def test_shape_and_in_library(self, admin_client, fake):
        body = admin_client.post(f"/api/v1/download-sources/{SID}/search",
                                 json={"q": "dune", "kind": "ebooks"}).get_json()
        assert body["found"] == 3 and body["has_more"] is False and body["page"] == 1
        dune, children, pride = body["items"]
        assert dune["id"] == "101" and dune["authors"] == ["Frank Herbert"]
        assert dune["series"] == {"name": "Dune", "index": "1"}
        assert dune["formats"] == ["epub", "mobi"] and dune["size_bytes"] == 2411724
        assert dune["description"] == "Spice sand" and dune["kind"] == "ebooks"
        assert dune["badges"] == [{"label": "Popular", "tone": "accent"}]
        assert dune["stats"] == [{"label": "Copies", "value": "7"}]
        assert dune["in_library"] == 1  # the seeded Dune
        assert children["in_library"] is None and children["requestable"] is True
        assert pride["requestable"] is False and pride["note"]
        method, path, sent = fake.calls[-1]
        assert (method, path) == ("POST", "/search")
        assert sent == {"query": "dune", "kind": "ebooks", "page": 1, "scope": "both",
                        "options": {"only_free": False}}

    def test_bad_rows_dropped(self, admin_client, fake):
        fake.items = [{"title": "no id"}, {"id": "../x", "title": "bad id"}, _item(5, "Numeric id"), "junk"]
        items = admin_client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "x"}).get_json()["items"]
        assert [i["id"] for i in items] == ["5"]

    @pytest.mark.parametrize("body", [{}, {"q": " "}, {"q": "x", "kind": "radio"}, {"q": "x", "page": 0},
                                      {"q": "x", "scope": "isbn"}, {"q": "x" * 201}])
    def test_validation(self, admin_client, fake, body):
        assert admin_client.post(f"/api/v1/download-sources/{SID}/search", json=body).status_code == 400

    def test_unknown_source(self, admin_client, fake):
        assert admin_client.post("/api/v1/download-sources/nope/search", json={"q": "x"}).status_code == 404

    def test_bad_key(self, admin_client, fake):
        fake.key = "rotated"
        resp = admin_client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"})
        assert resp.status_code == 502 and resp.get_json()["error"]["code"] == "source_auth"

    def test_unreachable(self, admin_client, fake, monkeypatch):
        import requests
        from cps.services import download_sources

        def boom(*a, **k):
            raise requests.ConnectionError("down")
        monkeypatch.setattr(download_sources.requests, "request", boom)
        resp = admin_client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"})
        assert resp.status_code == 502 and resp.get_json()["error"]["code"] == "source_unreachable"

    def test_wrapped_answers_are_read(self, admin_client, fake, monkeypatch):
        inner = fake.request

        def wrapped(method, url, **kw):
            resp = inner(method, url, **kw)
            return _Resp(resp.status_code, {"success": resp.status_code < 400, "data": resp._payload})
        monkeypatch.setattr("cps.services.download_sources.requests.request", wrapped)
        body = admin_client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"}).get_json()
        assert len(body["items"]) == 3


class TestDownloads:
    def test_request_and_progress(self, admin_client, fake):
        resp = _start(admin_client)
        assert resp.status_code == 202
        download = resp.get_json()["download"]
        assert download["state"] == "downloading" and download["item_id"] == "102"
        assert download["source"] == {"id": SID, "name": "Fake"}
        sent = fake.calls[-1][2]
        assert sent["id"] == "102" and sent["client_ref"].startswith("cwa:")
        assert sent["requested_by"] == "admin" and sent["options"] == {"only_free": False}

        import cwa_external_downloads
        assert cwa_external_downloads.get(download["id"])["remote_id"] == "R-1"
        cwa_external_downloads.update(download["id"], progress=None)  # force a refresh
        status = admin_client.get("/api/v1/downloads/{}".format(download["id"])).get_json()
        assert status["state"] == "downloading" and status["progress"] == 0.25 and status["eta_seconds"] == 60
        assert fake.calls[-1][1] == "/requests/" + quote(sent["client_ref"], safe="")

        listed = admin_client.get("/api/v1/downloads").get_json()
        assert listed["total"] == 1 and listed["active"] == 1

    def test_full_lifecycle_to_library(self, admin_client, fake):
        import cwa_external_downloads as d
        download = _start(admin_client).get_json()["download"]
        fake.status = {"state": "delivered", "progress": 1.0}
        d.update(download["id"], progress=None)
        assert admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()["state"] == "importing"
        ref = d.get(download["id"])["client_ref"]
        assert d.record_import(ref, book_id=2)
        done = admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()
        assert done["state"] == "in_library" and done["book_id"] == 2 and done["progress"] == 1

    def test_source_message_shown_beside_state(self, admin_client, fake):
        import cwa_external_downloads as d
        download = _start(admin_client).get_json()["download"]
        fake.status = {"state": "downloading", "progress": 1.0, "error": "Finished, but not set to send files on"}
        d.update(download["id"], progress=None)
        body = admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()
        assert body["state"] == "downloading" and "send files" in body["error"]

    def test_unknown_request_fails(self, admin_client, fake):
        import cwa_external_downloads as d
        download = _start(admin_client).get_json()["download"]
        fake.status = None
        d.update(download["id"], progress=None)
        assert admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()["state"] == "failed"

    def test_already_in_library(self, admin_client, fake):
        resp = _start(admin_client, item_id="101", title="Dune")
        assert resp.status_code == 409 and resp.get_json()["error"]["book_id"] == 1
        assert _start(admin_client, item_id="101", title="Dune", force=True).status_code == 202

    @pytest.mark.parametrize("code,status,ours,http", [("RULES", 403, "source_refused", 409),
                                                        ("BUSY", 409, "source_refused", 409),
                                                        ("CLIENT_ERROR", 502, "source_error", 502)])
    def test_refusals(self, admin_client, fake, code, status, ours, http):
        fake.request_error = (code, status)
        resp = _start(admin_client)
        assert resp.status_code == http and resp.get_json()["error"]["code"] == ours
        assert code in resp.get_json()["error"]["message"]
        listed = admin_client.get("/api/v1/downloads").get_json()["items"]
        assert listed[0]["state"] == "failed" and code in listed[0]["error"]

    def test_options_forwarded(self, admin_client, fake, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_download_sources", json.dumps([dict(SOURCE, options={"only_free": True})]))
        _start(admin_client)
        assert fake.calls[-1][2]["options"] == {"only_free": True}

    def test_others_requests_hidden(self, client, fake, uploader):
        login(client, "admin")
        download = _start(client).get_json()["download"]
        client.post("/api/v1/auth/logout")
        login(client, "reader")
        assert client.get(f"/api/v1/downloads/{download['id']}").status_code == 404
        assert client.get("/api/v1/downloads").get_json()["total"] == 0

    def test_rate_limit_for_non_admins(self, client, fake, uploader, monkeypatch):
        from cps.api import download_sources as api
        monkeypatch.setattr(api, "MAX_REQUESTS_PER_HOUR", 1)
        login(client, "reader")
        assert _start(client).status_code == 202
        resp = _start(client, item_id="103", title="Other")
        assert resp.status_code == 429 and resp.get_json()["error"]["code"] == "rate_limited"

    @pytest.mark.parametrize("item_id", [None, "", "../x", True, "a" * 200])
    def test_validation(self, admin_client, fake, item_id):
        assert admin_client.post("/api/v1/downloads", json={"source": SID, "item_id": item_id}).status_code == 400

    def test_unknown_source(self, admin_client, fake):
        assert admin_client.post("/api/v1/downloads", json={"source": "nope", "item_id": "1"}).status_code == 404


class TestSettings:
    def test_add_update_and_keep_key_secret(self, admin_client, fake, monkeypatch):
        from cps import config
        _configure(config, monkeypatch, [], {})
        resp = admin_client.post("/api/v1/admin/download-sources/sources", json={
            "kind": "library_api", "name": "Shelf app", "url": URL + "/", "key": "k-123"})
        assert resp.status_code == 201
        body = resp.get_json()
        assert "k-123" not in resp.get_data(as_text=True)
        (source,) = body["sources"]
        assert source["name"] == "Shelf app" and source["url"] == URL and source["key_set"] is True
        assert source["enabled"] is False
        assert "events_path" not in source and "push_set" not in source  # sources never call CWA
        assert {k["kind"] for k in body["kinds"]} == {"shelfmark", "library_api"}
        assert json.loads(config.config_download_sources_secrets_e)[source["id"]]["key"] == "k-123"

        fake.key = "k-123"
        resp = admin_client.patch("/api/v1/admin/download-sources/sources/" + source["id"],
                                  json={"enabled": True, "key": "", "options": {"only_free": True}})
        source = resp.get_json()["sources"][0]
        assert resp.status_code == 200 and source["enabled"] is True and source["options"] == {"only_free": True}
        assert source["info"]["options"][0]["key"] == "only_free"  # read from the app
        # An empty key kept the stored one.
        assert json.loads(config.config_download_sources_secrets_e)[source["id"]]["key"] == "k-123"

        resp = admin_client.delete("/api/v1/admin/download-sources/sources/" + source["id"])
        assert resp.get_json()["sources"] == [] and json.loads(config.config_download_sources_secrets_e) == {}

    def test_key_stored_encrypted(self, admin_client, api_app):
        from cps import config
        from cps.config_sql import _Settings
        before = (config.config_download_sources, config.config_download_sources_secrets_e)
        try:
            resp = admin_client.post("/api/v1/admin/download-sources/sources", json={
                "kind": "library_api", "url": "http://127.0.0.1:9", "key": "plain-k-456"})
            assert resp.status_code == 201
            stored = config._session.query(_Settings).first().config_download_sources_secrets_e
            assert stored and b"plain-k-456" not in (stored if isinstance(stored, bytes) else stored.encode())
        finally:
            config.config_download_sources, config.config_download_sources_secrets_e = before
            config.save()

    def test_enable_needs_url_and_key(self, admin_client, fake, monkeypatch):
        from cps import config
        _configure(config, monkeypatch, [], {})
        resp = admin_client.post("/api/v1/admin/download-sources/sources",
                                  json={"kind": "library_api", "enabled": True})
        assert resp.status_code == 400

    @pytest.mark.parametrize("body", [{"url": "ftp://x"}, {"url": "http://x/api?v=1"}, {"enabled": "yes"}, {"nope": 1}, {"key": 5},
                                      {"kind": "other"}, {"options": {"a": "yes"}}, {"name": ""}])
    def test_validation(self, admin_client, fake, body):
        assert admin_client.patch("/api/v1/admin/download-sources/sources/" + SID, json=body).status_code == 400

    def test_global_settings(self, admin_client, fake):
        from cps import config
        body = admin_client.patch("/api/v1/admin/download-sources", json={"requested_shelf": False}).get_json()
        assert body["requested_shelf"] is False and config.config_download_requested_shelf is False
        assert admin_client.patch("/api/v1/admin/download-sources", json={"x": True}).status_code == 400

    def test_connection_test(self, admin_client, fake):
        body = admin_client.post("/api/v1/admin/download-sources/test", json={"source": SID}).get_json()
        assert body["reachable"] and body["key_valid"] and body["ready"] and body["info"]["name"] == "Fake"
        bad = admin_client.post("/api/v1/admin/download-sources/test",
                                json={"source": SID, "key": "wrong"}).get_json()
        assert bad["reachable"] and not bad["key_valid"] and bad["error"] == "The source rejected the API key"
        unsaved = admin_client.post("/api/v1/admin/download-sources/test",
                                    json={"kind": "library_api", "url": URL, "key": KEY}).get_json()
        assert unsaved["key_valid"] is True


class TestIngestHook:
    """ingest_processor.finish_import_request: the manifest's outcome reaches the request."""

    def test_success_and_failure(self, api_app, tmp_path, fake, monkeypatch):
        import cwa_external_downloads as d
        scripts = os.path.join(os.path.dirname(__file__), "..", "..", "scripts")
        sys.path.insert(0, os.path.abspath(scripts))
        try:
            import ingest_processor
        finally:
            sys.path.pop(0)
        told = []
        monkeypatch.setattr(ingest_processor, "notify_request_imported", told.append)
        ok = d.add(user_id=1, user_name="admin", source=SID, source_id=1, title="A")
        manifest = tmp_path / "a.epub.cwa.json"
        manifest.write_text("{}")
        ingest_processor.finish_import_request(ok["client_ref"], str(manifest), 3)
        assert d.get(ok["id"])["state"] == "in_library" and d.get(ok["id"])["book_id"] == 3
        assert not manifest.exists()
        assert told == [ok["client_ref"]]

        bad = d.add(user_id=1, user_name="admin", source=SID, source_id=2, title="B")
        manifest.write_text("{}")
        ingest_processor.finish_import_request(bad["client_ref"], str(manifest), None)
        row = d.get(bad["id"])
        assert row["state"] == "failed" and "did not add" in row["error"]
        assert (tmp_path / "a.epub.cwa.failed.json").exists()
        assert told == [ok["client_ref"]]  # failures don't reach the web app

        # A manifest nobody asked for is harmless.
        assert d.record_import("cwa:unknown", book_id=9) is False


def test_feature_flag_in_auth_me(admin_client, fake, monkeypatch):
    from cps import config
    assert admin_client.get("/api/v1/auth/me").get_json()["features"]["download_sources"] is True
    monkeypatch.setattr(config, "config_download_sources", json.dumps([dict(SOURCE, enabled=False)]))
    assert admin_client.get("/api/v1/auth/me").get_json()["features"]["download_sources"] is False


# ---------------------------------------------------------------------------
# Requested shelf, e-reader
# ---------------------------------------------------------------------------

def _first_book_id():
    from cps import calibre_db, db
    return calibre_db.session.query(db.Books.id).order_by(db.Books.id).first()[0]


def _requested(user_id):
    from cps import ub
    shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == user_id, ub.Shelf.name == "Requested").first()
    if shelf is None:
        return None
    return [link.book_id for link in ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelf.id)]


@pytest.fixture
def clean_shelves(api_app):
    from cps import ub

    def wipe():
        for shelf in ub.session.query(ub.Shelf).filter(ub.Shelf.name == "Requested").all():
            ub.session.delete(shelf)
        ub.session.commit()
    wipe()
    yield
    wipe()


@pytest.fixture
def mails(monkeypatch):
    from cps import helper
    sent = []
    monkeypatch.setattr(helper, "send_mail", lambda *a, **k: sent.append(a) or None)
    monkeypatch.setattr(helper, "check_send_to_ereader", lambda book: [{"format": "EPUB", "convert": 0}])
    return sent


@pytest.fixture
def ereader(api_app):
    """admin, with an e-reader address and auto-send off."""
    from cps import ub
    user = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    before = (user.kindle_mail, user.auto_send_enabled)
    user.kindle_mail, user.auto_send_enabled = "admin@kindle.test", False
    ub.session.commit()
    yield user
    user.kindle_mail, user.auto_send_enabled = before
    ub.session.commit()


class TestAfterImport:
    def _imported(self, client, **extra):
        import cwa_external_downloads as d
        resp = _start(client, **extra)
        assert resp.status_code == 202, resp.get_json()
        download = resp.get_json()["download"]
        book_id = _first_book_id()
        d.record_import(d.get(download["id"])["client_ref"], book_id=book_id)
        return download, book_id

    def test_book_goes_on_requested_shelf_once(self, admin_client, fake, clean_shelves, mails):
        download, book_id = self._imported(admin_client)
        assert download["send_to_ereader"] is False
        admin_client.get("/api/v1/downloads")
        admin_client.get("/api/v1/downloads")
        assert _requested(1) == [book_id]
        assert mails == []

    def test_a_book_hidden_from_the_requester_still_settles(self, api_app, client, fake, uploader):
        """Their own page refreshes the request, and there the new book is hidden from them."""
        import cwa_external_downloads as d
        from cps import ub
        login(client, "reader")
        download, book_id = self._imported(client, title="Something Else", authors=["Nobody"])
        before = uploader.allowed_tags
        uploader.allowed_tags = "No book has this tag"
        ub.session.commit()
        try:
            item, = client.get("/api/v1/downloads").get_json()["items"]
            assert item["state"] == "in_library"
            assert d.get(download["id"])["delivered"]
            assert client.get(f"/api/v1/books/{book_id}").status_code == 404
        finally:
            uploader.allowed_tags = before
            ub.session.commit()

    def test_shelf_setting_off(self, admin_client, fake, clean_shelves, mails, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_download_requested_shelf", False)
        self._imported(admin_client)
        admin_client.get("/api/v1/downloads")
        assert _requested(1) is None

    def test_send_to_ereader(self, admin_client, fake, clean_shelves, mails, ereader):
        download, book_id = self._imported(admin_client, send_to_ereader=True)
        assert download["send_to_ereader"] is True
        admin_client.get(f"/api/v1/downloads/{download['id']}")
        admin_client.get("/api/v1/downloads")
        assert len(mails) == 1
        assert mails[0][0] == book_id and mails[0][3] == "admin@kindle.test"

    def test_auto_send_users_are_not_sent_twice(self, admin_client, fake, clean_shelves, mails, ereader):
        from cps import ub
        ereader.auto_send_enabled = True
        ub.session.commit()
        self._imported(admin_client, send_to_ereader=True)
        admin_client.get("/api/v1/downloads")
        assert mails == []

    def test_send_needs_an_ereader_address(self, admin_client, fake):
        resp = _start(admin_client, send_to_ereader=True)
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "no_ereader_email"
        assert _start(admin_client, send_to_ereader="yes").status_code == 400

    def test_internal_endpoint(self, api_app, admin_client, fake, clean_shelves, mails):
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        download, book_id = self._imported(admin_client)
        assert api.deliver_pending(d.get(download["id"])["client_ref"]) == 1
        assert _requested(1) == [book_id]
        assert d.get(download["id"])["delivered"] == 1

    def test_book_not_visible_yet_is_retried(self, admin_client, fake, clean_shelves, mails):
        import cwa_external_downloads as d
        download = _start(admin_client, title="X", authors=[]).get_json()["download"]
        d.record_import(d.get(download["id"])["client_ref"], book_id=999999)
        admin_client.get("/api/v1/downloads")
        assert d.get(download["id"])["delivered"] == 0


class TestOrder:
    def _two(self, monkeypatch):
        from cps import config
        second = dict(SOURCE, id="src2", name="Second")
        _configure(config, monkeypatch, [dict(SOURCE), second], {SID: {"key": KEY}, "src2": {"key": KEY}})

    def test_reorder_changes_search_order(self, admin_client, fake, monkeypatch):
        self._two(monkeypatch)
        assert [s["id"] for s in admin_client.get("/api/v1/download-sources").get_json()["sources"]] == [SID, "src2"]
        resp = admin_client.put("/api/v1/admin/download-sources/order", json={"order": ["src2", SID]})
        assert resp.status_code == 200
        assert [s["id"] for s in resp.get_json()["sources"]] == ["src2", SID]
        assert [s["id"] for s in admin_client.get("/api/v1/download-sources").get_json()["sources"]] == ["src2", SID]
        from cps import config
        assert json.loads(config.config_download_sources_secrets_e) == {SID: {"key": KEY}, "src2": {"key": KEY}}

    @pytest.mark.parametrize("order", [["src2"], [SID, SID], ["src2", SID, "nope"], "src2", None])
    def test_order_must_list_every_source_once(self, admin_client, fake, monkeypatch, order):
        self._two(monkeypatch)
        assert admin_client.put("/api/v1/admin/download-sources/order", json={"order": order}).status_code == 400

    def test_admin_only(self, reader_client, fake):
        resp = reader_client.put("/api/v1/admin/download-sources/order", json={"order": [SID]})
        assert resp.status_code in (401, 403)


class TestDeliveredWithoutManifest:
    """The app drops the file into the ingest folder and reports its name; CWA finds the book."""

    def _delivered(self, admin_client, fake, title, files):
        import cwa_external_downloads as d
        download = _start(admin_client, title=title, force=True).get_json()["download"]
        fake.status = {"state": "delivered", "progress": 1.0, "files": files}
        d.update(download["id"], progress=None)
        assert admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()["state"] == "importing"
        return download["id"]

    def test_matched_by_reported_file_name(self, admin_client, fake):
        import cwa_external_downloads as d
        import original_uploads
        from cps import calibre_db, db
        book = calibre_db.session.query(db.Books).filter(db.Books.id == 2).one()
        rid = self._delivered(admin_client, fake, "A title the library doesn't have", ["/data/x/Some File.epub"])
        assert json.loads(d.get(rid)["files"]) == ["Some File.epub"]
        with original_uploads._cwa() as cwa:
            cwa.execute("INSERT OR REPLACE INTO cwa_original_uploads(library_uuid, book_id, book_uuid, format, "
                        "original_sha256, original_size, filename) VALUES ('lib', 2, ?, 'EPUB', 'abc', 1, "
                        "'Some File.epub')", (book.uuid,))
        from cps.api import download_sources as api
        api.check_open_requests()
        row = d.get(rid)
        assert row["state"] == "in_library" and row["book_id"] == 2

    def test_falls_back_to_title_and_author(self, admin_client, fake):
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        rid = self._delivered(admin_client, fake, "Dune", ["Unknown name.epub"])
        with d._connect() as con:   # the seeded Dune stands in for the import
            con.execute("UPDATE cwa_external_downloads SET after_book_id = 0 WHERE id = ?", (rid,))
        api.check_open_requests()
        row = d.get(rid)
        assert row["state"] == "in_library" and row["book_id"] == 1

    def test_author_written_surname_first(self, admin_client, fake):
        """Many files name their author "Herbert, Frank", which calibre stores as "Herbert| Frank"."""
        import cwa_external_downloads as d
        from cps import calibre_db, db
        from cps.api import download_sources as api
        rid = self._delivered(admin_client, fake, "Dune", ["Unknown name.epub"])
        with d._connect() as con:   # the seeded Dune stands in for the import
            con.execute("UPDATE cwa_external_downloads SET after_book_id = 0 WHERE id = ?", (rid,))
        author = calibre_db.session.query(db.Books).filter(db.Books.id == 1).one().authors[0]
        name = author.name
        author.name = "Herbert| Frank"
        calibre_db.session.commit()
        try:
            api.check_open_requests()
        finally:
            author.name = name
            calibre_db.session.commit()
        row = d.get(rid)
        assert row["state"] == "in_library" and row["book_id"] == 1


class TestPoller:
    def test_checks_open_requests_only_while_leading(self, api_app, fake, monkeypatch):
        import threading
        from cps.api import download_sources as api
        from cps.services import scheduler_leader
        ticks, done = [], threading.Event()
        monkeypatch.setattr(api, "POLL_SECONDS", 0.01)
        monkeypatch.setattr(api, "_poller", None)
        monkeypatch.setattr(api.downloads, "has_open", lambda: True)
        leading = {"yes": False}
        monkeypatch.setattr(scheduler_leader, "is_leader", lambda: leading["yes"])

        def check():
            ticks.append(1)
            done.set()
            return 0
        monkeypatch.setattr(api, "check_open_requests", check)
        poller = api.start_poller(api_app)
        assert not done.wait(0.2) and ticks == []  # not the leader: nothing
        leading["yes"] = True
        assert done.wait(2)
        # Left running, it would open cwa.db in the middle of other tests.
        api._poller = None
        poller.join(2)
        assert not poller.is_alive()


class TestAddressChecks:
    def test_link_local_refused(self, admin_client, fake, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_download_sources",
                            json.dumps([dict(SOURCE, url="http://169.254.169.254")]))
        resp = admin_client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "x"})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "source_not_configured"

    @pytest.mark.parametrize("addresses, blocked", [
        (["169.254.1.2"], False),                      # Podman's host.containers.internal
        (["169.254.169.254"], True),
        (["169.254.1.3"], True),
        (["169.254.1.2", "169.254.169.254"], True),    # one good address doesn't cover a bad one
        (["192.168.1.20"], False),
    ])
    def test_only_podmans_host_is_let_through(self, monkeypatch, addresses, blocked):
        from cps.services import download_sources
        monkeypatch.setattr(download_sources.socket, "getaddrinfo",
                            lambda host, port: [(2, 1, 6, "", (a, 0)) for a in addresses])
        assert download_sources._blocked_address("shelfmark.example.com") is blocked


class TestApproval:
    """"Approve requests before they download": the source hears of a request once an admin says yes."""

    @pytest.fixture
    def asked(self, api_app, client, fake, uploader, monkeypatch):
        """reader's waiting request, reader's client and the source's request calls."""
        from cps import config
        monkeypatch.setattr(config, "config_download_approval", True, raising=False)
        login(client, "reader")
        resp = _start(client, isbn="9780441104024")
        assert resp.status_code == 202
        return resp.get_json()["download"]

    @pytest.fixture
    def admin(self, api_app):
        other = api_app.test_client()
        login(other, "admin")
        return other

    @staticmethod
    def _sent(fake):
        return [body for method, path, body in fake.calls if (method, path) == ("POST", "/requests")]

    def test_waits_without_asking_the_source(self, client, fake, asked, admin):
        import cwa_external_downloads as d
        assert asked["state"] == "waiting_approval" and self._sent(fake) == []
        assert client.get("/api/v1/download-sources").get_json()["needs_approval"] is True
        assert d.has_open() is False  # nothing for the poller to check
        listed = client.get("/api/v1/downloads").get_json()
        assert listed["total"] == 1 and listed["active"] == 0
        assert admin.get("/api/v1/admin/review/summary").get_json()["requests"] == 1
        again = _start(client).get_json()
        assert again["duplicate"] is True and again["download"]["id"] == asked["id"]

    def test_admins_do_not_wait(self, fake, asked, admin):
        assert _start(admin).get_json()["download"]["state"] == "downloading"
        assert admin.get("/api/v1/download-sources").get_json()["needs_approval"] is False

    def test_approve_sends_what_was_asked(self, client, fake, asked, admin):
        body = admin.post(f"/api/v1/downloads/{asked['id']}/approve").get_json()
        assert body["state"] == "downloading" and body["user"]["name"] == "reader"
        (sent,) = self._sent(fake)
        assert sent["id"] == "102" and sent["title"] == "Children of Dune" and sent["authors"] == ["Frank Herbert"]
        assert sent["isbn"] == "9780441104024" and sent["requested_by"] == "reader"
        assert admin.post(f"/api/v1/downloads/{asked['id']}/approve").status_code == 409
        assert admin.post(f"/api/v1/downloads/{asked['id']}/decline").status_code == 409
        assert len(self._sent(fake)) == 1

    def test_source_refusal_keeps_it_waiting(self, fake, asked, admin):
        import cwa_external_downloads as d
        fake.request_error = ("CLIENT_ERROR", 502)
        assert admin.post(f"/api/v1/downloads/{asked['id']}/approve").status_code == 502
        assert d.get(asked["id"])["state"] == "waiting_approval"
        fake.request_error = None
        assert admin.post(f"/api/v1/downloads/{asked['id']}/approve").status_code == 200

    def test_removed_source(self, fake, asked, admin, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_download_sources", "[]")
        resp = admin.post(f"/api/v1/downloads/{asked['id']}/approve")
        assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "source_not_found"
        assert admin.post(f"/api/v1/downloads/{asked['id']}/decline").status_code == 200

    def test_decline_with_reason_then_approve_after_all(self, client, fake, asked, admin):
        url = f"/api/v1/downloads/{asked['id']}"
        assert admin.post(url + "/decline", json={"reason": "x" * 301}).status_code == 400
        assert admin.post(url + "/decline", json={"reason": 5}).status_code == 400
        assert admin.post(url + "/decline", json={"reason": " Out of space "}).status_code == 200
        seen = client.get(url).get_json()
        assert seen["state"] == "declined" and seen["error"] == "Out of space"
        assert self._sent(fake) == [] and admin.get("/api/v1/admin/review/summary").get_json()["requests"] == 0
        after = admin.post(url + "/approve").get_json()
        assert after["state"] == "downloading" and after["error"] is None

    def test_only_admins_decide(self, client, asked):
        assert client.post(f"/api/v1/downloads/{asked['id']}/approve").status_code == 403
        assert client.post(f"/api/v1/downloads/{asked['id']}/decline").status_code == 404

    def test_unknown_request(self, fake, asked, admin):
        assert admin.post("/api/v1/downloads/999999/approve").status_code == 404
        assert admin.post("/api/v1/downloads/999999/decline").status_code == 404

    def test_admin_lists(self, client, fake, uploader, asked, admin):
        _start(client, item_id="7", title="Dune", force=True)
        _start(admin)
        waiting = admin.get("/api/v1/downloads?all=1&waiting=1").get_json()["items"]
        assert [(w["title"], w["in_library"]) for w in waiting] == [("Dune", 1), ("Children of Dune", None)]
        handled = admin.get("/api/v1/downloads?all=1&waiting=0").get_json()["items"]
        assert [h["state"] for h in handled] == ["downloading"]
        assert all("in_library" not in i for i in client.get("/api/v1/downloads?waiting=1").get_json()["items"])

    def test_late_approval_gets_the_full_time_to_import(self, fake, asked, admin):
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        with d._connect() as con:
            con.execute("UPDATE cwa_external_downloads SET created_at = '2020-01-01T00:00:00Z'")
        admin.post(f"/api/v1/downloads/{asked['id']}/approve")
        fake.status = {"state": "delivered", "progress": 1.0}
        d.update(asked["id"], progress=None)
        api.check_open_requests()
        api.check_open_requests()
        assert d.get(asked["id"])["state"] == "importing"

    def test_setting(self, admin_client, fake, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_download_approval", False, raising=False)
        body = admin_client.patch("/api/v1/admin/download-sources", json={"approval": True}).get_json()
        assert body["approval"] is True and config.config_download_approval is True


class TestAskByTitle:
    """A book no source has: asked for by title, settled when it turns up or an admin links it."""

    @pytest.fixture
    def reader(self, api_app, client, fake, monkeypatch):
        """reader without upload rights; everyone may ask."""
        from cps import config
        monkeypatch.setattr(config, "config_download_ask_everyone", True, raising=False)
        login(client, "reader")
        return client

    @pytest.fixture
    def admin(self, api_app):
        other = api_app.test_client()
        login(other, "admin")
        return other

    @staticmethod
    def _ask(client, title="Piranesi", author="Susanna Clarke", **extra):
        return client.post("/api/v1/downloads/ask", json=dict({"title": title, "author": author}, **extra))

    @staticmethod
    def _older(request_id):
        """As if the library had been empty when the request was made."""
        import cwa_external_downloads as d
        with d._connect() as con:
            con.execute("UPDATE cwa_external_downloads SET after_book_id = 0 WHERE id = ?", (request_id,))

    def test_who_may_ask(self, client, fake, uploader, monkeypatch):
        from cps import config, constants, ub
        monkeypatch.setattr(config, "config_download_ask_everyone", False, raising=False)
        login(client, "reader")
        assert self._ask(client).status_code == 202  # may use the source
        uploader.role &= ~constants.ROLE_UPLOAD
        ub.session.commit()
        assert self._ask(client).status_code == 403
        assert client.get("/api/v1/auth/me").get_json()["features"]["book_requests"] is False
        monkeypatch.setattr(config, "config_download_ask_everyone", True, raising=False)
        me = client.get("/api/v1/auth/me").get_json()
        assert me["features"]["book_requests"] is True and me["features"]["download_sources"] is False
        assert me["request_link"]["url"] == "/search/sources"
        assert self._ask(client).status_code == 202

    def test_signed_out(self, client, fake):
        assert self._ask(client).status_code == 401

    def test_works_without_any_source(self, reader, admin, monkeypatch):
        from cps import config
        _configure(config, monkeypatch, [], {})
        body = self._ask(reader, note="The hardback, please").get_json()["download"]
        assert body["state"] == "waiting_approval" and body["source"] is None
        assert body["note"] == "The hardback, please"
        assert admin.get("/api/v1/admin/review/summary").get_json()["requests"] == 1
        (item,) = admin.get("/api/v1/downloads?all=1&waiting=1").get_json()["items"]
        assert item["title"] == "Piranesi" and item["user"]["name"] == "reader"

    def test_same_book_twice(self, reader):
        first = self._ask(reader).get_json()
        again = self._ask(reader, title="PIRANESI ").get_json()
        assert again["duplicate"] is True and again["download"]["id"] == first["download"]["id"]

    @pytest.mark.parametrize("body", [{}, {"title": "  "}, {"title": 5}, {"title": "x" * 501},
                                      {"title": "x", "note": "n" * 501}, {"title": "x", "author": ["a"]},
                                      {"title": "x", "send_to_ereader": "yes"}])
    def test_validation(self, reader, body):
        assert reader.post("/api/v1/downloads/ask", json=body).status_code == 400

    def test_already_in_library_unless_insisted(self, reader, admin):
        import cwa_external_downloads as d
        resp = self._ask(reader, "Dune", "Frank Herbert")
        assert resp.status_code == 409 and resp.get_json()["error"]["book_id"] == 1
        asked = self._ask(reader, "Dune", "Frank Herbert", force=True).get_json()["download"]
        admin.get("/api/v1/downloads?all=1&waiting=1")
        # The copy that was there before isn't the one they mean.
        assert d.get(asked["id"])["state"] == "waiting_approval"

    def test_settled_when_the_book_arrives(self, reader):
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        asked = self._ask(reader, "Dune", "Frank Herbert", force=True).get_json()["download"]
        assert api.match_asked() == 0
        self._older(asked["id"])
        api.check_open_requests()
        row = d.get(asked["id"])
        assert row["state"] == "in_library" and row["book_id"] == 1 and row["delivered"] == 1

    def test_title_alone_is_not_matched(self, reader):
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        asked = self._ask(reader, "Dune", "", force=True).get_json()["download"]
        self._older(asked["id"])
        assert api.match_asked() == 0 and d.get(asked["id"])["state"] == "waiting_approval"

    def test_admin_links_the_book(self, reader, admin):
        asked = self._ask(reader).get_json()["download"]
        url = f"/api/v1/downloads/{asked['id']}/link"
        assert reader.post(url, json={"book_id": 2}).status_code == 404
        assert admin.post(url, json={"book_id": 99999}).status_code == 404
        assert admin.post(url, json={"book_id": True}).status_code == 400
        done = admin.post(url, json={"book_id": 2}).get_json()
        assert done["state"] == "in_library" and done["book_id"] == 2
        assert admin.post(url, json={"book_id": 3}).status_code == 409
        assert reader.get(f"/api/v1/downloads/{asked['id']}").get_json()["book_id"] == 2

    def test_only_requests_by_title_are_linked(self, admin, fake):
        download = _start(admin).get_json()["download"]
        assert admin.post(f"/api/v1/downloads/{download['id']}/link", json={"book_id": 2}).status_code == 404

    def test_nothing_to_approve_but_can_be_declined(self, reader, admin, fake):
        asked = self._ask(reader).get_json()["download"]
        resp = admin.post(f"/api/v1/downloads/{asked['id']}/approve")
        assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "no_source"
        assert admin.post(f"/api/v1/downloads/{asked['id']}/decline", json={"reason": "Out of print"}).status_code == 200
        assert reader.get(f"/api/v1/downloads/{asked['id']}").get_json()["error"] == "Out of print"

    def test_rate_limit(self, reader, monkeypatch):
        from cps.api import download_sources as api
        monkeypatch.setattr(api, "MAX_REQUESTS_PER_HOUR", 1)
        assert self._ask(reader).status_code == 202
        assert self._ask(reader, "Another").status_code == 429


class TestLibraries:
    """What a request does with cps/libraries.py. "sam" is an adult, "kid" a child sam answers for."""

    @pytest.fixture
    def people(self, home, as_client, fake):
        from cps import libraries, ub
        kid = ub.session.query(ub.User).filter_by(name="kid").one()
        libraries.set_approvers(kid, [user_id(ub, "sam")])
        ub.session.commit()
        return {name: as_client(name) for name in ("admin", "sam", "kid", "german")}

    @staticmethod
    def _holds(library, book_id):
        from cps import libraries
        return bool(libraries.of_book(book_id, [libraries.get(library)]))

    def _ask(self, client, title="Dune", author="Frank Herbert", **more):
        return client.post("/api/v1/downloads/ask", json={"title": title, "author": author, **more})

    def test_a_child_hears_the_same_whatever_is_here(self, people):
        here, nowhere = self._ask(people["kid"]), self._ask(people["kid"], "No Such Book")
        assert here.status_code == nowhere.status_code == 202
        own = ("id", "title", "created_at", "updated_at")
        strip = lambda r: {k: v for k, v in r.get_json()["download"].items() if k not in own}
        assert strip(here) == strip(nowhere)
        people["admin"].get("/api/v1/downloads?all=1")  # looks for books that match
        states = [i["state"] for i in people["kid"].get("/api/v1/downloads").get_json()["items"]]
        assert states == ["waiting_approval"] * 2
        assert people["kid"].get("/api/v1/books/1").status_code == 404

    def test_the_named_adult_answers(self, people, home):
        asked = self._ask(people["kid"]).get_json()["download"]["id"]
        counts = {name: people[name].get("/api/v1/auth/me").get_json()["child_requests"] for name in people}
        assert counts == {"admin": 1, "sam": 1, "german": 0, "kid": 0}
        assert len(people["admin"].get("/api/v1/downloads?children=1&waiting=1").get_json()["items"]) == 1
        assert people["german"].get("/api/v1/downloads?children=1&waiting=1").get_json()["items"] == []
        assert people["german"].get("/api/v1/downloads?all=1&waiting=1").get_json()["items"] == []
        (item,) = people["sam"].get("/api/v1/downloads?children=1&waiting=1").get_json()["items"]
        assert (item["id"], item["in_library"], item["user"]["name"]) == (asked, 1, "kid")
        url = f"/api/v1/downloads/{asked}/link"
        assert people["german"].post(url, json={"book_id": 1}).status_code == 404
        assert people["kid"].post(url, json={"book_id": 1}).status_code == 404
        assert people["sam"].post(url, json={"book_id": 1}).get_json()["state"] == "in_library"
        assert self._holds(home["kid"], 1)
        assert people["kid"].get("/api/v1/books/1").status_code == 200

    def test_a_child_never_downloads(self, people):
        assert _start(people["kid"]).status_code == 403

    def test_the_book_goes_where_the_request_said(self, people, home, monkeypatch):
        from cps.api import download_sources as api
        import cwa_external_downloads as d
        monkeypatch.setattr(api, "_newest_book_id", lambda: 0)  # so the seeded books count as new
        assert _start(people["sam"], libraries=[999]).status_code == 400
        row = _start(people["sam"], libraries=[home["Kids"], home["german"], home["kid"]]).get_json()["download"]
        d.update(row["id"], state="in_library", book_id=2)
        assert api.deliver(d.get(row["id"]))
        assert self._holds(home["Kids"], 2) and self._holds(home["kid"], 2)
        row = _start(people["sam"], item_id="55", title="Another", libraries=[]).get_json()["download"]
        d.update(row["id"], state="in_library", book_id=5)
        assert api.deliver(d.get(row["id"]))
        assert not self._holds(home["Kids"], 5)

    def test_a_loose_file_somebody_asked_for_is_only_theirs(self, people, home):
        """The download client drops it into the ingest folder like any other file."""
        from cps import calibre_db, libraries, ub
        import library_books as lb
        book = calibre_db.get_book(2)
        for name in ("sam", "admin"):
            ub.session.get(ub.Library, home[name]).starts_until = 1
            ub.session.add(ub.LibraryBook(library_id=home[name], book_id=2, book_uuid=book.uuid, state="added",
                                          via="loose", at=lb.now()))
        ub.session.add(ub.BookAdded(book_id=2, book_uuid=book.uuid, via="loose", at=lb.now()))
        ub.session.commit()
        sam = ub.session.query(ub.User).filter_by(name="sam").one()
        libraries.place_requested(sam, book, None, arrived=True)
        assert self._holds(home["sam"], 2) and not self._holds(home["admin"], 2)
        assert libraries.added_by(2, book.uuid) == "sam"

    @pytest.mark.parametrize("linked", [False, True])
    def test_a_loose_book_from_before_the_request_stays_with_everyone(self, people, home, linked):
        """Asked for later, or linked to a request by an admin: nobody loses a book they had."""
        from cps import calibre_db, libraries, ub
        from cps.api import download_sources as api
        import cwa_external_downloads as d
        import library_books as lb
        book = calibre_db.get_book(2)
        ub.session.get(ub.Library, home["admin"]).starts_until = 1
        ub.session.get(ub.Library, home["sam"]).starts_until = 1
        ub.session.add(ub.LibraryBook(library_id=home["admin"], book_id=2, book_uuid=book.uuid, state="added",
                                      via="loose", at=lb.now()))
        ub.session.add(ub.BookAdded(book_id=2, book_uuid=book.uuid, via="loose", at=lb.now()))
        ub.session.commit()
        assert not self._holds(home["sam"], 2)
        if linked:
            row = self._ask(people["sam"], "Messiah of Dune").get_json()["download"]
            assert people["admin"].post(f"/api/v1/downloads/{row['id']}/link", json={"book_id": 2}).status_code == 200
        else:
            row = _start(people["sam"]).get_json()["download"]
            d.update(row["id"], state="in_library", book_id=2)
            assert api.deliver(d.get(row["id"]))
        assert self._holds(home["sam"], 2) and self._holds(home["admin"], 2)
        assert libraries.added_by(2, book.uuid) is None


class TestOddities:
    """What a source, or the person who runs it, can do to requests that are under way."""

    def _moving(self, admin_client, **extra):
        import cwa_external_downloads as d
        rid = _start(admin_client, force=True, **extra).get_json()["download"]["id"]
        d.update(rid, progress=None)
        return rid

    def test_repeats_in_an_answer_are_shown_once(self, admin_client, fake):
        fake.items = [_item("101", "Dune", formats=["epub", "EPUB"], badges=[{"label": "New"}, {"label": "New"}],
                            stats=[{"label": "Copies", "value": 1}, {"label": "Copies", "value": 2}])] * 2
        items = admin_client.post(f"/api/v1/download-sources/{SID}/search", json={"q": "dune"}).get_json()["items"]
        assert len(items) == 1
        assert [len(items[0][k]) for k in ("formats", "badges", "stats")] == [1, 1, 1]

    @pytest.mark.parametrize("progress, shown", [(float("nan"), 0.0), (float("inf"), 0.0), (7, 1.0), (-2, 0.0)])
    def test_progress_stays_between_nothing_and_done(self, admin_client, fake, progress, shown):
        fake.status = {"state": "downloading", "progress": progress}
        rid = self._moving(admin_client)
        assert (admin_client.get(f"/api/v1/downloads/{rid}").get_json()["progress"] or 0.0) == shown

    def test_a_state_that_is_no_text(self, admin_client, fake):
        fake.status = {"state": ["downloading"], "progress": 0.5}
        rid = self._moving(admin_client)
        assert admin_client.get(f"/api/v1/downloads/{rid}").get_json()["state"] == "downloading"

    def test_a_silent_source_is_asked_once_a_round(self, admin_client, fake, monkeypatch):
        from cps.api import download_sources as api
        from cps.services.download_sources import SourceError
        for iid in ("101", "102"):
            self._moving(admin_client, item_id=iid)
        asked = []

        class Silent:
            def status(self, *a):
                asked.append(a)
                raise SourceError("unreachable", "No answer")
        monkeypatch.setattr(api, "_adapter", lambda *a, **k: Silent())
        api.check_open_requests()
        assert len(asked) == 1

    def test_a_removed_source_still_ends_its_requests(self, admin_client, fake, monkeypatch):
        import cwa_external_downloads as d
        from cps import config
        from cps.api import download_sources as api
        arrives, lost = (self._moving(admin_client, title=t) for t in ("Dune", "Nowhere To Be Found"))
        monkeypatch.setattr(config, "config_download_sources", "[]")
        with d._connect() as con:   # the seeded Dune stands in for the import
            con.execute("UPDATE cwa_external_downloads SET after_book_id = 0")
        api.check_open_requests()
        assert d.get(arrives)["state"] == "in_library" and d.get(lost)["state"] == "downloading"
        d.update(lost, started_at="2020-01-01T00:00:00Z")
        api.check_open_requests()
        assert d.get(lost)["state"] == "failed" and "removed" in d.get(lost)["error"]

    def test_download_again_waits_for_the_new_copy(self, admin_client, fake):
        """The old copy has the same title; it only counts once no new book turned up."""
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        fake.status = {"state": "delivered", "progress": 1.0, "files": ["Dune again.epub"]}
        rid = self._moving(admin_client, title="Dune")
        api.check_open_requests()
        api.check_open_requests()
        assert d.get(rid)["state"] == "importing"
        d.update(rid, delivered_at="2020-01-01T00:00:00Z")
        api.check_open_requests()
        assert d.get(rid)["state"] == "in_library" and d.get(rid)["book_id"] == 1

    def test_a_mistyped_address_is_no_crash(self, admin_client, fake):
        from cps.services import download_sources as sources
        resp = admin_client.post("/api/v1/admin/download-sources/test",
                                 json={"kind": "library_api", "url": "http://[::1", "key": "k"})
        assert resp.status_code == 400
        assert sources._blocked_address("a..b") is False  # requests refuses it by itself

    def test_a_deleted_account_leaves_no_requests_behind(self, admin_client, fake):
        import cwa_external_downloads as d
        import cwa_web_stories as stories
        from cps import ub
        made = admin_client.post("/api/v1/admin/users", json={
            "name": "leaver", "email": "leaver@example.com", "password": "Str0ng!Passw0rd#1"})
        assert made.status_code == 201
        uid = user_id(ub, "leaver")
        mine = self._moving(admin_client)
        d.add(user_id=uid, user_name="leaver", source=d.ASKED, source_id="", title="X", state=d.LOOKING)
        story = stories.add("https://site.test/leaver", user_id=uid, user_name="leaver")
        try:
            assert admin_client.delete(f"/api/v1/admin/users/{uid}").status_code == 204
            assert not d.list_requests(user_id=uid)[0] and d.get(mine)
            assert stories.get(story["id"])["user_name"] == "admin"
        finally:
            stories.remove(story["id"])
