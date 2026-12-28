# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Reads a Grimmory database dump (`mariadb-dump` or `mysqldump`) into a model.Source.

Everything Grimmory knows is in its MariaDB: by default it doesn't write edits into the book
files. Its API shows an administrator only their own reading data, so a dump is the one way to
everybody's. Only the standard library is needed, and nothing here imports the rest of CWA.
"""

import json
import operator as operators
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from .model import (Book, BookFile, Bookmark, Highlight, LeftOut, Library, MagicShelf, Place, ReadStatus,
                    Review, Session, Shelf, Source, SourceError, User)
from .values import (NoRule, fraction, highlight_color, is_bcrypt, number, shelf_rule, tag_name)

APP = "grimmory"

# table: the columns that must be there. Without one of these the move would lose data unseen.
REQUIRED = {
    "users": ("id", "username", "password_hash", "email"),
    "user_permissions": ("user_id", "permission_upload", "permission_download",
                         "permission_edit_metadata", "permission_admin"),
    "user_library_mapping": ("user_id", "library_id"),
    "library": ("id", "name"),
    "library_path": ("id", "path"),
    "book": ("id", "library_id", "library_path_id", "added_on", "deleted"),
    "book_file": ("id", "book_id", "file_name", "file_sub_path", "book_type", "initial_hash", "current_hash"),
    "book_metadata": ("book_id", "title", "publisher", "published_date", "description", "isbn_13",
                      "isbn_10", "language", "series_name", "series_number"),
    "author": ("id", "name"),
    "book_metadata_author_mapping": ("book_id", "author_id"),
    "category": ("id", "name"),
    "book_metadata_category_mapping": ("book_id", "category_id"),
    "shelf": ("id", "user_id", "name"),
    "book_shelf_mapping": ("book_id", "shelf_id"),
    "user_book_progress": ("user_id", "book_id", "last_read_time", "read_status", "date_finished"),
}
# Read when they are there; a Grimmory without one of them has nothing to lose in it.
OPTIONAL = {
    "tag": ("id", "name"),
    "book_metadata_tag_mapping": ("book_id", "tag_id"),
    "mood": ("id", "name"),
    "book_metadata_mood_mapping": ("book_id", "mood_id"),
    "user_content_restriction": ("user_id", "restriction_type", "mode", "value"),
    "magic_shelf": ("user_id", "name", "filter_json"),
    "user_book_file_progress": ("user_id", "book_file_id", "position_data", "progress_percent", "last_read_time"),
    "annotations": ("user_id", "book_id", "cfi", "text", "color", "note", "chapter_title", "created_at"),
    "book_notes_v2": ("user_id", "book_id", "cfi", "selected_text", "note_content", "color",
                      "chapter_title", "created_at"),
    "book_notes": ("user_id", "book_id", "title", "content", "updated_at"),
    "book_marks": ("user_id", "book_id", "cfi", "title", "created_at"),
    "reading_sessions": ("id", "user_id", "book_id", "start_time", "end_time", "duration_seconds",
                         "start_progress", "end_progress"),
    "koreader_user": ("password_md5", "sync_enabled", "booklore_user_id"),
    "email_recipient_v2": ("user_id", "email", "is_default"),
}
# Columns worth having that an older or newer Grimmory may lack.
EXTRA = {
    "users": ("provisioning_method", "oidc_subject"),
    "book": ("book_cover_hash", "audiobook_cover_hash", "is_physical"),
    "book_file": ("is_book", "is_folder_based", "codec"),
    "book_metadata": ("subtitle", "narrator", "asin", "goodreads_id", "hardcover_id", "hardcover_book_id",
                      "google_id", "comicvine_id", "lubimyczytac_id", "ranobedb_id", "audible_id",
                      "openlibrary_id", "douban_id", "age_rating", "content_rating"),
    "book_metadata_author_mapping": ("sort_order",),
    "shelf": ("is_public",),
    "magic_shelf": ("is_public",),
    "annotations": ("style",),
    "book_marks": ("notes",),
    "reading_sessions": ("book_type", "start_location"),
    "user_book_file_progress": ("position_href", "content_source_progress_percent"),
    "user_book_progress": (
        "read_status_modified_time", "personal_rating", "epub_progress", "epub_progress_percent",
        "pdf_progress", "pdf_progress_percent", "cbx_progress", "cbx_progress_percent",
        "koreader_progress", "koreader_progress_percent", "koreader_last_sync_time",
        "kobo_progress_percent", "kobo_progress_received_time"),
}
# table: what the admin is told stays behind. Counted for each person where the table has one.
LEFT_OUT = {
    "pdf_annotations": "pdf_highlights",
    "opds_user_v2": "opds_passwords",
}

IDENTIFIERS = {   # calibre's name: Grimmory's column
    "amazon": "asin", "goodreads": "goodreads_id", "google": "google_id",
    "hardcover-slug": "hardcover_id", "hardcover-id": "hardcover_book_id",
    "comicvine": "comicvine_id", "lubimyczytac": "lubimyczytac_id", "ranobedb": "ranobedb_id",
    "audible": "audible_id", "openlibrary": "openlibrary_id", "douban": "douban_id"}

STATUSES = {"READ": "finished", "READING": "in_progress", "RE_READING": "in_progress",
            "PARTIALLY_READ": "in_progress", "PAUSED": "in_progress"}
# CWA has no such status, so the books go on a shelf of that name.
STATUS_SHELVES = {"PAUSED": "Paused", "ABANDONED": "Abandoned", "WONT_READ": "Won't read"}

# The colours Grimmory's reader offers.
COLORS = {"#facc15": "yellow", "#4ade80": "green", "#38bdf8": "blue", "#f472b6": "red", "#fb923c": "yellow"}


# -- the dump ----------------------------------------------------------------------------------

_INSERT = re.compile(r"INSERT (?:IGNORE )?INTO `(\w+)` (?:\(([^)]*)\) )?VALUES")
_COLUMN = re.compile(r"\s+`(\w+)` ")
# One value and what follows it. mariadb-dump escapes line breaks, so a row never spans lines.
_CELL = re.compile(r"\s*(?:(?:_binary )?'([^'\\]*(?:(?:\\.|'')[^'\\]*)*)'|([^,()']+))\s*([,)])", re.S)
_ESCAPE = re.compile(r"\\(.)|''", re.S)
_CONTROL = {"0": "\0", "b": "\b", "n": "\n", "r": "\r", "t": "\t", "Z": "\x1a"}


def _unescape(match):
    code = match[1]
    return "'" if code is None else _CONTROL.get(code, code)


def _kind(path):
    """The first bytes tell a plain dump from the forms that can't be read."""
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
    except OSError as ex:
        raise SourceError("The file can't be opened: {}".format(ex.strerror or ex)) from ex
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf16" if _is_dump(head.decode("utf-16", "ignore")) else "other"
    return "plain" if _is_dump(head.decode("utf-8", "ignore")) else "other"


