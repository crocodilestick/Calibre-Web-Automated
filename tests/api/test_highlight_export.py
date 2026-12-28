# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Highlights exported as Markdown or CSV, from the book page (one book) and Profile (all)."""

import csv
import io
from datetime import datetime

import pytest

from conftest import login

pytestmark = pytest.mark.unit

DUNE = "\n".join([
    "# Dune",
    "##### Frank Herbert\n",
    "## Book One",
    "### Page 12 @ 18 December 2026 03:04:05 PM",
    "**I must not fear.**",
    "\n---\nThe litany",
    "### Page 40 @ 18 December 2026 03:10:00 PM",
    "**Fear is the mind-killer.\nIt brings total obliteration.**",
    "## Book Two",
    "### Page 300 @ 19 December 2026 09:00:00 AM",
    "**=HYPERLINK(\"http://evil\")**",
])


def kobo_annotation(kobo_id, text, note=None, chapter="Chapter 1"):
    return {"id": kobo_id, "type": "highlight", "highlightedText": text, "noteText": note,
            "highlightColor": "yellow",
            "location": {"span": {"chapterFilename": "ch1.xhtml", "chapterProgress": 0.5,
                                  "chapterTitle": chapter, "startPath": "span#kobo\\.1\\.1",
                                  "endPath": "span#kobo\\.1\\.2"}}}


@pytest.fixture(autouse=True)
def clean(api_app):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
    ensure_reader_annotation_table(ub.session.get_bind())
    yield
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).delete()
    ub.session.commit()


@pytest.fixture
def reader(api_app):
    from cps import ub
    return ub.session.query(ub.User).filter(ub.User.name == "reader").one()


@pytest.fixture
def stocked(reader):
    """KOReader highlights in Dune (book 1), Kobo ones in book 2, an unmatched and a hidden note."""
    from cps.progress_syncing import kobo_highlights
    from cps.progress_syncing.highlights import save_note
    save_note(reader.id, "Frank Herbert - Dune", DUNE, "KOReader")
    save_note(reader.id, "Nobody - Unknown Book", "# Unknown Book\n##### Nobody\n\n## Intro\n### Page 1 @ x\nhi",
              "KOReader")
    save_note(reader.id, "Anne Nonymous - Secret Diary",
              "# Secret Diary\n##### Anne Nonymous\n\n### Page 1 @ x\nshh", "KOReader")
    kobo_highlights.store(reader.id, 2, [kobo_annotation("k1", "A Kobo line", note="mine")], [],
                          lambda name, progress: 10.0 + progress)
    return reader


def get(client, url):
    login(client, "reader", "secret123")
    return client.get(url)


class TestBookExport:
    def test_markdown(self, client, stocked):
        got = get(client, "/api/v1/books/1/highlights/export?format=md")
        assert got.status_code == 200
        assert got.headers["Content-Type"].startswith("text/markdown")
        disposition = got.headers["Content-Disposition"]
        assert disposition.startswith('attachment; filename="Dune highlights.md"')
        assert "filename*=UTF-8''Dune%20highlights.md" in disposition
        md = got.get_data(as_text=True)
        assert md.startswith("# Dune\n*Frank Herbert*\n\n3 highlights · exported from Calibre-Web Automated on ")
        assert "## Book One\n\n> I must not fear.\n\n**Note:** The litany\n\n*KOReader · page 12 · 2026-12-18 15:04*" in md
        assert "> Fear is the mind-killer.\n> It brings total obliteration.\n" in md
        assert "## Book Two" in md
        assert md.index("## Book One") < md.index("## Book Two")
        assert md.count("## Book One") == 1  # chapter heading once, not per highlight

    def test_csv(self, client, stocked):
        got = get(client, "/api/v1/books/1/highlights/export?format=csv")
        assert got.status_code == 200 and got.headers["Content-Type"].startswith("text/csv")
        assert 'filename="Dune highlights.csv"' in got.headers["Content-Disposition"]
        body = got.get_data(as_text=True)
        assert body.startswith("\ufeff")
        rows = list(csv.reader(io.StringIO(body[1:])))
        assert rows[0] == ["Title", "Authors", "Book ID", "Source", "Chapter", "Page", "Date", "Highlight", "Note"]
        assert rows[1] == ["Dune", "Frank Herbert", "1", "KOReader", "Book One", "12", "2026-12-18 15:04",
                           "I must not fear.", "The litany"]
        assert rows[2][7] == "Fear is the mind-killer.\nIt brings total obliteration." and rows[2][8] == ""
        assert rows[3][7] == "'=HYPERLINK(\"http://evil\")"  # spreadsheet formulas are defused
        assert len(rows) == 4

    def test_kobo_source_and_note(self, client, stocked):
        rows = list(csv.reader(io.StringIO(get(client, "/api/v1/books/2/highlights/export?format=csv")
                                           .get_data(as_text=True)[1:])))
        assert rows[1][3:6] == ["Kobo", "Chapter 1", ""] and rows[1][7:] == ["A Kobo line", "mine"]

    def test_markdown_is_the_default_and_bad_formats_fail(self, client, stocked):
        assert get(client, "/api/v1/books/1/highlights/export").headers["Content-Type"].startswith("text/markdown")
        assert client.get("/api/v1/books/1/highlights/export?format=markdown").status_code == 200
        assert client.get("/api/v1/books/1/highlights/export?format=pdf").status_code == 400

    def test_missing_hidden_and_empty_books(self, client, stocked):
        assert get(client, "/api/v1/books/5/highlights/export").status_code == 404  # hidden from reader
        assert client.get("/api/v1/books/999/highlights/export").status_code == 404
        assert client.get("/api/v1/books/3/highlights/export").status_code == 404  # no highlights there

    def test_only_your_own(self, client, stocked):
        login(client, "admin")
        assert client.get("/api/v1/books/1/highlights/export").status_code == 404
        assert client.get("/api/v1/highlights/summary").get_json() == {"books": 0, "highlights": 0}

    def test_sign_in_required(self, client, stocked):
        assert client.get("/api/v1/books/1/highlights/export").status_code == 401
        assert client.get("/api/v1/highlights/export").status_code == 401


