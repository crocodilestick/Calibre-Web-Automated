# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Books of a sync the Kobo dropped are sent again (cps/kobo_delivery.py)."""

from datetime import datetime, timedelta, timezone

import pytest

from conftest import login
from test_kobo_public_shelves import FAN_TOKEN, Result, _uuid, kobo_env  # noqa: F401
from test_book_filter import offline  # noqa: F401

pytestmark = pytest.mark.unit

DUNE, OTHER, EMMA = 1, 2, 3


class Kobo:
    """sync() keeps the reply's token, as the device does. lost=True: the reply never arrives."""

    def __init__(self, client):
        self.client, self.token = client, None

    def sync(self, lost=False, ask=False):
        reply = self.client.get(f"/kobo/{FAN_TOKEN}/v1/library/sync",
                                headers={"x-kobo-synctoken": self.token} if self.token else {})
        assert reply.status_code == 200
        if lost:
            return {}
        self.token = reply.headers["x-kobo-synctoken"]
        books = {}
        for item in reply.get_json():
            for kind in ("NewEntitlement", "ChangedEntitlement"):
                if kind in item:
                    entitlement = item[kind]["BookEntitlement"]
                    books[entitlement["Id"]] = "removed" if entitlement["IsRemoved"] else kind[:-len("Entitlement")]
            if "ChangedProductMetadata" in item:
                books[item["ChangedProductMetadata"]["BookMetadata"]["EntitlementId"]] = "Changed"
        if ask:
            for book in books:
                self.ask(book)
        return books

    def ask(self, book):
        self.client.get(f"/kobo/{FAN_TOKEN}/{book}/300/400/false/image.jpg")


def _later(seconds=90):
    """Let time pass since the last reply."""
    from cps import ub
    for row in ub.session.query(ub.KoboSentBook):
        row.sent_at -= timedelta(seconds=seconds)
    ub.session.commit()


@pytest.fixture
def shelf(client, kobo_env, offline):
    """fan's own synced shelf with Dune. Yields add(book id) and remove(book id)."""
    from cps import ub
    mine = ub.Shelf(name="Mine", is_public=0, kobo_sync=True, user_id=kobo_env["fan"])
    ub.session.add(mine)
    ub.session.commit()
    shelf_id = mine.id

    class Shelf:
        user = kobo_env["fan"]

        @staticmethod
        def add(book_id):
            ub.session.get(ub.Shelf, shelf_id).books.append(ub.BookShelf(book_id=book_id, order=book_id))
            ub.session.commit()

        @staticmethod
        def remove(book_id):
            ub.session.query(ub.BookShelf).filter_by(shelf=shelf_id, book_id=book_id).delete()
            ub.session.commit()
    Shelf.add(DUNE)
    yield Shelf
    ub.session.rollback()
    for model in (ub.KoboSentBook, ub.KoboWithheldBook, ub.KoboHadBook):
        ub.session.query(model).filter(model.user_id == kobo_env["fan"]).delete()
    ub.session.query(ub.BookShelf).filter_by(shelf=shelf_id).delete()
    ub.session.query(ub.Shelf).filter_by(id=shelf_id).delete()
    ub.session.commit()


@pytest.fixture
def device(client, shelf):
    kobo = Kobo(client)
    assert kobo.sync(ask=True) == {_uuid(DUNE): "New"}
    return kobo


def test_new_book_the_device_never_asked_for_comes_again(device, shelf):
    shelf.add(EMMA)
    assert device.sync() == {_uuid(EMMA): "New"}  # cut off here; the device keeps the token
    _later()
    assert device.sync(ask=True) == {_uuid(EMMA): "New"}
    _later()
    assert device.sync() == {}


def test_nothing_comes_again_right_after_a_sync(device, shelf):
    shelf.add(EMMA)
    device.sync()
    assert device.sync() == {}


def test_a_device_that_never_asks_gets_a_book_three_times(device, shelf):
    shelf.add(EMMA)
    seen = []
    for _ in range(6):
        seen.append(bool(device.sync()))
        _later()
    assert seen == [True, True, True, False, False, False]


def test_asking_for_one_book_confirms_the_whole_reply(device, shelf):
    shelf.add(EMMA)
    shelf.add(OTHER)
    assert len(device.sync()) == 2
    device.ask(_uuid(OTHER))
    _later()
    assert device.sync() == {}