def _is_dump(head):
    return bool(re.search(r"^-- (MariaDB|MySQL) dump |^(CREATE TABLE|INSERT INTO) `", head, re.M))


def recognises(path):
    """Whether this is a MariaDB or MySQL dump. read() says what is wrong with it."""
    return _kind(path) != "other"


def _rows_of(text):
    """The rows of `(1,'a',NULL),(2,...);` as lists of str or None."""
    at = text.find("(")
    while at >= 0:
        row, at = [], at + 1
        while True:
            cell = _CELL.match(text, at)
            if not cell:
                raise ValueError(text[at:at + 40])
            quoted, bare, after = cell.groups()
            if quoted is None:
                bare = bare.strip()
                row.append(None if bare.upper() == "NULL" else bare)
            else:
                row.append(_ESCAPE.sub(_unescape, quoted) if "\\" in quoted or "''" in quoted else quoted)
            at = cell.end()
            if after == ")":
                break
        yield row
        while at < len(text) and text[at] in ", \t":
            at += 1
        if at >= len(text) or text[at] != "(":
            return


def _tables(path):
    """{table: [row, ...]} with the columns named above, their columns, and a Counter of the
    LEFT_OUT tables by (table, user id). Every other table is skipped, whatever its size."""
    wanted = {table: set(columns) | set(EXTRA.get(table, ()))
              for table, columns in {**REQUIRED, **OPTIONAL}.items()}
    rows, columns, left = {}, {}, Counter()
    creating = inserting = None     # the table whose CREATE or INSERT we are in
    names, complete = [], False
    with open(path, encoding="utf-8", newline="\n") as f:
        for line in f:
            if creating:
                column = _COLUMN.match(line)
                if column:
                    columns[creating].append(column[1])
                elif line.startswith(")"):
                    creating = None
                continue
            text = line.rstrip("\r\n")
            if line.startswith("CREATE TABLE `"):
                creating = line.split("`", 2)[1]
                columns[creating] = []
                if creating in wanted:
                    rows.setdefault(creating, [])
                continue
            header = _INSERT.match(line)
            if header:
                inserting, text = header[1], text[header.end():]
                names = [n.strip(" `") for n in header[2].split(",")] if header[2] else columns.get(inserting, [])
            elif not inserting or not line.startswith("("):
                inserting = None
                complete = complete or line.startswith("-- Dump completed") or "SQL_NOTES=@OLD_SQL_NOTES" in line
                continue
            if inserting not in wanted and inserting not in LEFT_OUT:
                continue
            try:
                for row in _rows_of(text):
                    if len(row) != len(names):
                        raise ValueError(len(row))
                    record = dict(zip(names, row))
                    if inserting in wanted:
                        rows.setdefault(inserting, []).append(
                            {name: record[name] for name in wanted[inserting] & record.keys()})
                    else:
                        left[inserting, record.get("user_id")] += 1
            except ValueError as ex:
                if next(f, None) is None:
                    break   # cut off in the middle of a line
                raise SourceError("The dump is damaged: a line of the table {} can't be read."
                                  .format(inserting), "damaged") from ex
    if not complete:
        raise SourceError("The dump stops before its end. Make it again and check that there is "
                          "enough free space.", "incomplete")
    return rows, columns, left


def _check(rows, columns):
    if "library_path" not in columns or "book_metadata" not in columns or "users" not in columns:
        raise SourceError("This is a MariaDB dump, but it isn't from Grimmory.", "other_app")
    missing = []
    for table, needed in REQUIRED.items():
        if table not in columns:
            missing.append(table)
        else:
            missing += ["{}.{}".format(table, name) for name in needed if name not in columns[table]]
    if missing:
        raise SourceError("This Grimmory version isn't supported: the dump lacks {}. Update Grimmory "
                          "and make the dump again.".format(", ".join(missing)), "version")
    if not rows["users"]:
        raise SourceError("The dump holds no data. Make it again without --no-data.", "no_data")
    for table, needed in OPTIONAL.items():
        if not set(needed) <= set(columns.get(table, ())):
            rows[table] = []


