# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/metadata-manager: rename, merge and delete tags, series, publishers, languages."""

import os
from datetime import datetime, timezone

import pytest

from conftest import login
from test_api_edit import editor  # noqa: F401  (fixtures)

pytestmark = pytest.mark.unit

PREFIX = "MM "


@pytest.fixture
def mm_books(api_app):
    """Three scratch books with their own tags, series and publishers; removed afterwards."""
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    s = calibre_db.session
    now = datetime.now(timezone.utc)
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    spec = [
        ("MM One", ["mm cosmos", "mm stars", "mm keep"], "MM Saga", "MM House"),
        ("MM Two", ["mm stars", "MM Astronomy"], "MM saga 2", "MM House Ltd"),
        ("MM Three", ["mm keep"], None, None),
    ]
    ids = []
    for title, tags, series, publisher in spec:
        book = db.Books(title, title, "Author, MM", now, datetime(2000, 1, 1), 1.0, old,
                        "MM Author/{}".format(title), None, [], [])
        s.add(book)
        s.flush()
        for name in tags:
            book.tags.append(s.query(db.Tags).filter(db.Tags.name == name).first() or db.Tags(name))
        if series:
            book.series.append(s.query(db.Series).filter(db.Series.name == series).first()
                               or db.Series(series, series))
        if publisher:
            book.publishers.append(s.query(db.Publishers).filter(db.Publishers.name == publisher).first()
                                   or db.Publishers(publisher, publisher))
        book.languages.append(s.query(db.Languages).filter(db.Languages.lang_code == "eng").one())
        s.flush()
        ids.append(book.id)
    s.commit()
    yield ids
    from sqlalchemy import text
    s.rollback()
    for book_id in ids:
        s.execute(text("DELETE FROM books WHERE id = :i"), {"i": book_id})
    s.execute(text("DELETE FROM metadata_dirtied WHERE book IN ({})".format(",".join(map(str, ids)))))
    for table in ("tags", "series", "publishers"):
        link = {"tags": ("books_tags_link", "tag"), "series": ("books_series_link", "series"),
                "publishers": ("books_publishers_link", "publisher")}[table]
        s.execute(text("DELETE FROM {} WHERE name LIKE 'mm %' AND id NOT IN (SELECT {} FROM {})".format(
            table, link[1], link[0])))
    s.commit()
    s.expire_all()


def _values(client, field):
    resp = client.get("/api/v1/metadata-manager/{}".format(field))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {v["name"]: v for v in resp.get_json()["values"]}


def _book_tags(book_id):
    from cps import calibre_db, db
    calibre_db.session.expire_all()
    book = calibre_db.session.query(db.Books).get(book_id)
    return sorted(t.name for t in book.tags)


def _merge(client, field, sources, targets):
    return client.post("/api/v1/metadata-manager/{}/merge".format(field),
                       json={"source_ids": sources, "targets": targets})


class TestAccess:
    def test_unauthenticated(self, client):
        assert client.get("/api/v1/metadata-manager/tags").status_code == 401

    def test_reader_forbidden(self, reader_client):
        assert reader_client.get("/api/v1/metadata-manager/tags").status_code == 403

    def test_restricted_editor_forbidden(self, api_app, editor):
        c = api_app.test_client()
        login(c, editor)
        resp = c.get("/api/v1/metadata-manager/tags")
        assert resp.status_code == 403
        assert "restricted" in resp.get_json()["error"]["message"]

    def test_unknown_field(self, admin_client):
        assert admin_client.get("/api/v1/metadata-manager/authors").status_code == 404

    @pytest.mark.parametrize("body,code", [
        ({}, "invalid_source_ids"),
        ({"source_ids": [1]}, "invalid_targets"),
        ({"source_ids": [1], "targets": [""]}, "invalid_targets"),
        ({"source_ids": [1], "targets": ["a,b"]}, "invalid_targets"),
        ({"source_ids": ["x"], "targets": ["a"]}, "invalid_source_ids"),
    ])
    def test_validation(self, admin_client, body, code):
        resp = admin_client.post("/api/v1/metadata-manager/tags/merge", json=body)
        assert resp.status_code == 400, resp.get_data(as_text=True)
        assert resp.get_json()["error"]["code"] == code

    def test_missing_value(self, admin_client):
        assert _merge(admin_client, "tags", [999999], ["x"]).status_code == 404

    def test_single_value_fields_take_one_target(self, admin_client, mm_books):
        series = _values(admin_client, "series")
        resp = _merge(admin_client, "series", [series["MM Saga"]["id"]], ["A", "B"])
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_targets"


class TestList:
    def test_counts_include_hidden_books(self, admin_client, mm_books):
        tags = _values(admin_client, "tags")
        assert tags["mm stars"]["count"] == 2
        assert tags["mm keep"]["count"] == 2
        assert tags["Private"]["count"] == 1

    def test_languages_have_names(self, admin_client):
        langs = admin_client.get("/api/v1/metadata-manager/languages").get_json()["values"]
        eng = next(v for v in langs if v["code"] == "eng")
        assert eng["name"] == "English" and eng["count"] >= 4

    def test_search(self, admin_client, mm_books):
        body = admin_client.get("/api/v1/metadata-manager/tags?q=STARS").get_json()
        assert [v["name"] for v in body["values"]] == ["mm stars"]


