# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Did the Kobo get the books CWA sent it?

CWA marks a book as on the device when it sends it, and a sync can be cut off after that. So
each reply's books are kept (ub.KoboSentBook) until the device shows it dealt with the reply:

- It asks for the cover, metadata, file or reading state of a new book. A Kobo does so within
  seconds. One that syncs again without having asked for any of a reply's new books dropped the
  reply, although it kept the reply's sync token (seen on firmware 4.46).
- It sends an older sync token again. Then the reply never arrived.

A book the device had before says nothing by its silence: the device kept its cover and asks for
nothing (seen on the same firmware). Sending it again would also undo what the reader did with it
since, such as marking it as finished. So a reply is not taken for dropped because of such a book.

A lost reply is undone, and the sync that notices it sends the books again.
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import false, true
from sqlalchemy.dialects.sqlite import insert

from . import logger, ub
from .kobo_sync_status import withhold_books

log = logger.create()

NEW, CHANGED, REMOVED = "new", "changed", "removed"
RETURNED = "returned"  # new to the device, but not for the first time

ASKS_WITHIN = timedelta(seconds=60)  # a second sync sooner than this proves nothing
MAX_TRIES = 3                        # a device that never asks for a book must not get it forever
KEEP = timedelta(days=30)


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sent(user_id):
    return ub.session.query(ub.KoboSentBook).filter(ub.KoboSentBook.user_id == user_id)


def _device(reply_id):
    """Reply ids start with an id for the device, given with its first reply."""
    return reply_id.partition(".")[0]


def off_device(user_id, book_id):
    """The book was on the device and leaves it. The caller commits."""
    ub.session.execute(insert(ub.KoboHadBook).on_conflict_do_nothing(), [{"user_id": user_id, "book_id": book_id}])


class Reply:
    """The books of the reply being written. Each is saved by the commit that marks it as synced
    or not, so that neither is saved without the other."""

    def __init__(self, user_id, base):
        self.user_id, self.base = user_id, base
        self.id = f"{_device(base) or uuid.uuid4().hex}.{uuid.uuid4().hex}"
        self.used = False
        self.lost = {row.book_id: row for row in _sent(user_id).filter(ub.KoboSentBook.lost == true())}
        # The next page of a long sync belongs with the pages before it.
        before = _sent(user_id).filter(ub.KoboSentBook.reply == base, ub.KoboSentBook.more == true()).first()
        self.run = before.run if before else self.id
        self.resync = bool(before) and before.resync

    def add(self, book, kind, had_before=False):
        """had_before: the device was sent this book in the past, so it may have its cover and
        not ask for anything (a full resync)."""
        if kind == REMOVED:
            off_device(self.user_id, book.id)
        lost = self.lost.pop(book.id, None) if kind == NEW else None
        if kind == NEW and not lost and ub.session.get(ub.KoboHadBook, (self.user_id, book.id)):
            kind = RETURNED
        self.resync = self.resync or (had_before and lost is None)
        ub.session.add(ub.KoboSentBook(user_id=self.user_id, book_id=book.id, book_uuid=str(book.uuid), kind=kind,
                                       reply=self.id, base=self.base, run=self.run, sent_at=_now(),
                                       tries=lost.tries + 1 if lost else 1))
        if lost:
            ub.session.delete(lost)
        self.used = True

    def finish(self, more):
        """The reply is complete; more: the device is told to ask for the next page. Returns the
        id for its sync token: the last one if this reply has no books. The caller commits."""
        if self.used:
            _sent(self.user_id).filter(ub.KoboSentBook.reply == self.id).update(
                {"sent_at": _now(), "more": more, "resync": self.resync}, synchronize_session=False)
        return self.id if self.used or not self.base else self.base


def _never_arrived(rows, token_id):
    """The replies written after the one the device names, in answer to it or to each other."""
    lost, bases = set(), {token_id}
    while bases:
        bases = {row.reply for row in rows if row.base in bases} - lost
        lost |= bases
    return lost


def _dropped(rows):
    """The replies of syncs with new books, none of which the device asked for."""
    if not rows or _now() - max(row.sent_at for row in rows) <= ASKS_WITHIN:
        return set()  # still in the same sync, or right after it
    new = [row for row in rows if row.kind == NEW]
    given_up = {row.run for row in new if row.tries >= MAX_TRIES or row.resync}
    runs = {row.run for row in new} - given_up
    return {row.reply for row in rows if row.run in runs}


def undo_lost_replies(user_id, token_id):
    """Put kobo_synced_books back to what the device has. Returns the ids of changed books to
    send again; new and removed ones follow from the tables."""
    rows = _sent(user_id).filter(ub.KoboSentBook.lost == false()).order_by(ub.KoboSentBook.id).all()
    if not rows:
        return set()
    lost = _never_arrived(rows, token_id)
    arrived = [row for row in rows if _device(row.reply) == _device(token_id) and row.reply not in lost]
    lost |= _dropped(arrived)
    arrived = {row.reply for row in arrived}
    waiting = {row.run for row in rows if row.kind == NEW}
    first = {}  # the first change to a book tells what the device had before all of them
    for row in rows:
        if row.reply in lost:
            if row.book_id not in first and row.kind == NEW:
                row.lost = True  # keeps count of the tries
            else:
                ub.session.delete(row)
            first.setdefault(row.book_id, row.kind)
        elif (row.reply in arrived and row.run not in waiting) or _now() - row.sent_at > KEEP:
            ub.session.delete(row)
    new = {book_id for book_id, kind in first.items() if kind in (NEW, RETURNED)}
    synced = {row.book_id: row for row in ub.session.query(ub.KoboSyncedBooks)
              .filter(ub.KoboSyncedBooks.user_id == user_id)} if first else {}
    for book_id in new & set(synced):
        ub.session.delete(synced[book_id])
    for book_id in set(first) - new - set(synced):
        ub.session.add(ub.KoboSyncedBooks(user_id=user_id, book_id=book_id))
    withhold_books(user_id, new)  # sent as new, whatever their dates
    ub.session_commit()
    if first:
        log.info("Kobo Sync: the device did not get %s book(s) of an earlier sync, sending them again", len(first))
    return {book_id for book_id, kind in first.items() if kind == CHANGED}


def asked_for(user_id, book_uuid=None, book_id=None):
    """The device asked for something of this book: it dealt with the sync that brought it. Older
    syncs stay open, because a reader whose sync broke off tries again at once."""
    book = ub.KoboSentBook.book_uuid == str(book_uuid) if book_uuid else ub.KoboSentBook.book_id == book_id
    runs = {row.run for row in _sent(user_id).filter(book, ub.KoboSentBook.kind.in_((NEW, RETURNED)),
                                                     ub.KoboSentBook.lost == false())}
    if runs:
        _sent(user_id).filter(ub.KoboSentBook.run.in_(runs), ub.KoboSentBook.lost == false()).delete(
            synchronize_session=False)
        ub.session_commit()


def forget(user_id, book_id):
    """The reader deleted the book on the device: it must not count as lost. The caller commits."""
    off_device(user_id, book_id)
    _sent(user_id).filter(ub.KoboSentBook.book_id == book_id).delete()