# -- values ------------------------------------------------------------------------------------

def _time(value):
    """mariadb-dump writes times in UTC."""
    try:
        return datetime.fromisoformat(value).replace(tzinfo=timezone.utc) if value else None
    except ValueError:   # 0000-00-00
        return None


def _yes(value):
    return value not in (None, "0", "")


def _by(rows, name):
    found = defaultdict(list)
    for row in rows:
        found[row[name]].append(row)
    return found


# -- magic shelves -----------------------------------------------------------------------------

_TEXT = {"contains": "contains", "does_not_contain": "not_contains", "starts_with": "begins_with",
         "ends_with": "ends_with", "equals": "equal", "not_equals": "not_equal"}
_LISTS = {"includes_any": "in", "excludes_all": "not_in"}
_WHOLE = {"equals": "equal", "not_equals": "not_equal", **_LISTS}
_EMPTY = {"is_empty": "is_empty", "is_not_empty": "is_not_empty"}
_NUMBERS = {"equals": "equal", "not_equals": "not_equal", "greater_than": "greater",
            "greater_than_equal_to": "greater_or_equal", "less_than": "less",
            "less_than_equal_to": "less_or_equal"}
_FIELDS = {   # Grimmory's field: CWA's field, the operators that mean the same in both
    "title": ("title", _TEXT),
    "publisher": ("publisher", {**_TEXT, **_LISTS, **_EMPTY}),
    "seriesName": ("series", {**_TEXT, **_LISTS, **_EMPTY}),
    "description": ("comments", {"contains": "contains", "does_not_contain": "not_contains", **_EMPTY}),
    "language": ("language", {**_WHOLE, **_EMPTY}),     # the importer turns "en" into CWA's "eng"
    "fileType": ("format", _WHOLE),
    "authors": ("author", {**_TEXT, **_LISTS, **_EMPTY}),
    # Categories, tags and moods all become tags, so "has no category" can't be told any more.
    "categories": ("tag", {**_TEXT, **_LISTS}),
    "genre": ("tag", {**_TEXT, **_LISTS}),
    "tags": ("tag", {**_TEXT, **_LISTS}),
    "moods": ("tag", {**_TEXT, **_LISTS}),
    "contentRating": ("tag", _WHOLE),
}
_LIST_FIELDS = ("authors", "categories", "genre", "tags", "moods")
_NUMBER_FIELDS = {"seriesNumber": "series_index", "pageCount": "pages", "personalRating": "my_rating", "fileSize": "file_size"}
_PROGRESS = ("koreader_progress_percent", "kobo_progress_percent", "pdf_progress_percent", "epub_progress_percent",
             "cbx_progress_percent")
_DATE_FIELDS = {"publishedDate": "pubdate", "addedOn": "timestamp", "dateFinished": "finished",
                "lastReadTime": "last_read"}
_CAN_BE_EMPTY = ("pubdate", "my_rating", "finished", "last_read")
_PRESENT = {"publisher": "publisher", "seriesName": "series", "description": "comments", "language": "language",
            "authors": "author", "personalRating": "my_rating", "publishedDate": "pubdate"}
_NOT_WITHOUT = ("publisher", "seriesName", "description", "language")   # "isn't X" leaves out books without any
_RATINGS = ("EVERYONE", "TEEN", "MATURE", "ADULT", "EXPLICIT")
_DAYS = {"days": 1, "weeks": 7, "months": 30, "years": 365}
_AGES = {0, 6, 10, 13, 16, 18, 21}


def age_tag(age):
    return "{}+".format(age) if age else "All ages"


def rating_tag(name):
    """Grimmory keeps TEEN and shows Teen."""
    return tag_name(name.capitalize() if name and name.isupper() else name)


