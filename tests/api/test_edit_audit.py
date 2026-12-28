# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Bugs found when book editing and Fetch metadata were audited before 5.0: files left behind
by an author's new spelling, names with % or _, tags the editor can't see, and more."""

import os
from datetime import datetime, timezone

import pytest

from conftest import _add_user, login


@pytest.fixture
def make_book(api_app):
    """Makes books with an EPUB on disk: make_book(title, author, author_sort=..., tags=[...])."""
    from sqlalchemy import func
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    s = calibre_db.session
    made = []

    def make(title, authors, author_sort, tags=()):
        now = datetime.now(timezone.utc)
        book = db.Books(title, title, author_sort, now, datetime(2000, 1, 1), 1.0, now, "x/x", None, [], [])
        s.add(book)
        s.flush()
        book.path = "{}/{} ({})".format(authors[0], title, book.id)
        for name in authors:
            last, _, first = name.rpartition(" ")
            book.authors.append(s.query(db.Authors).filter(func.lower(db.Authors.name) == name.lower()).first()
                                or db.Authors(name, "{}, {}".format(first, last)))
        for name in tags:
            book.tags.append(s.query(db.Tags).filter(db.Tags.name == name).first() or db.Tags(name))
        book.languages.append(s.query(db.Languages).filter(db.Languages.lang_code == "eng").one())
        s.add(db.Data(book.id, "EPUB", 10, title))
        s.commit()
        folder = os.path.join(config.get_book_path(), book.path)
        os.makedirs(folder)
        with open(os.path.join(folder, title + ".epub"), "wb") as f:
            f.write(b"x" * 10)
        made.append(book.id)
        return book.id

    yield make
    cleanup = api_app.test_client()
    login(cleanup, "admin")
    for book_id in made:
        assert cleanup.delete("/api/v1/books/{}".format(book_id)).status_code == 204


def _get(book_id):
    from cps import calibre_db, db
    calibre_db.session.expire_all()
    return calibre_db.session.query(db.Books).filter(db.Books.id == book_id).one()


def _tags(book_id):
    return sorted(t.name for t in _get(book_id).tags)


def _file(book_id):
    from cps import config
    book = _get(book_id)
    return os.path.join(config.get_book_path(), book.path, book.data[0].name + ".epub")


def _patch(client, book_id, **fields):
    resp = client.patch("/api/v1/books/{}".format(book_id), json=fields)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


@pytest.mark.unit
class TestAuthors:
    def test_new_spelling_keeps_every_book_with_its_files(self, admin_client, make_book):
        """The other books' sort names differ, as after an edit by hand or in a 4.x library."""
        edited = make_book("Audit One", ["audrey case"], "case, audrey")
        by_hand = make_book("Audit Two", ["audrey case"], "Case-Smith, A.")
        second = make_book("Audit Three", ["Olga Other", "audrey case"], "Other, Olga & case, audrey")
        _patch(admin_client, edited, authors=["Audrey Case"])
        for book_id in (edited, by_hand, second):
            assert os.path.isfile(_file(book_id)), _get(book_id).path
        assert [_get(b).path.split("/")[0] for b in (edited, by_hand, second)] \
            == ["Audrey Case", "Audrey Case", "Olga Other"]
        assert _get(second).author_sort == "Other, Olga & Case, Audrey"

    def test_a_new_spelling_counts_as_a_change(self, admin_client, make_book):
        book_id = make_book("Audit Spelling", ["bela spell"], "spell, bela")
        before = _get(book_id).last_modified
        _patch(admin_client, book_id, authors=["Bela Spell"])
        assert _get(book_id).last_modified > before

    def test_order_on_the_page_and_in_the_folder(self, admin_client, make_book):
        book_id = make_book("Audit Order", ["Zed First", "Abe Second"], "First, Zed & Second, Abe")
        _patch(admin_client, book_id, authors=["Abe Second", "Zed First"])
        url = "/api/v1/books/{}".format(book_id)
        assert [a["name"] for a in admin_client.get(url).get_json()["authors"]] == ["Abe Second", "Zed First"]
        _patch(admin_client, book_id, title="Audit Order 2")
        assert _get(book_id).path.startswith("Abe Second/")
        assert os.path.isfile(_file(book_id))


