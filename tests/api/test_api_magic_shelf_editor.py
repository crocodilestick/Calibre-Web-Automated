# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What the new magic shelf editor needs: Kobo sync, line icons, rule preview, features."""

import json
import re
from pathlib import Path

import pytest

from conftest import BOOKS, login, user_id
from cps import db
from test_api_shelves import RULES, created, magic  # noqa: F401  (fixtures)

pytestmark = pytest.mark.unit

URL = "/api/v1/magic-shelves"
REPO = Path(__file__).resolve().parents[2]


class TestKoboSync:
    def test_create_and_update(self, admin_client, created):
        from cps import ub
        created.append("Kobo Magic")
        shelf = admin_client.post(URL, json={"name": "Kobo Magic", "rules": RULES, "kobo_sync": True}).get_json()
        assert shelf["kobo_sync"] is True
        assert ub.session.query(ub.MagicShelf).get(shelf["id"]).kobo_sync is True
        data = admin_client.patch(f"{URL}/{shelf['id']}", json={"kobo_sync": False}).get_json()
        assert data["kobo_sync"] is False
        # Left out, it stays as it was.
        assert admin_client.patch(f"{URL}/{shelf['id']}", json={"icon": "K"}).get_json()["kobo_sync"] is False

    def test_defaults_off_and_listed(self, admin_client, created):
        created.append("No Kobo")
        shelf = admin_client.post(URL, json={"name": "No Kobo", "rules": RULES}).get_json()
        assert shelf["kobo_sync"] is False
        listed = next(s for s in admin_client.get(URL).get_json()["items"] if s["id"] == shelf["id"])
        assert listed["kobo_sync"] is False

    def test_must_be_boolean(self, admin_client, created):
        created.append("Bad Kobo")
        resp = admin_client.post(URL, json={"name": "Bad Kobo", "rules": RULES, "kobo_sync": "yes"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_kobo_sync"


class TestLineIcons:
    def test_valid_line_icons_are_stored(self, admin_client, created):
        created.append("Line Icon")
        shelf = admin_client.post(URL, json={"name": "Line Icon", "rules": RULES, "icon": "ns:feather:rose"}).get_json()
        assert shelf["icon"] == "ns:feather:rose"
        assert admin_client.patch(f"{URL}/{shelf['id']}", json={"icon": "ns:moon"}).get_json()["icon"] == "ns:moon"

    @pytest.mark.parametrize("icon", ["ns:nope", "ns:feather:neon", "ns:feather:rose:x", "ns:"])
    def test_unknown_line_icons_are_refused(self, admin_client, icon):
        resp = admin_client.post(URL, json={"name": "Bad Icon", "rules": RULES, "icon": icon})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_icon"

    def test_any_emoji_is_accepted(self, admin_client, created):
        created.append("Emoji Icon")
        shelf = admin_client.post(URL, json={"name": "Emoji Icon", "rules": RULES, "icon": "🧙‍♀️"}).get_json()
        assert shelf["icon"] == "🧙‍♀️"

    def test_python_and_frontend_icon_sets_match(self):
        from cps.magic_shelf_icons import LINE_ICONS, TINTS
        ts = (REPO / "frontend/src/lib/shelf-icons/line-icons.ts").read_text(encoding="utf-8")
        assert set(re.findall(r'"id": "([^"]+)"', ts)) == set(LINE_ICONS)
        tints = json.loads(ts[ts.index("TINTS: Record<string, [string, string]> = ") + 42:].rstrip().rstrip(";"))
        assert {k: tuple(v) for k, v in tints.items()} == TINTS


class TestPreview:
    def test_counts_and_samples_unsaved_rules(self, admin_client):
        from cps import ub
        before = ub.session.query(ub.MagicShelf).count()
        data = admin_client.post(f"{URL}/preview", json={"rules": RULES}).get_json()
        assert data["count"] == 2
        assert {b["title"] for b in data["books"]} <= {"Dune", "Dune Messiah", "Children of Dune"}
        assert len(data["books"]) == 2
        assert {"id", "title", "authors", "cover_url"} <= set(data["books"][0])
        assert ub.session.query(ub.MagicShelf).count() == before

    def test_sample_is_capped_and_newest_first(self, admin_client):
        every = {"condition": "OR", "rules": [
            {"id": "title", "field": "title", "type": "string", "operator": "is_not_empty", "value": None}]}
        data = admin_client.post(f"{URL}/preview", json={"rules": every}).get_json()
        assert data["count"] >= len(data["books"]) > 0
        assert len(data["books"]) <= 12
        dates = [b["date_added"] for b in data["books"]]
        assert dates == sorted(dates, reverse=True)

    def test_respects_what_the_user_may_see(self, client):
        login(client, "reader")
        rules = {"condition": "AND", "rules": [
            {"id": "title", "field": "title", "type": "string", "operator": "contains", "value": "e"}]}
        data = client.post(f"{URL}/preview", json={"rules": rules}).get_json()
        assert data["count"] == 4
        assert "Secret Diary" not in {b["title"] for b in data["books"]}

    def test_invalid_rules(self, admin_client):
        for body in ({}, {"rules": "x"}, {"rules": {"rules": []}}, {"rules": {"rules": [{"field": "nope"}]}}):
            resp = admin_client.post(f"{URL}/preview", json=body)
            assert resp.status_code == 400, body
            assert resp.get_json()["error"]["code"] == "invalid_rules"

    def test_requires_login(self, client):
        assert client.post(f"{URL}/preview", json={"rules": RULES}).status_code == 401

    def test_shelf_id_must_be_editable(self, reader_client, magic):
        resp = reader_client.post(f"{URL}/preview", json={"rules": RULES, "shelf_id": magic["public"]})
        assert resp.status_code == 404
        assert reader_client.post(f"{URL}/preview", json={"rules": RULES, "shelf_id": "1"}).status_code == 404

    def test_admin_previews_for_the_owner(self, admin_client, magic):
        resp = admin_client.post(f"{URL}/preview", json={"rules": RULES, "shelf_id": magic["private"]})
        assert resp.status_code == 200
        assert resp.get_json()["count"] == 2


class TestFeatures:
    def test_auth_me_reports_kobo(self, admin_client, monkeypatch):
        features = admin_client.get("/api/v1/auth/me").get_json()["features"]
        assert set(features) == {"kobo_sync", "kobo_magic_shelves", "page_counts", "reading_status", "download_sources",
                                 "book_requests", "upcoming", "web_stories", "whole_library",
                                 "translation_notices", "update_notices"}
        assert all(isinstance(v, bool) for v in features.values())
        assert not features["kobo_magic_shelves"] or features["kobo_sync"]

    def test_kobo_on(self, admin_client, api_app, monkeypatch):
        from cps import config, services
        if not services.kobo:
            pytest.skip("Kobo support not installed")
        old = (config.config_kobo_sync, config.config_kobo_sync_magic_shelves)
        try:
            config.config_kobo_sync, config.config_kobo_sync_magic_shelves = True, True
            features = admin_client.get("/api/v1/auth/me").get_json()["features"]
            features.pop("download_sources"), features.pop("book_requests"), features.pop("whole_library"), features.pop("upcoming"), features.pop("web_stories"), features.pop("translation_notices"), features.pop("update_notices")
            assert features == {"kobo_sync": True, "kobo_magic_shelves": True, "page_counts": db.HAS_PAGES_TABLE,
                            "reading_status": True}
            config.config_kobo_sync_magic_shelves = False
            features = admin_client.get("/api/v1/auth/me").get_json()["features"]
            features.pop("download_sources"), features.pop("book_requests"), features.pop("whole_library"), features.pop("upcoming"), features.pop("web_stories"), features.pop("translation_notices"), features.pop("update_notices")
            assert features == {"kobo_sync": True, "kobo_magic_shelves": False, "page_counts": db.HAS_PAGES_TABLE,
                            "reading_status": True}
        finally:
            config.config_kobo_sync, config.config_kobo_sync_magic_shelves = old


class TestQuickWinRules:
    """File format (#1385), Shelf (#1237) and Pages (#1016) rules."""

    @staticmethod
    def _rule(field, operator, value):
        return {"condition": "AND", "rules": [
            {"id": field, "field": field, "type": "string", "operator": operator, "value": value}]}

    def test_format_rule_is_case_insensitive(self, admin_client):
        from cps import calibre_db, db
        fmt = calibre_db.session.query(db.Data.format).first()[0]
        data = admin_client.post(f"{URL}/preview", json={"rules": self._rule("format", "equal", "." + fmt.lower())}).get_json()
        assert data["count"] > 0
        none = admin_client.post(f"{URL}/preview", json={"rules": self._rule("format", "equal", "NOPE")}).get_json()
        assert none["count"] == 0

    def test_shelf_rule(self, admin_client):
        created = admin_client.post("/api/v1/shelves", json={"name": "Rule test shelf"}).get_json()
        shelf_id = created["id"]
        try:
            from cps import calibre_db, db
            book_id = calibre_db.session.query(db.Books.id).first()[0]
            admin_client.post(f"/api/v1/shelves/{shelf_id}/books", json={"book_ids": [book_id]})
            data = admin_client.post(f"{URL}/preview", json={"rules": self._rule("shelf", "equal", shelf_id)}).get_json()
            assert data["count"] == 1
            assert data["books"][0]["id"] == book_id
        finally:
            admin_client.delete(f"/api/v1/shelves/{shelf_id}")

    def test_pages_rule_matches_nothing_without_counts(self, admin_client):
        from cps import db
        if db.HAS_PAGES_TABLE:
            return
        data = admin_client.post(f"{URL}/preview", json={"rules": self._rule("pages", "greater", 1)}).get_json()
        assert data["count"] == 0

    def test_custom_column_rule(self, admin_client):
        """#974: cc_<id> rules; an unknown column matches nothing."""
        me = admin_client.get("/api/v1/auth/me").get_json()
        assert isinstance(me["custom_columns"], list)
        data = admin_client.post(f"{URL}/preview", json={"rules": self._rule("cc_9999", "equal", "x")}).get_json()
        assert data["count"] == 0
        for col in me["custom_columns"]:
            data = admin_client.post(f"{URL}/preview", json={"rules": self._rule(f"cc_{col['id']}", "is_not_empty", "")})
            assert data.status_code == 200


    def test_custom_column_values_match(self, admin_client):
        """#974: text, enumeration and int columns filter on real values; no value never matches."""
        from test_merged_delete_cleanup import _add_book, _delete
        fantasy = _add_book("CC Rule Fantasy", genre="Fantasy", mood="Dark", pages=420)
        cosy = _add_book("CC Rule Cosy", genre="Cosy Mystery", mood="Light", pages=180)
        bare = _add_book("CC Rule Bare")
        try:
            def titles(field, op, value):
                data = admin_client.post(f"{URL}/preview", json={"rules": self._rule(field, op, value)}).get_json()
                return {b["title"] for b in data["books"] if b["title"].startswith("CC Rule")}
            assert titles("cc_1", "equal", "fantasy") == {"CC Rule Fantasy"}  # case-insensitive
            assert titles("cc_1", "contains", "myst") == {"CC Rule Cosy"}
            assert titles("cc_1", "not_equal", "Fantasy") == {"CC Rule Cosy", "CC Rule Bare"}
            assert titles("cc_2", "equal", "Dark") == {"CC Rule Fantasy"}
            assert titles("cc_3", "greater", "300") == {"CC Rule Fantasy"}
            assert titles("cc_3", "less", "300") == {"CC Rule Cosy"}
            assert titles("cc_3", "is_empty", "") == {"CC Rule Bare"}
            assert titles("cc_3", "greater", "lots") == set()  # not a number: nothing
        finally:
            for book_id in (fantasy, cosy, bare):
                _delete(admin_client, book_id)


class TestRuleValues:
    """The rule editor's suggestions."""

    def _values(self, client, field, q=""):
        resp = client.get(f"{URL}/values", query_string={"field": field, "q": q})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()

    def _pairs(self, client, field, q=""):
        return [(i["value"], i["count"]) for i in self._values(client, field, q)["items"]]

    def test_values_with_counts(self, admin_client):
        assert dict(self._pairs(admin_client, "tag")).items() >= {"Science Fiction": 2, "Classic": 2, "Private": 1}.items()
        assert ("Frank Herbert", 2) in self._pairs(admin_client, "author")
        assert ("Dune", 2) in self._pairs(admin_client, "series")
        assert ("Chilton", 1) in self._pairs(admin_client, "publisher")
        assert {"EPUB", "PDF"} <= dict(self._pairs(admin_client, "format")).keys()

    def test_search_ignores_case_and_matches_inside(self, admin_client):
        assert self._pairs(admin_client, "tag", "FICT") == [("Science Fiction", 2)]
        assert self._values(admin_client, "tag", "no such tag") == {"field": "tag", "total": 0, "items": []}

    def test_languages_have_names_and_codes(self, admin_client):
        item = self._values(admin_client, "language", "germ")["items"][0]
        assert (item["value"], item["label"]) == ("deu", "German")

    def test_all_languages(self, admin_client):
        """The edit page offers languages no book has yet, and finds one by its code."""
        def ask(**query):
            resp = admin_client.get(f"{URL}/values", query_string={"field": "language", **query})
            return [(i["value"], i["label"], i["count"]) for i in resp.get_json()["items"]]
        assert ask(q="french") == []
        assert ("fra", "French", 0) in ask(q="french", all="1")
        assert ask(q="fra", all="1")[0] == ("fra", "French", 0)
        assert ask(q="deu")[0][:2] == ("deu", "German")
        assert [i[0] for i in ask(all="1")[:2]] == ["eng", "deu"]  # the library's own first

    def test_hidden_books_give_nothing_away(self, reader_client):
        """reader may not see books tagged Private."""
        assert "Private" not in dict(self._pairs(reader_client, "tag"))
        assert "Anne Nonymous" not in dict(self._pairs(reader_client, "author"))

    @pytest.mark.parametrize("field", ["", "title", "rating", "read_status", "cc_3", "cc_9999", "cc_x"])
    def test_fields_without_a_list(self, admin_client, field):
        resp = admin_client.get(f"{URL}/values", query_string={"field": field})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_field"

    def test_needs_an_account(self, client):
        assert client.get(f"{URL}/values?field=tag").status_code == 401

    def test_custom_text_column(self, admin_client):
        from test_merged_delete_cleanup import _add_book, _delete
        books = [_add_book("Values A", genre="Ärzteroman"), _add_book("Values B", genre="Ärzteroman")]
        try:
            assert ("Ärzteroman", 2) in self._pairs(admin_client, "cc_1", "ärzte")
        finally:
            for book_id in books:
                _delete(admin_client, book_id)

    def test_author_with_a_comma(self, admin_client):
        """calibre stores the comma as "|"; the suggestion and a rule both use the comma."""
        from cps import calibre_db
        def rename(old, new):       # looked up each time: a request ends the session it came from
            calibre_db.session.query(db.Authors).filter(db.Authors.name == old).one().name = new
            calibre_db.session.commit()
        rename("Jane Austen", "Jane Austen| Jr.")
        try:
            assert self._pairs(admin_client, "author", "austen, j") == [("Jane Austen, Jr.", 1)]
            for value in ("Jane Austen, Jr.", "Jane Austen| Jr."):
                rules = {"condition": "AND", "rules": [{"id": "author", "operator": "equal", "value": value}]}
                data = admin_client.post(f"{URL}/preview", json={"rules": rules}).get_json()
                assert [b["title"] for b in data["books"]] == ["Emma"], value
        finally:
            rename("Jane Austen| Jr.", "Jane Austen")


class TestSeveralValues:
    """"is any of" and "is none of" rules."""

    def _titles(self, client, field, operator, value):
        rules = {"condition": "AND", "rules": [{"id": field, "operator": operator, "value": value}]}
        resp = client.post(f"{URL}/preview", json={"rules": rules})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return {b["title"] for b in resp.get_json()["books"]}

    @pytest.mark.parametrize("field,values,expected", [
        ("tag", ["science fiction", " Private "], {"Dune", "Dune Messiah", "Secret Diary"}),
        ("author", ["Jane Austen", "Franz Kafka"], {"Emma", "Der Process"}),
        ("language", ["deu"], {"Der Process"}),
        ("format", ["pdf", ".mobi"], {"Dune Messiah", "Der Process"}),
    ])
    def test_any_of_and_none_of(self, admin_client, field, values, expected):
        seeded = {"Dune", "Dune Messiah", "Emma", "Der Process", "Secret Diary"}
        assert self._titles(admin_client, field, "in", values) & seeded == expected
        assert self._titles(admin_client, field, "not_in", values) & seeded == seeded - expected

    @pytest.mark.parametrize("operator", ["in", "not_in"])
    @pytest.mark.parametrize("field", ["tag", "cc_1"])
    def test_an_empty_list_matches_nothing(self, admin_client, field, operator):
        assert self._titles(admin_client, field, operator, ["", " "]) == set()

    def test_custom_text_column(self, admin_client):
        from test_merged_delete_cleanup import _add_book, _delete
        books = [_add_book("Many A", genre="Fantasy"), _add_book("Many B", genre="Horror"), _add_book("Many C")]
        try:
            mine = {"Many A", "Many B", "Many C"}
            assert self._titles(admin_client, "cc_1", "in", ["fantasy", "HORROR"]) & mine == {"Many A", "Many B"}
            assert self._titles(admin_client, "cc_1", "not_in", ["fantasy"]) & mine == {"Many B", "Many C"}
        finally:
            for book_id in books:
                _delete(admin_client, book_id)

    def test_a_library_can_use_a_list(self, api_app):
        from cps import magic_shelf
        rule = {"id": "tag", "operator": "in", "value": ["Kids", "Comics"]}
        rules = {"condition": "AND", "rules": [rule]}
        with api_app.app_context():
            assert magic_shelf.build_strict_filter(rules, 1) is not None
            with pytest.raises(magic_shelf.UnusableRule):
                magic_shelf.build_strict_filter({"condition": "AND", "rules": [{**rule, "value": [""]}]}, 1)


def test_magic_shelf_series_name_sort(admin_client):
    """#1088: series name, then number; books without a series last."""
    rules = {"condition": "OR", "rules": [
        {"id": "title", "field": "title", "type": "string", "operator": "is_not_empty", "value": None}]}
    shelf = admin_client.post("/api/v1/magic-shelves", json={"name": "Series sort", "icon": "📚", "rules": rules}).get_json()
    try:
        for sort in ("seriesnameasc", "seriesnamedesc"):
            resp = admin_client.get(f"/api/v1/magic-shelves/{shelf['id']}/books?sort={sort}&per_page=200")
            assert resp.status_code == 200, resp.get_data(as_text=True)
            items = resp.get_json()["books"]["items"]
            names = [(s.get("name") if isinstance(s, dict) else s) for s in (b.get("series") for b in items)]
            with_series = [n for n in names if n]
            assert names[:len(with_series)] == with_series  # no-series books come last
            keys = [n.lower() for n in with_series]
            assert keys == sorted(keys, reverse=(sort == "seriesnamedesc"))
        # The shared list views don't offer it (no series join there): falls back to the default.
        assert admin_client.get("/api/v1/books?sort=seriesnameasc").get_json()["sort"] != "seriesnameasc"
    finally:
        admin_client.delete(f"/api/v1/magic-shelves/{shelf['id']}")


def test_built_in_shelves_are_named_in_the_readers_language(admin_client, monkeypatch):
    """The stored name stays English: it is what finds the shelf's template."""
    from cps import magic_shelf, ub

    def listed():
        return {s["id"]: s["name"] for s in admin_client.get("/api/v1/magic-shelves").get_json()["items"]}
    shelf_id = next(id_ for id_, name in listed().items() if name == "Highly Rated")
    monkeypatch.setattr(magic_shelf, "_", lambda text: "Hoch bewertet" if text == "Highly Rated" else text)
    assert listed()[shelf_id] == "Hoch bewertet"
    # The editor sends the name it shows; that is no new name.
    resp = admin_client.patch(f"/api/v1/magic-shelves/{shelf_id}", json={"name": "Hoch bewertet"})
    assert resp.status_code == 200 and resp.get_json()["name"] == "Hoch bewertet"
    ub.session.expire_all()
    assert ub.session.get(ub.MagicShelf, shelf_id).name == "Highly Rated"


class TestWhatTheReaderDid:
    """Rules on the user's own stars and reading, and on dates and sizes."""

    @pytest.fixture(autouse=True)
    def reading(self, api_app):
        from datetime import datetime
        from cps import ub
        from cps.progress_syncing.models import ReadingSession
        me = user_id(ub, "admin")
        states = ub.session.query(ub.KoboReadingState).filter(ub.KoboReadingState.user_id == me).all()
        for row in states + ub.session.query(ub.ReadBook).filter(ub.ReadBook.user_id == me).all():
            ub.session.delete(row)
        ub.session.flush()
        uuid = {b.id: b.uuid for b in db.CalibreDB(init=True).session.query(db.Books)}
        # 1 finished, 2 half read, 3 opened by somebody else only.
        rows = [ub.ReadBook(user_id=me, book_id=1, read_status=1, last_modified=datetime(2026, 3, 5, 20)),
                ub.KoboReadingState(user_id=me, book_id=2, current_bookmark=ub.KoboBookmark(
                    progress_percent=49.6, last_modified=datetime(2026, 4, 1))),
                ub.KoboReadingState(user_id=me + 1, book_id=3, current_bookmark=ub.KoboBookmark(progress_percent=80)),
                ReadingSession(user_id=me, book_id=1, source="web", key="rules-test", started=datetime(2026, 3, 6, 19),
                               ended=datetime(2026, 3, 6, 20), seconds=60),
                ub.ReaderReview(user_id=me, book_id=1, book_uuid=uuid[1], rating=9),
                ub.ReaderReview(user_id=me, book_id=2, book_uuid=uuid[2], text="No stars"),
                ub.ReaderReview(user_id=me + 1, book_id=3, book_uuid=uuid[3], rating=10)]
        ub.session.add_all(rows)
        ub.session.commit()
        yield
        for row in rows:
            ub.session.delete(row)
        ub.session.commit()

    @pytest.mark.parametrize("field, operator, value, expected", [
        ("my_rating", "greater_or_equal", 9, {1}),
        ("my_rating", "less", 9, set()),
        ("my_rating", "not_equal", 9, {2, 3}),
        ("my_rating", "is_empty", None, {2, 3}),
        ("my_rating", "is_not_empty", None, {1}),
        ("progress", "equal", 100, {1}),
        ("progress", "equal", 50, {2}),     # as the bar on the cover says it
        ("progress", "greater", 0, {1, 2}),
        ("progress", "less", 60, {2, 3}),
        ("progress", "equal", 0, {3}),
        ("finished", "equal", "2026-03-05", {1}),
        ("finished", "newer_than", "2026-03-05", set()),
        ("finished", "is_empty", None, {2, 3}),
        ("last_read", "equal", "2026-03-06", {1}),
        ("last_read", "newer_than", "2026-03-06", {2}),
        ("last_read", "older_than", "2026-04-01", {1}),
        ("last_read", "is_empty", None, {3}),
        ("last_read", "is_not_empty", None, {1, 2}),
        ("file_size", "greater", 1500 / 1024 / 1024, {2, 3}),
        ("file_size", "less_or_equal", 1000 / 1024 / 1024, {1}),
        ("my_rating", "greater", "x", set()),
        ("finished", "newer_than", "soon", set()),
    ])
    def test_rules(self, admin_client, field, operator, value, expected):
        rules = {"condition": "AND", "rules": [
            {"id": field, "operator": operator, "value": value},
            {"condition": "OR", "rules": [{"id": "title", "operator": "equal", "value": t} for t in self.titles()]}]}
        data = admin_client.post(f"{URL}/preview", json={"rules": rules}).get_json()
        assert {b["id"] for b in data["books"]} == expected

    @staticmethod
    def titles():
        return [b[1] for b in BOOKS if b[0] in (1, 2, 3)]

    def test_without_a_user_nothing_matches(self, api_app):
        from sqlalchemy.sql.elements import False_
        from cps import magic_shelf
        for field in magic_shelf.PERSONAL_FIELDS:
            assert isinstance(magic_shelf.build_filter_from_rule({"id": field, "operator": "equal", "value": "1"}), False_)

    def test_a_book_without_a_date_is_not_old(self, api_app, admin_client):
        from datetime import datetime
        session = db.CalibreDB(init=True).session
        dune = session.get(db.Books, 1)
        before = dune.pubdate
        dune.pubdate = datetime(101, 1, 1)
        session.commit()
        try:
            for operator, value, there in (("older_than", "2020-01-01", False), ("is_empty", None, True), ("is_not_empty", None, False)):
                rules = {"condition": "AND", "rules": [{"id": "pubdate", "operator": operator, "value": value}]}
                found = admin_client.post(f"{URL}/preview", json={"rules": rules}).get_json()["books"]
                assert (1 in {b["id"] for b in found}) is there, operator
        finally:
            dune.pubdate = before
            session.commit()
