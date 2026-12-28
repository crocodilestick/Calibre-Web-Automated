# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Highlights made in the web reader: create, change, delete, undo, and what reaches the
sync APIs, the book page and the export."""

import base64
import sys
from pathlib import Path

import pytest

from conftest import login

pytestmark = pytest.mark.unit

SYNC = "/api/sync/v1"
BOOK = 1
EPUB = Path(__file__).resolve().parents[1] / "fixtures" / "positions" / "alice-pg11.epub"
CFI = "epubcfi(/6/10!/4/2[pgepubid00005]/78,/1:1,/1:29)"
LATER = "epubcfi(/6/10!/4/2[pgepubid00005],/78/1:108,/80/1:27)"
BODY = {"format": "EPUB", "cfi": CFI, "text": "some words", "color": "green", "chapter": "I", "fraction": 0.5}


@pytest.fixture(autouse=True)
def clean(api_app, monkeypatch):
    from cps import ub
    from cps.progress_syncing import login_pacing, settings, web_reader
    from cps.progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
    ensure_reader_annotation_table(ub.session.get_bind())
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    for module in (kosync, web_reader, settings):
        monkeypatch.setattr(module, "is_koreader_sync_enabled", lambda: False)
    monkeypatch.setattr(web_reader, "library_epub_path", lambda book_id: str(EPUB) if book_id == BOOK else None)
    login_pacing.reset()
    yield
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).delete()
    ub.session.commit()
    login_pacing.reset()


@pytest.fixture
def reader(client):
    login(client, "reader")
    return client


def basic(password="secret123", name="reader"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


def make(client, book=BOOK, **changes):
    return client.post(f"/api/v1/books/{book}/highlights", json={**BODY, **changes})


def listed(client, book=BOOK, fmt="EPUB"):
    return client.get(f"/api/v1/books/{book}/highlights?format={fmt}").get_json()["items"]


def row(**values):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    a = ReaderAnnotation(**{"user_id": user.id, "book_id": BOOK, "cfi": CFI, "text": "words", **values})
    ub.session.add(a)
    ub.session.commit()
    return a.id


def test_create_change_and_list(reader):
    got = make(reader)
    assert got.status_code == 201
    item = got.get_json()
    assert (item["cfi"], item["color"], item["note"], item["source"]) == (CFI, "green", None, "Web reader")
    assert item["editable"] is True
    changed = reader.patch(f"/api/v1/highlights/{item['id']}", json={"note": "why", "color": "red"})
    assert changed.get_json() == {"id": item["id"], "color": "red", "note": "why"}
    # One field at a time leaves the other; an empty note removes it.
    reader.patch(f"/api/v1/highlights/{item['id']}", json={"note": ""})
    (now,) = listed(reader)
    assert (now["color"], now["note"], now["text"]) == ("red", None, "some words")


def test_same_words_again_are_one_highlight(reader):
    first = make(reader, note="kept").get_json()
    again = make(reader, color="blue")
    assert again.status_code == 200
    assert (again.get_json()["id"], again.get_json()["note"], again.get_json()["color"]) == (first["id"], "kept", "blue")
    assert len(listed(reader)) == 1


def test_delete_undo_and_starting_afresh(reader):
    made = make(reader, note="old").get_json()
    url = f"/api/v1/highlights/{made['id']}"
    assert reader.delete(url).status_code == 204
    assert listed(reader) == []
    assert reader.delete(url).status_code == 404
    assert reader.patch(url, json={"note": "x"}).status_code == 404
    assert reader.patch(url, json={"restore": True}).get_json()["note"] == "old"
    assert len(listed(reader)) == 1
    reader.delete(url)
    assert make(reader).get_json()["note"] is None  # not the deleted one's note


def test_highlights_on_one_page_are_in_reading_order(reader):
    """The reader sends the page's place in the book, the same for all of these."""
    make(reader, cfi=LATER, text="third")
    make(reader, cfi="epubcfi(/6/10!/4/2[a^]/9]/78/1,:40,:50)", text="second")
    make(reader, text="first")
    row(source="web", source_id="x", device="Readest", cfi="epubcfi(/6/8!/4/2,/1:0,/1:5)", text="earlier chapter")
    texts = [i["text"] for i in reader.get(f"/api/v1/books/{BOOK}/highlights").get_json()["items"]]
    assert texts == ["earlier chapter", "first", "second", "third"]


