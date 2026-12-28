# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cps/migration/grimmory.py: magic shelf rules, and moods and age ratings as tags."""

import json

import pytest

from cps.migration import grimmory
from cps.migration.model import Shelf

pytestmark = pytest.mark.unit

SHELVES = [Shelf(id="4", user="2", name="Beach", books=["1"]), Shelf(id="5", user="1", name="House", books=[], public=True),
           Shelf(id="6", user="1", name="Mine", books=[]), Shelf(id="status-2-ABANDONED", user="2", name="Abandoned", books=["3"])]


READING = [{"book_id": "1", "read_status": "READ", "epub_progress_percent": "97"}, {"book_id": "2", "read_status": "READING"},
           {"book_id": "3", "read_status": "ABANDONED"}]


def short(rule):
    if "condition" in rule:
        return {rule["condition"]: [short(r) for r in rule["rules"]]}
    return rule["id"], rule["operator"], rule["value"]


def convert(field, operator, value=None, reading=READING, **more):
    rows = {"user_book_progress": [{"user_id": "2", **r} for r in reading], "book_metadata": [{"age_rating": "17"}, {"age_rating": None}],
            "magic_shelf": [{"user_id": "2", "name": "S", "filter_json": json.dumps(
                {"type": "group", "join": "and", "rules": [{"type": "rule", "field": field, "operator": operator, "value": value, **more}]})}]}
    magic, left = grimmory._magic_shelves(rows, SHELVES, {"1", "2", "3", "4"})
    return short(magic[0].rules) if magic else (left[0].what, left[0].name, left[0].rule)


@pytest.mark.parametrize("rule, expected", [
    (("language", "equals", "en"), ("language", "equal", "en")),
    (("fileType", "includes_any", ["epub", "pdf"]), ("format", "in", ["EPUB", "PDF"])),
    (("description", "does_not_contain", "war"), {"AND": [
        ("comments", "not_contains", "war"), ("comments", "is_not_empty", None)]}),    # one without a description isn't in Grimmory's list
    (("title", "does_not_contain", "war"), ("title", "not_contains", "war")),
    (("contentRating", "not_equals", "TEEN"), ("tag", "in", ["Everyone", "Mature", "Adult", "Explicit"])),
    (("seriesNumber", "less_than", 3), {"AND": [("series_index", "less", 3), ("series", "is_not_empty", None)]}),
    (("moods", "includes_any", ["Dark"]), ("tag", "in", ["Dark"])),
    (("tags", "contains", "fant"), ("tag", "contains", "fant")),
    (("contentRating", "equals", "TEEN"), ("tag", "equal", "Teen")),
    (("ageRating", "greater_than_equal_to", 16), ("tag", "in", ["16+", "17+", "18+", "21+"])),
    (("ageRating", "less_than", "10"), ("tag", "in", ["All ages", "6+"])),
    (("personalRating", "greater_than", 7), ("my_rating", "greater", 7)),
    (("personalRating", "is_empty"), ("my_rating", "is_empty", None)),
    (("readingProgress", "less_than", 50), ("progress", "less", 50)),
    (("fileSize", "greater_than", 5120), ("file_size", "greater", 5)),
    (("publishedDate", "greater_than_equal_to", "2001-01-01T00:00:00.000Z"), ("pubdate", "newer_than", "2000-12-31")),
    (("dateFinished", "less_than_equal_to", "2025-12-31"), ("finished", "older_than", "2026-01-01")),
    (("addedOn", "older_than", 2, "weeks"), ("timestamp", "older_than", "14")),
    (("lastReadTime", "within_last", 30, "days"), ("last_read", "newer_than", "30")),
    (("readStatus", "equals", "READ"), ("read_status", "equal", 1)),
    (("readStatus", "not_equals", "READ"), ("read_status", "not_equal", 1)),
    (("readStatus", "equals", "ABANDONED"), ("shelf", "equal", "status-2-ABANDONED")),
    (("readStatus", "includes_any", ["UNREAD", "UNSET"]), {"AND": [
        ("read_status", "not_equal", 1), ("read_status", "not_equal", 2), ("shelf", "not_equal", "status-2-ABANDONED")]}),
    (("readStatus", "not_equals", "UNSET"), {"OR": [
        ("read_status", "equal", 1), ("read_status", "equal", 2), ("shelf", "equal", "status-2-ABANDONED")]}),
    (("readStatus", "includes_any", ["READ", "WONT_READ"]), ("read_status", "equal", 1)),   # nobody won't read a book
    (("shelf", "excludes_all", ["4", 5]), {"AND": [("shelf", "not_equal", "4"), ("shelf", "not_equal", "5")]}),
    (("metadataPresence", "not_equals", "thumbnailUrl"), ("has_cover", "equal", 0)),
    (("metadataPresence", "equals", "description"), ("comments", "is_not_empty", None)),
])
def test_a_rule(rule, expected):
    field, operator, value, unit = (*rule, None, None)[:4]
    found = convert(field, operator, value, **({"valueEnd": unit} if unit else {}))
    assert found == (expected if isinstance(expected, dict) else {"AND": [expected]}) or found == expected


def test_between():
    assert convert("publishedDate", "in_between", valueStart="2001-01-01", valueEnd="2001-12-31") == {
        "AND": [("pubdate", "newer_than", "2000-12-31"), ("pubdate", "older_than", "2002-01-01")]}
    assert convert("pageCount", "in_between", valueStart=100, valueEnd="300") == {
        "AND": [("pages", "greater_or_equal", 100), ("pages", "less_or_equal", 300)]}


@pytest.mark.parametrize("rule", [
    ("narrator", "contains", "x"), ("addedOn", "this_period", "year"), ("shelf", "equals", "6"), ("shelf", "equals", "99"),
    ("readStatus", "equals", "WONT_READ"), ("personalRating", "greater_than", 7.5), ("ageRating", "is_empty"),
    ("pageCount", "is_empty"), ("title", "is_empty"), ("publishedDate", "equals", "soon")])
def test_a_shelf_that_stays_says_why(rule):
    assert convert(*rule) == ("magic_shelves", "S", rule[0])


def test_a_rule_that_would_pick_other_books_stays():
    """CWA can't tell all of Grimmory's states apart, and counts a finished book as 100 percent."""
    paused = [{"book_id": "1", "read_status": "RE_READING"}, {"book_id": "2", "read_status": "READING"}]
    assert convert("readStatus", "equals", "READING", reading=paused)[2] == "readStatus"
    assert convert("readStatus", "includes_any", ["READING", "RE_READING"], reading=paused) == {"AND": [
        ("read_status", "equal", 2), ("shelf", "not_equal", "status-2-ABANDONED")]}    # opened and given up
    assert convert("readStatus", "equals", "UNREAD")[2] == "readStatus"     # the untouched book is "unset" there
    assert convert("readingProgress", "greater_than", 98)[2] == "readingProgress"


def test_limits():
    row = lambda kind, mode, value: {"restriction_type": kind, "mode": mode, "value": value}
    denied, allowed = grimmory._limits([
        row("AGE_RATING", "EXCLUDE", "16"), row("MOOD", "EXCLUDE", "Dark"), row("CONTENT_RATING", "EXCLUDE", "ADULT"),
        row("AGE_RATING", "ALLOW_ONLY", "6"),   # Grimmory passes over this one too
        row("TAG", "ALLOW_ONLY", "kids"), row("CATEGORY", "ALLOW_ONLY", "Fantasy")], grimmory._AGES)
    assert denied == ["16+", "18+", "21+", "Dark", "Adult"]
    assert list(allowed.values()) == [["kids"], ["Fantasy"]]
