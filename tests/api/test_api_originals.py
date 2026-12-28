# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin/originals: the originals folder's state, its files and importing one again."""

import os

import pytest

pytestmark = pytest.mark.unit
URL = "/api/v1/admin/originals"


@pytest.fixture
def folder(api_app, tmp_path, monkeypatch):
    import kept_originals
    from cwa_db import CWA_DB
    root = tmp_path / "originals"
    root.mkdir()
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(root))
    monkeypatch.setenv("CWA_RUNTIME_DIR", str(tmp_path))
    CWA_DB().close()
    with kept_originals.Store() as store:
        store.con.execute("DELETE FROM cwa_kept_originals")
        store.con.execute("DELETE FROM cwa_kept_originals_state")
        store.con.execute("DELETE FROM cwa_shared_originals")
        yield root, store
        store.con.execute("DELETE FROM cwa_kept_originals")
        store.con.execute("DELETE FROM cwa_kept_originals_state")
        store.con.execute("DELETE FROM cwa_shared_originals")


def test_admins_only(client, reader_client):
    for method, path in (("get", URL), ("patch", URL), ("get", URL + "/files"), ("post", URL + "/import-again")):
        assert getattr(reader_client, method)(path).status_code == 403, path


def test_signed_out(client):
    assert client.get(URL).status_code == 401


def test_missing_folder(admin_client, folder, monkeypatch):
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(folder[0] / "nope"))
    data = admin_client.get(URL).get_json()
    assert data["problem"] == "missing" and data["mode"] is None and data["built_in"] is False


def test_the_folder_cwa_creates(admin_client, folder, monkeypatch):
    from cps import paths
    monkeypatch.delenv("CWA_ORIGINALS_DIR")
    monkeypatch.setattr(paths, "DEFAULT_ORIGINALS_DIR", str(folder[0] / "mount"))
    data = admin_client.get(URL).get_json()
    assert data["built_in"] is True and data["folder"] == paths.config_path("originals")
    assert data["ingest_folder"] == paths.ingest_dir()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_a_read_only_folder_is_reported(admin_client, folder):
    root = folder[0]
    assert admin_client.get(URL).get_json()["writable"] is True
    root.chmod(0o555)
    try:
        assert admin_client.get(URL).get_json()["writable"] is False
    finally:
        root.chmod(0o755)


def test_modes(admin_client, folder):
    _root, store = folder
    store.set_mode("ask")
    assert admin_client.get(URL).get_json()["mode"] == "ask"
    assert admin_client.patch(URL, json={"mode": "new_only"}).get_json()["mode"] == "new_only"
    assert store.mode() == "baseline"
    assert admin_client.patch(URL, json={"mode": "on"}).get_json()["mode"] == "on"
    assert admin_client.patch(URL, json={"mode": "new_only"}).status_code == 409
    for bad in ("ask", "baseline", 1, None, ["on"]):
        assert admin_client.patch(URL, json={"mode": bad}).status_code == 400, bad


def test_files_are_searched_filtered_and_paged(admin_client, folder):
    _root, store = folder
    store.put("a_1.epub", 1, 1, "x", "imported")
    store.put("ab1.epub", 1, 1, "y", "changed")
    store.put("c.epub", 1, 1, "z", "imported")
    data = admin_client.get(URL + "/files?per_page=2").get_json()
    assert data["total"] == 3 and data["pages"] == 2 and len(data["items"]) == 2
    assert set(data["items"][0]) == {"path", "size", "status", "seen_at"}
    names = [f["path"] for f in admin_client.get(URL + "/files?q=a_1").get_json()["items"]]
    assert names == ["a_1.epub"]     # "_" is a character here, not a wildcard
    names = [f["path"] for f in admin_client.get(URL + "/files?status=changed").get_json()["items"]]
    assert names == ["ab1.epub"]
    assert admin_client.get(URL + "/files?status=nope").status_code == 400
    assert admin_client.get(URL).get_json()["counts"]["imported"] == 2


def test_import_again(admin_client, folder):
    root, store = folder
    (root / "book.epub").write_bytes(b"x")
    store.put("book.epub", 1, 1, "x", "imported")
    store.put("gone.epub", 1, 1, "y", "imported")
    store.set_mode("paused")
    assert admin_client.post(URL + "/import-again", json={"path": "book.epub"}).status_code == 409
    store.set_mode("on")
    assert admin_client.post(URL + "/import-again", json={"path": "book.epub"}).get_json()["counts"]["again"] == 1
    assert admin_client.post(URL + "/import-again", json={"path": "gone.epub"}).status_code == 404
    assert admin_client.post(URL + "/import-again", json={"path": "../../etc/passwd"}).status_code == 404
    assert admin_client.post(URL + "/import-again", json={}).status_code == 400


def test_hard_links(admin_client, folder, monkeypatch):
    import shared_originals
    _root, store = folder
    data = admin_client.get(URL).get_json()
    assert (data["hard_links"], data["shared"], data["shared_bytes"]) == (False, 0, 0)
    assert admin_client.patch(URL, json={"hard_links": "yes"}).status_code == 400
    assert admin_client.patch(URL, json={}).status_code == 400

    monkeypatch.setattr(shared_originals, "hard_link_problem", lambda: "other_mount")
    refused = admin_client.patch(URL, json={"hard_links": True})
    assert refused.status_code == 409 and "can’t cross mounts" in refused.get_json()["error"]["message"]
    assert admin_client.get(URL).get_json()["hard_links"] is False
    assert admin_client.patch(URL, json={"hard_links": False}).status_code == 200    # turning it off always works

    monkeypatch.setattr(shared_originals, "hard_link_problem", lambda: None)
    store.con.execute("INSERT INTO cwa_shared_originals VALUES ('a', 'hard', 1000), ('b', 'clone', 24), ('c', 'none', 5)")
    data = admin_client.patch(URL, json={"hard_links": True, "mode": "paused"}).get_json()
    assert (data["hard_links"], data["mode"], data["shared"], data["shared_bytes"]) == (True, "paused", 2, 1024)