@pytest.mark.parametrize("path", ["v1/library/{}/metadata", "v1/library/{}/state"])
def test_other_requests_confirm_too(device, shelf, path):
    shelf.add(EMMA)
    device.sync()
    device.client.get(f"/kobo/{FAN_TOKEN}/" + path.format(_uuid(EMMA)))
    _later()
    assert device.sync() == {}


def test_a_download_confirms_too(device, shelf):
    shelf.add(EMMA)
    device.sync()
    device.client.get(f"/kobo/{FAN_TOKEN}/download/{EMMA}/epub")
    _later()
    assert device.sync() == {}


def test_a_reply_that_never_arrived_comes_again_at_once(device, shelf):
    shelf.add(EMMA)
    shelf.remove(DUNE)
    assert device.sync(lost=True) == {}
    assert device.sync(ask=True) == {_uuid(EMMA): "New", _uuid(DUNE): "removed"}
    assert device.sync() == {}


def test_a_first_sync_that_never_arrived(client, shelf):
    kobo = Kobo(client)
    kobo.sync(lost=True)
    assert kobo.sync() == {_uuid(DUNE): "New"}


def test_a_lost_edit_comes_again_as_an_edit(device, shelf):
    from cps import calibre_db, db, kobo_sync_status, ub
    shelf.add(OTHER)  # with no book left on the device, everything is sent as new
    device.sync(ask=True)
    book = calibre_db.session.query(db.Books).filter(db.Books.id == DUNE).one()
    before = book.last_modified
    try:
        book.last_modified = datetime.now(timezone.utc)
        calibre_db.session.commit()
        kobo_sync_status.resend_books([DUNE])
        device.sync(lost=True)
        assert device.sync() == {_uuid(DUNE): "Changed"}
        assert device.sync() == {}
    finally:
        book = calibre_db.session.query(db.Books).filter(db.Books.id == DUNE).one()
        book.last_modified = before
        calibre_db.session.commit()
        ub.session.rollback()


def test_two_lost_replies_in_a_row(device, shelf):
    """The book went off the shelf again before the device got anything."""
    shelf.add(EMMA)
    device.sync(lost=True)
    shelf.remove(EMMA)
    assert device.sync(lost=True) == {}
    assert _uuid(EMMA) not in device.sync()
    shelf.add(EMMA)
    assert device.sync() == {_uuid(EMMA): "New"}


def test_a_book_deleted_on_the_device_does_not_count_as_lost(device, shelf):
    shelf.add(EMMA)
    device.sync()
    device.client.delete(f"/kobo/{FAN_TOKEN}/v1/library/{_uuid(EMMA)}")
    _later()
    assert device.sync() == {}


def test_a_book_that_came_back_is_not_sent_twice(device, shelf):
    """A real Kobo still has its cover and asks for nothing. The second copy reset a book the
    reader had finished in the meantime."""
    shelf.add(EMMA)
    device.sync(ask=True)
    shelf.remove(EMMA)
    assert device.sync() == {_uuid(EMMA): "removed"}
    shelf.add(EMMA)
    assert device.sync() == {_uuid(EMMA): "New"}
    _later()
    assert device.sync() == {}


def test_a_book_that_came_back_in_a_reply_that_never_arrived(device, shelf):
    shelf.add(EMMA)
    device.sync(ask=True)
    shelf.remove(EMMA)
    device.sync()
    shelf.add(EMMA)
    device.sync(lost=True)
    assert device.sync() == {_uuid(EMMA): "New"}
    shelf.remove(EMMA)
    assert device.sync() == {_uuid(EMMA): "removed"}


def test_two_devices_of_one_account_do_not_undo_each_other(device, client, shelf):
    second = Kobo(client)
    second.sync(ask=True)
    shelf.add(EMMA)
    assert device.sync(ask=True) == {_uuid(EMMA): "New"}
    _later()
    assert second.sync() == {} and device.sync() == {}


def test_another_device_does_not_confirm_a_dropped_sync(device, client, shelf):
    second = Kobo(client)
    second.sync(ask=True)
    shelf.add(EMMA)
    assert device.sync() == {_uuid(EMMA): "New"}
    shelf.add(OTHER)
    assert second.sync(ask=True) == {_uuid(OTHER): "New"}
    _later()
    assert device.sync() == {_uuid(EMMA): "New"}