class _Rules:
    """Turns the rules of one person's magic shelves into CWA's. NoRule names the field that can't be."""

    def __init__(self, user, shelves, ages, reading, books):
        self.user, self.ages, self.reading = user, ages, reading
        self.shelves = {s.id for s in shelves if s.user == user or s.public}
        # The states that are a shelf in CWA. One without a shelf has no books.
        self.on = {state: next((s.id for s in shelves if s.user == user and s.name.strip().casefold() == name.casefold()
                                and not s.public), None) for state, name in STATUS_SHELVES.items()}
        states = {r["book_id"]: r["read_status"] or "UNSET" for r in reading if r["book_id"] in books}
        self.states = set(states.values()) | ({"UNSET"} if len(states) < len(books) else set())

    def rule(self, rule):
        if not isinstance(rule, dict):
            raise NoRule
        if rule.get("type") == "group" or "rules" in rule:
            join, rules = str(rule.get("join")).upper(), [self.rule(r) for r in rule.get("rules") or []]
            if not rules or join not in ("AND", "OR"):
                raise NoRule
            return _group(join, rules)
        field, operator, value = rule.get("field"), rule.get("operator"), rule.get("value")
        try:
            values = [str(v) for v in (value if isinstance(value, list) else [value]) if v not in (None, "")]
            if field in _NUMBER_FIELDS:
                ours = _number_rule(_NUMBER_FIELDS[field], operator, rule)
                if field == "seriesNumber":     # calibre numbers a book outside a series too
                    return {"condition": "AND", "rules": [ours, shelf_rule("series", "is_not_empty", None)]}
                if field == "personalRating" and operator == "not_equals":
                    return {"condition": "AND", "rules": [ours, shelf_rule("my_rating", "is_not_empty", None, "integer", "select")]}
                return ours
            if field in _DATE_FIELDS:
                return _date_rule(_DATE_FIELDS[field], operator, rule)
            if field in _FIELDS:
                return _text_rule(field, operator, values)
            if field == "metadataPresence" and operator in ("equals", "not_equals"):
                return _presence_rule(values, operator == "equals")
            if field in ("readingProgress", "ageRating") or field in ("readStatus", "shelf") and values:
                return getattr(self, "_" + field)(operator, values, rule)
            raise NoRule
        except NoRule:
            raise NoRule(field) from None

    def _readStatus(self, operator, states, _rule):
        """CWA knows finished and being read; Grimmory's other states are shelves here. States that
        CWA can't tell apart come over when the rule asks for all of them that are in use."""
        if operator not in _WHOLE:
            raise NoRule
        states, rules = set(states), []
        for alike in ({"READING", "RE_READING", "PARTIALLY_READ"}, {"UNREAD", "UNSET"}):
            if states & alike and alike & self.states - states:
                raise NoRule
        if "READ" in states:
            rules.append(_status(1))
        if states & {"READING", "RE_READING", "PARTIALLY_READ"}:
            # A book on one of those shelves that was opened is also being read in CWA.
            rules.append(_group("AND", [_status(2)] + [
                _on_shelf(self.on[state], True) for state in STATUS_SHELVES if state not in states and self.on[state]]))
        elif "PAUSED" in states and self.on["PAUSED"]:
            rules.append(_on_shelf(self.on["PAUSED"]))
        rules += [_on_shelf(self.on[state]) for state in ("ABANDONED", "WONT_READ") if state in states and self.on[state]]
        if states & {"UNREAD", "UNSET"}:    # CWA's "unread" is every book that isn't finished
            rules.append(_group("AND", [_status(1, True), _status(2, True)] + [
                _on_shelf(self.on[state], True) for state in ("ABANDONED", "WONT_READ") if self.on[state]]))
        if not rules:
            raise NoRule
        rules = _group("OR", rules)
        return _opposite(rules) if _WHOLE[operator] in ("not_equal", "not_in") else rules

    def _readingProgress(self, operator, _values, rule):
        """CWA counts a finished book as 100 percent, Grimmory by the place in it."""
        ours = _number_rule("progress", operator, rule)
        for r in self.reading:
            if r["read_status"] == "READ":
                there = max(number(r.get(column)) or 0 for column in _PROGRESS)
                if _fits(ours, there) != _fits(ours, 100):
                    raise NoRule
        return ours

    def _shelf(self, operator, ids, _rule):
        if not set(ids) <= self.shelves:
            raise NoRule
        if operator in ("equals", "includes_any"):
            return _group("OR", [_on_shelf(i) for i in ids])
        if operator == "includes_all":
            return _group("AND", [_on_shelf(i) for i in ids])
        if operator in ("not_equals", "excludes_all"):
            return _group("AND", [_on_shelf(i, True) for i in ids])
        raise NoRule

    def _ageRating(self, operator, values, rule):
        """Ages are tags in CWA, so a comparison becomes the list of the ages that fit."""
        low, high = (number(rule.get(k)) for k in ("valueStart", "valueEnd"))
        limit = number(values[0]) if values else None
        fits = {"in_between": low is not None and high is not None and (lambda age: low <= age <= high)}
        if limit is not None:
            fits.update({"equals": lambda age: age == limit, "not_equals": lambda age: age != limit,
                         "greater_than": lambda age: age > limit, "less_than": lambda age: age < limit,
                         "greater_than_equal_to": lambda age: age >= limit,
                         "less_than_equal_to": lambda age: age <= limit})
        tags = [age_tag(age) for age in sorted(self.ages) if fits[operator](age)] if fits.get(operator) else []
        if not tags:
            raise NoRule
        return shelf_rule("tag", "in", tags)


def _group(join, rules):
    return rules[0] if len(rules) == 1 else {"condition": join, "rules": rules}


def _opposite(rule):
    if "condition" in rule:
        return {"condition": "OR" if rule["condition"] == "AND" else "AND", "rules": [_opposite(r) for r in rule["rules"]]}
    return {**rule, "operator": "not_equal" if rule["operator"] == "equal" else "equal"}


def _fits(rule, value):
    """Whether a number passes a rule on numbers, or a group of them."""
    if "condition" in rule:
        return all(_fits(r, value) for r in rule["rules"])
    return getattr(operators, {"equal": "eq", "not_equal": "ne", "greater": "gt", "greater_or_equal": "ge", "less": "lt",
                               "less_or_equal": "le"}[rule["operator"]])(value, rule["value"])


def _status(state, is_not=False):
    return shelf_rule("read_status", "not_equal" if is_not else "equal", state, "integer", "radio")


def _on_shelf(shelf_id, is_not=False):
    """The importer puts CWA's id of the shelf in."""
    return shelf_rule("shelf", "not_equal" if is_not else "equal", shelf_id, "integer", "select")


