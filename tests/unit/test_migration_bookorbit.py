# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cps.migration.bookorbit: a BookOrbit dump becomes a Source.

The fixture comes from a real BookOrbit (main, 26 December 2026) that holds public domain
books and made-up accounts, cut down to the tables the reader uses.
"""

import importlib
import json
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DUMP = ROOT / "tests" / "fixtures" / "migration" / "bookorbit.sql"


def _load():
    # As its own package, without the web app around it.
    package = types.ModuleType("migration_under_test")
    package.__path__ = [str(ROOT / "cps" / "migration")]
    sys.modules[package.__name__] = package
    return importlib.import_module(package.__name__ + ".bookorbit")


bookorbit = _load()


@pytest.fixture(scope="module")
def source():
    return bookorbit.read(DUMP)


@pytest.fixture
def changed(tmp_path):
    """Reads the dump after replacing text in it."""
    def read(*replacements, encoding="utf-8"):
        text = DUMP.read_text(encoding="utf-8")
        for old, new in replacements:
            assert old in text
            text = text.replace(old, new)
        path = tmp_path / "dump.sql"
        path.write_bytes(text.encode(encoding))
        return bookorbit.read(path)
    return read


def named(items, name):
    return next(i for i in items if getattr(i, "title", None) == name or getattr(i, "name", None) == name)


def left(source, what):
    return {item.user: item.count for item in source.left_out if item.what == what}


def test_a_book_edited_in_bookorbit(source):
    book = named(source.books, "Alice in Wonderland (my edit)")
    assert book.authors == ["Lewis Carroll", "John Tenniel"]
    assert (book.series, book.series_index, book.publisher, book.pubdate) == ("Alice", 1.0, "Macmillan", "1865-11-26")
    assert book.tags == ["Fantasy", "favourite", "kids"]
    assert book.identifiers == {"isbn": "9780141439761", "goodreads": "24213", "hardcover-slug": "alices-adventures"}
    assert book.cover == "covers/6/ebook/cover_extracted.*"
    assert [f.fmt for f in book.files] == ["EPUB", "MOBI"]
    # The file's present fingerprint first, then the one from before BookOrbit wrote into it.
    assert book.files[0].checksums == ["4c7e5c4fd44bb3f3a7679f954842a667", "648d532e2f2bee14e6929949ec2ad4d0"]


def test_a_comma_in_a_tag_does_not_make_two(source):
    # calibre would split it, and so would CWA's list of denied tags.
    assert "Horror; adult" in named(source.books, "A Christmas Carol in Prose; Being a Ghost Story of Christmas").tags
    assert named(source.users, "maria").denied_tags == ["Horror; adult"]


def test_accounts(source):
    admin, maria = named(source.users, "jackadmin"), named(source.users, "maria")
    assert (admin.admin, admin.upload, admin.edit, admin.libraries) == (True, True, True, None)
    assert (maria.admin, maria.download, maria.upload, maria.edit) == (False, True, False, False)
    assert maria.libraries == ["1"]
    assert maria.allowed_tags == ["Fantasy"]
    assert maria.password_hash.startswith("$2b$12$") and not maria.sso
    assert maria.kosync_md5 == "5f4dcc3b5aa765d61d8327deb882cf99"
    assert maria.ereader_mail == "maria@kindle.example"   # and not the friend's


def test_an_identity_provider_account_has_no_password(changed):
    hashed = "$2b$12$" + "x" * 53
    source = changed((hashed + "\tt\tf\t", "!\tt\tf\t"), ("\tnone\t0\tlocal\t", "\tnone\t0\toidc\t"))
    maria = named(source.users, "maria")
    assert maria.sso and maria.password_hash is None


def test_a_shared_account_has_no_password_that_anybody_knows(changed):
    maria = named(changed(("\tnone\t0\tlocal\t", "\tnone\t0\tshared\t")).users, "maria")
    assert maria.password_hash is None and not maria.sso


def test_collections_keep_their_order(source):
    shelf = named(source.shelves, "jack favourites")
    assert (shelf.user, shelf.books, shelf.public, shelf.kobo_sync) == ("1", ["1", "6", "3"], True, True)


def test_statuses_cwa_lacks_become_shelves(source):
    assert {s.name: s.books for s in source.shelves if s.id.startswith("status-")} == {
        "Want to read": ["1"], "Abandoned": ["3"], "On hold": ["5"]}
    states = {(s.user, s.book): s for s in source.statuses}
    assert ("1", "1") not in states and ("1", "3") not in states
    assert states["1", "5"].status == "in_progress"
    assert states["1", "8"].status == "finished"
    assert states["1", "8"].finished == datetime(2026, 11, 20, tzinfo=timezone.utc)


def test_a_status_joins_a_private_collection_of_that_name(changed):
    source = changed(("maria favourites", "on HOLD"), ("1\t5\ton_hold", "2\t5\ton_hold"))
    assert named(source.shelves, "on HOLD").books == ["8", "5"]
    assert not [s for s in source.shelves if s.name == "On hold"]


def test_a_status_is_not_shown_on_a_public_shelf(changed):
    source = changed(("jack favourites", "On hold"))
    assert [(s.public, s.books) for s in source.shelves if s.name == "On hold"] == [
        (True, ["1", "6", "3"]), (False, ["5"])]


def test_places(source):
    places = {(p.user, p.book): p for p in source.places}
    assert (places["1", "6"].cfi, places["1", "6"].fraction) == ("epubcfi(/6/6!/4/2/8/7:68)", 0.125)
    assert (places["2", "2"].page, places["2", "7"].page) == (1, 2)
    assert (places["1", "4"].seconds, places["1", "4"].file) == (30.0, "4")


def test_the_place_in_a_later_audio_file(changed):
    # CWA keeps the first MP3 only, and second 30 of the next one is somewhere else in it.
    place = next(p for p in changed(("1\t4\t25\t4\t30\t", "1\t4\t62.5\t6\t30\t")).places if p.book == "4")
    assert (place.fraction, place.seconds) == (0.625, None)


def test_highlights(source):
    assert [(h.user, h.text, h.color, h.note) for h in source.highlights] == [
        ("1", "for it flashed across her mind", "yellow", "jack note"),
        ("2", "for it flashed across her mind", "yellow", "maria note"),
        ("1", "I have seldom heard", "red", None),
        ("1", "two\nlines\tand a \\ slash", "red", None)]
    assert source.highlights[0].cfi == "epubcfi(/6/6!/4/2/8,/7:68,/7:98)"


XPOINTER = ("2\t2\t\\N\tcfi\tepubcfi(/6/6!/4/2/8,/7:68,/7:98)\t\\N\texact",
            "2\t2\t7\txpointer\t/body/DocFragment[3]/body/p/text().3\t/body/DocFragment[3]/body/p/text().9\texact")


def test_a_highlight_from_koreader_that_was_never_opened_in_the_web_reader(changed):
    # BookOrbit works out the CFI only then; the row's own clock says when it was made.
    source = changed(XPOINTER, ("\tweb\t1\t\\N\t\\N\t", "\tkoreader\t1\t\\N\t2026-12-01 10:00:00\t"))
    mark = next(h for h in source.highlights if h.user == "2")
    assert (mark.cfi, mark.file) == (None, "7")
    assert mark.xpointers == ("/body/DocFragment[3]/body/p/text().3", "/body/DocFragment[3]/body/p/text().9")
    assert mark.created == datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    assert not left(source, "unplaced_highlights")


def test_a_koreader_highlight_without_an_end_has_no_place(changed):
    source = changed((XPOINTER[0], XPOINTER[1].replace("/body/DocFragment[3]/body/p/text().9", "\\N")))
    assert left(source, "unplaced_highlights") == {"2": 1}


def test_a_place_from_a_kobo(changed):
    # With two-way sync off, which is how BookOrbit comes, it has no CFI.
    row = "\t2\t12.5\t{}\t\\N\t\\N\t2026-12-26 12:00:00.158+00\t{}\t"
    source = changed((row.format("epubcfi(/6/6!/4/2/8/7:68)", "\\N\t\\N\t\\N\t\\N"),
                      row.format("\\N", "OEBPS/two.xhtml\tKoboSpan\tkobo.4.1\t37.5")))
    place = next(p for p in source.places if (p.user, p.book) == ("2", "6"))
    assert (place.cfi, place.kobo, place.fraction) == (None, ("OEBPS/two.xhtml", 37.5), 0.125)


def test_a_rating_and_a_note_make_one_review(source):
    reviews = {(r.user, r.book): r for r in source.reviews}
    assert len(source.reviews) == len(reviews) == 3
    both = reviews["1", "6"]
    assert (both.rating, both.text) == (10, "Read to the kids")
    assert both.changed == datetime(2026, 12, 26, 12, 0, 0, 344000, tzinfo=timezone.utc)    # the later of the two
    assert (reviews["1", "8"].rating, reviews["1", "8"].text) == (9, None)     # four and a half stars


def test_reviews_without_half_stars_or_words(changed):
    source = changed(("rating_exact", "rating_other"), ("Read to the kids", "  "))
    assert {(r.user, r.book): (r.rating, r.text) for r in source.reviews} == {
        ("1", "6"): (10, None), ("1", "8"): (10, None), ("2", "8"): (10, None)}


def rows_of(table, *rows):
    """Replaces what the dump holds of a table."""
    text = DUMP.read_text(encoding="utf-8")
    start = text.index("COPY public.{} (".format(table))
    start = text.index("\n", start) + 1
    names = text[text.rindex("(", 0, start) + 1:text.rindex(")", 0, start)].split(", ")
    end = text.index("\\.\n", start)
    lines = "".join("\t".join(row.get(name, "\\N") for name in names) + "\n" for row in rows)
    head = text[text.rindex("COPY", 0, start):start]
    return head + text[start:end] + "\\.\n", head + lines + "\\.\n"


def test_bookmarks(source, changed):
    mark, = source.bookmarks
    assert (mark.user, mark.book, mark.file, mark.title) == ("1", "6", "7", "Rabbit hole")
    assert mark.cfi == "epubcfi(/6/6!/4/2/8/7:68)" and mark.created.isoformat() == "2026-12-26T12:00:00.283349+00:00"
    row = {"user_id": "2", "book_id": "6", "title": "T", "created_at": "2026-12-01 10:00:00+00"}
    source = changed(rows_of("bookmarks", {**row, "cfi": "epubcfi(/6/2!/4)", "note": "Mine"},
                             {**row, "cfi": "epubcfi(/6/4!/4)", "deleted_at": "2026-12-02 10:00:00+00"},
                             {**row, "position_seconds": "12.5"}, {**row, "page_index": "3"}))
    assert [(m.cfi, m.note, m.file) for m in source.bookmarks] == [("epubcfi(/6/2!/4)", "Mine", None)]
    assert left(source, "bookmarks") == {"2": 2}


def test_reading_sessions(source, changed):
    assert source.sessions == []
    row = {"user_id": "2", "book_id": "6", "started_at": "2026-12-01 23:50:00.5+01", "ended_at": "2026-12-02 00:30:00+01",
           "duration_seconds": "1800", "progress_delta": "4.5", "end_progress": "20"}
    source = changed(rows_of(
        "reading_sessions", {**row, "id": "1", "source": "koreader"},
        {**row, "id": "2", "source": "kobo", "sync_interval_started_at": "2026-11-01 10:00:00+00"},
        {**row, "id": "3", "source": "ios", "progress_delta": "\\N"}, {**row, "id": "4", "source": "manual", "end_progress": "2"},
        {**row, "id": "5", "duration_seconds": "0"}, {**row, "id": "6", "end_progress": "\\N"}))
    assert [(s.key, s.source, s.timed, s.start_percent, s.end_percent) for s in source.sessions] == [
        ("bookorbit:1", "koreader", True, 15.5, 20), ("bookorbit:2", "kobo", False, 15.5, 20),
        ("bookorbit:3", "web", True, None, 20), ("bookorbit:4", "web", True, 0, 2), ("bookorbit:6", "web", True, None, None)]
    first = source.sessions[0]
    assert (first.user, first.book, first.seconds) == ("2", "6", 1800)
    assert first.started.isoformat() == "2026-12-01T23:50:00.500000+01:00" and first.ended > first.started


@pytest.mark.parametrize("settings, goal", [
    ('{"dashboardConfig": {"readingGoal": 24, "widgets": []}}', 24), ('{"dashboardConfig": {"readingGoal": null}}', None),
    ('{"dashboardConfig": {"readingGoal": 0}}', None), ('{"dashboardConfig": {"readingGoal": "24"}}', None),
    ('{"dashboardConfig": null}', None), ("[]", None), ("{}", None)])
def test_yearly_goal(changed, settings, goal):
    source = changed(("\t2\t0\t\\N\t{}\t", "\t2\t0\t\\N\t" + settings + "\t"))
    assert {u.name: u.goal for u in source.users} == {"maria": goal, "jackadmin": None}


def test_what_stays_behind_is_counted(source):
    assert left(source, "pdf_highlights") == {"1": 1}
    assert left(source, "journal_entries") == {"2": 1}
    assert not left(source, "bookmarks") and not left(source, "reading_sessions")
    assert not left(source, "ratings") and not left(source, "book_notes")
    assert left(source, "custom_fields") == left(source, "subtitles") == {None: 1}
    assert left(source, "smart_scopes") == {}


def short(rule):
    if "condition" in rule:
        return {rule["condition"]: [short(r) for r in rule["rules"]]}
    return rule["id"], rule["operator"], rule["value"]


def test_a_scope_becomes_a_magic_shelf(source):
    assert [s.name for s in source.magic_shelves] == ["Dickens", "Read fantasy", "Long books"]
    assert short(named(source.magic_shelves, "Read fantasy").rules) == {"AND": [
        {"OR": [("read_status", "equal", 1), ("read_status", "equal", 2)]},
        {"OR": [("tag", "in", ["Fantasy"]), ("title", "begins_with", "Al")]}]}


@pytest.fixture
def scope(changed):
    """Reads one scope of maria's with this rule, and what else the dump should hold."""
    def read(rule, *more):
        row = {"id": "9", "user_id": "2", "name": "Mine", "filter": json.dumps({"type": "group", "join": "AND", "rules": [
            {"type": "rule", "field": "title", "operator": "contains", "value": "a"}, {"type": "rule", **rule}]}),
            "is_public": "f"}
        return changed(rows_of("smart_scopes", row), *more)
    return read


