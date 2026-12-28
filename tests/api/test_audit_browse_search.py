# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What the audit before 5.0 found in search, browsing, shelves, the book table, bulk edit and
the metadata manager."""

import json
import os
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from conftest import _add_user, login, user_id
from test_libraries import _get, admin, as_client, home, rule, rules, sam  # noqa: F401  (fixtures)

pytestmark = pytest.mark.unit

# title, authors, tags, series, publisher, languages
SHELF = {
    "mueller": ("Größe & Liebe", ["Herta Müller"], ["Pokémon", "100% Wolle"], None, "Haus A", ["deu", "eng"]),
    "war": ("Война и мир", ["Tolstoy| Leo"], ["魔法"], "Bände", "Haus A", ["eng"]),
    "wang": ("Under_score", ["王伟"], ["Gothic"], "Alpha", "Haus A", ["eng"]),
}


@pytest.fixture
def books(api_app):
    """Books in several scripts, gone again after the test: {key: id}."""
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    s = calibre_db.session

    def named(model, name, *more):
        column = model.lang_code if model is db.Languages else model.name
        return s.query(model).filter(column == name).first() or model(name, *more)

    before = {t: {i for (i,) in s.execute(text("SELECT id FROM " + t))}
              for t in ("books", "authors", "tags", "series", "publishers", "languages")}
    ids = {}
    for n, (key, (title, authors, tags, series, publisher, languages)) in enumerate(SHELF.items()):
        book = db.Books(title, title, authors[0], datetime(2026, 3, 1 + n, tzinfo=timezone.utc), datetime(2000, 1, 1),
                        1.0, datetime(2020, 1, 1, tzinfo=timezone.utc), "Audit/{}".format(key), None, [], [])
        s.add(book)
        s.flush()
        book.authors.extend(named(db.Authors, a, a) for a in authors)
        book.tags.extend(named(db.Tags, t) for t in tags)
        book.languages.extend(named(db.Languages, code) for code in languages)
        book.publishers.append(named(db.Publishers, publisher, publisher))
        if series:
            book.series.append(named(db.Series, series, series))
        s.flush()
        ids[key] = book.id
    s.execute(text("INSERT INTO comments (book, text) VALUES (:b, '<p>Q&amp;A with the lord&#x27;s men</p>')"),
              {"b": ids["mueller"]})
    s.commit()
    yield ids
    s.rollback()
    for (i,) in s.execute(text("SELECT id FROM books")).all():
        if i not in before["books"]:
            s.execute(text("DELETE FROM books WHERE id = :i"), {"i": i})
    for table, column in (("authors", "author"), ("tags", "tag"), ("series", "series"), ("publishers", "publisher"),
                          ("languages", "lang_code")):
        used = {i for (i,) in s.execute(text("SELECT {} FROM books_{}_link".format(column, table)))}
        for (i,) in s.execute(text("SELECT id FROM " + table)).all():
            if i not in before[table] | used:
                s.execute(text("DELETE FROM {} WHERE id = :i".format(table)), {"i": i})
    s.execute(text("DELETE FROM metadata_dirtied WHERE book > 5"))
    s.commit()
    s.expire_all()


@pytest.fixture
def picky(api_app):
    """An editor who may only see books tagged Pokémon."""
    from cps import constants, ub
    user = _add_user(ub, "picky", role=constants.ROLE_EDIT | constants.ROLE_VIEWER)
    user.allowed_tags = "Pokémon"
    ub.session.commit()
    client = api_app.test_client()
    login(client, "picky")
    yield client
    ub.session.query(ub.User).filter_by(name="picky").delete()
    ub.session.commit()


def _book(book_id):
    from cps import calibre_db, db
    calibre_db.session.expire_all()
    return calibre_db.session.get(db.Books, book_id)


def _tags(book_id):
    return sorted(t.name for t in _book(book_id).tags)


def _titles(body):
    return [item["title"] for item in body["items"]]


# --- search -----------------------------------------------------------------------------

@pytest.mark.parametrize("term, key", [
    ("müller", "mueller"), ("Muller", "mueller"), ("GRÖSSE", "mueller"), ("Größe", "mueller"),
    ("Война", "war"), ("война", "war"), ("tolstoy, leo", "war"), ("leo tolstoy", "war"),
    ("王", "wang"), ("王伟", "wang"), ("r_s", "wang")])
def test_both_searches_find_every_script(admin_client, books, term, key):
    quick = admin_client.get("/api/v1/search/quick", query_string={"q": term, "kinds": "books"}).get_json()["books"]
    assert _titles(quick) == [SHELF[key][0]] and quick["total"] == 1
    assert _titles(admin_client.get("/api/v1/search", query_string={"q": term}).get_json()) == [SHELF[key][0]]


def test_quick_search_finds_names_in_every_script(admin_client, books):
    def names(kind, term):
        body = admin_client.get("/api/v1/search/quick", query_string={"q": term, "kinds": kind}).get_json()
        return [i["name"] for i in body[kind]["items"]]
    assert names("tags", "pokémon") == names("tags", "pokemon") == ["Pokémon"]
    assert names("tags", "魔") == ["魔法"]
    assert names("series", "bände") == ["Bände"]
    assert names("authors", "leo tolstoy") == names("authors", "tolstoy, leo") == ["Tolstoy, Leo"]


@pytest.mark.parametrize("path", ["/search?q={}", "/search/quick?kinds=books&q={}", "/table?q={}",
                                  *['/books?filter={{"rules":[{{"id":"%s","operator":"contains","value":"{}"}}]}}' % f
                                    for f in ("title", "author", "comments")]])
@pytest.mark.parametrize("term, most", [("%25", 1), ("_", 1), ("🎄", 0)])
def test_wildcards_and_emoji_are_only_characters(admin_client, books, path, term, most):
    body = admin_client.get("/api/v1" + path.format(term)).get_json()
    assert (body.get("books") or body)["total"] <= most


def test_typeahead_takes_percent_literally(admin_client, books):
    items = admin_client.get("/api/v1/search/suggest?kind=tags&q=%25").get_json()["items"]
    assert [i["name"] for i in items] == ["100% Wolle"]


@pytest.mark.parametrize("term", ["Q&A", "lord's", "LORD'S men"])
def test_descriptions_are_searched_as_they_read(admin_client, books, term):
    body = admin_client.get("/api/v1/books", query_string={"filter": json.dumps(
        {"rules": [{"id": "comments", "operator": "contains", "value": term}]})}).get_json()
    assert _titles(body) == ["Größe & Liebe"]
    row = next(r for r in admin_client.get("/api/v1/table?per_page=100").get_json()["items"] if r["id"] == books["mueller"])
    assert row["comments_excerpt"] == "Q&A with the lord's men"


def test_suggestions_ignore_accents(admin_client, books):
    for term in ("pokemon", "POKÉ"):
        body = admin_client.get("/api/v1/magic-shelves/values", query_string={"field": "tag", "q": term}).get_json()
        assert [i["value"] for i in body["items"]] == ["Pokémon"]


# --- editing ----------------------------------------------------------------------------

@pytest.mark.parametrize("sent, kept, key, other", [
    ({"tags": ["末法"]}, "魔法", "mueller", "war"),
    ({"tags": ["Pokemon"]}, "Pokémon", "war", "mueller"),
    ({"tags": ["Goth__"]}, "Gothic", "war", "wang")])
def test_a_new_tag_never_renames_another(admin_client, books, sent, kept, key, other):
    assert admin_client.patch("/api/v1/books/{}".format(books[key]), json=sent).status_code == 200
    assert _tags(books[key]) == sent["tags"]
    assert kept in _tags(books[other])


def test_a_new_author_never_renames_another(admin_client, books, monkeypatch):
    from cps import helper
    monkeypatch.setattr(helper, "update_dir_structure", lambda *a, **k: False)
    assert admin_client.patch("/api/v1/books/{}".format(books["war"]), json={"authors": ["王维"]}).status_code == 200
    assert [a.name for a in _book(books["war"]).authors] == ["王维"]
    assert [a.name for a in _book(books["wang"]).authors] == ["王伟"]


def test_another_case_is_still_the_same_tag(admin_client, books):
    assert admin_client.patch("/api/v1/books/{}".format(books["war"]), json={"tags": ["POKÉMON"]}).status_code == 200
    assert _tags(books["war"]) == ["POKÉMON"]
    assert _tags(books["mueller"]) == ["100% Wolle", "POKÉMON"]


@pytest.mark.parametrize("method, url, body", [
    ("PATCH", "/books/{}", {"tags": ["Pokémon", "New"]}),
    ("PATCH", "/table/{}", {"tags": ["Pokémon", "New"]}),
    ("POST", "/table/bulk", {"changes": {"tags": ["New"]}, "append": ["tags"]}),
    ("POST", "/books/bulk/edit", {"add_tags": ["New"]})])
def test_tags_an_editor_cannot_see_survive(picky, books, method, url, body):
    book = books["mueller"]
    assert picky.get("/api/v1/books/{}".format(book)).get_json()["tags"][0]["name"] == "Pokémon"
    response = picky.open("/api/v1" + url.format(book), method=method, json=dict(body, **(
        {} if "{}" in url else {"book_ids": [book]})))
    assert response.status_code == 200, response.get_json()
    assert _tags(book) == ["100% Wolle", "New", "Pokémon"]


def test_bulk_editor_does_not_name_hidden_tags(picky, books):
    body = picky.post("/api/v1/books/bulk/summary", json={"book_ids": [books["mueller"]]}).get_json()
    assert [t["name"] for t in body["tags"]] == ["Pokémon"]


@pytest.mark.parametrize("field", ["sort", "author_sort"])
def test_the_table_keeps_a_sort_name(admin_client, books, field):
    response = admin_client.patch("/api/v1/table/{}".format(books["war"]), json={field: " "})
    assert response.status_code == 400 and response.get_json()["error"]["field"] == field


# --- metadata manager -------------------------------------------------------------------

def test_merging_languages_one_book_has_both_of(admin_client, books):
    from cps import paths
    ids = {v["code"]: v["id"] for v in admin_client.get("/api/v1/metadata-manager/languages").get_json()["values"]}
    admin_client.patch("/api/v1/books/4", json={"languages": ["fra"]})  # the only other German book
    try:
        response = admin_client.post("/api/v1/metadata-manager/languages/merge",
                                     json={"source_ids": [ids["deu"]], "targets": ["eng"]})
        assert response.status_code == 200, response.get_json()
        assert response.get_json()["books_changed"] == 1
        assert [lang.lang_code for lang in _book(books["mueller"]).languages] == ["eng"]
        logs = sorted(f for f in os.listdir(paths.metadata_change_logs_dir())
                      if f.endswith("-{}.json".format(books["mueller"])))
        with open(os.path.join(paths.metadata_change_logs_dir(), logs[-1]), encoding="utf-8") as f:
            assert json.load(f)["languages"] == "eng"
    finally:
        admin_client.patch("/api/v1/books/4", json={"languages": ["deu"]})


def test_every_unused_value_goes_at_once(admin_client):
    from cps import calibre_db
    s = calibre_db.session
    s.execute(text("INSERT INTO tags (name) VALUES " + ",".join("('unused {}')".format(i) for i in range(1100))))
    s.commit()
    values = admin_client.get("/api/v1/metadata-manager/tags?q=unused ").get_json()["values"]
    response = admin_client.post("/api/v1/metadata-manager/tags/delete", json={"ids": [v["id"] for v in values]})
    assert response.status_code == 200 and len(response.get_json()["removed"]) == 1100


def test_values_only_a_private_library_has(sam, admin, home):  # noqa: F811
    from cps import calibre_db, db, libraries, ub
    for library in ub.session.query(ub.Library).all():
        library.starts_until = 0
        library.is_private = libraries.name_of(library) == "german"
    german = ub.session.get(ub.Library, home["german"])
    for book in (1, 2):
        uuid = calibre_db.session.get(db.Books, book).uuid
        ub.session.add(ub.LibraryBook(library_id=german.id, book_id=book, book_uuid=uuid, state="added",
                                       at=datetime.now(timezone.utc)))
    ub.session.commit()

    def names(client):
        return {v["name"] for v in _get(client, "/metadata-manager/tags")["values"]}
    assert "Science Fiction" in names(admin) and "Classic" in names(sam)
    assert "Science Fiction" not in names(sam)


# --- browsing and shelves ---------------------------------------------------------------

@pytest.mark.parametrize("sort, expected", [("abc", ["Größe & Liebe", "Under_score", "Война и мир"]),
                                            ("new", ["Under_score", "Война и мир", "Größe & Liebe"])])
def test_a_publisher_page_follows_the_sort(admin_client, books, sort, expected):
    publisher = next(p for p in admin_client.get("/api/v1/browse/publishers").get_json()["items"]
                     if p["name"] == "Haus A")
    body = admin_client.get("/api/v1/browse/publishers/{}/books?sort={}".format(publisher["id"], sort)).get_json()
    assert _titles(body) == expected


@pytest.mark.parametrize("kind", ["authors", "series", "tags", "publishers", "languages", "ratings", "formats"])
def test_every_page_takes_every_sort(admin_client, books, kind):
    from cps.api.sorting import MAGIC_ONLY_SORTS, SORT_ORDERS
    entry = admin_client.get("/api/v1/browse/{}".format(kind)).get_json()["items"][-1]
    for sort in set(SORT_ORDERS) - MAGIC_ONLY_SORTS:
        body = admin_client.get("/api/v1/browse/{}/{}/books?sort={}".format(kind, entry["id"], sort))
        assert body.status_code == 200 and body.get_json()["total"] == entry["count"], (kind, sort)


def test_authors_say_what_they_are_sorted_by(admin_client, books):
    items = admin_client.get("/api/v1/browse/authors").get_json()["items"]
    assert [i["sort"] for i in items if i["name"] == "Tolstoy, Leo"] == ["Tolstoy| Leo"]


def test_the_hot_list_counts_only_books_you_see(client):
    from cps import ub
    admin_id = user_id(ub, "admin")
    rows = [ub.Downloads(user_id=admin_id, book_id=i) for i in (1, 5)]  # 5 is hidden from reader
    ub.session.add_all(rows)
    ub.session.commit()
    try:
        login(client, "reader")
        body = client.get("/api/v1/lists/hot").get_json()
        assert body["total"] == len(body["items"]) and 5 not in [i["id"] for i in body["items"]]
        assert 1 in [i["id"] for i in body["items"]]
    finally:
        for row in rows:
            ub.session.delete(row)
        ub.session.commit()


def test_a_shelf_of_any_size_can_be_arranged(admin_client):
    from cps import ub
    shelf = ub.Shelf(name="Long", user_id=user_id(ub, "admin"))
    ub.session.add(shelf)
    ub.session.commit()
    try:
        url = "/api/v1/shelves/{}/order".format(shelf.id)
        response = admin_client.put(url, json={"book_ids": list(range(1, 1300))})
        assert response.get_json()["error"]["message"].startswith("Not on this shelf")  # not "at most 1000"
        assert admin_client.post("/api/v1/shelves/{}/books".format(shelf.id),
                                 json={"book_ids": list(range(1, 1300))}).status_code == 400
    finally:
        ub.session.delete(shelf)
        ub.session.commit()


@pytest.fixture
def magic(api_app):
    """magic(rules): the id of one of admin's magic shelves."""
    from cps import ub
    made = []

    def make(*items):
        shelf = ub.MagicShelf(name="Audit {}".format(len(made)), user_id=user_id(ub, "admin"), rules=rules(*items))
        ub.session.add(shelf)
        ub.session.commit()
        made.append(shelf.id)
        return shelf.id
    yield make
    ub.session.query(ub.MagicShelfCache).filter(ub.MagicShelfCache.shelf_id.in_(made)).delete()
    ub.session.query(ub.MagicShelf).filter(ub.MagicShelf.id.in_(made)).delete()
    ub.session.commit()


