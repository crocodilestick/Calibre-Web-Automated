# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Reads a BookOrbit database dump (`pg_dump`, plain text) into a model.Source.

Only the standard library is needed: a plain dump holds each table as a COPY block of tab
separated lines.
"""

import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from .model import (Book, BookFile, Bookmark, Highlight, LeftOut, Library, MagicShelf, Place, ReadStatus,
                    Review, Session, Shelf, Source, SourceError, User)
from .values import (NoRule, fraction, highlight_color, is_bcrypt, number, shelf_rule,
                     tag_name)

APP = "bookorbit"

# table: the columns that must be there. Without one of these the move would lose data unseen.
REQUIRED = {
    "users": ("id", "username", "email", "password_hash", "active", "is_superuser"),
    "user_permissions": ("user_id", "permission_name"),
    "user_library_access": ("user_id", "library_id"),
    "user_content_filter_tags": ("user_id", "filter_type", "tag_id"),
    "user_content_filter_genres": ("user_id", "filter_type", "genre_id"),
    "libraries": ("id", "name"),
    "books": ("id", "library_id", "primary_file_id", "status", "added_at"),
    "book_files": ("id", "book_id", "absolute_path", "file_hash", "format", "role", "sort_order"),
    "book_metadata": ("book_id", "title", "description", "isbn10", "isbn13", "publisher",
                      "published_date", "published_year", "language", "series_name", "series_index"),
    "authors": ("id", "name"),
    "book_authors": ("book_id", "author_id", "display_order"),
    "genres": ("id", "name"),
    "book_genres": ("book_id", "genre_id"),
    "tags": ("id", "name"),
    "book_tags": ("book_id", "tag_id"),
    "collections": ("id", "user_id", "name", "sync_to_kobo"),
    "collection_books": ("collection_id", "book_id", "position"),
    "user_book_status": ("user_id", "book_id", "status", "finished_at", "updated_at"),
    "reading_progress": ("book_file_id", "user_id", "percentage", "cfi", "page_number", "updated_at"),
    "annotations": ("id", "user_id", "book_id", "text", "color", "note", "chapter_title",
                    "created_at", "deleted_at"),
    "annotation_positions": ("annotation_id", "book_file_id", "format", "pos0", "status"),
}
# Read when they are there; a BookOrbit without one of them has nothing to lose in it.
OPTIONAL = {
    "book_file_hash_history": ("book_file_id", "file_hash"),
    "book_covers": ("book_id", "medium", "source", "dormant_since"),
    "audiobook_progress": ("user_id", "book_id", "percentage", "current_file_id",
                           "position_seconds", "updated_at"),
    "koreader_users": ("user_id", "password_md5", "sync_enabled"),
    "email_recipients": ("user_id", "email", "is_default", "device_type"),
    "smart_scopes": ("user_id", "name", "filter", "is_public"),
    "user_book_ratings": ("user_id", "book_id", "rating", "updated_at"),
    "user_book_notes": ("user_id", "book_id", "note", "updated_at"),
    "bookmarks": ("user_id", "book_id", "cfi", "title", "created_at"),
    "reading_sessions": ("id", "user_id", "book_id", "source", "started_at", "ended_at", "duration_seconds",
                         "progress_delta", "end_progress"),
}
# Columns worth having that an older or newer BookOrbit may lack.
EXTRA = {
    "users": ("oidc_subject", "provisioning_method", "settings"),
    "bookmarks": ("book_file_id", "note", "deleted_at"),
    "book_files": ("size_bytes",),
    "reading_sessions": ("sync_interval_started_at",),
    "smart_scopes": ("sync_to_kobo",),
    "annotations": ("source_created_at", "device_created_at", "style"),
    "annotation_positions": ("pos1",),
    "collections": ("is_public",),
    "reading_progress": ("koreader_progress", "kobo_location_source",
                         "kobo_content_source_progress_percent"),
    "user_book_ratings": ("rating_exact",),
    "book_metadata": ("subtitle", "cover_source", "published_date_precision", "google_books_id", "goodreads_id",
                      "amazon_id", "hardcover_id", "hardcover_edition_id", "open_library_id",
                      "itunes_id", "audible_id", "comicvine_id", "kobo_id", "lubimyczytac_id"),
}
# table: what the admin is told stays behind. Counted for each person where the table has one.
LEFT_OUT = {
    "book_journal_entries": "journal_entries",
    "book_custom_metadata_values": "custom_fields",
    "book_narrators": "narrators",
}

FORMATS = {"epub", "kepub", "mobi", "azw3", "azw", "fb2", "pdf", "djvu", "cbz", "cbr", "cb7",
           "m4b", "mp3", "m4a", "opus", "ogg", "flac"}
IDENTIFIERS = {   # calibre's name: BookOrbit's column
    "goodreads": "goodreads_id", "amazon": "amazon_id", "google": "google_books_id",
    "hardcover-slug": "hardcover_id", "hardcover-edition": "hardcover_edition_id",
    "openlibrary": "open_library_id", "itunes": "itunes_id", "audible": "audible_id",
    "comicvine": "comicvine_id", "kobo": "kobo_id", "lubimyczytac": "lubimyczytac_id"}

STATUSES = {"read": "finished", "skimmed": "finished", "reading": "in_progress",
            "rereading": "in_progress", "on_hold": "in_progress"}
# CWA has no such status, so the books go on a shelf of that name.
STATUS_SHELVES = {"want_to_read": "Want to read", "on_hold": "On hold", "abandoned": "Abandoned"}

# BookOrbit's colours by name and by the values its readers and devices store.
COLORS = {
    "yellow": "yellow", "orange": "yellow", "gray": "yellow", "green": "green", "olive": "green",
    "blue": "blue", "cyan": "blue", "purple": "violet", "pink": "red", "red": "red",
    "#facc15": "yellow", "#fb923c": "yellow", "#9ca3af": "yellow", "#4ade80": "green",
    "#84cc16": "green", "#38bdf8": "blue", "#22d3ee": "blue", "#c084fc": "violet",
    "#f472b6": "red", "#f87171": "red", "#f6f3b3": "yellow", "#c6e09e": "green",
    "#b2e1e8": "blue", "#e8afcf": "red"}


# -- the dump ----------------------------------------------------------------------------------

_COPY = re.compile(r'COPY (?:"?public"?\.)"?(\w+)"? \((.*)\) FROM stdin;$')
_ESCAPE = re.compile(r"\\([0-7]{1,3}|x[0-9A-Fa-f]{1,2}|.)", re.S)
_CONTROL = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}


def _unescape(match):
    code = match[1]
    if code[0] == "x" and len(code) > 1:
        return chr(int(code[1:], 16))
    return chr(int(code, 8)) if code[0] in "01234567" else _CONTROL.get(code, code)


def _value(raw):
    if raw == "\\N":
        return None
    return _ESCAPE.sub(_unescape, raw) if "\\" in raw else raw


def _kind(path):
    """The first bytes tell a plain dump from the forms that can't be read."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError as ex:
        raise SourceError("The file can't be opened: {}".format(ex.strerror or ex)) from ex
    if head[:5] == b"PGDMP":
        return "custom"
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf16"
    return "plain" if b"PostgreSQL database" in head else "other"


