# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Edge cases of Kobo sync, KOReader sync and OPDS found in the audit before 5.0: replies of
more than one page, dates that say nothing, input a device or an older server left behind."""

import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree

import pytest
from sqlalchemy import text

from test_kobo_virtual_device import READER, VirtualKobo, _later, _uuid, kobo  # noqa: F401

pytestmark = pytest.mark.unit

AUTH = {"Authorization": "Basic " + base64.b64encode(f"{READER}:secret123".encode()).decode()}
ATOM = "{http://www.w3.org/2005/Atom}"
ON_KOBO = (1, 2, 3, 5)  # 4 is PDF only


def _reader():
    from cps import ub
    return ub.session.query(ub.User).filter(ub.User.name == READER).one()


def _set_reader(**values):
    from cps import ub
    reader = _reader()
    for name, value in values.items():
        setattr(reader, name, value)
    ub.session.commit()


def _library(statement, **values):
    from cps import calibre_db
    calibre_db.session.execute(text(statement), values)
    calibre_db.session.commit()


@pytest.fixture
def page_of(monkeypatch):
    """page_of(n): a sync reply holds n items."""
    from cps import kobo as kobo_module
    return lambda size: monkeypatch.setattr(kobo_module, "SYNC_ITEM_LIMIT", size)


def _replies(device, limit=20):
    """The device's sync, one reply at a time."""
    for _ in range(limit):
        headers = {"x-kobo-synctoken": device.sync_token} if device.sync_token else {}
        resp = device.client.get(device.url("/v1/library/sync"), headers=headers)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        device.sync_token = resp.headers["x-kobo-synctoken"]
        yield resp.get_json()
        if resp.headers.get("x-kobo-sync") != "continue":
            return
    pytest.fail("the sync never ends")


# ---------------------------------------------------------------------------
# Kobo: which books
# ---------------------------------------------------------------------------

def test_books_with_two_kobo_formats_fill_a_page_once(kobo, page_of):  # noqa: F811
    device, *_ = kobo
    page_of(2)
    _set_reader(kobo_only_shelves_sync=0)
    for book_id in ON_KOBO:
        _library("INSERT INTO data (book, format, uncompressed_size, name) VALUES (:b, 'KEPUB', 5, 'x')", b=book_id)
    try:
        device.sync()
        assert len(device.books) == 4
    finally:
        _library("DELETE FROM data WHERE format = 'KEPUB'")


def test_a_shelf_ticked_long_after_its_books_were_shelved(kobo):  # noqa: F811
    from cps import ub
    device, web, *_ = kobo
    shelf = ub.Shelf(name="Old one", is_public=0, kobo_sync=False, user_id=_reader().id)
    ub.session.add(shelf)
    ub.session.commit()
    shelf.books.append(ub.BookShelf(book_id=2, order=1, date_added=datetime(2020, 1, 1)))
    ub.session.commit()
    device.sync()
    assert _uuid(2) not in device.books
    assert web.patch(f"/api/v1/shelves/{shelf.id}", json={"kobo_sync": True}).status_code == 200
    _later()
    device.sync()
    assert _uuid(2) in device.books


def test_books_edited_together_cross_a_page(kobo, page_of):  # noqa: F811
    from cps import calibre_db, ub
    device, _web, shelf_id, _shelf_uuid = kobo
    shelf = ub.session.get(ub.Shelf, shelf_id)
    for book_id in (2, 5):
        shelf.books.append(ub.BookShelf(book_id=book_id, order=book_id))
    ub.session.commit()
    for link in shelf.books:
        link.date_added = datetime(2025, 1, 1)
    ub.session.commit()
    before = calibre_db.session.execute(text("SELECT id, last_modified FROM books")).fetchall()
    page_of(2)
    _library("UPDATE books SET last_modified = '2026-03-01 10:00:00+00:00'")
    try:
        device.sync()
        assert len(device.books) == 4
    finally:
        for book_id, stamp in before:
            _library("UPDATE books SET last_modified = :v WHERE id = :i", v=stamp, i=book_id)


def test_only_selected_shelves_empties_the_device_and_hides_nothing(kobo, page_of):  # noqa: F811
    device, web, *_ = kobo
    _set_reader(kobo_only_shelves_sync=0)
    device.sync()
    assert len(device.books) == 4
    shown = [b["id"] for b in web.get("/api/v1/books").get_json()["items"]]
    assert web.patch("/api/v1/auth/me", json={"kobo_only_shelves_sync": True}).status_code == 200
    page_of(1)
    removed = [sum(i.get("ChangedEntitlement", {}).get("BookEntitlement", {}).get("IsRemoved", False) for i in reply)
               for reply in _replies(device)]
    assert max(removed) == 1 and sum(removed) == 2  # a page at a time
    assert [b["id"] for b in web.get("/api/v1/books").get_json()["items"]] == shown
    page_of(100)
    _set_reader(kobo_only_shelves_sync=0)
    device.books = {_uuid(1): True, _uuid(3): True}
    device.sync()
    assert len(device.books) == 4


