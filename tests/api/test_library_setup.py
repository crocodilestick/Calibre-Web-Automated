# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The first library setup: what works without a library, and GET/POST /admin/library/setup."""

import shutil
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

URL = "/api/v1/admin/library/setup"
RESTORE = "/api/v1/admin/maintenance/restore-calibre-db"
EMPTY = Path(__file__).resolve().parents[2] / "empty_library" / "metadata.db"


@pytest.fixture
def no_library(admin_client, monkeypatch):
    """The server as it is before a library is chosen. What a save would apply is recorded."""
    from cps import admin, config
    applied = []

    def apply(form):
        applied.append(form.get("config_calibre_dir"))
        config.db_configured = True
        return None, None, None
    monkeypatch.setattr(config, "db_configured", False)
    monkeypatch.setattr(admin, "apply_db_configuration", apply)
    return applied


def _error(resp):
    return resp.status_code, resp.get_json()["error"]["code"]


def test_old_pages_lead_to_the_app_which_asks_for_a_library(admin_client, no_library):
    assert admin_client.get("/").status_code in (200, 404)  # the app (404: not built), which asks for a library
    assert _error(admin_client.get("/api/v1/shelves")) == (503, "library_not_configured")
    assert admin_client.get("/api/v1/auth/me").status_code == 200
    # Anything else a device or script asks for waits for the setup.
    assert admin_client.get("/cover/1").headers["Location"] == "/setup"


def test_status(admin_client, no_library):
    body = admin_client.get(URL).get_json()
    assert body["configured"] is False and body["suggested"]


def test_only_admins(reader_client, no_library):
    assert reader_client.get(URL).status_code == 403
    assert reader_client.post(URL, json={"path": "/tmp"}).status_code == 403


def test_opens_an_existing_library(admin_client, no_library, tmp_path):
    shutil.copyfile(EMPTY, tmp_path / "metadata.db")
    resp = admin_client.post(URL, json={"path": f"{tmp_path}/metadata.db"})
    assert resp.status_code == 200 and resp.get_json()["configured"] is True
    assert no_library == [str(tmp_path)]


def test_starts_an_empty_library(admin_client, no_library, tmp_path):
    folder = tmp_path / "books"
    assert admin_client.post(URL, json={"path": str(folder), "create": True}).status_code == 200
    assert (folder / "metadata.db").read_bytes() == EMPTY.read_bytes()
    assert no_library == [str(folder)]


def test_never_overwrites_a_library(admin_client, no_library, tmp_path):
    (tmp_path / "metadata.db").write_bytes(b"years of work")
    assert _error(admin_client.post(URL, json={"path": str(tmp_path), "create": True})) == (409, "library_exists")
    assert (tmp_path / "metadata.db").read_bytes() == b"years of work"


def test_wrong_paths(admin_client, no_library, tmp_path):
    assert _error(admin_client.post(URL, json={"path": str(tmp_path)})) == (404, "no_library")
    assert _error(admin_client.post(URL, json={"path": "books"})) == (400, "invalid_path")
    assert _error(admin_client.post(URL, json={})) == (400, "invalid_body")
    assert no_library == []


def test_closed_once_there_is_a_library(admin_client, tmp_path):
    assert _error(admin_client.post(URL, json={"path": str(tmp_path), "create": True})) == (409, "already_configured")


def test_a_damaged_database_can_be_restored_without_a_library(admin_client, no_library, monkeypatch):
    from cps import admin
    monkeypatch.setattr(admin, "restore_calibre_db", lambda: (True, "Restored"))
    assert admin_client.post(RESTORE, json={"confirm": "RESTORE"}).get_json() == {"message": "Restored"}


def test_only_admins_restore(reader_client, no_library):
    assert reader_client.post(RESTORE, json={"confirm": "RESTORE"}).status_code == 403
