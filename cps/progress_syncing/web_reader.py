# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
"""Share the web reader's position with KOReader and Kobo, and take theirs.

Saving (``save_position``):
  * the exact CFI goes to the user's ``Bookmark`` row, stamped with the time;
  * the percentage goes through KOSync's ``update_book_read_status``, which sets
    read status and the Kobo bookmark's ``ProgressPercent``;
  * for an EPUB, the CFI converted to a KOReader XPointer goes to the book's
    KOSync row, so KOReader resumes at the same word. A position that cannot be
    converted exactly is not written there: KOReader keeps its own.

Conflicts: furthest wins. The browser never moves another device's position
back: a KOReader row or Kobo percentage that is ahead and was last written by
that device is left alone. The browser's own earlier position may be rewound.

Opening (``start_position``): the newest of the three wins, and the others come
along so the reader can offer them. A KOReader position becomes an exact CFI
when it converts, else a percentage; a Kobo position becomes an exact CFI from
its KEPUB span when the stored KEPUB matches the EPUB, else the paragraph its
chapter percentage falls in, else a percentage.
"""

import os
from datetime import datetime, timezone, timedelta
from typing import Optional

from sqlalchemy.orm.attributes import set_committed_value

from .. import config, logger, ub
from .models import KOSyncProgress
from .positions import cfi_to_kobo, cfi_to_xpointer, kobo_to_position, xpointer_to_cfi
from .settings import is_koreader_sync_enabled

log = logger.create()

WEB_DEVICE = "CWA Web Reader"
WEB_DEVICE_ID = "cwa-web-reader"
# Saving here also touches the Kobo bookmark; only a Kobo write later than this
# counts as the Kobo's own position.
_SAME_WRITE = timedelta(seconds=5)


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def library_epub_path(book_id: int) -> Optional[str]:
    from .. import calibre_db
    book = calibre_db.get_book(book_id)
    if not book:
        return None
    data = next((d for d in book.data if d.format.upper() == "EPUB"), None)
    if data is None:
        return None
    path = os.path.join(config.get_book_path(), book.path, data.name + ".epub")
    return path if os.path.isfile(path) else None


def library_kepub_path(book_id: int) -> Optional[str]:
    """The stored KEPUB a Kobo was sent (Kobo sync always sends and keeps one)."""
    from .. import calibre_db
    book = calibre_db.get_book(book_id)
    if not book:
        return None
    data = next((d for d in book.data if d.format.upper() == "KEPUB"), None)
    if data is None:
        return None
    path = os.path.join(config.get_book_path(), book.path, data.name + ".kepub")
    return path if os.path.isfile(path) else None


def kobo_place(book_id: int, mark) -> Optional[dict]:
    """The Kobo's own place as ``{"xpointer", "cfi", "exact"}`` in the library EPUB.

    KOSync saves clear the location when they change the percentage; web reader
    saves replace it with the span of their own place (see ``_give_kobo_the_place``),
    which maps back to that place. A KoboSpan names a place in the
    stored KEPUB; any other location type still names the chapter, placed by the
    percentage within it.
    """
    if mark is None or not mark.location_source:
        return None
    epub = library_epub_path(book_id)
    if not epub:
        return None
    span = mark.location_value if (mark.location_type or "") == "KoboSpan" else None
    kepub = library_kepub_path(book_id) if span else None
    return kobo_to_position(epub, kepub, mark.location_source, span, mark.content_source_progress_percent)


def kosync_place_from_kobo(user_id: int, book_id: int, row) -> Optional[dict]:
    """What KOSync should answer instead of ``row`` when the Kobo read on (#1520).

    The Kobo's place is offered when its bookmark is newer than the KOSync row (or
    there is none) and maps to a KOReader XPointer in the library EPUB.
    """
    mark = _kobo_mark(user_id, book_id)
    mark_at = _utc(mark.last_modified) if mark is not None else None
    if mark is None or not mark.progress_percent or mark_at is None:
        return None
    row_at = _utc(row.timestamp) if row is not None else None
    if row_at is not None and mark_at <= row_at + _SAME_WRITE:
        return None
    place = kobo_place(book_id, mark)
    if not place or not place.get("xpointer"):
        return None
    return {"progress": place["xpointer"], "percentage": mark.progress_percent, "at": mark_at,
            "exact": place["exact"]}