@pytest.mark.unit
class TestFields:
    @pytest.mark.parametrize("have, typed", [("90 Best", "9%"), ("Xy-Fi", "Xy_Fi"), ("Only Stories", "%")])
    def test_percent_and_underscore_match_only_themselves(self, admin_client, make_book, have, typed):
        other = make_book("Audit Other", ["Pat Wild"], "Wild, Pat", [have])
        book_id = make_book("Audit Wild", ["Pat Wild"], "Wild, Pat")
        _patch(admin_client, book_id, tags=[typed])
        assert (_tags(book_id), _tags(other)) == ([typed], [have])

    def test_tags_the_editor_cannot_see_stay(self, api_app, client, make_book):
        from cps import constants, ub
        if not ub.session.query(ub.User).filter(ub.User.name == "allowedit").first():
            user = _add_user(ub, "allowedit", role=constants.ROLE_VIEWER | constants.ROLE_EDIT)
            user.allowed_tags = "Audit Shown"
            ub.session.commit()
        book_id = make_book("Audit Tags", ["Pat Wild"], "Wild, Pat", ["Audit Shown", "Audit Secret"])
        login(client, "allowedit")
        assert [t["name"] for t in client.get("/api/v1/books/{}".format(book_id)).get_json()["tags"]] == ["Audit Shown"]
        _patch(client, book_id, tags=["Audit Shown", "Audit New"])
        assert _tags(book_id) == ["Audit New", "Audit Secret", "Audit Shown"]

    def test_a_tag_with_a_comma_already_there_stays(self, admin_client, make_book):
        book_id = make_book("Audit Comma", ["Pat Wild"], "Wild, Pat", ["Fiction, Old"])
        _patch(admin_client, book_id, tags=["Fiction, Old", "Audit More"])
        assert _tags(book_id) == ["Audit More", "Fiction, Old"]
        resp = admin_client.patch("/api/v1/books/{}".format(book_id), json={"tags": ["New, One"]})
        assert resp.status_code == 400

    def test_leaving_a_series_and_a_new_isbn(self, admin_client, make_book):
        book_id = make_book("Audit Series", ["Pat Wild"], "Wild, Pat")
        _patch(admin_client, book_id, series="Audit Saga", series_index=4, identifiers={"isbn": "111"})
        _patch(admin_client, book_id, series=None, series_index=None)
        assert _get(book_id).series == [] and float(_get(book_id).series_index) == 1.0
        before = _get(book_id).last_modified
        _patch(admin_client, book_id, identifiers={"isbn": "222"})
        assert _get(book_id).last_modified > before

    def test_the_table_shows_text_not_codes(self, api_app):
        from cps.api.table import _excerpt
        assert _excerpt("<p>Everyone&#x27;s aunt &amp; more</p>") == "Everyone's aunt & more"


@pytest.mark.unit
def test_merging_a_language_into_one_the_book_has_too(admin_client, make_book):
    from cps import calibre_db, db
    book_id = make_book("Audit Languages", ["Pat Wild"], "Wild, Pat")
    _patch(admin_client, book_id, languages=["eng", "ita"])
    ita = calibre_db.session.query(db.Languages).filter(db.Languages.lang_code == "ita").one().id
    resp = admin_client.post("/api/v1/metadata-manager/languages/merge", json={"source_ids": [ita], "targets": ["en"]})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert [lang.lang_code for lang in _get(book_id).languages] == ["eng"]


@pytest.mark.unit
def test_a_cover_behind_a_proxy_is_an_answer_not_a_crash(api_app, monkeypatch, tmp_path):
    from cps import helper

    def refuse(*args, **kwargs):
        raise helper.ProxyDisabledException("Proxies cannot be used with Advocate")
    monkeypatch.setattr(helper.cw_advocate, "get", refuse)
    monkeypatch.setattr(helper.cli_param, "allow_localhost", False)
    with api_app.test_request_context():
        assert helper.save_cover_from_url("https://example.test/c.jpg", str(tmp_path))[0] is False


