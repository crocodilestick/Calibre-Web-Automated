# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Grimmory-compatible bridge Readest's "Grimmory" integration talks to (/grimmory)."""

import os
import sys
from unittest.mock import Mock

import pytest

pytestmark = pytest.mark.unit

G = "/grimmory/api/v1"
CFI = "epubcfi(/6/4!/4/2/1:0,/1:20)"


@pytest.fixture(autouse=True)
def clean(api_app, monkeypatch):
    from cps import ub
    from cps.progress_syncing import login_pacing, settings, web_reader
    from cps.progress_syncing.models import KOSyncAppPassword, ReaderAnnotation
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    for module in (kosync, web_reader, settings):
        monkeypatch.setattr(module, "is_koreader_sync_enabled", lambda: False)
    login_pacing.reset()
    yield
    ub.session.rollback()
    for model in (ReaderAnnotation, KOSyncAppPassword):
        model.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
        ub.session.query(model).delete()
    # Reading progress also writes Kobo state, which later tests would read as a device ahead.
    for model in (ub.KoboBookmark, ub.KoboStatistics, ub.KoboReadingState, ub.ReadBook, ub.Bookmark):
        ub.session.query(model).delete()
    ub.session.commit()
    login_pacing.reset()


def token(client, name="reader", password="secret123"):
    got = client.post(f"{G}/auth/login", json={"username": name, "password": password})
    assert got.status_code == 200, got.get_data(as_text=True)
    return {"Authorization": "Bearer " + got.get_json()["accessToken"]}


def sync_password(name="reader"):
    from cps import ub
    from cps.progress_syncing.sync_password import add_sync_password
    user = ub.session.query(ub.User).filter(ub.User.name == name).one()
    return add_sync_password(user.id, "Readest")


class TestSignIn:
    def test_login_with_account_or_sync_password(self, client):
        assert client.get(f"{G}/version", headers=token(client)).status_code == 200
        row, password = sync_password()
        assert client.get(f"{G}/version", headers=token(client, password=password)).status_code == 200

    def test_bad_login_and_bad_tokens(self, client):
        assert client.post(f"{G}/auth/login", json={"username": "reader", "password": "x"}).status_code == 401
        assert client.get(f"{G}/version").status_code == 401
        assert client.get(f"{G}/version", headers={"Authorization": "Bearer nope"}).status_code == 401

    def test_removing_the_sync_password_ends_its_token(self, client):
        from cps import ub
        row, password = sync_password()
        headers = token(client, password=password)
        ub.session.delete(row)
        ub.session.commit()
        assert client.get(f"{G}/version", headers=headers).status_code == 401

    def test_wrong_passwords_are_paced(self, client):
        codes = [client.post(f"{G}/auth/login", json={"username": "reader", "password": f"w{i}"}).status_code
                 for i in range(12)]
        assert codes[-1] == 429


