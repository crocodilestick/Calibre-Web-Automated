# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Kobo sync of other people's public shelves (User.kobo_sync_public_shelves).

The shelf owner decides whether a public shelf syncs ("Sync with Kobo"); each reader opts
in to receiving such shelves. Runs real /kobo/<token>/v1/library/sync requests against the
seeded test library.
"""

from datetime import datetime, timedelta, timezone

import pytest

from conftest import PASSWORD, _add_user, login, user_id

pytestmark = pytest.mark.unit

FAN_TOKEN = "fan-kobo-token"


def _uuid(book_id):
    from cps import calibre_db, db
    return calibre_db.session.query(db.Books).filter(db.Books.id == book_id).one().uuid


@pytest.fixture
def kobo_env(api_app):
    """A reader ("fan") syncing only selected shelves with a Kobo token, and a public shelf
    owned by admin holding Dune (1) and Emma (3), marked for Kobo sync."""
    from cps import config, constants, ub, kobo_sync_status  # noqa: F401
    if "kobo" not in api_app.blueprints:
        pytest.skip("Kobo blueprint not available")
    saved = config.config_kobo_sync
    config.config_kobo_sync = True
    fan = _add_user(ub, "fan")
    fan.kobo_only_shelves_sync = 1
    token = ub.RemoteAuthToken()
    token.auth_token = FAN_TOKEN
    token.user_id = fan.id
    token.token_type = 1
    token.expiration = datetime.now() + timedelta(days=1)
    ub.session.add(token)
    admin_id = user_id(ub, "admin")
    shared = ub.Shelf(name="Shared", is_public=1, kobo_sync=True, user_id=admin_id)
    admin_own = ub.Shelf(name="Admin Kobo", is_public=0, kobo_sync=True, user_id=admin_id)
    ub.session.add_all([shared, admin_own])
    ub.session.commit()
    for order, book_id in enumerate([1, 3]):
        shared.books.append(ub.BookShelf(book_id=book_id, order=order))
    admin_own.books.append(ub.BookShelf(book_id=2, order=0))
    ub.session.commit()
    env = {"fan": fan.id, "shared": shared.id, "shared_uuid": shared.uuid, "admin_own": admin_own.id}
    yield env
    ub.session.rollback()
    for model, col in ((ub.KoboSyncedBooks, ub.KoboSyncedBooks.user_id), (ub.ArchivedBook, ub.ArchivedBook.user_id),
                       (ub.ShelfArchive, ub.ShelfArchive.user_id), (ub.RemoteAuthToken, ub.RemoteAuthToken.user_id),
                       (ub.KoboReadingState, ub.KoboReadingState.user_id)):
        ub.session.query(model).filter(col == fan.id).delete()
    ub.session.query(ub.ShelfArchive).filter(ub.ShelfArchive.uuid == env["shared_uuid"]).delete()
    ids = [env["shared"], env["admin_own"]]
    ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf.in_(ids)).delete()
    ub.session.query(ub.Shelf).filter(ub.Shelf.id.in_(ids)).delete()
    ub.session.query(ub.User).filter(ub.User.id == fan.id).delete()
    ub.session.commit()
    config.config_kobo_sync = saved


def _set_fan(**fields):
    from cps import ub
    fan = ub.session.query(ub.User).filter(ub.User.name == "fan").one()
    for key, value in fields.items():
        setattr(fan, key, value)
    ub.session.commit()
    return fan


def _opt_in(client, value=True):
    web = client.application.test_client()
    login(web, "fan", PASSWORD)
    resp = web.patch("/api/v1/auth/me", json={"kobo_sync_public_shelves": value})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["profile"]["kobo_sync_public_shelves"] is value


class Device:
    """A Kobo that keeps its sync token between syncs, like the real one."""

    def __init__(self, client):
        self.client = client
        self.token = None

    def sync(self):
        headers = {"x-kobo-synctoken": self.token} if self.token else {}
        results = []
        for _ in range(10):  # follow x-kobo-sync: continue
            resp = self.client.get(f"/kobo/{FAN_TOKEN}/v1/library/sync", headers=headers)
            assert resp.status_code == 200, resp.get_data(as_text=True)
            self.token = resp.headers.get("x-kobo-synctoken")
            headers = {"x-kobo-synctoken": self.token}
            results.extend(resp.get_json())
            if resp.headers.get("x-kobo-sync") != "continue":
                break
        return Result(results)


class Result:
    def __init__(self, items):
        self.items = items

    def entitlements(self):
        """{book uuid: IsRemoved} for every New/ChangedEntitlement."""
        out = {}
        for item in self.items:
            for key in ("NewEntitlement", "ChangedEntitlement"):
                if key in item:
                    ent = item[key]["BookEntitlement"]
                    out[ent["Id"]] = ent["IsRemoved"]
        return out

    def tags(self):
        """{tag id: [book uuids]} for every New/ChangedTag."""
        out = {}
        for item in self.items:
            for key in ("NewTag", "ChangedTag"):
                if key in item:
                    tag = item[key]["Tag"]
                    out[tag["Id"]] = [i["RevisionId"] for i in tag["Items"]]
        return out

    def deleted_tags(self):
        return {item["DeletedTag"]["Tag"]["Id"] for item in self.items if "DeletedTag" in item}


def _backdate_shelves():
    """Make every shelf look older than the device's last sync (tests run within a second)."""
    from cps import ub
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    for shelf in ub.session.query(ub.Shelf).all():
        shelf.last_modified = old
    for book_shelf in ub.session.query(ub.BookShelf).all():
        book_shelf.date_added = old
    ub.session.commit()


