# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""?filter= on the book lists and /books/values, behind the Filter button."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from conftest import login

pytestmark = pytest.mark.unit


def rule(field, operator, value=None):
    return {"id": field, "operator": operator, "value": value}


def get(client, path, *rules, **params):
    if rules:
        params["filter"] = json.dumps({"condition": "AND", "rules": list(rules)})
    answer = client.get("/api/v1" + path, query_string={"per_page": 50, **params})
    assert answer.status_code == 200, answer.get_data(as_text=True)
    return answer.get_json()


def titles(client, path, *rules, **params):
    data = get(client, path, *rules, **params)
    assert data["total"] == len(data["items"])
    return sorted(b["title"] for b in data["items"])


def counts(client, field, *rules, **params):
    return {i["value"]: i["count"] for i in get(client, "/books/values", *rules, field=field, **params)["items"]}


def test_conditions_combine(admin_client):
    assert titles(admin_client, "/books", rule("tag", "in", ["Classic"])) == ["Der Process", "Emma"]
    assert titles(admin_client, "/books", rule("tag", "in", ["Classic"]), rule("language", "in", ["eng"])) == ["Emma"]
    assert titles(admin_client, "/books", rule("tag", "not_in", ["Classic", "Private"])) == ["Dune", "Dune Messiah"]
    assert titles(admin_client, "/books", rule("publisher", "in", ["Chilton"])) == ["Dune"]


def test_searches_and_browse_pages_take_it(admin_client):
    from cps import calibre_db, db
    herbert = calibre_db.session.query(db.Books).get(1).authors[0].id
    pdf = rule("format", "in", ["PDF"])
    assert titles(admin_client, "/search", pdf, q="dune") == ["Dune Messiah"]
    assert titles(admin_client, f"/browse/authors/{herbert}/books", pdf) == ["Dune Messiah"]
    # Nothing left is an empty page, not a missing author.
    assert titles(admin_client, f"/browse/authors/{herbert}/books", rule("tag", "in", ["Classic"])) == []


def test_files(admin_client):
    every, none = titles(admin_client, "/books"), titles(admin_client, "/books", rule("format", "is_empty"))
    some = titles(admin_client, "/books", rule("format", "is_not_empty"))
    assert sorted(none + some) == every and some


def test_shelves(client, shelves):
    login(client, "admin")
    public, private = rule("shelf", "equal", shelves["public"]), rule("shelf", "equal", shelves["private"])
    assert titles(client, "/books", public) == ["Dune", "Secret Diary"]
    # A book on several shelves goes as soon as one of them is left out.
    assert titles(client, "/books", private, rule("shelf", "not_equal", shelves["public"])) == ["Dune Messiah", "Emma"]
    client.post("/api/v1/auth/logout")
    login(client, "reader")
    assert titles(client, "/books", public) == ["Dune"]
    assert titles(client, "/books", private) == []
    assert titles(client, "/books", rule("shelf", "equal", 9999)) == []


def test_hidden_books_stay_hidden(reader_client):
    assert "Secret Diary" not in titles(reader_client, "/books", rule("title", "is_not_empty"))
    assert "Private" not in counts(reader_client, "tag")
    assert "Private" not in counts(reader_client, "tag", search="secret")


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"rules": []}', '{"rules": [{"id": "password", "operator": "equal", "value": 1}]}',
                                  '{"rules": [{"id": "title", "operator": "equal", "value": "' + "x" * 9000 + '"}]}',
                                  '{"rules":' * 800])
def test_nonsense_is_refused(admin_client, text):
    for path, params in (("/books", {}), ("/search", {"q": "dune"}), ("/books/values", {"field": "tag"})):
        assert admin_client.get("/api/v1" + path, query_string={**params, "filter": text}).status_code == 400, path


def test_counts_follow_the_list(admin_client):
    from cps import calibre_db, db
    assert counts(admin_client, "tag")["Classic"] == 2
    assert counts(admin_client, "tag", rule("language", "in", ["eng"]))["Classic"] == 1
    assert counts(admin_client, "format", search="messiah")["PDF"] == 1
    book = calibre_db.session.query(db.Books).get(1)
    for kind, item in (("authors", book.authors[0].id), ("tags", book.tags[0].id), ("languages", "eng"),
                       ("formats", "epub"), ("series", -1), ("tags", -1), ("ratings", -1), ("publishers", -1),
                       ("languages", "none"), ("formats", -1)):
        total = get(admin_client, f"/browse/{kind}/{item}/books")["total"]
        rows = get(admin_client, "/books/values", field="language", kind=kind, id=item)["items"]
        assert sum(r["count"] for r in rows) >= total or not rows, kind
    assert [i["value"] for i in get(admin_client, "/books/values", field="tag", q="clas")["items"]] == ["Classic"]


def test_counts_need_a_known_field_and_kind(admin_client):
    assert admin_client.get("/api/v1/books/values?field=title").status_code == 400
    assert admin_client.get("/api/v1/books/values?field=tag&kind=people").status_code == 400


def test_old_advanced_search_links_keep_their_tags(client):
    from cps import calibre_db, db
    login(client, "admin")
    ids = dict(calibre_db.session.query(db.Tags.name, db.Tags.id))
    where = client.get("/search/advanced?tag={}&exclude_tag={}".format(ids["Classic"], ids["Private"])).headers["Location"]
    assert parse_qs(urlsplit(where).query) == {"tag": ["Classic"], "notag": ["Private"]}
    client.post("/api/v1/auth/logout")
    login(client, "reader")  # who may not know that tag exists
    where = client.get("/search/advanced?tag={}".format(ids["Private"])).headers["Location"]
    assert "Private" not in where
