# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A virtual Kobo: the on-device Kobo checklist (K1-K9 in the device testing plan) replayed
as the requests a real Kobo sends, so it runs in CI without a device.

The device keeps its sync token between syncs and talks to /kobo/<token>/... exactly as
firmware 4.x does: library sync (following x-kobo-sync: continue), reading state PUTs,
collection (tag) create / add / remove / delete and "Remove from My Books" (DELETE of the
book). Each test reads the result back from the web app's API, the way a person would.

Seeded library: 1 Dune, 2 Children of Dune, 3 Emma, 4 PDF only (never syncs), 5 a fifth book.
"""

from datetime import datetime, timedelta, timezone

import pytest

from conftest import PASSWORD, _add_user, login

pytestmark = pytest.mark.unit

TOKEN = "virtual-kobo-token"
READER = "kobo-reader"


def _uuid(book_id):
    from cps import calibre_db, db
    return calibre_db.session.query(db.Books).filter(db.Books.id == book_id).one().uuid


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class VirtualKobo:
    """One Kobo signed in as READER. Several can share the token, like two devices on one account."""

    def __init__(self, client):
        self.client = client
        self.sync_token = None
        self.books = {}        # uuid -> True while the book is on the device
        self.collections = {}  # tag id -> [book uuids]
        self.states = {}       # uuid -> last ReadingState CWA sent
        self.metadata = {}     # uuid -> the BookMetadata the device shows
        self.etags = {}        # uuid -> the ETag of the highlights the device has

    def url(self, path):
        return f"/kobo/{TOKEN}{path}"

    def sync(self):
        """Run a full sync and apply it to the device's view of the library."""
        items = []
        for _ in range(20):
            headers = {"x-kobo-synctoken": self.sync_token} if self.sync_token else {}
            resp = self.client.get(self.url("/v1/library/sync"), headers=headers)
            assert resp.status_code == 200, resp.get_data(as_text=True)
            self.sync_token = resp.headers.get("x-kobo-synctoken")
            items.extend(resp.get_json())
            if resp.headers.get("x-kobo-sync") != "continue":
                break
        for item in items:
            for key in ("NewEntitlement", "ChangedEntitlement"):
                if key in item:
                    ent = item[key]["BookEntitlement"]
                    if ent["IsRemoved"]:
                        self.books.pop(ent["Id"], None)
                    else:
                        self.books[ent["Id"]] = True
                    state = item[key].get("ReadingState")
                    if state:
                        self.states[ent["Id"]] = state
            # A device takes the metadata of a ChangedEntitlement only when it doesn't have the book.
            for key in ("NewEntitlement", "ChangedEntitlement"):
                if key in item:
                    metadata = item[key]["BookMetadata"]
                    if key == "NewEntitlement" or metadata["EntitlementId"] not in self.metadata:
                        self.metadata[metadata["EntitlementId"]] = metadata
            if "ChangedProductMetadata" in item:
                metadata = item["ChangedProductMetadata"]["BookMetadata"]
                assert metadata["EntitlementId"] in self.metadata
                self.metadata[metadata["EntitlementId"]] = metadata
            if "ChangedReadingState" in item:
                state = item["ChangedReadingState"]["ReadingState"]
                self.states[state["EntitlementId"]] = state
            for key in ("NewTag", "ChangedTag"):
                if key in item:
                    tag = item[key]["Tag"]
                    self.collections[tag["Id"]] = [i["RevisionId"] for i in tag["Items"]]
            if "DeletedTag" in item:
                self.collections.pop(item["DeletedTag"]["Tag"]["Id"], None)
        return items

    def read(self, book_id, percent, status="Reading", chapter_percent=50):
        """Close a book after reading to `percent`, as the device reports it."""
        now = _now()
        body = {"ReadingStates": [{
            "EntitlementId": _uuid(book_id),
            "Created": now, "LastModified": now, "PriorityTimestamp": now,
            "StatusInfo": {"LastModified": now, "Status": status, "TimesStartedReading": 1,
                           "LastTimeStartedReading": now},
            "Statistics": {"LastModified": now, "SpentReadingMinutes": 12, "RemainingTimeMinutes": 90},
            "CurrentBookmark": {"LastModified": now, "ProgressPercent": percent,
                                "ContentSourceProgressPercent": chapter_percent,
                                "Location": {"Value": "kobo.3.7", "Type": "KoboSpan",
                                             "Source": "OEBPS/chapter3.xhtml"}},
        }]}
        resp = self.client.put(self.url(f"/v1/library/{_uuid(book_id)}/state"), json=body)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()

    def make_collection(self, name, book_ids):
        items = [{"Type": "ProductRevisionTagItem", "RevisionId": _uuid(b)} for b in book_ids]
        resp = self.client.post(self.url("/v1/library/tags"), json={"Name": name, "Items": items})
        assert resp.status_code == 201, resp.get_data(as_text=True)
        tag_id = resp.get_json()
        self.collections[tag_id] = [_uuid(b) for b in book_ids]
        return tag_id

    def add_to_collection(self, tag_id, book_id):
        body = {"Items": [{"Type": "ProductRevisionTagItem", "RevisionId": _uuid(book_id)}]}
        resp = self.client.post(self.url(f"/v1/library/tags/{tag_id}/items"), json=body)
        assert resp.status_code == 201, resp.get_data(as_text=True)

    def remove_from_collection(self, tag_id, book_id):
        body = {"Items": [{"Type": "ProductRevisionTagItem", "RevisionId": _uuid(book_id)}]}
        resp = self.client.post(self.url(f"/v1/library/tags/{tag_id}/items/delete"), json=body)
        assert resp.status_code == 200, resp.get_data(as_text=True)

    def access_token(self):
        """The Bearer token CWA's own OAuth answer gives a Kobo with no Kobo account."""
        resp = self.client.post(self.url("/oauth/token"), json={})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()["access_token"]

    def annotate(self, book_id, updated=(), deleted=(), token=None):
        """A highlight change as firmware 4.x sends it: at the site root, Bearer token only."""
        token = token or self.access_token()
        return self.client.application.test_client().patch(
            f"/api/v3/content/{_uuid(book_id)}/annotations",
            json={"updatedAnnotations": list(updated), "deletedAnnotationIds": list(deleted)},
            headers={"Authorization": f"Bearer {token}"})

    def annotations(self, book_id, token=None):
        """What firmware asks for a book named by changed(), or whose ETag it doesn't have."""
        token = token or self.access_token()
        resp = self.client.application.test_client().get(
            f"/api/v3/content/{_uuid(book_id)}/annotations",
            headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        self.etags[_uuid(book_id)] = resp.headers["ETag"]
        return resp.get_json()

    def changed(self, token=None):
        """checkforchanges, as firmware sends it when it opens or closes a book and at each sync:
        the books it has an ETag for. It fetches the ones in the answer and leaves the others."""
        resp = self.client.application.test_client().post(
            "/api/v3/content/checkforchanges",
            json=[{"ContentId": uuid, "etag": etag} for uuid, etag in self.etags.items()],
            headers={"Authorization": f"Bearer {token or self.access_token()}"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()

    def remove_from_my_books(self, book_id):
        """What firmware sends for "Remove from My Books": first out of every collection
        that holds the book, then the book itself."""
        uuid = _uuid(book_id)
        for tag_id, members in list(self.collections.items()):
            if uuid in members:
                self.remove_from_collection(tag_id, book_id)
                members.remove(uuid)
        resp = self.client.delete(self.url(f"/v1/library/{uuid}"))
        assert resp.status_code == 204, resp.get_data(as_text=True)
        self.books.pop(uuid, None)


@pytest.fixture
def kobo(api_app, client):
    """READER syncs only selected shelves; their shelf "Kobo test" holds Dune (1) and Emma (3)
    and is marked for Kobo sync. Yields (device, web client, shelf id, shelf uuid)."""
    from cps import config, ub
    if "kobo" not in api_app.blueprints:
        pytest.skip("Kobo blueprint not available")
    # Other test files delete reading states with a bulk query, which skips the cascade. SQLite
    # hands the freed ids out again, and a new state would then pick up a leftover bookmark.
    states = ub.session.query(ub.KoboReadingState.id)
    for model in (ub.KoboBookmark, ub.KoboStatistics):
        (ub.session.query(model).filter(model.kobo_reading_state_id.notin_(states))
         .delete(synchronize_session=False))
    ub.session.commit()
    saved = config.config_kobo_sync
    config.config_kobo_sync = True
    user = _add_user(ub, READER)
    user.kobo_only_shelves_sync = 1
    token = ub.RemoteAuthToken()
    token.auth_token = TOKEN
    token.user_id = user.id
    token.token_type = 1
    token.expiration = datetime.now() + timedelta(days=1)
    ub.session.add(token)
    shelf = ub.Shelf(name="Kobo test", is_public=0, kobo_sync=True, user_id=user.id)
    ub.session.add(shelf)
    ub.session.commit()
    for order, book_id in enumerate([1, 3]):
        shelf.books.append(ub.BookShelf(book_id=book_id, order=order))
    ub.session.commit()
    # Everything so far happened "an hour ago", so the first sync sees it all.
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    shelf.last_modified = old
    for link in shelf.books:
        link.date_added = old
    ub.session.commit()
    user_id = user.id
    web = client.application.test_client()
    login(web, READER, PASSWORD)
    yield VirtualKobo(client), web, shelf.id, shelf.uuid
    ub.session.rollback()
    shelf_ids = [s.id for s in ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == user_id)]
    if shelf_ids:
        ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf.in_(shelf_ids)).delete(synchronize_session=False)
    for model in (ub.Shelf, ub.KoboSyncedBooks, ub.ArchivedBook, ub.ShelfArchive, ub.RemoteAuthToken,
                  ub.ReadBook, ub.Bookmark):
        ub.session.query(model).filter(model.user_id == user_id).delete(synchronize_session=False)
    states = ub.session.query(ub.KoboReadingState).filter(ub.KoboReadingState.user_id == user_id).all()
    for state in states:
        ub.session.delete(state)
    ub.session.query(ub.User).filter(ub.User.id == user_id).delete()
    ub.session.commit()
    config.config_kobo_sync = saved


def _book(web, book_id):
    resp = web.get(f"/api/v1/books/{book_id}")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _shelf_books(web, shelf_id):
    resp = web.get(f"/api/v1/shelves/{shelf_id}")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return sorted(b["id"] for b in resp.get_json()["books"]["items"])


def _later():
    """Let the clock move past the last sync's timestamps (they have one-second precision in places)."""
    import time
    time.sleep(1.1)


# K1: only books on synced shelves reach the device, and the shelf arrives as a collection.
def test_k1_first_sync_brings_the_shelf_and_nothing_else(kobo):
    device, _web, _shelf_id, shelf_uuid = kobo
    device.sync()
    assert set(device.books) == {_uuid(1), _uuid(3)}
    assert device.collections == {shelf_uuid: [_uuid(1), _uuid(3)]}


# K2: a book added to the shelf in the web app reaches the device at the next sync.
def test_k2_book_added_in_web_app_arrives(kobo):
    device, web, shelf_id, shelf_uuid = kobo
    device.sync()
    _later()
    resp = web.post(f"/api/v1/shelves/{shelf_id}/books", json={"book_ids": [5]})
    assert resp.status_code in (200, 201), resp.get_data(as_text=True)
    device.sync()
    assert _uuid(5) in device.books
    assert _uuid(5) in device.collections[shelf_uuid]


# Seen on a real Kobo: an edited title, description or cover never showed on it.
def test_an_edited_book_changes_on_the_kobo(kobo):
    from cps import calibre_db, kobo_sync_status
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    title = device.metadata[_uuid(1)]["Title"]
    others = {uuid: m for uuid, m in device.metadata.items() if uuid != _uuid(1)}
    book = calibre_db.get_book(1)
    before = book.last_modified
    try:
        book.title, book.last_modified = "Edited in CWA", datetime.now(timezone.utc)
        calibre_db.session.commit()
        kobo_sync_status.resend_books([1])
        device.states.clear()
        assert web.post("/api/v1/books/1/read", json={"read": True}).status_code == 200
        items = device.sync()
        # An entitlement would make the device drop the file it downloaded.
        assert not [i for i in items if "NewEntitlement" in i or "ChangedEntitlement" in i]
        assert device.states[_uuid(1)]["StatusInfo"]["Status"] == "Finished"
        assert device.metadata[_uuid(1)]["Title"] == "Edited in CWA"
        assert {uuid: m for uuid, m in device.metadata.items() if uuid != _uuid(1)} == others
        assert not [i for i in device.sync() if "ChangedProductMetadata" in i]
    finally:
        book = calibre_db.get_book(1)
        book.title, book.last_modified = title, before
        calibre_db.session.commit()


# K3: a book taken off the shelf in the web app leaves the device.
def test_k3_book_removed_in_web_app_leaves(kobo):
    device, web, shelf_id, shelf_uuid = kobo
    device.sync()
    _later()
    resp = web.delete(f"/api/v1/shelves/{shelf_id}/books/3")
    assert resp.status_code in (200, 204), resp.get_data(as_text=True)
    device.sync()
    assert _uuid(3) not in device.books
    assert device.collections[shelf_uuid] == [_uuid(1)]


# K4: a collection made on the device shows up as a shelf in the web app.
def test_k4_collection_made_on_kobo_becomes_a_shelf(kobo):
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    device.make_collection("From Kobo", [1])
    shelves = web.get("/api/v1/shelves").get_json()
    made = [s for s in shelves["items"] if s["name"] == "From Kobo"]
    assert len(made) == 1
    assert _shelf_books(web, made[0]["id"]) == [1]


# K5: the place a Kobo reports shows on the book page.
def test_k5_kobo_progress_shows_on_book_page(kobo):
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    device.read(1, 42)
    book = _book(web, 1)
    assert book["read_status"] == "in_progress"
    assert round(book["progress"]) == 42


# K7: finishing a book on the Kobo marks it read in the web app.
def test_k7_finished_on_kobo_is_read_in_web_app(kobo):
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    device.read(3, 100, status="Finished")
    assert _book(web, 3)["read_status"] == "finished"


# Deleting a book in CWA takes its ReadBook rows with it, but keeps the reading states: the stats
# count their minutes. A book that comes back (a restored library) must not get a second one.
@pytest.mark.parametrize("opened_with", ["kobo", "web app", "koreader"])
def test_a_book_that_comes_back_is_sent_once(kobo, opened_with):
    from cps import ub
    from cps.progress_syncing.protocols.kosync import update_book_read_status
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    device.read(1, 42)
    states = ub.session.query(ub.KoboReadingState).filter(ub.KoboReadingState.book_id == 1)
    user = ub.session.query(ub.User).filter(ub.User.name == READER).one()
    user_id = user.id
    ub.session.query(ub.ReadBook).filter(ub.ReadBook.book_id == 1).delete()
    ub.session.commit()
    if opened_with == "kobo":
        device.read(1, 50)
    elif opened_with == "web app":
        resp = web.post("/api/v1/books/1/read", json={"status": "in_progress"})
        assert resp.status_code < 300, resp.get_data(as_text=True)
    else:
        update_book_read_status(user, 1, 50.0)
        ub.session.commit()
    [state] = states.filter(ub.KoboReadingState.user_id == user_id).all()
    assert state.statistics.spent_reading_minutes == 12
    device.sync_token = None
    ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.user_id == user_id).delete()
    ub.session.commit()
    entries = [item[key] for item in device.sync() for key in ("NewEntitlement", "ChangedEntitlement") if key in item]
    assert [e["BookEntitlement"]["Id"] for e in entries].count(_uuid(1)) == 1