class TestBooks:
    def test_list_hides_what_the_user_cannot_see(self, client):
        books = client.get(f"{G}/books", headers=token(client)).get_json()
        ids = [b["id"] for b in books]
        assert 5 not in ids and {1, 2, 3}.issubset(ids)
        dune2 = next(b for b in books if b["id"] == 2)
        assert dune2["primaryFile"]["bookType"] == "EPUB"
        assert dune2["alternativeFormats"][0]["bookType"] == "PDF"
        assert dune2["primaryFile"]["fileSizeKb"] == 1  # 2000 bytes
        assert dune2["metadata"]["authors"] == ["Frank Herbert"]

    def test_content_answers_ranges(self, client, api_app):
        from cps import config
        folder = os.path.join(config.get_book_path(), "Jane Austen", "Emma (3)")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "Emma.epub"), "wb") as f:
            f.write(bytes(range(256)) * 8)
        got = client.get(f"{G}/books/3/content?bookType=EPUB", headers={**token(client), "Range": "bytes=10-19"})
        assert got.status_code == 206
        assert got.data == bytes(range(10, 20))
        assert got.headers["Content-Range"] == "bytes 10-19/2048"
        assert client.get(f"{G}/books/5/content", headers=token(client)).status_code == 404

    def test_content_is_the_file_a_download_gives(self, client, api_app, monkeypatch, tmp_path):
        """With "embed metadata" on, a CWA download is calibredb's export, not the stored
        file. Readest matches its copy to a Grimmory book by size and by hashing ranges of
        /content, so the bridge must size and serve those same bytes."""
        from cps import config, embed_helper
        folder = os.path.join(config.get_book_path(), "Jane Austen", "Emma (3)")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "Emma.epub"), "wb") as f:
            f.write(b"s" * 5000)
        exported = bytes(range(256)) * 12  # 3072 bytes: metadata written in
        calls = []

        def export(book_id, book_format):
            calls.append((book_id, book_format))
            out = tmp_path / "export-{}".format(len(calls))
            out.mkdir()
            (out / "Emma - Jane Austen.epub").write_bytes(exported)
            return str(out), "Emma - Jane Austen"

        monkeypatch.setattr(embed_helper, "do_calibre_export", export)
        monkeypatch.setattr(config, "config_embed_metadata", 1, raising=False)
        monkeypatch.setattr(type(config), "config_binariesdir", property(lambda self: "/usr/bin"))
        headers = token(client)
        got = client.get(f"{G}/books/3/content?bookType=EPUB", headers={**headers, "Range": "bytes=10-19"})
        assert got.status_code == 206
        assert got.data == exported[10:20]
        assert got.headers["Content-Range"] == "bytes 10-19/3072"
        assert client.get(f"{G}/books/3/content?bookType=EPUB", headers=headers).data == exported
        emma = next(b for b in client.get(f"{G}/books", headers=headers).get_json() if b["id"] == 3)
        assert emma["primaryFile"]["fileSizeKb"] == 3
        assert calls == [(3, "epub")]  # exported once, then served from the cache

    def test_listed_size_is_the_stored_file_without_embedding(self, client, api_app, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_embed_metadata", 0, raising=False)
        folder = os.path.join(config.get_book_path(), "Jane Austen", "Emma (3)")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "Emma.epub"), "wb") as f:
            f.write(b"s" * 5000)
        emma = next(b for b in client.get(f"{G}/books", headers=token(client)).get_json() if b["id"] == 3)
        assert emma["primaryFile"]["fileSizeKb"] == 4

    @pytest.mark.parametrize("percent, expected", [(85.4, 85), (100, 100)])
    def test_readest_progress_reaches_hardcover(self, client, monkeypatch, percent, expected):
        from cps import kobo
        push = Mock()
        monkeypatch.setattr(kobo, "push_reading_state_to_hardcover", push)
        body = {"bookId": 3, "fileProgress": {"bookFileId": 1, "positionData": CFI,
                                             "progressPercent": percent}}
        assert client.post(f"{G}/books/progress", json=body, headers=token(client)).status_code == 200
        push.assert_called_once()
        user, book, percentage = push.call_args.args
        assert (user.name, book.id, percentage) == ("reader", 3, expected)

    def test_progress_and_status(self, client):
        headers = token(client)
        body = {"bookId": 3, "fileProgress": {"bookFileId": 1, "positionData": CFI, "progressPercent": 42.5}}
        assert client.post(f"{G}/books/progress", json=body, headers=headers).status_code == 200
        book = client.get(f"{G}/books/3", headers=headers).get_json()
        assert book["epubProgress"]["cfi"] == CFI
        assert book["readStatus"] == "READING"
        assert client.post(f"{G}/books/status", json={"bookIds": [3], "status": "READ"},
                           headers=headers).status_code == 200
        assert client.get(f"{G}/books/3", headers=headers).get_json()["readStatus"] == "READ"
        # Readest pushes its place again after "Mark as finished": that is no re-read.
        body["fileProgress"]["progressPercent"] = 42.7
        assert client.post(f"{G}/books/progress", json=body, headers=headers).status_code == 200
        assert client.get(f"{G}/books/3", headers=headers).get_json()["readStatus"] == "READ"
        # Reading on from somewhere else is.
        body["fileProgress"]["progressPercent"] = 3
        assert client.post(f"{G}/books/progress", json=body, headers=headers).status_code == 200
        assert client.get(f"{G}/books/3", headers=headers).get_json()["readStatus"] == "READING"
        # The web reader names the app that saved the place, not "this browser".
        web = client.application.test_client()
        assert web.post("/api/v1/auth/login", json={"username": "reader", "password": "secret123"}).status_code == 200
        start = web.get("/api/v1/books/3/reader").get_json()["start"]
        assert (start["source"], start.get("device")) == ("web", "Readest")
        # A PDF page is not an error, just not kept.
        pdf = {"bookId": 4, "fileProgress": {"bookFileId": 9, "positionData": "12", "progressPercent": 5}}
        assert client.post(f"{G}/books/progress", json=pdf, headers=headers).status_code == 200