def recognises(path):
    """Whether this is a PostgreSQL dump, of any form. read() says what is wrong with it."""
    kind = _kind(path)
    if kind != "utf16":
        return kind != "other"
    with open(path, "rb") as f:
        return "PostgreSQL database" in f.read(4096).decode("utf-16", "ignore")


def _lines(path):
    with open(path, encoding="utf-8", newline="\n") as f:
        for line in f:
            # COPY escapes a carriage return, so a bare one at the end came from a terminal.
            yield line.rstrip("\r\n")


def _tables(path):
    """{table: [row, ...]} with the columns named above, and a Counter of the LEFT_OUT tables
    by (table, user id). Every other table is skipped, whatever its size."""
    wanted = {table: set(columns) | set(EXTRA.get(table, ()))
              for table, columns in {**REQUIRED, **OPTIONAL}.items()}
    rows, columns, left = {}, {}, Counter()
    table = picked = user_at = deleted_at = None
    inside = complete = inserts = False
    lines = _lines(path)
    for line in lines:
        if inside:
            if line == "\\.":
                inside = False
            elif picked is not None or table in LEFT_OUT:
                cells = line.split("\t")
                if len(cells) != width:
                    if next(lines, None) is None:
                        break   # cut off in the middle of a line
                    raise SourceError("The dump is damaged: a line of the table {} is incomplete."
                                      .format(table), "damaged")
                if picked is not None:
                    rows[table].append({name: _value(cells[at]) for at, name in picked})
                elif deleted_at is None or cells[deleted_at] == "\\N":
                    left[table, None if user_at is None else cells[user_at]] += 1
            continue
        if line.startswith("COPY ") and line.endswith(" FROM stdin;"):
            match = _COPY.match(line)
            inside, picked, table = True, None, match[1] if match else None
            if not match:
                continue
            names = [name.strip().strip('"') for name in match[2].split(",")]
            width = len(names)
            if table in wanted:
                rows.setdefault(table, [])
                columns[table] = set(names)
                picked = [(at, name) for at, name in enumerate(names) if name in wanted[table]]
            elif table in LEFT_OUT:
                user_at = names.index("user_id") if "user_id" in names else None
                deleted_at = names.index("deleted_at") if "deleted_at" in names else None
        elif line.startswith("INSERT INTO "):
            inserts = True
        elif line.startswith("SET client_encoding") and "UTF8" not in line:
            raise SourceError("The dump isn't in UTF-8. Make it again with --encoding=UTF8.", "encoding")
        elif line.startswith("-- PostgreSQL database dump complete"):
            complete = True
    if inserts and not rows:
        raise SourceError("The dump was made with --inserts. Make it again without that option.", "inserts")
    if inside or not complete:
        raise SourceError("The dump stops before its end. Make it again and check that there is "
                          "enough free space.", "incomplete")
    return rows, columns, left


def _check(rows, columns):
    if "book_files" not in rows and "users" not in rows:
        raise SourceError("This is a PostgreSQL dump, but it isn't from BookOrbit, or it was made "
                          "without the data.", "other_app")
    missing = []
    for table, needed in REQUIRED.items():
        if table not in rows:
            missing.append(table)
        else:
            missing += ["{}.{}".format(table, name) for name in needed if name not in columns[table]]
    if missing:
        raise SourceError("This BookOrbit version isn't supported yet: the dump lacks {}.".format(
            ", ".join(missing)), "version")
    for table, needed in OPTIONAL.items():
        if table not in rows or not set(needed) <= columns[table]:
            rows[table] = []