def test_a_second_reading_state_from_an_older_version_is_left_out(kobo):
    from cps import ub
    device, web, _shelf_id, _shelf_uuid = kobo
    device.read(1, 42)
    user_id = ub.session.query(ub.User).filter(ub.User.name == READER).one().id
    second = ub.KoboReadingState(user_id=user_id, book_id=1)
    second.current_bookmark, second.statistics = ub.KoboBookmark(), ub.KoboStatistics()
    ub.session.add(second)
    ub.session.commit()
    ub.session.expire_all()
    device.read(1, 50)
    items = device.sync()
    entries = [item[key] for item in items for key in ("NewEntitlement", "ChangedEntitlement") if key in item]
    [entry] = [e for e in entries if e["BookEntitlement"]["Id"] == _uuid(1)]
    assert entry["ReadingState"]["CurrentBookmark"]["ProgressPercent"] == 50, "the state a Kobo's place goes to"
    assert not [i for i in items if "ChangedReadingState" in i]


# A Kobo can't open a percentage without a place: it shows the cover and sends that back.
def test_opening_a_book_without_a_place_keeps_the_percentage(kobo):
    from cps import ub
    from cps.progress_syncing.protocols.kosync import update_book_read_status
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    device.read(1, 10)
    update_book_read_status(ub.session.query(ub.User).filter(ub.User.name == READER).one(), 1, 40.0)
    ub.session.commit()
    device.sync()
    place = device.states[_uuid(1)]["CurrentBookmark"]
    assert place["ProgressPercent"] == 40 and "Location" not in place
    assert "ContentSourceProgressPercent" not in place, "of the old place"
    device.read(1, 0)
    assert round(_book(web, 1)["progress"]) == 40
    device.read(1, 3)
    assert round(_book(web, 1)["progress"]) == 3, "read on from the start"
    device.read(1, 0)
    assert round(_book(web, 1)["progress"] or 0) == 0, "the Kobo had a place: this is the reader's wish"


