# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Highlights from KOReader, sent by its built-in exporter.

KOReader's Exporter can send highlights to a Nextcloud Notes server. CWA answers the
same three requests (protocols/notes.py), so pointing that exporter at CWA needs no
plugin and no Nextcloud. Each book arrives as one markdown note in a fixed layout
(plugins/exporter.koplugin/template/md.lua)::

    # Title
    ##### Author One, Author Two

    ## Chapter
    ### Page 12 @ 18 December 2026 03:04:05 PM
    the highlighted text
    ---
    the reader's note

The whole set is sent every time, so a note's highlights are replaced, never merged. They
are reader_annotation rows like all others, with source 'koreader_export'.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import delete, func, insert, or_, select

from .. import logger, ub
from .models import (EXPORT_SOURCE, KOBO_SOURCE, NO_BOOK, READ_ONLY_SOURCES, ReaderAnnotation,
                     ensure_reader_annotation_table)

log = logger.create()

MAX_CONTENT = 2 * 1024 * 1024  # a long book's highlights fit easily
MAX_TITLE = 1024

_PAGE = re.compile(r"^### Page (?P<page>.*?) @ (?P<when>.+)$")
# KOReader's "View in book" link, in whatever language the device uses.
_BACKLINK = re.compile(r"^\[[^\]]*\]\(<file://.*>\)\s*$")
# The highlight styles KOReader's markdown settings can wrap text in.
_WRAPS = (("**_", "_**"), ("**", "**"), ("==", "=="), ("++", "++"), ("<u>", "</u>"), ("~~", "~~"), ("*", "*"))


def _unwrap(text: str) -> str:
    for start, end in _WRAPS:
        if len(text) > len(start) + len(end) and text.startswith(start) and text.endswith(end):
            return text[len(start):-len(end)]
    return text


def _when(value: str) -> Optional[str]:
    try:
        return datetime.strptime(value.strip(), "%d %B %Y %I:%M:%S %p").isoformat()
    except ValueError:
        return None


def parse(content: str) -> dict:
    """{title, authors, highlights: [{chapter, page, time, text, note}]} from one note."""
    title = authors = chapter = None
    items, current = [], None
    for line in (content or "").replace("\r\n", "\n").split("\n"):
        match = _PAGE.match(line)
        if match:
            current = {"chapter": chapter, "page": match["page"].strip() or None,
                       "time": _when(match["when"]), "lines": []}
            items.append(current)
        elif line.startswith("##### ") and authors is None and not items:
            authors = line[6:].strip()
        elif line.startswith("## "):
            chapter, current = line[3:].strip() or None, None
        elif line.startswith("# ") and title is None and not items:
            title = line[2:].strip()
        elif current is not None and not _BACKLINK.match(line):
            current["lines"].append(line)

    highlights = []
    for item in items:
        body = "\n".join(item.pop("lines")).strip("\n")
        text, sep, note = body.partition("\n---\n")
        if not sep and body.endswith("\n---"):
            text, note = body[:-4], ""
        text = _unwrap(text.strip())
        if text:
            highlights.append({**item, "text": text, "note": note.strip() or None})
    return {"title": title, "authors": authors, "highlights": highlights}


def _match(parsed: dict, note_title: str) -> Optional[int]:
    from .document_links import find_book
    title, authors = parsed.get("title"), parsed.get("authors")
    if not title and " - " in note_title:  # "Author - Title", the note's own title
        authors, title = note_title.split(" - ", 1)
    if not title:
        return None
    try:
        found = find_book({"title": title, "authors": "\n".join((authors or "").split(", "))})
    except Exception as e:
        log.warning("Could not match KOReader highlights for %r: %s", title, e)
        return None
    return found[0] if found else None


@dataclass
class ExportedNote:
    """One book as KOReader's exporter sent it; its highlights are reader_annotation rows."""
    id: int
    title: str
    category: str
    book_id: Optional[int]
    book_title: str  # as KOReader sent them, for a note that matches no library book
    authors: str
    highlights: int
    modified: datetime


def note_key(title: str, category: str) -> str:
    """The id of a note, made from what KOReader finds it by. The highlights of a note are
    all it leaves in the database, so there is no row of its own to number it. KOReader puts
    the id in the URL with 14 digits at most and turns a longer one into 2.4e+14."""
    return str(int(hashlib.sha256(f"{category}\0{title}".encode("utf-8")).hexdigest()[:10], 16))


def _made(time: Optional[str], otherwise: datetime) -> datetime:
    """The exporter's time, which is the device's own without a zone, as UTC."""
    try:
        return datetime.fromisoformat(time).astimezone(timezone.utc) if time else otherwise
    except (ValueError, OverflowError, OSError):
        return otherwise


