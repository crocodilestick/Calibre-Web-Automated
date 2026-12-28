# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Kobo (KEPUB span) positions mapped to KOReader XPointers and web-reader CFIs (#1520).

alice-pg11.kepub.epub is kepubify 5.1.0's output for alice-pg11.epub, as Kobo sync
stores it. Every span must land on the same words in the EPUB.
"""

import html
import importlib
import os
import re
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from cps.progress_syncing import positions as P
from cps.progress_syncing import web_reader

kosync = importlib.import_module("cps.progress_syncing.protocols.kosync")

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "positions"
EPUB = FIXTURES / "alice-pg11.epub"
KEPUB = FIXTURES / "alice-pg11.kepub.epub"
OTHER_EPUB = FIXTURES / "metamorphosis-221.epub"
CHAPTER = "OEBPS/8761230412384829988_11-h-3.htm.html"


def _book(path):
    st = os.stat(path)
    return P._load_book(os.fspath(path), st.st_mtime_ns, st.st_size)


def _spans(member):
    text = zipfile.ZipFile(KEPUB).read(member).decode()
    return [(m.group(1), html.unescape(m.group(2)))
            for m in re.finditer(r'id="(kobo\.\d+\.\d+)">([^<]*)', text)]


@pytest.mark.parametrize("member", [CHAPTER, "OEBPS/8761230412384829988_11-h-10.htm.html"])
def test_every_span_lands_on_its_words(member):
    book = _book(EPUB)
    spans = _spans(member)
    assert len(spans) > 100
    for span, words in spans:
        place = P.kobo_to_position(EPUB, KEPUB, member, span)
        assert place and place["exact"], span
        _item, _chapter, pos = P._pos_from_xpointer(book, place["xpointer"])
        expected = P._visible(words)[:12]
        assert P._visible(pos.text.value[pos.offset:])[:len(expected)] == expected, span
        assert P.xpointer_to_cfi(EPUB, place["xpointer"]) == place["cfi"], span


def test_source_matches_on_the_tail_of_the_path():
    whole = P.kobo_to_position(EPUB, KEPUB, CHAPTER, "kobo.12.1")
    assert P.kobo_to_position(EPUB, KEPUB, CHAPTER.split("/", 1)[1], "kobo.12.1") == whole
    assert P.kobo_to_position(EPUB, KEPUB, "/" + CHAPTER, "kobo.12.1") == whole


def test_kepub_of_another_book_is_not_trusted():
    # Span found, but the text after it differs: no exact place; with no chapter percent, none.
    assert P.kobo_to_position(EPUB, OTHER_EPUB, CHAPTER, "kobo.12.1") is None


def test_chapter_percent_gives_a_paragraph_start():
    place = P.kobo_to_position(EPUB, None, CHAPTER, None, chapter_percent=50)
    assert place and not place["exact"]
    _item, _chapter, pos = P._pos_from_xpointer(_book(EPUB), place["xpointer"])
    assert pos.offset == 0 or P._visible(pos.text.value[:pos.offset]) == ""
    assert "/DocFragment[5]/" in place["xpointer"]


def test_unknown_span_falls_back_to_the_chapter_percent():
    place = P.kobo_to_position(EPUB, KEPUB, CHAPTER, "kobo.9999.1", chapter_percent=10)
    assert place and not place["exact"]


@pytest.mark.parametrize("source, span", [
    (None, "kobo.1.1"), ("OEBPS/nope.html", "kobo.1.1"), (CHAPTER, "not-a-span"), (CHAPTER, None),
])
def test_unplaceable_kobo_positions(source, span):
    assert P.kobo_to_position(EPUB, KEPUB, source, span) is None


# --- web_reader / KOSync wiring -------------------------------------------------

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)


def _mark(at, location=True, pct=42.0):
    return SimpleNamespace(progress_percent=pct, last_modified=at, content_source_progress_percent=30.0,
                           location_value="kobo.12.1" if location else None,
                           location_type="KoboSpan" if location else None,
                           location_source=CHAPTER if location else None)


@pytest.fixture
def library(monkeypatch):
    def setup(mark):
        monkeypatch.setattr(web_reader, "_kobo_mark", lambda _u, _b: mark)
        monkeypatch.setattr(web_reader, "library_epub_path", lambda _b: os.fspath(EPUB))
        monkeypatch.setattr(web_reader, "library_kepub_path", lambda _b: os.fspath(KEPUB))
    return setup


def test_newer_kobo_place_is_offered_to_koreader(library):
    library(_mark(T0 + timedelta(hours=1)))
    row = SimpleNamespace(timestamp=T0)
    offer = web_reader.kosync_place_from_kobo(1, 7, row)
    assert offer["exact"] and offer["progress"].startswith("/body/DocFragment[5]/")
    assert offer["percentage"] == 42.0


def test_kobo_place_without_any_koreader_row(library):
    library(_mark(T0))
    assert web_reader.kosync_place_from_kobo(1, 7, None)["exact"]


@pytest.mark.parametrize("mark", [
    _mark(T0 + timedelta(seconds=3)),            # written by that same KOSync save
    _mark(T0 - timedelta(hours=1)),              # older than KOReader's place
    _mark(T0 + timedelta(hours=1), location=False),  # last written by KOSync or the browser
])
def test_kobo_place_is_not_offered(library, mark):
    library(mark)
    assert web_reader.kosync_place_from_kobo(1, 7, SimpleNamespace(timestamp=T0)) is None


def test_web_reader_opens_at_the_kobo_words(library, monkeypatch):
    library(_mark(T0 + timedelta(hours=1)))
    monkeypatch.setattr(web_reader, "is_koreader_sync_enabled", lambda: False)
    no_bookmarks = SimpleNamespace(filter=lambda *_a: [])
    monkeypatch.setattr(web_reader.ub, "session", SimpleNamespace(query=lambda *_a: no_bookmarks))
    start = web_reader.start_position(SimpleNamespace(id=1), 7, "EPUB", None)
    assert start["source"] == "kobo" and start["cfi"].startswith("epubcfi(")


def test_koreader_save_drops_the_kobo_span_it_overrides(monkeypatch):
    mark = _mark(T0)
    state = SimpleNamespace(current_bookmark=mark)
    book_read = SimpleNamespace(read_status=kosync.ub.ReadBook.STATUS_IN_PROGRESS, kobo_reading_state=state, last_modified=None,
                                times_started_reading=1, last_time_started_reading=None)

    class Q:
        def filter(self, *_a):
            return self

        def first(self):
            return book_read

    monkeypatch.setattr(kosync.ub, "session", SimpleNamespace(query=lambda *_a: Q(), merge=lambda *_a: None))
    kosync.update_book_read_status(SimpleNamespace(id=1), 7, 55.0)
    assert mark.progress_percent == 55.0
    assert mark.location_value is None and mark.location_source is None


# --- web reader place -> Kobo location ------------------------------------------

@pytest.mark.parametrize("member", [CHAPTER, "OEBPS/8761230412384829988_11-h-10.htm.html"])
def test_every_span_round_trips_from_the_web_reader(member):
    for span, words in _spans(member):
        if not P._visible(words):
            continue  # a span holding only a line break: the next span starts at the same words
        cfi = P.kobo_to_position(EPUB, KEPUB, member, span)["cfi"]
        place = P.cfi_to_kobo(EPUB, KEPUB, cfi)
        assert place and place["span"] == span and place["source"] == member, span
        assert 0 <= place["chapter_percent"] < 100


def test_a_place_inside_a_sentence_gives_that_sentence():
    book = _book(EPUB)
    start = P.kobo_to_position(EPUB, KEPUB, CHAPTER, "kobo.12.1")
    _item, _chapter, pos = P._pos_from_xpointer(book, start["xpointer"])
    # Five characters further into the same sentence
    later = start["cfi"].rsplit(":", 1)
    cfi = "{}:{})".format(later[0], int(later[1].rstrip(")")) + 5)
    assert P.cfi_to_kobo(EPUB, KEPUB, cfi)["span"] == "kobo.12.1"


@pytest.mark.parametrize("kepub, cfi", [
    (OTHER_EPUB, None),               # KEPUB of another book: text does not match
    (None, None),                     # no KEPUB yet
    (KEPUB, "epubcfi(/6/999!/4/2/1:0)"),  # not in the book
    (KEPUB, "not a cfi"),
])
def test_unplaceable_web_places(kepub, cfi):
    if cfi is None:
        cfi = P.kobo_to_position(EPUB, KEPUB, CHAPTER, "kobo.12.1")["cfi"]
    assert P.cfi_to_kobo(EPUB, kepub, cfi) is None


def test_web_reader_save_gives_the_kobo_a_location(library, monkeypatch):
    mark = _mark(T0, location=False)
    library(mark)
    monkeypatch.setattr(web_reader.ub, "session", SimpleNamespace(commit=lambda: None, rollback=lambda: None))
    cfi = P.kobo_to_position(EPUB, KEPUB, CHAPTER, "kobo.34.18")["cfi"]
    web_reader._give_kobo_the_place(1, 7, cfi)
    assert (mark.location_value, mark.location_type, mark.location_source) == ("kobo.34.18", "KoboSpan", CHAPTER)
    assert 0 < mark.content_source_progress_percent < 100
    # And the web reader / KOReader read the same words back from it
    assert web_reader.kobo_place(7, mark)["cfi"] == cfi


def test_koreader_save_gives_the_kobo_a_location(library, monkeypatch):
    # KOReader read on device: its xpointer becomes the Kobo's span, not just a percentage,
    # or the Kobo opens at the cover and sends that back as 0% on close.
    mark = _mark(T0, location=False)
    library(mark)
    monkeypatch.setattr(web_reader.ub, "session", SimpleNamespace(commit=lambda: None, rollback=lambda: None))
    cfi = P.kobo_to_position(EPUB, KEPUB, CHAPTER, "kobo.34.18")["cfi"]
    xpointer = P.cfi_to_xpointer(EPUB, cfi)
    assert xpointer and xpointer.startswith("/body/DocFragment[")
    kosync._give_kobo_koreader_place(1, 7, xpointer)
    assert (mark.location_type, mark.location_source) == ("KoboSpan", CHAPTER)
    assert web_reader.kobo_place(7, mark)["cfi"] == cfi


def test_koreader_save_of_a_page_number_keeps_the_percentage_only(library, monkeypatch):
    mark = _mark(T0, location=False)
    library(mark)
    kosync._give_kobo_koreader_place(1, 7, "12")  # a PDF page, not an xpointer
    assert mark.location_value is None


def test_web_reader_save_without_a_kepub_keeps_the_percentage_only(library, monkeypatch):
    mark = _mark(T0, location=False)
    library(mark)
    monkeypatch.setattr(web_reader, "library_kepub_path", lambda _b: None)
    web_reader._give_kobo_the_place(1, 7, "epubcfi(/6/10!/4/2/12/1:1)")
    assert mark.location_value is None


@pytest.fixture
def split_kepub(tmp_path):
    """The fixture KEPUB with CHAPTER cut in two, as Calibre's KEPUB output names the parts."""
    from lxml import etree
    root = etree.fromstring(zipfile.ZipFile(KEPUB).read(CHAPTER))
    body = root.find("{http://www.w3.org/1999/xhtml}body")
    kids = list(body)
    stem, ext = CHAPTER.rsplit(".", 1)
    names = ["{}_split_{:03d}.{}".format(stem, n, ext) for n in (0, 1)]
    parts = []
    for keep in (kids[:len(kids) // 2], kids[len(kids) // 2:]):
        for child in list(body):
            body.remove(child)
        for child in keep:
            body.append(child)
        parts.append(etree.tostring(root, xml_declaration=True, encoding="utf-8"))
    path = tmp_path / "split.kepub"
    with zipfile.ZipFile(KEPUB) as src, zipfile.ZipFile(path, "w") as out:
        for info in src.infolist():
            if info.filename != CHAPTER:
                out.writestr(info, src.read(info.filename))
        for name, data in zip(names, parts):
            out.writestr(name, data)
    second = {s for s, w in re.findall(r'id="(kobo\.\d+\.\d+)">([^<]*)', parts[1].decode()) if P._visible(html.unescape(w))}
    return path, names, second


def test_split_chapters_map_both_ways(split_kepub):
    path, names, second = split_kepub
    assert len(second) > 20
    for span in sorted(second):
        whole = P.kobo_to_position(EPUB, KEPUB, CHAPTER, span)
        place = P.kobo_to_position(EPUB, path, names[1], span)
        assert place and place["exact"] and place["cfi"] == whole["cfi"], span
        back = P.cfi_to_kobo(EPUB, path, whole["cfi"])
        assert back["source"] == names[1] and back["span"] == span, span


# Kobo highlights as ranges (KOReader's pos0/pos1): each end is a span and a character
# offset into that span's text, as the Kobo's Reading Services annotations send them.

def _kobo_path(span):
    return "span#" + span.replace(".", "\\.")


def _range(start, start_char, end, end_char, text=None, epub=EPUB, kepub=KEPUB, source=CHAPTER):
    return P.kobo_range_to_positions(epub, kepub, source, _kobo_path(start), start_char,
                                     _kobo_path(end), end_char, text)


def _text_between(book, pos0, pos1):
    _i, chapter, a = P._pos_from_xpointer(book, pos0)
    _j, _c, b = P._pos_from_xpointer(book, pos1)
    out, inside = [], False
    for _parent, ordinal, text in P._walk(chapter.body):
        if ordinal is None:
            continue
        here = text
        if a.text and _parent is a.text.parent and ordinal == a.text.ordinal:
            inside, here = True, text[a.offset:]
        if inside and _parent is b.text.parent and ordinal == b.text.ordinal:
            cut = b.offset - (a.offset if here is not text else 0)
            out.append(here[:cut])
            break
        if inside:
            out.append(here)
    return "".join(out)


def test_kobo_highlight_maps_to_the_same_words():
    book = _book(EPUB)
    # "I’ll" + " soon make you dry\nenough!” ": the words up to "dry".
    found = _range("kobo.4.2", 0, "kobo.4.3", 18, "I’ll soon make you dry")
    assert found and found["pos0"].startswith("/body/DocFragment[5]/")
    assert P._visible(_text_between(book, found["pos0"], found["pos1"])) == P._visible("I’ll soon make you dry")
    assert P.cfi_range_to_xpointers(EPUB, found["cfi"]) == (found["pos0"], found["pos1"])


def test_kobo_highlights_from_every_span_pair_land_on_their_words():
    book = _book(EPUB)
    spans = [(s, w) for s, w in _spans(CHAPTER) if len(P._visible(w)) > 2]
    for (s0, w0), (s1, w1) in zip(spans[::5], spans[2::5]):
        found = _range(s0, 1, s1, len(w1) - 1)
        assert found, (s0, s1)
        got = P._visible(_text_between(book, found["pos0"], found["pos1"]))
        assert got.startswith(P._visible(w0[1:])) and got.endswith(P._visible(w1[:-1])), (s0, s1, got)


def test_kobo_highlight_with_other_words_is_refused():
    assert _range("kobo.4.2", 0, "kobo.4.3", 18, "something else entirely") is None
    assert _range("kobo.4.3", 5, "kobo.4.2", 0) is None  # ends the wrong way round
    assert _range("kobo.4.2", 0, "kobo.999.1", 3) is None
    assert _range("kobo.4.2", "x", "kobo.4.3", 18) is None
    assert _range("kobo.4.2", 0, "kobo.4.3", 18, epub=OTHER_EPUB) is None
    assert _range("kobo.4.2", 0, "kobo.4.3", 18, kepub=None) is None


# The other way: a web reader or KOReader highlight as the span of a Kobo annotation.

def _kobo_words(span):
    """The words a Kobo span names, read straight from the KEPUB's markup."""
    ids = [(i, w) for i, w in _spans(span["chapterFilename"])]
    names = [i for i, _w in ids]
    first, last = (names.index(P._kobo_span_id(span[k])) for k in ("startPath", "endPath"))
    words = [w for _i, w in ids[first:last + 1]]
    words[-1] = words[-1][:span["endChar"]]
    words[0] = words[0][span["startChar"]:]
    return "".join(words)


def test_highlights_go_to_the_kobo_on_the_same_words():
    spans = [(s, w) for s, w in _spans(CHAPTER) if len(P._visible(w)) > 2]
    for (s0, w0), (s1, w1) in zip(spans[::5], spans[2::5]):
        found = _range(s0, 1, s1, len(w1) - 1)
        for place in ({"cfi": found["cfi"]}, {"pos0": found["pos0"], "pos1": found["pos1"]}):
            span = P.range_to_kobo(EPUB, KEPUB, **place)
            assert span and span["chapterFilename"] == CHAPTER, (s0, s1)
            words = P._visible(_kobo_words(span))
            assert words.startswith(P._visible(w0[1:])) and words.endswith(P._visible(w1[:-1])), (s0, s1, words)
            assert 0 <= span["chapterProgress"] < 1
            back = P.kobo_range_to_positions(EPUB, KEPUB, span["chapterFilename"], span["startPath"],
                                             span["startChar"], span["endPath"], span["endChar"], words)
            assert back == found


def test_a_highlight_that_is_not_in_the_kepub_stays_off_the_kobo():
    found = _range("kobo.4.2", 0, "kobo.4.3", 18)
    assert P.range_to_kobo(EPUB, OTHER_EPUB, found["cfi"]) is None
    assert P.range_to_kobo(EPUB, None, found["cfi"]) is None
    assert P.range_to_kobo(EPUB, KEPUB) is None
    assert P.range_to_kobo(EPUB, KEPUB, "epubcfi(/6/4!/4/2/1:0)") is None  # a point, not a range


def test_the_kobo_gets_the_name_the_manifest_gives_a_file(tmp_path):
    # Seen on a Libra Colour: it names a chapter "OEBPS/../OEBPS/x.xhtml" when the manifest does.
    kepub = tmp_path / "book.kepub"
    with zipfile.ZipFile(kepub, "w") as archive:
        archive.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                         '<rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>')
        archive.writestr("OEBPS/content.opf", '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
                         '<item id="a" href="../OEBPS/one.xhtml"/><item id="b" href="part%20two.xhtml"/>'
                         '</manifest></package>')
    assert P._name_in_manifest(kepub, "OEBPS/one.xhtml") == "OEBPS/../OEBPS/one.xhtml"
    assert P._name_in_manifest(kepub, "OEBPS/part two.xhtml") == "OEBPS/part%20two.xhtml"
    assert P._name_in_manifest(kepub, "OEBPS/other.xhtml") == "OEBPS/other.xhtml"