@pytest.mark.parametrize("change", ["edited", "converted"])
def test_a_changed_book_still_leaves_the_device(kobo, change):  # noqa: F811
    """Seen on a real Kobo: a book converted by its own download stayed on the device after the
    switch to selected shelves."""
    from cps import kobo_sync_status, ub
    device, web, shelf_id, _shelf_uuid = kobo
    device.sync()
    if change == "edited":
        _library("UPDATE books SET last_modified = :t WHERE id = 1", t=datetime.now(timezone.utc).isoformat(" "))
    kobo_sync_status.resend_books([1])
    kinds = [key for item in device.sync() for key in item if "BookMetadata" in item[key]]
    assert kinds == ["ChangedProductMetadata"]  # not as a new book: the device would ask for nothing
    kobo_sync_status.resend_books([1])
    assert web.delete(f"/api/v1/shelves/{shelf_id}/books/1").status_code < 300
    device.sync()
    assert set(device.books) == {_uuid(3)}


def test_the_resend_mark_is_added_to_an_older_database(tmp_path):
    from cps import ub
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(f"sqlite:///{tmp_path}/app.db")
    with engine.begin() as con:
        con.execute(text("CREATE TABLE kobo_synced_books (id INTEGER PRIMARY KEY, user_id INTEGER, book_id INTEGER)"))
        con.execute(text("INSERT INTO kobo_synced_books (user_id, book_id) VALUES (1, 7)"))
    session = sessionmaker(bind=engine)()
    for _ in range(2):
        ub.migrate_kobo_synced_books_table(engine, session)
    assert [(row.book_id, row.resend) for row in session.query(ub.KoboSyncedBooks)] == [(7, False)]
    session.close()


def test_a_magic_shelf_that_cannot_be_read_empties_nothing(kobo, monkeypatch):  # noqa: F811
    from cps import config, magic_shelf, ub
    monkeypatch.setattr(config, "config_kobo_sync_magic_shelves", True, raising=False)
    device, *_ = kobo
    rule = {"id": "title", "field": "title", "type": "string", "operator": "contains", "value": "Messiah"}
    reader_id = _reader().id
    ub.session.add(ub.MagicShelf(user_id=reader_id, name="M", kobo_sync=True,
                                 rules={"condition": "AND", "rules": [rule]}))
    ub.session.commit()

    def locked(*_args, **_kwargs):
        raise RuntimeError("database is locked")
    try:
        device.sync()
        assert _uuid(2) in device.books
        ub.session.query(ub.MagicShelfCache).delete()
        ub.session.commit()
        monkeypatch.setattr(magic_shelf, "build_query_from_rules", locked)
        device.sync()
        assert _uuid(2) in device.books
    finally:
        ub.session.rollback()
        ub.session.query(ub.MagicShelfCache).delete()
        ub.session.query(ub.MagicShelf).filter_by(user_id=reader_id).delete()
        ub.session.commit()


def test_any_number_of_ids(api_app):
    from cps import calibre_db, db
    with api_app.test_request_context():
        found = calibre_db.session.query(db.Books.id).filter(db.ids_in(db.Books.id, set(range(3, 100000))))
        assert {book_id for (book_id,) in found} >= {3, 4, 5}
        assert calibre_db.session.query(db.Books.id).filter(db.ids_in(db.Books.id, [])).all() == []


# ---------------------------------------------------------------------------
# Kobo: places, collections, tokens
# ---------------------------------------------------------------------------

def test_places_in_deleted_books_do_not_loop(kobo, page_of):  # noqa: F811
    from cps import ub
    device, *_ = kobo
    page_of(2)
    _set_reader(kobo_only_shelves_sync=0)
    reader_id = _reader().id
    for book_id in range(9001, 9005):
        state = ub.KoboReadingState(user_id=reader_id, book_id=book_id)
        state.current_bookmark, state.statistics = ub.KoboBookmark(), ub.KoboStatistics()
        ub.session.add(ub.ReadBook(user_id=reader_id, book_id=book_id, kobo_reading_state=state))
    ub.session.commit()
    assert len(list(_replies(device))) < 10