class TestAnnotations:
    def test_highlight_life_cycle_shared_with_the_native_api(self, client):
        import base64
        headers = token(client)
        body = {"bookId": 3, "cfi": CFI, "text": "It is a truth", "color": "#FACC15", "style": "highlight",
                "note": "First", "chapterTitle": "Chapter 1"}
        made = client.post(f"{G}/annotations", json=body, headers=headers).get_json()
        assert made["cfi"] == CFI and made["note"] == "First" and "Z" not in made["createdAt"]
        assert client.post(f"{G}/annotations", json=body, headers=headers).status_code == 409

        put = client.put(f"{G}/annotations/{made['id']}", json={"note": "Edited", "color": None}, headers=headers)
        assert put.get_json()["note"] == "Edited" and put.get_json()["color"] == "#FACC15"

        native = client.get("/api/sync/v1/books/3/annotations", headers={
            "Authorization": "Basic " + base64.b64encode(b"reader:secret123").decode()}).get_json()
        assert native["annotations"][0]["note"] == "Edited"
        assert native["annotations"][0]["device"] == "Readest"

        assert client.delete(f"{G}/annotations/{made['id']}", headers=headers).status_code == 204
        assert client.get(f"{G}/annotations/book/3", headers=headers).get_json() == []
        # A deleted one can be made again at the same place.
        assert client.post(f"{G}/annotations", json=body, headers=headers).status_code == 200

    def test_colours_are_names_here_and_hex_in_readest(self, client):
        from cps import ub
        from cps.progress_syncing.models import ReaderAnnotation
        headers = token(client)
        body = {"bookId": 3, "cfi": CFI, "text": "x", "color": "#A78BFA"}
        made = client.post(f"{G}/annotations", json=body, headers=headers).get_json()
        row = ub.session.get(ReaderAnnotation, made["id"])
        assert (made["color"], row.color) == ("#A78BFA", "violet")

        def kept(stored, sent):
            row.color = stored
            ub.session.commit()
            (got,) = client.get(f"{G}/annotations/book/3", headers=headers).get_json()
            client.put(f"{G}/annotations/{made['id']}", json={"color": sent or got["color"]}, headers=headers)
            ub.session.refresh(row)
            return got["color"], row.color

        assert kept("red", None) == ("#F87171", "red")
        assert kept("purple", None) == ("#A78BFA", "purple")  # KOReader's own is not renamed
        assert kept("orange", "#4ade80") == ("#FACC15", "green")
        assert kept("#123456", None) == ("#123456", "#123456")  # a colour of the reader's own

    def test_bookmarks(self, client):
        headers = token(client)
        made = client.post(f"{G}/bookmarks", json={"bookId": 3, "cfi": CFI, "title": "Here"}, headers=headers)
        bid = made.get_json()["id"]
        client.put(f"{G}/bookmarks/{bid}", json={"notes": "Come back"}, headers=headers)
        listed = client.get(f"{G}/bookmarks/book/3", headers=headers).get_json()
        assert listed == [{**listed[0], "title": "Here", "notes": "Come back", "cfi": CFI}]
        assert client.get(f"{G}/annotations/book/3", headers=headers).get_json() == []  # kinds stay apart

    def test_other_users_and_hidden_books(self, client):
        made = client.post(f"{G}/annotations", json={"bookId": 3, "cfi": CFI, "text": "x"},
                           headers=token(client)).get_json()
        admin = token(client, "admin", "admin123")
        assert client.put(f"{G}/annotations/{made['id']}", json={"note": "x"}, headers=admin).status_code == 404
        assert client.get(f"{G}/annotations/book/3", headers=admin).get_json() == []
        assert client.post(f"{G}/annotations", json={"bookId": 5, "cfi": CFI, "text": "x"},
                           headers=token(client)).status_code == 404

    def test_unkept_parts_answer_politely(self, client):
        headers = token(client)
        assert client.get("/grimmory/api/v2/book-notes/book/3", headers=headers).get_json() == []
        assert client.post("/grimmory/api/v2/book-notes", json={}, headers=headers).status_code == 501
        assert client.get(f"{G}/reading-sessions/book/3?page=0&size=100", headers=headers).get_json()["content"] == []


def test_the_file_needs_the_download_permission(client):
    from cps import constants, ub
    user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    role = user.role
    headers = token(client)
    try:
        user.role = role & ~constants.ROLE_DOWNLOAD
        ub.session.commit()
        assert client.get(f"{G}/books/1", headers=headers).status_code == 200
        assert client.get(f"{G}/books/1/content", headers=headers).status_code == 403
    finally:
        user.role = role
        ub.session.commit()