def asks(field, operator, value=None, to=None):
    return {"field": field, "operator": operator, "value": value, "valueTo": to}


IN_SERIES = ("series", "is_not_empty", None)


@pytest.mark.parametrize("rule, expected", [
    (asks("language", "includesAny", ["en", "de"]), ("language", "in", ["en", "de"])),
    (asks("language", "isEmpty"), ("language", "is_empty", None)),
    (asks("description", "isNotEmpty"), ("comments", "is_not_empty", None)),
    (asks("cover", "isMissing"), ("has_cover", "equal", 0)),
    (asks("pageCount", "gt", 400), ("pages", "greater", 400)),
    (asks("pageCount", "between", 200, 400), {"AND": [("pages", "greater_or_equal", 200), ("pages", "less_or_equal", 400)]}),
    (asks("seriesIndex", "eq", "1"), {"AND": [IN_SERIES, ("series_index", "equal", 1)]}),
    (asks("seriesIndex", "lt", 2.5), {"AND": [IN_SERIES, ("series_index", "less", 2.5)]}),
    (asks("publishedDate", "before", "2020-05-01"), ("pubdate", "older_than", "2020-05-01")),
    (asks("publishedDate", "between", "2020-01-01", "2020-12-31"),
     {"AND": [("pubdate", "newer_than", "2019-12-31"), ("pubdate", "older_than", "2021-01-01")]}),
    (asks("publishedDate", "withinLast", 30), ("pubdate", "newer_than", "30")),
    (asks("publishedDate", "moreThanAgo", 365), ("pubdate", "older_than", "364")),     # today is the first day
    (asks("publishedDate", "isEmpty"), ("pubdate", "is_empty", None)),
    (asks("publishedYear", "eq", 1999), {"AND": [("pubdate", "newer_than", "1998-12-31"), ("pubdate", "older_than", "2000-01-01")]}),
    (asks("publishedYear", "notEq", 1999), {"OR": [("pubdate", "older_than", "1999-01-01"), ("pubdate", "newer_than", "1999-12-31")]}),
    (asks("publishedYear", "gte", 1999), ("pubdate", "newer_than", "1998-12-31")),
    (asks("publishedYear", "lte", 1999), ("pubdate", "older_than", "2000-01-01")),
    # From the first moment of the day, so the day itself is after it.
    (asks("addedAt", "after", "2026-03-01"), ("timestamp", "newer_than", "2026-02-28")),
    (asks("addedAt", "before", "2026-03-01"), ("timestamp", "older_than", "2026-03-01")),
    (asks("addedAt", "withinLast", "7"), ("timestamp", "newer_than", "7")),
    (asks("rating", "gte", 4), ("my_rating", "greater_or_equal", 7)),                  # three and a half counts as four
    (asks("rating", "eq", 5), {"AND": [("my_rating", "greater_or_equal", 9), ("my_rating", "less_or_equal", 10)]}),
    (asks("rating", "lt", 3), ("my_rating", "less", 5)),
    (asks("rating", "isEmpty"), ("my_rating", "is_empty", None)),
    (asks("fileSize", "gt", 5 * 1024 * 1024), ("file_size", "greater", 5)),
    (asks("collection", "includesAny", ["maria favourites", "jack favourites"]), {"OR": [("shelf", "equal", "2"), ("shelf", "equal", "1")]}),
    (asks("collection", "excludesAll", ["maria favourites"]), ("shelf", "not_equal", "2")),
])
def test_rules_that_mean_the_same(scope, rule, expected):
    shelf, = scope(rule).magic_shelves
    assert short(shelf.rules) == {"AND": [("title", "contains", "a"), expected]}


