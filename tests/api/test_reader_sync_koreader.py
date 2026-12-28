# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The sync API speaking KOReader's positions (cwasync.koplugin): XPointers in and out,
idempotent creates by client_id, and the batch endpoint the offline queue uses."""

import base64
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

API = "/api/sync/v1"
BOOK = 1
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "positions"
EPUB = FIXTURES / "alice-pg11.epub"
KEPUB = FIXTURES / "alice-pg11.kepub.epub"
DEVICE = json.loads((FIXTURES / "alice-pg11.koreader-annotations.json").read_text())["annotations"]
RANGES = [
    "epubcfi(/6/10!/4/2[pgepubid00005]/76,/1:1,/3:18)",
    "epubcfi(/6/10!/4/2[pgepubid00005]/78,/1:1,/1:29)",
    "epubcfi(/6/10!/4/2[pgepubid00005],/78/1:108,/80/1:27)",
]


@pytest.fixture(autouse=True)
def clean(api_app, monkeypatch):
    from cps import ub
    from cps.progress_syncing import login_pacing, settings, web_reader
    from cps.progress_syncing.models import ReaderAnnotation
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    for module in (kosync, web_reader, settings):
        monkeypatch.setattr(module, "is_koreader_sync_enabled", lambda: False)
    # Book 1 is read as Alice, the book the device highlights were made in.
    monkeypatch.setattr(web_reader, "library_epub_path", lambda book_id: str(EPUB) if book_id == BOOK else None)
    monkeypatch.setattr(web_reader, "library_kepub_path", lambda book_id: str(KEPUB) if book_id == BOOK else None)
    login_pacing.reset()
    yield
    ub.session.rollback()
    ReaderAnnotation.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
    ub.session.query(ReaderAnnotation).delete()
    ub.session.commit()
    login_pacing.reset()


def basic(password="secret123", name="reader"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


def device_body(item, client_id):
    return {"kind": "highlight", "pos0": item["pos0"], "pos1": item["pos1"], "text": item["text"],
            "note": item.get("note") or "", "color": item["color"], "style": item["drawer"],
            "chapter": item["chapter"], "device": "KOReader", "client_id": client_id,
            "created": "2026-12-22T07:49:48Z"}


def test_koreader_highlights_get_cfis_for_the_web_reader(client):
    for n, item in enumerate(DEVICE):
        got = client.post(f"{API}/books/{BOOK}/annotations", json=device_body(item, f"dev-{n}"), headers=basic())
        assert got.status_code == 201, got.get_json()
        body = got.get_json()
        assert body["cfi"] == RANGES[n] and body["pos0"] == item["pos0"] and body["pos1"] == item["pos1"]
    cfi_list = client.get(f"{API}/books/{BOOK}/annotations", headers=basic()).get_json()["annotations"]
    assert [a["cfi"] for a in cfi_list] == RANGES
    assert "pos0" not in cfi_list[0]
    assert cfi_list[1]["note"] == "cwa note" and cfi_list[2]["text"].count("\n") == 1


def test_web_reader_highlights_come_down_with_xpointers(client):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    got = client.post(f"{API}/books/{BOOK}/annotations", json={"cfi": RANGES[2], "text": "web"}, headers=basic())
    assert got.status_code == 201 and "pos0" not in got.get_json()
    items = client.get(f"{API}/books/{BOOK}/annotations?positions=xpointer", headers=basic()).get_json()["annotations"]
    assert (items[0]["pos0"], items[0]["pos1"]) == (DEVICE[2]["pos0"], DEVICE[2]["pos1"])
    # Worked out once and kept.
    assert ub.session.query(ReaderAnnotation).one().pos0 == DEVICE[2]["pos0"]


def test_same_place_from_web_and_device_is_one_highlight(client):
    client.post(f"{API}/books/{BOOK}/annotations", json={"cfi": RANGES[0], "text": "web"}, headers=basic())
    got = client.post(f"{API}/books/{BOOK}/annotations", json=device_body(DEVICE[0], "dev-0"), headers=basic())
    assert got.status_code == 200
    assert len(client.get(f"{API}/books/{BOOK}/annotations", headers=basic()).get_json()["annotations"]) == 1


def test_create_again_with_the_same_client_id_updates(client):
    first = client.post(f"{API}/books/{BOOK}/annotations", json=device_body(DEVICE[1], "dev-1"), headers=basic())
    again = dict(device_body(DEVICE[1], "dev-1"), note="changed")
    second = client.post(f"{API}/books/{BOOK}/annotations", json=again, headers=basic())
    assert second.status_code == 200 and second.get_json()["id"] == first.get_json()["id"]
    assert second.get_json()["note"] == "changed"


def test_unplaceable_koreader_highlight_syncs_between_koreaders_only(client):
    odd = {"kind": "highlight", "pos0": "/body/DocFragment[5]/body/div/p[999]/text().1",
           "pos1": "/body/DocFragment[5]/body/div/p[999]/text().9", "text": "?", "client_id": "dev-odd"}
    got = client.post(f"{API}/books/{BOOK}/annotations", json=odd, headers=basic())
    assert got.status_code == 201 and got.get_json()["cfi"] == ""
    assert client.get(f"{API}/books/{BOOK}/annotations", headers=basic()).get_json()["annotations"] == []
    items = client.get(f"{API}/books/{BOOK}/annotations?positions=xpointer", headers=basic()).get_json()["annotations"]
    assert [a["pos0"] for a in items] == [odd["pos0"]]


def test_bad_positions_are_refused(client):
    for body in ({"pos0": "p[3]"}, {"pos0": 12}, {"text": "no place"}):
        assert client.post(f"{API}/books/{BOOK}/annotations", json=body, headers=basic()).status_code == 400


def test_batch_applies_a_queue_in_order_and_twice_safely(client):
    ops = [dict(device_body(DEVICE[0], "q-0"), op="create"),
           dict(device_body(DEVICE[1], "q-1"), op="create"),
           {"op": "update", "client_id": "q-1", "note": "edited offline"},
           {"op": "delete", "client_id": "q-0"},
           {"op": "delete", "client_id": "never-made"},
           {"op": "nonsense"}]
    got = client.post(f"{API}/books/{BOOK}/annotations/batch", json={"ops": ops}, headers=basic())
    assert got.status_code == 200
    statuses = [r["status"] for r in got.get_json()["results"]]
    assert statuses == ["created", "created", "updated", "deleted", "not_found", "invalid"]
    again = client.post(f"{API}/books/{BOOK}/annotations/batch", json={"ops": ops}, headers=basic())
    assert [r["status"] for r in again.get_json()["results"]] == ["updated", "updated", "updated", "deleted",
                                                                  "not_found", "invalid"]
    live = client.get(f"{API}/books/{BOOK}/annotations?positions=xpointer", headers=basic()).get_json()["annotations"]
    assert [(a["client_id"], a["note"]) for a in live] == [("q-1", "edited offline")]


def test_batch_limits(client):
    assert client.post(f"{API}/books/{BOOK}/annotations/batch", json={"ops": "x"}, headers=basic()).status_code == 400
    too_many = {"ops": [{"op": "delete", "id": 1}] * 501}
    assert client.post(f"{API}/books/{BOOK}/annotations/batch", json=too_many, headers=basic()).status_code == 400
    assert client.post(f"{API}/books/999/annotations/batch", json={"ops": []}, headers=basic()).status_code == 404


def kobo_highlight(annotation_id, text, start=("kobo.4.2", 0), end=("kobo.4.3", 18), note="", color="#E8AFCF"):
    return {"id": annotation_id, "highlightedText": text, "noteText": note, "highlightColor": color,
            "clientLastModifiedUtc": "2026-12-22T09:00:00Z", "type": "highlight",
            "location": {"span": {"chapterFilename": "OEBPS/8761230412384829988_11-h-3.htm.html",
                                  "chapterProgress": 0.2, "chapterTitle": "CHAPTER III.",
                                  "startPath": "span#" + start[0].replace(".", "\\."), "startChar": start[1],
                                  "endPath": "span#" + end[0].replace(".", "\\."), "endChar": end[1]}}}


def test_kobo_highlights_reach_koreader_read_only(client):
    from cps import ub
    from cps.progress_syncing import kobo_highlights
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one().id
    kobo_highlights.store(reader, BOOK, [kobo_highlight("k-1", "I\u2019ll soon make you dry"),
                                         kobo_highlight("k-2", "words from another edition")], [])
    # A KOReader that synced before these arrived still gets them: never placed counts as new.
    late = "2100-01-01T00:00:00Z"
    items = client.get(f"{API}/books/{BOOK}/annotations?positions=xpointer&since={late}",
                       headers=basic()).get_json()["annotations"]
    assert [a["text"] for a in items] == ["I\u2019ll soon make you dry"]
    assert client.get(f"{API}/books/{BOOK}/annotations?positions=xpointer&since={late}",
                      headers=basic()).get_json()["annotations"] == [], "placed once, then only on change"
    # The web reader gets the exact range (the book page and reader read book_highlights).
    from cps.progress_syncing.highlights import book_highlights
    marks = {m["text"]: m["cfi"] for m in book_highlights(reader, BOOK)}
    assert marks["I\u2019ll soon make you dry"].startswith("epubcfi(/6/10!")
    assert marks["words from another edition"] is None  # the reader still finds it by its words
    items = client.get(f"{API}/books/{BOOK}/annotations?positions=xpointer", headers=basic()).get_json()["annotations"]
    assert len(items) == 1, items  # the one that does not match the book stays on CWA's side
    kobo = items[0]
    assert kobo["source"] == "kobo" and kobo["pos0"].startswith("/body/DocFragment[5]/") and kobo["pos1"]
    assert kobo["text"] == "I\u2019ll soon make you dry" and kobo["color"] == "red"
    # Apps that only speak CFIs still don't get them, and KOReader can't change the Kobo's copy.
    assert client.get(f"{API}/books/{BOOK}/annotations", headers=basic()).get_json()["annotations"] == []
    got = client.post(f"{API}/books/{BOOK}/annotations/batch", headers=basic(), json={"ops": [
        {"op": "update", "id": kobo["id"], "note": "mine"}, {"op": "delete", "id": kobo["id"]}]}).get_json()
    assert [r["status"] for r in got["results"]] == ["not_found", "not_found"]
    # A Kobo delete reaches KOReader through ``since``.
    kobo_highlights.store(reader, BOOK, [], ["k-1"])
    since = client.get(f"{API}/books/{BOOK}/annotations?positions=xpointer&since=2000-01-01T00:00:00Z",
                       headers=basic()).get_json()["annotations"]
    assert [(a["id"], bool(a["deleted"])) for a in since] == [(kobo["id"], True)]
    from cps.progress_syncing.models import ReaderAnnotation
    from cps.progress_syncing.positions import cfi_range_to_xpointers
    row = ub.session.get(ReaderAnnotation, kobo["id"])
    assert cfi_range_to_xpointers(EPUB, row.cfi) == (kobo["pos0"], kobo["pos1"])


def test_kobo_colours_become_names():
    from cps.progress_syncing.kobo_highlights import color_name
    assert color_name("#F6F3B3") == "yellow" and color_name("#e8afcf") == "red"
    assert color_name("#B2E1E8") == "blue" and color_name("#C6E09E") == "green"
    assert color_name("#123456") == "yellow" and color_name("green") == "green" and color_name(None) == ""