@pytest.mark.unit
def test_custom_columns_for_the_edit_page(api_app, admin_client, make_book):
    book_id = make_book("Audit Columns", ["Pat Wild"], "Wild, Pat")
    url = "/api/v1/books/{}".format(book_id)
    columns = {c["label"]: c for c in admin_client.get(url).get_json()["editable_columns"]}
    assert columns["Pagecount"]["value"] is None and "enum_values" in columns["Mood"]
    body = _patch(admin_client, book_id, custom_columns={str(columns["Pagecount"]["id"]): 412,
                                                         str(columns["Genre"]["id"]): "Noir"})
    values = {c["label"]: c["value"] for c in body["editable_columns"]}
    assert (values["Pagecount"], values["Genre"]) == (412, "Noir")
    reader = api_app.test_client()
    login(reader, "reader")
    body = reader.get(url).get_json()
    assert body["title"] == "Audit Columns" and "editable_columns" not in body


def _change_logs():
    """{book id: its newest change log}, which the worker writes into the book's files."""
    import json
    from cps import paths
    folder, found = paths.metadata_change_logs_dir(), {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            found[int(name.split("-")[1].split(".")[0])] = json.load(f)
    return found


@pytest.fixture
def change_logs(tmp_path, monkeypatch):
    from cps import paths
    monkeypatch.setattr(paths, "metadata_change_logs_dir", lambda: str(tmp_path))
    return _change_logs


@pytest.mark.unit
class TestNewSpellingReachesTheOtherBooks:
    """A name is stored once for all its books, so one edit changes it in every book."""

    def test_an_author(self, admin_client, make_book, change_logs):
        from cps import calibre_db, db, ub
        edited = make_book("Audit File One", ["mona many"], "many, mona")
        other = make_book("Audit File Two", ["Olga Other", "mona many"], "Other, Olga & many, mona")
        unrelated = make_book("Audit File Three", ["Olga Other"], "Other, Olga")
        before = {b: _get(b).last_modified for b in (other, unrelated)}
        ub.session.add_all([ub.KoboSyncedBooks(user_id=1, book_id=b) for b in (other, unrelated)])
        ub.session.commit()
        _patch(admin_client, edited, authors=["Mona Many"])
        logs = change_logs()
        assert sorted(logs) == [edited, other]
        assert (logs[other]["title"], logs[other]["authors"]) == ("Audit File Two", "Olga Other & Mona Many")
        assert _get(other).last_modified > before[other] and _get(unrelated).last_modified == before[unrelated]
        dirty = {row.book for row in calibre_db.session.query(db.Metadata_Dirtied)}
        assert other in dirty
        synced = ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.book_id.in_([other, unrelated]))
        # Sent again, and still marked as on the Kobo: it gets the new name and keeps its download.
        assert {row.book_id: row.resend for row in synced} == {other: True, unrelated: False}
        synced.delete(synchronize_session=False)
        ub.session.commit()

    @pytest.mark.parametrize("field, old, new", [
        ("tags", ["audit spelling"], ["Audit Spelling"]),
        ("series", "audit saga", "Audit Saga"),
        ("publisher", "audit press", "Audit Press")])
    def test_a_tag_series_and_publisher(self, admin_client, make_book, change_logs, tmp_path, field, old, new):
        edited = make_book("Audit File Four", ["Pia Press"], "Press, Pia")
        other = make_book("Audit File Five", ["Pia Press"], "Press, Pia")
        for book_id in (edited, other):
            _patch(admin_client, book_id, **{field: old})
        for name in os.listdir(str(tmp_path)):
            os.remove(os.path.join(str(tmp_path), name))
        _patch(admin_client, edited, **{field: new})
        assert sorted(change_logs()) == [edited, other]

    def test_a_save_that_fails_leaves_nothing_for_the_next_one(self, admin_client, make_book, change_logs,
                                                               monkeypatch):
        from cps import helper
        edited = make_book("Audit File Six", ["Rob Roll"], "Roll, Rob", ["audit rolled"])
        make_book("Audit File Seven", ["Rob Roll"], "Roll, Rob", ["audit rolled"])
        with monkeypatch.context() as m:
            m.setattr(helper, "update_dir_structure", lambda *a, **k: "no")
            resp = admin_client.patch("/api/v1/books/{}".format(edited),
                                      json={"title": "Audit File 6", "tags": ["Audit Rolled"]})
            assert resp.status_code == 500
        _patch(admin_client, edited, rating=8)
        assert sorted(change_logs()) == [edited]