@pytest.mark.parametrize("rule", [
    asks("narrator", "includesAny", ["Stephen Fry"]), asks("seriesStatus", "hasGaps"), asks("custom:12", "eq", "x"),
    asks("genre", "isEmpty"), asks("collection", "includesAny", ["gone"]), asks("collection", "isEmpty"),
    asks("seriesIndex", "gt", "1.10"), asks("seriesIndex", "isEmpty"), asks("pageCount", "isEmpty"),
    asks("pageCount", "between", 200), asks("publishedDate", "after", "2026-03-01T10:00:00Z"),
    asks("publishedDate", "before", "2026-02-30"), asks("publishedYear", "eq", 99999), asks("addedAt", "withinLast", 0.5),
    asks("rating", "gte", 0), asks("fileSize", "eq", 100), asks("readStatus", "includesAny", ["skimmed"]),
    asks("readStatus", "isEmpty")])
def test_a_rule_without_a_match_keeps_the_scope_behind(scope, rule):
    source = scope(rule)
    assert source.magic_shelves == []
    row, = [row for row in source.left_out if row.what == "smart_scopes"]
    assert (row.user, row.name, row.count, row.rule) == ("2", "Mine", 1, rule["field"])


def status(book, value, finished="\\N"):
    return {"id": book, "user_id": "2", "book_id": book, "status": value, "source": "manual", "finished_at": finished,
            "updated_at": "2026-12-26 12:00:00+00", "created_at": "2026-12-26 12:00:00+00"}