def test_a_magic_shelf_is_up_to_date_when_opened(admin_client, books, magic):
    shelf = magic(rule("tag", "equal", "Gothic"))
    url = "/api/v1/magic-shelves/{}/books".format(shelf)
    assert _titles(admin_client.get(url).get_json()["books"]) == ["Under_score"]
    admin_client.patch("/api/v1/books/{}".format(books["war"]), json={"tags": ["Gothic"]})
    body = admin_client.get(url).get_json()
    assert body["count"] == 2 and len(body["books"]["items"]) == 2
    listed = {s["id"]: s["count"] for s in admin_client.get("/api/v1/magic-shelves").get_json()["items"]}
    assert listed[shelf] == 2


@pytest.mark.parametrize("operator, value, expected", [
    ("contains", "0%", ["Größe & Liebe"]), ("begins_with", "100%", ["Größe & Liebe"]),
    ("contains", "0_", []), ("ends_with", "%", []), ("contains", "poke", ["Größe & Liebe"])])
def test_magic_rules_take_wildcards_literally(admin_client, books, magic, operator, value, expected):
    shelf = magic(rule("tag", operator, value))
    assert _titles(admin_client.get("/api/v1/magic-shelves/{}/books".format(shelf)).get_json()["books"]) == expected


@pytest.mark.parametrize("operator, value", [("equal", "Ärger"), ("equal", "ärger"), ("in", ["ÄRGER", "x"])])
def test_custom_column_rules_match_accents(admin_client, books, magic, operator, value):
    response = admin_client.patch("/api/v1/books/{}".format(books["war"]), json={"custom_columns": {"1": "Ärger"}})
    assert response.status_code == 200, response.get_json()
    shelf = magic(rule("cc_1", operator, value))
    body = admin_client.get("/api/v1/magic-shelves/{}/books".format(shelf)).get_json()
    assert _titles(body["books"]) == ["Война и мир"]
    admin_client.patch("/api/v1/books/{}".format(books["war"]), json={"custom_columns": {"1": ""}})