def test_highlights_without_a_cfi_go_in_by_position():
    from types import SimpleNamespace as Row
    from cps.progress_syncing.highlights import in_reading_order

    def at(name, cfi="", position=None, fmt=None, format_cfi=None):
        return Row(name=name, cfi=cfi, position=position, format=fmt, format_cfi=format_cfi)
    rows = [at("unknown"), at("kobo", position=30), at("late", "epubcfi(/6/10!/4/2:1)", 50),
            at("early", "epubcfi(/6/4!/4/10:1)", 10), at("no place", "epubcfi(/6/6!/4/2:1)"),
            at("azw3 b", position=20, fmt="AZW3", format_cfi="epubcfi(/6/4!/4/8:1)"),
            at("azw3 a", position=20, fmt="AZW3", format_cfi="epubcfi(/6/4!/4/6:1)")]
    assert [r.name for r in in_reading_order(rows)] == [
        "early", "no place", "azw3 a", "azw3 b", "kobo", "late", "unknown"]


def test_the_book_page_lists_them_in_reading_order(reader):
    make(reader, cfi=LATER, text="second", fraction=0.9)
    make(reader, text="first", fraction=0.1)
    items = reader.get(f"/api/v1/books/{BOOK}/highlights").get_json()["items"]
    assert [i["text"] for i in items] == ["first", "second"]
    export = reader.get(f"/api/v1/books/{BOOK}/highlights/export?format=md").get_data(as_text=True)
    assert "> first" in export and "Web reader" in export


def test_reading_apps_get_them_and_their_changes(reader):
    made = make(reader, note="n").get_json()
    cfis = reader.get(f"{SYNC}/books/{BOOK}/annotations", headers=basic()).get_json()
    assert [(a["cfi"], a["color"], a["note"]) for a in cfis["annotations"]] == [(CFI, "green", "n")]
    (ko,) = reader.get(f"{SYNC}/books/{BOOK}/annotations?positions=xpointer", headers=basic()).get_json()["annotations"]
    assert ko["pos0"].startswith("/body/DocFragment[") and ko["pos1"].startswith("/body/DocFragment[")
    reader.delete(f"/api/v1/highlights/{made['id']}")
    since = reader.get(f"{SYNC}/books/{BOOK}/annotations?since={cfis['now']}", headers=basic()).get_json()
    assert [a["id"] for a in since["annotations"] if a["deleted"]] == [made["id"]]


def test_a_highlight_from_an_app_can_be_changed_here_but_a_kobo_one_cannot(reader):
    app = row(device="Readest", color="yellow")
    kobo = row(device="Kobo", source="kobo", source_id="k", cfi="", pos0="", color="#E8AFCF")
    by_id = {i["id"]: i for i in listed(reader)}
    assert (by_id[app]["editable"], by_id[kobo]["editable"], by_id[kobo]["color"]) == (True, False, "red")
    assert reader.patch(f"/api/v1/highlights/{app}", json={"note": "mine"}).status_code == 200
    assert reader.patch(f"/api/v1/highlights/{kobo}", json={"note": "mine"}).status_code == 404
    assert reader.delete(f"/api/v1/highlights/{kobo}").status_code == 404


def test_places_belong_to_one_file(reader):
    """CFIs mean the EPUB. One made in another file is placed there, and kept from apps
    that would put it in the wrong spot."""
    import reader_books
    book = reader_books.make_book("Two files", {"EPUB": b"x", "FB2": reader_books.BUILDERS["FB2"]()})
    try:
        made = make(reader, book, format="FB2").get_json()
        assert made["cfi"] == CFI
        assert make(reader, book, format="FB2").status_code == 200
        assert make(reader, book, cfi=LATER, text="in the epub").status_code == 201
        assert {i["text"]: i["cfi"] for i in listed(reader, book, "FB2")} == {"some words": CFI, "in the epub": None}
        assert {i["text"]: i["cfi"] for i in listed(reader, book)} == {"some words": None, "in the epub": LATER}
        apps = reader.get(f"{SYNC}/books/{book}/annotations", headers=basic()).get_json()["annotations"]
        assert [a["text"] for a in apps] == ["in the epub"]
    finally:
        reader_books.remove_book(book)