def _text_rule(field, operator, values):
    name, operators = _FIELDS[field]
    if field == "contentRating" and operator in ("not_equals", "excludes_all"):     # one of the others, as an unrated book doesn't count
        operator, values = "includes_any", [r for r in _RATINGS if r not in values]
    if operator in ("does_not_contain", "not_equals", "excludes_all") and operator in operators and field in _NOT_WITHOUT and values:
        rule = shelf_rule(name, operators[operator], values if operator == "excludes_all" else values[0])
        return {"condition": "AND", "rules": [rule, shelf_rule(name, "is_not_empty", None)]}
    if field in _LIST_FIELDS:
        operator = {"equals": "includes_any", "not_equals": "excludes_all"}.get(operator, operator)
    clean = rating_tag if field == "contentRating" else tag_name if name == "tag" else str.upper if name == "format" else str
    values = [clean(v) for v in values]
    if operator in _EMPTY and operator in operators:
        return shelf_rule(name, operators[operator], None)
    if not values:
        raise NoRule
    if operator == "includes_all" and field in _LIST_FIELDS:
        return {"condition": "AND", "rules": [shelf_rule(name, "equal", v) for v in values]}
    if operator not in operators:
        raise NoRule
    if operator in _LISTS:
        return shelf_rule(name, operators[operator], values)
    if len(values) != 1:
        raise NoRule
    return shelf_rule(name, operators[operator], values[0])


def _number_rule(name, operator, rule):
    if operator in _EMPTY and name in _CAN_BE_EMPTY:
        return shelf_rule(name, operator, None, "integer", "select")

    def one(operator, value):
        value = number(value)
        if value is None:
            raise NoRule
        if name == "my_rating":
            if value not in range(1, 11):
                raise NoRule
            return shelf_rule(name, operator, int(value), "integer", "select")
        if name == "file_size":     # Grimmory counts kilobytes
            value = round(value / 1024, 3)
        return shelf_rule(name, operator, int(value) if value == int(value) else value, "double", "number")

    if operator == "in_between":
        return _group("AND", [one("greater_or_equal", rule.get("valueStart")), one("less_or_equal", rule.get("valueEnd"))])
    if operator not in _NUMBERS:
        raise NoRule
    return one(_NUMBERS[operator], rule.get("value"))


def _date_rule(name, operator, rule):
    if operator in _EMPTY and name in _CAN_BE_EMPTY:
        return shelf_rule(name, operator, None, "date")
    if operator in ("within_last", "older_than"):
        unit, count = _DAYS.get(str(rule.get("valueEnd") or "days").lower()), number(rule.get("value"))
        if unit is None or count is None or count < 0:
            raise NoRule
        return shelf_rule(name, "newer_than" if operator == "within_last" else "older_than",
                          str(int(count * unit)), "date")

    def one(operator, value, days=0):
        try:
            day = date.fromisoformat(str(value)[:10]) + timedelta(days=days)
        except (OverflowError, ValueError):
            raise NoRule from None
        return shelf_rule(name, operator, day.isoformat(), "date")

    # CWA's "since" and "before" leave out the day itself.
    if operator == "in_between":
        return _group("AND", [one("newer_than", rule.get("valueStart"), -1), one("older_than", rule.get("valueEnd"), 1)])
    how = {"equals": ("equal", 0), "greater_than": ("newer_than", 0), "greater_than_equal_to": ("newer_than", -1),
           "less_than": ("older_than", 0), "less_than_equal_to": ("older_than", 1)}.get(operator)
    if how is None:
        raise NoRule
    return one(how[0], rule.get("value"), how[1])


def _presence_rule(values, there):
    """Grimmory's "has metadata"."""
    if values == ["thumbnailUrl"]:
        return shelf_rule("has_cover", "equal", int(there), "integer", "select")
    if len(values) != 1 or values[0] not in _PRESENT:
        raise NoRule
    return shelf_rule(_PRESENT[values[0]], "is_not_empty" if there else "is_empty", None)


def _magic_shelves(rows, shelves, books):
    """The magic shelves, and a LeftOut for each that stays behind. A shelf with only some of its
    rules would show other books than it did in Grimmory, so one rule without a match drops all of it."""
    ages = _AGES | {int(m["age_rating"]) for m in rows["book_metadata"] if (m.get("age_rating") or "").isdigit()}
    reading = _by(rows["user_book_progress"], "user_id")
    magic, left = [], []
    for row in rows["magic_shelf"]:
        try:
            rules = _Rules(row["user_id"], shelves, ages, reading[row["user_id"]], books).rule(json.loads(row["filter_json"] or "null"))
        except (NoRule, TypeError, ValueError, RecursionError) as ex:
            field = ex.args[0] if isinstance(ex, NoRule) and ex.args else None
            left.append(LeftOut(what="magic_shelves", count=1, user=row["user_id"], name=row["name"], rule=field))
            continue
        if "condition" not in rules:
            rules = {"condition": "AND", "rules": [rules]}
        magic.append(MagicShelf(user=row["user_id"], name=row["name"], rules=rules, public=_yes(row.get("is_public"))))
    return magic, left


# -- the parts of a Source ---------------------------------------------------------------------

_BY_TYPE = {"EPUB": "EPUB", "PDF": "PDF", "CBX": "CBZ", "AUDIOBOOK": "M4B"}


def _format(row):
    """The format a file name says; `book_type` lumps all comics and all audio together."""
    extension = row["file_name"].rsplit(".", 1)[-1].upper() if "." in row["file_name"] else ""
    if _yes(row.get("is_folder_based")):
        return ""   # a folder of audio files: the importer sees what is in it
    return extension if re.fullmatch(r"[A-Z0-9]{2,6}", extension) else _BY_TYPE.get(row["book_type"], "")


def _path(root, *parts):
    return "/".join([(root or "").rstrip("/\\"), *(p.strip("/") for p in parts if p and p.strip("/"))])


