# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.


from .cw_login import current_user
from sqlalchemy.sql.expression import func, true

from . import calibre_db, config, db, kobo_sync_status, libraries, logger, ub
from .services import hardcover
log = logger.create()


def next_shelf_order(shelf_id):
    """The order value a book appended to the shelf gets (one past the current maximum)."""
    max_order = ub.session.query(func.max(ub.BookShelf.order)).filter(ub.BookShelf.shelf == shelf_id).scalar()
    return (max_order or 0) + 1


def log_shelf_activity(event_type, shelf, book_id, book=None):
    """Record a SHELF_ADD / SHELF_REMOVE event in the CWA activity log; never raises."""
    try:
        from scripts.cwa_db import CWA_DB
        import json
        if book is None:
            book = calibre_db.session.query(db.Books).filter(db.Books.id == book_id).one_or_none()
        cwa_db = CWA_DB()
        cwa_db.log_activity(
            user_id=int(current_user.id),
            user_name=current_user.name,
            event_type=event_type,
            item_id=book_id,
            item_title=book.title if book else None,
            extra_data=json.dumps({'shelf_name': shelf.name})
        )
    except Exception as e:
        log.debug(f"Failed to log shelf activity: {e}")


def sync_shelf_book_to_hardcover(shelf, book):
    """Add a book put on a Kobo-synced shelf to the user's Hardcover library, if enabled."""
    if shelf.kobo_sync and config.config_hardcover_sync and bool(hardcover):
        try:
            hardcoverClient = hardcover.HardcoverClient(current_user.hardcover_token)
            # Will add the book to Hardcover if it doesn't exist,
            # and leave it alone otherwise
            # (updating status is handled in update_reading_progress
            # and the book may be blacklisted from syncing)
            if not hardcoverClient.get_user_book(book.identifiers):
                hardcoverClient.add_book(book.identifiers)
        except hardcover.MissingHardcoverToken:
            log.info(f"User {current_user.name} has no Hardcover token, cannot add to Hardcover")
        except Exception as e:
            log.debug(f"Failed to create Hardcover client for {current_user.name}: {e}")


def set_shelf_order(shelf_id, order_of):
    """Give every entry of the shelf the order `order_of(book_id)` and commit."""
    books_in_shelf = ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelf_id).order_by(
        ub.BookShelf.order.asc()).all()
    for book in books_in_shelf:
        setattr(book, 'order', order_of(book.book_id))
        # if order different from before -> shelf.last_modified = datetime.now(timezone.utc)
    ub.session.commit()


def check_shelf_edit_permissions(cur_shelf):
    if not cur_shelf.is_public and not cur_shelf.user_id == int(current_user.id):
        log.error("User {} not allowed to edit shelf: {}".format(current_user.id, cur_shelf.name))
        return False
    if cur_shelf.is_public and not current_user.role_edit_shelfs():
        log.info("User {} not allowed to edit public shelves".format(current_user.id))
        return False
    return True


def check_shelf_view_permissions(cur_shelf):
    try:
        if not ub.shows_shelf(cur_shelf, current_user):
            log.error("User is unauthorized to view shelf: {}".format(cur_shelf.name))
            return False
    except Exception as e:
        log.error(e)
    return True


def set_shelf_kobo_sync(shelf, kobo_sync):
    """Apply the Kobo sync flag when Kobo sync is enabled; re-enabling drops the shelf's archive tombstone."""
    if config.config_kobo_sync:
        shelf.kobo_sync = True if kobo_sync else False
        if shelf.kobo_sync:
            ub.session.query(ub.ShelfArchive).filter(ub.ShelfArchive.user_id == current_user.id).filter(
                ub.ShelfArchive.uuid == shelf.uuid).delete()
            ub.session_commit()


def shelf_name_is_unique(title, is_public, shelf_id=False):
    """Public shelf names are unique among public shelves, private ones per owner (the current user)."""
    if shelf_id:
        ident = ub.Shelf.id != shelf_id
    else:
        ident = true()
    if is_public == 1:
        is_shelf_name_unique = ub.session.query(ub.Shelf) \
                                   .filter((ub.Shelf.name == title) & (ub.Shelf.is_public == 1)) \
                                   .filter(ident) \
                                   .first() is None
    else:
        is_shelf_name_unique = ub.session.query(ub.Shelf) \
                                   .filter((ub.Shelf.name == title) & (ub.Shelf.is_public == 0) &
                                           (ub.Shelf.user_id == int(current_user.id))) \
                                   .filter(ident) \
                                   .first() is None
    return is_shelf_name_unique


def delete_shelf_helper(cur_shelf):
    if not cur_shelf or not check_shelf_edit_permissions(cur_shelf):
        return False
    if libraries.needs_shelf(cur_shelf.id):
        return False
    shelf_id = cur_shelf.id
    ub.session.delete(cur_shelf)
    ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelf_id).delete()
    ub.session.add(ub.ShelfArchive(uuid=cur_shelf.uuid, user_id=cur_shelf.user_id))
    kobo_sync_status.public_shelf_removed(cur_shelf)
    ub.session_commit("successfully deleted Shelf {}".format(cur_shelf.name))
    return True


