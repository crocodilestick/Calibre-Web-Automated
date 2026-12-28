# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cps/book_filter.py: hidden books stay out of every query, and out of nobody's data.

"reader" has the denied tag "Private", so Secret Diary (5) by Anne Nonymous is hidden from them.
"""

import base64
import sys

import pytest

from conftest import PASSWORD, login, user_id
from test_restricted_books import HIDDEN, TOKEN, VISIBLE, files, kobo_token  # noqa: F401

pytestmark = pytest.mark.unit

SECRETS = (b"Secret Diary", b"Anne Nonymous")


@pytest.fixture
def as_user(api_app):
    """Run code as a user inside a request: with as_user("reader"): ..."""
    from contextlib import contextmanager
    from cps import calibre_db, ub
    from cps.cw_login import login_user

    @contextmanager
    def enter(name, path="/"):
        with api_app.test_request_context(path):
            login_user(ub.session.query(ub.User).filter(ub.User.name == name).one())
            yield
            calibre_db.session.rollback()
    return enter


@pytest.fixture
def editor(api_app):
    """reader, allowed to edit and delete."""
    from cps import constants, ub
    user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    saved = user.role
    user.role = saved | constants.ROLE_EDIT | constants.ROLE_DELETE_BOOKS | constants.ROLE_EDIT_SHELFS
    ub.session.commit()
    yield user
    ub.session.query(ub.User).filter(ub.User.name == "reader").one().role = saved
    ub.session.commit()


# ---------------------------------------------------------------------------
# The query level
# ---------------------------------------------------------------------------

def test_every_kind_of_read_is_filtered(as_user):
    from sqlalchemy import func, select
    from sqlalchemy.orm import aliased
    from cps import calibre_db, db
    uuid = calibre_db.get_book(HIDDEN).uuid
    calibre_db.session.rollback()
    with as_user("reader"):
        s = calibre_db.session
        assert calibre_db.get_book(HIDDEN) is None and calibre_db.get_book_by_uuid(uuid) is None
        assert calibre_db.get_book(VISIBLE).title == "Emma"
        assert [i for (i,) in s.query(db.Books.id).order_by(db.Books.id)] == [1, 2, 3, 4]
        assert s.query(db.Books).count() == 4 and s.query(func.max(db.Books.id)).scalar() == 4
        assert s.scalars(select(db.Books.id).where(db.Books.id == HIDDEN)).all() == []
        other = aliased(db.Books)
        assert s.query(other.id).filter(other.id == HIDDEN).all() == []
        assert s.query(db.Data.id).join(db.Books).filter(db.Data.book == HIDDEN).all() == []
        in_subquery = s.query(db.Books.id).filter(db.Books.id == HIDDEN).subquery()
        assert s.query(db.Data.id).filter(db.Data.book.in_(select(in_subquery))).all() == []
        tag = s.query(db.Tags).filter(db.Tags.name == "Private").one()
        assert list(tag.books) == []  # a lazy load


def test_who_is_not_filtered(as_user):
    from cps import calibre_db
    from cps.book_filter import whole_library
    with as_user("admin"):
        assert calibre_db.get_book(HIDDEN)
    with as_user("reader"):
        with whole_library():
            assert calibre_db.get_book(HIDDEN)
        assert calibre_db.get_book(HIDDEN) is None
    assert calibre_db.get_book(HIDDEN)  # no request: ingest and tasks


def test_internal_routes_see_the_whole_library(api_app, monkeypatch):
    from flask import Request
    from cps import calibre_db
    with api_app.test_request_context("/"):
        monkeypatch.setattr(Request, "blueprint", "cwa_internal")
        from cps.db import CalibreDB
        assert CalibreDB.book_restriction() is None
        assert calibre_db.get_book(HIDDEN)


def test_language_and_allowed_tags(as_user, api_app):
    from cps import calibre_db, db, ub
    ids = lambda: [i for (i,) in calibre_db.session.query(db.Books.id).order_by(db.Books.id)]
    with as_user("german"):
        assert ids() == [4]
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    try:
        reader.allowed_tags = "Classic, Private"
        ub.session.commit()
        with as_user("reader"):
            assert ids() == [3, 4]  # denied wins over allowed
    finally:
        reader.allowed_tags = ""
        ub.session.commit()


def test_user_can_change_during_a_request(api_app):
    from cps import calibre_db, ub
    from cps.cw_login import login_user
    named = lambda name: ub.session.query(ub.User).filter(ub.User.name == name).one()
    with api_app.test_request_context("/"):
        login_user(named("admin"))
        assert calibre_db.get_book(HIDDEN)
        calibre_db.session.expunge_all()
        login_user(named("reader"))
        assert calibre_db.get_book(HIDDEN) is None
        assert calibre_db.get_book(VISIBLE)
        login_user(named("german"))
        assert calibre_db.get_book(VISIBLE) is None


def test_a_filter_that_cannot_be_built_hides_everything(as_user, monkeypatch):
    from cps import calibre_db, db

    def broken(*_args, **_kwargs):
        raise RuntimeError("no such column")
    monkeypatch.setattr(db.CalibreDB, "_restrictions", broken)
    with as_user("reader"):
        assert calibre_db.session.query(db.Books).count() == 0


def test_guests_get_the_guest_accounts_restrictions(api_app):
    from cps import calibre_db, constants, ub
    guest = (ub.session.query(ub.User)
             .filter(ub.User.role.op("&")(constants.ROLE_ANONYMOUS) == constants.ROLE_ANONYMOUS).one())
    saved = guest.denied_tags
    guest.denied_tags = "Private"
    ub.session.commit()
    try:
        with api_app.test_request_context("/"):
            assert calibre_db.get_book(HIDDEN) is None and calibre_db.get_book(VISIBLE)
    finally:
        guest.denied_tags = saved
        ub.session.commit()


# ---------------------------------------------------------------------------
# Every route
# ---------------------------------------------------------------------------

@pytest.fixture
def forget_kobo(api_app):
    """Take back what a Kobo request stores for reader: row by row, so the cascades run."""
    yield
    from cps import ub
    ub.session.rollback()
    for model in (ub.KoboReadingState, ub.ReadBook, ub.ArchivedBook, ub.KoboSyncedBooks):
        for row in ub.session.query(model).filter(model.user_id == user_id(ub, "reader")).all():
            ub.session.delete(row)
    ub.session.commit()


@pytest.fixture
def offline(monkeypatch):
    """Kobo and metadata routes would call out."""
    import requests

    def refuse(*_args, **_kwargs):
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(requests.Session, "request", refuse)


def _walk(client, api_app, wanted=lambda rule: True):
    """GET every wanted route with the hidden book's id or uuid filled in; {url: body}."""
    from cps import calibre_db
    uuid = calibre_db.get_book(HIDDEN).uuid
    calibre_db.session.rollback()
    known = {"book_id": HIDDEN, "book_uuid": uuid, "entitlement_id": uuid, "uuid": uuid, "book_format": "epub",
             "auth_token": TOKEN, "page": 1, "data": "root", "sort_param": "stored", "kind": "authors"}
    bodies = {}
    for rule in api_app.url_map.iter_rules():
        if "GET" not in rule.methods or rule.endpoint == "static" or "logout" in rule.rule \
                or not wanted(rule):
            continue
        values = {}
        for name in rule._converters:
            number = type(rule._converters[name]).__name__ == "IntegerConverter"
            values[name] = known.get(name, HIDDEN if number else str(HIDDEN))
        with api_app.test_request_context():
            built = rule.build(values)
        if built is None:
            continue
        # A Kobo request signs its client in as the token's user and out again.
        asking = api_app.test_client() if "auth_token" in rule.arguments else client
        try:
            resp = asking.get(built[1])
            bodies[f"{built[1]} [{rule.endpoint}]"] = resp.get_data()
        except Exception as ex:  # some pages need pieces the test app leaves out; no body, no leak
            bodies[f"{built[1]} [{rule.endpoint}]"] = b""
            print("skipped", rule.rule, type(ex).__name__)
    assert client.get("/api/v1/auth/me").status_code == 200  # signed in to the end
    return bodies


