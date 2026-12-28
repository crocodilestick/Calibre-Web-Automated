# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1 book actions: read status, archive, send to eReader, convert, tasks.

The worker thread is replaced by an unstarted instance so queued tasks are only
recorded, never run: no mail is sent and no converter is started.
"""

import os
import threading
import uuid
from types import SimpleNamespace

import pytest

from conftest import _add_user, login, user_id


@pytest.fixture
def worker(api_app, monkeypatch):
    from cps.services import worker as w
    fake = w.WorkerThread.__new__(w.WorkerThread)
    fake.dequeued = []
    fake.doLock = threading.Lock()
    fake.queue = w.ImprovedQueue()
    fake.num = 0
    monkeypatch.setattr(w.WorkerThread, "_instance", fake)
    return fake


@pytest.fixture
def mail(api_app, monkeypatch, worker):
    """Mail server "configured", admin has two eReader addresses, activity logging recorded."""
    from cps import config, ub
    import cps.web
    monkeypatch.setattr(config, "get_mail_server_configured", lambda: True)
    logged = []
    monkeypatch.setattr(cps.web, "log_email_activity", lambda book_id, fmt: logged.append((book_id, fmt)))
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    saved = admin.kindle_mail, admin.allow_additional_ereader_emails
    admin.kindle_mail = "kindle@example.com, kobo@example.com"
    ub.session.commit()
    yield SimpleNamespace(logged=logged, worker=worker)
    admin.kindle_mail, admin.allow_additional_ereader_emails = saved
    ub.session.commit()


@pytest.fixture
def clean_state(api_app):
    """Drop every read/archive/kobo row the tests create."""
    from cps import ub
    yield
    # Bookmarks and statistics first: a bulk delete of the reading states skips the ORM
    # cascade, and SQLite hands the freed state ids to the next test's states, which
    # would then inherit these rows (the Kobo got an empty bookmark in K9).
    for model in (ub.KoboBookmark, ub.KoboStatistics, ub.ReadBook, ub.ArchivedBook, ub.KoboReadingState,
                  ub.KoboSyncedBooks, ub.Downloads):
        ub.session.query(model).delete()
    ub.session.commit()


def _ensure_user(name, role, denied_tags=""):
    from cps import ub
    if not ub.session.query(ub.User).filter(ub.User.name == name).first():
        _add_user(ub, name, denied_tags=denied_tags, role=role)


@pytest.fixture
def editor_client(client):
    from cps import constants
    _ensure_user("editor", constants.ROLE_EDIT | constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER, "Private")
    login(client, "editor")
    return client


@pytest.fixture
def nodownload_client(client):
    from cps import constants
    _ensure_user("nodownload", constants.ROLE_VIEWER)
    login(client, "nodownload")
    return client


def _book_file(book_id, fmt):
    from cps import config, calibre_db
    book = calibre_db.get_book(book_id)
    data = next(d for d in book.data if d.format == fmt)
    folder = os.path.join(config.get_book_path(), book.path)
    return folder, os.path.join(folder, data.name + "." + fmt.lower())


@pytest.mark.unit
class TestUnauthenticated:
    @pytest.mark.parametrize("method, url", [
        ("post", "/api/v1/books/1/read"),
        ("post", "/api/v1/books/1/archive"),
        ("get", "/api/v1/ereaders"),
        ("post", "/api/v1/books/1/send"),
        ("post", "/api/v1/books/1/convert"),
        ("get", "/api/v1/tasks"),
    ])
    def test_401(self, client, method, url):
        resp = getattr(client, method)(url, json={})
        assert resp.status_code == 401
        assert resp.get_json()["error"]["code"] == "unauthorized"


@pytest.mark.unit
class TestReadStatus:
    def test_toggle_round_trip(self, admin_client, clean_state):
        from cps import ub
        first = admin_client.post("/api/v1/books/1/read")
        assert first.status_code == 200, first.get_data(as_text=True)
        assert first.get_json() == {"id": 1, "read_status": "finished", "read": True}
        # Same side effect as the classic toggle: a Kobo reading state for sync.
        assert ub.session.query(ub.KoboReadingState).filter_by(book_id=1, user_id=user_id(ub, "admin")).count() == 1
        assert admin_client.get("/api/v1/books/1").get_json()["read_status"] == "finished"
        second = admin_client.post("/api/v1/books/1/read", json={})
        assert second.get_json()["read_status"] == "unread"

    @pytest.mark.parametrize("status", ["in_progress", "finished", "unread"])
    def test_explicit_status(self, admin_client, clean_state, status):
        resp = admin_client.post("/api/v1/books/2/read", json={"status": status})
        assert resp.status_code == 200
        assert resp.get_json()["read_status"] == status
        assert admin_client.get("/api/v1/books/2").get_json()["read_status"] == status

    def test_explicit_is_idempotent(self, admin_client, clean_state):
        for __ in range(2):
            assert admin_client.post("/api/v1/books/3/read", json={"status": "finished"}) \
                .get_json()["read_status"] == "finished"

    def test_invalid_status(self, admin_client):
        resp = admin_client.post("/api/v1/books/1/read", json={"status": "maybe"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_request"

    def test_hidden_book_404(self, reader_client, clean_state):
        assert reader_client.post("/api/v1/books/5/read").status_code == 404
        assert reader_client.post("/api/v1/books/1/read").status_code == 200

    def test_missing_book_404(self, admin_client):
        assert admin_client.post("/api/v1/books/999/read").status_code == 404

    def test_per_user(self, api_app, reader_client, clean_state):
        reader_client.post("/api/v1/books/1/read", json={"status": "finished"})
        admin = api_app.test_client()
        login(admin, "admin")
        assert admin.get("/api/v1/books/1").get_json()["read_status"] == "unread"


@pytest.mark.unit
class TestArchive:
    def test_toggle_round_trip(self, admin_client, clean_state):
        resp = admin_client.post("/api/v1/books/1/archive")
        assert resp.status_code == 200
        assert resp.get_json() == {"id": 1, "archived": True}
        assert admin_client.get("/api/v1/books/1").get_json()["archived"] is True
        assert admin_client.post("/api/v1/books/1/archive").get_json()["archived"] is False
        assert admin_client.get("/api/v1/books/1").get_json()["archived"] is False

    def test_explicit(self, admin_client, clean_state):
        assert admin_client.post("/api/v1/books/2/archive", json={"archived": False}).get_json()["archived"] is False
        assert admin_client.post("/api/v1/books/2/archive", json={"archived": True}).get_json()["archived"] is True
        assert admin_client.post("/api/v1/books/2/archive", json={"archived": True}).get_json()["archived"] is True
        assert admin_client.post("/api/v1/books/2/archive", json={"archived": False}).get_json()["archived"] is False

    def test_the_kobo_hears_of_it(self, admin_client, clean_state):
        from cps import ub
        admin = user_id(ub, "admin")
        ub.session.add(ub.KoboSyncedBooks(user_id=admin, book_id=3))
        ub.session.commit()
        admin_client.post("/api/v1/books/3/archive", json={"archived": True})
        ub.session.expire_all()
        synced = ub.session.query(ub.KoboSyncedBooks).filter_by(user_id=admin, book_id=3)
        assert synced.one().resend is True  # still on the device, until a sync takes it off
        admin_client.post("/api/v1/books/3/archive", json={"archived": False})
        assert synced.count() == 0

    def test_invalid_body(self, admin_client):
        assert admin_client.post("/api/v1/books/1/archive", json={"archived": "yes"}).status_code == 400

    def test_hidden_book_404(self, reader_client, clean_state):
        assert reader_client.post("/api/v1/books/5/archive").status_code == 404


@pytest.mark.unit
class TestEreaders:
    def test_addresses(self, admin_client, mail):
        data = admin_client.get("/api/v1/ereaders").get_json()
        assert data["emails"] == ["kindle@example.com", "kobo@example.com"]
        assert data["mail_configured"] is True
        assert data["can_send"] is True
        assert data["allow_additional_emails"] is True
        assert "formats" not in data

    def test_book_formats(self, admin_client, mail):
        data = admin_client.get("/api/v1/ereaders?book_id=2").get_json()
        assert [(f["format"], f["convert"]) for f in data["formats"]] == [("Epub", 0), ("Pdf", 0)]

    def test_hidden_book_404(self, reader_client):
        assert reader_client.get("/api/v1/ereaders?book_id=5").status_code == 404

    def test_no_addresses(self, reader_client):
        data = reader_client.get("/api/v1/ereaders").get_json()
        assert data["emails"] == []


@pytest.mark.unit
class TestSend:
    def test_send_to_own_addresses(self, admin_client, mail, clean_state):
        resp = admin_client.post("/api/v1/books/1/send", json={"format": "epub"})
        assert resp.status_code == 202, resp.get_data(as_text=True)
        data = resp.get_json()
        assert data["queued"] is True
        assert data["format"] == "Epub" and data["convert"] == 0
        assert data["recipients"] == ["kindle@example.com", "kobo@example.com"]
        assert len(data["tasks"]) == 2 and all(t["task_id"] for t in data["tasks"])
        # each task names its address, so a send to two addresses reads as two rows
        assert sorted(t["recipient"] for t in data["tasks"]) == ["kindle@example.com", "kobo@example.com"]
        queued = mail.worker.queue.to_list()
        assert [q.task.recipient for q in queued] == ["kindle@example.com", "kobo@example.com"]
        assert all(q.user == "admin" for q in queued)
        assert mail.logged == [(1, "Epub")]
        from cps import ub
        assert ub.session.query(ub.Downloads).filter_by(book_id=1, user_id=user_id(ub, "admin")).count() == 1

    def test_send_to_chosen_address(self, admin_client, mail, clean_state):
        resp = admin_client.post("/api/v1/books/2/send", json={"format": "pdf", "email": ["other@example.com"]})
        assert resp.status_code == 202
        assert [q.task.recipient for q in mail.worker.queue.to_list()] == ["other@example.com"]

    def test_additional_addresses_disabled(self, admin_client, mail):
        from cps import ub
        admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
        admin.allow_additional_ereader_emails = False
        ub.session.commit()
        resp = admin_client.post("/api/v1/books/1/send", json={"format": "epub", "email": "other@example.com"})
        assert resp.status_code == 403
        ok = admin_client.post("/api/v1/books/1/send", json={"format": "epub", "email": "kobo@example.com"})
        assert ok.status_code == 202

    def test_invalid_email(self, admin_client, mail):
        resp = admin_client.post("/api/v1/books/1/send", json={"format": "epub", "email": "not an address"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_email"

    def test_format_not_available(self, admin_client, mail):
        resp = admin_client.post("/api/v1/books/1/send", json={"format": "pdf"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "format_not_available"
        assert mail.worker.queue.to_list() == []

    def test_mail_not_configured(self, admin_client, worker):
        resp = admin_client.post("/api/v1/books/1/send", json={"format": "epub"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "mail_not_configured"

    def test_no_ereader_email(self, reader_client, mail):
        resp = reader_client.post("/api/v1/books/1/send", json={"format": "epub"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "no_ereader_email"

    def test_requires_download_role(self, nodownload_client, mail):
        resp = nodownload_client.post("/api/v1/books/1/send", json={"format": "epub"})
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "forbidden"

    def test_hidden_book_404(self, reader_client, mail):
        assert reader_client.post("/api/v1/books/5/send", json={"format": "epub"}).status_code == 404


@pytest.mark.unit
class TestConvert:
    def test_queues_conversion(self, admin_client, worker):
        folder, path = _book_file(1, "EPUB")
        os.makedirs(folder, exist_ok=True)
        open(path, "wb").close()
        try:
            resp = admin_client.post("/api/v1/books/1/convert", json={"from": "epub", "to": "mobi"})
        finally:
            os.remove(path)
        assert resp.status_code == 202, resp.get_data(as_text=True)
        data = resp.get_json()
        queued = worker.queue.to_list()
        assert len(queued) == 1
        assert data["task_id"] == str(queued[0].task.id)
        assert (data["from"], data["to"]) == ("EPUB", "MOBI")
        assert queued[0].task.settings["new_book_format"] == "MOBI"

    def test_missing_file(self, admin_client, worker):
        resp = admin_client.post("/api/v1/books/3/convert", json={"from": "EPUB", "to": "MOBI"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "convert_failed"
        assert worker.queue.to_list() == []

    def test_missing_formats(self, admin_client, worker):
        assert admin_client.post("/api/v1/books/1/convert", json={"from": "EPUB"}).status_code == 400

    def test_requires_edit_role(self, reader_client, worker):
        resp = reader_client.post("/api/v1/books/1/convert", json={"from": "EPUB", "to": "MOBI"})
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "forbidden"

    def test_hidden_book_404(self, editor_client, worker):
        resp = editor_client.post("/api/v1/books/5/convert", json={"from": "EPUB", "to": "MOBI"})
        assert resp.status_code == 404


def _stub_task(name):
    from cps.services.worker import STAT_WAITING
    return SimpleNamespace(id=uuid.uuid4(), name=name, message="", start_time=None, stat=STAT_WAITING,
                           progress=0.0, is_cancellable=True, error=None)


@pytest.mark.unit
class TestTasks:
    def test_admin_sees_all(self, admin_client, worker):
        worker.add("admin", _stub_task("Convert"))
        worker.add("reader", _stub_task("Email"))
        items = admin_client.get("/api/v1/tasks").get_json()["items"]
        assert [(i["user"], i["taskMessage"], i["status"]) for i in items] == \
            [("admin", "Convert", "Waiting"), ("reader", "Email", "Waiting")]

    def test_user_sees_own(self, reader_client, worker):
        worker.add("admin", _stub_task("Convert"))
        worker.add("reader", _stub_task("Email"))
        items = reader_client.get("/api/v1/tasks").get_json()["items"]
        assert [i["user"] for i in items] == ["reader"]

    def test_empty(self, admin_client, worker):
        assert admin_client.get("/api/v1/tasks").get_json() == {"items": []}


@pytest.mark.unit
class TestCsrf:
    def test_post_without_token_is_rejected(self, admin_client, csrf_enabled, clean_state):
        resp = admin_client.post("/api/v1/books/1/read")
        assert resp.status_code == 400
        token = admin_client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
        ok = admin_client.post("/api/v1/books/1/read", headers={"X-CSRFToken": token})
        assert ok.status_code == 200
