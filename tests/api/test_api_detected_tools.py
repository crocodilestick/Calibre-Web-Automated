# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""GET /api/v1/admin/tools, and the binaries settings that are gone from /admin/config."""

import pytest

from cps import paths as cwa_paths


def _exe(path, out):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\necho '{out}'\n")
    path.chmod(0o755)
    return str(path)


@pytest.fixture
def tools(monkeypatch, tmp_path):
    for var in ("CWA_CALIBRE_DIR", "CWA_KEPUBIFY_PATH", "CWA_UNRAR_PATH"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CWA_CALIBRE_INSTALL_DIR", str(tmp_path / "none"))
    monkeypatch.setattr(cwa_paths, "CALIBRE_DIRS", ())
    monkeypatch.setattr(cwa_paths, "KEPUBIFY_PATHS", ())
    monkeypatch.setattr(cwa_paths, "RAR_DIRS", ())
    bins = tmp_path / "bin"
    bins.mkdir()
    monkeypatch.setenv("PATH", str(bins))
    return bins


def test_tools_report_what_is_found(admin_client, tools):
    data = admin_client.get("/api/v1/admin/tools").get_json()
    by_key = {t["key"]: t for t in data["tools"]}
    assert set(by_key) == {"calibre", "kepubify", "rar"}
    assert not any(t["found"] for t in data["tools"])
    assert data["calibre_dir"] == ""

    _exe(tools / "calibredb", "calibredb (calibre 9.21)")
    conv = _exe(tools / "ebook-convert", "ebook-convert.py (calibre 9.21)")
    _exe(tools / "kepubify", "kepubify v4.0.4")
    data = admin_client.get("/api/v1/admin/tools").get_json()
    by_key = {t["key"]: t for t in data["tools"]}
    assert by_key["calibre"] == {**by_key["calibre"], "found": True, "path": conv, "version": "9.21"}
    assert by_key["kepubify"]["found"] and by_key["kepubify"]["version"] == "v4.0.4"
    assert not by_key["rar"]["found"]
    assert data["calibre_dir"] == str(tools)


def test_tools_admin_only(reader_client):
    assert reader_client.get("/api/v1/admin/tools").status_code == 403


def test_binary_paths_are_not_settings_any_more(admin_client):
    binaries = admin_client.get("/api/v1/admin/config").get_json()["binaries"]
    assert binaries == {"calibre_options": binaries["calibre_options"]}
    for key in ("binaries_dir", "converter_path", "kepubify_path", "rarfile_location"):
        resp = admin_client.patch("/api/v1/admin/config", json={"binaries": {key: "/usr/bin"}})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "unknown_field"
    resp = admin_client.patch("/api/v1/admin/config", json={"binaries": {"calibre_options": "--pretty-print"}})
    assert resp.status_code == 200
    assert resp.get_json()["config"]["binaries"]["calibre_options"] == "--pretty-print"


def test_overrides_in_effect_are_shown(admin_client, tools, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_DIR", "/wrong/place")
    data = admin_client.get("/api/v1/admin/tools").get_json()
    assert data["overrides_set"] == {"CWA_CALIBRE_DIR": "/wrong/place"}
    assert data["calibre_dir"] == "/wrong/place"
    assert not {t["key"]: t for t in data["tools"]}["calibre"]["found"]
