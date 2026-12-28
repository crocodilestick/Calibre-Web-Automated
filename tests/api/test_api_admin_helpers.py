# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin config helpers: path chooser, OIDC tests, LDAP test, Google Drive."""

import os

import pytest
from types import SimpleNamespace
import requests

from conftest import login

pytestmark = pytest.mark.unit


class _Resp:
    def __init__(self, status=200, data=None, bad_json=False):
        self.status_code = status
        self._data = data
        self._bad_json = bad_json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(response=self)

    def json(self):
        if self._bad_json:
            raise ValueError("no json")
        return self._data


@pytest.fixture
def fake_get(monkeypatch):
    """Replace requests.get in the helpers module; set .response or .exc per test."""
    from cps.api import admin_helpers
    state = {"response": _Resp(200, {}), "exc": None, "calls": []}

    def _get(url, **kwargs):
        state["calls"].append(url)
        if state["exc"]:
            raise state["exc"]
        return state["response"]

    monkeypatch.setattr(admin_helpers.requests, "get", _get)
    return state


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "books").mkdir()
    (tmp_path / "logs").mkdir()
    (tmp_path / "ebook-convert").write_bytes(b"x" * 2048)
    (tmp_path / "other.txt").write_text("hi")
    (tmp_path / "a & <b>.txt").write_text("odd")
    return tmp_path


# --- permissions ------------------------------------------------------------

@pytest.mark.parametrize("method,url", [
    ("get", "/api/v1/admin/pathchooser"),
    ("post", "/api/v1/admin/test-oidc"),
    ("post", "/api/v1/admin/test-metadata"),
    ("post", "/api/v1/admin/ldap/test"),
    ("get", "/api/v1/admin/gdrive"),
    ("put", "/api/v1/admin/gdrive"),
    ("post", "/api/v1/admin/gdrive/watch"),
    ("delete", "/api/v1/admin/gdrive/watch"),
])
def test_admin_only(client, method, url):
    assert getattr(client, method)(url, json={}).status_code == 401
    login(client, "reader")
    resp = getattr(client, method)(url, json={})
    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "forbidden"


# --- path chooser -----------------------------------------------------------

def test_pathchooser_lists_dirs_and_files(admin_client, tree):
    resp = admin_client.get("/api/v1/admin/pathchooser", query_string={"path": str(tree)})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["cwd"] == os.path.realpath(str(tree))
    assert data["absolute"] is True
    assert data["parentdir"] == os.path.dirname(os.path.realpath(str(tree)))
    names = [(f["name"], f["type"]) for f in data["files"]]
    # directories first, then files, each alphabetical
    assert names[:2] == [("books", "dir"), ("logs", "dir")]
    assert ("ebook-convert", "file") in names
    assert ("a & <b>.txt", "file") in names  # raw, not HTML-escaped
    convert = next(f for f in data["files"] if f["name"] == "ebook-convert")
    assert convert["size"] == "2 KByte"
    assert convert["fullpath"] == os.path.join(data["cwd"], "ebook-convert")
    assert "sort" not in convert


def test_pathchooser_folder_only_and_filter(admin_client, tree):
    data = admin_client.get("/api/v1/admin/pathchooser",
                            query_string={"path": str(tree), "folder": "1"}).get_json()
    assert {f["type"] for f in data["files"]} == {"dir"}
    data = admin_client.get("/api/v1/admin/pathchooser",
                            query_string={"path": str(tree), "folder": "0", "filter": "ebook-convert"}).get_json()
    assert [f["name"] for f in data["files"] if f["type"] == "file"] == ["ebook-convert"]
    # classic's folder=true spelling is accepted too
    data = admin_client.get("/api/v1/admin/pathchooser",
                            query_string={"path": str(tree), "folder": "true"}).get_json()
    assert {f["type"] for f in data["files"]} == {"dir"}


def test_pathchooser_file_path_lists_its_directory(admin_client, tree):
    target = tree / "other.txt"
    data = admin_client.get("/api/v1/admin/pathchooser", query_string={"path": str(target)}).get_json()
    assert data["cwd"] == os.path.realpath(str(tree))
    assert data["oldfile"] == str(target)


def test_pathchooser_root_has_no_parent(admin_client):
    data = admin_client.get("/api/v1/admin/pathchooser", query_string={"path": "/"}).get_json()
    assert data["cwd"] == "/"
    assert data["parentdir"] == ""


def test_pathchooser_missing_path_falls_back_to_cwd(admin_client):
    data = admin_client.get("/api/v1/admin/pathchooser",
                            query_string={"path": "/definitely/not/here"}).get_json()
    assert data["absolute"] is False
    assert data["cwd"] == os.path.realpath(os.getcwd())


# --- OIDC -------------------------------------------------------------------

