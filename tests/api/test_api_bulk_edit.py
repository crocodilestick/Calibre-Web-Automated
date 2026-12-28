# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/books/bulk/{summary,edit,download}: metadata and zips for a selection."""

import io
import zipfile

import pytest

from conftest import login
from test_api_edit import editor, scratch_book  # noqa: F401  (fixtures)
from test_api_actions import worker  # noqa: F401  (fixtures)

pytestmark = pytest.mark.unit


def _edit(client, **body):
    return client.post("/api/v1/books/bulk/edit", json=body)


def _book(client, book_id):
    return client.get("/api/v1/books/{}".format(book_id)).get_json()


class TestAccess:
    def test_unauthenticated(self, client):
        assert client.post("/api/v1/books/bulk/summary", json={"book_ids": [1]}).status_code == 401
        assert _edit(client, book_ids=[1], add_tags=["x"]).status_code == 401
        assert client.get("/api/v1/books/bulk/download?ids=1").status_code == 401

    def test_reader_cannot_edit(self, reader_client):
        assert _edit(reader_client, book_ids=[1], add_tags=["x"]).status_code == 403

    @pytest.mark.parametrize("body,code", [
        ({"book_ids": [], "add_tags": ["x"]}, "invalid_book_ids"),
        ({"book_ids": [1]}, "nothing_to_change"),
        ({"book_ids": [1], "set": {"title": "x"}}, "invalid_field"),
        ({"book_ids": [1], "add_tags": ["a,b"]}, "invalid_field"),
        ({"book_ids": [1], "series_numbering": {"mode": "sequential", "start": -1}}, "invalid_field"),
        ({"book_ids": [1], "set": {"series": ""}, "series_numbering": {"mode": "sequential"}}, "invalid_field"),
    ])
    def test_validation(self, admin_client, body, code):
        resp = admin_client.post("/api/v1/books/bulk/edit", json=body)
        assert resp.status_code == 400, resp.get_data(as_text=True)
        assert resp.get_json()["error"]["code"] == code


class TestSummary:
    def test_counts(self, admin_client):
        body = admin_client.post("/api/v1/books/bulk/summary", json={"book_ids": [1, 999999]}).get_json()
        assert body["count"] == 1 and body["book_ids"] == [1]
        assert {"name": "Science Fiction", "count": 1} in body["tags"]
        assert body["series"] == [{"name": "Dune", "count": 1}]
        assert body["languages"][0]["code"] == "eng"


class TestEdit:
    def test_add_and_remove_tags_keep_others(self, admin_client, scratch_book):
        admin_client.patch("/api/v1/books/{}".format(scratch_book), json={"tags": ["Keep", "Drop"]})
        resp = _edit(admin_client, book_ids=[scratch_book, 999999], add_tags=["New", "keep"], remove_tags=["drop"])
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["ok"] == [scratch_book]
        assert body["failed"][0]["id"] == 999999
        tags = sorted(t["name"] for t in _book(admin_client, scratch_book)["tags"])
        assert tags == ["Keep", "New"]

    def test_set_fields_and_number_series(self, admin_client, scratch_book):
        resp = _edit(admin_client, book_ids=[scratch_book],
                     set={"series": "Bulk Saga", "publisher": "Bulk House", "rating": 8, "pubdate": "2020-02-03"},
                     series_numbering={"mode": "sequential", "start": 4})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        book = _book(admin_client, scratch_book)
        assert book["series"]["name"] == "Bulk Saga"
        assert book["series_index"] == 4
        assert book["publishers"][0]["name"] == "Bulk House"
        assert book["rating"] == 8
        assert book["pubdate"].startswith("2020-02-03")

    def test_number_series_from_title(self, admin_client, scratch_book):
        """#299: the series number comes from the number in each title."""
        admin_client.patch("/api/v1/books/{}".format(scratch_book), json={"title": "Big Manga, Vol. 12"})
        resp = _edit(admin_client, book_ids=[scratch_book], set={"series": "Big Manga"},
                     series_numbering={"mode": "title"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert _book(admin_client, scratch_book)["series_index"] == 12

    def test_hidden_book_not_found_for_editor(self, api_app, editor):
        c = api_app.test_client()
        login(c, editor)
        from cps import calibre_db, db
        hidden = calibre_db.session.query(db.Books).join(db.Books.tags).filter(db.Tags.name == "Private").first()
        if hidden is None:
            pytest.skip("sample library has no Private book")
        body = _edit(c, book_ids=[hidden.id], add_tags=["x"]).get_json()
        assert body["failed"][0]["code"] == "not_found"


class TestDownload:
    def test_zip(self, admin_client, scratch_book):
        resp = admin_client.get("/api/v1/books/bulk/download?ids={}&format=pdf".format(scratch_book))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.mimetype == "application/zip"
        names = zipfile.ZipFile(io.BytesIO(resp.data)).namelist()
        assert names == ["Test Author - Scratch Book.pdf"]

    def test_default_prefers_epub(self, admin_client, scratch_book):
        resp = admin_client.get("/api/v1/books/bulk/download?ids={}".format(scratch_book))
        assert zipfile.ZipFile(io.BytesIO(resp.data)).namelist()[0].endswith(".epub")

    def test_bad_ids(self, admin_client):
        assert admin_client.get("/api/v1/books/bulk/download?ids=x").status_code == 400
        assert admin_client.get("/api/v1/books/bulk/download?ids=999999").status_code == 404


class TestBulkConvert:
    def test_queues_and_skips(self, admin_client, scratch_book):
        resp = admin_client.post("/api/v1/books/bulk", json={"action": "convert", "to": "pdf",
                                                             "book_ids": [scratch_book]})
        # The scratch book already has a PDF: nothing to queue, and it counts as done.
        assert resp.get_json()["ok"] == [scratch_book]

    def test_queues_from_epub(self, admin_client, scratch_book, worker):
        resp = admin_client.post("/api/v1/books/bulk", json={"action": "convert", "to": "mobi",
                                                             "book_ids": [scratch_book, 999999]})
        body = resp.get_json()
        assert body["ok"] == [scratch_book]
        assert body["failed"][0]["code"] == "not_found"
        queued = worker.queue.to_list()
        assert len(queued) == 1 and queued[0].task.settings["new_book_format"] == "MOBI"

    def test_needs_target(self, admin_client):
        assert admin_client.post("/api/v1/books/bulk", json={"action": "convert", "book_ids": [1]}).status_code == 400

    def test_needs_edit_role(self, reader_client):
        assert reader_client.post("/api/v1/books/bulk", json={"action": "convert", "to": "mobi",
                                                              "book_ids": [1]}).status_code == 403