@pytest.mark.parametrize("operator, value, expected", [
    ("includesAny", ["read"], ("read_status", "equal", 1)),
    ("excludesAll", ["read", "skimmed"], ("read_status", "not_equal", 1)),
    ("includesAny", ["reading"], {"AND": [("read_status", "equal", 2), ("shelf", "not_equal", "status-2-want_to_read"), ("shelf", "not_equal", "status-2-on_hold")]}),
    ("excludesAll", ["reading"], {"OR": [("read_status", "not_equal", 2), ("shelf", "equal", "status-2-want_to_read"), ("shelf", "equal", "status-2-on_hold")]}),
    ("includesAny", ["on_hold", "reading"], {"OR": [("shelf", "equal", "status-2-on_hold"), {"AND": [
        ("read_status", "equal", 2), ("shelf", "not_equal", "status-2-want_to_read")]}]}),
    ("includesAny", ["abandoned"], ("shelf", "equal", "status-2-abandoned")),
    ("includesAny", ["unread"], {"AND": [{"AND": [("read_status", "not_equal", 1), ("read_status", "not_equal", 2)]},
                                         ("shelf", "not_equal", "status-2-want_to_read"), ("shelf", "not_equal", "status-2-on_hold")]}),
    ("excludesAll", ["unread"], {"OR": [{"OR": [("read_status", "equal", 1), ("read_status", "equal", 2)]},
                                        ("shelf", "equal", "status-2-want_to_read"), ("shelf", "equal", "status-2-on_hold")]}),
])
def test_a_status_that_is_a_shelf_here(scope, operator, value, expected):
    source = scope(asks("readStatus", operator, value),
                   rows_of("user_book_status", status("1", "on_hold"), status("2", "want_to_read"), status("3", "read")))
    shelf, = source.magic_shelves
    assert short(shelf.rules) == {"AND": [("title", "contains", "a"), expected]}
    # One that no book is on comes along for the rule.
    assert [s.books for s in source.shelves if s.id == "status-2-abandoned"] == ([[]] if value == ["abandoned"] else [])