# K9: a place saved in the web reader reaches the Kobo at its next sync.
def test_k9_web_reader_place_reaches_kobo(kobo):
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    _later()
    cfi = "epubcfi(/6/8!/4/2,/2/1:0,/2/1:12)"
    resp = web.put("/api/v1/books/1/reader/position", json={"format": "epub", "cfi": cfi, "fraction": 0.6})
    assert resp.status_code == 204, resp.get_data(as_text=True)
    device.sync()
    state = device.states.get(_uuid(1))
    assert state is not None, "the Kobo got no reading state for the book"
    assert round(state["CurrentBookmark"]["ProgressPercent"]) == 60


# Remove from My Books while the book is in a synced collection: it comes off the shelf
# (the collection is the shelf), so it stays gone everywhere until re-added in the web app.
def test_remove_from_my_books_takes_it_off_the_shelf(kobo):
    device, web, shelf_id, shelf_uuid = kobo
    device.sync()
    _later()
    device.remove_from_my_books(3)
    assert _shelf_books(web, shelf_id) == [1]
    device.sync()
    assert _uuid(3) not in device.books
    # Adding it back in the web app brings it back.
    _later()
    web.post(f"/api/v1/shelves/{shelf_id}/books", json={"book_ids": [3]})
    device.sync()
    assert _uuid(3) in device.books