def test_pdf_highlights_have_a_page_and_stay_here(reader):
    import reader_books
    book = reader_books.make_book("Paper", {"PDF": reader_books.text_pdf_bytes()})

    def mark(cfi, text, **more):
        return make(reader, book, **{"format": "PDF", "cfi": cfi, "text": text, "fraction": 0.5, **more})
    try:
        for cfi, text in (("page:12:30-40", "fourth"), ("page:3:200-210", "third"), ("page:3:9-20", "second"),
                          ("page:2:900-3:4", "first")):
            assert mark(cfi, text).status_code == 201
        assert mark("page:3:9-20", "second", color="red").status_code == 200
        items = listed(reader, book, "PDF")
        assert [(i["text"], i["page"]) for i in items] == [("first", "2"), ("second", "3"), ("third", "3"), ("fourth", "12")]
        assert items[1]["cfi"] == "page:3:9-20" and items[1]["color"] == "red"
        export = reader.get(f"/api/v1/books/{book}/highlights/export?format=md").get_data(as_text=True)
        assert "> second" in export and "page 12" in export
        assert reader.delete(f"/api/v1/highlights/{items[0]['id']}").status_code == 204
        # Reading apps place highlights by CFI, which a PDF hasn't got.
        assert reader.get(f"{SYNC}/books/{book}/annotations", headers=basic()).get_json()["annotations"] == []
        for bad in (CFI, "page:3", "page:0:1-2", "page:3:9-9", "page:3:9-2:20", "page:3:9-20 ", "page:3:9-20\n", ["page:3:9-20"]):
            assert mark(bad, "bad").status_code == 400, bad
        assert mark("page:3:9-20", "x", note="n" * 70000).status_code == 400
    finally:
        reader_books.remove_book(book)
    assert make(reader, cfi="page:3:9-20").status_code == 400  # not a place in an EPUB


@pytest.mark.parametrize("changes", [
    {"cfi": "nonsense"}, {"cfi": None}, {"text": "  "}, {"text": 3}, {"color": "beige"}, {"fraction": 2},
    {"note": "n" * 70000},
])
def test_bad_highlights_are_refused(reader, changes):
    assert make(reader, **changes).status_code == 400
    assert listed(reader) == []


def test_only_the_owner_and_only_visible_books(reader, api_app):
    made = make(reader).get_json()["id"]
    other = api_app.test_client()
    login(other)
    assert other.patch(f"/api/v1/highlights/{made}", json={"note": "x"}).status_code == 404
    assert other.delete(f"/api/v1/highlights/{made}").status_code == 404
    assert make(reader, 9999).status_code == 404
    from cps import calibre_db, db
    secret = calibre_db.session.query(db.Books.id).filter(db.Books.title == "Secret Diary").scalar()
    assert make(reader, secret).status_code == 404


def test_signed_out_is_401(client):
    assert make(client).status_code == 401
    assert client.delete("/api/v1/highlights/1").status_code == 401


def test_an_older_table_gains_the_new_columns(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from cps.progress_syncing import models
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    models.ReaderAnnotation.metadata.tables["user"].create(engine)
    models.ReaderAnnotation.__table__.create(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE reader_annotation DROP COLUMN format"))
        conn.execute(text("ALTER TABLE reader_annotation DROP COLUMN format_cfi"))
    ready, models._reader_annotation_ready = models._reader_annotation_ready, False
    try:
        models.ensure_reader_annotation_table(engine)
    finally:
        models._reader_annotation_ready = ready
    assert {"format", "format_cfi"} <= {c["name"] for c in inspect(engine).get_columns("reader_annotation")}
