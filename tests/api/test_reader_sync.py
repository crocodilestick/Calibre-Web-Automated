# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The sync API for reading apps (/api/sync/v1): sign-in, matching, progress, annotations."""

import base64
import sys
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from conftest import login

pytestmark = pytest.mark.unit

API = "/api/sync/v1"
CFI = "epubcfi(/6/4!/4/2/1:0,/1:20)"


@pytest.fixture(autouse=True)
def clean(api_app, monkeypatch):
    from cps import ub
    from cps.progress_syncing import login_pacing, settings, web_reader
    from cps.progress_syncing.models import KOSyncAppPassword, KOSyncDocumentLink, ReaderAnnotation
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    for module in (kosync, web_reader, settings):
        monkeypatch.setattr(module, "is_koreader_sync_enabled", lambda: False)
    login_pacing.reset()
    yield
    ub.session.rollback()
    for model in (ReaderAnnotation, KOSyncDocumentLink, KOSyncAppPassword):
        model.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
        ub.session.query(model).delete()
    # Reading progress also writes Kobo state, which later tests would read as a device ahead.
    for model in (ub.KoboBookmark, ub.KoboStatistics, ub.KoboReadingState, ub.ReadBook, ub.Bookmark):
        ub.session.query(model).delete()
    ub.session.commit()
    login_pacing.reset()


