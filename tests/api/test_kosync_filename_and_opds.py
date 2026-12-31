# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""KOReader's "Filename" document matching, and sync passwords opening the OPDS catalog."""

import base64
import hashlib
import sys

import os

import pytest

pytestmark = pytest.mark.unit

PROGRESS = "/kosync/syncs/progress"


def md5(text):
    return hashlib.md5(text.encode()).hexdigest()


@pytest.fixture(autouse=True)
def sync_on(api_app, monkeypatch):
    from cps import ub
    from cps.api import koreader
    from cps.progress_syncing import filename_match, login_pacing, settings, web_reader
    from cps.progress_syncing.models import KOSyncAppPassword, KOSyncDocumentLink, KOSyncProgress
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    for module in (koreader, kosync, web_reader, settings):
        monkeypatch.setattr(module, "is_koreader_sync_enabled", lambda: True)
    filename_match._misses.clear()
    login_pacing.reset()
    yield
    ub.session.rollback()
    for model in (KOSyncDocumentLink, KOSyncProgress, KOSyncAppPassword):
        model.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
        ub.session.query(model).delete()
    ub.session.query(ub.ReadBook).delete()
    ub.session.commit()
    login_pacing.reset()


def password_for(name="reader"):
    from cps import ub
    from cps.progress_syncing.sync_password import add_sync_password
    user = ub.session.query(ub.User).filter(ub.User.name == name).one()
    return add_sync_password(user.id, "Kobo")