def test_oidc_success(admin_client, fake_get):
    fake_get["response"] = _Resp(200, {"issuer": "https://id.example", "authorization_endpoint": "a",
                                       "token_endpoint": "t", "userinfo_endpoint": "u"})
    resp = admin_client.post("/api/v1/admin/test-oidc", json={"url": "id.example/realm/"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert fake_get["calls"] == ["https://id.example/realm/.well-known/openid-configuration"]
    assert data["endpoints"] == ["authorization", "token", "userinfo"]
    assert data["issuer"] == "https://id.example"


@pytest.mark.parametrize("setup,code", [
    (lambda s: s.update(response=_Resp(404)), "not_found"),
    (lambda s: s.update(response=_Resp(500)), "http_error"),
    (lambda s: s.update(exc=requests.exceptions.ConnectionError()), "connection_error"),
    (lambda s: s.update(exc=requests.exceptions.Timeout()), "timeout"),
    (lambda s: s.update(response=_Resp(200, bad_json=True)), "invalid_json"),
])
def test_oidc_failures(admin_client, fake_get, setup, code):
    setup(fake_get)
    resp = admin_client.post("/api/v1/admin/test-oidc", json={"url": "https://id.example"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is False
    assert data["code"] == code
    assert data["message"]


def test_oidc_requires_url(admin_client, fake_get):
    resp = admin_client.post("/api/v1/admin/test-oidc", json={})
    # no saved generic server URL in the test settings
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "missing_url"
    assert admin_client.post("/api/v1/admin/test-oidc", json={"url": 5}).status_code == 400
    assert fake_get["calls"] == []


def test_metadata_valid(admin_client, fake_get):
    fake_get["response"] = _Resp(200, {"issuer": "i", "authorization_endpoint": "a", "token_endpoint": "t"})
    data = admin_client.post("/api/v1/admin/test-metadata",
                             json={"url": "https://id.example/meta"}).get_json()
    assert data["ok"] is True
    assert data["userinfo"] is False
    assert "User info endpoint not found" in data["message"]
    assert fake_get["calls"] == ["https://id.example/meta"]


def test_metadata_missing_fields(admin_client, fake_get):
    fake_get["response"] = _Resp(200, {"issuer": "i"})
    data = admin_client.post("/api/v1/admin/test-metadata", json={"url": "https://x"}).get_json()
    assert data["ok"] is False
    assert data["code"] == "missing_fields"
    assert data["missing"] == ["authorization_endpoint", "token_endpoint"]


def test_metadata_failure(admin_client, fake_get):
    fake_get["exc"] = requests.exceptions.ConnectionError()
    data = admin_client.post("/api/v1/admin/test-metadata", json={"url": "https://x"}).get_json()
    assert data["ok"] is False and data["code"] == "connection_error"


# --- LDAP -------------------------------------------------------------------

def test_ldap_test_unavailable(admin_client, monkeypatch):
    from cps import services
    monkeypatch.setattr(services, "ldap", None)
    resp = admin_client.post("/api/v1/admin/ldap/test")
    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "ldap_unavailable"


def test_ldap_test_needs_ldap_login(admin_client, monkeypatch):
    from cps import services, constants, config
    monkeypatch.setattr(services, "ldap", object())
    monkeypatch.setattr(config, "config_login_type", constants.LOGIN_STANDARD)
    resp = admin_client.post("/api/v1/admin/ldap/test")
    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "ldap_not_enabled"


# --- Google Drive -----------------------------------------------------------

def test_gdrive_status(admin_client):
    resp = admin_client.get("/api/v1/admin/gdrive")
    assert resp.status_code == 200
    data = resp.get_json()
    assert set(data) >= {"supported", "enabled", "authenticated", "authenticate_url", "watching", "error",
                         "folder", "watch_expiration"}
    assert data["enabled"] is False
    assert data["watching"] is False


def test_gdrive_watch_refused_when_disabled(admin_client, monkeypatch):
    from cps import gdriveutils
    monkeypatch.setattr(gdriveutils, "gdrive_support", True)
    resp = admin_client.post("/api/v1/admin/gdrive/watch")
    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "gdrive_not_enabled"


def test_gdrive_watch_unsupported(admin_client, monkeypatch):
    from cps import gdriveutils
    monkeypatch.setattr(gdriveutils, "gdrive_support", False)
    resp = admin_client.post("/api/v1/admin/gdrive/watch")
    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "gdrive_unavailable"


def test_gdrive_watch_subscribe_and_revoke(admin_client, monkeypatch, tmp_path):
    import json
    from cps import config, gdriveutils
    secrets = tmp_path / "client_secrets.json"
    secrets.write_text(json.dumps({"web": {"redirect_uris": ["https://books.example/gdrive/callback"]}}))
    monkeypatch.setattr(gdriveutils, "gdrive_support", True)
    monkeypatch.setattr(gdriveutils, "CLIENT_SECRETS", str(secrets))
    monkeypatch.setattr(gdriveutils, "is_gdrive_ready", lambda: True)
    monkeypatch.setattr(config, "config_use_google_drive", True)
    monkeypatch.setattr(config, "save", lambda: None)

    class _Drive:
        drive = object()
    monkeypatch.setattr(gdriveutils.Gdrive, "Instance", lambda: _Drive())
    calls = []
    monkeypatch.setattr(gdriveutils, "watchChange",
                        lambda drive, cid, typ, address, token, exp: calls.append(address)
                        or {"id": cid, "resourceId": "r1", "expiration": str(exp)})
    stopped = []
    monkeypatch.setattr(gdriveutils, "stopChannel", lambda drive, cid, rid: stopped.append(rid))
    monkeypatch.setattr(gdriveutils, "get_error_text", lambda *a: None)
    monkeypatch.setattr(config, "config_google_drive_watch_changes_response", {})

    resp = admin_client.post("/api/v1/admin/gdrive/watch")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["watching"] is True
    assert isinstance(data["watch_expiration"], int)
    assert calls == ["https://books.example/gdrive/watch/callback"]

    resp = admin_client.delete("/api/v1/admin/gdrive/watch")
    assert resp.status_code == 200
    assert resp.get_json()["watching"] is False
    assert stopped == ["r1"]
    assert config.config_google_drive_watch_changes_response == {}


@pytest.fixture
def gdrive_env(monkeypatch, tmp_path):
    import json
    from cps import config, gdriveutils
    secrets = tmp_path / "client_secrets.json"
    secrets.write_text(json.dumps({"web": {"client_id": "cid", "client_secret": "csec",
                                           "redirect_uris": ["https://books.example/gdrive/callback/"]}}))
    monkeypatch.setattr(gdriveutils, "gdrive_support", True)
    monkeypatch.setattr(gdriveutils, "CLIENT_SECRETS", str(secrets))
    monkeypatch.setattr(gdriveutils, "SETTINGS_YAML", str(tmp_path / "settings.yaml"))
    monkeypatch.setattr(gdriveutils, "CREDENTIALS", str(tmp_path / "gdrive_credentials"))
    monkeypatch.setattr(config, "config_use_google_drive", False)
    monkeypatch.setattr(config, "config_google_drive_folder", "")
    monkeypatch.setattr(config, "config_google_drive_watch_changes_response", {})
    monkeypatch.setattr(config, "save", lambda: None)
    cleared = []
    monkeypatch.setattr(gdriveutils, "deleteDatabaseOnChange", lambda: cleared.append(True))
    return SimpleNamespace(tmp=tmp_path, cleared=cleared, config=config, gdriveutils=gdriveutils)


def test_gdrive_enable_writes_settings_and_lists_folders(admin_client, gdrive_env, monkeypatch):
    resp = admin_client.put("/api/v1/admin/gdrive", json={"enabled": True})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["enabled"] is True
    settings = (gdrive_env.tmp / "settings.yaml").read_text()
    assert "cid" in settings and "https://books.example/gdrive/callback" in settings
    assert gdrive_env.config.config_use_google_drive is True

    (gdrive_env.tmp / "gdrive_credentials").write_text("{}")
    monkeypatch.setattr(gdrive_env.gdriveutils, "listRootFolders", lambda: [{"title": "Library"}, {"title": "Books"}])
    data = admin_client.put("/api/v1/admin/gdrive", json={"folder": " Library "}).get_json()
    assert data["folder"] == "Library" and data["folders"] == ["Books", "Library"]
    assert gdrive_env.cleared == [True]
    admin_client.put("/api/v1/admin/gdrive", json={"folder": "Library"})
    assert gdrive_env.cleared == [True]  # unchanged folder keeps the Drive id cache


def test_gdrive_disable_clears_watch(admin_client, gdrive_env):
    gdrive_env.config.config_use_google_drive = True
    gdrive_env.config.config_google_drive_watch_changes_response = {"id": "x"}
    data = admin_client.put("/api/v1/admin/gdrive", json={"enabled": False}).get_json()
    assert data["enabled"] is False and data["watching"] is False


def test_gdrive_enable_refused(admin_client, gdrive_env, monkeypatch):
    (gdrive_env.tmp / "client_secrets.json").write_text("{}")
    resp = admin_client.put("/api/v1/admin/gdrive", json={"enabled": True})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "gdrive_misconfigured"
    assert gdrive_env.config.config_use_google_drive is False
    monkeypatch.setattr(gdrive_env.gdriveutils, "gdrive_support", False)
    assert admin_client.put("/api/v1/admin/gdrive", json={"enabled": True}).status_code == 409
    assert admin_client.put("/api/v1/admin/gdrive", json={"enabled": "yes"}).status_code == 400