class TestAllBooks:
    def test_summary(self, client, stocked):
        # Dune 3, book 2's Kobo line, Unknown Book 1, Secret Diary 1 (kept under the title KOReader sent)
        assert get(client, "/api/v1/highlights/summary").get_json() == {"books": 4, "highlights": 6}

    def test_markdown_holds_every_book(self, client, stocked):
        got = get(client, "/api/v1/highlights/export?format=md")
        today = datetime.now().strftime("%Y-%m-%d")
        assert f'filename="highlights {today}.md"' in got.headers["Content-Disposition"]
        md = got.get_data(as_text=True)
        assert md.startswith("# Highlights\n\n6 highlights in 4 books · exported from Calibre-Web Automated on ")
        assert "## Dune\n*Frank Herbert*\n\n### Book One\n\n> I must not fear." in md
        assert "## Unknown Book\n*Nobody*\n\n### Intro\n\n> hi" in md
        assert "> A Kobo line\n\n**Note:** mine\n\n*Kobo · " in md
        assert md.index("## Dune") < md.index("## Secret Diary") < md.index("## Unknown Book")

    def test_csv_rows(self, client, stocked):
        body = get(client, "/api/v1/highlights/export?format=csv").get_data(as_text=True)
        rows = list(csv.reader(io.StringIO(body[1:])))
        assert len(rows) == 7
        unmatched = [r for r in rows if r[0] == "Unknown Book"][0]
        assert unmatched[1:4] == ["Nobody", "", "KOReader"]
        hidden = [r for r in rows if r[0] == "Secret Diary"][0]
        assert hidden[2] == ""  # the hidden library book's id is not given away

    def test_empty(self, client):
        login(client, "reader", "secret123")
        assert client.get("/api/v1/highlights/summary").get_json() == {"books": 0, "highlights": 0}
        md = client.get("/api/v1/highlights/export").get_data(as_text=True)
        assert md.startswith("# Highlights\n\n0 highlights in 0 books")


class TestFormatting:
    def test_non_ascii_titles_get_a_safe_fallback_name(self):
        from cps.api.koreader import _filename
        assert _filename('Der Zauberberg: Band 1/2 "Übersetzung"') == (
            "Der Zauberberg Band 1 2 bersetzung", "Der%20Zauberberg%20Band%201%202%20%C3%9Cbersetzung")
        assert _filename("???")[0] == "highlights"

    def test_multiline_notes_and_missing_fields(self):
        from cps.progress_syncing.highlight_export import to_markdown
        md = to_markdown([{"book_id": 1, "title": "T", "authors": "", "items": [
            {"chapter": None, "page": None, "time": None, "text": "x", "note": "one\ntwo", "source": "Readest"}]}],
            datetime(2026, 12, 20))
        assert md == ("# T\n\n1 highlight · exported from Calibre-Web Automated on 2026-12-20\n\n"
                      "> x\n\n**Note:** one\ntwo\n\n*Readest*\n")


def test_times_are_the_servers_own(monkeypatch):
    import time
    from datetime import datetime
    from cps.progress_syncing.highlights import _local
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    try:
        assert _local(datetime(2026, 12, 24, 23, 30)) == "2026-12-25T00:30:00"
    finally:
        monkeypatch.undo()
        time.tzset()
    assert _local(None) is None