def test_a_status_shelf_that_is_also_a_collection(scope):
    collection = {"id": "7", "user_id": "2", "name": "on hold", "is_public": "f", "sync_to_kobo": "f"}
    source = scope(asks("readStatus", "includesAny", ["on_hold"]), rows_of("collections", collection))
    assert [row.rule for row in source.left_out if row.name] == ["readStatus"]


def test_progress_and_finish_dates_only_where_both_agree(scope):
    day = "2026-12-20 00:00:00+00"
    opened = {"id": "1", "user_id": "2", "book_file_id": "3", "percentage": "98", "updated_at": day}
    for row, percent, moves in ((status("3", "read", day), "98", False), (status("3", "read", day), "100", True),
                                (status("3", "reading"), "98", True)):
        more = rows_of("user_book_status", row), rows_of("reading_progress", {**opened, "percentage": percent})
        assert bool(scope(asks("readProgress", "isInProgress"), *more).magic_shelves) == moves
    for row, moves in ((status("3", "read", day), True), (status("3", "read"), False), (status("3", "rereading", day), False)):
        found = scope(asks("finishedAt", "after", "2026-01-01"), rows_of("user_book_status", row)).magic_shelves
        assert bool(found) == moves


def test_a_size_only_where_one_file_speaks_for_the_book(scope):
    book = {"id": "1", "library_id": "1", "primary_file_id": "1", "status": "present", "added_at": "2026-12-26 12:00:00+00"}
    files = [{"id": n, "book_id": "1", "absolute_path": "/books/a." + fmt, "size_bytes": size, "format": fmt, "role": "content"}
             for n, fmt, size in (("1", "epub", "1000"), ("2", "pdf", "9000"))]
    for limit, moves in ((500, True), (5000, False), (10000, True)):
        source = scope(asks("fileSize", "gt", limit), rows_of("books", book), rows_of("book_files", *files))
        assert bool(source.magic_shelves) == moves