@pytest.fixture
def helper_client(api_app):
    """Somebody who may edit public shelves, and is no admin."""
    from cps import constants, ub
    _add_user(ub, "helper", role=constants.ROLE_VIEWER | constants.ROLE_EDIT_SHELFS)
    client = api_app.test_client()
    login(client, "helper")
    yield client
    ub.session.query(ub.User).filter_by(name="helper").delete()
    ub.session.commit()


def test_only_the_owner_or_an_admin_makes_a_public_shelf_private(helper_client, admin_client, shelves):
    url = "/api/v1/shelves/{}".format(shelves["public"])
    response = helper_client.patch(url, json={"is_public": False})
    assert response.status_code == 403 and "owner" in response.get_json()["error"]["message"]
    assert helper_client.patch(url, json={"name": "Everybody", "is_public": True}).get_json()["name"] == "Everybody"
    assert admin_client.patch(url, json={"is_public": False}).get_json()["is_public"] is False


def test_an_admin_may_make_somebody_elses_shelf_private(helper_client, admin_client):
    made = helper_client.post("/api/v1/shelves", json={"name": "Helpful", "is_public": True}).get_json()
    url = "/api/v1/shelves/{}".format(made["id"])
    assert admin_client.patch(url, json={"is_public": False}).status_code == 200
    assert helper_client.get(url).get_json()["is_public"] is False  # still its owner's
    assert helper_client.patch(url, json={"is_public": True}).status_code == 200
    assert helper_client.patch(url, json={"is_public": False}).status_code == 200
    assert helper_client.delete(url).status_code == 204