def write_note(db, user_id: int, title: str, category: str, parsed: dict, book_id: Optional[int],
               modified: datetime) -> None:
    """Put a note's highlights in place of the ones it had. ``db`` is a session or a
    connection. Does not commit."""
    table, key = ReaderAnnotation.__table__, note_key(title, category)
    db.execute(delete(table).where(table.c.user_id == user_id, table.c.source == EXPORT_SOURCE,
                                   table.c.source_id == key))
    book_title, authors = parsed.get("title"), parsed.get("authors")
    if not book_title and " - " in title:  # "Author - Title", the note's own title
        authors, book_title = title.split(" - ", 1)
    head = {"title": title, "category": category, "book_title": book_title or title, "authors": authors or ""}
    rows = [{"user_id": user_id, "book_id": book_id or NO_BOOK, "kind": "highlight", "cfi": "",
             "text": item["text"], "note": item.get("note") or "", "chapter": item.get("chapter") or "",
             "device": "KOReader", "source": EXPORT_SOURCE, "source_id": key,
             "device_data": json.dumps({**head, "page": item.get("page"), "time": item.get("time")},
                                       ensure_ascii=False),
             "created": _made(item.get("time"), modified), "updated": modified}
            for item in parsed["highlights"]]
    if rows:
        db.execute(insert(table), rows)


def save_note(user_id: int, title: str, content: str, category: str = "",
              note_id: Optional[int] = None) -> Optional[ExportedNote]:
    """Create or replace a note's highlights. Commits. None when note_id isn't the user's."""
    ensure_reader_annotation_table(ub.session.get_bind())
    table = ReaderAnnotation.__table__
    old = None
    if note_id is not None:
        old = (table.c.user_id == user_id, table.c.source == EXPORT_SOURCE, table.c.source_id == str(note_id))
        if ub.session.execute(select(table.c.id).where(*old).limit(1)).first() is None:
            return None
    parsed = parse(content)
    book_id, now = _match(parsed, title), datetime.now(timezone.utc)
    try:
        if old is not None:
            ub.session.execute(delete(table).where(*old))  # its title may have changed
        write_note(ub.session, user_id, title, category, parsed, book_id, now)
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise
    return ExportedNote(id=int(note_key(title, category)), title=title, category=category, book_id=book_id,
                        book_title=parsed.get("title") or title, authors=parsed.get("authors") or "",
                        highlights=len(parsed["highlights"]), modified=now)


def list_notes(user_id: int, category: Optional[str] = None) -> List[ExportedNote]:
    """The notes KOReader's exporter sent, latest first."""
    ensure_reader_annotation_table(ub.session.get_bind())
    first = (select(func.min(ReaderAnnotation.id).label("id"), func.count().label("highlights"))
             .where(ReaderAnnotation.user_id == user_id, ReaderAnnotation.source == EXPORT_SOURCE)
             .group_by(ReaderAnnotation.source_id).subquery())
    rows = ub.session.query(ReaderAnnotation.source_id, ReaderAnnotation.book_id, ReaderAnnotation.updated,
                            ReaderAnnotation.device_data, first.c.highlights) \
        .join(first, first.c.id == ReaderAnnotation.id) \
        .order_by(ReaderAnnotation.updated.desc(), ReaderAnnotation.id.desc())
    notes = []
    for key, book_id, updated, data, count in rows:
        head = json.loads(data)
        if category is None or head["category"] == category:
            notes.append(ExportedNote(id=int(key), title=head["title"], category=head["category"],
                                      book_id=book_id or None, book_title=head["book_title"],
                                      authors=head["authors"], highlights=count,
                                      modified=updated.replace(tzinfo=timezone.utc)))
    return notes


def exported_item(a) -> dict:
    """One highlight from KOReader's exporter for the web app and the export file."""
    data = json.loads(a.device_data)
    return {"chapter": a.chapter or None, "page": data.get("page"), "time": data.get("time"),
            "text": a.text, "note": a.note or None, "cfi": None, "source": "KOReader"}


def note_items(user_id: int, note_id: int) -> List[dict]:
    """The highlights of one exported note, in the order KOReader sent them."""
    return [exported_item(a) for a in ub.session.query(ReaderAnnotation)
            .filter(ReaderAnnotation.user_id == user_id, ReaderAnnotation.source == EXPORT_SOURCE,
                    ReaderAnnotation.source_id == str(note_id)).order_by(ReaderAnnotation.id)]


def _words(book_id, chapter, text) -> tuple:
    return book_id, " ".join((chapter or "").split()), " ".join((text or "").split())


def without_synced_copies(user_id: int, rows, book_id: Optional[int] = None) -> list:
    """``rows`` without the exported highlights that KOReader also syncs, with their place,
    through the cwasync plugin. One deleted there stays away: the exporter knows no deletes."""
    if not any(a.source == EXPORT_SOURCE for a in rows):
        return list(rows)
    synced = ub.session.query(ReaderAnnotation.book_id, ReaderAnnotation.chapter, ReaderAnnotation.text).filter(
        ReaderAnnotation.user_id == user_id, ReaderAnnotation.kind == "highlight",
        ReaderAnnotation.source.notin_(READ_ONLY_SOURCES),
        or_(ReaderAnnotation.deleted.is_(None), ReaderAnnotation.pos0.isnot(None)))
    if book_id is not None:
        synced = synced.filter(ReaderAnnotation.book_id == book_id)
    have = {_words(*row) for row in synced}
    return [a for a in rows if a.source != EXPORT_SOURCE or _words(a.book_id, a.chapter, a.text) not in have]