def test_off_by_default(client, kobo_env):
    from cps import ub
    fan = ub.session.query(ub.User).filter(ub.User.id == kobo_env["fan"]).one()
    assert not fan.kobo_sync_public_shelves
    result = Device(client).sync()
    assert result.entitlements() == {}
    assert kobo_env["shared_uuid"] not in result.tags()


def test_opted_in_reader_gets_public_shelf_and_keeps_it(client, kobo_env):
    _opt_in(client)
    device = Device(client)
    first = device.sync()
    assert first.entitlements() == {_uuid(1): False, _uuid(3): False}
    assert sorted(first.tags()[kobo_env["shared_uuid"]]) == sorted([_uuid(1), _uuid(3)])
    # Another user's private shelf never syncs, even when marked for Kobo.
    assert len(first.tags()) == 1
    # The second sync must not take the books off again (the original patch left public
    # shelves out of the removal check, so they vanished at the next sync).
    second = device.sync()
    assert second.entitlements() == {}


def test_public_shelf_needs_owners_kobo_flag(client, kobo_env):
    from cps import ub
    ub.session.query(ub.Shelf).filter(ub.Shelf.id == kobo_env["shared"]).update({"kobo_sync": False})
    ub.session.commit()
    _opt_in(client)
    result = Device(client).sync()
    assert result.entitlements() == {}
    assert result.tags() == {}


def test_books_shelved_long_ago_arrive_after_opting_in(client, kobo_env):
    _backdate_shelves()
    device = Device(client)
    device.sync()
    _opt_in(client)
    result = device.sync()
    assert result.entitlements() == {_uuid(1): False, _uuid(3): False}
    assert kobo_env["shared_uuid"] in result.tags()


def test_book_taken_off_public_shelf_leaves_device(client, kobo_env):
    from cps import ub
    _opt_in(client)
    device = Device(client)
    device.sync()
    ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == kobo_env["shared"],
                                          ub.BookShelf.book_id == 3).delete()
    ub.session.query(ub.Shelf).filter(ub.Shelf.id == kobo_env["shared"]).update(
        {"last_modified": datetime.now(timezone.utc) + timedelta(seconds=5)})
    ub.session.commit()
    result = device.sync()
    assert result.entitlements() == {_uuid(3): True}
    assert result.tags()[kobo_env["shared_uuid"]] == [_uuid(1)]


def test_opting_out_removes_shelf_and_books(client, kobo_env):
    _opt_in(client)
    device = Device(client)
    device.sync()
    _opt_in(client, False)
    result = device.sync()
    assert result.entitlements() == {_uuid(1): True, _uuid(3): True}
    assert kobo_env["shared_uuid"] in result.deleted_tags()


def test_owner_making_shelf_private_removes_it(api_app, client, kobo_env):
    _opt_in(client)
    device = Device(client)
    device.sync()
    owner = api_app.test_client()
    login(owner, "admin")
    resp = owner.patch(f"/api/v1/shelves/{kobo_env['shared']}", json={"is_public": False})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    result = device.sync()
    assert kobo_env["shared_uuid"] in result.deleted_tags()
    assert result.entitlements() == {_uuid(1): True, _uuid(3): True}