# -- values ------------------------------------------------------------------------------------

def _time(value):
    """A timestamptz as pg_dump writes it: 2026-12-26 11:59:59.32+00, or +05:30. A device's own
    clock has no zone; it is taken for UTC."""
    if not value:
        return None
    value = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), value)
    value = re.sub(r"([+-]\d\d)$", r"\1:00", value)
    try:
        time = datetime.fromisoformat(value)
        return time if time.tzinfo else time.replace(tzinfo=timezone.utc)
    except ValueError:   # infinity, or a year BC
        return None


def _series_index(value):
    """BookOrbit keeps text here: "3", "1.5", "4-6"."""
    match = re.match(r"\s*(\d+(?:\.\d+)?)", value or "")
    return float(match[1]) if match else None


def _pubdate(meta):
    day, year = meta["published_date"], meta["published_year"]
    if day and re.match(r"\d{4}-\d\d-\d\d$", day):
        return day[:{"year": 4, "month": 7}.get(meta.get("published_date_precision"), 10)]
    return year.zfill(4) if year and year.isdigit() and int(year) else None


def _by(rows, *names):
    found = defaultdict(list)
    for row in rows:
        found[tuple(row[n] for n in names) if len(names) > 1 else row[names[0]]].append(row)
    return found


def _order(row, name):
    return int(row.get(name) or 0)


# -- smart scopes ------------------------------------------------------------------------------

_TEXT = {"contains": "contains", "notContains": "not_contains", "startsWith": "begins_with",
         "endsWith": "ends_with", "eq": "equal", "notEq": "not_equal"}
_LISTS = {"includesAny": "in", "excludesAll": "not_in"}
_EMPTY = {"isEmpty": "is_empty", "isNotEmpty": "is_not_empty"}
_NUMBERS = {"eq": "equal", "notEq": "not_equal", "gt": "greater", "gte": "greater_or_equal",
            "lt": "less", "lte": "less_or_equal"}
_FIELDS = {   # BookOrbit's field: CWA's field, the operators that mean the same in both
    "title": ("title", _TEXT),
    "publisher": ("publisher", {**_TEXT, **_LISTS, **_EMPTY}),
    "series": ("series", {**_TEXT, **_LISTS, **_EMPTY}),
    "author": ("author", {**_LISTS, **_EMPTY}),
    # Genres and tags both become tags, so "has no genre" can't be told any more.
    "genre": ("tag", _LISTS),
    "tag": ("tag", _LISTS),
    "format": ("format", _LISTS),
    "language": ("language", {"eq": "equal", "notEq": "not_equal", **_LISTS, **_EMPTY}),
    "description": ("comments", _EMPTY),
}
_READ = {"read": 1, "skimmed": 1, "reading": 2, "rereading": 2}


def _all(*rules):
    return rules[0] if len(rules) == 1 else {"condition": "AND", "rules": list(rules)}


class _Account:
    """What the rules of an account's scopes can mean, apart from the books themselves."""

    def __init__(self, rows, user, shelves, known):
        self.rows, self.user, self.shelves, self.known = rows, user, shelves, known
        self.collections = defaultdict(list)    # the ids by name of its own and the public ones
        for c in rows["collections"]:
            if c["user_id"] == user or c.get("is_public") == "t":
                self.collections[c["name"]].append(c["id"])

    def status_shelf(self, status, make=False):
        """The shelf that the books with this status go on, or None if there are none."""
        shelf_id, name = "status-{}-{}".format(self.user, status), STATUS_SHELVES[status]
        for shelf in self.shelves:
            if shelf.id == shelf_id:
                return shelf_id
            if shelf.user == self.user and not shelf.public and shelf.name.strip().casefold() == name.casefold():
                raise NoRule("readStatus")   # with a collection's books on it
        if make:
            self.shelves.append(Shelf(id=shelf_id, user=self.user, name=name, books=[]))
            return shelf_id
        return None

    def progress_agrees(self):
        """In CWA a book marked as read is at 100 percent, however far it was opened."""
        book_of = {f["id"]: f["book_id"] for f in self.rows["book_files"]}
        done = {book_of.get(r["book_file_id"]) for r in self.rows["reading_progress"]
                if r["user_id"] == self.user and (number(r["percentage"]) or 0) >= 100}
        done |= {r["book_id"] for r in self.rows["audiobook_progress"]
                 if r["user_id"] == self.user and (number(r["percentage"]) or 0) >= 100}
        return all(r["book_id"] in done for r in self.rows["user_book_status"]
                   if r["user_id"] == self.user and r["book_id"] in self.known and STATUSES.get(r["status"]) == "finished")

    def finish_dates_agree(self):
        """In CWA every finished book has the day it was finished, and no other book has one."""
        return all((STATUSES.get(r["status"]) == "finished") == (r["finished_at"] is not None)
                   for r in self.rows["user_book_status"] if r["user_id"] == self.user and r["book_id"] in self.known)

    def one_size_speaks(self, larger, limit):
        """BookOrbit asks for the size of a book's first file, and CWA for that of any of them."""
        first = {b["id"]: b["primary_file_id"] for b in self.rows["books"] if b["id"] in self.known}
        answers = defaultdict(set)
        for f in self.rows["book_files"]:
            size = number(f.get("size_bytes"))
            if f["book_id"] in first and f["role"] == "content" and size is not None:
                answers[f["book_id"]].add((f["id"] == first[f["book_id"]], size > limit if larger else size < limit))
        return not any((True, False) in found and (False, True) in found for found in answers.values())