def _books(rows):
    meta = {m["book_id"]: m for m in rows["book_metadata"]}
    roots = {r["id"]: r["path"] for r in rows["library_path"]}
    files = _by(rows["book_file"], "book_id")
    names = {t: {r["id"]: r["name"] for r in rows[t]} for t in ("author", "category", "tag", "mood")}
    authors, categories, tags, moods = (_by(rows["book_metadata_{}_mapping".format(t)], "book_id")
                                        for t in ("author", "category", "tag", "mood"))
    books = []
    for row in rows["book"]:
        content = [f for f in files[row["id"]] if f.get("is_book") != "0"]
        if _yes(row["deleted"]) or not content or row["library_path_id"] not in roots:
            continue
        content.sort(key=lambda f: int(f["id"]))
        m = defaultdict(lambda: None, meta.get(row["id"], {}))
        isbn = m["isbn_13"] or m["isbn_10"]
        identifiers = {"isbn": isbn} if isbn else {}
        identifiers.update({name: m[column] for name, column in IDENTIFIERS.items() if m[column]})
        all_tags = [tag_name(names["category"].get(r["category_id"])) for r in categories[row["id"]]]
        all_tags += [tag_name(names["tag"].get(r["tag_id"])) for r in tags[row["id"]]]
        all_tags += [tag_name(names["mood"].get(r["mood_id"])) for r in moods[row["id"]]]
        all_tags += [rating_tag(m["content_rating"]), age_tag(int(m["age_rating"])) if (m["age_rating"] or "").isdigit() else ""]
        cover = "cover.jpg" if row.get("book_cover_hash") else \
            "audiobook-cover.jpg" if row.get("audiobook_cover_hash") else None
        books.append(Book(
            id=row["id"], library=row["library_id"], added=_time(row["added_on"]),
            title=m["title"] or content[0]["file_name"].rsplit(".", 1)[0], unread=not m["title"],
            authors=[names["author"][r["author_id"]]
                     for r in sorted(authors[row["id"]], key=lambda r: int(r.get("sort_order") or 0))
                     if names["author"].get(r["author_id"])],
            files=[BookFile(id=f["id"], fmt=_format(f),
                            path=_path(roots[row["library_path_id"]], f["file_sub_path"], f["file_name"]),
                            checksums=[] if _yes(f.get("is_folder_based")) else
                            list(dict.fromkeys(h for h in (f["current_hash"], f["initial_hash"]) if h)))
                   for f in content],
            series=m["series_name"] or None,
            series_index=number(m["series_number"]) if m["series_name"] else None,
            publisher=m["publisher"] or None,
            pubdate=m["published_date"] if re.match(r"(?!0000)\d{4}-\d\d-\d\d$", m["published_date"] or "") else None,
            languages=[m["language"]] if m["language"] else [],
            tags=list({t.lower(): t for t in reversed(all_tags) if t}.values())[::-1],
            identifiers=identifiers, description=m["description"] or None,
            cover="images/{}/{}".format(row["id"], cover) if cover else None))
    return books


def _limits(rows, ages):
    """The tags a person doesn't see, and by kind the ones of which a book needs one. Grimmory asks
    for one of each kind; CWA for one in all, so the caller keeps the first kind only."""
    denied, allowed = [], {}
    for r in rows:
        kind, value = r["restriction_type"], r["value"]
        if kind == "AGE_RATING":    # hides books for this age and older
            if r["mode"] == "EXCLUDE" and (value or "").isdigit():
                denied += [age_tag(age) for age in sorted(ages) if age >= int(value)]
            continue
        tag = rating_tag(value) if kind == "CONTENT_RATING" else tag_name(value)
        if tag and r["mode"] == "EXCLUDE":
            denied.append(tag)
        elif tag and r["mode"] == "ALLOW_ONLY":
            allowed.setdefault(kind, []).append(tag)
    return denied, allowed


def _users(rows, left):
    permissions = {r["user_id"]: r for r in rows["user_permissions"]}
    access = _by(rows["user_library_mapping"], "user_id")
    libraries = {r["id"] for r in rows["library"]}
    kosync = {r["booklore_user_id"]: r["password_md5"] for r in rows["koreader_user"] if _yes(r["sync_enabled"])}
    mail = _by((r for r in rows["email_recipient_v2"] if _yes(r["is_default"])), "user_id")
    limits = _by(rows["user_content_restriction"], "user_id")
    ages = _AGES | {int(m["age_rating"]) for m in rows["book_metadata"] if (m.get("age_rating") or "").isdigit()}
    users = []
    for u in rows["users"]:
        can = permissions.get(u["id"], {})
        admin = _yes(can.get("permission_admin"))
        mine = {r["library_id"] for r in access[u["id"]]} & libraries
        denied, allowed = _limits(limits[u["id"]], ages)
        if len(allowed) > 1:
            left["content_limits", u["id"]] += len(allowed) - 1
        users.append(User(
            id=u["id"], name=u["username"], email=u["email"] or None, admin=admin,
            password_hash=u["password_hash"] if is_bcrypt(u["password_hash"]) else None,
            sso=bool(u.get("oidc_subject")) or u.get("provisioning_method") == "OIDC",
            download=admin or _yes(can.get("permission_download")),
            upload=admin or _yes(can.get("permission_upload")),
            edit=admin or _yes(can.get("permission_edit_metadata")),
            ereader_mail=",".join(dict.fromkeys(r["email"] for r in mail[u["id"]])) or None,
            denied_tags=list(dict.fromkeys(denied)),
            allowed_tags=list(dict.fromkeys(next(iter(allowed.values()), []))),
            libraries=None if admin or mine == libraries else sorted(mine, key=int),
            kosync_md5=(kosync.get(u["id"]) or "").lower() or None))
    return users