@pytest.mark.parametrize("value, color", [
    ("yellow", "yellow"), ("#38BDF8", "blue"), ("PINK", "red"), ("#ff0000", "red"), ("#00aa66", "green"),
    ("#6600ff", "violet"), ("#000000", "yellow"), ("", "yellow"), ("nonsense", "yellow")])
def test_colors(value, color):
    assert bookorbit.highlight_color(value, bookorbit.COLORS) == color


@pytest.mark.parametrize("value, index", [("3", 3), ("1.5", 1.5), ("4-6", 4), ("Annual", None), (None, None)])
def test_series_index(value, index):
    assert bookorbit._series_index(value) == index


@pytest.mark.parametrize("value", ["2026-12-26 11:59:59.3+00", "2026-12-26 17:29:59.300000+05:30", "2026-12-26 11:59:59.3+00:00"])
def test_times(value):
    assert bookorbit._time(value) == datetime(2026, 12, 26, 11, 59, 59, 300000, tzinfo=timezone.utc)


def test_windows_line_ends(changed, source):
    assert changed(("\n", "\r\n")) == source


def code(call, *args, **kwargs):
    with pytest.raises(bookorbit.SourceError) as error:
        call(*args, **kwargs)
    return error.value.code


def test_dumps_that_cannot_be_read(changed, tmp_path):
    text = DUMP.read_text(encoding="utf-8")
    for content, expected in (
            (b"PGDMP\x01\x0e", "custom_format"),
            (text.encode("utf-16"), "powershell"),
            (b"-- MariaDB dump 10.19", "not_a_dump"),
            (b"", "not_a_dump"),
            (text[:text.index("COPY public.users") + 900].encode(), "incomplete"),
            (text.replace("-- PostgreSQL database dump complete", "").encode(), "incomplete"),
            (text.replace("COPY public.", "COPY public.other_").encode(), "other_app"),
            (text.replace("Macmillan", "Macmillan\xe9").encode("latin-1"), "encoding"),
            (text.replace("COPY public.annotations ", "COPY public.marks ").encode(), "version"),
            (text.replace("absolute_path", "file_path").encode(), "version"),
            (text.replace("\nmaria", "").replace("\tmaria\tMaria\t", "\tmaria\t").encode(), "damaged"),
            (text.replace("'UTF8'", "'LATIN1'").encode(), "encoding")):
        path = tmp_path / "bad.sql"
        path.write_bytes(content)
        assert code(bookorbit.read, path) == expected
    assert code(bookorbit.read, tmp_path / "missing.sql") == "unreadable"


def test_recognises(tmp_path):
    assert bookorbit.recognises(DUMP)
    other = tmp_path / "other.sql"
    other.write_text("-- MariaDB dump 10.19")
    assert not bookorbit.recognises(other)


def test_what_an_older_bookorbit_lacks(changed):
    # 2.0 has no public collections, and one cover for each book, in the book's own folder.
    source = changed(("COPY public.smart_scopes ", "COPY public.scopes "), ("COPY public.book_covers ", "COPY public.x "),
                     ("updated_at, is_public, cover_aspect_ratio", "updated_at, other, cover_aspect_ratio"))
    assert source.magic_shelves == [] and not any(shelf.public for shelf in source.shelves)
    assert named(source.books, "Metamorphosis").cover == "covers/3/cover_extracted.*"
    assert named(source.books, "Audio Tale").cover is None
