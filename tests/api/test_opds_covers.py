# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Covers in the OPDS catalog, for apps that ask for them without the password."""

import base64
import xml.etree.ElementTree as ET

import pytest

pytestmark = pytest.mark.unit

ATOM = "{http://www.w3.org/2005/Atom}"
DUNE, SECRET_DIARY = 1, 5   # reader may not see the tag of "Secret Diary"


def basic(name, password="secret123"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


ADMIN, READER = basic("admin", "admin123"), basic("reader")


def user(name):
    from cps import ub
    return ub.session.query(ub.User).filter(ub.User.name == name).one()


@pytest.fixture(autouse=True)
def covers(api_app, monkeypatch):
    """Answers with the title of the book the cover was looked up for."""
    from cps import config, helper
    monkeypatch.setattr(config, "config_anonbrowse", 0)
    monkeypatch.setattr(helper, "get_book_cover_internal",
                        lambda book, resolution=None: book.title if book else "no such book")


@pytest.fixture
def ask(api_app):
    """A request from an app that keeps no cookies."""
    def _ask(url, headers=None):
        resp = api_app.test_client().get(url, headers=headers)
        return resp.status_code, resp.get_data(as_text=True)
    return _ask


def links(ask, headers):
    status, xml = ask("/opds/new", headers)
    assert status == 200
    found = {}
    for entry in ET.fromstring(xml).iter(ATOM + "entry"):
        hrefs = {link.get("href") for link in entry.iter(ATOM + "link")
                 if link.get("rel").startswith("http://opds-spec.org/image")}
        assert len(hrefs) == 1
        found[entry.find(ATOM + "title").text] = hrefs.pop()
    return found


def test_the_links_in_the_catalog_open_without_a_password(ask):
    for headers in (ADMIN, READER):
        found = links(ask, headers)
        assert "Dune" in found
        for title, href in found.items():
            assert ask(href) == (200, title)
    assert links(ask, READER) == links(ask, READER)   # apps keep pictures by address


def test_without_a_key_the_password_is_still_needed(ask):
    assert ask(f"/opds/cover/{DUNE}")[0] == 401
    assert ask(f"/opds/cover/{DUNE}", ADMIN) == (200, "Dune")


def test_a_key_opens_one_book_for_one_person(ask):
    key = links(ask, ADMIN)["Dune"].partition("?")[2]
    assert ask(f"/opds/cover/{DUNE}?{key}")[0] == 200
    assert ask(f"/opds/cover/2?{key}")[0] == 401
    assert ask(f"/opds/new?{key}")[0] == 401
    signature = key.partition("-")[2]
    assert ask(f"/opds/cover/{DUNE}?key={user('reader').id}-{signature}")[0] == 401


@pytest.mark.parametrize("key", ["", "x", "1", "1-", "-abc", "999999-abc", "9" * 40 + "-a", "²-a", "1-é"])
def test_a_made_up_key_opens_nothing(ask, key):
    from urllib.parse import quote
    assert ask(f"/opds/cover/{DUNE}?key={quote(key)}")[0] == 401


def test_the_key_shows_no_more_than_its_owner_may_see(ask):
    from cps import ub
    href = links(ask, READER)["Dune"]
    reader, before = user("reader"), user("reader").denied_tags
    try:
        reader.denied_tags = "Private,Science Fiction"
        ub.session.commit()
        assert ask(href) == (200, "no such book")
    finally:
        user("reader").denied_tags = before
        ub.session.commit()


def test_a_new_password_ends_the_old_keys(ask):
    from cps import ub
    href, before = links(ask, READER)["Dune"], user("reader").password
    try:
        user("reader").password = "another hash"
        ub.session.commit()
        assert ask(href)[0] == 401
    finally:
        user("reader").password = before
        ub.session.commit()


def test_the_password_wins_over_the_key(ask):
    href = links(ask, ADMIN)["Secret Diary"]
    assert ask(href) == (200, "Secret Diary")
    assert ask(href, READER) == (200, "no such book")


def test_guests_get_plain_links_and_a_key_still_counts(ask, monkeypatch):
    from cps import config, ub
    href = links(ask, ADMIN)["Secret Diary"]
    monkeypatch.setattr(config, "config_anonbrowse", 1)
    assert links(ask, None)["Dune"] == f"/opds/cover/{DUNE}"
    guest, before = user("Guest"), user("Guest").denied_tags
    try:
        guest.denied_tags = "Private"
        ub.session.commit()
        assert ask(f"/opds/cover/{SECRET_DIARY}") == (200, "no such book")
        assert ask(href) == (200, "Secret Diary")
    finally:
        user("Guest").denied_tags = before
        ub.session.commit()
