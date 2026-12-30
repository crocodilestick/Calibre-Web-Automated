# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Highlights made on a Kobo, kept as the device syncs them.

A Kobo pointed at CWA sends its annotation changes to
``PATCH /api/v3/content/<book uuid>/annotations`` (readingservices.py) before CWA
passes the request on to Kobo. Each one is stored here as a ReaderAnnotation with
source 'kobo' and the Kobo's own id, so the book page and the web reader show it next
to KOReader and Readest highlights. A Kobo location is a chapter file plus a fraction,
not a CFI, so these rows stay out of the two-way sync APIs.

The Kobo replaces a book's highlights with the answer when it asks for them. for_device()
gives each one back as the Kobo sent it, so its highlights stay on it, and one deleted here
leaves the Kobo too. With an ETag on that answer (etag()), the Kobo first asks which books
changed and leaves the others alone. Without one it asks for every book each time it closes
one or syncs, and highlights it couldn't upload yet are gone (issue 1838).

It also gives the Kobo the highlights made in the web reader and in apps that sync them
with their place (the KOReader plugin, Readest), put onto the same words of the KEPUB.
Such a row gets an id for the Kobo (source_id) and keeps the place it was given
(device_data). What the Kobo then changes or deletes under that id changes the row itself.

It asks the same for a book CWA doesn't have, and takes an error for an empty list, so those
highlights are kept too (keep_unknown) and handed back until the book is here.
"""

import hashlib
import json
import os
import uuid
import zipfile

from datetime import datetime, timezone
from typing import Callable, Iterable, Optional

from sqlalchemy.exc import SQLAlchemyError

from .. import logger, ub
from .models import (EXPORT_SOURCE, KOBO_SOURCE, READ_ONLY_SOURCES, KoboUnknownAnnotation,
                     ReaderAnnotation, ensure_reader_annotation_table)

log = logger.create()

MAX_TEXT = 64 * 1024
MAX_SHORT = 1024


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clip(value, limit) -> str:
    return value[:limit] if isinstance(value, str) else ""


def _device_data(annotation: dict) -> Optional[str]:
    data = json.dumps(annotation, ensure_ascii=False, separators=(",", ":"))
    return data if len(data) <= 2 * MAX_TEXT + 16 * MAX_SHORT else None


# The four colours a Kobo Libra Colour sends (hex, FW 4.46), as names KOReader and the web
# reader both have. They have no pink; red is the nearest.
KOBO_COLORS = {"#F6F3B3": "yellow", "#E8AFCF": "red", "#B2E1E8": "blue", "#C6E09E": "green"}
_SWATCHES = {name: code for code, name in KOBO_COLORS.items()}
# The nearest of the four for the other colours the web reader and KOReader have.
_NEAREST = {"violet": "red", "purple": "red", "cyan": "blue", "olive": "green"}


def _swatch(color: Optional[str]) -> str:
    """The Kobo's own hex for a highlight colour made elsewhere; yellow when it has none like it."""
    return _SWATCHES.get(_NEAREST.get(color, color), _SWATCHES["yellow"])


def color_name(color: Optional[str]) -> str:
    """A Kobo highlight colour as a name; an unknown hex shows as yellow rather than grey."""
    if not color:
        return ""
    if color.startswith("#"):
        return KOBO_COLORS.get(color.upper(), "yellow")
    return color


def place(rows, epub_path, kepub_path) -> bool:
    """Give Kobo highlights their place in the library EPUB, once: KOReader's pos0/pos1
    and the web reader's range CFI. A highlight that does not map exactly (another
    edition, a missing chapter) gets an empty pos0, so it is not tried again.
    Returns whether any row changed; the caller commits."""
    from .positions import kobo_range_to_positions
    if not epub_path or not kepub_path:
        return False
    rows = [r for r in rows if r.source == KOBO_SOURCE and r.pos0 is None and r.deleted is None]
    if not rows or not (_readable(epub_path) and _readable(kepub_path)):
        return False
    changed = False
    for row in rows:
        try:
            span = (json.loads(row.device_data or "{}").get("location") or {}).get("span") or {}
        except (ValueError, AttributeError):
            span = {}
        found = None
        if isinstance(span, dict):
            found = kobo_range_to_positions(epub_path, kepub_path, span.get("chapterFilename"),
                                            span.get("startPath"), span.get("startChar"),
                                            span.get("endPath"), span.get("endChar"), row.text)
        if found:
            row.pos0, row.pos1, row.cfi = found["pos0"], found["pos1"], found["cfi"] or ""
            # New to apps that ask "what changed since": KOReader devices that synced before.
            row.updated = _now()
        else:
            row.pos0 = ""
        changed = True
    return changed