def _telling(bodies):
    return sorted(url for url, body in bodies.items() if any(secret in body for secret in SECRETS))


def test_no_route_names_a_hidden_book(reader_client, api_app, files, kobo_token, shelves, offline, forget_kobo):
    bodies = _walk(reader_client, api_app)
    assert len(bodies) > 150
    assert _telling(bodies) == []


def test_the_walk_would_notice(client, api_app, files, shelves, offline):
    """The same walk as admin does find the book, on the routes that name one."""
    login(client, "admin")
    found = _telling(_walk(client, api_app, lambda rule: "book_id" in rule.arguments
                           and rule.endpoint.split(".")[0] in ("api_v1", "web", "opds", "edit-book")))
    print("\n".join(found))
    assert len(found) >= 2


@pytest.mark.parametrize("kind, hidden, visible", [("authors", "Anne", "Jane"), ("tags", "Priv", "Class")])
def test_name_suggestions(reader_client, kind, hidden, visible):
    url = "/api/v1/search/suggest?kind={}&q={}"
    assert hidden not in reader_client.get(url.format(kind, hidden)).get_data(as_text=True)
    assert visible in reader_client.get(url.format(kind, visible)).get_data(as_text=True)


def test_kosync_does_not_name_a_hidden_book(api_app, monkeypatch):
    from cps.progress_syncing import document_links
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]  # the package exports the blueprint
    monkeypatch.setattr(document_links, "linked_book", lambda document: (int(document), "EPUB"))

    def title(book_id, name, password):
        basic = base64.b64encode(f"{name}:{password}".encode()).decode()
        with api_app.test_request_context(headers={"Authorization": f"Basic {basic}"}):
            assert kosync.authenticate_user().name == name
            return kosync.get_book_by_checksum(str(book_id))[2]
    assert title(VISIBLE, "reader", PASSWORD) == "Emma"
    assert title(HIDDEN, "reader", PASSWORD) is None
    assert title(HIDDEN, "admin", "admin123") == "Secret Diary"