def test_trying_again_at_once_does_not_confirm_the_dropped_sync(device, shelf):
    shelf.add(EMMA)
    device.sync()
    shelf.add(OTHER)
    assert device.sync(ask=True) == {_uuid(OTHER): "New"}
    _later()
    assert device.sync() == {_uuid(EMMA): "New"}


def test_a_full_resync_sends_each_book_once(device, shelf, monkeypatch):
    """The device has the books and their covers, so it need not ask for them."""
    from cps import kobo, ub
    shelf.add(OTHER)
    device.sync(ask=True)
    monkeypatch.setattr(kobo, "SYNC_ITEM_LIMIT", 1)
    login(device.client, "fan")
    assert device.client.post("/api/v1/auth/me/kobo-full-sync").status_code == 200
    assert ub.session.query(ub.KoboSentBook).filter_by(user_id=shelf.user).count() == 0
    assert len(device.sync()) == len(device.sync()) == 1
    _later()
    assert device.sync() == {}


def test_a_whole_library_sync_that_was_dropped(client, shelf, kobo_env):
    from cps import ub
    user = ub.session.get(ub.User, shelf.user)
    before, user.kobo_only_shelves_sync = user.kobo_only_shelves_sync, 0
    ub.session.commit()
    try:
        device = Kobo(client)
        first = device.sync()
        assert len(first) > 1
        _later()
        assert device.sync(ask=True) == first
        _later()
        assert device.sync() == {}
    finally:
        ub.session.get(ub.User, shelf.user).kobo_only_shelves_sync = before
        ub.session.commit()


def test_pages_of_a_long_sync_are_one(client, shelf, monkeypatch):
    from cps import kobo
    monkeypatch.setattr(kobo, "SYNC_ITEM_LIMIT", 1)
    shelf.add(EMMA)
    shelf.add(OTHER)
    device = Kobo(client)
    pages = [device.sync() for _ in range(4)]
    assert [len(page) for page in pages] == [1, 1, 1, 0]
    device.ask(next(iter(pages[2])))
    _later()
    assert device.sync() == {}


def test_token_survives_what_an_older_version_wrote():
    from cps.services.SyncToken import SyncToken
    token = SyncToken(reply_id="abc")
    assert SyncToken.from_headers({"x-kobo-synctoken": token.build_sync_token()}).reply_id == "abc"
    assert SyncToken.from_headers({"x-kobo-synctoken": "store.token"}).reply_id == ""


def test_a_place_saved_before_the_book_had_a_kepub(client, kobo_env, offline, shelf, monkeypatch):
    """With a percentage alone the Kobo opens the first page and sends that back as the place."""
    import os
    from contextlib import contextmanager
    from pathlib import Path
    from cps import helper, ub
    from cps.progress_syncing import positions, web_reader
    epub, kepub = (os.fspath(next(Path(__file__).parents[1].rglob(name)))
                   for name in ("alice-pg11.epub", "alice-pg11.kepub.epub"))
    chapter = "OEBPS/8761230412384829988_11-h-3.htm.html"
    made = []

    @contextmanager
    def passing_kepub(path):
        made.append(path)
        yield kepub
    monkeypatch.setattr(helper, "passing_kepub", passing_kepub)
    monkeypatch.setattr(web_reader, "library_epub_path", lambda _b: epub)
    monkeypatch.setattr(web_reader, "library_kepub_path", lambda _b: None)
    # Earlier tests delete states without their bookmarks, and SQLite gives out the ids again.
    ub.session.query(ub.KoboBookmark).filter(
        ub.KoboBookmark.kobo_reading_state_id.notin_(ub.session.query(ub.KoboReadingState.id))).delete(
        synchronize_session=False)
    ub.session.commit()
    long_ago = datetime(2024, 1, 2, 3, 4, 5)
    read = ub.ReadBook(user_id=shelf.user, book_id=DUNE, read_status=ub.ReadBook.STATUS_IN_PROGRESS)
    read.kobo_reading_state = ub.KoboReadingState(user_id=shelf.user, book_id=DUNE)
    read.kobo_reading_state.current_bookmark = ub.KoboBookmark(progress_percent=42.0, last_modified=long_ago)
    read.kobo_reading_state.statistics = ub.KoboStatistics()
    cfi = positions.kobo_to_position(epub, kepub, chapter, "kobo.34.18")["cfi"]
    ub.session.add_all([read, ub.Bookmark(user_id=shelf.user, book_id=DUNE, format="EPUB", bookmark_key=cfi,
                                       last_modified=long_ago)])
    ub.session.commit()
    try:
        # An app that only knows percentages moved on since: the browser's place is not at 42 %.
        web = ub.session.query(ub.Bookmark).filter_by(user_id=shelf.user, book_id=DUNE)
        for older in (datetime(2023, 1, 1), None):
            web.update({"last_modified": older})
            ub.session.commit()
            assert not web_reader.locate_for_kobo(shelf.user, DUNE, read.kobo_reading_state.current_bookmark)
        assert read.kobo_reading_state.current_bookmark.location_value is None and not made
        web.update({"last_modified": long_ago})
        ub.session.commit()
        reply = client.get(f"/kobo/{FAN_TOKEN}/v1/library/sync").get_json()
        place = next(i["NewEntitlement"]["ReadingState"]["CurrentBookmark"] for i in reply if "NewEntitlement" in i)
        assert place["Location"] == {"Value": "kobo.34.18", "Type": "KoboSpan", "Source": chapter}
        assert place["ProgressPercent"] == 42.0 and place["LastModified"] == "2024-01-02T03:04:05Z"
        # Kept, so the next answer needs no conversion.
        state = client.get(f"/kobo/{FAN_TOKEN}/v1/library/{_uuid(DUNE)}/state").get_json()[0]
        assert state["CurrentBookmark"]["Location"]["Value"] == "kobo.34.18" and len(made) == 1
    finally:
        ub.session.rollback()
        for row in ub.session.query(ub.ReadBook).filter_by(user_id=shelf.user, book_id=DUNE):
            ub.session.delete(row)
        ub.session.query(ub.Bookmark).filter_by(user_id=shelf.user, book_id=DUNE).delete()
        ub.session.commit()


