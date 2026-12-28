# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Ways a book could reach somebody who may not have it, beside opening its page: the names on
browse pages, the Duplicates page, requests and automatic emails. The household is in
test_libraries.py: Secret Diary (5), by Anne Nonymous with the tag "Private", is not the kid's."""

import pytest

from conftest import user_id
from test_api_cwa import _rebuild_duplicate_index, dupe_pair  # noqa: F401
from test_libraries import _add, _get, admin, as_client, home, kid, sam  # noqa: F401
from test_restricted_books import HIDDEN, VISIBLE
from test_upcoming import TITLE, add, library, provider, source  # noqa: F401

pytestmark = pytest.mark.unit


@pytest.fixture
def only_admins(home):  # noqa: F811
    """Secret Diary and Dune are in admin's library alone, which is private."""
    from cps import ub
    for library in ub.session.query(ub.Library).filter(ub.Library.owner_id.isnot(None)):  # noqa: F811
        if library.id != home["admin"]:
            library.starts_until = 0
    ub.session.get(ub.Library, home["admin"]).is_private = True
    ub.session.commit()


def _id(table, name):
    from cps import calibre_db
    return calibre_db.session.query(table.id).filter(table.name == name).scalar()


def _pages():
    from cps import db
    return [f"/api/v1/browse/tags/{_id(db.Tags, 'Private')}/books",
            f"/api/v1/browse/series/{_id(db.Series, 'Dune')}/books",
            f"/api/v1/browse/publishers/{_id(db.Publishers, 'Chilton')}/books",
            f"/api/v1/browse/authors/{_id(db.Authors, 'Anne Nonymous')}/books",
            f"/api/v1/browse/authors/{_id(db.Authors, 'Anne Nonymous')}/info"]


def test_a_child_gets_no_name_that_only_hidden_books_have(kid, sam):  # noqa: F811
    for url in _pages():
        assert (sam.get(url).status_code, kid.get(url).status_code) == (200, 404), url


def test_nor_does_an_adult_from_a_private_library(sam, admin, only_admins):  # noqa: F811
    for url in _pages():
        assert (admin.get(url).status_code, sam.get(url).status_code) == (200, 404), url


def test_the_metadata_manager_does_not_know_a_value_of_private_books(sam, admin, only_admins):  # noqa: F811
    from cps import db
    for field, value in (("series", _id(db.Series, "Dune")), ("publishers", _id(db.Publishers, "Chilton"))):
        url = f"/api/v1/metadata-manager/{field}/"
        for path, body in (("preview", {"source_ids": [value]}), ("merge", {"source_ids": [value], "targets": ["X"]}),
                           ("delete", {"ids": [value]})):
            answer = sam.post(url + path, json=body)
            assert answer.status_code == 404, (field, path)
            assert "Dune" not in answer.get_data(as_text=True) and "Chilton" not in answer.get_data(as_text=True)
        assert admin.post(url + "preview", json={"source_ids": [value]}).status_code == 200


def test_only_admins_see_which_names_the_rules_left_out(sam, admin):  # noqa: F811
    from contextlib import closing
    import value_rules
    url = "/api/v1/metadata-manager/tags/rules"
    with closing(value_rules.connect()) as con, con:
        con.execute("INSERT INTO cwa_value_left_out (field, name_key, name, times, last_at) "
                    "VALUES ('tags', 'affair', 'Affair', 1, 1)")
    try:
        assert sam.get(url).get_json()["left_out"] == []
        assert sam.post(url + "/left-out", json={}).status_code == 403
        assert [t["name"] for t in admin.get(url).get_json()["left_out"]] == ["Affair"]
    finally:
        with closing(value_rules.connect()) as con, con:
            con.execute("DELETE FROM cwa_value_left_out")


def test_a_child_cannot_filter_by_an_adults_public_shelf(kid, sam, home):  # noqa: F811
    import json
    from urllib.parse import quote
    from cps import ub
    shelf = ub.Shelf(name="For grown-ups", is_public=1, user_id=1)
    shelf.books.append(ub.BookShelf(book_id=VISIBLE, order=1))
    ub.session.add(shelf)
    ub.session.commit()
    try:
        rule = {"condition": "AND", "rules": [{"field": "shelf", "id": "shelf", "operator": "equal",
                                               "value": str(shelf.id)}]}
        path = "/books?filter=" + quote(json.dumps(rule))
        assert [b["id"] for b in _get(sam, path)["items"]] == [VISIBLE]
        assert _get(kid, path)["items"] == []
    finally:
        ub.session.delete(shelf)
        ub.session.commit()


def test_a_tag_without_books_in_your_library_keeps_its_page(sam, home):  # noqa: F811
    """Not in sam's library, but sam may see it: an empty page, as before."""
    assert sam.post(f"/api/v1/libraries/{home['sam']}/remove", json={"book_ids": [HIDDEN]}).status_code == 200
    page = sam.get(_pages()[0])
    assert page.status_code == 200 and page.get_json()["total"] == 0 and page.get_json()["name"] == "Private"


