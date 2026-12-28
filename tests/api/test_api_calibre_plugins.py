# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Integrations > calibre plugins: the API. The plugin store has its own tests."""

import io

import pytest

pytestmark = pytest.mark.unit

URL = "/api/v1/admin/calibre/plugins"
EMPTY = {"plugins": [], "problems": [], "notice": None, "error": None}


@pytest.fixture
def folders(tmp_path, monkeypatch):
    from cps.api import calibre_plugins as api
    failed, ingest = tmp_path / "failed", tmp_path / "ingest"
    failed.mkdir()
    ingest.mkdir()
    monkeypatch.setattr(api.cwa_paths, "processed_books_dir", lambda *p: str(failed))
    monkeypatch.setattr(api.cwa_paths, "ingest_dir", lambda: str(ingest))
    monkeypatch.setattr(api.cplug, "inventory", lambda refresh=False: dict(EMPTY))
    return failed, ingest


def test_admin_only(reader_client):
    assert reader_client.get(URL).status_code == 403
    assert reader_client.get(URL + "/catalogue").status_code == 403
    for path in ("", "/update", "/remove", "/retry", "/catalogue/install"):
        assert reader_client.post(URL + path, json={"name": "x"}).status_code == 403


def test_upload_reaches_the_store_and_can_be_turned_off(admin_client, folders, monkeypatch):
    from cps.api import calibre_plugins as api
    seen = []

    def install(files):
        seen.extend((name, open(path, "rb").read()) for name, path in files)
        return dict(EMPTY, added=["P"], settings_files=0)
    monkeypatch.setattr(api.cplug, "install", install)
    body = admin_client.post(URL, data={"file": (io.BytesIO(b"zip"), "p.zip")}).get_json()
    assert seen == [("p.zip", b"zip")] and body["added"] == ["P"]
    assert admin_client.post(URL, data={}).status_code == 400
    monkeypatch.setenv("CWA_CALIBRE_PLUGIN_UPLOAD", "false")
    assert admin_client.post(URL, data={"file": (io.BytesIO(b"zip"), "p.zip")}).status_code == 403
    assert admin_client.get(URL).get_json()["upload_allowed"] is False
    assert len(seen) == 1


def test_bad_requests(admin_client, folders):
    for body in ({}, {"name": "P"}, {"name": "P", "enabled": "yes"}, {"name": 1, "enabled": True}):
        assert admin_client.post(URL + "/update", json=body).status_code == 400
    assert admin_client.post(URL + "/remove", json={}).status_code == 400


def test_failed_files_wait_for_a_plugin(admin_client, folders, monkeypatch):
    from cps.api import calibre_plugins as api
    failed, ingest = folders
    for name in ("a.kfx", "b.acsm", "c.epub"):
        (failed / name).write_bytes(b"x")
    monkeypatch.setattr(api.cplug, "can_read", lambda ext: ext.lstrip(".") == "kfx")
    assert admin_client.get(URL).get_json()["waiting"] == [
        {"file": "a.kfx", "readable": True}, {"file": "b.acsm", "readable": False}]
    body = admin_client.post(URL + "/retry").get_json()
    assert body["retried"] == ["a.kfx"] and [w["file"] for w in body["waiting"]] == ["b.acsm"]
    assert [p.name for p in ingest.iterdir()] == ["a.kfx"]
    assert sorted(p.name for p in failed.iterdir()) == ["b.acsm", "c.epub"]


def test_the_plugin_list(admin_client, folders, monkeypatch):
    from cps.api import calibre_plugins as api
    listed = {"plugins": [{"name": "P"}], "fetched": 1, "error": None, "version": 1}
    monkeypatch.setattr(api.plugin_catalogue, "catalogue", lambda refresh=False: dict(listed, fetched=2 if refresh else 1))
    monkeypatch.setattr(api.plugin_catalogue, "install", lambda name: dict(EMPTY, added=[name]))
    assert admin_client.get(URL + "/catalogue").get_json() == {"plugins": [{"name": "P"}], "fetched": 1, "error": None}
    assert admin_client.get(URL + "/catalogue?refresh=1").get_json()["fetched"] == 2
    assert admin_client.post(URL + "/catalogue/install", json={"name": "P"}).get_json()["added"] == ["P"]
    assert admin_client.post(URL + "/catalogue/install", json={}).status_code == 400
    monkeypatch.setenv("CWA_CALIBRE_PLUGIN_UPLOAD", "false")
    assert admin_client.post(URL + "/catalogue/install", json={"name": "P"}).status_code == 403


def test_a_damaged_or_locked_zip_is_an_answer(admin_client, folders):
    import zipfile
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as zf:
        zf.writestr("plugins/customize.py.json", "{}")
        zf.writestr("plugins/a.zip", "content")
    locked = bytearray(packed.getvalue())
    for mark, flags in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = locked.find(mark)
        while at >= 0:
            locked[at + flags] |= 1
            at = locked.find(mark, at + 4)
    damaged = packed.getvalue().replace(b"content", b"CONTENT")
    for body in (bytes(locked), damaged):
        resp = admin_client.post("/api/v1/admin/calibre/plugins", data={"file": (io.BytesIO(body), "p.zip")})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "bad_zip"
