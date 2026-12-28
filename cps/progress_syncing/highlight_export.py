# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A reader's highlights as a Markdown or CSV file, for one book or all of them.

Every source goes in: KOReader's exporter, the web reader, a Kobo and apps on the sync
API. KOReader notes that matched no library book are kept in the all-books export under
the title KOReader sent, so nothing is lost.
"""

import csv
import io
from datetime import datetime
from typing import Callable, Dict, List, Optional, Tuple

from .. import ub
from .highlights import book_highlights, list_notes, note_items
from .models import NO_BOOK, ReaderAnnotation, ensure_reader_annotation_table

CSV_COLUMNS = ("Title", "Authors", "Book ID", "Source", "Chapter", "Page", "Date", "Highlight", "Note")
# Spreadsheet apps run a cell that starts with one of these as a formula.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")

# book_id -> (title, authors) for the books this user may see
Visible = Dict[int, Tuple[str, str]]


def _book_ids(user_id: int) -> set:
    ensure_reader_annotation_table(ub.session.get_bind())
    return {row[0] for row in ub.session.query(ReaderAnnotation.book_id).distinct()
            .filter(ReaderAnnotation.user_id == user_id, ReaderAnnotation.kind == "highlight",
                    ReaderAnnotation.book_id != NO_BOOK, ReaderAnnotation.deleted.is_(None))}


def _unmatched(user_id: int, hidden: set) -> List[dict]:
    """KOReader notes with no visible library book, titled as KOReader sent them."""
    return [{"book_id": None, "title": note.book_title, "authors": note.authors,
             "items": note_items(user_id, note.id)}
            for note in sorted(list_notes(user_id), key=lambda n: n.title)
            if note.book_id is None or note.book_id in hidden]


def collect(user_id: int, visible_of: Callable[[set], Visible], book_id: Optional[int] = None) -> List[dict]:
    """[{book_id, title, authors, items}] sorted by title. ``visible_of`` turns candidate
    book ids into the ones this user may see, with their title and authors."""
    if book_id is not None:
        shown = visible_of({book_id})
        if book_id not in shown:
            return []
        items = book_highlights(user_id, book_id)
        title, authors = shown[book_id]
        return [{"book_id": book_id, "title": title, "authors": authors, "items": items}] if items else []

    ids = _book_ids(user_id)
    shown = visible_of(ids) if ids else {}
    books = []
    for bid, (title, authors) in shown.items():
        items = book_highlights(user_id, bid)
        if items:
            books.append({"book_id": bid, "title": title, "authors": authors, "items": items})
    books += _unmatched(user_id, ids - set(shown))
    books.sort(key=lambda b: ((b["title"] or "").casefold(), b["book_id"] or 0))
    return books


def count(books: List[dict]) -> int:
    return sum(len(b["items"]) for b in books)


def _date(value: Optional[str]) -> str:
    """'2026-12-18 15:04' from the stored ISO time; device time, no zone."""
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return value


def _one_line(text: Optional[str]) -> str:
    return " ".join((text or "").split())


def _quote(text: str) -> str:
    return "\n".join(("> " + line).rstrip() for line in text.strip("\n").split("\n"))


def _highlight_md(item: dict) -> List[str]:
    lines = [_quote(item.get("text") or ""), ""]
    if item.get("note"):
        note = item["note"].strip().split("\n")
        lines += ["**Note:** " + note[0]] + note[1:] + [""]
    where = [item.get("source") or "KOReader"]
    if item.get("page"):
        where.append("page " + str(item["page"]))
    if item.get("time"):
        where.append(_date(item["time"]))
    lines += ["*" + " · ".join(where) + "*", ""]
    return lines


def _book_md(book: dict, level: int) -> List[str]:
    """One book's highlights, grouped under its chapters in reading order."""
    out, chapter = [], object()
    head = "#" * level
    for item in book["items"]:
        this = _one_line(item.get("chapter")) or None
        if this != chapter:
            chapter = this
            if this:
                out += [head + "# " + this, ""]
        out += _highlight_md(item)
    return out


def to_markdown(books: List[dict], exported: Optional[datetime] = None) -> str:
    exported = exported or datetime.now()
    stamp = exported.strftime("%Y-%m-%d")
    total = count(books)
    noun = "highlight" if total == 1 else "highlights"
    if len(books) == 1:
        book = books[0]
        lines = ["# " + _one_line(book["title"])]
        if book["authors"]:
            lines.append("*" + _one_line(book["authors"]) + "*")
        lines += ["", "{} {} · exported from Calibre-Web Automated on {}".format(total, noun, stamp), ""]
        lines += _book_md(book, 1)
    else:
        lines = ["# Highlights", "",
                 "{} {} in {} {} · exported from Calibre-Web Automated on {}".format(
                     total, noun, len(books), "book" if len(books) == 1 else "books", stamp), ""]
        for book in books:
            lines += ["## " + _one_line(book["title"])]
            if book["authors"]:
                lines.append("*" + _one_line(book["authors"]) + "*")
            lines.append("")
            lines += _book_md(book, 2)
    return "\n".join(lines).rstrip("\n") + "\n"


def _cell(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


def to_csv(books: List[dict]) -> str:
    """One row per highlight. Starts with a byte-order mark so Excel reads it as UTF-8."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for book in books:
        for item in book["items"]:
            writer.writerow([_cell(book["title"]), _cell(book["authors"]),
                             book["book_id"] if book["book_id"] is not None else "",
                             _cell(item.get("source") or "KOReader"), _cell(item.get("chapter")),
                             _cell(item.get("page")), _date(item.get("time")),
                             _cell(item.get("text")), _cell(item.get("note"))])
    return "\ufeff" + buf.getvalue()
