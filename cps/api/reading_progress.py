# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""How far a user is into each book of a list page, for the progress bar on covers.

Two places hold a percentage:

* the Kobo bookmark (kobo_bookmark.progress_percent). Kobo sync writes it, and so do
  the web reader and KOSync pushes, through update_book_read_status();
* KOSync progress rows (kosync_progress.percentage), keyed by book id, by a stored
  file checksum, or by a fingerprint linked to the book from its metadata.

When both hold one, the newer wins. A book with neither is left out: the cover then
shows the plain "reading" strip, since nothing says how far in the reader is.
"""

from datetime import datetime, timezone

from sqlalchemy import text

from .. import calibre_db, logger, ub

log = logger.create()

# SQLite's default limit on bound parameters is 999 on old builds.
_CHUNK = 900
_OLDEST = datetime.min.replace(tzinfo=timezone.utc)


def _utc(value):
    if value is None:
        return _OLDEST
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _chunks(values):
    values = list(values)
    for start in range(0, len(values), _CHUNK):
        yield values[start:start + _CHUNK]


def _offer(found, book_id, percentage, when):
    if percentage is None:
        return
    previous = found.get(book_id)
    if previous is None or when > previous[1]:
        found[book_id] = (float(percentage), when)


def _kobo_places(user_id, ids, found):
    for chunk in _chunks(ids):
        rows = (ub.session.query(ub.KoboReadingState.book_id, ub.KoboBookmark.progress_percent,
                                 ub.KoboBookmark.last_modified)
                .join(ub.KoboBookmark, ub.KoboBookmark.kobo_reading_state_id == ub.KoboReadingState.id)
                .filter(ub.KoboReadingState.user_id == user_id,
                        ub.KoboReadingState.book_id.in_(chunk),
                        ub.KoboBookmark.progress_percent.isnot(None))
                .all())
        for book_id, percentage, when in rows:
            _offer(found, book_id, percentage, _utc(when))


def _kosync_documents(ids):
    """{document: book_id} for every name KOSync may use for these books."""
    from ..progress_syncing.models import KOSyncDocumentLink
    documents = {str(book_id): book_id for book_id in ids}
    for chunk in _chunks(ids):
        names = ", ".join(f":b{i}" for i in range(len(chunk)))
        try:
            rows = calibre_db.session.execute(
                text(f"SELECT book, checksum FROM book_format_checksums WHERE book IN ({names})"),
                {f"b{i}": book_id for i, book_id in enumerate(chunk)})
            documents.update({checksum: book for book, checksum in rows})
        except Exception as e:  # libraries without the checksum table
            log.debug("Could not read book checksums: %s", e)
        try:
            rows = (ub.session.query(KOSyncDocumentLink.document, KOSyncDocumentLink.book_id)
                    .filter(KOSyncDocumentLink.book_id.in_(chunk)).all())
            documents.update({document: book for document, book in rows})
        except Exception as e:
            ub.session.rollback()
            log.debug("Could not read KOSync document links: %s", e)
    return documents


def _kosync_places(user_id, ids, found):
    from ..progress_syncing.models import KOSyncProgress
    documents = _kosync_documents(ids)
    for chunk in _chunks(documents):
        rows = (ub.session.query(KOSyncProgress.document, KOSyncProgress.percentage, KOSyncProgress.timestamp)
                .filter(KOSyncProgress.user_id == user_id, KOSyncProgress.document.in_(chunk))
                .all())
        for document, percentage, when in rows:
            _offer(found, documents[document], percentage, _utc(when))


def reading_progress(user_id, book_ids):
    """{book_id: percent 0-100} for the books with a known place; others are left out."""
    ids = sorted({int(i) for i in book_ids if i is not None})
    if user_id is None or not ids:
        return {}
    found = {}
    for source in (_kobo_places, _kosync_places):
        try:
            source(user_id, ids, found)
        except Exception as e:
            ub.session.rollback()
            log.debug("Could not read reading progress (%s): %s", source.__name__, e)
    return {book_id: round(min(max(percentage, 0.0), 100.0), 1) for book_id, (percentage, _) in found.items()}
