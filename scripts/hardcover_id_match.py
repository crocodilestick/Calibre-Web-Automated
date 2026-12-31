# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Recognise an EPUB that is in the library under another title by its Hardcover ID.

calibre compares title, authors and language, so the same book with a longer title is added again.
Only with "Keep the library copy": nothing is replaced or merged because of an ID, and with "Keep
both copies" both are kept. Translations share an ID, so the language has to be known and the same.
"""

import contextlib
import json
import os
import re
import sqlite3
from collections import defaultdict
from typing import List, Optional

import page_covers
from cwa_writer import writer

SETTING = "skip_same_hardcover_id"


def enabled(settings, automerge) -> bool:
    return automerge == "ignore" and bool(settings.get(SETTING))


def _languages(codes) -> frozenset:
    canonicalize = writer._native_writer_module().canonicalize_lang
    return frozenset(filter(None, map(canonicalize, codes))) - {"und"}


def read(path) -> Optional[dict]:
    """The "id", "languages", "series" and "series_index" of an EPUB or KEPUB, or None without a
    valid ID and a language. Give it the file as it arrived: the Kindle fixer and ebook-convert
    fill in a missing language."""
    if os.path.splitext(str(path))[1].lower() not in (".epub", ".kepub"):
        return None
    try:
        book = page_covers._epub_reader().parse_epub(path)
    except Exception as e:  # noqa: BLE001 - then only calibre's own comparison decides
        print(f"[hardcover-id] could not read {os.path.basename(str(path))}: {e}", flush=True)
        return None
    number, languages = book["identifiers"].get("hardcover-id", ""), _languages(book["languages"])
    if not re.fullmatch("[0-9]+", number) or not languages:
        return None
    return {"id": number, "languages": languages, "series": book["series"], "series_index": book["series_index"]}


def other_volume(a: dict, b: dict) -> bool:
    """Whether two books have different numbers in one series, so that one has a wrong ID."""
    return bool(a["series"] and b["series"] and a["series"].casefold() == b["series"].casefold()
                and a["series_index"] is not None and a["series_index"] != b["series_index"])


def known_books(books: List[Optional[dict]], book_format: str, metadata_db: str) -> List[Optional[int]]:
    """For each book from read() the library's book with its ID and language that has the format
    already, else None. The "uuid" that an ingest job gives its book tells that book apart: after a
    crash the library has it already, and the import still has to be finished."""
    wanted = [book["id"] for book in books if book]
    if not wanted:
        return [None] * len(books)
    try:
        with contextlib.closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=10)) as con:
            rows = con.execute(
                "SELECT i.val, b.id, b.uuid, b.series_index, (SELECT s.name FROM books_series_link l "
                "JOIN series s ON s.id = l.series WHERE l.book = b.id), (SELECT group_concat(g.lang_code) "
                "FROM books_languages_link l JOIN languages g ON g.id = l.lang_code WHERE l.book = b.id) "
                "FROM identifiers i JOIN books b ON b.id = i.book JOIN data d ON d.book = b.id "
                "WHERE i.type = 'hardcover-id' AND i.val IN (SELECT value FROM json_each(?)) AND d.format = ? "
                "ORDER BY b.id", (json.dumps(wanted), book_format.upper())).fetchall()
    except sqlite3.Error as e:
        print(f"[hardcover-id] could not check the library: {e}", flush=True)
        return [None] * len(books)
    found = defaultdict(list)
    for number, book_id, uuid, index, series, languages in rows:
        found[number].append({"book_id": book_id, "uuid": uuid, "languages": _languages((languages or "").split(",")),
                              "series": series, "series_index": index})

    def match(book):
        same = found[book["id"]] if book else []
        if any(other["uuid"] == book.get("uuid") for other in same):
            return None
        return next((other["book_id"] for other in same if other["languages"] == book["languages"]
                     and not other_volume(book, other)), None)
    return [match(book) for book in books]
