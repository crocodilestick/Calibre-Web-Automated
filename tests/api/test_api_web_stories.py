# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Follow a web story: the API. The downloads have their own tests (tests/unit/test_web_stories.py)."""

import pytest

pytestmark = pytest.mark.unit

URL = "/api/v1/stories"
LINK = "https://www.royalroad.com/fiction/1"


@pytest.fixture
def on(monkeypatch):
    import cwa_web_stories as stories
    from cps import config
    from cps.api import web_stories as api
    queued = []
    monkeypatch.setattr(api.plugin_store, "is_on", lambda name: True)
    monkeypatch.setattr(api, "_start", queued.append)
    monkeypatch.setattr(config, "config_uploading", 1, raising=False)
    for story in stories.entries():
        stories.remove(story["id"])
    yield queued
    for story in stories.entries():
        stories.remove(story["id"])


def test_hidden_without_the_plugin(admin_client):
    assert admin_client.get("/api/v1/auth/me").get_json()["features"]["web_stories"] is False
    assert admin_client.get(URL).status_code == 403
    assert admin_client.post(URL, json={"url": LINK}).status_code == 403


def test_needs_the_upload_right(reader_client, on):
    assert reader_client.get("/api/v1/auth/me").get_json()["features"]["web_stories"] is False
    assert reader_client.get(URL).status_code == 403


def test_not_for_children(api_app, on):
    from cps import ub
    from cps.api.web_stories import may_follow
    child = ub.User(name="child", role=ub.constants.ROLE_UPLOAD, is_child=True)
    adult = ub.User(name="adult", role=ub.constants.ROLE_UPLOAD, is_child=False)
    assert may_follow(adult) and not may_follow(child)


def test_add_pause_check_and_stop(admin_client, on):
    import cwa_web_stories as stories
    assert admin_client.get("/api/v1/auth/me").get_json()["features"]["web_stories"] is True
    resp = admin_client.post(URL, json={"url": " www.royalroad.com/fiction/1 "})
    body = resp.get_json()
    assert resp.status_code == 201 and body["url"] == LINK and body["state"] == "waiting" and body["mine"]
    story = f"{URL}/{body['id']}"
    assert on == [body["id"]]
    assert admin_client.post(URL, json={"url": LINK}).status_code == 409
    assert admin_client.post(story + "/pause", json={"paused": True}).status_code == 409      # no book yet

    stories.update(body["id"], state="failed", error="Adults", error_code="adult")
    assert admin_client.post(story + "/check", json={"adult": True}).get_json()["state"] == "waiting"
    assert stories.get(body["id"])["adult"] == 1

    stories.record_import(stories.get(body["id"])["client_ref"], 1)
    assert admin_client.post(story + "/pause", json={"paused": True}).get_json()["state"] == "paused"
    assert admin_client.post(story + "/pause", json={"paused": "no"}).status_code == 400
    assert admin_client.post(story + "/check", json={}).get_json()["state"] == "following"
    assert [s["book_id"] for s in admin_client.get(URL).get_json()["items"]] == [1]
    assert admin_client.delete(story).status_code == 204
    assert admin_client.delete(story).status_code == 404


@pytest.mark.parametrize("link", ["", None, 5, "royalroad", "javascript:alert(1)", "ftp://a.b/c", "file:///etc/passwd",
                                  "https://me:pw@a.b/c", "https://a.b/" + "x" * 2000, "https://a.b/c d", "http://[::1"])
def test_not_a_link(admin_client, on, link):
    assert admin_client.post(URL, json={"url": link}).status_code == 400
    assert on == []


def test_a_library_that_takes_no_books(admin_client, on):
    assert admin_client.post(URL, json={"url": LINK, "libraries": [999]}).status_code == 400


def test_people_see_only_their_own(reader_client, api_app, on, monkeypatch):
    import cwa_web_stories as stories
    from cps.api import web_stories as api
    monkeypatch.setattr(api, "may_follow", lambda user=None: True)
    other = stories.add(LINK, user_id=1, user_name="admin")
    assert reader_client.get(URL).get_json()["items"] == []
    assert reader_client.delete(f"{URL}/{other['id']}").status_code == 404
    assert reader_client.post(f"{URL}/{other['id']}/check", json={}).status_code == 404
