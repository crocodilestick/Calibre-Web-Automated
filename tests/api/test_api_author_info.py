# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/browse/authors/<id>/info (Goodreads author info) and /api/v1/shelves/<id>/downloads."""

from types import SimpleNamespace

import pytest

from conftest import login, shelves, user_id  # noqa: F401


def _author_id(client, name):
    return next(item["id"] for item in client.get("/api/v1/browse/authors").get_json()["items"]
                if item["name"] == name)


@pytest.fixture
def goodreads(api_app, monkeypatch):
    from cps import config, services
    calls = {}

    def get_author_info(name):
        calls["name"] = name
        return SimpleNamespace(
            name="Frank Herbert", image_url="https://images.example/fh.jpg", link="https://goodreads.example/a/1",
            about="<p>Wrote <b>Dune</b>.<script>alert(1)</script></p>",
            safe_about="<p>Wrote <b>Dune</b>.</p>")

    def get_other_books(info, library_books):
        calls["library"] = sorted(b.title for b in library_books)
        yield SimpleNamespace(title="Children of Dune", gid={"#text": "42"},
                              image_url="https://images.example/cod.jpg")
        yield SimpleNamespace(title="Bad Link", gid=7, image_url="javascript:alert(1)")

    fake = SimpleNamespace(get_author_info=get_author_info, get_other_books=get_other_books)
    monkeypatch.setattr(services, "goodreads_support", fake)
    monkeypatch.setattr(config, "config_use_goodreads", True)
    return calls


@pytest.mark.unit
class TestAuthorInfo:
    def test_disabled(self, admin_client, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_use_goodreads", False)
        resp = admin_client.get(f"/api/v1/browse/authors/{_author_id(admin_client, 'Jane Austen')}/info")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["enabled"] is False
        assert body["name"] == "Jane Austen"
        assert body["other_books"] == [] and body["about_html"] is None

    def test_enabled(self, admin_client, goodreads):
        resp = admin_client.get(f"/api/v1/browse/authors/{_author_id(admin_client, 'Frank Herbert')}/info")
        body = resp.get_json()
        assert body["enabled"] is True
        assert goodreads["name"] == "Frank Herbert"
        assert goodreads["library"] == ["Dune", "Dune Messiah"]
        assert body["about_html"] == "<p>Wrote <b>Dune</b>.</p>"
        assert body["image_url"] == "https://images.example/fh.jpg"
        assert body["other_books"][0] == {"title": "Children of Dune",
                                          "url": "https://www.goodreads.com/book/show/42",
                                          "image_url": "https://images.example/cod.jpg"}
        assert body["other_books"][1]["image_url"] is None
        assert body["other_books"][1]["url"] == "https://www.goodreads.com/book/show/7"

    def test_sanitises_when_no_safe_about(self, admin_client, goodreads, monkeypatch):
        from cps import services
        monkeypatch.setattr(services.goodreads_support, "get_author_info",
                            lambda name: SimpleNamespace(name=name, image_url=None, link=None,
                                                         about="<p onclick='x()'>Hi<script>bad()</script></p>"))
        body = admin_client.get(
            f"/api/v1/browse/authors/{_author_id(admin_client, 'Frank Herbert')}/info").get_json()
        assert "<script" not in body["about_html"] and "onclick" not in body["about_html"]

    def test_goodreads_failure_is_graceful(self, admin_client, goodreads, monkeypatch):
        from cps import services

        def boom(name):
            raise RuntimeError("down")
        monkeypatch.setattr(services.goodreads_support, "get_author_info", boom)
        resp = admin_client.get(f"/api/v1/browse/authors/{_author_id(admin_client, 'Frank Herbert')}/info")
        assert resp.status_code == 200
        assert resp.get_json()["enabled"] is True and resp.get_json()["other_books"] == []

    def test_unknown_author(self, admin_client):
        assert admin_client.get("/api/v1/browse/authors/99999/info").status_code == 404
        assert admin_client.get("/api/v1/browse/authors/abc/info").status_code == 404

    def test_requires_login(self, client):
        assert client.get("/api/v1/browse/authors/1/info").status_code == 401


@pytest.mark.unit
class TestShelfDownloads:
    def test_lists_formats(self, admin_client, shelves):  # noqa: F811
        resp = admin_client.get(f"/api/v1/shelves/{shelves['private']}/downloads")
        assert resp.status_code == 200, resp.get_data(as_text=True)
        items = resp.get_json()["items"]
        assert [i["title"] for i in items] == ["Emma", "Dune", "Dune Messiah"]
        messiah = items[2]
        assert sorted(f["format"] for f in messiah["formats"]) == ["EPUB", "PDF"]
        epub = next(f for f in messiah["formats"] if f["format"] == "EPUB")
        assert epub["download_url"] == "/download/2/epub/2.epub"

    def test_private_shelf_hidden(self, reader_client, shelves):  # noqa: F811
        assert reader_client.get(f"/api/v1/shelves/{shelves['private']}/downloads").status_code == 404

    def test_filters_denied_books(self, reader_client, shelves):  # noqa: F811
        items = reader_client.get(f"/api/v1/shelves/{shelves['public']}/downloads").get_json()["items"]
        assert [i["title"] for i in items] == ["Dune"]

    def test_needs_download_role(self, client, shelves):  # noqa: F811
        from cps import constants, ub
        user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
        old = user.role
        user.role = old & ~constants.ROLE_DOWNLOAD
        ub.session.commit()
        try:
            login(client, "reader")
            assert client.get(f"/api/v1/shelves/{shelves['public']}/downloads").status_code == 403
        finally:
            user.role = old
            ub.session.commit()
