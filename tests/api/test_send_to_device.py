# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Send to device shelf and its OPDS feed for KOReader's "Sync catalog"."""

import base64
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.unit

ATOM = "{http://www.w3.org/2005/Atom}"
API = "/api/v1/koreader/send-to-device"
FEED = "/opds/send-to-device"


def basic(name="reader", password="secret123"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


def titles(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return [e.find(ATOM + "title").text for e in ET.fromstring(resp.data).iter(ATOM + "entry")]


def reader():
    from cps import ub
    return ub.session.query(ub.User).filter(ub.User.name == "reader").one()


@pytest.fixture(autouse=True)
def clean(api_app):
    yield
    from cps import ub
    ub.session.rollback()
    user = reader()
    for shelf in ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == user.id).all():
        ub.session.delete(shelf)
    user.view_settings = {}
    ub.session.commit()


def login(client):
    resp = client.post("/api/v1/auth/login", json={"username": "reader", "password": "secret123"})
    assert resp.status_code == 200


def test_create_once_then_reuse(client):
    login(client)
    assert client.get(API).get_json()["shelf"] is None
    made = client.post(API)
    assert made.status_code == 201
    body = made.get_json()
    assert body["shelf"]["name"] == "Send to device" and body["shelf"]["books"] == 0
    assert body["catalog_url"].endswith("/opds/send-to-device")
    again = client.post(API)
    assert again.status_code == 200 and again.get_json()["shelf"]["id"] == body["shelf"]["id"]
    assert client.get(API).get_json()["shelf"]["id"] == body["shelf"]["id"]


def test_a_deleted_shelf_is_made_again(client):
    from cps import ub
    login(client)
    first = client.post(API).get_json()["shelf"]["id"]
    ub.session.delete(ub.session.get(ub.Shelf, first))
    ub.session.commit()
    assert client.get(API).get_json()["shelf"] is None
    again = client.post(API)
    assert again.status_code == 201
    assert ub.session.get(ub.Shelf, again.get_json()["shelf"]["id"]).user_id == reader().id


def test_feed_lists_newest_added_first_and_hides_denied_books(client):
    from cps import ub
    from cps.send_to_device import send_shelf
    shelf = send_shelf(reader(), create=True)
    now = datetime.now(timezone.utc)
    for order, (book_id, age) in enumerate([(1, 3), (3, 1), (5, 0), (2, 2)]):  # 5 is tagged Private
        shelf.books.append(ub.BookShelf(book_id=book_id, order=order, date_added=now - timedelta(hours=age)))
    ub.session.commit()
    assert titles(client.get(FEED, headers=basic())) == ["Emma", "Dune Messiah", "Dune"]
    login(client)
    assert client.get(API).get_json()["shelf"]["books"] == 3


def test_feed_is_empty_without_a_shelf_and_needs_sign_in(client):
    assert titles(client.get(FEED, headers=basic())) == []
    assert client.get(FEED).status_code == 401


def test_someone_elses_shelf_id_is_ignored(client):
    from cps import ub
    admin_id = ub.session.query(ub.User).filter(ub.User.name == "admin").one().id
    theirs = ub.Shelf(name="Admin's", is_public=0, user_id=admin_id)
    ub.session.add(theirs)
    ub.session.commit()
    user = reader()
    user.view_settings = {"koreader": {"send_shelf": theirs.id}}
    ub.session.commit()
    try:
        assert titles(client.get(FEED, headers=basic())) == []
    finally:
        ub.session.delete(theirs)
        ub.session.commit()
