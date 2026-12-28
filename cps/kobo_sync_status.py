# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from .cw_login import current_user
from . import ub
from datetime import datetime, timezone
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.sql.expression import or_, and_, true
# from sqlalchemy import exc


# Add the current book id to kobo_synced_books table for current user; an entry that is already
# there is up to date again
def add_synced_books(book_id):
    present = ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.book_id == book_id)\
        .filter(ub.KoboSyncedBooks.user_id == current_user.id)
    if present.count():
        present.filter(ub.KoboSyncedBooks.resend == true()).update({"resend": False}, synchronize_session=False)
        ub.session_commit()
    else:
        synced_book = ub.KoboSyncedBooks()
        synced_book.user_id = current_user.id
        synced_book.book_id = book_id
        ub.session.add(synced_book)
        ub.session_commit()


def withheld_books(user_id):
    """Ids of the books kept off this user's Kobo because they were outside the library."""
    return {book_id for (book_id,) in ub.session.query(ub.KoboWithheldBook.book_id)
            .filter(ub.KoboWithheldBook.user_id == user_id)}


def withhold_books(user_id, book_ids):
    """Remember these books, so they are sent when they are in the library again. The caller commits."""
    new = book_ids - withheld_books(user_id)
    if new:
        ub.session.execute(insert(ub.KoboWithheldBook).on_conflict_do_nothing(),
                           [{"user_id": user_id, "book_id": book_id} for book_id in new])


def forget_withheld_book(user_id, book_id):
    ub.session.query(ub.KoboWithheldBook).filter(ub.KoboWithheldBook.user_id == user_id,
                                                 ub.KoboWithheldBook.book_id == book_id).delete()


def resend_books(book_ids, user_id=None, session=None):
    """These books changed: the next sync sends them again to every Kobo that has them, or to
    this user's. They stay marked as on the device. Without that mark, a book that leaves the
    synced shelves or the library before that sync would never be taken off it."""
    book_ids = sorted(book_ids)
    for start in range(0, len(book_ids), 500):
        rows = (session or ub.session).query(ub.KoboSyncedBooks).filter(
            ub.KoboSyncedBooks.book_id.in_(book_ids[start:start + 500]))
        if user_id is not None:
            rows = rows.filter(ub.KoboSyncedBooks.user_id == user_id)
        rows.update({"resend": True}, synchronize_session=False)
    ub.session_commit(_session=session)


def remove_synced_book(book_id):
    """This user's Kobo no longer has the book, or must get it as a new one."""
    ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.book_id == book_id,
                                                ub.KoboSyncedBooks.user_id == current_user.id).delete()
    ub.session_commit()


def change_archived_books(book_id, state=None, message=None):
    archived_book = ub.session.query(ub.ArchivedBook).filter(and_(ub.ArchivedBook.user_id == int(current_user.id),
                                                                  ub.ArchivedBook.book_id == book_id)).first()
    if not archived_book:
        archived_book = ub.ArchivedBook(user_id=current_user.id, book_id=book_id)

    archived_book.is_archived = state if state else not archived_book.is_archived
    archived_book.last_modified = datetime.now(timezone.utc)        # toDo. Check utc timestamp

    ub.session.merge(archived_book)
    ub.session_commit(message)
    return archived_book.is_archived


def _user_row(user_or_id):
    if isinstance(user_or_id, int):
        return ub.session.query(ub.User).filter(ub.User.id == user_or_id).first()
    return user_or_id


def _takes_public_shelves(user):
    return bool(getattr(user, "kobo_sync_public_shelves", 0)) and not user.limited()


def synced_shelf_filter(user, require_kobo_sync=True):
    """SQL condition for the shelves that go to this user's Kobo.

    The user's own shelves, plus other people's public shelves when the user opted in to
    them. A public shelf only syncs when its owner ticked "Sync with Kobo", whatever the
    reader chose. require_kobo_sync=False keeps every own shelf (the whole-library mode
    sends all of them as collections).
    """
    own = ub.Shelf.user_id == user.id
    if require_kobo_sync:
        own = and_(own, ub.Shelf.kobo_sync == true())
    if not _takes_public_shelves(user):
        return own
    public = and_(ub.Shelf.user_id != user.id, ub.Shelf.is_public == 1, ub.Shelf.kobo_sync == true())
    return or_(own, public)


def synced_shelf_book_ids(user):
    """Ids of the books on the shelves synced_shelf_filter selects."""
    rows = (ub.session.query(ub.BookShelf.book_id)
            .join(ub.Shelf, ub.BookShelf.shelf == ub.Shelf.id)
            .filter(synced_shelf_filter(user)))
    return {row.book_id for row in rows}