# ---------------------------------------------------------------------------
# Data that belongs to books the user can't see
# ---------------------------------------------------------------------------

def test_a_tag_hidden_books_still_use_is_kept(as_user, editor):
    from cps import calibre_db, db
    from cps.editbooks import modify_database_object
    s = calibre_db.session
    shared = db.Tags(name="Shared")
    s.add(shared)
    books = [s.get(db.Books, book_id) for book_id in (HIDDEN, VISIBLE)]
    for book in books:
        book.tags.append(shared)
    s.commit()
    try:
        with as_user("reader"):
            book = calibre_db.get_book(VISIBLE)
            modify_database_object(["Classic"], book.tags, db.Tags, calibre_db.session, "tags")
            calibre_db.session.commit()
        s = calibre_db.session
        s.expire_all()
        assert "Shared" in [t.name for t in s.get(db.Books, HIDDEN).tags]
        assert "Shared" not in [t.name for t in s.get(db.Books, VISIBLE).tags]
    finally:
        s = calibre_db.session
        s.rollback()
        for tag in s.query(db.Tags).filter(db.Tags.name == "Shared").all():
            tag.books = []
            s.flush()
            s.delete(tag)
        s.commit()


def test_deleting_a_tag_leaves_no_links_of_hidden_books(as_user):
    """The flush reads the tag's books itself, to remove their links."""
    from sqlalchemy import select
    from cps import calibre_db, db
    s = calibre_db.session
    tag = db.Tags(name="Doomed")
    s.add(tag)
    book = s.get(db.Books, HIDDEN)
    book.tags.append(tag)
    s.commit()
    tag_id = tag.id
    with as_user("reader"):
        doomed = calibre_db.session.query(db.Tags).filter(db.Tags.id == tag_id).one()
        calibre_db.session.delete(doomed)
        calibre_db.session.commit()
    link = db.books_tags_link.c
    assert calibre_db.session.execute(select(link.book).where(link.tag == tag_id)).all() == []


