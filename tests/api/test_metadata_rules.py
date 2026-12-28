# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Metadata manager's rules for new books, and undo for changes to the whole library."""

import json
from contextlib import closing
from types import SimpleNamespace

import pytest

from conftest import _add_user, login
from test_api_edit import editor  # noqa: F401  (fixtures)
from test_api_metadata_manager import _book_tags, _merge, _values, mm_books  # noqa: F401  (fixtures)

pytestmark = pytest.mark.unit

API = "/api/v1/metadata-manager/"


@pytest.fixture(autouse=True)
def clean_rules(api_app):
    import value_rules

    def clean():
        with closing(value_rules.connect()) as con, con:
            for table in ("rules", "options", "left_out", "changes"):
                con.execute("DELETE FROM cwa_value_" + table)
    clean()     # merges in other tests are in the list of changes too
    yield
    clean()


def _ok(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _rules(client, field="tags"):
    return {s["source"]: li["target_names"] for li in _ok(client.get(API + field + "/rules"))["lines"] for s in li["sources"]}


def _save(client, sources, targets, field="tags", **more):
    return client.post(API + field + "/rules", json=dict({"sources": sources, "targets": targets}, **more))


def _undo(client, change, field="tags", **more):
    return client.post("{}{}/changes/{}/undo".format(API, field, change), json=more)


class TestMergeBecomesARule:
    def test_merge_for_new_books(self, admin_client, mm_books):
        tags = _values(admin_client, "tags")
        body = _ok(admin_client.post(API + "tags/merge", json={
            "source_ids": [tags["mm stars"]["id"], tags["mm cosmos"]["id"]], "targets": ["mm Space"], "for_new_books": True}))
        assert body["books_changed"] == 2 and body["change"]
        assert _rules(admin_client) == {"mm stars": ["mm Space"], "mm cosmos": ["mm Space"]}
        # Without the box nothing is remembered for new books, but rules follow the new name.
        tags = _values(admin_client, "tags")
        _ok(_merge(admin_client, "tags", [tags["mm Space"]["id"]], ["mm Universe"]))
        assert _rules(admin_client) == {"mm stars": ["mm Universe"], "mm cosmos": ["mm Universe"]}

    def test_delete_for_new_books(self, admin_client, mm_books):
        tags = _values(admin_client, "tags")
        _ok(admin_client.post(API + "tags/delete", json={"ids": [tags["mm stars"]["id"]], "for_new_books": True}))
        assert _rules(admin_client) == {"mm stars": []}

    def test_a_new_spelling_needs_no_rule(self, admin_client, mm_books):
        tags = _values(admin_client, "tags")
        _ok(admin_client.post(API + "tags/merge", json={"source_ids": [tags["mm stars"]["id"]], "targets": ["MM Stars"],
                                                        "for_new_books": True}))
        assert _rules(admin_client) == {}

    def test_the_box_must_be_true_or_false(self, admin_client, mm_books):
        tags = _values(admin_client, "tags")
        resp = admin_client.post(API + "tags/delete", json={"ids": [tags["mm stars"]["id"]], "for_new_books": "yes"})
        assert resp.status_code == 400 and "mm stars" in _values(admin_client, "tags")


class TestUndo:
    def before(self, books):
        return [_book_tags(b) for b in books]

    def test_merge_and_back(self, admin_client, mm_books):
        before, tags = self.before(mm_books), _values(admin_client, "tags")
        change = _ok(admin_client.post(API + "tags/merge", json={
            "source_ids": [tags[n]["id"] for n in ("mm stars", "mm cosmos", "MM Astronomy")], "targets": ["mm keep"],
            "for_new_books": True}))["change"]
        assert self.before(mm_books) == [["mm keep"]] * 3
        assert _ok(_undo(admin_client, change, dry_run=True)) == {"books": 2, "skipped": 0, "rules": 3}
        assert self.before(mm_books) == [["mm keep"]] * 3
        assert _ok(_undo(admin_client, change))["books_changed"] == 2
        assert self.before(mm_books) == before and _rules(admin_client) == {}
        assert _undo(admin_client, change).status_code == 409

    @pytest.mark.parametrize("sources,targets", [
        (["mm stars"], ["mm Sky"]),                       # rename in place
        (["mm stars"], ["MM STARS"]),                     # same name, new spelling
        (["mm stars", "mm cosmos"], ["MM Stars"]),        # both at once
        (["mm stars"], ["mm Sky", "mm keep"]),            # split, one half there already
        (["mm stars", "mm keep"], ["mm keep", "mm Sky"]),
    ])
    def test_every_kind_of_merge(self, admin_client, mm_books, sources, targets):
        before, tags = self.before(mm_books), _values(admin_client, "tags")
        change = _ok(_merge(admin_client, "tags", [tags[n]["id"] for n in sources], targets))["change"]
        assert self.before(mm_books) != before
        assert _ok(_undo(admin_client, change))["skipped"] == 0
        assert self.before(mm_books) == before
        assert {n: v["count"] for n, v in _values(admin_client, "tags").items()} == {n: v["count"] for n, v in tags.items()}

    def test_a_book_edited_since_keeps_its_edit(self, admin_client, mm_books):
        tags = _values(admin_client, "tags")
        change = _ok(_merge(admin_client, "tags", [tags["mm stars"]["id"]], ["mm Sky"]))["change"]
        _ok(admin_client.patch("/api/v1/books/{}".format(mm_books[0]), json={"tags": ["mm cosmos", "mm New"]}))
        _ok(admin_client.patch("/api/v1/books/{}".format(mm_books[1]), json={"tags": ["mm Sky", "mm Extra"]}))
        assert _ok(_undo(admin_client, change)) == {"books_changed": 1, "skipped": 1, "rules": 0}
        assert _book_tags(mm_books[0]) == ["mm New", "mm cosmos"]
        assert _book_tags(mm_books[1]) == ["mm Extra", "mm stars"]     # its other edit stays too

    @pytest.mark.parametrize("field", ["series", "publishers"])
    def test_one_value_per_book(self, admin_client, mm_books, field):
        old = {"series": "MM saga 2", "publishers": "MM House Ltd"}[field]
        new = {"series": "MM Saga", "publishers": "MM House"}[field]
        values = _values(admin_client, field)
        merged = _ok(_merge(admin_client, field, [values[old]["id"]], [new]))["change"]
        assert _values(admin_client, field)[new]["count"] == 2
        _ok(_undo(admin_client, merged, field))
        assert {_values(admin_client, field)[n]["count"] for n in (old, new)} == {1}
        gone = _ok(admin_client.post(API + field + "/delete", json={"ids": [_values(admin_client, field)[old]["id"]]}))["change"]
        # Someone gave the book another one meanwhile: that one stays.
        name = {"series": "series", "publishers": "publisher"}[field]
        _ok(admin_client.patch("/api/v1/books/{}".format(mm_books[1]), json={name: "MM Other"}))
        assert _ok(_undo(admin_client, gone, field))["skipped"] == 1
        assert _values(admin_client, field)["MM Other"]["count"] == 1

    def test_unused_values_come_back(self, admin_client, mm_books):
        from cps import calibre_db
        from sqlalchemy import text
        calibre_db.session.execute(text("INSERT INTO tags (name) VALUES ('mm unused')"))
        calibre_db.session.commit()
        value = _values(admin_client, "tags")["mm unused"]["id"]
        change = _ok(admin_client.post(API + "tags/delete", json={"ids": [value]}))["change"]
        assert "mm unused" not in _values(admin_client, "tags")
        _ok(_undo(admin_client, change))
        assert _values(admin_client, "tags")["mm unused"]["count"] == 0

    def test_list_and_newest_first(self, admin_client, mm_books):
        for name in ("mm stars", "mm cosmos"):
            _ok(_merge(admin_client, "tags", [_values(admin_client, "tags")[name]["id"]], ["mm keep"]))
        changes = _ok(admin_client.get(API + "tags/changes"))["changes"]
        assert [(c["summary"]["from"], c["summary"]["to"], c["books"], c["made_by"]) for c in changes] == [
            (["mm cosmos"], ["mm keep"], 1, "admin"), (["mm stars"], ["mm keep"], 2, "admin")]
        assert _ok(admin_client.get(API + "series/changes"))["changes"] == []
        assert _undo(admin_client, changes[0]["id"], "series").status_code == 404

    def test_undone_books_are_marked_changed(self, admin_client, mm_books):
        from cps import calibre_db, db
        change = _ok(_merge(admin_client, "tags", [_values(admin_client, "tags")["mm stars"]["id"]], ["mm Sky"]))["change"]
        s = calibre_db.session
        s.query(db.Metadata_Dirtied).filter(db.Metadata_Dirtied.book.in_(mm_books)).delete()
        s.commit()
        _ok(_undo(admin_client, change))
        assert {r[0] for r in s.query(db.Metadata_Dirtied.book).filter(db.Metadata_Dirtied.book.in_(mm_books))} == set(mm_books[:2])


class TestRules:
    def test_save_and_apply(self, admin_client, mm_books):
        before = [_book_tags(b) for b in mm_books]
        body = _ok(_save(admin_client, ["MM ST*", "mm astronomy", "mm not here"], ["mm Space"], apply=True))
        assert body["books_changed"] == 2 and body["library"]["values"] == 0
        assert _book_tags(mm_books[0]) == ["mm Space", "mm cosmos", "mm keep"]
        assert _book_tags(mm_books[1]) == ["mm Space"]
        # Its undo takes the rule back with the books.
        _ok(_undo(admin_client, body["change"]))
        assert [_book_tags(b) for b in mm_books] == before and _rules(admin_client) == {}

    def test_save_only_leaves_the_library(self, admin_client, mm_books):
        body = _ok(_save(admin_client, ["mm stars"], []))
        assert body["books_changed"] == 0 and "mm stars" in _book_tags(mm_books[0])
        assert body["library"] == {"values": 1, "books": 2, "changes": [{"from": ["mm stars"], "to": []}]}
        assert body["lines"][0]["sources"][0]["library"] == 2
        body = _ok(admin_client.post(API + "tags/rules/apply"))
        assert body["books_changed"] == 2 and body["library"]["books"] == 0
        assert _ok(admin_client.post(API + "tags/rules/apply"))["change"] is None     # nothing left to do

    def test_preview(self, admin_client, mm_books):
        _ok(_save(admin_client, ["mm stars"], ["mm Sky"]))
        _ok(_save(admin_client, ["mm Space"], ["mm Void"]))
        body = _ok(admin_client.post(API + "tags/rules/preview", json={"sources": ["mm s*", "mm stars"], "targets": ["mm Space"]}))
        assert body["library"] == [{"name": "mm stars", "count": 2}] and body["books"] == 2
        assert [b["title"] for b in body["sample"]] == ["MM One", "MM Two"]
        assert {r["source"]: r["targets"] for r in body["replaces"]} == {"mm stars": ["mm Sky"], "mm Space": ["mm Void"]}
        assert "mm stars" in _book_tags(mm_books[0]) and len(_rules(admin_client)) == 2

    def test_what_a_rule_gives_is_not_one_of_its_names(self, admin_client, mm_books):
        body = _ok(_save(admin_client, ["mm stars", "MM SPACE"], ["mm Space"], apply=True))
        assert body["books_changed"] == 2 and _rules(admin_client) == {"mm stars": ["mm Space"]}
        _ok(_save(admin_client, ["mm Space"], ["mm Space"]))               # alone: kept as it is
        _ok(_save(admin_client, ["mm a", "mm b"], ["mm b", "mm c"]))       # a split may keep its name
        assert _rules(admin_client) == {"mm stars": ["mm Space"], "mm Space": ["mm Space"],
                                        "mm a": ["mm b", "mm c"], "mm b": ["mm b", "mm c"]}

    def test_rules_that_point_at_each_other_end(self, admin_client, mm_books):
        """Only a file can bring these. Every name is looked up once."""
        _ok(admin_client.post(API + "tags/rules/import", json={"text": "from,to\nmm stars,mm cosmos\nmm cosmos,mm stars\n"}))
        got = _ok(admin_client.post(API + "tags/rules/try", json={"values": ["mm stars", "mm cosmos"]}))
        assert [r["becomes"] for r in got["results"]] == [["mm cosmos"], ["mm stars"]]
        assert admin_client.post(API + "tags/rules/apply").status_code == 200

    def test_preview_names_the_rules_that_follow(self, admin_client):
        _ok(_save(admin_client, ["mm Brit"], ["mm British"]))
        change = {"sources": ["mm British"], "targets": ["mm European"]}
        body = _ok(admin_client.post(API + "tags/rules/preview", json=change))
        assert body["replaces"] == [{"source": "mm Brit", "targets": ["mm British"]}]
        _ok(_save(admin_client, **change))
        assert _rules(admin_client) == {"mm Brit": ["mm European"], "mm British": ["mm European"]}

    def test_edit_replaces_the_line(self, admin_client):
        _ok(_save(admin_client, ["a one", "a two"], ["A"]))
        _ok(_save(admin_client, ["a two", "a three"], ["B"], instead_of=["a one", "a two"]))
        assert _rules(admin_client) == {"a two": ["B"], "a three": ["B"]}
        _ok(admin_client.post(API + "tags/rules/delete", json={"sources": ["A TWO"]}))
        assert _rules(admin_client) == {"a three": ["B"]}

    def test_a_line_for_each_outcome(self, admin_client):
        _ok(_save(admin_client, ["b", "a"], ["Z"]))
        _ok(_save(admin_client, ["junk"], []))
        _ok(_save(admin_client, ["Own"], ["Own"]))
        lines = _ok(admin_client.get(API + "tags/rules"))["lines"]
        assert [([s["name"] for s in li["sources"]], li["targets"], li["kept"]) for li in lines] == [
            (["Own"], ["Own"], True), (["a", "b"], ["Z"], False), (["junk"], [], False)]

    @pytest.mark.parametrize("body", [
        {"sources": [], "targets": ["x"]}, {"sources": ["*"], "targets": []}, {"sources": ["a,b"], "targets": ["x"]},
        {"sources": ["abc"], "targets": ["x*"]}, {"sources": ["abc"]}, {"sources": [1], "targets": []},
        {"sources": ["x" * 300], "targets": []}])
    def test_bad_rules(self, admin_client, body):
        assert admin_client.post(API + "tags/rules", json=body).status_code == 400
        assert _rules(admin_client) == {}

    def test_languages_by_name(self, admin_client):
        body = _ok(_save(admin_client, ["enm"], ["English"], field="languages"))
        [line] = body["lines"]
        assert line["target_names"] == ["eng"] and line["targets"] == ["English"]

    def test_one_series_per_book(self, admin_client):
        assert _save(admin_client, ["A"], ["B", "C"], field="series").status_code == 400

    def test_try(self, admin_client):
        _ok(_save(admin_client, ["SF"], ["Science Fiction"]))
        _ok(admin_client.patch(API + "tags/rules/options", json={"split": True, "known_only": True}))
        body = _ok(admin_client.post(API + "tags/rules/try", json={"values": ["sf", "Fiction / Classic", "Zzz", ""]}))
        assert [(r["value"], r["becomes"], r["unknown"], r["rules"]) for r in body["results"]] == [
            ("sf", ["Science Fiction"], [], ["SF"]), ("Fiction / Classic", ["Classic"], ["Fiction"], []),
            ("Zzz", [], ["Zzz"], [])]
        assert body["book"] == ["Science Fiction", "Classic"]
        assert _ok(admin_client.get(API + "tags/rules"))["left_out"] == []      # trying counts for nothing

    def test_split_also_works_on_the_library(self, admin_client, mm_books):
        _ok(_merge(admin_client, "tags", [_values(admin_client, "tags")["mm stars"]["id"]], ["mm Sky / mm Night"]))
        body = _ok(admin_client.patch(API + "tags/rules/options", json={"split": True}))
        assert body["library"]["changes"] == [{"from": ["mm Sky / mm Night"], "to": ["mm Sky", "mm Night"]}]
        _ok(admin_client.post(API + "tags/rules/apply"))
        assert _book_tags(mm_books[1]) == ["MM Astronomy", "mm Night", "mm Sky"]

    def test_options_are_for_tags(self, admin_client):
        assert admin_client.patch(API + "series/rules/options", json={"split": True}).status_code == 400
        assert admin_client.patch(API + "tags/rules/options", json={"else": True}).status_code == 400

    def test_left_out(self, admin_client):
        import value_rules
        _ok(admin_client.patch(API + "tags/rules/options", json={"known_only": True}))
        rules = value_rules.load(known=lambda f, k: set())
        rules.clean("tags", ["BookTok", "Zombies"])
        value_rules.save_use(rules)
        assert {t["name"] for t in _ok(admin_client.get(API + "tags/rules"))["left_out"]} == {"BookTok", "Zombies"}
        body = _ok(admin_client.post(API + "tags/rules/left-out", json={"names": ["booktok"]}))
        assert [t["name"] for t in body["left_out"]] == ["Zombies"]
        # Letting one in: a rule that keeps it takes it off the list.
        assert _ok(_save(admin_client, ["Zombies"], ["Zombies"]))["left_out"] == []


class TestFiles:
    def test_there_and_back(self, admin_client):
        _ok(_save(admin_client, ["SF", 'Quoted "name"'], ["Science Fiction", "Space"]))
        _ok(_save(admin_client, ["Junk"], []))
        exported = admin_client.get(API + "tags/rules/export")
        assert exported.mimetype == "text/csv"
        before = _rules(admin_client)
        _ok(admin_client.post(API + "tags/rules/delete", json={"sources": list(before)}))
        text = exported.get_data(as_text=True)
        dry = _ok(admin_client.post(API + "tags/rules/import", json={"text": text, "dry_run": True}))
        assert dry == {"added": 3, "replaced": 0, "same": 0, "skipped": [], "skipped_total": 0} and _rules(admin_client) == {}
        _ok(admin_client.post(API + "tags/rules/import", json={"text": text}))
        assert _rules(admin_client) == before
        assert _ok(admin_client.post(API + "tags/rules/import", json={"text": text}))["imported"]["same"] == 3

    @pytest.mark.parametrize("text", [
        json.dumps({"rules": [{"incoming": "SF", "targets": ["Science Fiction"]}, {"incoming": "Junk", "targets": []}]}),
        json.dumps({"map": {"SF": "Science Fiction", "Junk": []}}),
        "SF\tScience Fiction\nJunk\t\n", "SF;Science Fiction\r\nJunk;\r\n", "from,to\nSF,Science Fiction\n\nJunk\n"])
    def test_other_files(self, admin_client, text):
        _ok(admin_client.post(API + "tags/rules/import", json={"text": text}))
        assert _rules(admin_client) == {"SF": ["Science Fiction"], "Junk": []}

    def test_what_does_not_fit_is_named(self, admin_client):
        _ok(_save(admin_client, ["SF"], ["Other"]))
        result = _ok(admin_client.post(API + "tags/rules/import", json={"text": "SF,Science Fiction\n*,x\nok,y\n"}))["imported"]
        assert (result["added"], result["replaced"], result["skipped_total"]) == (1, 1, 1)
        assert result["skipped"][0]["line"] == 2 and result["skipped"][0]["name"] == "*"
        for text in ("", "{not json", "[]"):
            assert admin_client.post(API + "tags/rules/import", json={"text": text}).status_code == 400


class TestNamesUsedElsewhere:
    @pytest.fixture
    def shelf(self, api_app):
        from cps import ub
        row = ub.MagicShelf(name="Space books", user_id=1, rules={"condition": "OR", "rules": [
            {"field": "tag", "operator": "equal", "value": "MM Stars"},
            {"condition": "AND", "rules": [{"field": "tag", "operator": "in", "value": ["mm stars", "mm cosmos"]},
                                           {"field": "title", "operator": "equal", "value": "mm stars"}]}]})
        ub.session.add(row)
        ub.session.commit()
        yield row
        ub.session.delete(row)
        ub.session.commit()

    @pytest.fixture
    def reader(self, api_app):
        from cps import ub
        user = ub.session.query(ub.User).filter_by(name="reader").one()
        before = user.denied_tags
        user.denied_tags = "Private,mm stars"
        ub.session.commit()
        yield user
        user.denied_tags = before
        ub.session.commit()

    def test_shelves_and_filters_follow_and_come_back(self, admin_client, mm_books, shelf, reader):
        value = _values(admin_client, "tags")["mm stars"]["id"]
        seen = _ok(admin_client.post(API + "tags/preview", json={"source_ids": [value], "targets": ["mm Sky"]}))
        assert seen["used_by"] == {"shelves": 1, "hidden_from": 1, "limited_to": 0}
        before = json.loads(json.dumps(shelf.rules))
        change = _ok(_merge(admin_client, "tags", [value], ["mm Sky"]))["change"]
        assert shelf.rules["rules"][0]["value"] == "mm Sky"
        assert [r["value"] for r in shelf.rules["rules"][1]["rules"]] == [["mm Sky", "mm cosmos"], "mm stars"]
        assert reader.denied_tags == "Private,mm Sky"
        _ok(_undo(admin_client, change))
        assert shelf.rules == before and reader.denied_tags == "Private,mm stars"

    def test_a_hidden_book_stays_hidden(self, api_app, admin_client, mm_books, reader):
        _ok(_merge(admin_client, "tags", [_values(admin_client, "tags")["mm stars"]["id"]], ["mm Sky", "mm Night"]))
        c = api_app.test_client()
        login(c, "reader")
        assert c.get("/api/v1/books/{}".format(mm_books[0])).status_code == 404

    def test_a_failed_change_changes_nothing(self, admin_client, mm_books, shelf, reader, monkeypatch):
        from sqlalchemy.exc import OperationalError
        from cps.api import metadata_manager as manager

        def broken(*args):
            raise OperationalError("x", {}, Exception("disk I/O error"))
        monkeypatch.setattr(manager, "_relink", broken)
        before = json.loads(json.dumps(shelf.rules))
        assert _merge(admin_client, "tags", [_values(admin_client, "tags")["mm stars"]["id"]], ["mm Sky"]).status_code == 500
        assert "mm stars" in _book_tags(mm_books[0])
        assert shelf.rules == before and reader.denied_tags == "Private,mm stars"
        assert _ok(admin_client.get(API + "tags/changes"))["changes"] == []


class TestAccess:
    PATHS = [("get", "tags/rules"), ("post", "tags/rules"), ("post", "tags/rules/preview"), ("post", "tags/rules/delete"),
             ("post", "tags/rules/apply"), ("post", "tags/rules/try"), ("patch", "tags/rules/options"),
             ("post", "tags/rules/left-out"), ("get", "tags/rules/export"), ("post", "tags/rules/import"),
             ("get", "tags/changes"), ("post", "tags/changes/1/undo")]

    @pytest.mark.parametrize("method,path", PATHS)
    def test_only_editors_who_see_everything(self, api_app, client, editor, method, path):
        assert getattr(client, method)(API + path, **({} if method == "get" else {"json": {}})).status_code == 401
        for name in ("reader", editor):
            c = api_app.test_client()
            login(c, name)
            assert getattr(c, method)(API + path, **({} if method == "get" else {"json": {}})).status_code == 403

    def test_an_editor_undoes_only_their_own_changes(self, api_app, admin_client, mm_books):
        from cps import constants, ub
        if not ub.session.query(ub.User).filter(ub.User.name == "mm librarian").first():
            _add_user(ub, "mm librarian", role=constants.ROLE_VIEWER | constants.ROLE_EDIT)
        theirs = api_app.test_client()
        login(theirs, "mm librarian")
        tags = _values(admin_client, "tags")
        admins = _ok(_merge(admin_client, "tags", [tags["mm stars"]["id"]], ["mm keep"]))["change"]
        own = _ok(_merge(theirs, "tags", [tags["mm cosmos"]["id"]], ["mm keep"]))["change"]
        assert [c["id"] for c in _ok(theirs.get(API + "tags/changes"))["changes"]] == [own]
        assert [c["id"] for c in _ok(admin_client.get(API + "tags/changes"))["changes"]] == [own, admins]
        assert _undo(theirs, admins).status_code == 404
        _ok(_undo(theirs, own))


class TestLookups:
    def test_what_the_editor_finds_is_tidied(self, admin_client, monkeypatch):
        from cps.api import metadata
        _ok(_save(admin_client, ["SF"], ["Science Fiction"]))
        _ok(_save(admin_client, ["Tor Books"], ["Tor"], field="publishers"))
        provider = SimpleNamespace(__id__="fake", __name__="Fake", last_error=None, search=lambda *a, **k: [
            {"id": 1, "title": "T", "tags": ["SF, Space"], "publisher": "Tor Books", "source": {}}])
        monkeypatch.setattr(metadata, "_providers", lambda: [provider])
        monkeypatch.setattr(metadata, "_global_enabled", dict)
        [found] = _ok(admin_client.post("/api/v1/metadata/search", json={"query": "t"}))["results"]
        assert found["tags"] == ["Science Fiction", "Space"] and found["publisher"] == "Tor"
        assert _ok(admin_client.get(API + "tags/rules"))["lines"][0]["hits"] == 0     # not used, not counted

    def test_an_automatic_fetch_is_tidied(self, admin_client):
        from cps import metadata_helper
        _ok(_save(admin_client, ["SF"], ["Science Fiction"]))
        written, rules = metadata_helper._tidied({"title": "T", "tags": ["SF", "Fiction, SF"], "series": ("Dune", 1.0)})
        assert written.tags == ["Science Fiction", "Fiction"] and (written.series, written.series_index) == ("Dune", 1.0)
        assert sum(rules.hits.values()) == 2