def _either(sign, rules):
    """Any of these rules, or none of them when each says "not"."""
    return rules[0] if len(rules) == 1 else {"condition": "OR" if sign == "equal" else "AND", "rules": rules}


def _shelf_is(sign, shelf_id):
    """CWA's rule holds the id of a shelf. This is the one it had in BookOrbit; the importer puts
    in that of the shelf it became."""
    return shelf_rule("shelf", sign, shelf_id, "integer", "select")


def _status_rule(rule, account):
    """CWA knows three states and has a shelf for each of the others."""
    wanted, sign = rule.get("value"), {"includesAny": "equal", "excludesAll": "not_equal"}.get(rule.get("operator"))
    if sign is None or not isinstance(wanted, list) or not wanted or not set(wanted) <= {*_READ, *STATUS_SHELVES, "unread"}:
        raise NoRule("readStatus")
    if ("skimmed" in wanted and "read" not in wanted) or ("rereading" in wanted and "reading" not in wanted):
        raise NoRule("readStatus")   # no longer told apart from the books of the other

    def state(value, sign=sign):
        return shelf_rule("read_status", sign, value, "integer", "radio")

    def but(rule, *others):
        """Without the books on these shelves, or, turned round, with them."""
        rules = [rule, *(_shelf_is("not_equal" if sign == "equal" else "equal", o) for o in others if o)]
        return rules[0] if len(rules) == 1 else {"condition": "AND" if sign == "equal" else "OR", "rules": rules}

    rules = [_shelf_is(sign, account.status_shelf(status, make=True)) for status in STATUS_SHELVES if status in wanted]
    if "read" in wanted:
        rules.append(state(1))
    # A book on hold, or given up halfway, is also being read in CWA.
    others = [account.status_shelf(status) for status in STATUS_SHELVES if status not in wanted]
    if "reading" in wanted:
        rules.append(but(state(2), *others))
    if "unread" in wanted:
        opened = {"condition": "AND" if sign == "equal" else "OR",
                  "rules": [state(value, "not_equal" if sign == "equal" else "equal") for value in (1, 2)]}
        rules.append(but(opened, *others))
    return _either(sign, rules)


def _collection_rule(rule, account):
    names, sign = rule.get("value"), {"includesAny": "equal", "excludesAll": "not_equal"}.get(rule.get("operator"))
    if sign is None or not isinstance(names, list) or not names or not all(account.collections.get(n) for n in names):
        raise NoRule("collection")
    return _either(sign, [_shelf_is(sign, i) for i in dict.fromkeys(i for n in names for i in account.collections[n])])


def _progress_rule(rule, account):
    asked = {"isUnread": [("equal", 0)], "isInProgress": [("greater", 0), ("less", 100)],
             "isFinished": [("equal", 100)]}.get(rule.get("operator"))
    if asked is None or not account.progress_agrees():
        raise NoRule("readProgress")
    return _all(*(shelf_rule("progress", sign, value, "integer", "number") for sign, value in asked))


def _rating_rule(rule, account):
    """BookOrbit compares whole stars, and counts a half one as the next. CWA counts halves."""
    operator, value = rule.get("operator"), rule.get("value")
    if operator in _EMPTY:
        return shelf_rule("my_rating", _EMPTY[operator], None, "integer", "select")
    stars = number(value)
    if stars not in (1, 2, 3, 4, 5):
        raise NoRule("rating")
    top = int(stars) * 2
    least, most = ("greater_or_equal", top - 1), ("less_or_equal", top)
    asked = {"eq": [least, most], "gte": [least], "lte": [most], "gt": [("greater", top)],
             "lt": [("less", top - 1)]}.get(operator)
    if asked is None:
        raise NoRule("rating")
    return _all(*(shelf_rule("my_rating", sign, value, "integer", "select") for sign, value in asked))


def _size_rule(rule, account):
    operator, value = rule.get("operator"), rule.get("value")
    asked = [("gte", value), ("lte", rule.get("valueTo"))] if operator == "between" else [(operator, value)]
    rules = []
    for sign, limit in asked:
        limit = number(limit)
        if sign not in ("gt", "gte", "lt", "lte") or limit is None or not account.one_size_speaks(sign[0] == "g", limit):
            raise NoRule("fileSize")
        rules.append(shelf_rule("file_size", _NUMBERS[sign], limit / (1024 * 1024), "double", "number"))
    return _all(*rules)


def _cover_rule(rule, _account):
    has = {"isPresent": 1, "isMissing": 0}.get(rule.get("operator"))
    if has is None:
        raise NoRule("cover")
    return shelf_rule("has_cover", "equal", has, "integer", "select")


def _number_rules(rule, name, kind, pattern):
    """The comparison, or the two of "between", whose ends both count."""
    operator, value = rule.get("operator"), rule.get("value")
    asked = [("gte", value), ("lte", rule.get("valueTo"))] if operator == "between" else [(operator, value)]
    rules = []
    for sign, limit in asked:
        text = str(limit).strip()
        if sign not in _NUMBERS or isinstance(limit, bool) or not re.fullmatch(pattern, text):
            raise NoRule(rule["field"])
        rules.append(shelf_rule(name, _NUMBERS[sign], float(text) if "." in text else int(text), kind, "number"))
    return rules