def test_shelf_names_have_a_limit(admin_client, shelves):
    assert admin_client.post("/api/v1/shelves", json={"name": "x" * 101}).get_json()["error"]["code"] == "invalid_name"
    url = "/api/v1/shelves/{}".format(shelves["private"])
    assert admin_client.patch(url, json={"name": "x" * 101}).status_code == 400
    assert admin_client.patch(url, json={"name": "x" * 100}).status_code == 200


@pytest.mark.parametrize("bad", [
    rules(rule("tag", "equal", {"a": 1})), rules(rule("tag", "in", [["x"]])), rules(rule("tag", "contains", ["x"])),
    rules(rule("title", "contains", "e"), rule("nonsense", "equal", "x")), rules(rule("title", "sounds_like", "x")),
    rules(rule("title", "contains", "e"), rules()), rules(rule("title", "contains", "e"), "text"),
    rules(rule("title", "contains", "e"), condition="XOR")])
def test_malformed_rules_are_refused(admin_client, magic, bad):
    shelf = magic(rule("title", "contains", "e"))
    for method, url in (("POST", ""), ("POST", "/preview"), ("PATCH", "/{}".format(shelf))):
        response = admin_client.open("/api/v1/magic-shelves" + url, method=method, json={"name": "Bad", "rules": bad})
        assert response.status_code == 400 and response.get_json()["error"]["code"] == "invalid_rules", (method, url)


def test_the_built_in_shelves_are_well_formed():
    from cps.magic_shelf import SYSTEM_SHELF_TEMPLATES, well_formed
    for key, template in SYSTEM_SHELF_TEMPLATES.items():
        assert well_formed(template["rules"]), key
    assert well_formed(rules(rule("cc_99", "in", ["a", "b"]), rule("pubdate", "newer_than", 30),
                             rules(rule("shelf", "equal", 1), rule("tag", "is_empty", None), condition="or")))
