# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The books a user is reading now, newest first, from every place progress is saved.

A book counts when its read status is "in progress" (set by the web reader, Kobo sync
and KOSync alike), or when a KOSync app holds a place in it between 0 and 99 %. A
KOSync place is ignored when the read status was changed to anything else after it
was saved, so marking a book read or unread in CWA takes it off the list.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy.exc import SQLAlchemyError

from .. import logger, ub
from .models import KOSyncProgress

log = logger.create()

_MAX_PLACES = 500  # KOSync rows looked at, newest first


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _book_of(document: str) -> Optional[int]:
    if document.isdigit():
        return int(document)
    from .protocols.kosync import get_book_by_checksum
    try:
        # A file name was already tried when the app saved this place.
        return get_book_by_checksum(document, by_filename=False)[0]
    except Exception as e:  # a lookup failure must not break the feed
        log.debug("Could not resolve KOSync document %s: %s", document, e)
        return None


def books_in_progress(user_id: int) -> List[int]:
    """Book ids the user is reading, most recently read first."""
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    try:
        statuses = {row.book_id: (row.read_status, _utc(row.last_modified))
                    for row in ub.session.query(ub.ReadBook).filter(ub.ReadBook.user_id == user_id)}
        places = (ub.session.query(KOSyncProgress.document, KOSyncProgress.percentage, KOSyncProgress.timestamp)
                  .filter(KOSyncProgress.user_id == user_id)
                  .order_by(KOSyncProgress.timestamp.desc())
                  .limit(_MAX_PLACES).all())
    except SQLAlchemyError as e:
        log.error("Could not read reading progress for user %s: %s", user_id, e)
        ub.session.rollback()
        return []

    latest: Dict[int, datetime] = {}
    for book_id, (status, changed) in statuses.items():
        if status == ub.ReadBook.STATUS_IN_PROGRESS:
            latest[book_id] = changed or oldest

    for document, percentage, saved in places:
        if not (0 < (percentage or 0) < 99):
            continue
        book_id = _book_of(document)
        if not book_id:
            continue
        saved = _utc(saved) or oldest
        status, changed = statuses.get(book_id, (None, None))
        if status is not None and status != ub.ReadBook.STATUS_IN_PROGRESS and changed and changed >= saved:
            continue
        if saved > latest.get(book_id, oldest):
            latest[book_id] = saved

    return [book_id for book_id, _ in sorted(latest.items(), key=lambda item: item[1], reverse=True)]