def _pages_rule(rule, _account):
    return _all(*_number_rules(rule, "pages", "integer", r"\d{1,9}"))


def _series_index_rule(rule, _account):
    # In BookOrbit 1.10 comes after 1.9. In calibre it is 1.1, so only one decimal can be compared.
    # calibre gives a number to every book, and BookOrbit only to those in a series.
    return _all(shelf_rule("series", "is_not_empty", None),
                *_number_rules(rule, "series_index", "double", r"\d{1,9}(\.\d)?"))


def _day(field, value, move=0):
    """A date of BookOrbit's as CWA's rules take it, some days earlier or later."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", value.strip()):
        raise NoRule(field)   # an instant, which is another day in another time zone
    try:
        return (date.fromisoformat(value.strip()) + timedelta(days=move)).isoformat()
    except (ValueError, OverflowError):
        raise NoRule(field) from None


def _days(rule):
    days = number(rule.get("value"))
    if days is None or not 0 <= days < 36500:
        raise NoRule(rule["field"])
    return days


def _newer(name, value):
    return shelf_rule(name, "newer_than", str(value), "date")


def _older(name, value):
    return shelf_rule(name, "older_than", str(value), "date")


def _published_rule(rule, _account):
    return _date_rule("pubdate", rule)


def _finished_rule(rule, account):
    if not account.finish_dates_agree():
        raise NoRule("finishedAt")
    return _date_rule("finished", rule)


def _date_rule(name, rule):
    field, operator, value = rule["field"], rule.get("operator"), rule.get("value")
    if operator in _EMPTY:
        return shelf_rule(name, _EMPTY[operator], None, "date")
    if operator == "before":
        return _older(name, _day(field, value))
    if operator == "after":
        return _newer(name, _day(field, value))
    if operator == "between":
        return _all(_newer(name, _day(field, value, -1)), _older(name, _day(field, rule.get("valueTo"), 1)))
    if operator in ("withinLast", "moreThanAgo"):
        days = max(int(_days(rule)), 1)   # today is the first of them
        return _newer(name, days) if operator == "withinLast" else _older(name, days - 1)
    raise NoRule(field)


def _published_year_rule(rule, _account):
    operator, value = rule.get("operator"), rule.get("value")
    if operator in _EMPTY:
        return _date_rule("pubdate", rule)
    years = [value, rule.get("valueTo") if operator == "between" else value]
    if not all(re.fullmatch(r"[1-9]\d{3}", str(year)) for year in years):
        raise NoRule("publishedYear")
    first, last = "{}-01-01".format(years[0]), "{}-12-31".format(years[1])
    since, until = _newer("pubdate", _day("publishedYear", first, -1)), _older("pubdate", _day("publishedYear", last, 1))
    before, after = _older("pubdate", first), _newer("pubdate", last)
    rules = {"eq": _all(since, until), "between": _all(since, until), "gte": since, "gt": after, "lt": before,
             "lte": until, "notEq": {"condition": "OR", "rules": [before, after]}}
    if operator not in rules:
        raise NoRule("publishedYear")
    return rules[operator]


def _added_rule(rule, _account):
    """BookOrbit takes a date as its first moment in UTC, so a book added on that day came after it.
    It counts "the last 30 days" in hours, and CWA in days."""
    field, operator, value = "addedAt", rule.get("operator"), rule.get("value")
    if operator == "before":
        return _older("timestamp", _day(field, value))
    if operator == "after":
        return _newer("timestamp", _day(field, value, -1))
    if operator == "between":
        return _all(_newer("timestamp", _day(field, value, -1)), _older("timestamp", _day(field, rule.get("valueTo"))))
    if operator in ("withinLast", "moreThanAgo"):
        days = _days(rule)
        if days < 1 or days != int(days):
            raise NoRule(field)
        return (_newer if operator == "withinLast" else _older)("timestamp", int(days))
    raise NoRule(field)


_OWN = {   # the fields whose rules take more than another name
    "readStatus": _status_rule, "cover": _cover_rule, "pageCount": _pages_rule, "seriesIndex": _series_index_rule,
    "publishedDate": _published_rule, "publishedYear": _published_year_rule, "addedAt": _added_rule,
    "finishedAt": _finished_rule, "collection": _collection_rule, "readProgress": _progress_rule,
    "rating": _rating_rule, "fileSize": _size_rule}


def _rule(rule, account):
    """One rule or group of a scope in CWA's words. Raises NoRule with BookOrbit's name of the
    field that CWA can't ask for in the same way."""
    if not isinstance(rule, dict):
        raise NoRule
    if rule.get("type") == "group":
        rules = [_rule(r, account) for r in rule.get("rules") or []]
        if not rules or rule.get("join") not in ("AND", "OR"):
            raise NoRule
        return {"condition": rule["join"], "rules": rules}
    field, operator, value = rule.get("field"), rule.get("operator"), rule.get("value")
    if not isinstance(field, str) or not isinstance(operator, str):
        raise NoRule
    if field in _OWN:
        return _OWN[field](rule, account)
    if field not in _FIELDS:
        raise NoRule(field)
    name, operators = _FIELDS[field]
    clean = {"tag": tag_name, "format": str.upper}.get(name, str)
    if operator == "includesAll" and field in ("author", "genre", "tag"):
        if not isinstance(value, list) or not value:
            raise NoRule(field)
        return {"condition": "AND", "rules": [shelf_rule(name, "equal", clean(str(v))) for v in value]}
    if operator not in operators:
        raise NoRule(field)
    if operator in _EMPTY:
        return shelf_rule(name, operators[operator], None)
    if operator in _LISTS:
        if not isinstance(value, list) or not value:
            raise NoRule(field)
        return shelf_rule(name, operators[operator], [clean(str(v)) for v in value])
    if not isinstance(value, str) or not value.strip():
        raise NoRule(field)
    return shelf_rule(name, operators[operator], value)


