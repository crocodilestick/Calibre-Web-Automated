# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Highlights from KOReader's exporter, which CWA receives as a Nextcloud Notes server."""

import base64
import sys

import pytest

pytestmark = pytest.mark.unit

NOTES = "/kosync/notes/index.php/apps/notes/api/v1/notes"

# As plugins/exporter.koplugin/template/md.lua writes it, with bold highlights and a backlink.
DUNE = "\n".join([
    "# Dune",
    "##### Frank Herbert\n",
    "## Book One",
    "### Page 12 @ 18 December 2026 03:04:05 PM",
    "**I must not fear.**",
    "\n---\nThe litany",
    "\n[View in book](<file:///mnt/us/books/Dune.epub?pos=/body/DocFragment[3]>)",
    "### Page 40 @ 18 December 2026 03:10:00 PM",
    "**Fear is the mind-killer.\nIt brings total obliteration.**",
    "## Book Two",
    "### Page 300 @ 19 December 2026 09:00:00 AM",
    "**The spice must flow.**",
])


def basic(name="reader", password="secret123"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode(),
            "OCS-APIRequest": "true"}


@pytest.fixture(autouse=True)
def sync_on(api_app, monkeypatch):
    from cps import ub
    from cps.progress_syncing import login_pacing
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    monkeypatch.setattr(kosync, "is_koreader_sync_enabled", lambda: True)
    login_pacing.reset()
    yield
    from cps.progress_syncing.models import EXPORT_SOURCE, ReaderAnnotation, ensure_reader_annotation_table
    login_pacing.reset()
    ub.session.rollback()
    ensure_reader_annotation_table(ub.session.get_bind())
    ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.source == EXPORT_SOURCE).delete()
    ub.session.commit()


class TestParse:
    def test_reads_koreaders_layout(self):
        from cps.progress_syncing.highlights import parse
        parsed = parse(DUNE)
        assert parsed["title"] == "Dune" and parsed["authors"] == "Frank Herbert"
        first, second, third = parsed["highlights"]
        assert first == {"chapter": "Book One", "page": "12", "time": "2026-12-18T15:04:05",
                         "text": "I must not fear.", "note": "The litany"}
        assert second["text"] == "Fear is the mind-killer.\nIt brings total obliteration." and second["note"] is None
        assert third["chapter"] == "Book Two" and third["page"] == "300"

    @pytest.mark.parametrize("wrapped", ["==x y==", "*x y*", "**_x y_**", "++x y++", "<u>x y</u>", "~~x y~~", "x y"])
    def test_unwraps_every_style(self, wrapped):
        from cps.progress_syncing.highlights import parse
        content = f"# T\n##### A\n\n## C\n### Page 1 @ 1 January 2026 01:00:00 AM\n{wrapped}"
        assert parse(content)["highlights"][0]["text"] == "x y"

    def test_odd_dates_and_empty_notes(self):
        from cps.progress_syncing.highlights import parse
        parsed = parse("# T\n### Page  @ someday\nhello\n\n---\n")
        assert parsed["highlights"] == [{"chapter": None, "page": None, "time": None, "text": "hello", "note": None}]
        assert parse("")["highlights"] == []


class TestNextcloudNotesApi:
    def test_first_export_then_update(self, client):
        empty = client.get(NOTES + "?category=KOReader", headers=basic())
        assert empty.status_code == 200 and empty.get_json() == []

        body = {"title": "Frank Herbert - Dune", "content": DUNE, "category": "KOReader"}
        made = client.post(NOTES, json=body, headers=basic())
        assert made.status_code == 200, made.get_data(as_text=True)
        note = made.get_json()
        assert note["title"] == "Frank Herbert - Dune" and isinstance(note["id"], int)

        listed = client.get(NOTES + "?category=KOReader", headers=basic()).get_json()
        assert [n["title"] for n in listed] == ["Frank Herbert - Dune"]
        assert client.get(NOTES + "?category=Other", headers=basic()).get_json() == []

        shorter = DUNE.split("### Page 40")[0]
        updated = client.put(f"{NOTES}/{note['id']}", json={**body, "content": shorter}, headers=basic())
        assert updated.status_code == 200 and updated.get_json()["id"] == note["id"]

        client.post("/api/v1/auth/login", json={"username": "reader", "password": "secret123"})
        items = client.get("/api/v1/books/1/highlights").get_json()["items"]
        assert [h["text"] for h in items] == ["I must not fear."]
        summary = client.get("/api/v1/koreader/highlights").get_json()
        assert summary["server_url"].endswith("/kosync/notes")
        assert summary["books"][0] | {"updated": None} == {"title": "Frank Herbert - Dune", "book_id": 1,
                                                          "book_title": "Dune", "highlights": 1, "updated": None}

    def test_a_repeat_post_replaces_instead_of_duplicating(self, client):
        body = {"title": "Frank Herbert - Dune", "content": DUNE, "category": "KOReader"}
        first = client.post(NOTES, json=body, headers=basic()).get_json()["id"]
        assert client.post(NOTES, json=body, headers=basic()).get_json()["id"] == first

    def test_unmatched_books_are_kept(self, client):
        body = {"title": "Nobody - Unknown Book", "content": "# Unknown Book\n##### Nobody\n\n### Page 1 @ x\nhi",
                "category": "KOReader"}
        assert client.post(NOTES, json=body, headers=basic()).status_code == 200
        client.post("/api/v1/auth/login", json={"username": "reader", "password": "secret123"})
        books = client.get("/api/v1/koreader/highlights").get_json()["books"]
        assert books[0]["book_id"] is None and books[0]["highlights"] == 1

    def test_hidden_books_stay_hidden(self, client):
        body = {"title": "Anne Nonymous - Secret Diary", "category": "KOReader",
                "content": "# Secret Diary\n##### Anne Nonymous\n\n### Page 1 @ x\nshh"}
        assert client.post(NOTES, json=body, headers=basic()).status_code == 200
        client.post("/api/v1/auth/login", json={"username": "reader", "password": "secret123"})
        assert client.get("/api/v1/books/5/highlights").status_code == 404  # tag "Private" is denied to reader
        assert client.get("/api/v1/koreader/highlights").get_json()["books"][0]["book_id"] is None

    def test_someone_elses_note_cannot_be_overwritten(self, client):
        body = {"title": "Frank Herbert - Dune", "content": DUNE, "category": "KOReader"}
        theirs = client.post(NOTES, json=body, headers=basic("admin", "admin123")).get_json()["id"]
        assert client.put(f"{NOTES}/{theirs}", json=body, headers=basic()).status_code == 404
        assert client.get(NOTES, headers=basic()).get_json() == []

    def test_sign_in_and_bad_bodies(self, client):
        assert client.get(NOTES).status_code == 401
        assert client.get(NOTES, headers=basic(password="wrong")).status_code == 401
        assert client.post(NOTES, json={"content": "x"}, headers=basic()).status_code == 400
        assert client.post(NOTES, data="nope", headers=basic()).status_code == 400

    def test_off_when_sync_is_off(self, client, monkeypatch):
        kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
        monkeypatch.setattr(kosync, "is_koreader_sync_enabled", lambda: False)
        assert client.get(NOTES, headers=basic()).status_code == 503