def _kosync_row(user_id: int, book_id: int, book_format: str = "EPUB"):
    """The newest KOSync row of a book, saved under its id or any known checksum of that format."""
    from .checksums.manager import get_checksum_history
    from .document_links import linked_documents
    documents = [str(book_id)] + [c[0] for c in get_checksum_history(book_id, book_format)] + linked_documents(book_id)
    return (ub.session.query(KOSyncProgress)
            .filter(KOSyncProgress.user_id == user_id, KOSyncProgress.document.in_(documents))
            .order_by(KOSyncProgress.timestamp.desc())
            .first())


def _kobo_mark(user_id: int, book_id: int):
    state = (ub.session.query(ub.KoboReadingState)
             .filter(ub.KoboReadingState.user_id == user_id, ub.KoboReadingState.book_id == book_id)
             .first())
    return state.current_bookmark if state else None


def _give_kobo_the_place(user_id: int, book_id: int, cfi: str) -> None:
    """Put the browser's place on the Kobo bookmark as a KEPUB span location. Commits.

    Without a location the Kobo shows the new percentage but opens the book at
    its first page, and sends that page back as its place on close. Needs the
    KEPUB the Kobo was sent; with none, the bookmark keeps the percentage only.
    """
    try:
        mark = _kobo_mark(user_id, book_id)
        if mark is None:
            return
        epub, kepub = library_epub_path(book_id), library_kepub_path(book_id)
        place = cfi_to_kobo(epub, kepub, cfi) if epub and kepub else None
        if not place:
            log.debug("Web reader: no Kobo location for book %s at %s", book_id, cfi)
            return
        mark.location_value, mark.location_type = place["span"], "KoboSpan"
        mark.location_source = place["source"]
        mark.content_source_progress_percent = place["chapter_percent"]
        ub.session.commit()
    except Exception as e:
        ub.session.rollback()
        log.warning("Web reader: could not give the Kobo the place in book %s: %s", book_id, e)


def locate_for_kobo(user_id: int, book_id: int, mark) -> bool:
    """Work out the location of a bookmark that has only a percentage, right before a Kobo gets it.

    A place saved before the book had a KEPUB has none (``_give_kobo_the_place``), and the Kobo
    makes CWA convert the book only after this answer. So the location comes from a KEPUB made
    for the purpose. The times stay as they are: nobody has read on. Commits."""
    if mark is None or mark.location_value or not 0 < (mark.progress_percent or 0) < 100:
        return False
    try:
        epub = library_epub_path(book_id)
        cfi = _cfi_of_percentage(user_id, book_id, epub, mark) if epub else None
        if not cfi:
            return False
        kepub = library_kepub_path(book_id)
        if kepub:
            place = cfi_to_kobo(epub, kepub, cfi)
        else:
            from ..helper import passing_kepub
            with passing_kepub(epub) as kepub:
                place = cfi_to_kobo(epub, kepub, cfi) if kepub else None
        if not place:
            log.debug("No Kobo location for book %s at %s", book_id, cfi)
            return False
        found = {"location_value": place["span"], "location_type": "KoboSpan", "location_source": place["source"],
                 "content_source_progress_percent": place["chapter_percent"]}
        # Not through the object: that would date the place to now, and the sync reads it with
        # the library's session.
        ub.session.query(ub.KoboBookmark).filter(ub.KoboBookmark.id == mark.id).update(
            {**found, "last_modified": ub.KoboBookmark.last_modified}, synchronize_session=False)
        ub.session.commit()
        for name, value in found.items():
            set_committed_value(mark, name, value)
        return True
    except Exception as e:
        ub.session.rollback()
        log.warning("Could not work out the Kobo's place in book %s: %s", book_id, e)
        return False


def _cfi_of_percentage(user_id: int, book_id: int, epub: str, mark) -> Optional[str]:
    """The place that was saved with this percentage: KOReader's if it is the one, else the web
    reader's. None when only an older place is known: the Kobo would open there and send it back."""
    percentage = mark.progress_percent
    row = _kosync_row(user_id, book_id) if is_koreader_sync_enabled() else None
    if row is not None and row.progress and abs((row.percentage or 0) - percentage) < 0.1:
        cfi = xpointer_to_cfi(epub, row.progress)
        if cfi:
            return cfi
    saved = (ub.session.query(ub.Bookmark)
             .filter(ub.Bookmark.user_id == user_id, ub.Bookmark.book_id == book_id, ub.Bookmark.format == "EPUB")
             .first())
    saved_at, mark_at = (_utc(row.last_modified) if row is not None else None for row in (saved, mark))
    if saved_at is None or mark_at is None or abs(saved_at - mark_at) > _SAME_WRITE:
        return None
    return saved.bookmark_key