def _magic_shelves(rows, shelves, known):
    """The scopes as magic shelves, and a LeftOut for each that stays behind. A shelf with only some
    of its rules would show other books than the scope did, so one rule without a match drops all of it."""
    magic, left = [], []
    for scope in rows["smart_scopes"]:
        try:
            rules = _rule(json.loads(scope["filter"] or "null"), _Account(rows, scope["user_id"], shelves, known))
        except (NoRule, TypeError, ValueError, RecursionError) as ex:
            field = ex.args[0] if isinstance(ex, NoRule) and ex.args else None
            left.append(LeftOut(what="smart_scopes", count=1, user=scope["user_id"], name=scope["name"], rule=field))
            continue
        if "condition" not in rules:
            rules = {"condition": "AND", "rules": [rules]}
        magic.append(MagicShelf(user=scope["user_id"], name=scope["name"], rules=rules, public=scope["is_public"] == "t",
                                kobo_sync=scope.get("sync_to_kobo") == "t"))
    return magic, left


# -- the parts of a Source ---------------------------------------------------------------------

def _books(rows):
    meta = {m["book_id"]: m for m in rows["book_metadata"]}
    files, history = _by(rows["book_files"], "book_id"), _by(rows["book_file_hash_history"], "book_file_id")
    names = {t: {r["id"]: r["name"] for r in rows[t]} for t in ("authors", "genres", "tags")}
    authors, genres, tags = (_by(rows[t], "book_id") for t in ("book_authors", "book_genres", "book_tags"))
    covers = _by((c for c in rows["book_covers"] if c["dormant_since"] is None), "book_id")
    books = []
    for row in rows["books"]:
        content = [f for f in files[row["id"]]
                   if f["role"] == "content" and (f["format"] or "").lower() in FORMATS]
        if not content or row["status"] == "processing":
            continue
        content.sort(key=lambda f: (f["id"] != row["primary_file_id"], _order(f, "sort_order"), int(f["id"])))
        m = meta.get(row["id"]) or defaultdict(lambda: None)
        isbn = m["isbn13"] or m["isbn10"]
        identifiers = {"isbn": isbn} if isbn else {}
        identifiers.update({name: m.get(column) for name, column in IDENTIFIERS.items() if m.get(column)})
        cover = min(covers[row["id"]], key=lambda c: c["medium"] != "ebook", default=None)
        all_tags = [tag_name(names["genres"].get(r["genre_id"])) for r in genres[row["id"]]]
        all_tags += [tag_name(names["tags"].get(r["tag_id"])) for r in tags[row["id"]]]
        books.append(Book(
            id=row["id"], library=row["library_id"], added=_time(row["added_at"]),
            title=m["title"] or content[0]["absolute_path"].rsplit("/", 1)[-1].rsplit(".", 1)[0],
            unread=not m["title"],
            authors=[names["authors"][r["author_id"]]
                     for r in sorted(authors[row["id"]], key=lambda r: _order(r, "display_order"))
                     if names["authors"].get(r["author_id"])],
            files=[BookFile(id=f["id"], path=f["absolute_path"], fmt=f["format"].upper(),
                            checksums=list(dict.fromkeys(
                                h for h in [f["file_hash"], *(r["file_hash"] for r in reversed(history[f["id"]]))]
                                if h)))
                   for f in content],
            series=m["series_name"] or None,
            series_index=_series_index(m["series_index"]) if m["series_name"] else None,
            publisher=m["publisher"] or None, pubdate=_pubdate(m) if row["id"] in meta else None,
            languages=[m["language"]] if m["language"] else [],
            tags=list({t.lower(): t for t in reversed(all_tags) if t}.values())[::-1],
            identifiers=identifiers, description=m["description"] or None,
            cover="covers/{}/{}/cover_{}.*".format(row["id"], cover["medium"], cover["source"]) if cover
            # Before 3.2, and later until the cover was next looked at.
            else "covers/{}/cover_{}.*".format(row["id"], m["cover_source"]) if m.get("cover_source") else None))
    return books


