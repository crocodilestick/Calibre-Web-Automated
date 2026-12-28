# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Quick wins round 2: the admin's request button (#1297) and "Tag my uploads" (#73, #889)."""


import pytest

from conftest import login

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("value, expected", [
    ("https://requests.example.com/new", "https://requests.example.com/new"),
    ("  HTTPS://ok.example.com  ", "HTTPS://ok.example.com"),
    ("http://10.0.0.2:5055", "http://10.0.0.2:5055"),
    ("/request", "/request"),
    ("javascript:alert(1)", None),
    ("//evil.example.com", None),
    ("/\\evil.example.com", None),
    ("http://", None),
    ("data:text/html,hi", None),
    ("/a b", None),
    ("https://a.example.com/\nx", None),
    ("ftp://files.example.com", None),
    ("", None),
    ("https://x.example.com/" + "a" * 2100, None),
])
def test_safe_request_url(api_app, value, expected):
    from cps.api.admin import safe_request_url
    assert safe_request_url(value) == expected


class TestRequestButton:
    @pytest.fixture
    def restore(self, api_app):
        from cps import config
        saved = config.config_request_url, config.config_request_label, config.config_upcoming_everyone
        config.config_upcoming_everyone = False  # it brings its own button, see test_upcoming_page_without_a_link
        yield config
        config.config_request_url, config.config_request_label, config.config_upcoming_everyone = saved
        config.save()

    def test_set_shown_and_cleared(self, admin_client, restore):
        resp = admin_client.patch("/api/v1/admin/config", json={"features": {
            "request_url": "https://requests.example.com", "request_label": "Ask for a book"}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        features = resp.get_json()["config"]["features"]
        assert features["request_url"] == "https://requests.example.com"
        assert features["request_label"] == "Ask for a book"
        me = admin_client.get("/api/v1/auth/me").get_json()
        assert me["request_link"] == {"url": "https://requests.example.com", "label": "Ask for a book",
                                      "internal": False}

        # An empty label falls back to the default text
        admin_client.patch("/api/v1/admin/config", json={"features": {"request_label": ""}})
        assert admin_client.get("/api/v1/auth/me").get_json()["request_link"]["label"] == "Request a book"

        # An empty link hides the button
        admin_client.patch("/api/v1/admin/config", json={"features": {"request_url": ""}})
        assert admin_client.get("/api/v1/auth/me").get_json()["request_link"] is None

    def test_upcoming_page_without_a_link(self, reader_client, restore):
        restore.config_request_url = restore.config_request_label = ""
        assert reader_client.get("/api/v1/auth/me").get_json()["request_link"] is None
        restore.config_upcoming_everyone = True
        assert reader_client.get("/api/v1/auth/me").get_json()["request_link"] == {
            "url": "/upcoming", "label": "Request a book", "internal": True}

    def test_unsafe_link_refused(self, admin_client, restore):
        before = restore.config_request_url
        resp = admin_client.patch("/api/v1/admin/config", json={"features": {"request_url": "javascript:alert(1)"}})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_request_url"
        assert restore.config_request_url == before

    def test_long_label_refused(self, admin_client, restore):
        resp = admin_client.patch("/api/v1/admin/config", json={"features": {"request_label": "x" * 61}})
        assert resp.status_code == 400

    def test_shown_to_every_user(self, admin_client, reader_client, restore):
        restore.config_request_url = "/request"
        restore.config_request_label = "Wishlist"
        assert reader_client.get("/api/v1/auth/me").get_json()["request_link"] == {
            "url": "/request", "label": "Wishlist", "internal": False}

    def test_opens_cwas_request_page_without_a_link(self, api_app, client, restore, monkeypatch):
        """No outside link: people who may request from a download source get CWA's own page."""
        from cps.api import download_sources
        restore.config_request_url = ""
        restore.config_request_label = ""
        login(client, "admin")
        assert client.get("/api/v1/auth/me").get_json()["request_link"] is None  # no source yet
        monkeypatch.setattr(download_sources, "_usable_sources", lambda: [{"id": "src1"}])
        assert client.get("/api/v1/auth/me").get_json()["request_link"] == {
            "url": "/search/sources", "label": "Request a book", "internal": True}
        restore.config_request_url = "https://requests.example.com"  # the admin's own link wins
        assert client.get("/api/v1/auth/me").get_json()["request_link"]["internal"] is False
        restore.config_request_url = ""
        reader = api_app.test_client()
        login(reader, "reader")  # no upload right: may not request
        assert reader.get("/api/v1/auth/me").get_json()["request_link"] is None