def test_owner_deleting_shelf_removes_it(api_app, client, kobo_env):
    _opt_in(client)
    device = Device(client)
    device.sync()
    owner = api_app.test_client()
    login(owner, "admin")
    assert owner.delete(f"/api/v1/shelves/{kobo_env['shared']}").status_code == 204
    result = device.sync()
    assert kobo_env["shared_uuid"] in result.deleted_tags()


def test_device_removal_archives_when_archived_view_is_on(client, kobo_env):
    from cps import ub
    _opt_in(client)
    device = Device(client)
    device.sync()
    assert client.delete(f"/kobo/{FAN_TOKEN}/v1/library/{_uuid(1)}").status_code == 204
    archived = ub.session.query(ub.ArchivedBook).filter(ub.ArchivedBook.user_id == kobo_env["fan"],
                                                        ub.ArchivedBook.book_id == 1).one()
    assert archived.is_archived
    # Sent back once as removed, then left alone.
    assert device.sync().entitlements() == {_uuid(1): True}
    assert device.sync().entitlements() == {}


def test_device_removal_without_archived_view_does_not_bounce(client, kobo_env):
    from cps import constants, ub
    fan = _set_fan()
    fan.sidebar_view = fan.sidebar_view & ~constants.SIDEBAR_ARCHIVED
    ub.session.commit()
    _opt_in(client)
    device = Device(client)
    device.sync()
    assert client.delete(f"/kobo/{FAN_TOKEN}/v1/library/{_uuid(1)}").status_code == 204
    assert not ub.session.query(ub.ArchivedBook).filter(ub.ArchivedBook.user_id == kobo_env["fan"]).count()
    assert device.sync().entitlements() == {}


def test_device_removal_in_whole_library_mode_does_not_bounce(client, kobo_env):
    """Every book syncs and the reader hides the Archived view."""
    from cps import constants, ub
    fan = _set_fan(kobo_only_shelves_sync=0)
    fan.sidebar_view = fan.sidebar_view & ~constants.SIDEBAR_ARCHIVED
    ub.session.commit()
    device = Device(client)
    assert _uuid(1) in device.sync().entitlements()
    assert client.delete(f"/kobo/{FAN_TOKEN}/v1/library/{_uuid(1)}").status_code == 204
    assert device.sync().entitlements() == {}
    assert not ub.session.query(ub.ArchivedBook).filter(ub.ArchivedBook.user_id == kobo_env["fan"]).count()
    # "Resend to Kobo" and an edit both clear the mark, and bring it back.
    ub.session.query(ub.KoboSyncedBooks).filter_by(user_id=kobo_env["fan"], book_id=1).delete()
    ub.session.commit()
    assert device.sync().entitlements() == {_uuid(1): False}


def test_device_removal_of_the_only_book_does_not_bounce(client, kobo_env):
    """With no book marked as synced, the next sync starts over and sends everything."""
    from cps import ub
    shelf = ub.Shelf(name="Fan Kobo", is_public=0, kobo_sync=True, user_id=kobo_env["fan"])
    ub.session.add(shelf)
    ub.session.commit()
    shelf.books.append(ub.BookShelf(book_id=1, order=0))
    ub.session.commit()
    shelf_id = shelf.id
    try:
        device = Device(client)
        assert device.sync().entitlements() == {_uuid(1): False}
        assert client.delete(f"/kobo/{FAN_TOKEN}/v1/library/{_uuid(1)}").status_code == 204
        assert device.sync().entitlements() == {}
    finally:
        ub.session.rollback()
        ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelf_id).delete()
        ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf_id).delete()
        ub.session.commit()


def test_restricted_books_left_out_of_collection(client, kobo_env):
    _set_fan(denied_tags="Classic")  # Emma
    _opt_in(client)
    result = Device(client).sync()
    assert result.entitlements() == {_uuid(1): False}
    assert result.tags()[kobo_env["shared_uuid"]] == [_uuid(1)]


def test_device_cannot_edit_public_shelf_without_role(client, kobo_env):
    from cps import ub
    _opt_in(client)
    Device(client).sync()
    body = {"Items": [{"Type": "ProductRevisionTagItem", "RevisionId": _uuid(1)}]}
    resp = client.post(f"/kobo/{FAN_TOKEN}/v1/library/tags/{kobo_env['shared_uuid']}/items/delete", json=body)
    assert resp.status_code == 401
    # Deleting the collection on the device leaves the shelf alone for everyone else.
    assert client.delete(f"/kobo/{FAN_TOKEN}/v1/library/tags/{kobo_env['shared_uuid']}").status_code == 200
    shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.id == kobo_env["shared"]).one()
    assert shelf.books.count() == 2


