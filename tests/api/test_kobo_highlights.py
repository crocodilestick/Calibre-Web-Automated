# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Highlights a Kobo syncs are kept and shown on the book page (main issue #1243)."""

import base64
import importlib

import pytest

from conftest import login

pytestmark = pytest.mark.unit


def kobo_annotation(kobo_id, text, note=None, chapter="Chapter 1", progress=0.5, filename="ch1.xhtml"):
    return {"id": kobo_id, "type": "highlight", "highlightedText": text, "noteText": note,
            "highlightColor": "yellow",
            "location": {"span": {"chapterFilename": filename, "chapterProgress": progress,
                                  "chapterTitle": chapter, "startPath": "span#kobo\\.1\\.1",
                                  "endPath": "span#kobo\\.1\\.2"}}}


@pytest.fixture(autouse=True)
def clean(api_app, monkeypatch):
    from cps import ub
    from cps.progress_syncing import login_pacing
    from cps.progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
    ensure_reader_annotation_table(ub.session.get_bind())
    login_pacing.reset()
    yield
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).delete()
    ub.session.commit()
    login_pacing.reset()


@pytest.fixture
def reader(api_app):
    from cps import ub
    return ub.session.query(ub.User).filter(ub.User.name == "reader").one()


def highlights(client, book_id=1):
    login(client, "reader", "secret123")
    got = client.get(f"/api/v1/books/{book_id}/highlights")
    assert got.status_code == 200
    return got.get_json()["items"]


class TestStore:
    def test_kept_updated_and_deleted(self, client, reader):
        from cps.progress_syncing import kobo_highlights
        positions = {"ch1.xhtml": 10.0, "ch9.xhtml": 90.0}
        where = lambda name, progress: positions[name] + progress  # noqa: E731
        kobo_highlights.store(reader.id, 1, [kobo_annotation("k2", "late line", filename="ch9.xhtml"),
                                             kobo_annotation("k1", "early line", note="nice")], [], where)
        items = highlights(client)
        assert [(i["text"], i["source"], i["cfi"]) for i in items] == [
            ("early line", "Kobo", None), ("late line", "Kobo", None)]
        assert items[0]["note"] == "nice" and items[0]["chapter"] == "Chapter 1"

        kobo_highlights.store(reader.id, 1, [kobo_annotation("k1", "early line", note="changed")], ["k2"], where)
        items = highlights(client)
        assert [(i["text"], i["note"]) for i in items] == [("early line", "changed")]

    def test_bookmarks_stay_on_the_device_only(self, client, reader):
        """The Kobo deletes what the server doesn't list; the web app has nothing to show for it."""
        from cps.progress_syncing import kobo_highlights
        bookmark = {"id": "b1", "type": "dogear", "location": {"span": {}}}
        assert kobo_highlights.store(reader.id, 1, [bookmark], [], None) == 1
        assert [a["id"] for a in kobo_highlights.for_device(reader.id, 1)] == ["b1"]
        assert highlights(client) == []

    def test_bad_items_are_skipped(self, reader):
        from cps.progress_syncing import kobo_highlights
        assert kobo_highlights.store(reader.id, 1, ["junk", {"id": 5}], [None], None) == 0

    def test_kept_out_of_the_app_sync_apis(self, client, reader):
        from cps.progress_syncing import kobo_highlights
        kobo_highlights.store(reader.id, 1, [kobo_annotation("k1", "from the kobo")], [])
        auth = {"Authorization": "Basic " + base64.b64encode(b"reader:secret123").decode()}
        got = client.get("/api/sync/v1/books/1/annotations", headers=auth)
        assert got.status_code == 200 and got.get_json()["annotations"] == []
        got = client.get("/api/sync/v1/books/1/annotations?since=2000-01-01T00:00:00Z", headers=auth)
        assert got.get_json()["annotations"] == []
        token = client.post("/grimmory/api/v1/auth/login",
                            json={"username": "reader", "password": "secret123"}).get_json()["accessToken"]
        got = client.get("/grimmory/api/v1/annotations/book/1", headers={"Authorization": f"Bearer {token}"})
        assert got.status_code == 200 and got.get_json() == []


class TestKoboRequests:
    """The PATCH a Kobo sends, with and without a Kobo account behind CWA."""

    def _uuid(self, book_id=1):
        from cps import calibre_db
        return calibre_db.get_book(book_id).uuid

    def _patch(self, api_app, monkeypatch, reader, proxy):
        from cps import config
        import cps.kobo as kobo
        readingservices = importlib.import_module("cps.readingservices")
        monkeypatch.setattr(config, "config_kobo_proxy", proxy, raising=False)
        monkeypatch.setattr(config, "config_kobo_sync", True, raising=False)
        monkeypatch.setattr(config, "config_hardcover_annotations_sync", False, raising=False)
        monkeypatch.setattr(kobo, "current_user", reader)
        monkeypatch.setattr(readingservices, "current_user", reader)
        body = {"updatedAnnotations": [kobo_annotation("k1", "a kobo line")], "deletedAnnotationIds": []}
        path = f"/api/v3/content/{self._uuid()}/annotations"
        return kobo, readingservices, path, body

    def test_without_a_kobo_account_the_stub_keeps_them(self, api_app, client, monkeypatch, reader):
        kobo, _, path, body = self._patch(api_app, monkeypatch, reader, proxy=False)
        with api_app.test_request_context(path, method="PATCH", json=body):
            response = kobo._kobo_reading_services_stub()
        assert response.get_json() == {"data": [], "totalResults": 0}
        assert [i["text"] for i in highlights(client)] == ["a kobo line"]

    def test_with_a_kobo_account_they_are_kept_and_passed_on(self, api_app, client, monkeypatch, reader):
        kobo, readingservices, path, body = self._patch(api_app, monkeypatch, reader, proxy=True)
        passed = []
        monkeypatch.setattr(readingservices, "proxy_to_kobo_reading_services", lambda: passed.append(1) or "sent")
        with api_app.test_request_context(path, method="PATCH", json=body):
            assert kobo._kobo_reading_services_stub() is None  # left to readingservices
            assert readingservices.handle_annotations(self._uuid()) == "sent"
        assert passed == [1]
        assert [i["text"] for i in highlights(client)] == ["a kobo line"]


def test_an_older_table_gains_the_new_columns(monkeypatch, tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from cps.progress_syncing import models
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE user (id INTEGER PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE reader_annotation (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, "
                          "book_id INTEGER NOT NULL, kind VARCHAR NOT NULL, cfi VARCHAR NOT NULL)"))
        conn.execute(text("INSERT INTO reader_annotation VALUES (1, 1, 1, 'highlight', 'epubcfi(/6/2)')"))
    monkeypatch.setattr(models, "_reader_annotation_ready", False)
    models.ensure_reader_annotation_table(engine)
    columns = {c["name"] for c in inspect(engine).get_columns("reader_annotation")}
    assert {"source", "source_id", "position"} <= columns
    with engine.connect() as conn:
        assert conn.execute(text("SELECT source FROM reader_annotation")).scalar() == ""
