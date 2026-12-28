# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/books/bulk: one action over many books, with a result per book."""

import pytest

from conftest import login, user_id
from test_api_actions import clean_state, mail, worker  # noqa: F401  (fixtures)
from test_api_edit import editor, scratch_book  # noqa: F401  (fixtures)

URL = "/api/v1/books/bulk"


def _bulk(client, action, book_ids, **extra):
    return client.post(URL, json=dict(action=action, book_ids=book_ids, **extra))


@pytest.mark.unit
class TestValidation:
    def test_unauthenticated(self, client):
        assert _bulk(client, "read", [1]).status_code == 401

    @pytest.mark.parametrize("body,code", [
        ({"action": "explode", "book_ids": [1]}, "invalid_action"),
        ({"action": "read", "book_ids": []}, "invalid_book_ids"),
        ({"action": "read", "book_ids": ["1"]}, "invalid_book_ids"),
        ({"action": "read", "book_ids": [True]}, "invalid_book_ids"),
        ({"action": "read", "book_ids": list(range(1, 502))}, "invalid_book_ids"),
    ])
    def test_bad_bodies(self, admin_client, body, code):
        resp = admin_client.post(URL, json=body)
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == code

    def test_not_json(self, admin_client):
        assert admin_client.post(URL, data="x").status_code == 400


@pytest.mark.unit
class TestReadArchive:
    def test_read_then_unread(self, reader_client, clean_state):
        resp = _bulk(reader_client, "read", [1, 2, 2, 5, 999])
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["ok"] == [1, 2]
        assert sorted(f["id"] for f in body["failed"]) == [5, 999]  # 5 is hidden by the tag filter
        assert all(f["code"] == "not_found" for f in body["failed"])
        assert reader_client.get("/api/v1/books/1").get_json()["read_status"] == "finished"
        assert _bulk(reader_client, "unread", [1, 2]).get_json()["ok"] == [1, 2]
        assert reader_client.get("/api/v1/books/2").get_json()["read_status"] == "unread"

    def test_archive_is_idempotent(self, reader_client, clean_state):
        from cps import ub
        uid = user_id(ub, "reader")

        def archived(book_id):
            row = ub.session.query(ub.ArchivedBook).filter_by(user_id=uid, book_id=book_id).first()
            return bool(row and row.is_archived)

        assert _bulk(reader_client, "archive", [1, 3]).get_json()["ok"] == [1, 3]
        assert archived(1) and archived(3)
        # Archiving again must not toggle back.
        assert _bulk(reader_client, "archive", [1]).get_json()["ok"] == [1]
        assert archived(1)
        assert _bulk(reader_client, "unarchive", [1, 3]).get_json()["ok"] == [1, 3]
        assert not archived(1) and not archived(3)


@pytest.mark.unit
class TestShelves:
    def test_add_and_remove(self, admin_client, shelves):
        sid = shelves["private"]
        resp = _bulk(admin_client, "add_to_shelf", [1, 4, 999], shelf_id=sid)
        assert resp.status_code == 200
        body = resp.get_json()
        assert sorted(body["ok"]) == [1, 4]  # 1 was already there
        assert [f["id"] for f in body["failed"]] == [999]
        resp = _bulk(admin_client, "remove_from_shelf", [4, 3, 5], shelf_id=sid)
        body = resp.get_json()
        assert sorted(body["ok"]) == [3, 4]
        assert [f["id"] for f in body["failed"]] == [5]
        from cps import ub
        left = {r.book_id for r in ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == sid)}
        assert left == {1, 2}

    def test_shelf_errors(self, admin_client, reader_client, shelves):
        assert _bulk(admin_client, "add_to_shelf", [1]).status_code == 400
        assert _bulk(admin_client, "add_to_shelf", [1], shelf_id=99999).status_code == 404

    def test_foreign_shelf(self, client, shelves):
        login(client, "reader")
        # reader can't see admin's private shelf, and can't edit the public one.
        assert _bulk(client, "add_to_shelf", [1], shelf_id=shelves["private"]).status_code == 404
        assert _bulk(client, "add_to_shelf", [1], shelf_id=shelves["public"]).status_code == 403


@pytest.mark.unit
class TestDelete:
    def test_reader_forbidden(self, reader_client):
        resp = _bulk(reader_client, "delete", [1])
        assert resp.status_code == 403

    def test_delete(self, client, editor, scratch_book):
        login(client, editor)
        resp = _bulk(client, "delete", [scratch_book, 5])
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["ok"] == [scratch_book]
        assert body["failed"] == [{"id": 5, "code": "not_found", "message": "Book not found"}]
        assert client.get("/api/v1/books/{}".format(scratch_book)).status_code == 404


@pytest.mark.unit
class TestSend:
    def test_send(self, admin_client, mail, clean_state):
        resp = _bulk(admin_client, "send", [1, 2, 4], format="pdf")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["ok"] == [1, 2, 4]
        # Dune has only EPUB; Dune Messiah and Der Process get the preferred PDF.
        assert mail.logged == [(1, "Epub"), (2, "Pdf"), (4, "Pdf")]
        assert len(list(mail.worker.tasks)) == 6  # one task per book and address

    def test_send_to_chosen_addresses(self, admin_client, mail, clean_state):
        # #722: the series dialog sends to the addresses picked, like the one-book send
        resp = _bulk(admin_client, "send", [1, 2], email="extra@kindle.com")
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["ok"] == [1, 2]
        assert len(list(mail.worker.tasks)) == 2  # one task per book, one address
        assert _bulk(admin_client, "send", [1], email="not an address").status_code == 400
        assert _bulk(admin_client, "send", [1], email=5).status_code == 400

    def test_mail_not_configured(self, admin_client, api_app, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "get_mail_server_configured", lambda: False)
        resp = _bulk(admin_client, "send", [1])
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "mail_not_configured"


class TestKoboResend:
    def test_marks_synced_rows_and_touches_books(self, admin_client, api_app):
        """#216: books marked as synced go out again on the next Kobo sync."""
        from cps import calibre_db, config, db, ub
        admin = user_id(ub, "admin")
        saved = config.config_kobo_sync
        config.config_kobo_sync = False
        try:
            assert _bulk(admin_client, "kobo_resend", [1]).status_code == 400
            config.config_kobo_sync = True
            ub.session.add(ub.KoboSyncedBooks(user_id=admin, book_id=1))
            ub.session.add(ub.KoboSyncedBooks(user_id=admin, book_id=2))
            ub.session.commit()
            before = calibre_db.session.query(db.Books.last_modified).filter(db.Books.id == 1).scalar()
            resp = _bulk(admin_client, "kobo_resend", [1, 999999])
            assert resp.status_code == 200, resp.get_data(as_text=True)
            body = resp.get_json()
            assert body["ok"] == [1] and body["failed"][0]["id"] == 999999
            ub.session.expire_all()
            rows = {r.book_id: r.resend for r in ub.session.query(ub.KoboSyncedBooks).filter_by(user_id=admin)}
            assert rows == {1: True, 2: False}
            after = calibre_db.session.query(db.Books.last_modified).filter(db.Books.id == 1).scalar()
            assert after != before
        finally:
            config.config_kobo_sync = saved
            ub.session.query(ub.KoboSyncedBooks).filter_by(user_id=admin).delete()
            ub.session.commit()