def test_switching_to_shelf_sync_keeps_public_shelf_books(client, kobo_env):
    from cps import kobo_sync_status, ub
    _set_fan(kobo_only_shelves_sync=0)
    _opt_in(client)
    device = Device(client)
    device.sync()  # whole library: every book is on the device
    kobo_sync_status.update_on_sync_shelfs(kobo_env["fan"])
    archived = {a.book_id for a in ub.session.query(ub.ArchivedBook).filter(
        ub.ArchivedBook.user_id == kobo_env["fan"], ub.ArchivedBook.is_archived == True)}  # noqa: E712
    assert archived == set()  # hiding a book is the reader's own choice
    _set_fan(kobo_only_shelves_sync=1)
    # The books on no synced shelf leave the device (4 is PDF only, so it never synced).
    assert device.sync().entitlements() == {_uuid(2): True, _uuid(5): True}


def test_admin_api_exposes_and_sets_the_option(client, kobo_env):
    login(client, "admin")
    resp = client.patch(f"/api/v1/admin/users/{kobo_env['fan']}", json={"kobo_sync_public_shelves": True})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["kobo_sync_public_shelves"] is True
    resp = client.patch(f"/api/v1/admin/users/{kobo_env['fan']}", json={"kobo_sync_public_shelves": "yes"})
    assert resp.status_code == 400


def test_removing_from_own_collection_stamps_shelf(client, kobo_env):
    """The Kobo's "remove from collection" takes the book off the reader's own shelf and marks
    the shelf changed (a bulk delete skips the onupdate hook, so it used to stay unchanged)."""
    from cps import ub
    shelf = ub.Shelf(name="Fan Kobo", is_public=0, kobo_sync=True, user_id=kobo_env["fan"])
    ub.session.add(shelf)
    ub.session.commit()
    shelf.books.append(ub.BookShelf(book_id=1, order=0))
    ub.session.commit()  # the before_flush hook stamps the shelf here, so backdate it after
    shelf.last_modified = datetime(2020, 1, 1)
    ub.session.commit()
    try:
        body = {"Items": [{"Type": "ProductRevisionTagItem", "RevisionId": _uuid(1)}]}
        resp = client.post(f"/kobo/{FAN_TOKEN}/v1/library/tags/{shelf.uuid}/items/delete", json=body)
        assert resp.status_code == 200
        ub.session.expire_all()
        shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.name == "Fan Kobo").one()
        assert shelf.books.count() == 0
        assert shelf.last_modified.replace(tzinfo=None) > datetime(2020, 1, 2)
    finally:
        ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelf.id).delete()
        ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf.id).delete()
        ub.session.commit()


def test_removal_on_one_kobo_reaches_the_other(client, kobo_env):
    """End to end: two Kobos on the same account sync a shelf, one takes a book out of the
    collection, and the other's next sync gets the smaller collection."""
    from cps import ub
    shelf = ub.Shelf(name="Fan Kobo", is_public=0, kobo_sync=True, user_id=kobo_env["fan"])
    ub.session.add(shelf)
    ub.session.commit()
    for order, book_id in enumerate([1, 3]):
        shelf.books.append(ub.BookShelf(book_id=book_id, order=order))
    ub.session.commit()
    shelf_id, shelf_uuid = shelf.id, shelf.uuid
    try:
        _backdate_shelves()
        first, second = Device(client), Device(client)
        assert first.sync().tags()[shelf_uuid] == [_uuid(1), _uuid(3)]
        assert second.sync().tags()[shelf_uuid] == [_uuid(1), _uuid(3)]

        body = {"Items": [{"Type": "ProductRevisionTagItem", "RevisionId": _uuid(1)}]}
        resp = client.post(f"/kobo/{FAN_TOKEN}/v1/library/tags/{shelf_uuid}/items/delete", json=body)
        assert resp.status_code == 200

        assert second.sync().tags()[shelf_uuid] == [_uuid(3)]
    finally:
        ub.session.rollback()
        ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelf_id).delete()
        ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf_id).delete()
        ub.session.commit()