def place_in_book(rows, book_id: int) -> None:
    """:func:`place` for one book's rows, committed; a failure only logs (it is a cache)."""
    if not any(r.source == KOBO_SOURCE and r.pos0 is None and r.deleted is None for r in rows):
        return
    from .web_reader import library_epub_path, library_kepub_path
    try:
        if place(rows, library_epub_path(book_id), library_kepub_path(book_id)):
            ub.session.commit()
    except Exception as e:
        ub.session.rollback()
        log.warning("Could not place Kobo highlights in book %s: %s", book_id, e)


def for_device(user_id: int, book_id: int) -> list:
    """The highlights a Kobo should have for this book: its own as it sent them, then those
    made elsewhere."""
    ensure_reader_annotation_table(ub.session.get_bind())
    rows = ub.session.query(ReaderAnnotation).filter(
        ReaderAnnotation.user_id == user_id, ReaderAnnotation.book_id == book_id,
        ReaderAnnotation.deleted.is_(None)).order_by(ReaderAnnotation.id).all()
    annotations = [a for a in (_json(r.device_data) for r in rows if r.source == KOBO_SOURCE) if a]
    return annotations + _from_elsewhere([r for r in rows if r.source not in READ_ONLY_SOURCES
                                          and r.kind == "highlight"], book_id)


def etag(annotations: list) -> str:
    """The mark of a book's highlights that the Kobo sends back when it asks what changed."""
    kept = json.dumps(sorted(annotations, key=lambda a: str(a.get("id"))), sort_keys=True)
    return f'W/"{hashlib.sha256(kept.encode()).hexdigest()[:32]}"'


def books_with_any(user_id: int) -> tuple:
    """Ids of the books with a highlight the Kobo might be given, and the content ids of books
    CWA doesn't have that hold one."""
    ensure_reader_annotation_table(ub.session.get_bind())
    books = ub.session.query(ReaderAnnotation.book_id).filter(
        ReaderAnnotation.user_id == user_id, ReaderAnnotation.deleted.is_(None)).distinct()
    unknown = ub.session.query(KoboUnknownAnnotation.content_id).filter(
        KoboUnknownAnnotation.user_id == user_id).distinct()
    return {book_id for (book_id,) in books}, {content_id for (content_id,) in unknown}


