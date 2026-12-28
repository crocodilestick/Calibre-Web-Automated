# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin/mail: title template for sent books (#285, #1556)."""

import pytest

pytestmark = pytest.mark.unit

SERIES = "{series} - {series_index:02} - {title}"


@pytest.fixture
def restore_template(api_app):
    from cps import config
    saved = (config.config_send_title_template, config.mail_server, config.mail_port)
    yield
    config.config_send_title_template, config.mail_server, config.mail_port = saved
    config.save()


def test_template_round_trip(admin_client, restore_template):
    from cps import config
    server = config.mail_server
    data = admin_client.get("/api/v1/admin/mail").get_json()
    assert data["send_title_template"] == ""
    assert "series_index" in data["send_title_fields"]

    resp = admin_client.patch("/api/v1/admin/mail", json={"send_title_template": "  " + SERIES})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["send_title_template"] == SERIES
    assert config.config_send_title_template == SERIES
    assert config.mail_server == server  # a template-only save leaves the server alone

    admin_client.patch("/api/v1/admin/mail", json={"send_title_template": ""})
    assert config.config_send_title_template == ""


def test_template_saved_with_server_settings(admin_client, restore_template):
    from cps import config
    resp = admin_client.patch("/api/v1/admin/mail", json={"server": "smtp.example.org", "port": 2525,
                                                          "send_title_template": SERIES})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert config.mail_server == "smtp.example.org"
    assert config.config_send_title_template == SERIES


@pytest.mark.parametrize("template", ["{series} - {nope}", "{series}", 5])
def test_invalid_template_rejected(admin_client, restore_template, template):
    from cps import config
    resp = admin_client.patch("/api/v1/admin/mail", json={"send_title_template": template})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] in ("invalid_template", "invalid_value")
    assert config.config_send_title_template == ""


def test_preview_uses_real_books(admin_client):
    resp = admin_client.post("/api/v1/admin/mail/title-preview", json={"template": SERIES})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    samples = resp.get_json()["samples"]
    assert 1 <= len(samples) <= 2
    with_series = [s for s in samples if s["sent"] != s["title"]]
    assert with_series and with_series[0]["sent"].endswith(" - " + with_series[0]["title"])
    assert " - 0" in with_series[0]["sent"] or " - 1" in with_series[0]["sent"]


def test_preview_invalid_template(admin_client):
    resp = admin_client.post("/api/v1/admin/mail/title-preview", json={"template": "{oops}"})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "invalid_template"


def test_admin_only(reader_client):
    assert reader_client.post("/api/v1/admin/mail/title-preview", json={"template": SERIES}).status_code == 403


def test_payload_reports_ebook_meta(admin_client, monkeypatch, tmp_path):
    from cps import config
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("CWA_CALIBRE_DIR", raising=False)
    monkeypatch.setattr(config, "_legacy_tool", lambda column: str(tmp_path / "stale"))
    data = admin_client.get("/api/v1/admin/mail").get_json()
    assert data["ebook_meta_path"] == ""
    tool = tmp_path / "ebook-meta"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    assert admin_client.get("/api/v1/admin/mail").get_json()["ebook_meta_path"] == str(tool)