def public_shelf_book_ids(user):
    """Ids of the books on other people's public shelves this user syncs, but on none of
    the user's own synced shelves."""
    if not _takes_public_shelves(user):
        return set()
    def ids(condition):
        return {row.book_id for row in ub.session.query(ub.BookShelf.book_id)
                .join(ub.Shelf, ub.BookShelf.shelf == ub.Shelf.id).filter(condition)}
    public = ids(and_(ub.Shelf.user_id != user.id, ub.Shelf.is_public == 1, ub.Shelf.kobo_sync == true()))
    if not public:
        return set()
    return public - ids(and_(ub.Shelf.user_id == user.id, ub.Shelf.kobo_sync == true()))


def subscribed_public_shelves(user_id):
    """Other people's public shelves marked for Kobo sync."""
    return ub.session.query(ub.Shelf).filter(ub.Shelf.user_id != user_id, ub.Shelf.is_public == 1,
                                             ub.Shelf.kobo_sync == true()).all()


def archive_shelf_for(shelf_uuid, user_id):
    """Queue a DeletedTag for shelf_uuid at user_id's next sync (once)."""
    exists = ub.session.query(ub.ShelfArchive).filter(ub.ShelfArchive.user_id == user_id,
                                                       ub.ShelfArchive.uuid == shelf_uuid).first()
    if not exists:
        ub.session.add(ub.ShelfArchive(uuid=shelf_uuid, user_id=user_id))


def update_on_public_shelves_change(user_id, old_state, new_state):
    """The user switched public shelf sync. 1 -> 0: take the public shelves off the device
    (their books leave at the next sync when only selected shelves are synced).
    0 -> 1: make the next sync send them. The caller commits."""
    if old_state and not new_state:
        for shelf in subscribed_public_shelves(user_id):
            archive_shelf_for(shelf.uuid, user_id)
    elif new_state and not old_state:
        shelves = subscribed_public_shelves(user_id)
        if shelves:
            # Drop stale deletions, so a shelf queued for removal is not removed after re-adding it.
            ub.session.query(ub.ShelfArchive).filter(
                ub.ShelfArchive.user_id == user_id,
                ub.ShelfArchive.uuid.in_([shelf.uuid for shelf in shelves])).delete(synchronize_session=False)
            # The device only asks for shelves changed since its last sync: touch them so they
            # are sent. Other devices get an unchanged copy of the shelf, which is harmless.
            now = datetime.now(timezone.utc)
            for shelf in shelves:
                shelf.last_modified = now


def public_shelf_subscriber_ids(shelf):
    """Users other than the owner whose Kobo receives this public shelf."""
    if not shelf.is_public or not shelf.kobo_sync:
        return []
    rows = ub.session.query(ub.User.id).filter(ub.User.kobo_sync_public_shelves == 1,
                                                ub.User.id != shelf.user_id)
    return [row.id for row in rows]


def update_on_sync_shelfs(user_id):
    """The user switched to "only selected shelves": take the collections of the other shelves
    off the device. Its books are left marked as synced: the next sync compares those with the
    synced shelves and removes the rest. (Hiding them here instead took them out of the user's
    library in the web app, and kept that sync from removing them.)"""
    user = _user_row(user_id)
    if user is None:
        return
    # Search all shelf which are currently not synced
    shelves_to_archive = ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == user.id).filter(
        ub.Shelf.kobo_sync == 0).all()
    for a in shelves_to_archive:
        archive_shelf_for(a.uuid, user.id)
    ub.session_commit()


def is_synced_public_shelf(shelf):
    return bool(shelf.is_public) and bool(shelf.kobo_sync)


def public_shelf_sync_changed(shelf, was_synced):
    """Call after a shelf's is_public or kobo_sync changed. When a public Kobo shelf stops
    syncing, readers who subscribed get it removed from their device at the next sync."""
    now_synced = is_synced_public_shelf(shelf)
    if was_synced and not now_synced:
        for user_id in ub.session.query(ub.User.id).filter(ub.User.kobo_sync_public_shelves == 1,
                                                           ub.User.id != shelf.user_id):
            archive_shelf_for(shelf.uuid, user_id.id)
    elif now_synced and not was_synced:
        ub.session.query(ub.ShelfArchive).filter(ub.ShelfArchive.uuid == shelf.uuid,
                                                 ub.ShelfArchive.user_id != shelf.user_id).delete(
            synchronize_session=False)


def public_shelf_removed(shelf):
    """The owner deleted a shelf: take it off subscribed readers' devices too."""
    if is_synced_public_shelf(shelf):
        for user_id in public_shelf_subscriber_ids(shelf):
            archive_shelf_for(shelf.uuid, user_id)