def save_position(user, book_id: int, book_format: str, cfi: str, fraction: Optional[float],
                  device: Optional[str] = None, *, sync_hardcover: bool = True) -> None:
    """Store a web reader position everywhere it can be read back. Commits.

    ``device`` names the app that saved it (Readest through the sync APIs); None is the
    web reader itself. Migration callers can opt out of external progress sync."""
    from .protocols.kosync import update_book_read_status
    now = datetime.now(timezone.utc)
    fmt = book_format.upper()
    previous = (ub.session.query(ub.Bookmark)
                .filter(ub.Bookmark.user_id == user.id, ub.Bookmark.book_id == book_id, ub.Bookmark.format == fmt)
                .first())
    web_written_at = _utc(previous.last_modified) if previous is not None else None

    def write_bookmark():
        # Stamped after the Kobo update, so a Kobo bookmark newer than the browser's
        # own bookmark was written by a device.
        ub.session.query(ub.Bookmark).filter(ub.Bookmark.user_id == user.id, ub.Bookmark.book_id == book_id,
                                             ub.Bookmark.format == fmt).delete()
        ub.session.add(ub.Bookmark(user_id=user.id, book_id=book_id, format=fmt, bookmark_key=cfi,
                                   last_modified=datetime.now(timezone.utc), device=device or None))
        ub.session_commit()

    if fraction is None:
        write_bookmark()
        return
    percentage = round(min(max(fraction, 0.0), 1.0) * 100, 2)

    mark = _kobo_mark(user.id, book_id)
    mark_at = _utc(mark.last_modified) if mark is not None else None
    device_ahead = (mark is not None and (mark.progress_percent or 0) > percentage and mark_at is not None
                    and (web_written_at is None or mark_at > web_written_at))
    accepted = False
    if device_ahead:
        log.debug("Web reader: book %s is further on another device (%.1f%%), not moving it back",
                  book_id, mark.progress_percent)
    else:
        try:
            update_book_read_status(user, book_id, percentage)
            ub.session.commit()
        except Exception as e:
            ub.session.rollback()
            log.warning("Web reader: could not update read status for book %s: %s", book_id, e)
        else:
            accepted = True
            if fmt == "EPUB":
                _give_kobo_the_place(user.id, book_id, cfi)
    write_bookmark()

    if fmt == "EPUB" and is_koreader_sync_enabled():
        try:
            row = _kosync_row(user.id, book_id)
            if row is not None and row.device_id != WEB_DEVICE_ID and row.percentage > percentage:
                accepted = False  # KOReader is further on
            else:
                path = library_epub_path(book_id)
                xpointer = cfi_to_xpointer(path, cfi) if path else None
                if not xpointer:
                    log.debug("Web reader: no exact KOReader position for book %s at %s", book_id, cfi)
                else:
                    if row is None:
                        row = KOSyncProgress(user_id=user.id, document=str(book_id))
                        ub.session.add(row)
                    row.progress, row.percentage = xpointer, percentage
                    row.device, row.device_id, row.timestamp = WEB_DEVICE, WEB_DEVICE_ID, now
                    ub.session.commit()
        except Exception as e:
            ub.session.rollback()
            log.warning("Web reader: could not share position of book %s with KOReader: %s", book_id, e)

    # The browser and reading-app API both save positions here, not via KOSync.
    # Only forward accepted progress, after all local writes, even without a Kobo/KOReader.
    if accepted and sync_hardcover:
        try:
            from .. import calibre_db
            from ..kobo import push_reading_state_to_hardcover
            book = calibre_db.get_book(book_id)
            if book is not None:
                push_reading_state_to_hardcover(user, book, int(percentage))
        except Exception as e:
            ub.session.rollback()
            log.warning("Web reader: could not sync book %s to Hardcover: %s", book_id, e)


def usable_by(row, book_format: Optional[str]) -> bool:
    """Whether a KOSync row can be served to a device holding ``book_format``.

    The browser's XPointer is computed against the library EPUB. A device whose
    file is another format (a KEPUB, a converted copy) or unknown to the library
    cannot be given it: the same XPointer would name a different place.
    """
    return row.device_id != WEB_DEVICE_ID or (book_format or "").upper() == "EPUB"