class TestSimilar:
    def test_groups(self):
        from cps.api.metadata_manager import similar_groups
        values = [{"id": i, "name": n, "count": c} for i, (n, c) in enumerate([
            ("Sci-Fi", 3), ("scifi", 1), ("Science Fiction", 9), ("Fantasy", 4), ("fantasy ", 1),
            ("Rowling, J.K.", 2), ("J.K. Rowling", 5), ("Thriller", 2), ("Thrillers", 1), ("Glass", 1),
            ("Sci Fi", 1), ("Science & Nature", 1), ("Science and Nature", 2)], start=1)]
        groups = [[v["name"] for v in g] for g in similar_groups(values)]
        assert ["J.K. Rowling", "Rowling, J.K."] in groups
        assert ["Fantasy", "fantasy "] in groups
        assert ["Thriller", "Thrillers"] in groups
        assert ["Sci-Fi", "Sci Fi", "scifi"] in groups
        assert ["Science and Nature", "Science & Nature"] in groups
        assert not any("Glass" in g or "Science Fiction" in g for g in groups)

    def test_endpoint(self, admin_client, mm_books):
        body = admin_client.get("/api/v1/metadata-manager/publishers/similar").get_json()
        assert body["groups"] == [] or all(len(g) > 1 for g in body["groups"])


class TestMerge:
    def test_preview(self, admin_client, mm_books):
        tags = _values(admin_client, "tags")
        resp = admin_client.post("/api/v1/metadata-manager/tags/preview", json={
            "source_ids": [tags["mm cosmos"]["id"], tags["mm stars"]["id"]], "targets": ["MM Space"]})
        body = resp.get_json()
        assert body["books"] == 2
        assert body["targets"] == [{"name": "MM Space", "id": None, "new": True}]
        assert body["removed"] == 2
        assert {s["title"] for s in body["sample"]} == {"MM One", "MM Two"}

    def test_merge_into_new_name_dedupes_per_book(self, admin_client, mm_books):
        one, two, three = mm_books
        tags = _values(admin_client, "tags")
        resp = _merge(admin_client, "tags", [tags["mm cosmos"]["id"], tags["mm stars"]["id"],
                                             tags["MM Astronomy"]["id"]], ["MM Space"])
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["books_changed"] == 2
        assert _book_tags(one) == ["MM Space", "mm keep"]
        assert _book_tags(two) == ["MM Space"]
        assert _book_tags(three) == ["mm keep"]
        after = _values(admin_client, "tags")
        assert "mm cosmos" not in after and "mm stars" not in after and "MM Astronomy" not in after
        assert after["MM Space"]["count"] == 2
        # The busiest source was renamed in place and kept its id.
        assert after["MM Space"]["id"] == tags["mm stars"]["id"]

    def test_merge_into_existing(self, admin_client, mm_books):
        one, two, three = mm_books
        tags = _values(admin_client, "tags")
        resp = _merge(admin_client, "tags", [tags["mm cosmos"]["id"]], ["MM KEEP"])
        assert resp.status_code == 200
        assert resp.get_json()["targets"][0]["name"] == "MM KEEP"
        assert _book_tags(one) == ["mm keep", "mm stars"]

    def test_map_to_several_tags(self, admin_client, mm_books):
        one, two, three = mm_books
        tags = _values(admin_client, "tags")
        resp = _merge(admin_client, "tags", [tags["mm cosmos"]["id"]], ["mm keep", "MM Space"])
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert _book_tags(one) == ["MM Space", "mm keep", "mm stars"]
        assert "mm cosmos" not in _values(admin_client, "tags")

    def test_case_only_rename(self, admin_client, mm_books):
        one = mm_books[0]
        tags = _values(admin_client, "tags")
        resp = _merge(admin_client, "tags", [tags["mm cosmos"]["id"]], ["mm Cosmos"])
        assert resp.status_code == 200
        assert resp.get_json()["renamed"]["to"] == "mm Cosmos"
        assert "mm Cosmos" in _book_tags(one)

    def test_marks_books_changed(self, admin_client, mm_books):
        from cps import calibre_db, db, paths
        one, two, three = mm_books
        tags = _values(admin_client, "tags")
        _merge(admin_client, "tags", [tags["mm cosmos"]["id"]], ["MM Space"])
        calibre_db.session.expire_all()
        changed = calibre_db.session.query(db.Books).get(one)
        untouched = calibre_db.session.query(db.Books).get(three)
        assert changed.last_modified.year >= 2026
        assert untouched.last_modified.year == 2020
        dirty = {r.book for r in calibre_db.session.query(db.Metadata_Dirtied)}
        assert one in dirty and three not in dirty
        logs = [f for f in os.listdir(paths.metadata_change_logs_dir()) if f.endswith("-{}.json".format(one))]
        assert logs

    def test_series_merge_and_rename(self, admin_client, mm_books):
        from cps import calibre_db, db
        one, two, three = mm_books
        series = _values(admin_client, "series")
        resp = _merge(admin_client, "series", [series["MM saga 2"]["id"]], ["MM Saga"])
        assert resp.status_code == 200
        calibre_db.session.expire_all()
        assert calibre_db.session.query(db.Books).get(two).series[0].name == "MM Saga"
        after = _values(admin_client, "series")
        assert "MM saga 2" not in after and after["MM Saga"]["count"] == 2
        resp = _merge(admin_client, "series", [after["MM Saga"]["id"]], ["MM The Saga"])
        assert resp.status_code == 200
        row = calibre_db.session.query(db.Series).filter(db.Series.name == "MM The Saga").one()
        assert row.sort  # calibre's trigger filled the sort

    def test_publisher_merge(self, admin_client, mm_books):
        from cps import calibre_db, db
        one, two, three = mm_books
        pubs = _values(admin_client, "publishers")
        resp = _merge(admin_client, "publishers", [pubs["MM House"]["id"], pubs["MM House Ltd"]["id"]],
                      ["MM House Books"])
        assert resp.status_code == 200
        assert resp.get_json()["books_changed"] == 2
        calibre_db.session.expire_all()
        for book_id in (one, two):
            assert calibre_db.session.query(db.Books).get(book_id).publishers[0].name == "MM House Books"
        after = _values(admin_client, "publishers")
        assert after["MM House Books"]["count"] == 2 and "MM House Ltd" not in after

    def test_language_merge_validates_codes(self, admin_client):
        langs = {v["code"]: v for v in admin_client.get("/api/v1/metadata-manager/languages").get_json()["values"]}
        resp = _merge(admin_client, "languages", [langs["deu"]["id"]], ["Klingonish"])
        assert resp.status_code == 400
        resp = admin_client.post("/api/v1/metadata-manager/languages/preview",
                                 json={"source_ids": [langs["deu"]["id"]], "targets": ["English"]})
        body = resp.get_json()
        assert body["targets"][0]["name"] == "eng" and body["targets"][0]["new"] is False

    def test_language_merge(self, admin_client, mm_books):
        from cps import calibre_db, db
        from sqlalchemy import text
        s = calibre_db.session
        s.execute(text("INSERT INTO languages (lang_code) VALUES ('fra')"))
        fra = s.execute(text("SELECT id FROM languages WHERE lang_code = 'fra'")).scalar()
        s.execute(text("UPDATE books_languages_link SET lang_code = :f WHERE book = :b"),
                  {"f": fra, "b": mm_books[2]})
        s.commit()
        resp = _merge(admin_client, "languages", [fra], ["en"])
        assert resp.status_code == 200, resp.get_data(as_text=True)
        s.expire_all()
        assert [lang.lang_code for lang in s.query(db.Books).get(mm_books[2]).languages] == ["eng"]
        assert s.execute(text("SELECT COUNT(*) FROM languages WHERE lang_code = 'fra'")).scalar() == 0