def test_the_duplicates_page_leaves_private_books_out(admin, sam, home, dupe_pair):  # noqa: F811
    from cps import calibre_db, db, ub
    from cwa_db import CWA_DB
    assert _get(sam, "/duplicates")["total"] == 1
    book = calibre_db.session.query(db.Books).filter(db.Books.id == dupe_pair).one()
    ub.session.add(ub.LibraryBook(library_id=home["admin"], book_id=book.id, book_uuid=book.uuid, state="added",
                                  via="web", at="2026-12-24T00:00:00Z"))
    ub.session.get(ub.Library, home["admin"]).is_private = True
    ub.session.commit()
    assert sam.get(f"/api/v1/books/{dupe_pair}").status_code == 404
    assert _get(sam, "/duplicates")["total"] == 0 and _get(admin, "/duplicates")["total"] == 1

    con = CWA_DB()
    con.cur.execute("INSERT INTO cwa_duplicate_resolutions (timestamp, group_hash, group_title, group_author, "
                    "kept_book_id, deleted_book_ids, strategy, trigger_type) VALUES "
                    "('2099-12-24 10:00:00', ?, 'Emma', 'Jane Austen', ?, '[999]', 'newest', 'manual')", ("a" * 32, dupe_pair))
    con.con.commit()
    try:
        assert not any(r["title"] == "Emma" for r in _get(sam, "/duplicates")["removed"])
        assert _get(admin, "/duplicates")["removed"][0]["title"] == "Emma"
    finally:
        con.cur.execute("DELETE FROM cwa_duplicate_resolutions WHERE group_hash = ?", ("a" * 32,))
        con.con.commit()


def test_an_adults_upcoming_book_does_not_answer_a_childs_request(kid, admin, home, source, provider, api_app,  # noqa: F811
                                                                  library):  # noqa: F811
    """Both wait for the same book. The adult's arrives; nobody has said yes to the child yet."""
    import cwa_external_downloads as d
    from cps.api import download_sources as api, upcoming
    asked = add(kid, out=True)["entry"]
    assert asked["state"] == "waiting_approval"
    mine = add(admin, out=True)["entry"]
    book_id = library()
    with api_app.app_context():
        api.match_asked()
        upcoming.settle_others(d.get(mine["id"]))
    assert d.get(mine["id"])["state"] == "in_library"
    assert d.get(asked["id"])["state"] == "waiting_approval"
    assert kid.get(f"/api/v1/books/{book_id}").status_code == 404

    assert admin.post(f"/api/v1/downloads/{asked['id']}/approve").status_code == 200
    with api_app.app_context():
        api.match_asked()
    assert d.get(asked["id"])["state"] == "in_library"
    assert _get(kid, f"/books/{book_id}")["title"] == TITLE


def test_a_request_does_not_email_a_child_a_book_it_cannot_see(kid, home, source, api_app, monkeypatch):  # noqa: F811
    """The file turned out to be a book that was here before, and isn't the child's."""
    import cwa_external_downloads as d
    from cps import helper, ub
    from cps.api import download_sources as api
    sent = []
    monkeypatch.setattr(helper, "send_mail", lambda book_id, *_a, **_k: sent.append(book_id))
    monkeypatch.setattr(helper, "check_send_to_ereader", lambda _book: [{"format": "Epub", "convert": 0}])
    who = ub.session.query(ub.User).filter_by(name="kid").one()
    who.kindle_mail = "x@example.com"
    ub.session.commit()
    for book_id, expected in ((HIDDEN, []), (3, [3])):
        row = d.add(user_id=who.id, user_name="kid", source="src1", source_id="1", title="Any", authors="Any",
                    send_to_ereader=True, state=d.IMPORTING, after_book_id=100)
        d.update(row["id"], state=d.IN_LIBRARY, book_id=book_id)
        with api_app.app_context():
            assert api.deliver(d.get(row["id"]))
        assert sent == expected
    ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf.in_(
        [i for (i,) in ub.session.query(ub.Shelf.id).filter_by(user_id=who.id)])).delete()
    ub.session.query(ub.Shelf).filter_by(user_id=who.id).delete()
    ub.session.commit()


def test_a_book_held_for_review_is_not_emailed(sam, home, api_app, monkeypatch):  # noqa: F811
    import os

    import book_review
    from cps import calibre_db, helper, ub
    from cps.tasks.auto_send import TaskAutoSend
    sent = []
    monkeypatch.setenv("CWA_APP_DB_PATH", os.environ.get("CWA_APP_DB_PATH", ub.app_DB_path))
    monkeypatch.setattr(helper, "send_mail", lambda book_id, **_kw: sent.append(book_id))
    monkeypatch.setattr(helper, "check_send_to_ereader", lambda _book: [{"format": "Epub", "convert": 0}])
    user = ub.session.get(ub.User, user_id(ub, "sam"))
    user.auto_send_enabled, user.kindle_mail = True, "x@example.com"
    ub.session.commit()

    def send():
        with api_app.app_context():
            TaskAutoSend("Auto-sending", 3, user.id).run(None)
        return sent
    monkeypatch.setattr(book_review.paths, "app_db_path", lambda: ub.app_DB_path)
    try:
        assert book_review.hold_one(3, calibre_db.get_book(3).uuid)
        assert send() == []
    finally:
        ub.session.query(ub.BookReview).filter(ub.BookReview.book_id == 3).delete()
        ub.session.commit()
    assert send() == [3]