def _users(rows):
    permissions = defaultdict(set)
    for r in rows["user_permissions"]:
        permissions[r["user_id"]].add(r["permission_name"])
    access = _by(rows["user_library_access"], "user_id")
    libraries = {r["id"] for r in rows["libraries"]}
    names = {t: {r["id"]: tag_name(r["name"]) for r in rows[t]} for t in ("genres", "tags")}
    filters = defaultdict(list)
    for table, source, key in (("user_content_filter_tags", "tags", "tag_id"),
                               ("user_content_filter_genres", "genres", "genre_id")):
        for r in rows[table]:
            if names[source].get(r[key]):
                filters[r["user_id"], r["filter_type"]].append(names[source][r[key]])
    kosync = {r["user_id"]: r["password_md5"] for r in rows["koreader_users"] if r["sync_enabled"] == "t"}
    mail = _by((r for r in rows["email_recipients"]
                if r["is_default"] == "t" or r["device_type"] in ("kindle", "kobo")), "user_id")
    users = []
    for u in rows["users"]:
        admin, can = u["is_superuser"] == "t", permissions[u["id"]]
        mine = {r["library_id"] for r in access[u["id"]]} & libraries
        addresses = [r["email"] for r in sorted(mail[u["id"]], key=lambda r: r["is_default"] != "t")]
        sso = bool(u.get("oidc_subject")) or u.get("provisioning_method") == "oidc"
        shared = u.get("provisioning_method") == "shared"   # opened by link; nobody knows its password
        users.append(User(
            id=u["id"], name=u["username"], email=u["email"] or None, admin=admin, active=u["active"] == "t",
            password_hash=u["password_hash"] if is_bcrypt(u["password_hash"]) and not shared else None, sso=sso,
            download=admin or "library_download" in can, upload=admin or "library_upload" in can,
            edit=admin or "library_edit_metadata" in can,
            ereader_mail=",".join(dict.fromkeys(addresses)) or None,
            denied_tags=list(dict.fromkeys(filters[u["id"], "exclude"])),
            allowed_tags=list(dict.fromkeys(filters[u["id"], "include"])),
            libraries=None if admin or mine == libraries else sorted(mine, key=int),
            kosync_md5=kosync.get(u["id"]) or None, goal=_goal(u.get("settings"))))
    return users


def _goal(settings):
    """The yearly goal of the dashboard, a whole number of books."""
    try:
        goal = json.loads(settings or "{}")["dashboardConfig"]["readingGoal"]
    except (ValueError, KeyError, TypeError):
        return None
    return goal if type(goal) is int and 0 < goal <= 1000 else None


def _shelves(rows, known):
    """The collections, and a shelf for each status that CWA doesn't have."""
    on = _by(rows["collection_books"], "collection_id")
    shelves, by_name = [], {}
    for c in rows["collections"]:
        books = [r["book_id"] for r in sorted(on[c["id"]], key=lambda r: _order(r, "position"))]
        shelf = Shelf(id=c["id"], user=c["user_id"], name=c["name"], books=[b for b in books if b in known],
                      public=c.get("is_public") == "t", kobo_sync=c["sync_to_kobo"] == "t")
        shelves.append(shelf)
        by_name.setdefault((shelf.user, shelf.name.strip().casefold()), shelf)
    for r in rows["user_book_status"]:
        name = STATUS_SHELVES.get(r["status"])
        if not name or r["book_id"] not in known:
            continue
        shelf = by_name.get((r["user_id"], name.casefold()))
        if shelf is None or shelf.public:   # a status is private
            shelf = Shelf(id="status-{}-{}".format(r["user_id"], r["status"]), user=r["user_id"], name=name, books=[])
            by_name[r["user_id"], name.casefold()] = shelf
            shelves.append(shelf)
        if r["book_id"] not in shelf.books:
            shelf.books.append(r["book_id"])
    return shelves


def _places(rows, books):
    book_of = {f.id: b for b in books for f in b.files}
    places = []
    for r in rows["reading_progress"]:
        book, share, xpointer = book_of.get(r["book_file_id"]), fraction(r["percentage"]), r.get("koreader_progress") or ""
        page = int(r["page_number"] or 0)
        # Unless its owner switched on two-way sync, a Kobo's place is only kept as the Kobo names it.
        chapter, within = r.get("kobo_location_source"), number(r.get("kobo_content_source_progress_percent"))
        if book and (share or r["cfi"] or page > 0):
            places.append(Place(user=r["user_id"], book=book.id, file=r["book_file_id"], fraction=share,
                                cfi=r["cfi"] or None, xpointer=xpointer if xpointer.startswith("/body") else None,
                                kobo=(chapter, within) if chapter and within is not None else None,
                                page=page if page > 0 else None, changed=_time(r["updated_at"])))
    for r in rows["audiobook_progress"]:
        book = book_of.get(r["current_file_id"])
        if book is None:
            continue
        # The seconds count from the start of that file. CWA gets the first one of a format, so
        # for any later file only the share of the whole book is true there.
        fmt = next(f.fmt for f in book.files if f.id == r["current_file_id"])
        kept = next(f.id for f in book.files if f.fmt == fmt) == r["current_file_id"]
        places.append(Place(user=r["user_id"], book=book.id, file=r["current_file_id"], fraction=fraction(r["percentage"]),
                            seconds=number(r["position_seconds"]) if kept else None, changed=_time(r["updated_at"])))
    return places


