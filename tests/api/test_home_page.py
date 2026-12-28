# -*- coding: utf-8 -*-
"""#381: each user picks the page the app opens on."""
import pytest

pytestmark = pytest.mark.unit


def test_home_page_round_trip(admin_client):
    assert admin_client.get("/api/v1/auth/me").get_json()["home_page"] == "books"
    try:
        resp = admin_client.patch("/api/v1/auth/me", json={"home_page": "browse/series"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert admin_client.get("/api/v1/auth/me").get_json()["home_page"] == "browse/series"
        display = admin_client.get("/api/v1/auth/me/profile").get_json()["profile"]["display"]
        assert display["home_page"] == "browse/series"
    finally:
        admin_client.patch("/api/v1/auth/me", json={"home_page": "books"})
    assert admin_client.get("/api/v1/auth/me").get_json()["home_page"] == "books"


def test_unknown_home_page_rejected(admin_client):
    resp = admin_client.patch("/api/v1/auth/me", json={"home_page": "https://evil.example"})
    assert resp.status_code == 400