def _json(data: Optional[str]) -> dict:
    try:
        value = json.loads(data or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _from_elsewhere(rows, book_id: int) -> list:
    """``rows`` as Kobo annotations, without those that have no exact place in the KEPUB.
    A place is worked out once for each KEPUB file and kept."""
    if not rows:
        return []
    from .web_reader import library_epub_path, library_kepub_path
    kepub = library_kepub_path(book_id)
    try:
        stat = os.stat(kepub) if kepub else None
    except OSError:
        stat = None
    # Without the file, the places given before still stand: leaving one out would delete it.
    version = f"{stat.st_size}-{stat.st_mtime_ns}" if stat else None
    epub = library_epub_path(book_id) if version else None
    readable = None
    annotations, changed = [], False
    for row in rows:
        kept = _json(row.device_data)
        # With the place, as highlighting anew can give a row another one.
        key = [version, row.cfi or row.format_cfi or row.pos0]
        new = bool(version) and kept.get("for") != key
        if new and readable is None:
            readable = _readable(kepub) and (_readable(epub) if epub else not _has_epub(book_id))
        if new and readable:
            kept = {"for": key, "span": _span(row, epub, kepub)}
            row.device_data = json.dumps(kept, separators=(",", ":"))
            changed = True
        if not kept.get("span"):
            continue
        if not row.source_id:
            # Made from the row, so two requests at once give it the same one.
            row.source_id = str(uuid.uuid5(uuid.NAMESPACE_OID, f"cwa:{row.user_id}:{row.id}:{row.created}"))
            changed = True
        annotations.append(_annotation(row, kept["span"]))
    if changed:
        try:
            ub.session.commit()
        except SQLAlchemyError:
            # Its ids have to last: the Kobo would send changes under ids nobody knows.
            ub.session.rollback()
            raise
    return annotations


def _readable(path) -> bool:
    """Whether the book file opens now. "No place" from a file that didn't, such as one on a
    network folder that is away, must not be remembered."""
    try:
        with zipfile.ZipFile(path) as archive:
            return bool(archive.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def _has_epub(book_id: int) -> bool:
    from .. import calibre_db
    return calibre_db.get_book_format(book_id, "EPUB") is not None


def _span(row, epub, kepub) -> Optional[dict]:
    from .positions import range_to_kobo
    if row.format == "KEPUB":
        return range_to_kobo(kepub, kepub, row.format_cfi)
    if row.format:
        return None  # made in another file of the book, such as its AZW3 or PDF
    # CFIs refer to the EPUB, or to the KEPUB when the book has no EPUB (highlights.cfi_format).
    return range_to_kobo(epub or kepub, kepub, row.cfi, row.pos0, row.pos1)


def _annotation(row, span: dict) -> dict:
    changed = (row.updated or row.created).replace(microsecond=0, tzinfo=None)
    annotation = {"id": row.source_id, "type": "note" if row.note else "highlight",
                  "highlightedText": row.text or "", "highlightColor": _swatch(row.color),
                  "clientLastModifiedUtc": changed.isoformat() + "Z",
                  "location": {"span": {**span, "chapterTitle": row.chapter or ""}}}
    if row.note:
        annotation["noteText"] = row.note
    return annotation


def _changed_on_kobo(row, annotation: dict, now) -> bool:
    """Put the Kobo's change to a highlight made elsewhere into its row. Only what differs
    from what the Kobo was given, so a colour it doesn't have survives a new note."""
    if row.deleted is not None:
        return False  # deleted in CWA since; the Kobo drops it at its next question
    note = _clip(annotation.get("noteText"), MAX_TEXT)
    color = _clip(annotation.get("highlightColor"), MAX_SHORT)
    changed = False
    if note != (row.note or ""):
        row.note, changed = note, True
    if color and color_name(color) != color_name(_swatch(row.color)):
        row.color, changed = color_name(color), True
    if changed:
        row.updated = now
    return changed


def store(user_id: int, book_id: int, updated: Iterable[dict], deleted_ids: Iterable[str],
          position_of: Optional[Callable[[str, float], Optional[float]]] = None) -> int:
    """Save one PATCH's highlights and deletions. Returns how many rows changed.
    Raises when they can't be saved, so the Kobo isn't told that they were."""
    ensure_reader_annotation_table(ub.session.get_bind())
    updated = [a for a in (updated or []) if isinstance(a, dict) and isinstance(a.get("id"), str)]
    deleted_ids = [i for i in (deleted_ids or []) if isinstance(i, str)]
    ids = [a["id"] for a in updated] + deleted_ids
    if not ids:
        return 0
    existing = {row.source_id: row for row in ub.session.query(ReaderAnnotation).filter(
        ReaderAnnotation.user_id == user_id, ReaderAnnotation.source != EXPORT_SOURCE,
        ReaderAnnotation.source_id.in_(ids))}
    now = _now()
    changed = 0
    for annotation in updated:
        row = existing.get(annotation["id"])
        if row is not None and row.source != KOBO_SOURCE:
            row.book_id = book_id  # another one when the book was deleted and added again
            changed += _changed_on_kobo(row, annotation, now)
            continue
        text = _clip(annotation.get("highlightedText"), MAX_TEXT)
        note = _clip(annotation.get("noteText"), MAX_TEXT)
        span = (annotation.get("location") or {}).get("span") or {}
        position = None
        if position_of and isinstance(span.get("chapterFilename"), str):
            try:
                position = position_of(span["chapterFilename"], float(span.get("chapterProgress") or 0))
            except (TypeError, ValueError):
                position = None
        if row is None:
            row = ReaderAnnotation(user_id=user_id, book_id=book_id, kind="highlight", cfi="",
                                   source=KOBO_SOURCE, source_id=annotation["id"], device="Kobo",
                                   created=now)
            ub.session.add(row)
            existing[annotation["id"]] = row
        # Without words (a page bookmark, handwriting) there is nothing to show, but the Kobo
        # deletes it when for_device() leaves it out.
        row.kind = "highlight" if text or note else "bookmark"
        row.book_id = book_id
        row.text, row.note = text, note
        row.color = _clip(annotation.get("highlightColor"), MAX_SHORT)
        row.chapter = _clip(span.get("chapterTitle"), MAX_SHORT)
        if position is not None:
            row.position = position
        row.device_data = _device_data(annotation)
        row.updated, row.deleted = now, None
        changed += 1
    for annotation_id in deleted_ids:
        row = existing.get(annotation_id)
        if row is not None and row.deleted is None:
            row.deleted = row.updated = now
            changed += 1
    try:
        ub.session.commit()
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Could not save Kobo highlights for book %s: %s", book_id, e)
        raise
    return changed


def keep_unknown(user_id: int, content_id: str, updated: Iterable[dict], deleted_ids: Iterable[str]) -> None:
    """Save one PATCH for a book CWA doesn't have. Raises when it can't be saved."""
    ensure_reader_annotation_table(ub.session.get_bind())
    try:
        _keep_unknown(user_id, content_id, updated)
        for annotation_id in {i for i in (deleted_ids or []) if isinstance(i, str)}:
            row = ub.session.get(KoboUnknownAnnotation, (user_id, content_id, annotation_id))
            if row is not None:
                ub.session.delete(row)
        ub.session.commit()
    except SQLAlchemyError:
        ub.session.rollback()
        raise


def _keep_unknown(user_id, content_id, annotations) -> None:
    for annotation in annotations or []:
        if not isinstance(annotation, dict) or not isinstance(annotation.get("id"), str):
            continue
        data = _device_data(annotation)
        if data is None:
            log.warning("Kobo highlight %s is too large to keep", annotation["id"])
            continue
        ub.session.merge(KoboUnknownAnnotation(user_id=user_id, content_id=content_id,
                                               annotation_id=annotation["id"], device_data=data))


def _unknown_rows(user_id: int, content_id: str):
    ensure_reader_annotation_table(ub.session.get_bind())
    return ub.session.query(KoboUnknownAnnotation).filter(KoboUnknownAnnotation.user_id == user_id,
                                                          KoboUnknownAnnotation.content_id == content_id)


def unknown_for_device(user_id: int, content_id: str) -> list:
    """The highlights a Kobo should have for a book CWA doesn't have."""
    rows = _unknown_rows(user_id, content_id).order_by(KoboUnknownAnnotation.annotation_id)
    return [a for a in (_json(r.device_data) for r in rows) if a]


def adopt(user_id: int, book) -> None:
    """Give a book the highlights that were kept before CWA had it."""
    content_id = str(book.uuid)
    annotations = unknown_for_device(user_id, content_id)
    if not annotations:
        return
    from ..readingservices import EpubProgressCalculator
    store(user_id, book.id, annotations, [], EpubProgressCalculator(book).calculate)
    _unknown_rows(user_id, content_id).delete(synchronize_session=False)
    ub.session.commit()


def book_deleted(book) -> None:
    """Keep what Kobos have in a book about to be deleted here: it can stay on them."""
    try:
        ensure_reader_annotation_table(ub.session.get_bind())
        rows = ub.session.query(ReaderAnnotation).filter(
            ReaderAnnotation.book_id == book.id, ReaderAnnotation.deleted.is_(None),
            ReaderAnnotation.source != EXPORT_SOURCE, ReaderAnnotation.source_id.isnot(None))
        for row in rows.all():
            kept = _json(row.device_data)
            if row.source != KOBO_SOURCE:
                kept = _annotation(row, kept["span"]) if kept.get("span") else {}
            _keep_unknown(row.user_id, str(book.uuid), [kept])
        ub.session.commit()
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Could not keep the Kobo highlights of deleted book %s: %s", book.id, e)
