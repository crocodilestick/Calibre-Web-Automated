# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/search and /search/suggest."""

import pytest

from conftest import login


def titles(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return sorted(item["title"] for item in resp.get_json()["items"])


@pytest.mark.unit
class TestSimpleSearch:
    def test_unauthenticated(self, client):
        for path in ("/api/v1/search?q=dune", "/api/v1/search/suggest?kind=tags"):
            resp = client.get(path)
            assert resp.status_code == 401
            assert resp.get_json()["error"]["code"] == "unauthorized"

    def test_title(self, admin_client):
        resp = admin_client.get("/api/v1/search?q=dune")
        assert titles(resp) == ["Dune", "Dune Messiah"]
        data = resp.get_json()
        assert data["total"] == 2 and data["page"] == 1 and data["pages"] == 1
        assert {"read", "read_status", "archived"} <= set(data["items"][0])

    def test_author(self, admin_client):
        assert titles(admin_client.get("/api/v1/search?q=austen")) == ["Emma"]

    def test_linked_names(self, admin_client):
        # tag, series and publisher names find their books, case-insensitively
        assert titles(admin_client.get("/api/v1/search?q=science fiction")) == ["Dune", "Dune Messiah"]
        assert titles(admin_client.get("/api/v1/search?q=CLASSIC")) == ["Der Process", "Emma"]
        assert titles(admin_client.get("/api/v1/search?q=chilton")) == ["Dune"]

    def test_every_word_must_match_an_author(self, admin_client):
        assert titles(admin_client.get("/api/v1/search?q=jane austen")) == ["Emma"]
        assert titles(admin_client.get("/api/v1/search?q=austen, jane")) == ["Emma"]
        assert titles(admin_client.get("/api/v1/search?q=jane herbert")) == []

    def test_empty_query(self, admin_client):
        data = admin_client.get("/api/v1/search?q=").get_json()
        assert data["items"] == [] and data["total"] == 0

    def test_paging(self, admin_client):
        data = admin_client.get("/api/v1/search?q=dune&per_page=1&page=2&sort=abc").get_json()
        assert [i["title"] for i in data["items"]] == ["Dune Messiah"]
        assert data["total"] == 2 and data["pages"] == 2

    def test_denied_tag_hidden(self, client):
        login(client, "admin")
        assert titles(client.get("/api/v1/search?q=secret")) == ["Secret Diary"]
        client.post("/api/v1/auth/logout")
        login(client, "reader")
        assert titles(client.get("/api/v1/search?q=secret")) == []

    def test_language_filter(self, client):
        login(client, "german")
        assert titles(client.get("/api/v1/search?q=e")) == ["Der Process"]


@pytest.mark.unit
class TestSuggest:
    def test_authors(self, admin_client):
        data = admin_client.get("/api/v1/search/suggest?kind=authors&q=herb").get_json()
        assert data["items"] == [{"name": "Frank Herbert"}]

    def test_tags_respect_denied(self, client):
        login(client, "admin")
        assert client.get("/api/v1/search/suggest?kind=tags&q=priv").get_json()["items"] == [
            {"name": "Private"}]
        client.post("/api/v1/auth/logout")
        login(client, "reader")
        assert client.get("/api/v1/search/suggest?kind=tags&q=priv").get_json()["items"] == []

    def test_series_and_languages(self, admin_client):
        assert admin_client.get("/api/v1/search/suggest?kind=series&q=du").get_json()["items"] == [
            {"name": "Dune"}]
        items = admin_client.get("/api/v1/search/suggest?kind=languages&q=germ").get_json()["items"]
        assert {"id": "deu", "name": "German"} in items

    def test_unknown_kind(self, admin_client):
        assert admin_client.get("/api/v1/search/suggest?kind=nope").status_code == 400


@pytest.mark.unit
class TestQuickSearch:
    def test_unauthenticated(self, client):
        assert client.get("/api/v1/search/quick?q=dune").status_code == 401

    def test_empty_query(self, admin_client):
        assert admin_client.get("/api/v1/search/quick?q=%20").get_json() == {"q": ""}

    def test_every_kind(self, admin_client):
        resp = admin_client.get("/api/v1/search/quick?q=dune")
        assert resp.status_code == 200, resp.get_data(as_text=True)
        data = resp.get_json()
        assert [b["title"] for b in data["books"]["items"]] == ["Dune", "Dune Messiah"]
        assert data["books"]["total"] == 2
        assert {"id", "title", "authors", "series", "cover_url"} <= set(data["books"]["items"][0])
        assert data["series"]["items"] == [{"id": data["series"]["items"][0]["id"], "name": "Dune", "count": 2}]
        assert data["authors"]["total"] == 0 and data["tags"]["total"] == 0

    def test_author_matches_books_and_authors(self, admin_client):
        data = admin_client.get("/api/v1/search/quick?q=herbert").get_json()
        assert [b["title"] for b in data["books"]["items"]] == ["Dune", "Dune Messiah"]
        assert [a["name"] for a in data["authors"]["items"]] == ["Frank Herbert"]
        assert data["authors"]["items"][0]["count"] == 2

    def test_prefix_matches_first(self, admin_client):
        data = admin_client.get("/api/v1/search/quick?q=fran&kinds=authors").get_json()
        assert [a["name"] for a in data["authors"]["items"]] == ["Frank Herbert", "Franz Kafka"]
        assert set(data) == {"q", "authors"}

    def test_limit_and_total(self, admin_client):
        data = admin_client.get("/api/v1/search/quick?q=e&kinds=books&limit=2").get_json()
        assert len(data["books"]["items"]) == 2 and data["books"]["total"] >= 4

    def test_like_wildcards_are_literal(self, admin_client):
        data = admin_client.get("/api/v1/search/quick?q=%25&kinds=books").get_json()
        assert data["books"] == {"items": [], "total": 0}

    def test_bad_parameters(self, admin_client):
        assert admin_client.get("/api/v1/search/quick?q=a&kinds=users").status_code == 400
        assert admin_client.get("/api/v1/search/quick?q=a&limit=x").status_code == 400

    def test_denied_tag_hidden(self, client):
        login(client, "reader")
        data = client.get("/api/v1/search/quick?q=priv").get_json()
        assert data["tags"]["items"] == [] and data["books"]["total"] == 0
        data = client.get("/api/v1/search/quick?q=secret").get_json()
        assert data["books"]["items"] == []

    def test_language_filter(self, client):
        login(client, "german")
        data = client.get("/api/v1/search/quick?q=fran&kinds=authors,books").get_json()
        assert [a["name"] for a in data["authors"]["items"]] == ["Franz Kafka"]
        assert [b["title"] for b in data["books"]["items"]] == ["Der Process"]
