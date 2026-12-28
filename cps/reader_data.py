# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Move what readers did with one copy of a book to another copy, before the first is deleted."""

from datetime import datetime, timezone

from . import calibre_db, logger, ub

log = logger.create()

_UNREAD, _READING, _FINISHED = 0, 1, 2
_RANK = {ub.ReadBook.STATUS_IN_PROGRESS: _READING, ub.ReadBook.STATUS_FINISHED: _FINISHED}


def move_reader_data(from_id, to_id):
    """Shelves, read status with progress, highlights, reviews, downloads, KOReader links, requests and
    followed web stories. Commits.

    Where a reader has both copies, the shelf keeps one entry and the further progress wins.
    The web reader's exact place is left behind: it only fits the file it was made in, and the
    progress in percent goes along.
    """
    session = ub.session
    try:
        _show_kept_copy(session, from_id, to_id)
        _move_shelves(session, from_id, to_id)
        _move_progress(session, from_id, to_id)
        _move_highlights(session, from_id, to_id)
        _move_reviews(session, from_id, to_id)
        _move_rest(session, from_id, to_id)
        session.commit()
    except Exception:
        session.rollback()
        raise
    # Its own commit, and only a convenience: a failure must not undo the rest.
    try:
        _link_koreader_files(from_id, to_id)
    except Exception as ex:
        session.rollback()
        log.warning("Could not link KOReader files of book %s to %s: %s", from_id, to_id, ex)
    # In cwa.db: the requests and followed web stories that brought the deleted copy.
    import cwa_external_downloads
    import cwa_web_stories
    cwa_external_downloads.replace_book(from_id, to_id)
    cwa_web_stories.replace_book(from_id, to_id)


def _show_kept_copy(session, from_id, to_id):
    """Someone who hid one of two copies would be left with none when the other one goes."""
    from . import db, libraries
    hidden = {row.user_id: row for row in session.query(ub.ArchivedBook).filter_by(book_id=to_id, is_archived=True)}
    also = {row.user_id for row in session.query(ub.ArchivedBook.user_id).filter_by(book_id=from_id, is_archived=True)}
    for user in session.query(ub.User).filter(ub.User.id.in_(set(hidden) - also)):
        # Not for those who couldn't see the other copy in the first place
        if calibre_db.session.query(db.Books.id).filter(db.Books.id == from_id, libraries.restriction(user)).first():
            hidden[user.id].is_archived = False
            hidden[user.id].last_modified = datetime.now(timezone.utc)
            session.query(ub.KoboSyncedBooks).filter_by(user_id=user.id, book_id=to_id).delete(
                synchronize_session=False)


def _move_shelves(session, from_id, to_id):
    have = {row.shelf for row in session.query(ub.BookShelf).filter(ub.BookShelf.book_id == to_id)}
    for row in session.query(ub.BookShelf).filter(ub.BookShelf.book_id == from_id).all():
        if row.shelf in have:
            session.delete(row)
            continue
        have.add(row.shelf)
        row.book_id = to_id
        if row.ub_shelf:
            row.ub_shelf.last_modified = datetime.now(timezone.utc)  # Kobo sync looks at this


def _move_progress(session, from_id, to_id):
    def standing(user_id, book_id):
        read = session.query(ub.ReadBook).filter_by(user_id=user_id, book_id=book_id).first()
        state = session.query(ub.KoboReadingState).filter_by(user_id=user_id, book_id=book_id).first()
        percent = state.current_bookmark.progress_percent if state and state.current_bookmark else None
        return _RANK.get(read.read_status, _UNREAD) if read else _UNREAD, percent or 0

    users = {row.user_id for model in (ub.ReadBook, ub.KoboReadingState)
             for row in session.query(model.user_id).filter(model.book_id == from_id)}
    for user_id in users:
        if standing(user_id, from_id) <= standing(user_id, to_id):
            continue
        for state in session.query(ub.KoboReadingState).filter_by(user_id=user_id, book_id=to_id).all():
            session.delete(state)  # with its bookmark and statistics
        session.flush()
        session.query(ub.ReadBook).filter_by(user_id=user_id, book_id=to_id).delete(synchronize_session=False)
        # Not through the objects: their relationship is keyed on the book id that changes here.
        session.query(ub.ReadBook).filter_by(user_id=user_id, book_id=from_id).update(
            {ub.ReadBook.book_id: to_id, ub.ReadBook.last_modified: ub.ReadBook.last_modified},
            synchronize_session=False)
        session.query(ub.KoboReadingState).filter_by(user_id=user_id, book_id=from_id).update(
            {ub.KoboReadingState.book_id: to_id}, synchronize_session=False)
        session.expire_all()


def _move_highlights(session, from_id, to_id):
    from .progress_syncing.models import ReaderAnnotation
    for model in (ReaderAnnotation, ub.KoboAnnotationSync):
        session.query(model).filter(model.book_id == from_id).update({model.book_id: to_id},
                                                                     synchronize_session=False)


def _move_reviews(session, from_id, to_id):
    """Someone who reviewed both copies keeps the newer one."""
    from . import db
    uuid = calibre_db.session.query(db.Books.uuid).filter(db.Books.id == to_id).scalar()
    kept = {row.user_id: row for row in session.query(ub.ReaderReview).filter(ub.ReaderReview.book_id == to_id)}
    for row in session.query(ub.ReaderReview).filter(ub.ReaderReview.book_id == from_id).all():
        other = kept.get(row.user_id)
        if other is not None and other.book_uuid == uuid and other.updated >= row.updated:
            continue
        if other is not None:
            session.delete(other)
            session.flush()
        row.book_id, row.book_uuid = to_id, uuid


def _move_rest(session, from_id, to_id):
    have = {row.user_id for row in session.query(ub.Downloads).filter(ub.Downloads.book_id == to_id)}
    for row in session.query(ub.Downloads).filter(ub.Downloads.book_id == from_id).all():
        if row.user_id not in have:
            have.add(row.user_id)
            row.book_id = to_id
    blacklist = session.query(ub.HardcoverBookBlacklist)
    if not blacklist.filter_by(book_id=to_id).first():
        blacklist.filter_by(book_id=from_id).update({"book_id": to_id}, synchronize_session=False)


def _link_koreader_files(from_id, to_id):
    """KOReader knows a book by its file's fingerprint: a device that still has the deleted
    copy keeps syncing with the one that stays."""
    from .db import Data
    from .progress_syncing.document_links import linked_documents
    from .progress_syncing.models import BookFormatChecksum, KOSyncDocumentLink
    formats = {fmt.upper() for (fmt,) in calibre_db.session.query(Data.format).filter(Data.book == to_id)}
    known = {c for (c,) in calibre_db.session.query(BookFormatChecksum.checksum)
             .filter(BookFormatChecksum.book == to_id)}
    linked = set(linked_documents(from_id))  # also makes the table when it isn't there yet
    links = ub.session.query(KOSyncDocumentLink)
    links.filter(KOSyncDocumentLink.book_id == from_id).update({"book_id": to_id}, synchronize_session=False)
    for checksum, fmt in calibre_db.session.query(BookFormatChecksum.checksum, BookFormatChecksum.format)\
            .filter(BookFormatChecksum.book == from_id):
        if checksum in known | linked or links.filter(KOSyncDocumentLink.document == checksum).first():
            continue
        linked.add(checksum)
        ub.session.add(KOSyncDocumentLink(document=checksum, book_id=to_id,
                                          book_format=fmt.upper() if fmt.upper() in formats else None))
    ub.session.commit()