def basic(password, name="reader"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


class TestFilenameMatching:
    @pytest.mark.parametrize("name", [
        "Dune.epub",                       # the file as the library stores it
        "Frank Herbert - Dune.epub",       # KOReader's OPDS download
        "Dune - Frank Herbert.epub",       # a browser download from CWA
        "Dune Messiah - Frank Herbert.pdf",
    ])
    def test_likely_names_find_the_book(self, api_app, name):
        from cps.progress_syncing.filename_match import find_by_digest
        expected = 2 if "Messiah" in name else 1
        assert find_by_digest(md5(name))[0] == expected

    def test_unknown_and_wrong_extension_names_miss(self, api_app):
        from cps.progress_syncing.filename_match import find_by_digest
        assert find_by_digest(md5("Some Other Book.epub")) is None
        assert find_by_digest(md5("Dune.mobi")) is None

    def test_fat_storage_names(self):
        from cps.progress_syncing.filename_match import candidate_names
        names = candidate_names('What? A "Title": Part/2', ["A. Author"], "", "EPUB")
        assert "A. Author - What_ A _Title__ Part_2.epub" in names        # FAT: \\/:*?"<>| replaced
        assert 'A. Author - What? A "Title": Part_2.epub' in names        # elsewhere only "/" is
        assert "Unknown Author - X.kepub.epub" in candidate_names("X", [], "", "KEPUB")

    def test_progress_from_a_filename_device_reaches_the_book(self, client):
        from cps import ub
        from cps.progress_syncing.models import KOSyncProgress
        row, password = password_for()
        headers = {"x-auth-user": "reader", "x-auth-key": md5(password),
                   "accept": "application/vnd.koreader.v1+json"}
        document = md5("Frank Herbert - Dune.epub")
        body = {"document": document, "progress": "/body/DocFragment[3]", "percentage": 0.42,
                "device": "Kobo", "device_id": "k1"}
        assert client.put(PROGRESS, json=body, headers=headers).status_code == 200
        saved = ub.session.query(KOSyncProgress).filter(KOSyncProgress.device_id == "k1").one()
        assert saved.document == "1"
        got = client.get(f"{PROGRESS}/{document}", headers=headers).get_json()
        assert got["percentage"] == pytest.approx(0.42)
        assert got["device_id"] == "k1"

    def test_a_device_without_an_id_gets_none_back(self, client):
        """KOReader's own server leaves the field out, and some apps refuse a null."""
        _row, password = password_for()
        headers = {"x-auth-user": "reader", "x-auth-key": md5(password),
                   "accept": "application/vnd.koreader.v1+json"}
        document = md5("a book that isn't here")
        body = {"document": document, "progress": "x", "percentage": 0.42, "device": "Kobo"}
        assert client.put(PROGRESS, json=body, headers=headers).status_code == 200
        got = client.get(f"{PROGRESS}/{document}", headers=headers).get_json()
        assert got["device"] == "Kobo" and "device_id" not in got


    def test_an_epub_save_gives_the_kobo_the_place(self, client, monkeypatch):
        kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
        given = []
        monkeypatch.setattr(kosync, "_give_kobo_koreader_place", lambda *a: given.append(a))
        row, password = password_for()
        headers = {"x-auth-user": "reader", "x-auth-key": md5(password),
                   "accept": "application/vnd.koreader.v1+json"}
        body = {"document": md5("Frank Herbert - Dune.epub"), "progress": "/body/DocFragment[3]/body/p[2]/text().0",
                "percentage": 0.42, "device": "Kobo", "device_id": "k1"}
        assert client.put(PROGRESS, json=body, headers=headers).status_code == 200
        assert [(book_id, xpointer) for _user, book_id, xpointer in given] == [(1, body["progress"])]


class TestOpdsFormats:
    def test_kepub_is_not_listed_as_a_second_epub(self, client):
        # KOReader labels each acquisition link by its title or type: with KEPUB sent as
        # application/epub+zip it showed two "EPUB" buttons and catalog sync fetched both.
        import re
        from reader_books import make_book, remove_book
        book_id = make_book("Two Formats", {"EPUB": b"epub", "KEPUB": b"kepub"})
        try:
            row, password = password_for()
            resp = client.get("/opds/new", headers=basic(password))
            assert resp.status_code == 200
            feed = resp.get_data(as_text=True)
            links = {m.group(1): m.group(0) for m in re.finditer(
                r'<link rel="http://opds-spec.org/acquisition" href="[^"]*/download/%d/(\w+)/"[^>]*>' % book_id, feed)}
            assert set(links) == {"epub", "kepub"}
            assert 'type="application/epub+zip"' in links["epub"] and 'title="EPUB"' in links["epub"]
            assert 'type="application/kepub+zip"' in links["kepub"] and 'title="KEPUB"' in links["kepub"]
        finally:
            remove_book(book_id)


    def test_summary_keeps_paragraphs_apart(self, api_app):
        # Readest showed "Oversized EditionThe Adventures of..." for two paragraphs.
        from cps.jinjia import plaintext_filter
        html = "<p>Oversized Edition</p><p>The Adventures of <b>Sherlock</b> Holmes<br/>by Doyle</p>"
        assert plaintext_filter(html) == "Oversized Edition The Adventures of Sherlock Holmes by Doyle"
        assert plaintext_filter(None) == ""
        with open(os.path.join(os.path.dirname(__file__), "..", "..", "cps", "templates", "feed.xml")) as f:
            assert "comments[0].text|plaintext" in f.read()


class TestOpdsWithSyncPassword:
    def test_sync_password_opens_the_catalog(self, client):
        row, password = password_for()
        assert client.get("/opds/", headers=basic(password)).status_code == 200
        assert client.get("/opds/", headers=basic("secret123")).status_code == 200  # the account password still works

    def test_removed_or_wrong_passwords_do_not(self, client):
        from cps.progress_syncing.sync_password import revoke_sync_password
        row, password = password_for()
        assert client.get("/opds/", headers=basic(password, name="admin")).status_code == 401  # someone else's
        revoke_sync_password(row.user_id, row.id)
        assert client.get("/opds/", headers=basic(password)).status_code == 401

    def test_a_request_without_credentials_is_not_a_failed_login(self, client, monkeypatch):
        from cps import usermanagement
        warned = []
        monkeypatch.setattr(usermanagement.log, "warning", lambda *a, **k: warned.append(a))
        assert client.get("/opds/").status_code == 401
        assert warned == []
        assert client.get("/opds/", headers=basic("wrong")).status_code == 401
        assert any("OPDS Login failed" in a[0] for a in warned)

    def test_not_while_sync_is_off(self, client, monkeypatch):
        from cps.progress_syncing import settings
        row, password = password_for()
        monkeypatch.setattr(settings, "is_koreader_sync_enabled", lambda: False)
        assert client.get("/opds/", headers=basic(password)).status_code == 401