def _web_percentage(user_id: int, book_id: int, written_at: Optional[datetime]) -> Optional[float]:
    """The percentage the browser saved with its bookmark, when its KOSync copy is from the same save."""
    if written_at is None or not is_koreader_sync_enabled():
        return None
    row = (ub.session.query(KOSyncProgress)
           .filter(KOSyncProgress.user_id == user_id, KOSyncProgress.document == str(book_id),
                   KOSyncProgress.device_id == WEB_DEVICE_ID)
           .first())
    row_at = _utc(row.timestamp) if row is not None else None
    if row_at is None or abs(row_at - written_at) > _SAME_WRITE:
        return None
    return row.percentage


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _who_wrote(user_id: int, book_id: int, mark_at: datetime) -> dict:
    """``{"source", "device"?}`` of the Kobo bookmark: the Kobo, unless it was written along with
    a place in another of the book's files, by the browser, or by KOReader."""
    def same_save(at):
        at = _utc(at)
        return at is not None and abs(at - mark_at) <= _SAME_WRITE

    for bookmark in ub.session.query(ub.Bookmark).filter(ub.Bookmark.user_id == user_id,
                                                         ub.Bookmark.book_id == book_id):
        if same_save(bookmark.last_modified):
            return {"source": "web", **({"device": bookmark.device} if bookmark.device else {})}
    if is_koreader_sync_enabled():
        row = _kosync_row(user_id, book_id)
        if row is not None and row.device_id != WEB_DEVICE_ID and same_save(row.timestamp):
            device = (row.device or "").strip()
            return {"source": "koreader", **({"device": device} if device else {})}
    return {"source": "kobo"}


def start_position(user, book_id: int, book_format: str, bookmark) -> dict:
    """Where the web reader should open, plus the other places it could have opened at.

    ``{"cfi"|"fraction": ..., "source": ..., "device", "percentage", "at",
    "others": [...]}``: the newest place wins; ``others`` lists the rest, newest
    first, so the reader can offer them when they are far apart. ``device`` is
    the name the app sent (e.g. "Readest (Android)"), when it sent one.
    """
    places = []  # (at, place)

    if bookmark is not None and bookmark.bookmark_key:
        at = _utc(getattr(bookmark, "last_modified", None))
        place = {"cfi": bookmark.bookmark_key, "source": "web"}
        if getattr(bookmark, "device", None):
            place["device"] = bookmark.device  # saved by an app, not a browser
        try:
            pct = _web_percentage(user.id, book_id, at)
        except Exception as e:
            log.debug("Web reader: could not read the browser's percentage for book %s: %s", book_id, e)
            pct = None
        if pct is not None:
            place["percentage"] = pct
        places.append((at, place))

    if book_format.upper() == "EPUB" and is_koreader_sync_enabled():
        try:
            row = _kosync_row(user.id, book_id)
        except Exception as e:
            log.debug("Web reader: KOSync lookup failed for book %s: %s", book_id, e)
            row = None
        row_at = _utc(row.timestamp) if row is not None else None
        if row is not None and row.device_id != WEB_DEVICE_ID and row_at:
            path = library_epub_path(book_id)
            cfi = xpointer_to_cfi(path, row.progress) if path else None
            place = {"cfi": cfi, "source": "koreader"} if cfi else \
                {"fraction": row.percentage / 100.0, "source": "koreader"}
            place["percentage"] = row.percentage
            if (row.device or "").strip():
                place["device"] = row.device.strip()
            places.append((row_at, place))

    mark = _kobo_mark(user.id, book_id)
    mark_at = _utc(mark.last_modified) if mark is not None else None
    latest = max((at for at, __ in places if at is not None), default=None)
    if mark is not None and mark.progress_percent and mark_at and \
            (latest is None or mark_at > latest + _SAME_WRITE):
        # Browser and KOReader saves also write the Kobo mark: it is the Kobo's
        # own place only when it is newer than both.
        place = {"fraction": mark.progress_percent / 100.0, "percentage": mark.progress_percent,
                 **_who_wrote(user.id, book_id, mark_at)}
        if book_format.upper() == "EPUB" and place["source"] == "kobo":
            try:
                found = kobo_place(book_id, mark)
            except Exception as e:
                log.debug("Web reader: Kobo position of book %s not mapped: %s", book_id, e)
                found = None
            if found and found.get("cfi"):
                place = {"cfi": found["cfi"], "source": "kobo", "percentage": mark.progress_percent}
        places.append((mark_at, place))

    if not places:
        return {"source": "none"}
    floor = datetime.min.replace(tzinfo=timezone.utc)
    places.sort(key=lambda p: p[0] or floor, reverse=True)
    for at, place in places:
        place["at"] = _iso(at)
    best = dict(places[0][1])
    best["others"] = [p for __, p in places[1:]]
    return best