# A second Kobo on the same account follows a removal made on the first.
def test_second_kobo_follows_a_removal(kobo, client):
    first, _web, _shelf_id, shelf_uuid = kobo
    second = VirtualKobo(client)
    first.sync()
    second.sync()
    _later()
    first.remove_from_my_books(3)
    second.sync()
    assert _uuid(3) not in second.books
    assert second.collections[shelf_uuid] == [_uuid(1)]


# Found with the virtual Kobo (22 Dec): a collection made on the device became a shelf with
# Sync to Kobo off, so in shelf-only mode the next sync deleted it from the device again.
# The maintainer chose to sync such shelves (one shelf, the same on every device).
def test_collection_made_on_kobo_stays_on_the_kobo_in_shelf_only_mode(kobo):
    from cps import ub
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    _later()
    tag_id = device.make_collection("From Kobo", [1])
    shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.uuid == tag_id).one()
    assert shelf.kobo_sync is True
    _later()
    device.sync()
    assert tag_id in device.collections  # still on the Kobo
    assert any(s["name"] == "From Kobo" and s["kobo_sync"] for s in web.get("/api/v1/shelves").get_json()["items"])


def _kobo_highlight(kobo_id, text, note=None):
    return {"id": kobo_id, "type": "highlight", "highlightedText": text, "noteText": note,
            "highlightColor": "yellow",
            "location": {"span": {"chapterFilename": "ch1.xhtml", "chapterProgress": 0.5,
                                  "chapterTitle": "Chapter 1", "startPath": "span#kobo\\.1\\.1",
                                  "endPath": "span#kobo\\.1\\.2"}}}


