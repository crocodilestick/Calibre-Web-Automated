# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The OPDS catalog as a library home: Continue reading, Recently added, your own shelves."""

import base64
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.unit

ATOM = "{http://www.w3.org/2005/Atom}"


def basic(name="reader", password="secret123"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


def titles(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return [e.find(ATOM + "title").text for e in ET.fromstring(resp.data).iter(ATOM + "entry")]


def uid(name):
    from cps import ub
    return ub.session.query(ub.User).filter(ub.User.name == name).one().id


@pytest.fixture(autouse=True)
def clean(api_app):
    from cps import ub
    from cps.progress_syncing.models import KOSyncProgress
    KOSyncProgress.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
    yield
    ub.session.rollback()
    ub.session.query(KOSyncProgress).delete()
    ub.session.query(ub.ReadBook).delete()
    for shelf in ub.session.query(ub.Shelf).filter(ub.Shelf.name.like("Home %")).all():
        ub.session.delete(shelf)
    user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    user.view_settings = {}
    ub.session.commit()


def reading(book_id, status, when):
    from cps import ub
    ub.session.add(ub.ReadBook(user_id=uid("reader"), book_id=book_id, read_status=status, last_modified=when))
    ub.session.commit()


def place(document, percentage, when, user="reader"):
    from cps import ub
    from cps.progress_syncing.models import KOSyncProgress
    ub.session.add(KOSyncProgress(user_id=uid(user), document=document, progress="/body", percentage=percentage,
                                  device="Kobo", device_id="k1", timestamp=when))
    ub.session.commit()


NOW = datetime.now(timezone.utc)


class TestHome:
    def test_home_opens_with_reading_recent_and_own_shelves(self, client):
        from cps import ub
        ub.session.add_all([ub.Shelf(name="Home Holiday", is_public=0, user_id=uid("reader")),
                            ub.Shelf(name="Home Admin only", is_public=0, user_id=uid("admin"))])
        ub.session.commit()
        listed = titles(client.get("/opds/", headers=basic()))
        assert listed[:3] == ["Continue reading", "Recently added Books", "Home Holiday"]
        assert "Home Admin only" not in listed
        assert listed.index("Authors") < listed.index("Series") < listed.index("Alphabetical Books")

    def test_hidden_own_shelves_stay_off_the_home(self, client):
        from cps import ub
        ub.session.add(ub.Shelf(name="Home Holiday", is_public=0, user_id=uid("reader")))
        user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
        user.view_settings = {"opds": {"hidden_entries": ["my_shelves", "reading"]}}
        ub.session.commit()
        listed = titles(client.get("/opds/", headers=basic()))
        assert "Home Holiday" not in listed and "Continue reading" not in listed

    def test_saved_order_gains_new_entries_on_top(self):
        from cps.opds import normalize_opds_root_order
        order = normalize_opds_root_order(["books", "authors"])
        assert order[:4] == ["reading", "my_shelves", "books", "authors"]
        assert normalize_opds_root_order([])[:2] == ["reading", "recent"]


class TestContinueReading:
    def test_newest_place_first_across_sources(self, client):
        from cps import ub
        reading(1, ub.ReadBook.STATUS_IN_PROGRESS, NOW - timedelta(days=2))
        place("2", 40.0, NOW - timedelta(hours=1))
        assert titles(client.get("/opds/reading", headers=basic())) == ["Dune Messiah", "Dune"]

    def test_finished_unread_and_hidden_books_drop_out(self, client):
        from cps import ub
        place("1", 55.0, NOW - timedelta(days=1))
        reading(1, ub.ReadBook.STATUS_FINISHED, NOW)          # marked read after the place
        place("3", 100.0, NOW)                                 # finished on the device
        place("5", 20.0, NOW)                                  # tag "Private" is denied to reader
        place("2", 30.0, NOW, user="admin")                    # someone else's book
        assert titles(client.get("/opds/reading", headers=basic())) == []

    def test_a_place_after_marking_unread_counts_again(self, client):
        from cps import ub
        reading(3, ub.ReadBook.STATUS_UNREAD, NOW - timedelta(days=1))
        place("3", 12.0, NOW)
        assert titles(client.get("/opds/reading", headers=basic())) == ["Emma"]

    def test_fingerprint_places_resolve_to_books(self, client, monkeypatch):
        import sys
        kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
        monkeypatch.setattr(kosync, "get_book_by_checksum",
                            lambda doc, version=None, by_filename=True: (3, "EPUB", "Emma", "", "1") if doc == "abc" else (None,) * 5)
        place("abc", 64.0, NOW)
        place("unknown", 64.0, NOW)
        assert titles(client.get("/opds/reading", headers=basic())) == ["Emma"]

    def test_needs_a_signed_in_user(self, client):
        assert client.get("/opds/reading").status_code == 401


def test_opds_search_finds_isbn_with_q(client):
    """#261: ?q= works like ?query=, and an exact ISBN (hyphens or not) finds its book."""
    from cps import calibre_db, db
    title = calibre_db.session.query(db.Books.title).filter(db.Books.id == 1).scalar()
    assert titles(client.get("/opds/search?q=9780441013593", headers=basic())) == [title]
    assert titles(client.get("/opds/search?query=978-0-441-01359-3", headers=basic())) == [title]


def test_every_book_links_a_cover(client):
    """A book without a cover gets the drawn one, so its entry links a cover too."""
    resp = client.get("/opds/new", headers=basic())
    entries = [e for e in ET.fromstring(resp.data).iter(ATOM + "entry")]
    covers = [[l.get("href") for l in e.iter(ATOM + "link") if l.get("rel") == "http://opds-spec.org/image"]
              for e in entries]
    assert entries and all(len(c) == 1 for c in covers)
    for (href,) in covers:
        cover = client.get(href, headers=basic())
        assert cover.status_code == 200 and cover.mimetype == "image/jpeg"
        assert cover.data[:3] == b"\xff\xd8\xff"