def _shelves(rows, known):
    """The shelves, and one for each status that CWA doesn't have."""
    on = _by(rows["book_shelf_mapping"], "shelf_id")
    shelves, by_name = [], {}
    for s in rows["shelf"]:
        # Grimmory makes the shelf of this name itself, and sends its books to the Kobo.
        shelf = Shelf(id=s["id"], user=s["user_id"], name=s["name"], public=_yes(s.get("is_public")),
                      kobo_sync=s["name"] == "Kobo",
                      books=[r["book_id"] for r in on[s["id"]] if r["book_id"] in known])
        shelves.append(shelf)
        by_name.setdefault((shelf.user, shelf.name.strip().casefold()), shelf)
    for r in rows["user_book_progress"]:
        name = STATUS_SHELVES.get(r["read_status"])
        if not name or r["book_id"] not in known:
            continue
        shelf = by_name.get((r["user_id"], name.casefold()))
        if shelf is None or shelf.public:   # a status is private
            shelf = Shelf(id="status-{}-{}".format(r["user_id"], r["read_status"]), user=r["user_id"], name=name,
                          books=[])
            by_name[r["user_id"], name.casefold()] = shelf
            shelves.append(shelf)
        if r["book_id"] not in shelf.books:
            shelf.books.append(r["book_id"])
    return shelves


def _position(kind, value, chapter=None, within=None):
    """Grimmory's place in a file of this type, as fields of a Place. After a Kobo it knows the
    chapter's file and how far into it, and no CFI."""
    if kind == "AUDIOBOOK":     # milliseconds
        return {"seconds": number(value) / 1000} if number(value) else {}
    if kind in ("PDF", "CBX"):
        return {"page": int(number(value))} if (number(value) or 0) >= 1 else {}
    if (value or "").startswith("epubcfi("):
        return {"cfi": value}
    return {"kobo": (chapter, number(within))} if chapter and number(within) is not None else {}


def _places(rows, books):
    """One place for each file somebody read: the newest of what Grimmory's own reader, KOReader
    and the Kobo saved, as Grimmory keeps those side by side."""
    kinds = {f["id"]: f["book_type"] for f in rows["book_file"]}
    files = {b.id: [f.id for f in b.files] for b in books}
    book_of = {f: book for book, ids in files.items() for f in ids}
    found = defaultdict(list)   # (user, file): places

    def add(user, file, done, when, **position):
        if done or position:
            found[user, file].append(Place(user=user, book=book_of[file], file=file, fraction=done,
                                           changed=_time(when), **position))

    for r in rows["user_book_file_progress"]:
        if r["book_file_id"] in book_of:
            add(r["user_id"], r["book_file_id"], fraction(r["progress_percent"]), r["last_read_time"],
                **_position(kinds[r["book_file_id"]], r["position_data"], r.get("position_href"),
                            r.get("content_source_progress_percent")))
    for r in rows["user_book_progress"]:
        user, ids = r["user_id"], files.get(r["book_id"], [])
        for kind, column in (("EPUB", "epub_progress"), ("PDF", "pdf_progress"), ("CBX", "cbx_progress")):
            file = next((f for f in ids if kinds[f] == kind), None)
            # Older versions kept the place here only.
            if file and (user, file) not in found:
                add(user, file, fraction(r.get(column + "_percent")), r["last_read_time"],
                    **_position(kind, r.get(column)))
        epub = next((f for f in ids if kinds[f] == "EPUB"), None)
        if epub:
            done = number(r.get("koreader_progress_percent")) or 0   # 0 to 1, as KOReader sends it
            pointer = r.get("koreader_progress") or ""
            add(user, epub, min(max(done, 0), 1), r.get("koreader_last_sync_time"),
                **({"xpointer": pointer} if done and pointer.startswith("/body") else {}))
            add(user, epub, fraction(r.get("kobo_progress_percent")), r.get("kobo_progress_received_time"))
    never = datetime.min.replace(tzinfo=timezone.utc)
    # Grimmory copies a device's place to its reader within the same second: keep the exact one.
    exact = lambda p: 3 if p.cfi or p.page else 2 if p.xpointer else 1 if p.kobo else 0
    return [max(places, key=lambda p: ((p.changed or never).replace(microsecond=0), exact(p)))
            for places in found.values()]


def _highlights(rows, books, left):
    kinds = {f["id"]: f["book_type"] for f in rows["book_file"]}
    # A CFI names a place in the book's reflowable file.
    file_of = {b.id: next((f.id for f in b.files if kinds[f.id] not in ("PDF", "CBX", "AUDIOBOOK")), None)
               for b in books}
    highlights = []
    for table, text, note in (("annotations", "text", "note"), ("book_notes_v2", "selected_text", "note_content")):
        for a in rows[table]:
            if a["book_id"] not in file_of:
                continue
            if not a[text] or not (a["cfi"] or "").startswith("epubcfi(") or not file_of[a["book_id"]]:
                left["place_notes" if table == "book_notes_v2" else "unplaced_highlights", a["user_id"]] += 1
                continue
            if a.get("style") not in (None, "highlight"):
                left["highlight_styles", a["user_id"]] += 1
            highlights.append(Highlight(
                user=a["user_id"], book=a["book_id"], file=file_of[a["book_id"]], cfi=a["cfi"], text=a[text],
                color=highlight_color(a["color"], COLORS), note=a[note] or None,
                chapter=a["chapter_title"] or None, created=_time(a["created_at"])))
    return highlights


