# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A file CWA has no fingerprint for is matched to its book by the title and author the app sends."""

import hashlib
import sys

import pytest

from conftest import PASSWORD

pytestmark = pytest.mark.unit

PROGRESS = "/kosync/syncs/progress"
SYNC_PASSWORD = "/api/v1/koreader/sync-password"


@pytest.fixture(autouse=True)
def sync_on(api_app, monkeypatch):
    from cps import ub
    from cps.api import koreader
    from cps.progress_syncing import document_links, web_reader
    from cps.progress_syncing.models import KOSyncDocumentLink, KOSyncProgress
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    for module in (koreader, kosync, web_reader):
        monkeypatch.setattr(module, "is_koreader_sync_enabled", lambda: True)
    document_links._misses.clear()
    yield
    ub.session.rollback()
    for model in (KOSyncDocumentLink, KOSyncProgress):
        ub.session.query(model).delete()
    ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.token_type == 2).delete()
    ub.session.query(ub.ReadBook).delete()
    ub.session.commit()


@pytest.fixture
def readest(api_app, reader_client):
    """Readest: KOSync headers with the sync password."""
    password = reader_client.post(SYNC_PASSWORD).get_json()["password"]
    headers = {"x-auth-user": "reader", "x-auth-key": hashlib.md5(password.encode()).hexdigest(),
               "accept": "application/vnd.koreader.v1+json"}
    client = api_app.test_client()

    def put(document, metadata=None, percentage=0.31):
        body = {"document": document, "progress": "epubcfi(/6/14!/4/2/1:0)", "percentage": percentage,
                "device": "Readest (Android)", "device_id": "readest-1"}
        if metadata is not None:
            body["metadata"] = metadata
        return client.put(PROGRESS, json=body, headers=headers)

    def get(document):
        return client.get(f"{PROGRESS}/{document}", headers=headers)

    return put, get


def doc(n):
    return hashlib.md5(f"unknown-file-{n}".encode()).hexdigest()


def test_unknown_file_is_matched_by_title_and_author(readest, reader_client):
    put, get = readest
    resp = put(doc(1), {"title": "Dune", "authors": "Frank Herbert", "filename": "Dune.epub"})
    assert resp.status_code == 200
    assert resp.get_json()["calibre_book_id"] == 1

    # Later requests need no metadata: the fingerprint is remembered.
    assert put(doc(1), percentage=0.42).get_json()["calibre_book_id"] == 1
    body = get(doc(1)).get_json()
    assert (body["calibre_book_id"], body["percentage"], body["device"]) == (1, pytest.approx(0.42), "Readest (Android)")

    # The web reader finds the place too.
    start = reader_client.get("/api/v1/books/1/reader").get_json()["start"]
    assert (start["source"], start["device"]) == ("koreader", "Readest (Android)")


@pytest.mark.parametrize("metadata", [
    {"title": "DUNE", "authors": "Herbert, Frank"},
    {"title": "Dune: The Novel", "authors": "Frank Herbert\nSomeone Else"},
    {"title": "Dune"},
    {"title": "Dune", "authors": ["Frank Herbert"]},
])
def test_names_are_compared_loosely(readest, metadata):
    put, __ = readest
    assert put(doc(2), metadata).get_json().get("calibre_book_id") == 1


@pytest.mark.parametrize("metadata", [
    {"title": "Dune", "authors": "Brian Herbert Kevin Anderson Somebody"},
    {"title": "Dune", "authors": "Jane Austen"},
    {"title": "Dune", "filename": "Dune.pdf"},  # Dune has no PDF
    {"title": "Children of Dune"},
    {"title": ""},
    {"authors": "Frank Herbert"},
    "Dune",
])
def test_no_link_without_one_clear_match(readest, metadata):
    from cps import ub
    from cps.progress_syncing.models import KOSyncDocumentLink
    put, __ = readest
    resp = put(doc(3), metadata)
    assert resp.status_code == 200
    assert "calibre_book_id" not in resp.get_json()
    assert ub.session.query(KOSyncDocumentLink).count() == 0


def test_without_metadata_nothing_changes(readest):
    put, get = readest
    assert "calibre_book_id" not in put(doc(4)).get_json()
    assert "calibre_book_id" not in get(doc(4)).get_json()


def test_a_place_saved_before_the_match_moves_to_the_book(readest, reader_client):
    from cps import ub
    from cps.progress_syncing.models import KOSyncProgress
    put, __ = readest
    put(doc(5), percentage=0.1)
    put(doc(5), {"title": "Dune", "authors": "Frank Herbert"}, percentage=0.2)
    rows = ub.session.query(KOSyncProgress).all()
    assert [(r.document, r.percentage) for r in rows] == [("1", pytest.approx(20.0))]


def test_two_matching_books_link_neither(api_app, monkeypatch):
    from cps.progress_syncing import document_links
    from cps import calibre_db
    from cps.db import Books
    dune = calibre_db.session.query(Books).get(1)
    monkeypatch.setattr(dune, "title", "Dune Messiah")  # now two "Dune Messiah" by Frank Herbert
    try:
        assert document_links.find_book({"title": "Dune Messiah", "authors": "Frank Herbert"}) is None
    finally:
        calibre_db.session.rollback()


def test_an_exact_title_wins_over_a_filename_title_collision(api_app, monkeypatch):
    # Titles built from file names carry the author before the first " - ", so
    # the subtitle-stripped key names the author and matches every volume of a
    # series. The book whose whole title is the one that was sent still wins.
    from cps.progress_syncing import document_links
    from cps import calibre_db
    from cps.db import Books
    dune = calibre_db.session.query(Books).get(1)
    other = calibre_db.session.query(Books).filter(Books.title == "Dune Messiah").first()
    monkeypatch.setattr(dune, "title", "Herbert, Frank - Dune 01 - Dune")
    monkeypatch.setattr(other, "title", "Herbert, Frank - Dune 02 - Dune Messiah")
    try:
        found = document_links.find_book({"title": "Herbert, Frank - Dune 01 - Dune",
                                          "authors": "Frank Herbert", "filename": "Dune.epub"})
        assert found == (1, "EPUB")
    finally:
        calibre_db.session.rollback()