def test_an_editor_can_hide_a_book_from_themselves(as_user):
    from cps import calibre_db, db
    try:
        with as_user("reader"):
            book = calibre_db.get_book(VISIBLE)
            book.tags.append(calibre_db.session.query(db.Tags).filter(db.Tags.name == "Private").one())
            calibre_db.session.commit()
            assert book.title == "Emma"  # a refresh of the expired row, not a new lookup
            assert calibre_db.get_book(VISIBLE) is None
    finally:
        book = calibre_db.get_book(VISIBLE)
        book.tags = [t for t in book.tags if t.name != "Private"]
        calibre_db.session.commit()


def test_shelves_keep_their_hidden_books(reader_client, api_app, shelves):
    """Showing a shelf removes entries whose book is gone; a hidden book is not gone."""
    from cps import ub
    entries = lambda: sorted(b for (b,) in ub.session.query(ub.BookShelf.book_id)
                             .filter(ub.BookShelf.shelf == shelves["public"]))
    assert reader_client.get(f"/api/v1/shelves/{shelves['public']}").status_code == 200
    basic = {"Authorization": "Basic " + base64.b64encode(f"reader:{PASSWORD}".encode()).decode()}
    api_app.test_client().get(f"/opds/shelf/{shelves['public']}", headers=basic)
    ub.session.rollback()
    assert entries() == [1, HIDDEN]


def test_shelf_order_keeps_hidden_books(reader_client, editor, shelves):
    from cps import ub
    url = f"/api/v1/shelves/{shelves['public']}"
    assert reader_client.put(url + "/order", json={"book_ids": [1]}).status_code == 200
    assert "Secret Diary" not in reader_client.get(url).get_data(as_text=True)
    ub.session.rollback()
    orders = dict(ub.session.query(ub.BookShelf.book_id, ub.BookShelf.order)
                  .filter(ub.BookShelf.shelf == shelves["public"]).all())
    assert set(orders) == {1, HIDDEN} and orders[1] < orders[HIDDEN]


def test_duplicate_index_reads_the_whole_library(as_user):
    from cps import duplicate_index, ub
    reader = user_id(ub, "reader")
    with as_user("reader"):
        assert duplicate_index._current_max_book_id() == HIDDEN
        assert HIDDEN in duplicate_index._current_library_book_ids()
        assert [b.id for b in duplicate_index._load_books_by_ids([HIDDEN])] == [HIDDEN]
        assert duplicate_index._load_books_by_ids([HIDDEN], user_id=reader) == []


def test_kobo_can_still_report_and_delete_a_book_hidden_later(client, api_app, kobo_token, forget_kobo):
    from cps import calibre_db, ub
    uuid = calibre_db.get_book(HIDDEN).uuid
    calibre_db.session.rollback()
    ub.session.add(ub.KoboSyncedBooks(user_id=user_id(ub, "reader"), book_id=HIDDEN))
    ub.session.commit()
    assert client.get(f"/kobo/{TOKEN}/v1/library/{uuid}/state").get_json()[0]["EntitlementId"] == uuid
    assert client.delete(f"/kobo/{TOKEN}/v1/library/{uuid}").status_code == 204
    ub.session.rollback()
    assert ub.session.query(ub.KoboSyncedBooks).filter_by(book_id=HIDDEN).count() == 0
