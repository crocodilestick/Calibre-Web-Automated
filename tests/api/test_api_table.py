# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/table: the classic books table's rows, cell edits, bulk edits and settings."""

import pytest

from conftest import login
from test_api_edit import editor, scratch_book  # noqa: F401  (fixtures)


@pytest.mark.unit
class TestAccess:
    def test_unauthenticated(self, client):
        assert client.get("/api/v1/table").status_code == 401

    def test_reader_is_forbidden(self, reader_client):
        assert reader_client.get("/api/v1/table").status_code == 403
        assert reader_client.patch("/api/v1/table/1", json={"title": "x"}).status_code == 403
        assert reader_client.post("/api/v1/table/bulk", json={"book_ids": [1], "changes": {"title": "x"}}) \
            .status_code == 403
        assert reader_client.post("/api/v1/table/1/swap-title-author").status_code == 403
        assert reader_client.get("/api/v1/table/settings").status_code == 403


@pytest.mark.unit
class TestRows:
    def test_rows_and_columns(self, admin_client):
        body = admin_client.get("/api/v1/table?sort=title&order=asc&per_page=50").get_json()
        titles = [r["title"] for r in body["items"]]
        assert titles == sorted(titles)
        assert body["total"] == body["total_unfiltered"] >= 5
        dune = next(r for r in body["items"] if r["id"] == 1)
        assert dune["authors"] == ["Frank Herbert"]
        assert dune["series"] == "Dune" and dune["series_index"] == 1.0
        assert dune["tags"] == ["Science Fiction"]
        assert dune["publishers"] == "Chilton"
        assert dune["languages"] == ["eng"]
        assert dune["rating"] == 8
        assert dune["comments_excerpt"].startswith("Spice must flow")
        assert dune["pubdate"].startswith("2001-05-01")
        assert {c["key"] for c in body["columns"]} >= {"title", "authors", "tags", "series_index"}
        assert body["visible"]["title"] is True

    def test_paging_and_desc(self, admin_client):
        body = admin_client.get("/api/v1/table?sort=title&order=desc&per_page=2&page=1").get_json()
        assert len(body["items"]) == 2 and body["pages"] >= 3
        assert body["items"][0]["title"] >= body["items"][1]["title"]

    @pytest.mark.parametrize("sort", ["authors", "series", "tags", "publishers", "languages", "rating",
                                      "series_index", "author_sort", "pubdate", "timestamp"])
    def test_every_sort_works(self, admin_client, sort):
        body = admin_client.get("/api/v1/table?sort={}".format(sort)).get_json()
        ids = [r["id"] for r in body["items"]]
        assert len(ids) == len(set(ids))

    def test_unknown_sort(self, admin_client):
        assert admin_client.get("/api/v1/table?sort=nope").get_json()["error"]["code"] == "invalid_sort"

    def test_search(self, admin_client):
        body = admin_client.get("/api/v1/table?q=herbert").get_json()
        assert sorted(r["id"] for r in body["items"]) == [1, 2]
        assert body["total"] == 2

    def test_filters_apply(self, client, editor):
        login(client, editor)
        ids = [r["id"] for r in client.get("/api/v1/table?per_page=100").get_json()["items"]]
        assert 5 not in ids  # "Private" is denied for this editor