def test_a_new_kobo_gets_the_place_of_every_book(kobo, page_of):  # noqa: F811
    """A device passes over the place of a book it doesn't have yet."""
    from cps import ub
    device, *_ = kobo
    _set_reader(kobo_only_shelves_sync=0)
    device.sync()
    start = datetime.now(timezone.utc)
    for seconds, book_id in enumerate(reversed(ON_KOBO)):
        device.read(book_id, 40)
        ub.session.execute(
            text("UPDATE kobo_reading_state SET last_modified = :t WHERE book_id = :b AND user_id = :u"),
            {"t": (start + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S.%f"), "b": book_id,
             "u": _reader().id})
    ub.session.query(ub.KoboSyncedBooks).delete()
    ub.session.commit()
    page_of(1)
    have, placed = set(), set()
    for reply in _replies(VirtualKobo(device.client)):
        for item in reply:
            for key in ("NewEntitlement", "ChangedEntitlement"):
                if key in item:
                    have.add(item[key]["BookEntitlement"]["Id"])
                    if "ReadingState" in item[key]:
                        placed.add(item[key]["BookEntitlement"]["Id"])
            state = item.get("ChangedReadingState", {}).get("ReadingState", {}).get("EntitlementId")
            if state in have:
                placed.add(state)
    assert len(have) == 4 and placed == have


STAMP = {"LastModified": "2026-01-01T00:00:00Z"}


@pytest.mark.parametrize("state", [
    {"CurrentBookmark": STAMP, "Statistics": STAMP, "StatusInfo": dict(STAMP, Status="Finished")},
    {"CurrentBookmark": None, "Statistics": None, "StatusInfo": {"Status": "Finished"}},
    {"StatusInfo": {"Status": "Finished"}},
])
def test_finished_without_ever_being_opened(kobo, state):  # noqa: F811
    device, web, *_ = kobo
    device.sync()
    resp = device.client.put(device.url(f"/v1/library/{_uuid(1)}/state"),
                             json={"ReadingStates": [dict(state, EntitlementId=_uuid(1))]})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert web.get("/api/v1/books/1").get_json()["read"] is True


@pytest.mark.parametrize("token", [
    b'{"foo": 1}', b'{"version": "1-1-0", "data": {}}', b'{"data": {}}', b"[1]", b"not json",
    b'{"version": "1-1-0", "data": {"raw_kobo_store_token": "", "books_last_modified": 1e30}}'])
def test_the_sync_token_of_another_server(kobo, token):  # noqa: F811
    device, *_ = kobo
    device.sync_token = base64.b64encode(token).decode()
    device.sync()
    assert device.books


def test_a_collection_named_like_two_shelves(kobo):  # noqa: F811
    from cps import ub
    device, *_ = kobo
    for public in (1, 0):
        ub.session.add(ub.Shelf(name="Twice", is_public=public, user_id=_reader().id))
    ub.session.commit()
    device.make_collection("Twice", [1])
    private = ub.session.query(ub.Shelf).filter_by(name="Twice", is_public=0, user_id=_reader().id).one()
    assert [link.book_id for link in private.books] == [1]


# ---------------------------------------------------------------------------
# KOReader
# ---------------------------------------------------------------------------

def test_a_percentage_that_is_no_number(kobo, monkeypatch):  # noqa: F811
    import sys
    monkeypatch.setattr(sys.modules["cps.progress_syncing.protocols.kosync"], "is_koreader_sync_enabled", lambda: True)
    body = '{"document": "%s", "progress": "x", "percentage": NaN, "device": "K"}' % hashlib.md5(b"a").hexdigest()
    resp = kobo[0].client.put("/kosync/syncs/progress", data=body, content_type="application/json", headers=AUTH)
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# OPDS
# ---------------------------------------------------------------------------

def _crawl(client, url):
    """The entry ids of a feed over all its pages, and how many pages there were."""
    seen, pages = [], 0
    while url:
        resp = client.get(url, headers=AUTH)
        assert resp.status_code == 200, url
        root = ElementTree.fromstring(resp.data)
        seen += [entry.find(ATOM + "id").text for entry in root.findall(ATOM + "entry")]
        url = next((link.get("href") for link in root.findall(ATOM + "link") if link.get("rel") == "next"), None)
        pages += 1
        assert pages < 30, "the feed never ends"
    return seen, pages


@pytest.fixture
def full_feeds(kobo):  # noqa: F811
    """Something to list in every feed."""
    from cps import ub
    reader_id = _reader().id
    for number in range(5):
        ub.session.add(ub.Shelf(name=f"S{number}", is_public=0, user_id=reader_id))
        ub.session.add(ub.MagicShelf(name=f"M{number}", user_id=reader_id, rules={}))
    ub.session.add_all([ub.Downloads(book_id=b, user_id=reader_id) for b in ON_KOBO for _ in range(b)])
    ub.session.commit()
    yield kobo[0].client
    ub.session.query(ub.MagicShelf).filter_by(user_id=reader_id).delete()
    ub.session.query(ub.Downloads).delete()
    ub.session.commit()


@pytest.mark.parametrize("url", [
    "/opds/new", "/opds/books", "/opds/books/letter/00", "/opds/author", "/opds/author/letter/00", "/opds/series",
    "/opds/series/letter/00", "/opds/category", "/opds/category/letter/00", "/opds/publisher", "/opds/ratings",
    "/opds/formats", "/opds/formats/EPUB", "/opds/language", "/opds/shelfindex", "/opds/magicshelfindex",
    "/opds/hot", "/opds/unreadbooks", "/opds/readbooks", "/opds/reading", "/opds/send-to-device", "/opds/rated",
    "/opds/category/1", "/opds/search/e", "/opds/search?query=e", "/opds/search?q=e"])
def test_pages_of_a_feed_add_up(full_feeds, monkeypatch, url):
    from cps import config
    monkeypatch.setattr(config, "config_books_per_page", 60)
    whole, _ = _crawl(full_feeds, url)
    monkeypatch.setattr(config, "config_books_per_page", 2)
    paged, pages = _crawl(full_feeds, url)
    assert sorted(paged) == sorted(whole) and len(set(paged)) == len(paged)
    assert pages <= len(whole) // 2 + 1


def test_hot_books_keeps_the_downloads_of_hidden_books(kobo):  # noqa: F811
    from cps import ub
    _set_reader(denied_tags="Private")
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    ub.session.add_all([ub.Downloads(book_id=b, user_id=admin.id) for b in (1, 5, 9999)])
    ub.session.commit()
    try:
        assert kobo[0].client.get("/opds/hot", headers=AUTH).status_code == 200
        ub.session.expire_all()
        assert {d.book_id for d in ub.session.query(ub.Downloads)} == {1, 5}  # 9999 is gone from the library
    finally:
        ub.session.query(ub.Downloads).delete()
        ub.session.commit()


def test_an_empty_library_deletes_no_shelf_entries_or_downloads(kobo, monkeypatch):  # noqa: F811
    """A drive that is not mounted at startup leaves a new, empty library: no book is there,
    but none was deleted."""
    from cps import ub
    reader = _reader()
    shelf = ub.Shelf(name="Unmounted", is_public=0, user_id=reader.id)
    shelf.books.extend(ub.BookShelf(book_id=b, order=n) for n, b in enumerate((9998, 9999)))
    ub.session.add_all([shelf, ub.Downloads(book_id=9999, user_id=reader.id)])
    ub.session.commit()
    shelf_id = shelf.id

    def kept():
        ub.session.expire_all()
        return (sorted(b for (b,) in ub.session.query(ub.BookShelf.book_id).filter(ub.BookShelf.shelf == shelf_id)),
                [b for (b,) in ub.session.query(ub.Downloads.book_id)])

    def open_feeds():
        for url in (f"/opds/shelf/{shelf_id}", "/opds/hot"):
            assert kobo[0].client.get(url, headers=AUTH).status_code == 200

    try:
        with monkeypatch.context() as empty:
            empty.setattr("cps.opds._library_has_books", lambda: False)
            open_feeds()
        assert kept() == ([9998, 9999], [9999])
        open_feeds()  # the library has books: these two really are gone
        assert kept() == ([], [])
    finally:
        ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelf_id).delete()
        ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf_id).delete()
        ub.session.query(ub.Downloads).delete()
        ub.session.commit()