def cfi_format(formats) -> Optional[str]:
    """The file of a book that CFIs refer to, in the sync APIs and the store: its EPUB,
    or its KEPUB when that is all there is. ``formats`` are upper case."""
    return next((f for f in ("EPUB", "KEPUB") if f in formats), None)


# A place in a PDF: "page:12:340-385", characters 340 to 385 of page 12's text as PDF.js
# reads it, or "page:12:340-13:20" when the words run over onto another page.
_PDF_PLACE = re.compile(r"page:([1-9]\d{0,6}):(\d{1,8})-(?:([1-9]\d{0,6}):)?(\d{1,8})", re.ASCII)


def pdf_place(value) -> Optional[tuple]:
    """(first page, start, last page, end) of a place in a PDF, or None when it isn't one."""
    match = _PDF_PLACE.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return None
    first, start, last, end = (int(n) if n else None for n in match.groups())
    last = last or first
    return (first, start, last, end) if (first, start) < (last, end) else None


def _local(value: Optional[datetime]) -> Optional[str]:
    """A stored UTC time as this server's own, without a zone, like the times KOReader sends."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def annotation_item(a, fmt: Optional[str] = None, main: Optional[str] = None) -> dict:
    """One synced highlight for the web app. ``cfi`` is its place in the book's ``main``
    file (see :func:`cfi_format`) or, with ``fmt``, in that file; None when only the text
    can find it there."""
    from .kobo_highlights import color_name
    kobo = a.source == KOBO_SOURCE
    cfi = a.cfi or None
    if fmt and fmt != main:
        cfi = a.format_cfi if a.format == fmt else None
    in_pdf = pdf_place(a.format_cfi) if a.format == "PDF" else None
    return {"id": a.id, "chapter": a.chapter or None, "page": str(in_pdf[0]) if in_pdf else None,
            "time": _local(a.created),
            "text": a.text or "", "note": a.note or None, "cfi": cfi,
            "color": (color_name(a.color) if kobo else a.color) or None, "style": a.style or None,
            # A Kobo keeps its own highlights and would send them again.
            "editable": not kobo, "source": a.device or "Reading app"}


def in_reading_order(rows) -> list:
    """One book's highlights in the order they come in it. The CFI decides, as ``position``
    may only say which page it is on. Highlights without one, or whose CFI is for another
    file of the book, go in by ``position``; those with neither come last, in the order given."""
    from .positions import cfi_order

    def by_position(a):
        return (a.position is None, a.position or 0)

    files = {}
    for a in rows:
        key = cfi_order(a.cfi or a.format_cfi) or pdf_place(a.format_cfi)
        files.setdefault(None if key is None else "" if a.cfi else a.format, []).append((key, a))
    loose = sorted((a for _key, a in files.pop(None, [])), key=by_position)
    runs = [[a for _key, a in sorted(files[name], key=lambda pair: pair[0])] for name in sorted(files)]
    out = runs.pop(0) if runs else []
    for a in (a for run in [*runs, loose] for a in run):
        at = len(out)
        if a.position is not None:
            at = next((i for i, b in enumerate(out) if b.position is not None and b.position > a.position), at)
        out.insert(at, a)
    return out


def book_highlights(user_id: int, book_id: int, fmt: Optional[str] = None, main: Optional[str] = None) -> List[dict]:
    """The user's highlights in one book: KOReader's in reading order as it sent them,
    then the web reader's and those synced by apps through the sync API (with their CFI).
    ``fmt`` and ``main``: see :func:`annotation_item`."""
    ensure_reader_annotation_table(ub.session.get_bind())
    rows = (ub.session.query(ReaderAnnotation)
            .filter(ReaderAnnotation.user_id == user_id, ReaderAnnotation.book_id == book_id,
                    ReaderAnnotation.kind == "highlight", ReaderAnnotation.deleted.is_(None))
            .order_by(ReaderAnnotation.created, ReaderAnnotation.id).all())
    rows = without_synced_copies(user_id, rows, book_id)
    exported = sorted((a for a in rows if a.source == EXPORT_SOURCE), key=lambda a: a.id)
    exported.sort(key=lambda a: (a.updated, a.source_id), reverse=True)  # keeps each note's order
    out = [exported_item(a) for a in exported]
    rows = [a for a in rows if a.source != EXPORT_SOURCE]
    # A Kobo highlight that maps onto the library EPUB gets its exact range CFI.
    from .kobo_highlights import place_in_book
    place_in_book(rows, book_id)
    out.extend(annotation_item(a, fmt, main) for a in in_reading_order(rows))
    return out