def _bookmarks(rows, books, left):
    """Those in EPUBs. CWA has no place for one on a page of a PDF or in an audiobook."""
    known = {b.id for b in books}
    bookmarks = []
    for m in rows["book_marks"]:
        if m["book_id"] in known and (m["cfi"] or "").startswith("epubcfi("):
            bookmarks.append(Bookmark(user=m["user_id"], book=m["book_id"], cfi=m["cfi"], title=m["title"] or None,
                                      note=m.get("notes") or None, created=_time(m["created_at"])))
        else:
            left["bookmarks", m["user_id"]] += 1
    return bookmarks


def _sessions(rows):
    """Grimmory doesn't say which app a sitting came from. Its web reader notes a CFI for an EPUB, so a
    page number there is from an e-reader's plugin. As KOReader's it gives way to the device's own history."""
    sessions = []
    for r in rows["reading_sessions"]:
        started, ended, seconds = _time(r["start_time"]), _time(r["end_time"]), number(r["duration_seconds"]) or 0
        if started and ended and ended > started and seconds > 0:
            plugin = r.get("book_type") == "EPUB" and (r.get("start_location") or "").isdigit()
            sessions.append(Session(
                user=r["user_id"], book=r["book_id"], key="grimmory:" + r["id"],
                source="koreader" if plugin else "web", started=started, ended=ended, seconds=int(min(seconds, (ended - started).total_seconds())),
                start_percent=number(r["start_progress"]), end_percent=number(r["end_progress"])))
    return sessions


def read(path):
    """The dump as a Source. Raises SourceError."""
    kind = _kind(path)
    if kind == "utf16":
        raise SourceError("The dump was saved by PowerShell, which changes letters outside English. "
                          "Make it again from another shell, or with the --result-file option.", "powershell")
    if kind == "other":
        raise SourceError("This isn't a MariaDB dump.", "not_a_dump")
    try:
        rows, columns, counted = _tables(path)
    except UnicodeDecodeError as ex:
        raise SourceError("The dump isn't in UTF-8. Make it again with --default-character-set=utf8mb4.",
                          "encoding") from ex
    _check(rows, columns)
    try:
        return _source(rows, counted)
    except (AttributeError, KeyError, TypeError, ValueError) as ex:
        raise SourceError("The dump holds a value that Grimmory doesn't write ({}).".format(ex), "damaged") from ex


def _reviews(rows, known):
    """The personal rating (1 to 10), and the notes on the book as the words. A person can have
    several notes on one book: they follow each other, oldest first."""
    found = {}
    for r in rows["user_book_progress"]:
        rating = int(r.get("personal_rating") or 0)
        if 1 <= rating <= 10:
            found[r["user_id"], r["book_id"]] = Review(
                user=r["user_id"], book=r["book_id"], rating=rating,
                changed=_time(r.get("read_status_modified_time")) or _time(r["last_read_time"]))
    for n in sorted(rows["book_notes"], key=lambda n: n["updated_at"] or ""):
        text = "\n".join(part.strip() for part in (n["title"], n["content"]) if part and part.strip())
        if not text:
            continue
        review = found.setdefault((n["user_id"], n["book_id"]), Review(user=n["user_id"], book=n["book_id"]))
        review.text = "\n\n".join(filter(None, (review.text, text)))
        review.changed = _time(n["updated_at"]) or review.changed
    return [review for review in found.values() if review.book in known]


def _source(rows, counted):
    left = Counter()
    for (table, user), count in counted.items():
        left[LEFT_OUT[table], user] += count
    books = _books(rows)
    known = {b.id for b in books}
    left["books_without_file", None] += sum(1 for b in rows["book"] if not _yes(b["deleted"])) - len(books)
    left["subtitles", None] += sum(1 for m in rows["book_metadata"] if m.get("subtitle") and m["book_id"] in known)
    left["narrators", None] += sum(1 for m in rows["book_metadata"] if m.get("narrator") and m["book_id"] in known)
    shelves = _shelves(rows, known)
    magic, stay = _magic_shelves(rows, shelves, known)
    users = _users(rows, left)
    highlights = _highlights(rows, books, left)
    statuses = []
    for r in rows["user_book_progress"]:
        status = STATUSES.get(r["read_status"])
        if status and r["book_id"] in known:
            modified, last = _time(r.get("read_status_modified_time")), _time(r["last_read_time"])
            changed = modified or last if status == "finished" else last or modified    # "last read" goes by it
            statuses.append(ReadStatus(user=r["user_id"], book=r["book_id"], status=status, changed=changed,
                                       finished=_time(r["date_finished"]) if status == "finished" else None))
    return Source(
        app=APP, libraries=[Library(id=r["id"], name=r["name"]) for r in rows["library"]],
        books=books, users=users, shelves=shelves, magic_shelves=magic, statuses=statuses,
        places=_places(rows, books), highlights=highlights, reviews=_reviews(rows, known),
        bookmarks=_bookmarks(rows, books, left), sessions=_sessions(rows),
        left_out=[LeftOut(what=what, user=user, count=count) for (what, user), count in left.items() if count] + stay)