def _highlights(rows, known, left):
    positions = _by(rows["annotation_positions"], "annotation_id")
    highlights = []
    for a in rows["annotations"]:
        if a["deleted_at"] is not None or a["book_id"] not in known:
            continue
        usable = {p["format"]: p for p in positions[a["id"]]
                  if p["pos0"] and p["status"] in ("exact", "repaired")}
        # KOReader's highlights get a CFI only once the book is opened in BookOrbit's web reader.
        place = usable.get("cfi") or usable.get("xpointer")
        ends = (place["pos0"], place.get("pos1") or "") if place and place["format"] == "xpointer" else None
        if place is None or ends and not all(end.startswith("/body") for end in ends):
            left["pdf_highlights" if "pdf" in usable else "unplaced_highlights", a["user_id"]] += 1
            continue
        if a.get("style") not in (None, "highlight"):
            left["highlight_styles", a["user_id"]] += 1
        highlights.append(Highlight(
            user=a["user_id"], book=a["book_id"], file=place["book_file_id"], cfi=None if ends else place["pos0"],
            xpointers=ends,
            text=a["text"], color=highlight_color(a["color"], COLORS), note=a["note"] or None,
            chapter=a["chapter_title"] or None, created=_time(a.get("source_created_at") or a.get("device_created_at") or a["created_at"])))
    return highlights


def _bookmarks(rows, known, left):
    """Those with a CFI, KOReader's too. A page of a PDF or a second of an audiobook has no place in CWA."""
    bookmarks = []
    for b in rows["bookmarks"]:
        if b.get("deleted_at") is not None or b["book_id"] not in known:
            continue
        if not b["cfi"]:
            left["bookmarks", b["user_id"]] += 1
            continue
        bookmarks.append(Bookmark(
            user=b["user_id"], book=b["book_id"], cfi=b["cfi"], title=b["title"] or "",
            created=_time(b["created_at"]), file=b.get("book_file_id"), note=b.get("note") or None))
    return bookmarks


def _sessions(rows):
    """Time read. Its own apps, and time that people typed in, count as the web reader's."""
    sessions = []
    for s in rows["reading_sessions"]:
        started, ended, seconds = _time(s["started_at"]), _time(s["ended_at"]), number(s["duration_seconds"])
        if started is None or ended is None or not seconds:
            continue
        end, delta = number(s["end_progress"]), number(s["progress_delta"])
        sessions.append(Session(
            user=s["user_id"], book=s["book_id"], key="bookorbit:" + s["id"],
            source=s["source"] if s["source"] in ("koreader", "kobo") else "web",
            started=started, ended=ended, seconds=int(seconds),
            start_percent=None if end is None or delta is None else min(max(end - delta, 0.0), 100.0), end_percent=end,
            # Worked out from a Kobo's running total: some time since the sync before.
            timed=not s.get("sync_interval_started_at")))
    return sessions


def _reviews(rows, known):
    """A rating and a note on the same book make one review. BookOrbit shows neither to others."""
    reviews = {}
    for table in ("user_book_ratings", "user_book_notes"):
        for r in rows[table]:
            stars = number(r.get("rating_exact") or r.get("rating"))
            text = (r.get("note") or "").strip()
            if r["book_id"] not in known or not (stars or text):
                continue
            review = reviews.setdefault((r["user_id"], r["book_id"]), Review(user=r["user_id"], book=r["book_id"]))
            if stars:
                review.rating = min(max(round(stars * 2), 1), 10)
            else:
                review.text = text
            changed = _time(r["updated_at"])
            if changed and (review.changed is None or changed > review.changed):
                review.changed = changed
    return list(reviews.values())


def read(path):
    """The dump as a Source. Raises SourceError."""
    kind = _kind(path)
    if kind == "custom":
        raise SourceError("The dump is in PostgreSQL's own format. Make it again with --format=plain.", "custom_format")
    if kind == "utf16":
        raise SourceError("The dump was saved by PowerShell, which changes letters outside English. "
                          "Make it again from another shell, or with pg_dump's --file option.", "powershell")
    if kind == "other":
        raise SourceError("This isn't a PostgreSQL dump.", "not_a_dump")
    try:
        rows, columns, counted = _tables(path)
    except UnicodeDecodeError as ex:
        raise SourceError("The dump isn't in UTF-8. Make it again with --encoding=UTF8.", "encoding") from ex
    _check(rows, columns)
    try:
        return _source(rows, counted)
    except (KeyError, TypeError, ValueError) as ex:
        raise SourceError("The dump holds a value that BookOrbit doesn't write ({}).".format(ex), "damaged") from ex


def _source(rows, counted):
    left = Counter()
    for (table, user), count in counted.items():
        left[LEFT_OUT[table], user] += count
    books = _books(rows)
    known = {b.id for b in books}
    left["books_without_file", None] += len(rows["books"]) - len(books)
    left["subtitles", None] += sum(1 for m in rows["book_metadata"] if m.get("subtitle") and m["book_id"] in known)
    shelves = _shelves(rows, known)
    magic, stay = _magic_shelves(rows, shelves, known)
    highlights = _highlights(rows, known, left)
    return Source(
        app=APP, libraries=[Library(id=r["id"], name=r["name"]) for r in rows["libraries"]],
        books=books, users=_users(rows), shelves=shelves, magic_shelves=magic,
        statuses=[ReadStatus(user=r["user_id"], book=r["book_id"], status=STATUSES[r["status"]],
                             finished=_time(r["finished_at"]) if STATUSES[r["status"]] == "finished" else None,
                             changed=_time(r["updated_at"]))
                  for r in rows["user_book_status"] if r["status"] in STATUSES and r["book_id"] in known],
        places=_places(rows, books), highlights=highlights, bookmarks=_bookmarks(rows, known, left),
        sessions=_sessions(rows), reviews=_reviews(rows, known),
        left_out=[LeftOut(what=what, user=user, count=count) for (what, user), count in left.items() if count] + stay)