def basic(password="secret123", name="reader"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


def sync_password(name="reader"):
    from cps import ub
    from cps.progress_syncing.sync_password import add_sync_password
    user = ub.session.query(ub.User).filter(ub.User.name == name).one()
    return add_sync_password(user.id, "Readest")[1]


class TestSignIn:
    def test_account_and_sync_passwords_work(self, client):
        got = client.get(f"{API}/hello", headers=basic())
        assert got.status_code == 200
        assert got.get_json() == {"server": "Calibre-Web Automated", "api": 1, "user": "reader"}
        assert client.get(f"{API}/hello", headers=basic(sync_password())).status_code == 200

    def test_wrong_or_missing_credentials(self, client):
        got = client.get(f"{API}/hello")
        assert got.status_code == 401
        assert "Basic" in got.headers["WWW-Authenticate"]
        assert client.get(f"{API}/hello", headers=basic("nope")).status_code == 401

    def test_wrong_passwords_are_paced(self, client):
        codes = [client.get(f"{API}/hello", headers=basic(f"wrong{i}")).status_code for i in range(12)]
        assert codes[-1] == 429

    def test_a_session_reads_but_cannot_write(self, client):
        login(client)
        assert client.get(f"{API}/books/1/annotations").status_code == 200
        got = client.post(f"{API}/books/1/annotations", json={"cfi": CFI, "text": "x"})
        assert got.status_code == 401


class TestMatch:
    def test_by_title_and_author_then_by_the_remembered_hash(self, client):
        body = {"hash": "a" * 32, "title": "Emma", "authors": ["Jane Austen"], "filename": "Emma.epub"}
        got = client.post(f"{API}/match", json=body, headers=basic())
        assert got.status_code == 200
        assert got.get_json()["book_id"] == 3
        again = client.post(f"{API}/match", json={"hash": "a" * 32}, headers=basic())
        assert again.get_json()["book_id"] == 3

    def test_hidden_and_unknown_books_miss(self, client):
        hidden = {"title": "Secret Diary", "authors": ["Anne Nonymous"]}
        assert client.post(f"{API}/match", json=hidden, headers=basic()).status_code == 404
        assert client.post(f"{API}/match", json=hidden, headers=basic("admin123", "admin")).status_code == 200
        assert client.post(f"{API}/match", json={"title": "Nothing"}, headers=basic()).status_code == 404


class TestProgressAndStatus:
    def test_progress_round_trip_feeds_the_web_reader(self, client):
        got = client.put(f"{API}/books/3/progress", json={"cfi": CFI, "fraction": 0.4}, headers=basic())
        assert got.status_code == 200
        assert got.get_json()["status"] == "reading"
        book = client.get(f"{API}/books/3", headers=basic()).get_json()
        assert book["progress"]["cfi"] == CFI
        assert book["title"] == "Emma" and book["authors"] == ["Jane Austen"]
        login(client, "reader", "secret123")
        assert client.get("/api/v1/books/3/reader").get_json()["start"]["cfi"] == CFI

    @pytest.mark.parametrize("source", ["Readest", "browser"])
    @pytest.mark.parametrize("fraction, expected", [(0.854, 85), (1.0, 100)])
    def test_progress_reaches_hardcover(self, client, monkeypatch, source, fraction, expected):
        from cps import kobo
        seen = []
        push = Mock(side_effect=lambda user, book, percentage: seen.append((user.name, book.id, percentage)))
        monkeypatch.setattr(kobo, "push_reading_state_to_hardcover", push)
        if source == "Readest":
            result = client.put(f"{API}/books/3/progress",
                                json={"cfi": CFI, "fraction": fraction, "device": source}, headers=basic())
            assert result.status_code == 200
        else:
            login(client, "reader", "secret123")
            result = client.put("/api/v1/books/3/reader/position",
                                json={"format": "EPUB", "cfi": CFI, "fraction": fraction})
            assert result.status_code == 204
        push.assert_called_once()
        # The browser passes Flask's current_user proxy, so capture it while the request is active.
        assert seen == [("reader", 3, expected)]

    def test_bookmark_without_fraction_does_not_push_to_hardcover(self, client, monkeypatch):
        from cps import kobo
        push = Mock()
        monkeypatch.setattr(kobo, "push_reading_state_to_hardcover", push)
        got = client.put(f"{API}/books/3/progress", json={"cfi": CFI}, headers=basic())
        assert got.status_code == 200
        push.assert_not_called()

    def test_older_position_does_not_push_to_hardcover(self, client, monkeypatch):
        from cps import kobo
        from cps.progress_syncing import web_reader
        push = Mock()
        monkeypatch.setattr(kobo, "push_reading_state_to_hardcover", push)
        monkeypatch.setattr(web_reader, "_kobo_mark", lambda *_: SimpleNamespace(
            progress_percent=90, last_modified=datetime.now(timezone.utc)))
        got = client.put(f"{API}/books/3/progress", json={"cfi": CFI, "fraction": 0.4}, headers=basic())
        assert got.status_code == 200
        push.assert_not_called()

    def test_position_behind_koreader_does_not_push_to_hardcover(self, client, monkeypatch):
        from cps import kobo
        from cps.progress_syncing import web_reader
        push = Mock()
        monkeypatch.setattr(kobo, "push_reading_state_to_hardcover", push)
        monkeypatch.setattr(web_reader, "is_koreader_sync_enabled", lambda: True)
        row = SimpleNamespace(device_id="koreader", percentage=90, timestamp=datetime.now(timezone.utc),
                              progress="/body/DocFragment[1]/body/p[1]", device="KOReader")
        monkeypatch.setattr(web_reader, "_kosync_row", lambda *_: row)
        got = client.put(f"{API}/books/3/progress", json={"cfi": CFI, "fraction": 0.4}, headers=basic())
        assert got.status_code == 200
        push.assert_not_called()

    def test_import_can_opt_out_of_hardcover(self, api_app, monkeypatch):
        from cps import kobo, ub
        from cps.progress_syncing import web_reader
        push = Mock()
        monkeypatch.setattr(kobo, "push_reading_state_to_hardcover", push)
        user = ub.session.query(ub.User).filter_by(name="reader").one()
        web_reader.save_position(user, 3, "EPUB", CFI, 0.4, device="migration", sync_hardcover=False)
        assert ub.session.query(ub.Bookmark).filter_by(user_id=user.id, book_id=3).one().bookmark_key == CFI
        push.assert_not_called()

    def test_hardcover_failure_keeps_local_progress(self, client, monkeypatch):
        from cps import kobo
        push = Mock(side_effect=RuntimeError("Hardcover unavailable"))
        monkeypatch.setattr(kobo, "push_reading_state_to_hardcover", push)
        got = client.put(f"{API}/books/3/progress", json={"cfi": CFI, "fraction": 0.4}, headers=basic())
        assert got.status_code == 200
        push.assert_called_once()
        assert got.get_json()["status"] == "reading"
        book = client.get(f"{API}/books/3", headers=basic()).get_json()
        assert book["progress"]["cfi"] == CFI

    def test_bad_progress(self, client):
        assert client.put(f"{API}/books/3/progress", json={"cfi": "nope"}, headers=basic()).status_code == 400
        assert client.put(f"{API}/books/4/progress", json={"cfi": CFI}, headers=basic()).status_code == 422
        assert client.put(f"{API}/books/5/progress", json={"cfi": CFI}, headers=basic()).status_code == 404

    def test_status(self, client):
        got = client.put(f"{API}/books/1/status", json={"status": "finished"}, headers=basic())
        assert got.status_code == 200
        assert client.get(f"{API}/books/1", headers=basic()).get_json()["status"] == "finished"
        assert client.put(f"{API}/books/1/status", json={"status": "x"}, headers=basic()).status_code == 400


class TestAnnotations:
    def create(self, client, **extra):
        body = {"kind": "highlight", "cfi": CFI, "text": "It is a truth", "color": "yellow", **extra}
        return client.post(f"{API}/books/3/annotations", json=body, headers=basic())

    def test_create_list_update_delete(self, client):
        got = self.create(client, note="First line", chapter="Chapter 1", device="Readest")
        assert got.status_code == 201
        made = got.get_json()
        assert made["text"] == "It is a truth" and made["deleted"] is None

        listed = client.get(f"{API}/books/3/annotations", headers=basic()).get_json()
        assert [a["id"] for a in listed["annotations"]] == [made["id"]]
        since = listed["now"]

        time.sleep(0.01)
        put = client.put(f"{API}/annotations/{made['id']}", json={"note": "Edited"}, headers=basic())
        assert put.get_json()["note"] == "Edited"
        changed = client.get(f"{API}/books/3/annotations", query_string={"since": since}, headers=basic())
        assert [a["note"] for a in changed.get_json()["annotations"]] == ["Edited"]

        assert client.delete(f"{API}/annotations/{made['id']}", headers=basic()).status_code == 204
        assert client.get(f"{API}/books/3/annotations", headers=basic()).get_json()["annotations"] == []
        tombstones = client.get(f"{API}/books/3/annotations", query_string={"since": since},
                                headers=basic()).get_json()["annotations"]
        assert tombstones[0]["deleted"] is not None
        assert client.put(f"{API}/annotations/{made['id']}", json={"note": "x"}, headers=basic()).status_code == 404

    def test_the_same_selection_is_kept_once_and_revives_after_delete(self, client):
        first = self.create(client).get_json()
        second = self.create(client, note="From another device")
        assert second.status_code == 200 and second.get_json()["id"] == first["id"]
        client.delete(f"{API}/annotations/{first['id']}", headers=basic())
        revived = self.create(client).get_json()
        assert revived["id"] == first["id"] and revived["deleted"] is None

    def test_other_users_cannot_touch_them(self, client):
        made = self.create(client).get_json()
        admin = basic("admin123", "admin")
        assert client.put(f"{API}/annotations/{made['id']}", json={"note": "x"}, headers=admin).status_code == 404
        assert client.delete(f"{API}/annotations/{made['id']}", headers=admin).status_code == 404
        assert client.get(f"{API}/books/3/annotations", headers=admin).get_json()["annotations"] == []

    def test_validation(self, client):
        assert self.create(client, cfi="x").status_code == 400
        assert self.create(client, kind="doodle").status_code == 400
        assert self.create(client, note="n" * 70000).status_code == 400
        bad_since = client.get(f"{API}/books/3/annotations", query_string={"since": "soon"}, headers=basic())
        assert bad_since.status_code == 400
        assert client.post(f"{API}/books/5/annotations", json={"cfi": CFI}, headers=basic()).status_code == 404