def test_control_characters_do_not_break_a_feed(kobo):  # noqa: F811
    client = kobo[0].client
    _library("INSERT INTO comments (book, text) VALUES (3, :t)", t="<p>bad \x0b\x01 char</p>")
    try:
        ElementTree.fromstring(client.get("/opds/books/letter/00", headers=AUTH).data)
        json.loads(client.get(kobo[0].url("/v1/library/sync")).data)
    finally:
        _library("DELETE FROM comments WHERE book = 3")


@pytest.mark.parametrize("letter", ["%25", "_"])
def test_a_letter_is_no_wildcard(kobo, letter):  # noqa: F811
    assert b"<entry>" not in kobo[0].client.get(f"/opds/books/letter/{letter}", headers=AUTH).data


@pytest.mark.parametrize("offset", ["abc", "-5", "1e9", "9" * 30])
def test_a_page_link_with_a_bad_offset(kobo, offset):  # noqa: F811
    assert kobo[0].client.get(f"/opds/new?offset={offset}", headers=AUTH).status_code == 200


def test_a_language_no_book_has(kobo):  # noqa: F811
    _set_reader(default_language="fra")
    assert kobo[0].client.get("/opds/language", headers=AUTH).status_code == 200


def test_a_download_without_user_agent(kobo):  # noqa: F811
    from werkzeug.test import EnvironBuilder
    environ = EnvironBuilder(path="/opds/download/1/epub/", headers=AUTH).get_environ()
    environ.pop("HTTP_USER_AGENT", None)
    assert kobo[0].client.application.test_client().open(environ).status_code < 500