@pytest.fixture
def no_kobo_account(api_app, monkeypatch):
    from cps import config, ub
    from cps.progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
    monkeypatch.setattr(config, "config_kobo_proxy", False, raising=False)
    monkeypatch.setattr(config, "config_hardcover_annotations_sync", False, raising=False)
    ensure_reader_annotation_table(ub.session.get_bind())
    yield
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).delete()
    ub.session.commit()


def _highlights(web, book_id):
    resp = web.get(f"/api/v1/books/{book_id}/highlights")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return [(h["text"], h.get("note")) for h in resp.get_json()["items"]]


# E5: highlights and notes made on a Kobo with no Kobo account reach the book page, and a
# highlight deleted on the Kobo leaves it. CSRF stays on, as on a real server: the device
# sends no CSRF token, and flask-wtf used to answer its PATCH with 400.
def test_e5_kobo_highlights_reach_the_book_page(kobo, no_kobo_account, csrf_enabled):
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    resp = device.annotate(1, [_kobo_highlight("k1", "The Mouse only growled in reply."),
                               _kobo_highlight("k2", "I had not! cried the Mouse,", note="Kobo note")])
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert sorted(_highlights(web, 1)) == [("I had not! cried the Mouse,", "Kobo note"),
                                           ("The Mouse only growled in reply.", None)]
    resp = device.annotate(1, deleted=["k1"])
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _highlights(web, 1) == [("I had not! cried the Mouse,", "Kobo note")]