class TestDelete:
    def test_delete_takes_value_off_books(self, admin_client, mm_books):
        one, two, three = mm_books
        tags = _values(admin_client, "tags")
        resp = admin_client.post("/api/v1/metadata-manager/tags/delete", json={"ids": [tags["mm keep"]["id"]]})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["books_changed"] == 2
        assert _book_tags(three) == []
        assert "mm keep" not in _values(admin_client, "tags")

    def test_delete_unused(self, admin_client):
        from cps import calibre_db
        from sqlalchemy import text
        calibre_db.session.execute(text("INSERT INTO tags (name) VALUES ('mm orphan')"))
        calibre_db.session.commit()
        tags = _values(admin_client, "tags")
        assert tags["mm orphan"]["count"] == 0
        resp = admin_client.post("/api/v1/metadata-manager/tags/delete", json={"ids": [tags["mm orphan"]["id"]]})
        assert resp.get_json()["books_changed"] == 0
        assert "mm orphan" not in _values(admin_client, "tags")


class TestChangedCount:
    def test_books_holding_only_the_kept_value_do_not_count(self, admin_client, mm_books):
        one, two, three = mm_books
        tags = _values(admin_client, "tags")
        # "mm keep" is on One and Three; "mm cosmos" only on One. Merging cosmos into keep
        # changes One only.
        ids = [tags["mm cosmos"]["id"], tags["mm keep"]["id"]]
        preview = admin_client.post("/api/v1/metadata-manager/tags/preview",
                                    json={"source_ids": ids, "targets": ["mm keep"]}).get_json()
        assert preview["books"] == 1
        result = _merge(admin_client, "tags", ids, ["mm keep"]).get_json()
        assert result["books_changed"] == 1
        assert _book_tags(three) == ["mm keep"]