def test_a_kepub_made_for_the_download_doesnt_bring_the_book_again(device, shelf, monkeypatch, tmp_path):
    """The Kobo would drop the copy it has just downloaded, and the place in it. A conversion
    somebody starts does bring it."""
    import shutil
    import sys
    from pathlib import Path
    from cps import calibre_db, config, db, helper, ub
    from cps.services.worker import WorkerThread
    from cps.tasks.convert import TaskConvert
    tool = tmp_path / "kepubify"
    tool.write_text(f"#!{sys.executable}\nimport os, shutil, sys\n"
                    "shutil.copy(sys.argv[1], os.path.join(sys.argv[3], 'b_converted.kepub.epub'))\n")
    tool.chmod(0o755)
    monkeypatch.setenv("CWA_KEPUBIFY_PATH", str(tool))
    monkeypatch.setattr(config, "config_embed_metadata", False)
    monkeypatch.setattr(WorkerThread, "add", lambda _user, task, **_k: task.start(None) if isinstance(task, TaskConvert) else None)
    book = calibre_db.session.get(db.Books, DUNE)
    folder = Path(config.get_book_path(), book.path)
    epub = folder / (next(d.name for d in book.data if d.format == "EPUB") + ".epub")
    had = epub.exists()
    folder.mkdir(parents=True, exist_ok=True)
    if not had:
        shutil.copy(next(Path(__file__).parents[1].rglob("alice-pg11.epub")), epub)

    def drop_kepub():
        calibre_db.session.rollback()
        calibre_db.session.query(db.Data).filter_by(book=DUNE, format="KEPUB").delete()
        calibre_db.session.commit()
        epub.with_suffix(".kepub").unlink(missing_ok=True)
    changed = book.last_modified
    try:
        reply = device.client.get(f"/kobo/{FAN_TOKEN}/download/{DUNE}/kepub")
        assert reply.status_code == 200 and epub.with_suffix(".kepub").exists()
        assert device.sync() == {}
        drop_kepub()
        with device.client.application.test_request_context():
            assert helper.convert_book_format(DUNE, config.get_book_path(), "EPUB", "KEPUB", None) is None
        assert ub.session.query(ub.KoboSyncedBooks).filter_by(user_id=shelf.user, book_id=DUNE).one().resend
        assert device.sync() == {_uuid(DUNE): "Changed"}
    finally:
        drop_kepub()
        calibre_db.session.get(db.Books, DUNE).last_modified = changed
        calibre_db.session.commit()
        if not had:
            epub.unlink()