# On a real Kobo an empty list for a token CWA doesn't know wiped the highlights off the device.
def test_e5_a_device_with_an_unknown_token_is_asked_to_renew_it(kobo, no_kobo_account, csrf_enabled):
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    for token in ("not-a-cwa-token", None):
        if token is None:
            # A token CWA signed for a sync token that was since regenerated.
            token = device.access_token()
            from cps import ub
            ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.auth_token == TOKEN).update(
                {"auth_token": "regenerated-token"})
            ub.session.commit()
        resp = device.annotate(1, [_kobo_highlight("k9", "Not mine")], token=token)
        assert resp.status_code == 401, resp.get_data(as_text=True)
        resp = device.client.application.test_client().get(
            f"/api/v3/content/{_uuid(1)}/annotations", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401, resp.get_data(as_text=True)
    assert _highlights(web, 1) == []


# E5 on a real Kobo: after each PATCH, and for every book at each sync, firmware asks for
# the book's annotations and deletes any it had uploaded that the answer leaves out. An
# empty answer made the Kobo wipe its own highlights at the next sync.
def test_e5_the_kobo_gets_its_own_highlights_back(kobo, no_kobo_account, csrf_enabled):
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    sent = [_kobo_highlight("k1", "The Mouse only growled in reply."),
            _kobo_highlight("k2", "I had not! cried the Mouse,", note="Kobo note")]
    sent[0]["clientLastModifiedUtc"] = "2026-12-22T11:20:42Z"
    assert device.annotate(1, sent).status_code == 200
    answer = device.annotations(1)
    assert answer["nextPageOffsetToken"] is None
    assert sorted(answer["annotations"], key=lambda a: a["id"]) == sent

    assert device.annotate(1, deleted=["k1"]).status_code == 200
    assert [a["id"] for a in device.annotations(1)["annotations"]] == ["k2"]
    assert device.annotations(2)["annotations"] == []


# Issue 1838, on a real Kobo: without an ETag it fetches every book's highlights whenever it
# closes a book or syncs, and loses those it couldn't upload. With one it asks what changed.
def test_e5_the_kobo_only_fetches_highlights_that_changed(kobo, no_kobo_account, csrf_enabled, monkeypatch):
    from cps import ub
    from cps.progress_syncing import kobo_highlights
    device, _web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    other = "00000000-0000-4000-8000-000000000000"
    for book_id in (1, 2):
        assert device.annotations(book_id)["annotations"] == []
    device.etags[other] = device.etags[_uuid(1)]  # a book CWA doesn't have
    assert device.changed() == []

    assert device.annotate(1, [_kobo_highlight("k1", "The Mouse only growled in reply.")]).status_code == 200
    assert device.changed() == [_uuid(1)]
    device.annotations(1)
    assert device.changed() == []

    # Deleted here, also when it was the last one.
    row = ub.session.query(kobo_highlights.ReaderAnnotation).filter_by(source_id="k1").one()
    row.deleted = kobo_highlights._now()
    ub.session.commit()
    assert device.changed() == [_uuid(1)]
    device.annotations(1)
    assert device.changed() == []

    reader = ub.session.query(ub.User.id).filter(ub.User.name == READER).scalar()
    kobo_highlights.keep_unknown(reader, other, [_kobo_highlight("u1", "I had not!")], [])
    assert device.annotate(2, [_kobo_highlight("k2", "Alice")]).status_code == 200
    assert sorted(device.changed()) == sorted([_uuid(2), other])

    # A book that can't be read now, or a device CWA can't tell, changes nothing on the Kobo.
    assert device.changed(token="not-a-cwa-token") == []
    with monkeypatch.context() as patch:
        def away(*_args):
            raise OSError("the network folder is away")
        patch.setattr(kobo_highlights, "for_device", away)
        assert device.changed() == [other]
    kobo_highlights.keep_unknown(reader, other, [], ["u1"])
    assert device.changed() == [_uuid(2)]


# On a real Kobo any answer without the highlight deletes it, a 404 or 503 too.
def test_e5_a_book_cwa_does_not_have_keeps_its_highlights(kobo, no_kobo_account, csrf_enabled):
    from cps import calibre_db, ub
    device, web, _shelf_id, book_uuid = kobo[0], kobo[1], kobo[2], _uuid(1)
    device.sync()
    other = "00000000-0000-4000-8000-000000000000"
    path = f"/api/v3/content/{other}/annotations"
    headers = {"Authorization": f"Bearer {device.access_token()}"}
    client = device.client.application.test_client()

    def send(updated=(), deleted=()):
        resp = client.patch(path, headers=headers, json={"updatedAnnotations": list(updated),
                                                         "deletedAnnotationIds": list(deleted)})
        assert resp.status_code == 200, resp.get_data(as_text=True)

    def back():
        resp = client.get(path, headers=headers)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()["annotations"]

    assert back() == []
    sent = [_kobo_highlight("u1", "The Mouse only growled in reply."), _kobo_highlight("u2", "I had not!")]
    send(sent)
    assert back() == sent
    sent[0]["noteText"] = "Changed on the Kobo"
    send(sent[:1])
    send(deleted=["u2"])
    assert back() == sent[:1]
    assert _highlights(web, 1) == []

    # The book is added to CWA: its highlights are there, and still on the Kobo.
    book = calibre_db.get_book(1)
    try:
        book.uuid = other
        calibre_db.session.commit()
        assert back() == sent[:1]
        assert _highlights(web, 1) == [("The Mouse only growled in reply.", "Changed on the Kobo")]
        send(deleted=["u1"])
        assert back() == []
    finally:
        calibre_db.get_book(1).uuid = book_uuid
        calibre_db.session.commit()
    assert ub.session.execute(ub.text("SELECT count(*) FROM kobo_unknown_annotation")).scalar() == 0


def test_e5_a_book_deleted_in_cwa_keeps_its_highlights_on_the_kobo(kobo, no_kobo_account, csrf_enabled):
    from cps import calibre_db
    from cps.progress_syncing import kobo_highlights
    device, _web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    sent = [_kobo_highlight("d1", "The Mouse only growled in reply."), _kobo_highlight("d2", "Gone")]
    assert device.annotate(1, sent).status_code == 200
    assert device.annotate(1, deleted=["d2"]).status_code == 200
    book = calibre_db.get_book(1)
    kobo_highlights.book_deleted(book)
    user_id = kobo_highlights.ub.session.query(kobo_highlights.ReaderAnnotation.user_id).filter_by(
        source_id="d1").scalar()
    assert kobo_highlights.unknown_for_device(user_id, _uuid(1)) == sent[:1]
    kobo_highlights.adopt(user_id, book)
    assert device.annotations(1)["annotations"] == sent[:1]


def test_e5_changes_on_the_kobo_win_over_what_was_kept_while_the_book_was_away(kobo, no_kobo_account, csrf_enabled,
                                                                               monkeypatch):
    from cps import ub
    from cps.progress_syncing import kobo_highlights
    device = kobo[0]
    device.sync()
    reader = ub.session.query(ub.User.id).filter(ub.User.name == READER).scalar()
    kept = [_kobo_highlight("a1", "The Mouse only growled"), _kobo_highlight("a2", "Gone")]
    kobo_highlights.keep_unknown(reader, _uuid(1), kept, [])

    # While they can't be moved to the book, the Kobo still gets them, and keeps its changes.
    with monkeypatch.context() as patch:
        def locked(*_args, **_kwargs):
            raise RuntimeError("database is locked")
        patch.setattr(kobo_highlights, "adopt", locked)
        assert device.annotations(1)["annotations"] == kept
        assert device.annotate(1, deleted=["a2"]).status_code == 503

    changed = _kobo_highlight("a1", "The Mouse only growled", note="Written since")
    assert device.annotate(1, [changed], deleted=["a2"]).status_code == 200
    assert device.annotations(1)["annotations"] == [changed]


def test_a_kobo_highlight_is_placed_once_the_file_can_be_read(tmp_path):
    import json
    from pathlib import Path
    from cps.progress_syncing import kobo_highlights
    from cps.progress_syncing.models import ReaderAnnotation
    files = Path(__file__).resolve().parent.parent / "fixtures" / "positions"
    epub, kepub, away = (str(p) for p in (files / "alice-pg11.epub", files / "alice-pg11.kepub.epub",
                                          tmp_path / "away.kepub"))
    Path(away).write_bytes(b"")
    span = {"chapterFilename": ALICE, "startPath": "span#kobo\\.3\\.2", "startChar": 0,
            "endPath": "span#kobo\\.3\\.2", "endChar": 10}
    row = ReaderAnnotation(source="kobo", text="Indeed, sh", device_data=json.dumps({"location": {"span": span}}))
    assert not kobo_highlights.place([row], epub, away) and row.pos0 is None
    assert kobo_highlights.place([row], epub, kepub) and row.pos0 and row.cfi


def test_e5_a_failure_is_never_an_empty_list(kobo, no_kobo_account, csrf_enabled, monkeypatch):
    from cps import ub
    from cps.progress_syncing import kobo_highlights
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    token = device.access_token()
    assert device.annotate(1, [_kobo_highlight("k1", "Kept")]).status_code == 200
    reader = ub.session.query(ub.User).filter(ub.User.name == READER).one()
    reader.denied_tags = "Dystopia,Science Fiction"  # hides Dune, which is still on the device
    ub.session.commit()
    assert web.get("/api/v1/books/1").status_code == 404
    assert [a["id"] for a in device.annotations(1)["annotations"]] == ["k1"]
    assert device.annotate(1, [_kobo_highlight("k2", "Kept too")]).status_code == 200
    assert [a["id"] for a in device.annotations(1)["annotations"]] == ["k1", "k2"]

    def locked(*_args, **_kwargs):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(kobo_highlights, "store", locked)
    assert device.annotate(1, [_kobo_highlight("k3", "Not saved")], token=token).status_code == 503


# Highlights made in the web reader or KOReader, given to the Kobo's own reader. Book 1 is
# Alice in Wonderland for these: an EPUB and the KEPUB made from it.
ALICE = "OEBPS/8761230412384829988_11-h-3.htm.html"


@pytest.fixture
def alice(monkeypatch):
    from pathlib import Path
    from cps.progress_syncing import positions, web_reader
    files = Path(__file__).resolve().parent.parent / "fixtures" / "positions"
    paths = {"epub": str(files / "alice-pg11.epub"), "kepub": str(files / "alice-pg11.kepub.epub")}
    monkeypatch.setattr(web_reader, "library_epub_path", lambda _b: paths["epub"])
    monkeypatch.setattr(web_reader, "library_kepub_path", lambda _b: paths["kepub"])
    paths["place"] = positions.kobo_range_to_positions(
        paths["epub"], paths["kepub"], ALICE, "span#kobo\\.4\\.2", 0, "span#kobo\\.4\\.3", 18)
    return paths


def _elsewhere(**values):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    reader = ub.session.query(ub.User).filter(ub.User.name == values.pop("user", READER)).one()
    row = ReaderAnnotation(**{"user_id": reader.id, "book_id": 1, "kind": "highlight", "cfi": "",
                              "text": "I\u2019ll soon make you dry", "device": "Web reader", **values})
    ub.session.add(row)
    ub.session.commit()
    return row.id


def _row(row_id):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    ub.session.expire_all()
    return ub.session.get(ReaderAnnotation, row_id)


def test_highlights_made_elsewhere_reach_the_kobo(kobo, no_kobo_account, csrf_enabled, alice):
    device, _web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    place = alice["place"]
    _elsewhere(cfi=place["cfi"], color="green", chapter="Chapter III")
    _elsewhere(pos0=place["pos0"], pos1=place["pos1"], color="violet", note="From KOReader")
    assert device.annotate(1, [_kobo_highlight("k1", "Kobo line")]).status_code == 200
    own, web_made, koreader = device.annotations(1)["annotations"]
    assert own == _kobo_highlight("k1", "Kobo line")
    assert (web_made["type"], web_made["highlightColor"], web_made["highlightedText"]) == (
        "highlight", "#C6E09E", "I\u2019ll soon make you dry")
    span = web_made["location"]["span"]
    assert (span["chapterFilename"], span["startPath"], span["startChar"], span["endPath"], span["endChar"],
            span["chapterTitle"]) == (ALICE, "span#kobo\\.4\\.2", 0, "span#kobo\\.4\\.3", 18, "Chapter III")
    assert (koreader["type"], koreader["noteText"], koreader["highlightColor"]) == ("note", "From KOReader", "#E8AFCF")
    assert koreader["id"] != web_made["id"]
    # The ids and places last: the Kobo would delete and add them again at each sync otherwise.
    assert device.annotations(1)["annotations"] == [own, web_made, koreader]


def test_highlights_without_a_place_on_the_kobo_stay_off_it(kobo, no_kobo_account, csrf_enabled, alice):
    device, _web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    cfi = alice["place"]["cfi"]
    _elsewhere(cfi="epubcfi(/6/4!/4/2,/1:0,/1:99999)")  # not in this edition
    _elsewhere(format="PDF", format_cfi="page:12:340-385")
    _elsewhere(source="koreader_export", source_id="12", device_data="{}")
    _elsewhere(cfi=cfi, kind="bookmark")
    _elsewhere(cfi=cfi, user="admin")
    assert device.annotations(1)["annotations"] == []


def test_a_change_on_the_kobo_changes_the_original(kobo, no_kobo_account, csrf_enabled, alice):
    device, web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    row = _elsewhere(cfi=alice["place"]["cfi"], color="violet")
    sent = device.annotations(1)["annotations"][0]
    before = _row(row).updated
    # Sent back as it was: nothing changed, and violet stays violet though the Kobo shows pink.
    assert device.annotate(1, [sent]).status_code == 200
    assert (_row(row).color, _row(row).updated) == ("violet", before)
    assert device.annotate(1, [{**sent, "type": "note", "noteText": "Kobo note"}]).status_code == 200
    assert (_row(row).color, _row(row).note, _row(row).source) == ("violet", "Kobo note", "")
    assert _row(row).updated > before  # so KOReader hears of it
    assert device.annotate(1, [{**sent, "noteText": "Kobo note", "highlightColor": "#B2E1E8"}]).status_code == 200
    assert _row(row).color == "blue"
    assert _highlights(web, 1) == [("I\u2019ll soon make you dry", "Kobo note")]  # still one highlight

    assert device.annotate(1, deleted=[sent["id"]]).status_code == 200
    assert _row(row).deleted is not None and device.annotations(1)["annotations"] == []
    # An edit the Kobo made offline doesn't bring back one that was deleted.
    assert device.annotate(1, [{**sent, "noteText": "late"}]).status_code == 200
    assert device.annotations(1)["annotations"] == []


def test_a_missing_or_new_kepub(kobo, no_kobo_account, csrf_enabled, alice, monkeypatch, tmp_path):
    import shutil
    from cps.progress_syncing import positions, web_reader
    device, _web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    _elsewhere(cfi=alice["place"]["cfi"])
    sent = device.annotations(1)["annotations"]
    # Leaving it out would delete it from the Kobo.
    monkeypatch.setattr(web_reader, "library_kepub_path", lambda _b: None)
    assert len(sent) == 1 and device.annotations(1)["annotations"] == sent
    # Another file is looked at again, once.
    new = tmp_path / "new.kepub"
    shutil.copyfile(alice["kepub"], new)
    monkeypatch.setattr(web_reader, "library_kepub_path", lambda _b: str(new))
    looked = []
    real = positions.range_to_kobo
    monkeypatch.setattr(positions, "range_to_kobo", lambda *a: looked.append(1) or real(*a))
    assert device.annotations(1)["annotations"] == sent
    assert device.annotations(1)["annotations"] == sent
    assert looked == [1]


@pytest.mark.parametrize("broken", ["epub away", "epub", "kepub"])
def test_a_book_file_that_cant_be_read_for_a_while(kobo, no_kobo_account, csrf_enabled, alice, monkeypatch,
                                                    tmp_path, broken):
    import shutil
    from cps.progress_syncing import web_reader
    device, _web, _shelf_id, _shelf_uuid = kobo
    device.sync()
    _elsewhere(cfi=alice["place"]["cfi"])
    sent = device.annotations(1)["annotations"]
    assert len(sent) == 1
    # The KEPUB is new, so the place is worked out again, but a file can't be read.
    new, bad = tmp_path / "new.kepub", tmp_path / "bad"
    shutil.copyfile(alice["kepub"], new)
    bad.write_bytes(b"")
    epub_path = web_reader.library_epub_path
    monkeypatch.setattr(web_reader, "library_kepub_path", lambda _b: str(bad if broken == "kepub" else new))
    if broken != "kepub":
        monkeypatch.setattr(web_reader, "library_epub_path",
                            lambda _b: None if broken == "epub away" else str(bad))
    assert device.annotations(1)["annotations"] == sent
    _elsewhere(cfi=alice["place"]["cfi"])
    assert device.annotations(1)["annotations"] == sent
    # Once it can be read, the one made meanwhile gets its place too.
    monkeypatch.setattr(web_reader, "library_kepub_path", lambda _b: str(new))
    monkeypatch.setattr(web_reader, "library_epub_path", epub_path)
    assert len(device.annotations(1)["annotations"]) == 2
