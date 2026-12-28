# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Reading sessions: how long someone read a book, and when.

Every source writes here and nothing else does: the web reader (cps/api/reader.py), Readest
(protocols/grimmory_bridge.py), a Kobo (``kobo_total``) and KOReader's statistics file
(koreader_statistics.py). Sessions moved from another book server come through ``record`` too, with
that server's name in the key ("bookorbit:12"). What people see of it is built in cps/api/reading_stats.py.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError

from .. import logger, ub
from .models import ReadingSession, create_table

log = logger.create()

MIN_SECONDS = 10  # a book opened and closed again is not reading
MAX_SECONDS = 24 * 3600
MAX_KEY = 100

_DEVICE_KEY = re.compile(r"(?:[0-9a-f]{32}|title-.*):[0-9]+", re.S)

_table_ready = False


def ensure_table():
    global _table_ready
    if not _table_ready:
        create_table(ReadingSession.__table__, ub.session.get_bind())
        _table_ready = True


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _percent(value) -> Optional[float]:
    return None if value is None else round(min(max(float(value), 0.0), 100.0), 2)


def from_device(key: str) -> bool:
    """Whether a KOReader sitting was read from a device's own file (its key is the book's
    fingerprint or title, and the first second), as opposed to moved from another server."""
    return _DEVICE_KEY.fullmatch(key) is not None


def _device_has(user_id, book_id, started, ended) -> bool:
    """A KOReader file already told of reading this book at that time."""
    return any(from_device(key) for (key,) in ub.session.query(ReadingSession.key).filter(
        ReadingSession.user_id == user_id, ReadingSession.source == "koreader", ReadingSession.book_id == book_id,
        ReadingSession.started < ended, ReadingSession.ended > started))


def record(user_id: int, book_id: Optional[int], source: str, key: str, started: datetime, seconds: int,
           ended: Optional[datetime] = None, start_percent=None, end_percent=None, timed: bool = True) -> bool:
    """Save a sitting, or bring the one with this key up to date. Commits. A sitting only grows:
    a late, shorter report of it changes nothing. Returns whether something was saved."""
    seconds = min(int(seconds), MAX_SECONDS)
    if seconds < MIN_SECONDS:
        return False
    ensure_table()
    key = str(key)[:MAX_KEY]
    ended = max(ended or started, started + timedelta(seconds=seconds))
    for attempt in (1, 2):
        row = (ub.session.query(ReadingSession)
               .filter(ReadingSession.user_id == user_id, ReadingSession.source == source,
                       ReadingSession.key == key).first())
        if row is not None and (row.book_id != book_id or row.seconds >= seconds):
            return False
        if row is None:
            if source == "koreader" and book_id and _device_has(user_id, book_id, started, ended):
                return False  # moved from another server, and the device has sent it already
            row = ReadingSession(user_id=user_id, book_id=book_id, source=source, key=key, started=started,
                                 start_percent=_percent(start_percent), timed=timed)
            ub.session.add(row)
        row.seconds, row.ended = seconds, max(ended, row.started + timedelta(seconds=seconds))
        if end_percent is not None:
            row.end_percent = _percent(end_percent)
        try:
            ub.session.commit()
            return True
        except IntegrityError:
            # Another web worker saved the first report of this sitting at the same moment.
            ub.session.rollback()
            if attempt == 2:
                raise
        except Exception:
            ub.session.rollback()
            raise
    return False


def kobo_growth(before: Optional[int], after: int, since: Optional[datetime], now: datetime) -> int:
    """Minutes read since the last sync, from the running total a Kobo keeps per book.

    0 when they can't be placed on a day: the first total of a book read before it was
    synced, or a total that went down because the Kobo was reset. Those minutes still
    show as undated time (cps/api/reading_stats.py)."""
    if before is None:
        # The first total. A book that was just begun reports a sitting; months of reading don't fit in one.
        return after if 0 < after <= 180 else 0
    grown = after - before
    if grown <= 0:
        return 0
    if since is not None and grown > (now - since).total_seconds() / 60 + 5:
        return 0
    return grown


def kobo_total(user_id: int, book_id: int, before: Optional[int], after: int, since: Optional[datetime]) -> None:
    """A Kobo sent a book's total minutes. Never raises: the sync goes on without it."""
    now = utcnow()
    try:
        if since is not None and since.tzinfo is not None:
            since = since.astimezone(timezone.utc).replace(tzinfo=None)
        grown = kobo_growth(before, after, since, now)
        if grown:
            # Keyed by the total reached, so a sync the Kobo repeats counts once.
            record(user_id, book_id, "kobo", "{}:{}:{:%Y%m%d}".format(book_id, after, now),
                   now - timedelta(minutes=grown), grown * 60, ended=now, timed=False)
    except Exception as e:
        ub.session.rollback()
        log.warning("Could not save the Kobo reading time of book %s: %s", book_id, e)