@pytest.mark.unit
class TestCellEdit:
    def test_edit_cells(self, admin_client, scratch_book):
        url = "/api/v1/table/{}".format(scratch_book)
        resp = admin_client.patch(url, json={"title": "Table Renamed"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["title"] == "Table Renamed"
        row = admin_client.patch(url, json={"tags": ["One", "Two"], "series": "Grid", "series_index": 4,
                                            "publishers": "Cell House", "languages": ["deu"]}).get_json()
        assert sorted(row["tags"]) == ["One", "Two"]
        assert row["series"] == "Grid" and row["series_index"] == 4.0
        assert row["publishers"] == "Cell House"
        assert row["languages"] == ["deu"]
        row = admin_client.patch(url, json={"sort": "Zzz Sort", "author_sort": "Writer, Custom"}).get_json()
        assert row["sort"] == "Zzz Sort" and row["author_sort"] == "Writer, Custom"
        row = admin_client.patch(url, json={"comments": "<p>Hello table</p>", "rating": 4,
                                            "pubdate": "1990-02-03"}).get_json()
        assert row["comments_excerpt"] == "Hello table"
        assert row["rating"] == 4
        assert row["pubdate"].startswith("1990-02-03")

    def test_invalid_field(self, admin_client, scratch_book):
        url = "/api/v1/table/{}".format(scratch_book)
        error = admin_client.patch(url, json={"formats": "x"}).get_json()["error"]
        assert error["code"] == "invalid_field" and error["field"] == "formats"
        error = admin_client.patch(url, json={"series_index": "abc"}).get_json()["error"]
        assert error["field"] == "series_index"
        error = admin_client.patch(url, json={"comments": 5}).get_json()["error"]
        assert error["field"] == "comments"

    def test_hidden_book(self, client, editor):
        login(client, editor)
        assert client.patch("/api/v1/table/5", json={"title": "x"}).status_code == 404


@pytest.mark.unit
class TestBulkAndSwap:
    def test_bulk(self, admin_client, scratch_book):
        resp = admin_client.post("/api/v1/table/bulk", json={
            "book_ids": [scratch_book, 999999], "changes": {"tags": ["Bulk Tag"], "series": "Bulk Series"}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["ok"] == [scratch_book]
        assert body["failed"] == [{"id": 999999, "code": "not_found", "message": "Book not found"}]
        assert body["rows"][0]["tags"] == ["Bulk Tag"]
        assert body["rows"][0]["series"] == "Bulk Series"

    def test_bulk_append_keeps_existing_tags(self, admin_client, scratch_book):
        admin_client.patch("/api/v1/table/{}".format(scratch_book), json={"tags": ["Own Tag", "Shared"]})
        resp = admin_client.post("/api/v1/table/bulk", json={
            "book_ids": [scratch_book], "changes": {"tags": ["shared", "Series Tag"]}, "append": ["tags"]})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert sorted(resp.get_json()["rows"][0]["tags"]) == ["Own Tag", "Series Tag", "Shared"]

    @pytest.mark.parametrize("body,code", [
        ({"book_ids": [], "changes": {"title": "x"}}, "invalid_book_ids"),
        ({"book_ids": [1], "changes": {}}, "invalid_field"),
        ({"book_ids": [1], "changes": {"nope": 1}}, "invalid_field"),
    ])
    def test_bulk_validation(self, admin_client, body, code):
        resp = admin_client.post("/api/v1/table/bulk", json=body)
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == code

    def test_swap(self, admin_client, scratch_book):
        url = "/api/v1/table/{}".format(scratch_book)
        admin_client.patch(url, json={"title": "Swap Person", "authors": ["Swap Title"]})
        resp = admin_client.post(url + "/swap-title-author")
        assert resp.status_code == 200, resp.get_data(as_text=True)
        row = resp.get_json()
        assert row["title"] == "Swap Title"
        assert row["authors"] == ["Swap Person"]


@pytest.mark.unit
class TestSettings:
    def test_round_trip(self, admin_client):
        body = admin_client.get("/api/v1/table/settings").get_json()
        assert body["visible"]["comments"] is False
        resp = admin_client.put("/api/v1/table/settings", json={"visible": {"comments": True, "tags": False}})
        assert resp.status_code == 200
        visible = admin_client.get("/api/v1/table/settings").get_json()["visible"]
        assert visible["comments"] is True and visible["tags"] is False
        admin_client.put("/api/v1/table/settings", json={"visible": {"comments": False, "tags": True}})

    @pytest.mark.parametrize("body", [{"visible": {"nope": True}}, {"visible": {"title": "yes"}}, {}])
    def test_validation(self, admin_client, body):
        assert admin_client.put("/api/v1/table/settings", json=body).status_code == 400
