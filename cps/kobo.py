#!/usr/bin/env python
# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import base64
from datetime import datetime, timezone
from cps import cw_babel
from kobo_sync_utils import get_kobo_created_ts
import os
import re
import uuid
import zipfile
from time import gmtime, monotonic, strftime
import json
from urllib.parse import unquote

from flask import (
    Blueprint,
    request,
    make_response,
    jsonify,
    current_app,
    url_for,
    redirect,
    abort,
    Response,
    g,
)
from .cw_login import current_user
from werkzeug.datastructures import Headers
from sqlalchemy import func
from sqlalchemy.sql.expression import and_, exists, false, null, or_, true
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import aliased, joinedload
from sqlalchemy.sql import select
import requests

from . import config, logger, kobo_auth, db, calibre_db, drawn_cover, helper, shelf as shelf_lib, ub, csrf, kobo_delivery, kobo_sync_status, libraries, magic_shelf, spa
from . import isoLanguages
from .book_filter import whole_library
from .epub import get_epub_layout
from . import constants
from .constants import COVER_THUMBNAIL_SMALL, COVER_THUMBNAIL_MEDIUM, COVER_THUMBNAIL_LARGE, DEFAULT_PORT
from .kobo_cover_cache import build_cover_image_id, normalize_cover_uuid
from .helper import get_download_link
from .progress_syncing import sessions
from .services import SyncToken as SyncToken, hardcover
from .progress_syncing import web_reader
from .web import download_required
from .kobo_auth import requires_kobo_auth, get_auth_token

KOBO_FORMATS = {"KEPUB": ["KEPUB"], "EPUB": ["EPUB3", "EPUB"]}
KOBO_STOREAPI_URL = "https://storeapi.kobo.com"
KOBO_IMAGEHOST_URL = "https://cdn.kobo.com/book-images"

def _sync_item_limit():
    # Books per sync page. Slow hosts can lower it so the first page answers before the
    # Kobo's ~30 s timeout (#1640).
    try:
        return max(1, min(100, int(os.environ.get("CWA_KOBO_SYNC_ITEM_LIMIT", "100"))))
    except ValueError:
        return 100


SYNC_ITEM_LIMIT = _sync_item_limit()

kobo = Blueprint("kobo", __name__, url_prefix="/kobo/<auth_token>")
kobo_auth.disable_failed_auth_redirect_for_blueprint(kobo)
kobo_auth.register_url_value_preprocessor(kobo)

log = logger.create()


def get_store_url_for_current_request():
    # Programmatically modify the current url to point to the official Kobo store
    __, __, request_path_with_auth_token = request.full_path.rpartition("/kobo/")
    __, __, request_path = request_path_with_auth_token.rstrip("?").partition(
        "/"
    )
    return KOBO_STOREAPI_URL + "/" + request_path


CONNECTION_SPECIFIC_HEADERS = [
    "connection",
    "content-encoding",
    "content-length",
    "transfer-encoding",
]


def get_kobo_activated():
    return config.config_kobo_sync


def make_request_to_kobo_store(sync_token=None):
    outgoing_headers = Headers(request.headers)
    outgoing_headers.remove("Host")
    if sync_token:
        sync_token.set_kobo_store_header(outgoing_headers)

    store_response = requests.request(
        method=request.method,
        url=get_store_url_for_current_request(),
        headers=outgoing_headers,
        data=request.get_data(),
        allow_redirects=False,
        timeout=(2, 10)
    )
    # Not the content: the store's sign-in answers hold the account's tokens.
    log.debug("Kobo store answered %s with %d bytes", store_response.status_code, len(store_response.content))
    return store_response


def redirect_or_proxy_request():
    if config.config_kobo_proxy:
        # Proxy every method ourselves. The device turns other methods into GET on a
        # redirect, and firmware 6 stops syncing at the first store call answered with
        # a 307 (#1679). If the store can't be reached, fall back to the redirect.
        try:
            store_response = make_request_to_kobo_store()
        except requests.exceptions.RequestException as ex:
            log.debug("Kobo store request failed, redirecting instead: %s", ex)
            if request.method == "GET":
                return redirect(get_store_url_for_current_request(), 307)
            raise
        return make_proxy_response(store_response)
    else:
        return make_response(jsonify({}))


def make_proxy_response(store_response: requests.Response) -> Response:
    response_headers = store_response.headers
    for header_key in CONNECTION_SPECIFIC_HEADERS:
        response_headers.pop(header_key, default=None)

    return make_response(store_response.content, store_response.status_code, response_headers.items())


def convert_to_kobo_timestamp_string(timestamp):
    try:
        return timestamp.strftime("%Y-%m-%dT%H:%M:%SZ")
    except AttributeError as exc:
        log.debug("Timestamp not valid: {}".format(exc))
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_magic_shelf_book_ids_for_kobo(user_id):
    """Ids of the books on the magic shelves that go to this user's Kobo. Raises when they
    can't be read: the sync must not take that for empty shelves and clear the device."""
    if not config.config_kobo_sync_magic_shelves:
        return set()

    book_ids = set()
    for shelf in ub.session.query(ub.MagicShelf).filter_by(user_id=user_id, kobo_sync=True).all():
        book_ids |= magic_shelf.get_book_ids_for_magic_shelf(shelf.id)
    if book_ids:
        log.debug("Kobo Sync: magic shelf allowed books: %s", len(book_ids))
    return book_ids


def _refresh_calibre_session():
    """Start this request on a fresh read of metadata.db.

    Books added by the ingest service are committed by another process, so the
    request's session may hold a stale snapshot. Ending its transaction is enough
    to see them. A full reconnect disposed the shared engine under every other
    in-flight request and could leave the sync without a database.
    """
    try:
        calibre_db.ensure_session()
        calibre_db.session.expire_all()
        calibre_db.session.rollback()
    except Exception as e:
        log.warning("Kobo sync: session refresh failed (%s), reconnecting database", e)
        calibre_db.reconnect_db(config, ub.app_DB_path)


def _books_outside_library():
    """(ids on this device, ids on its synced shelves) that the account's library doesn't hold.

    Both empty for a library whose rules can't be applied: such an account sees no books, but a
    rule somebody can repair is no reason to clear the device.
    """
    try:
        library = libraries.kobo_filter(current_user)
    except Exception as e:
        log.error("Kobo Sync: leaving the device as it is, its library can't be applied: %s", e)
        return set(), set()
    if library is None:
        return set(), set()
    synced = {book_id for (book_id,) in ub.session.query(ub.KoboSyncedBooks.book_id)
              .filter(ub.KoboSyncedBooks.user_id == current_user.id)}
    # Without "only selected shelves" every book not on the device is sent anyway.
    shelved = (kobo_sync_status.synced_shelf_book_ids(current_user) if current_user.kobo_only_shelves_sync
               else set())
    inside = {book_id for (book_id,) in calibre_db.session.query(db.Books.id).filter(library)}
    return synced - inside, shelved - inside


@kobo.route("/v1/library/sync")
@requires_kobo_auth
# @download_required
def HandleSyncRequest():
    if not current_user.role_download():
        log.info("Users need download permissions for syncing library to Kobo reader")
        return abort(403)

    sync_token = SyncToken.SyncToken.from_headers(request.headers)
    log.info("Kobo library sync request received")
    log.debug("SyncToken: {}".format(sync_token))
    log.debug("Download link format {}".format(get_download_url_for_book('[bookid]', '[bookformat]')))
    if not current_app.wsgi_app.is_proxied:
        log.debug('Kobo: Received unproxied request, changed request port to external server port')

    resend_book_ids = kobo_delivery.undo_lost_replies(current_user.id, sync_token.reply_id)
    reply = kobo_delivery.Reply(current_user.id, sync_token.reply_id)

    had_books_created_until = datetime.min
    # if no books synced don't respect sync_token
    if not ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.user_id == current_user.id).count():
        had_books_created_until = sync_token.books_last_created
        sync_token.books_last_modified = datetime.min
        sync_token.books_last_created = datetime.min
        sync_token.reading_state_last_modified = datetime.min

    new_books_last_modified = sync_token.books_last_modified  # needed for sync selected shelfs only
    new_books_last_created = sync_token.books_last_created  # needed to distinguish between new and changed entitlement
    new_reading_state_last_modified = sync_token.reading_state_last_modified

    new_archived_last_modified = datetime.min
    sync_results = []

    _refresh_calibre_session()

    # Two-Way-Sync Deletion Logic
    magic_shelf_book_ids = set()
    more_removals = False
    outside_library, shelved_outside_library = _books_outside_library()
    kobo_sync_status.withhold_books(current_user.id, outside_library | shelved_outside_library)
    ub.session_commit()
    if current_user.kobo_only_shelves_sync or outside_library:
        shelves_known = bool(current_user.kobo_only_shelves_sync)
        if shelves_known:
            try:
                magic_shelf_book_ids = get_magic_shelf_book_ids_for_kobo(current_user.id)
            except Exception as e:
                ub.session.rollback()
                shelves_known = False
                log.error("Kobo Sync: a magic shelf can't be read, leaving the books of shelves on the device: %s", e)
        try:
            # Check all books that are on Kobo according to the database
            synced_books_query = ub.session.query(ub.KoboSyncedBooks.book_id).filter(ub.KoboSyncedBooks.user_id == current_user.id)
            synced_book_ids = {item.book_id for item in synced_books_query}

            # Spot the difference: books that need to be deleted
            books_to_delete_ids = set(outside_library)
            if shelves_known:
                # Check all books currently on a Kobo Sync shelf
                # (own shelves, plus other people's public shelves when the user opted in)
                allowed_book_ids = kobo_sync_status.synced_shelf_book_ids(current_user)
                if magic_shelf_book_ids:
                    allowed_book_ids |= magic_shelf_book_ids
                books_to_delete_ids |= synced_book_ids - allowed_book_ids

            if books_to_delete_ids:
                log.info(f"Kobo Sync: Found {len(books_to_delete_ids)} books to remove from device for user {current_user.name}")
                # A page at a time, like the books that are sent: after a switch to "only
                # selected shelves" this can be most of the library, and the device gives up
                # on a reply after about 30 seconds.
                more_removals = len(books_to_delete_ids) > SYNC_ITEM_LIMIT
                removed_now = sorted(books_to_delete_ids)[:SYNC_ITEM_LIMIT]
                removals = []

                # Go through the “To be deleted” list
                for book_id in removed_now:
                    with whole_library():  # taking a book off the device works for hidden ones too
                        book = calibre_db.get_book(book_id)
                    if book:
                        # Create a “Remove” command for the Kobo
                        entitlement = {
                            "BookEntitlement": create_book_entitlement(book, archived=True),
                            "BookMetadata": get_metadata(book),
                        }
                        removals.append({"ChangedEntitlement": entitlement})
                        reply.add(book, kobo_delivery.REMOVED)

                ub.session.query(ub.KoboSyncedBooks).filter(
                    ub.KoboSyncedBooks.user_id == current_user.id,
                    ub.KoboSyncedBooks.book_id.in_(removed_now)
                ).delete(synchronize_session=False)
                ub.session_commit()
                sync_results.extend(removals)

        except Exception as e:
            more_removals = False
            log.error(f"Kobo Sync: Error during deletion logic: {e}")
            ub.session.rollback()

    only_kobo_shelves = current_user.kobo_only_shelves_sync
    # Books that were outside the library at an earlier sync: neither their date nor their
    # place on a shelf changes when they are back in it.
    withheld_book_ids = kobo_sync_status.withheld_books(current_user.id) - outside_library - shelved_outside_library
    resend_shelves_of = set(outside_library)  # the device's collections still count these

    log.debug("Kobo Sync: books last modified: {}".format(sync_token.books_last_modified))

    # A book deleted and put back by an older version can have two states. The first is the one
    # that is kept up to date (see ub.kobo_state_for); both would send the book twice.
    # Not an in_() with the first ids: SQLite goes through all of them again for every book.
    earlier = aliased(ub.KoboReadingState)
    first_state = ~exists().where(earlier.user_id == ub.KoboReadingState.user_id,
                                  earlier.book_id == ub.KoboReadingState.book_id,
                                  earlier.id < ub.KoboReadingState.id).correlate(ub.KoboReadingState)
    rstate_join = and_(
        db.Books.id == ub.KoboReadingState.book_id,
        ub.KoboReadingState.user_id == current_user.id,
        first_state,
    )
    not_synced = db.Books.id.notin_(calibre_db.session.query(ub.KoboSyncedBooks.book_id)
                                    .filter(ub.KoboSyncedBooks.user_id == current_user.id,
                                            ub.KoboSyncedBooks.resend == false()))
    on_device = {book_id for (book_id,) in ub.session.query(ub.KoboSyncedBooks.book_id)
                 .filter(ub.KoboSyncedBooks.user_id == current_user.id)}
    if resend_book_ids:
        not_synced = or_(not_synced, db.ids_in(db.Books.id, resend_book_ids))
    # Any rather than a join: a book with both formats, or on two shelves, is one row, or a
    # page would hold fewer books than it has room for and look like the last one.
    has_kobo_format = db.Books.data.any(db.Data.format.in_(KOBO_FORMATS))
    date_added = null()
    if only_kobo_shelves:
        # Every book of the synced shelves that isn't on the device, whatever its dates: a shelf
        # can be ticked long after its books were shelved, and books can share a last_modified.
        on_shelf = and_(ub.BookShelf.book_id == db.Books.id, ub.BookShelf.shelf == ub.Shelf.id,
                        kobo_sync_status.synced_shelf_filter(current_user))
        date_added = (select(func.max(ub.BookShelf.date_added)).where(on_shelf)
                      .correlate(db.Books).scalar_subquery())
        shelved = db.Books.id.in_(select(ub.BookShelf.book_id).join(ub.Shelf, ub.Shelf.id == ub.BookShelf.shelf)
                                  .where(kobo_sync_status.synced_shelf_filter(current_user)))
        if magic_shelf_book_ids:
            shelved = or_(shelved, db.ids_in(db.Books.id, magic_shelf_book_ids))
    changed_entries = calibre_db.session.query(db.Books,
                                               ub.ArchivedBook.last_modified,
                                               date_added.label("date_added"),
                                               ub.ArchivedBook.is_archived,
                                               ub.KoboReadingState)
    changed_entries = (changed_entries
                       .outerjoin(ub.ArchivedBook, and_(db.Books.id == ub.ArchivedBook.book_id,
                                                        ub.ArchivedBook.user_id == current_user.id))
                       .outerjoin(ub.KoboReadingState, rstate_join)
                       .filter(not_synced)
                       .filter(has_kobo_format)
                       .filter(calibre_db.common_filters(allow_show_archived=True))
                       .filter(shelved if only_kobo_shelves else true())
                       .order_by(db.Books.last_modified)
                       .order_by(db.Books.id)
                       .options(joinedload(db.Books.authors),
                                joinedload(db.Books.publishers),
                                joinedload(db.Books.series),
                                joinedload(db.Books.languages),
                                joinedload(db.Books.comments),
                                joinedload(db.Books.data)))
    # Each run of this query scans the library (#1112): it used to run three times
    # here (a debug count, a debug len() and the loop) and once more for the count
    # below. Fetch the page once.
    reading_states_in_new_entitlements = []
    device_changes_until = sync_token.books_last_modified
    books = changed_entries.limit(SYNC_ITEM_LIMIT).all()
    log.debug("Kobo Sync: selected to sync: %d", len(books))
    for book in books:
        formats = [data.format for data in book.Books.data]

        returning = book.Books.id in withheld_book_ids
        kobo_reading_state = book.KoboReadingState  # None when no record exists yet
        entitlement = {
            "BookEntitlement": create_book_entitlement(book.Books, archived=(book.is_archived==True)),
            "BookMetadata": get_metadata(book.Books),
        }

        ts_created = get_kobo_created_ts(book)
        # Not on the device and not changed since its last sync: the device never had it (its
        # shelf was only now ticked, or the whole library only now chosen) or dropped it.
        unchanged = book.Books.last_modified.replace(tzinfo=None) <= device_changes_until
        is_new = book.Books.id not in on_device and (
            ts_created > sync_token.books_last_created
            or ((returning or unchanged) and not book.is_archived))

        # Checked on a Libra Colour, firmware 4.46: an entitlement for a book the device has makes it
        # drop the downloaded file and ignore the metadata, so an edited title or cover never showed.
        if book.Books.id in on_device and not returning and not book.is_archived:
            sync_results.append({"ChangedProductMetadata": {"BookMetadata": entitlement["BookMetadata"]}})
            reply.add(book.Books, kobo_delivery.CHANGED)
            new_books_last_modified = max(book.Books.last_modified.replace(tzinfo=None), new_books_last_modified)
            new_books_last_created = max(ts_created, new_books_last_created)
            kobo_sync_status.add_synced_books(book.Books.id)
            continue  # its reading state follows below, when that changed

        # A new book comes with its place, however old: a device skips the state of a book it
        # doesn't have yet, and the sync token may be past it once the book arrives.
        if (kobo_reading_state is not None
                and (is_new or returning
                     or kobo_reading_state.last_modified > sync_token.reading_state_last_modified)):
            entitlement["ReadingState"] = get_kobo_reading_state_response(book.Books, kobo_reading_state)
            new_reading_state_last_modified = max(new_reading_state_last_modified, kobo_reading_state.last_modified)
            reading_states_in_new_entitlements.append(book.Books.id)

        if is_new:
            sync_results.append({"NewEntitlement": entitlement})
            reply.add(book.Books, kobo_delivery.CHANGED if book.is_archived else kobo_delivery.NEW,
                      had_before=ts_created <= had_books_created_until)
        else:
            sync_results.append({"ChangedEntitlement": entitlement})
            reply.add(book.Books, kobo_delivery.CHANGED)
            if book.is_archived:
                kobo_delivery.off_device(current_user.id, book.Books.id)

        new_books_last_modified = max(
            book.Books.last_modified.replace(tzinfo=None), new_books_last_modified
        )

        new_books_last_created = max(ts_created, new_books_last_created)
        kobo_sync_status.add_synced_books(book.Books.id)
        if returning:
            resend_shelves_of.add(book.Books.id)
            kobo_sync_status.forget_withheld_book(current_user.id, book.Books.id)

    max_change = changed_entries.filter(ub.ArchivedBook.is_archived)\
        .filter(ub.ArchivedBook.user_id == current_user.id) \
        .order_by(func.datetime(ub.ArchivedBook.last_modified).desc()).first()

    max_change = max_change.last_modified if max_change else new_archived_last_modified

    new_archived_last_modified = max(new_archived_last_modified, max_change)

    # A full page means there may be more; the next request finds out (at worst it
    # returns nothing). Counting the rest ran the whole query again.
    cont_sync = more_removals or len(books) >= SYNC_ITEM_LIMIT
    log.debug("Kobo Sync: more books to sync: %s", cont_sync)
    # generate reading state data
    changed_reading_states = ub.session.query(ub.KoboReadingState)

    log.debug("Kobo Sync: rstate last modified: {}".format(sync_token.reading_state_last_modified))
    changed_reading_states = changed_reading_states.filter(
        ub.KoboReadingState.last_modified > sync_token.reading_state_last_modified)
    if only_kobo_shelves:
        shelved = ub.KoboReadingState.book_id.in_(
            select(ub.BookShelf.book_id).join(ub.Shelf, ub.Shelf.id == ub.BookShelf.shelf)
            .where(kobo_sync_status.synced_shelf_filter(current_user)))
        if magic_shelf_book_ids:
            shelved = or_(shelved, db.ids_in(ub.KoboReadingState.book_id, magic_shelf_book_ids))
        changed_reading_states = changed_reading_states.filter(shelved)

    changed_reading_states = changed_reading_states.filter(
        and_(ub.KoboReadingState.user_id == current_user.id,
             first_state,
             ub.KoboReadingState.book_id.notin_(reading_states_in_new_entitlements)))\
        .order_by(ub.KoboReadingState.last_modified)
    changed_states = changed_reading_states.limit(SYNC_ITEM_LIMIT + 1).all()
    log.debug("Kobo Sync: changed states: %d", len(changed_states))
    if len(changed_states) > SYNC_ITEM_LIMIT:
        cont_sync = True
        # The next page asks for states later than the last one here: take all of its moment
        # along, and don't let the states sent with books move the token past the rest.
        last = changed_states[SYNC_ITEM_LIMIT - 1].last_modified
        changed_states = [state for state in changed_states[:SYNC_ITEM_LIMIT] if state.last_modified != last]
        changed_states += changed_reading_states.filter(ub.KoboReadingState.last_modified == last).all()
        new_reading_state_last_modified = last
    for kobo_reading_state in changed_states:
        # Hidden books as well as deleted ones move the sync token on: a page of states that
        # doesn't would be asked for forever.
        new_reading_state_last_modified = max(new_reading_state_last_modified, kobo_reading_state.last_modified)
        with whole_library():
            book = calibre_db.session.query(db.Books).filter(db.Books.id == kobo_reading_state.book_id).one_or_none()
        if book:
            sync_results.append({
                "ChangedReadingState": {
                    "ReadingState": get_kobo_reading_state_response(book, kobo_reading_state)
                }
            })

    tags_known_until = sync_token.tags_last_modified  # sync_shelves moves it on
    sync_shelves(sync_token, sync_results, only_kobo_shelves, resend_shelves_of)

    # Add magic shelves as collections
    if config.config_kobo_sync_magic_shelves:

        for shelf in ub.session.query(ub.MagicShelf)\
            .filter_by(user_id=current_user.id, kobo_sync=False)\
            .all():

            sync_results.append({
                "DeletedTag": {
                    "Tag": {
                        "Id": shelf.uuid,
                        "LastModified": convert_to_kobo_timestamp_string(shelf.last_modified)
                    }
                }
            })

        magic_shelves = ub.session.query(ub.MagicShelf)\
            .filter_by(user_id=current_user.id, kobo_sync=True)\
            .all()

        new_tags_last_modified = sync_token.tags_last_modified
            
        for shelf in magic_shelves:
            books, _ = magic_shelf.get_books_for_magic_shelf(
                shelf.id, page=1, page_size=1000
            )

            new_tags_last_modified = max(shelf.last_modified, new_tags_last_modified)

            tag = create_kobo_tag_magic(shelf, books)
            if not tag:
                continue

            if shelf.created > tags_known_until:
                log.debug("Syncing new magic shelf %s to Kobo device", shelf.name)
                sync_results.append({
                    "NewTag": tag
                })
            else:
                log.debug("Syncing changed magic shelf %s to Kobo device", shelf.name)
                sync_results.append({
                    "ChangedTag": tag
                })

        sync_token.tags_last_modified = new_tags_last_modified

    # update last created timestamp to distinguish between new and changed entitlements
    if not cont_sync:
        sync_token.books_last_created = new_books_last_created
    sync_token.books_last_modified = new_books_last_modified
    sync_token.archive_last_modified = new_archived_last_modified
    sync_token.reading_state_last_modified = new_reading_state_last_modified
    sync_token.reply_id = reply.finish(cont_sync)
    ub.session_commit()

    return generate_sync_response(sync_token, sync_results, cont_sync)


def generate_sync_response(sync_token, sync_results, set_cont=False):
    extra_headers = {}
    if config.config_kobo_proxy and not set_cont:
        # Merge in sync results from the official Kobo store.
        try:
            store_response = make_request_to_kobo_store(sync_token)

            store_sync_results = store_response.json()
            sync_results += store_sync_results
            sync_token.merge_from_store_response(store_response)
            extra_headers["x-kobo-sync"] = store_response.headers.get("x-kobo-sync")
            extra_headers["x-kobo-sync-mode"] = store_response.headers.get("x-kobo-sync-mode")
            extra_headers["x-kobo-recent-reads"] = store_response.headers.get("x-kobo-recent-reads")

        except Exception as ex:
            log.error_or_exception("Failed to receive or parse response from Kobo's sync endpoint: {}".format(ex))
    if set_cont:
        extra_headers["x-kobo-sync"] = "continue"
    sync_token.to_headers(extra_headers)

    # Track Kobo sync activity
    try:
        from scripts.cwa_db import CWA_DB
        import json as json_lib
        cwa_db = CWA_DB()
        cwa_db.log_activity(
            user_id=int(current_user.id),
            user_name=current_user.name,
            event_type='KOBO_SYNC',
            extra_data=json_lib.dumps({
                'books_synced': len(sync_results),
                'endpoint': '/v1/library/sync'
            })
        )
    except Exception as e:
        log.debug(f"Failed to log Kobo sync activity: {e}")

    # log.debug("Kobo Sync Content: {}".format(sync_results))
    # jsonify decodes the unicode string different to what kobo expects
    response = make_response(json.dumps(sync_results), extra_headers)
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    return response


@kobo.route("/v1/library/<book_uuid>/metadata")
@requires_kobo_auth
@download_required
def HandleMetadataRequest(book_uuid):
    if not current_app.wsgi_app.is_proxied:
        log.debug('Kobo: Received unproxied request, changed request port to external server port')
    log.info("Kobo library metadata request received for book %s" % book_uuid)
    kobo_delivery.asked_for(current_user.id, book_uuid)
    book = calibre_db.get_book_by_uuid(book_uuid)
    book = helper.get_accessible_book(book.id) if book else None
    if not book or not book.data:
        log.info("Book %s not found in database", book_uuid)
        return redirect_or_proxy_request()

    metadata = get_metadata(book)
    response = make_response(json.dumps([metadata], ensure_ascii=False))
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    return response


def get_download_url_for_book(book_id, book_format):
    if not current_app.wsgi_app.is_proxied:
        if ':' in request.host and not request.host.endswith(']'):
            host = "".join(request.host.split(':')[:-1])
        else:
            host = request.host

        return "{url_scheme}://{url_base}:{url_port}/kobo/{auth_token}/download/{book_id}/{book_format}".format(
            url_scheme=request.scheme,
            url_base=host,
            url_port=config.config_external_port or DEFAULT_PORT,
            auth_token=get_auth_token(),
            book_id=book_id,
            book_format=book_format.lower()
        )
    return url_for(
        "kobo.download_book",
        auth_token=kobo_auth.get_auth_token(),
        book_id=book_id,
        book_format=book_format.lower(),
        _external=True,
    )


def create_book_entitlement(book, archived):
    book_uuid = str(book.uuid)
    return {
        "Accessibility": "Full",
        "ActivePeriod": {"From": convert_to_kobo_timestamp_string(datetime.now(timezone.utc))},
        "Created": convert_to_kobo_timestamp_string(book.timestamp),
        "CrossRevisionId": book_uuid,
        "Id": book_uuid,
        "IsRemoved": archived,
        "IsHiddenFromArchive": False,
        "IsLocked": False,
        "LastModified": convert_to_kobo_timestamp_string(book.last_modified),
        "OriginCategory": "Imported",
        "RevisionId": book_uuid,
        "Status": "Active",
    }


def current_time():
    return strftime("%Y-%m-%dT%H:%M:%SZ", gmtime())


def get_description(book):
    if not book.comments:
        return None
    text = book.comments[0].text
    # Kobo shows the raw newlines in the HTML (calibre desktop adds them) as blank lines.
    # In HTML they are just whitespace, so collapse them (from PR #1381).
    return re.sub(r"\s*[\r\n]+\s*", " ", text).strip() if text else text


def get_author(book):
    if not book.authors:
        return {"Contributors": None}
    author_list = []
    autor_roles = []
    for author in db._ordered_authors(book):
        name = author.name.replace("|", ",")
        autor_roles.append({"Name": name})
        author_list.append(name)
    return {"ContributorRoles": autor_roles, "Contributors": author_list}


def get_publisher(book):
    if not book.publishers:
        return None
    return book.publishers[0].name


def get_series(book):
    if not book.series:
        return None
    return book.series[0].name


def get_subtitle(book):
    if not config.config_kobo_subtitle_cc:
        return ""
    # None when the column was deleted in calibre but its id is still in the settings
    subtitleColumn = getattr(book, f'custom_column_{config.config_kobo_subtitle_cc}', None)
    if not subtitleColumn:
        return ""
    return (
        f"{config.config_kobo_subtitle_prefix or ''} "
        f"{subtitleColumn[0].value} "
        f"{config.config_kobo_subtitle_suffix or ''}"
    ).strip()


def get_seriesindex(book):
    return book.series_index if isinstance(book.series_index, float) else 1


def get_language(book):
    if not book.languages:
        return 'en'
    return isoLanguages.get(part3=book.languages[0].lang_code).part1


def _normalize_cover_uuid(image_id):
    return normalize_cover_uuid(image_id)


def _get_cover_image_id(book):
    base_id = str(book.uuid)
    try:
        if not book.has_cover:
            # The drawn cover: a new title or author, or a real cover, gives a new id
            return f"{base_id}-{drawn_cover.cover_version(*drawn_cover.book_text(book))}"
        cover_path = None
        if not config.config_use_google_drive:
            cover_path = os.path.join(config.get_book_path(), book.path, "cover.jpg")
        return build_cover_image_id(
            base_id,
            use_google_drive=config.config_use_google_drive,
            last_modified=book.last_modified,
            cover_path=cover_path,
        )
    except Exception as exc:
        log.debug("Kobo Sync: failed to build cover image id for book %s: %s", book.id, exc)
        return base_id


def get_metadata(book):
    download_urls = []

    kepub_data = next((d for d in book.data if d.format == 'KEPUB'), None)
    epub_data  = next((d for d in book.data if d.format == 'EPUB'),  None)

    if kepub_data:
        book_data, dl_format, published_format = kepub_data, 'kepub', 'KEPUB'
    elif epub_data and helper.kepub_available():
        book_data, dl_format, published_format = epub_data, 'kepub', 'KEPUB'
    elif epub_data:
        book_data, dl_format, published_format = epub_data, 'epub', 'EPUB3'
    else:
        book_data = None

    if book_data:
        try:
            if get_epub_layout(book, book_data) == 'pre-paginated':
                published_format = 'EPUB3FL'
        except (zipfile.BadZipfile, FileNotFoundError) as e:
            log.error(e)
        download_urls.append({
            "Format": published_format,
            "Size": book_data.uncompressed_size,
            "Url": get_download_url_for_book(book.id, dl_format),
            "Platform": "Generic",
            "DrmType": "None",
        })

    book_uuid = book.uuid
    book_isbn = None
    book_pages = None
    book_words = None
    for i in book.identifiers:
        if i.format_type() == "ISBN":
            book_isbn = i.val
    # A book with no value in the column has an empty list there
    if config.config_kobo_pages_cc:
        pages_values = getattr(book, "custom_column_"+str(config.config_kobo_pages_cc), None)
        if pages_values:
            book_pages = pages_values[0].value
    if config.config_kobo_words_cc:
        words_values = getattr(book, "custom_column_"+str(config.config_kobo_words_cc), None)
        if words_values:
            book_words = words_values[0].value
    cover_image_id = _get_cover_image_id(book)
    if cover_image_id != str(book_uuid):
        log.debug("Kobo Sync: cache-busting cover id for book %s: %s", book.id, cover_image_id)

    subtitle = get_subtitle(book)

    metadata = {
        "Categories": ["00000000-0000-0000-0000-000000000001", ],
        # "Contributors": get_author(book),
        "CoverImageId": cover_image_id,
        "CrossRevisionId": book_uuid,
        "CurrentDisplayPrice": {"CurrencyCode": "USD", "TotalAmount": 0},
        "CurrentLoveDisplayPrice": {"TotalAmount": 0},
        "Description": get_description(book),
        "DownloadUrls": download_urls,
        "EntitlementId": book_uuid,
        "ExternalIds": [],
        "Genre": "00000000-0000-0000-0000-000000000001",
        "IsEligibleForKoboLove": False,
        "IsInternetArchive": False,
        "IsPreOrder": False,
        "IsSocialEnabled": True,
        "Language": get_language(book),
        "PhoneticPronunciations": {},
        "PublicationDate": convert_to_kobo_timestamp_string(book.pubdate),
        "Publisher": {"Imprint": "", "Name": get_publisher(book), },
        "RevisionId": book_uuid,
        "Title": book.title,
        "Subtitle": subtitle,
        "WorkId": book_uuid,
        "ISBN": book_isbn,
        "StorePages" : book_pages,
        "StoreWordCount" : book_words,
    }
    metadata.update(get_author(book))

    series_name = get_series(book)
    if series_name:
        name = series_name
        try:
            metadata["Series"] = {
                "Name": series_name,
                "Number": get_seriesindex(book),        # ToDo Check int() ?
                "NumberFloat": float(get_seriesindex(book)),
                # Get a deterministic id based on the series name.
                "Id": str(uuid.uuid3(uuid.NAMESPACE_DNS, name)),
            }
        except Exception as e:
            print(e)
    return metadata


@csrf.exempt
@kobo.route("/v1/library/tags", methods=["POST", "DELETE"])
@requires_kobo_auth
# Creates a Shelf with the given items, and returns the shelf's uuid.
def HandleTagCreate():
    # catch delete requests, otherwise they are handled in the book delete handler
    if request.method == "DELETE":
        abort(405)
    name, items = None, None
    try:
        shelf_request = request.json
        name = shelf_request["Name"]
        items = shelf_request["Items"]
        if not name:
            raise TypeError
    except (KeyError, TypeError):
        log.debug("Received malformed v1/library/tags request.")
        abort(400, description="Malformed tags POST request. Data has empty 'Name', missing 'Name' or 'Items' field")

    # A user can have a private and a public shelf of one name: the private one is taken.
    shelf = (ub.session.query(ub.Shelf).filter(ub.Shelf.name == name, ub.Shelf.user_id == current_user.id)
             .order_by(ub.Shelf.is_public, ub.Shelf.id).first())
    if shelf and not shelf_lib.check_shelf_edit_permissions(shelf):
        abort(401, description="User is unauthaurized to create shelf.")

    if not shelf:
        shelf = ub.Shelf(user_id=current_user.id, name=name, uuid=str(uuid.uuid4()))
        ub.session.add(shelf)
    # A collection made on the device is meant to live there: mark its shelf for Kobo sync,
    # or in shelf-only mode the next sync would delete the collection again.
    if not shelf.kobo_sync:
        shelf.kobo_sync = True
        log.info("Kobo created collection %r; shelf set to sync to Kobo", name)

    items_unknown_to_calibre = add_items_to_shelf(items, shelf)
    if items_unknown_to_calibre:
        log.debug("Received request to add unknown books to a collection. Silently ignoring items.")
    ub.session_commit()
    return make_response(jsonify(str(shelf.uuid)), 201)


def _shelf_for_tag(tag_id):
    """The shelf behind a Kobo collection: one of the user's own, or a public shelf the
    user receives through public shelf sync. Edits to a public shelf still need the
    "Edit public shelves" role (check_shelf_edit_permissions)."""
    shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.uuid == tag_id).one_or_none()
    if not shelf:
        return None
    if shelf.user_id == current_user.id:
        return shelf
    if shelf.is_public and shelf.kobo_sync and current_user.kobo_sync_public_shelves and not current_user.limited():
        return shelf
    return None


@csrf.exempt
@kobo.route("/v1/library/tags/<tag_id>", methods=["DELETE", "PUT"])
@requires_kobo_auth
def HandleTagUpdate(tag_id):
    shelf = _shelf_for_tag(tag_id)
    if not shelf:
        log.debug("Received Kobo tag update request on a collection unknown to CalibreWeb")
        if config.config_kobo_proxy:
            return redirect_or_proxy_request()
        else:
            abort(404, description="Collection isn't known to CalibreWeb")

    if request.method == "DELETE":
        if shelf.user_id != current_user.id:
            # Deleting someone else's public shelf on the device only takes it off this
            # device; the shelf stays for everyone else. Readers who want it back turn
            # public shelf sync off and on again.
            log.info("Kobo: %s removed public shelf %s from their device", current_user.name, shelf.id)
            return make_response(' ', 200)
        if not shelf_lib.delete_shelf_helper(shelf):
            abort(401, description="Error deleting Shelf")
    else:
        if not shelf_lib.check_shelf_edit_permissions(shelf):
            abort(401, description="User is unauthaurized to edit shelf.")
        name = None
        try:
            shelf_request = request.json
            name = shelf_request["Name"]
        except (KeyError, TypeError):
            log.debug("Received malformed v1/library/tags rename request.")
            abort(400, description="Malformed tags POST request. Data is missing 'Name' field")

        shelf.name = name
        ub.session.merge(shelf)
        ub.session_commit()
    return make_response(' ', 200)


# Adds items to the given shelf.
def add_items_to_shelf(items, shelf):
    book_ids_already_in_shelf = set([book_shelf.book_id for book_shelf in shelf.books])
    items_unknown_to_calibre = []
    for item in items:
        try:
            if item["Type"] != "ProductRevisionTagItem":
                items_unknown_to_calibre.append(item)
                continue

            book = calibre_db.get_book_by_uuid(item["RevisionId"])
            if not book:
                items_unknown_to_calibre.append(item)
                continue

            book_id = book.id
            if book_id not in book_ids_already_in_shelf:
                shelf.books.append(ub.BookShelf(book_id=book_id))
        except KeyError:
            items_unknown_to_calibre.append(item)
    return items_unknown_to_calibre


@csrf.exempt
@kobo.route("/v1/library/tags/<tag_id>/items", methods=["POST"])
@requires_kobo_auth
def HandleTagAddItem(tag_id):
    items = None
    try:
        tag_request = request.json
        items = tag_request["Items"]
    except (KeyError, TypeError):
        log.debug("Received malformed v1/library/tags/<tag_id>/items/delete request.")
        abort(400, description="Malformed tags POST request. Data is missing 'Items' field")

    shelf = _shelf_for_tag(tag_id)
    if not shelf:
        log.debug("Received Kobo request on a collection unknown to CalibreWeb")
        abort(404, description="Collection isn't known to CalibreWeb")

    if not shelf_lib.check_shelf_edit_permissions(shelf):
        abort(401, description="User is unauthaurized to edit shelf.")

    before = {book_shelf.book_id for book_shelf in shelf.books}
    items_unknown_to_calibre = add_items_to_shelf(items, shelf)
    if items_unknown_to_calibre:
        log.debug("Received request to add an unknown book to a collection. Silently ignoring item.")

    ub.session.merge(shelf)
    ub.session_commit()
    added = sorted({book_shelf.book_id for book_shelf in shelf.books} - before)
    if added:
        log.info("Kobo added book(s) %s to shelf %s (collection on the device)", added, shelf.id)
    return make_response('', 201)


@csrf.exempt
@kobo.route("/v1/library/tags/<tag_id>/items/delete", methods=["POST"])
@requires_kobo_auth
def HandleTagRemoveItem(tag_id):
    items = None
    try:
        tag_request = request.json
        items = tag_request["Items"]
    except (KeyError, TypeError):
        log.debug("Received malformed v1/library/tags/<tag_id>/items/delete request.")
        abort(400, description="Malformed tags POST request. Data is missing 'Items' field")

    shelf = _shelf_for_tag(tag_id)
    if not shelf:
        log.debug(
            "Received a request to remove an item from a Collection unknown to CalibreWeb.")
        abort(404, description="Collection isn't known to CalibreWeb")

    if not shelf_lib.check_shelf_edit_permissions(shelf):
        abort(401, description="User is unauthaurized to edit shelf.")

    items_unknown_to_calibre = []
    removed = []
    for item in items:
        try:
            if item["Type"] != "ProductRevisionTagItem":
                items_unknown_to_calibre.append(item)
                continue

            book = calibre_db.get_book_by_uuid(item["RevisionId"])
            if not book:
                items_unknown_to_calibre.append(item)
                continue

            if shelf.books.filter(ub.BookShelf.book_id == book.id).delete():
                removed.append(book.id)
        except KeyError:
            items_unknown_to_calibre.append(item)
    if removed:
        # A bulk delete skips the onupdate hook, so stamp the shelf by hand: without it the
        # shelf never looks changed to other syncs and the change goes unnoticed.
        shelf.last_modified = datetime.now(timezone.utc)
        log.info("Kobo removed book(s) %s from shelf %s (collection on the device)", removed, shelf.id)
    ub.session_commit()

    if items_unknown_to_calibre:
        log.debug("Received request to remove an unknown book to a collecition. Silently ignoring item.")

    return make_response('', 200)


# Add new, changed, or deleted shelves to the sync_results.
# Other people's public shelves are included when the user opted in to them
# (User.kobo_sync_public_shelves) and the owner marked the shelf for Kobo sync.
def sync_shelves(sync_token, sync_results, only_kobo_shelves=False, resend_shelves_of=()):
    """resend_shelves_of: ids of books whose shelves are sent although the shelves didn't change."""
    new_tags_last_modified = sync_token.tags_last_modified
    # transmit all archived shelfs independent of last sync (why should this matter?)
    for shelf in ub.session.query(ub.ShelfArchive).filter(ub.ShelfArchive.user_id == current_user.id):
        new_tags_last_modified = max(shelf.last_modified, new_tags_last_modified)
        sync_results.append({
            "DeletedTag": {
                "Tag": {
                    "Id": shelf.uuid,
                    "LastModified": convert_to_kobo_timestamp_string(shelf.last_modified)
                }
            }
        })
        ub.session.delete(shelf)
        ub.session_commit()

    if only_kobo_shelves:
        for shelf in ub.session.query(ub.Shelf).filter(
            func.datetime(ub.Shelf.last_modified) > sync_token.tags_last_modified,
            ub.Shelf.user_id == current_user.id,
            ub.Shelf.kobo_sync == False
        ):
            sync_results.append({
                "DeletedTag": {
                    "Tag": {
                        "Id": shelf.uuid,
                        "LastModified": convert_to_kobo_timestamp_string(shelf.last_modified)
                    }
                }
            })
    # Own shelves (all of them, or only the synced ones), plus other people's public shelves
    # marked for Kobo sync when the user opted in. Public shelves that stop syncing reach the
    # device through the shelf archive (kobo_sync_status.public_shelf_sync_changed).
    shelf_filter = kobo_sync_status.synced_shelf_filter(current_user, require_kobo_sync=bool(only_kobo_shelves))

    shelflist = ub.session.query(ub.Shelf).outerjoin(ub.BookShelf).filter(
        or_(func.datetime(ub.Shelf.last_modified) > sync_token.tags_last_modified,
            func.datetime(ub.BookShelf.date_added) > sync_token.tags_last_modified,
            db.ids_in(ub.BookShelf.book_id, resend_shelves_of) if resend_shelves_of else False),
        shelf_filter
    ).distinct().order_by(func.datetime(ub.Shelf.last_modified).asc())

    for shelf in shelflist:
        if not shelf_lib.check_shelf_view_permissions(shelf):
            continue

        new_tags_last_modified = max(shelf.last_modified, new_tags_last_modified)

        tag = create_kobo_tag(shelf)
        if not tag:
            continue

        if shelf.created > sync_token.tags_last_modified:
            sync_results.append({
                "NewTag": tag
            })
        else:
            sync_results.append({
                "ChangedTag": tag
            })
    sync_token.tags_last_modified = new_tags_last_modified
    ub.session_commit()


# Creates a Kobo "Tag" object from a ub.Shelf object
def create_kobo_tag(shelf):
    tag = {
        "Created": convert_to_kobo_timestamp_string(shelf.created),
        "Id": shelf.uuid,
        "Items": [],
        "LastModified": convert_to_kobo_timestamp_string(shelf.last_modified),
        "Name": shelf.name,
        "Type": "UserTag"
    }
    book_ids = [book_shelf.book_id for book_shelf in shelf.books]
    uuids = calibre_db.session.query(db.Books.id, db.Books.uuid).filter(db.ids_in(db.Books.id, book_ids))
    if shelf.user_id != current_user.id:
        # Someone else's public shelf may hold books this user's restrictions hide.
        uuids = uuids.filter(calibre_db.common_filters(allow_show_archived=True))
    uuids = dict(row._tuple() for row in uuids)
    for book_id in book_ids:
        if book_id not in uuids:
            log.info("Book (id: %s) on shelf (id: %s) not found in book database", book_id, shelf.id)
            continue
        tag["Items"].append(
            {
                "RevisionId": uuids[book_id],
                "Type": "ProductRevisionTagItem"
            }
        )
    return {"Tag": tag}

# Creates a Kobo "Tag" object from a ub.MagicShelf object
def create_kobo_tag_magic(shelf, books):
    tag = {
        "Created": convert_to_kobo_timestamp_string(shelf.created),
        "Id": shelf.uuid,
        "Items": [],
        "LastModified": convert_to_kobo_timestamp_string(shelf.last_modified),
        "Name": shelf.name,
        "Type": "UserTag"
    }
    for book in books:
        tag["Items"].append(
            {
                "RevisionId": book.uuid,
                "Type": "ProductRevisionTagItem"
            }
        )
    return {"Tag": tag}


@csrf.exempt
@kobo.route("/v1/library/<book_uuid>/state", methods=["GET", "PUT"])
@requires_kobo_auth
def HandleStateRequest(book_uuid):
    # The device already has the book, so this works after it was hidden from the user too.
    with whole_library():
        book = calibre_db.get_book_by_uuid(book_uuid)
    if not book or not book.data:
        log.info("Book %s not found in database", book_uuid)
        return redirect_or_proxy_request()

    kobo_delivery.asked_for(current_user.id, book_uuid)
    kobo_reading_state = get_or_create_reading_state(book.id)

    if request.method == "GET":
        return jsonify([get_kobo_reading_state_response(book, kobo_reading_state)])
    else:
        update_results_response = {"EntitlementId": book_uuid}
        kobo_minutes = None

        try:
            request_data = request.json
            request_reading_state = request_data["ReadingStates"][0]

            # The Kobo leaves out what it has no value for: a book marked as finished on the
            # device and never opened has a status but no place.
            request_bookmark = request_reading_state.get("CurrentBookmark")
            if request_bookmark and _opened_at_the_cover(kobo_reading_state.current_bookmark, request_bookmark):
                log.debug("Kobo opened book %s at its start for want of a place: %s %% stays", book.id,
                          kobo_reading_state.current_bookmark.progress_percent)
                request_bookmark = None
                update_results_response["CurrentBookmarkResult"] = {"Result": "Success"}
            if request_bookmark:
                if request_bookmark.get("ProgressPercent") is not None:
                    current_bookmark = kobo_reading_state.current_bookmark
                    current_bookmark.progress_percent = request_bookmark["ProgressPercent"]
                    current_bookmark.content_source_progress_percent = \
                        request_bookmark.get("ContentSourceProgressPercent")
                    location = request_bookmark.get("Location")
                    if location:
                        current_bookmark.location_value = location["Value"]
                        current_bookmark.location_type = location["Type"]
                        current_bookmark.location_source = location["Source"]
                    current_bookmark.last_modified = datetime.now(timezone.utc)
                update_results_response["CurrentBookmarkResult"] = {"Result": "Success"}

            request_statistics = request_reading_state.get("Statistics")
            if request_statistics:
                statistics = kobo_reading_state.statistics
                spent = request_statistics.get("SpentReadingMinutes")
                if spent is not None:
                    kobo_minutes = (statistics.spent_reading_minutes, int(spent), statistics.last_modified)
                    statistics.spent_reading_minutes = int(spent)
                if request_statistics.get("RemainingTimeMinutes") is not None:
                    statistics.remaining_time_minutes = int(request_statistics["RemainingTimeMinutes"])
                update_results_response["StatisticsResult"] = {"Result": "Success"}

            request_status_info = request_reading_state.get("StatusInfo")
            if request_status_info:
                book_read = kobo_reading_state.book_read_link
                new_book_read_status = get_ub_read_status(request_status_info["Status"])
                if new_book_read_status == ub.ReadBook.STATUS_IN_PROGRESS \
                        and new_book_read_status != book_read.read_status:
                    book_read.times_started_reading += 1
                    book_read.last_time_started_reading = datetime.now(timezone.utc)
                if ub.ReadBook.STATUS_FINISHED in (book_read.read_status, new_book_read_status) \
                        and new_book_read_status != book_read.read_status:
                    # A linked read column is what the web UI shows (#1469)
                    helper.mirror_read_status_to_column(
                        book.id, new_book_read_status == ub.ReadBook.STATUS_FINISHED)
                book_read.read_status = new_book_read_status
                update_results_response["StatusInfoResult"] = {"Result": "Success"}
        except (AttributeError, IndexError, KeyError, TypeError, ValueError, StatementError):
            log.debug("Received malformed v1/library/<book_uuid>/state request.")
            ub.session.rollback()
            abort(400, description="Malformed request data is missing 'ReadingStates' key")

        if request_bookmark and request_bookmark.get("ProgressPercent") is not None:
            push_reading_state_to_hardcover(current_user, book, request_bookmark["ProgressPercent"])

        ub.session.merge(kobo_reading_state)
        ub.session_commit()
        if kobo_minutes:
            sessions.kobo_total(int(current_user.id), book.id, *kobo_minutes)
        return jsonify({
            "RequestResult": "Success",
            "UpdateResults": [update_results_response],
        })


def _opened_at_the_cover(bookmark, sent):
    """Whether a Kobo sends the start of a book only because it had a percentage without a place: it
    opens at the cover then, and would undo what was read elsewhere. Reading on from there counts."""
    percent = sent.get("ProgressPercent")
    return (percent is not None and percent < 1 and not bookmark.location_value
            and 1 <= (bookmark.progress_percent or 0) < 100)


def push_reading_state_to_hardcover(user, book: db.Books, progress_percentage: int):
    """
    Sync reading progress to Hardcover if enabled for the user and book is not blacklisted.

    Most exceptions are caught and logged so that issues with Hardcover do not prevent
    the Kobo from clearing its reading state sync queue.

    :param book: The book for which to sync reading progress.
    :param progress_percentage: Reading progress percentage.
    :return: None
    """

    if not config.config_hardcover_sync or not bool(hardcover):
        return

    # Check if book is blacklisted from reading progress syncing
    book_blacklist = ub.session.query(ub.HardcoverBookBlacklist).filter(
        ub.HardcoverBookBlacklist.book_id == book.id).first()

    if book_blacklist and book_blacklist.blacklist_reading_progress:
        log.debug(f"Skipping reading progress sync for book {book.id} - blacklisted for reading progress")
        return

    try:
        hardcoverClient = hardcover.HardcoverClient(user.hardcover_token)
    except hardcover.MissingHardcoverToken:
        log.info(f"User {user.name} has no Hardcover token, not syncing reading progress to Hardcover")
        return
    except Exception as e:
        log.error(f"Failed to create Hardcover client for user {user.name}: {e}")
        return

    try:
        hardcoverClient.update_reading_progress(book.identifiers, progress_percentage)
    except Exception as e:
        log.error(f"Failed to update reading progress for book {book.id} in Hardcover: {e}")


def get_read_status_for_kobo(ub_book_read):
    enum_to_string_map = {
        None: "ReadyToRead",
        ub.ReadBook.STATUS_UNREAD: "ReadyToRead",
        ub.ReadBook.STATUS_FINISHED: "Finished",
        ub.ReadBook.STATUS_IN_PROGRESS: "Reading",
    }
    return enum_to_string_map[ub_book_read.read_status]


def get_ub_read_status(kobo_read_status):
    string_to_enum_map = {
        None: None,
        "ReadyToRead": ub.ReadBook.STATUS_UNREAD,
        "Finished": ub.ReadBook.STATUS_FINISHED,
        "Reading": ub.ReadBook.STATUS_IN_PROGRESS,
    }
    return string_to_enum_map[kobo_read_status]


def get_or_create_reading_state(book_id):
    book_read = ub.session.query(ub.ReadBook).filter(
        ub.ReadBook.book_id == book_id,
        ub.ReadBook.user_id == int(current_user.id),
    ).one_or_none()
    if not book_read:
        book_read = ub.ReadBook(user_id=current_user.id, book_id=book_id)
    if not book_read.kobo_reading_state:
        book_read.kobo_reading_state = ub.kobo_state_for(book_read.user_id, book_id)
    ub.session.add(book_read)
    ub.session_commit()
    return book_read.kobo_reading_state


# Working out a place can take a conversion, and a Kobo waits about 30 seconds for an answer.
_LOCATE_SECONDS = 10


def _locate(kobo_reading_state):
    """Give the Kobo a place it can open, not only a percentage: it would open the book at its first
    page and send that back as the place."""
    since = g.setdefault("kobo_locate_since", monotonic())
    if monotonic() - since < _LOCATE_SECONDS:
        web_reader.locate_for_kobo(kobo_reading_state.user_id, kobo_reading_state.book_id,
                                   kobo_reading_state.current_bookmark)


def get_kobo_reading_state_response(book, kobo_reading_state):
    _locate(kobo_reading_state)
    return {
        "EntitlementId": book.uuid,
        "Created": convert_to_kobo_timestamp_string(book.timestamp),
        "LastModified": convert_to_kobo_timestamp_string(kobo_reading_state.last_modified),
        # AFAICT PriorityTimestamp is always equal to LastModified.
        "PriorityTimestamp": convert_to_kobo_timestamp_string(kobo_reading_state.priority_timestamp),
        "StatusInfo": get_status_info_response(kobo_reading_state.book_read_link),
        "Statistics": get_statistics_response(kobo_reading_state.statistics),
        "CurrentBookmark": get_current_bookmark_response(kobo_reading_state.current_bookmark),
    }


def get_status_info_response(book_read):
    resp = {
        "LastModified": convert_to_kobo_timestamp_string(book_read.last_modified),
        "Status": get_read_status_for_kobo(book_read),
        "TimesStartedReading": book_read.times_started_reading,
    }
    if book_read.last_time_started_reading:
        resp["LastTimeStartedReading"] = convert_to_kobo_timestamp_string(book_read.last_time_started_reading)
    return resp


def get_statistics_response(statistics):
    resp = {
        "LastModified": convert_to_kobo_timestamp_string(statistics.last_modified),
    }
    if statistics.spent_reading_minutes:
        resp["SpentReadingMinutes"] = statistics.spent_reading_minutes
    if statistics.remaining_time_minutes:
        resp["RemainingTimeMinutes"] = statistics.remaining_time_minutes
    return resp


def get_current_bookmark_response(current_bookmark):
    resp = {
        "LastModified": convert_to_kobo_timestamp_string(current_bookmark.last_modified),
    }
    if current_bookmark.progress_percent is not None:
        resp["ProgressPercent"] = current_bookmark.progress_percent
    if current_bookmark.content_source_progress_percent is not None:
        resp["ContentSourceProgressPercent"] = current_bookmark.content_source_progress_percent
    if current_bookmark.location_value:
        resp["Location"] = {
            "Value": current_bookmark.location_value,
            "Type": current_bookmark.location_type,
            "Source": current_bookmark.location_source,
        }
    return resp


@kobo.route("/<book_uuid>/<width>/<height>/<isGreyscale>/image.jpg", defaults={'Quality': ""})
@kobo.route("/<book_uuid>/<width>/<height>/<Quality>/<isGreyscale>/image.jpg")
@requires_kobo_auth
def HandleCoverImageRequest(book_uuid, width, height, Quality, isGreyscale):
    book_uuid = _normalize_cover_uuid(book_uuid)
    kobo_delivery.asked_for(current_user.id, book_uuid)
    try:
        if int(height) > 1000:
            resolution = COVER_THUMBNAIL_LARGE
        elif int(height) > 500:
            resolution = COVER_THUMBNAIL_MEDIUM
        else:
            resolution = COVER_THUMBNAIL_SMALL
    except ValueError:
        log.error("Requested height %s of book %s is invalid" % (height, book_uuid))
        resolution = COVER_THUMBNAIL_SMALL
    book_cover = helper.get_book_cover_with_uuid(book_uuid, resolution=resolution)
    if book_cover:
        log.debug("Serving local cover image of book %s" % book_uuid)
        return book_cover

    if not config.config_kobo_proxy:
        log.debug("Returning 404 for cover image of unknown book %s" % book_uuid)
        # additional proxy request make no sense, -> direct return
        return abort(404)

    log.debug("Redirecting request for cover image of unknown book %s to Kobo" % book_uuid)
    return redirect(KOBO_IMAGEHOST_URL +
                    "/{book_uuid}/{width}/{height}/false/image.jpg".format(book_uuid=book_uuid,
                                                                           width=width,
                                                                           height=height), 307)


@kobo.route("")
def TopLevelEndpoint():
    return make_response(jsonify({}))


@csrf.exempt
@kobo.route("/v1/library/<book_uuid>", methods=["DELETE"])
@requires_kobo_auth
def HandleBookDeletionRequest(book_uuid):
    log.info("Kobo book delete request received for book %s", book_uuid)
    # The device already has the book, so this works after it was hidden from the user too.
    with whole_library():
        book = calibre_db.get_book_by_uuid(book_uuid)
    if not book:
        log.info("Book %s not found in database", book_uuid)
        return redirect_or_proxy_request()

    book_id = book.id
    kobo_delivery.forget(current_user.id, book_id)
    ub.session_commit()
    # A book on a synced shelf of the reader's own follows that shelf. One that is here without
    # it is archived, so it is sent back as archived and stays off the device.
    # Otherwise the book stays marked as synced: unmarking it would send it straight back, and
    # a reader who cannot see archived books could never unarchive it. It stays off until it is
    # edited or sent again with "Resend to Kobo".
    follows_own_shelf = (current_user.kobo_only_shelves_sync
                         and book_id not in kobo_sync_status.public_shelf_book_ids(current_user))
    if not follows_own_shelf and current_user.check_visibility(constants.SIDEBAR_ARCHIVED):
        kobo_sync_status.change_archived_books(book_id, True)
        kobo_sync_status.remove_synced_book(book_id)
    return "", 204


# TODO: Implement the following routes
@csrf.exempt
@kobo.route("/v1/library/<dummy>", methods=["DELETE", "GET", "POST"])
@kobo.route("/v1/library/<dummy>/preview", methods=["POST"])
def HandleUnimplementedRequest(dummy=None):
    log.debug(f"Unimplemented Library Request received: %s (%s)",
              request.base_url,
              'forwarded to Kobo Store' if config.config_kobo_proxy else 'returning empty response')
    return redirect_or_proxy_request()


# TODO: Implement the following routes
@csrf.exempt
@kobo.route("/v1/user/loyalty/<dummy>", methods=["GET", "POST"])
@kobo.route("/v1/user/profile", methods=["GET", "POST"])
@kobo.route("/v1/user/wishlist", methods=["GET", "POST"])
@kobo.route("/v1/user/recommendations", methods=["GET", "POST"])
@kobo.route("/v1/analytics/<dummy>", methods=["GET", "POST"])
@kobo.route("/v1/assets", methods=["GET"])
def HandleUserRequest(dummy=None):
    log.debug("Unimplemented User Request received: %s (%s)",
              request.base_url,
              'forwarded to Kobo Store' if config.config_kobo_proxy else 'returning empty response')
    return redirect_or_proxy_request()


@csrf.exempt
@kobo.route("/v1/user/loyalty/benefits", methods=["GET"])
def handle_benefits():
    if config.config_kobo_proxy:
        return redirect_or_proxy_request()
    else:
        return make_response(jsonify({"Benefits": {}}))


@csrf.exempt
@kobo.route("/v1/analytics/gettests", methods=["GET", "POST"])
def handle_getests():
    if config.config_kobo_proxy:
        return redirect_or_proxy_request()
    else:
        testkey = request.headers.get("X-Kobo-userkey", "")
        return make_response(jsonify({"Result": "Success", "TestKey": testkey, "Tests": {}}))


@csrf.exempt
@kobo.route("/v1/products/<dummy>/prices", methods=["GET", "POST"])
@kobo.route("/v1/products/<dummy>/recommendations", methods=["GET", "POST"])
@kobo.route("/v1/products/<dummy>/nextread", methods=["GET", "POST"])
@kobo.route("/v1/products/<dummy>/reviews", methods=["GET", "POST"])
@kobo.route("/v1/products/featured/<dummy>", methods=["GET", "POST"])
@kobo.route("/v1/products/featured/", methods=["GET", "POST"])
@kobo.route("/v1/products/books/external/<dummy>", methods=["GET", "POST"])
@kobo.route("/v1/products/books/series/<dummy>", methods=["GET", "POST"])
@kobo.route("/v1/products/books/<dummy>", methods=["GET", "POST"])
@kobo.route("/v1/products/books/<dummy>/", methods=["GET", "POST"])
@kobo.route("/v1/products/dailydeal", methods=["GET", "POST"])
@kobo.route("/v1/products/deals", methods=["GET", "POST"])
@kobo.route("/v1/products/featuredforkoboplus/")
@kobo.route("/v1/products", methods=["GET", "POST"])
@kobo.route("/v1/affiliate", methods=["GET", "POST"])
@kobo.route("/v1/deals", methods=["GET", "POST"])
@kobo.route("/v1/categories/<dummy>", methods=["GET", "POST"])
@kobo.route("/v1/categories/<dummy>/featured", methods=["GET", "POST"])
@kobo.route("/v1/categories/<dummy>/products")
def HandleProductsRequest(dummy=None):
    log.debug(f"Unimplemented Products Request received: %s (%s)",
              request.base_url,
              'forwarded to Kobo Store' if config.config_kobo_proxy else 'returning empty response')
    return redirect_or_proxy_request()


def make_calibre_web_auth_response():
    # As described in kobo_auth.py, CalibreWeb doesn't make use practical use of this auth/device API call for
    # authentation (nor for authorization). We return a dummy response just to keep the device happy.
    content = request.get_json(silent=True) or {}
    AccessToken = kobo_auth.device_bearer_token()
    RefreshToken = base64.b64encode(os.urandom(24)).decode('utf-8')
    return make_response(
        jsonify(
            {
                "AccessToken": AccessToken,
                "RefreshToken": RefreshToken,
                "TokenType": "Bearer",
                "TrackingId": str(uuid.uuid4()),
                "UserKey": content.get('UserKey', ""),
            }
        )
    )


def _unproxied_base_url():
    """scheme://host:port for a request that reached CWA directly. The Kobo may send its
    Host header without the port, so use the configured external port (#1670)."""
    if ':' in request.host and not request.host.endswith(']'):
        host = "".join(request.host.split(':')[:-1])
    else:
        host = request.host
    return "{}://{}:{}".format(request.scheme, host, config.config_external_port or DEFAULT_PORT)


def _oauth_issuer(auth_token):
    """The oauth_host CWA hands the device. Init and the OpenID discovery document must
    agree, or an unregistered Kobo refreshes its token against the wrong port (#879)."""
    if current_app.wsgi_app.is_proxied:
        url = url_for("kobo.HandleOauthRequest", auth_token=auth_token, _external=True)
    else:
        url = _unproxied_base_url() + url_for("kobo.HandleOauthRequest", auth_token=auth_token)
    return url.rsplit("/oauth", 1)[0] + "/oauth"


def make_calibre_web_oauth_response():
    # Provide a dummy OAuth token response for unregistered devices or
    # when Kobo Store proxying is disabled.
    content = request.get_json(silent=True) or {}
    access_token = kobo_auth.device_bearer_token()
    refresh_token = base64.b64encode(os.urandom(24)).decode('utf-8')
    payload = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "Bearer",
        "expires_in": 3600,
        "scope": content.get("scope", ""),
        # Token requests are often GETs with no body; fall back to the CWA user (#879).
        "user_id": content.get("user_id") or str(getattr(current_user, "id", "") or ""),
        # Include legacy field names used by some Kobo requests
        "AccessToken": access_token,
        "RefreshToken": refresh_token,
        "TokenType": "Bearer",
    }
    return make_response(jsonify(payload))


@csrf.exempt
@kobo.route("/v1/auth/device", methods=["POST"])
@kobo.route("/v1/auth/refresh", methods=["POST"])
# Freshly paired devices on current firmware call add-device before their first sync
# and abort with "Sync failed" on a 404 (#1476); the same dummy response satisfies them.
@kobo.route("/v1/user/add-device", methods=["POST"])
@requires_kobo_auth
def HandleAuthRequest():
    log.debug('Kobo Auth request: %s', request.path)
    if config.config_kobo_proxy:
        try:
            return redirect_or_proxy_request()
        except Exception:
            log.error("Failed to receive or parse response from Kobo's auth endpoint. Falling back to un-proxied mode.")
    return make_calibre_web_auth_response()


@csrf.exempt
@kobo.route("/oauth/token", methods=["GET", "POST"])
@kobo.route("/oauth/refresh", methods=["GET", "POST"])
@kobo.route("/oauth/<path:subpath>", methods=["GET", "POST"])
@requires_kobo_auth
def HandleOauthRequest(subpath=None):
    log.debug("Kobo OAuth request: %s", request.path)
    return make_calibre_web_oauth_response()


@kobo.route("/oauth/.well-known/openid-configuration", methods=["GET"])
@requires_kobo_auth
def HandleOauthDiscovery():
    # Recent Kobo firmware performs OpenID Connect discovery against oauth_host
    # before refreshing an expired access token. When Kobo Store proxying is
    # disabled CWA hosts the OAuth endpoints itself (see HandleInitRequest ->
    # oauth_host), so it must advertise them here. Without a token_endpoint the
    # device requests "a new token from ''", raises a web request error and
    # cancels the whole sync queue (SyncLibraryCommand included), so
    # /v1/library/sync is never reached and the device reports "Sync failed".
    issuer = _oauth_issuer(get_auth_token())
    return make_response(jsonify({
        "issuer": issuer,
        "authorization_endpoint": issuer + "/auth",
        "token_endpoint": issuer + "/token",
        "userinfo_endpoint": issuer + "/userinfo",
        "jwks_uri": issuer + "/jwks",
        "response_types_supported": ["code", "token"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "scopes_supported": ["openid", "offline_access"],
        "token_endpoint_auth_methods_supported":
            ["client_secret_post", "client_secret_basic", "none"],
    }))


def _keep_unknown_book_highlights(user_id, entitlement_id, data):
    from .progress_syncing import kobo_highlights
    if not isinstance(data, dict):
        return True
    try:
        kobo_highlights.keep_unknown(user_id, entitlement_id, data.get("updatedAnnotations"),
                                     data.get("deletedAnnotationIds"))
    except Exception as e:
        log.error("Could not keep Kobo highlights for %s, a book CWA doesn't have: %s", entitlement_id, e)
        return False
    return True


def _adopt_highlights(user_id, book):
    from .progress_syncing import kobo_highlights
    try:
        kobo_highlights.adopt(user_id, book)
        return True
    except Exception as e:
        ub.session.rollback()
        log.error("Could not give book %s the Kobo highlights kept for it, trying again later: %s", book.id, e)
        return False


def _reading_services_user():
    """Who a reading-services request is from. The device sends only the Bearer token from CWA's
    own auth answer; a Kobo token login keeps no session, so the cookie alone never identifies it."""
    if not config.config_kobo_sync:
        return None
    return current_user if current_user.is_authenticated else kobo_auth.login_from_device_bearer()


def _highlights_for_kobo(user_id, book, entitlement_id):
    from .progress_syncing import kobo_highlights
    annotations = kobo_highlights.for_device(user_id, book.id) if book else []
    given = {a["id"] for a in annotations}
    return annotations + [a for a in kobo_highlights.unknown_for_device(user_id, entitlement_id)
                          if a.get("id") not in given]


def _changed_highlights(user_id, asked):
    """The books whose highlights aren't the ones the Kobo has, by the ETags it sends. It fetches
    these and replaces its own; one whose highlights can't be read now is left for next time."""
    from .progress_syncing import kobo_highlights
    known = {a["ContentId"]: a.get("etag") for a in asked if isinstance(a, dict)
             and isinstance(a.get("ContentId"), str)} if isinstance(asked, list) else {}
    if not known:
        return []
    nothing, changed = kobo_highlights.etag([]), []
    with whole_library():  # the device still has a book that was hidden from the user since
        calibre_db.ensure_session()
        book_ids = dict(calibre_db.session.query(db.Books.uuid, db.Books.id)
                        .filter(db.ids_in(db.Books.uuid, known)).all())
        books, unknown = kobo_highlights.books_with_any(user_id)
        for content_id, etag in known.items():
            try:
                current = nothing
                if book_ids.get(content_id) in books or content_id in unknown:
                    book = calibre_db.get_book_by_uuid(content_id)
                    current = kobo_highlights.etag(_highlights_for_kobo(user_id, book, content_id))
            except Exception as e:
                ub.session.rollback()
                log.error("Could not compare the Kobo highlights of %s: %s", content_id, e)
                continue
            if current != etag:
                changed.append(content_id)
    return changed


@kobo.before_app_request
def _kobo_reading_services_stub():
    # Kobo firmware treats reading_services_host as scheme+host only: it strips
    # any path and calls these endpoints at the SITE ROOT (e.g.
    # https://host/api/UserStorage/Metadata). In fully-local mode (no Kobo
    # account, so CWA issues a dummy token) those calls would 401 against CWA,
    # which the device turns into a web request error and uses to abort the sync
    # batch (notebooks -> SyncNotebookCommand), so nothing -- not even shelves --
    # commits. Return benign empty responses so the sync completes. Only the Kobo
    # reading-services paths are matched; every other request falls through.
    # With a Kobo account (proxy on) these reach readingservices.py instead, which
    # keeps highlights and passes the calls on to Kobo.
    p = request.path
    local = not config.config_kobo_proxy
    if p.startswith(("/api/v3/", "/api/UserStorage/", "/api/internal/")):
        log.debug("Kobo reading services: %s %s", request.method, p)
    if p == "/api/v3/content/checkforchanges" and local:
        user = _reading_services_user()
        # No book named leaves the device as it is, also when CWA can't tell whose it is.
        return make_response(jsonify(_changed_highlights(user.id, request.get_json(silent=True)) if user else []))
    if p.startswith("/api/v3/content/") and p.endswith("/annotations") and local:
        entitlement_id = p[len("/api/v3/content/"):-len("/annotations")]
        user = _reading_services_user()
        if not user:
            # Its token is from before an upgrade, another server or a changed secret key. An
            # empty list here made the Kobo delete all its highlights (checked on a Libra
            # Colour), and "saved" for a PATCH would lose the new ones: have it get a new token.
            log.warning("Kobo annotations: CWA can't identify the device, asking it to renew its token")
            return make_response(jsonify({"error": "Unauthorized"}), 401)
        # The device deletes the highlights that the answer leaves out, and takes an error or a
        # 304 for an empty list (checked on a Libra Colour), so it gets back what CWA keeps, also
        # for a book that is hidden or not here at all.
        from .progress_syncing import kobo_highlights
        with whole_library():
            book = calibre_db.get_book_by_uuid(entitlement_id)
        # Before the changes of a PATCH: those are newer than what was kept while the book was away.
        adopted = book is not None and _adopt_highlights(user.id, book)
        if request.method == "PATCH":
            data = request.get_json(silent=True)
            if book and not adopted:
                saved = False
            elif book:
                from .readingservices import process_annotation_changes
                saved = process_annotation_changes(entitlement_id, data)
            else:
                saved = _keep_unknown_book_highlights(user.id, entitlement_id, data)
            if not saved:
                return make_response(jsonify({"error": "Not saved"}), 503)
            return make_response(jsonify({"data": [], "totalResults": 0}))
        annotations = _highlights_for_kobo(user.id, book, entitlement_id)
        response = make_response(jsonify({"annotations": annotations, "nextPageOffsetToken": None}))
        response.headers["ETag"] = kobo_highlights.etag(annotations)
        return response
    if p.startswith("/api/UserStorage/") and local:
        return make_response(jsonify({}))
    if p.startswith("/api/internal/notebooks"):
        return make_response(jsonify({"data": [], "totalResults": 0}))
    return None


@kobo.route("/v1/initialization")
@requires_kobo_auth
def HandleInitRequest():
    log.info('Init')

    kobo_resources = None
    if config.config_kobo_proxy:
        try:
            store_response = make_request_to_kobo_store()
            store_response_json = store_response.json()

            # It is relatively important to handle ExpiredToken errors here to trigger re-authentication.
            # Kobo uses this endpoint to assure that the auth token is valid and recover from errors elsewhere.
            # If this does not work properly users may get stuck with an expired token and no way to re-authenticate.
            # The handling here has been kept minimal because some users may not wish to auth with Onestore,
            # but Kobo requires auth for more endpoints than used to be the case, and it perhaps does not make sense
            # for users to enable proxy requests to the Kobo Store without a working Kobo account.

            if rs := store_response_json.get("ResponseStatus", {}):
                if ec := rs.get("ErrorCode", ""):
                    msg = rs.get("Message", "(No message provided)")
                    if ec == "ExpiredToken":
                        log.info(f"Kobo Store session expired: {msg}. Triggering re-authentication.")
                        return make_proxy_response(store_response)
                    log.warning(f"Kobo: Kobo Store initialization returned error code {ec}: {msg}")
            if "Resources" in store_response_json:
                kobo_resources = store_response_json["Resources"]
            else:
                log.error("Kobo: Kobo Store initialization response missing 'Resources' field.")
        except Exception as e:
            log.error_or_exception(f"Failed to receive or parse response from Kobo's init endpoint: {e}")
    if not kobo_resources:
        log.debug("Using fallback Kobo resource definitions")
        kobo_resources = NATIVE_KOBO_RESOURCES()

    if not current_app.wsgi_app.is_proxied:
        log.debug('Kobo: Received unproxied request, changed request port to external server port')
        if ':' in request.host and not request.host.endswith(']'):
            host = "".join(request.host.split(':')[:-1])
        else:
            host = request.host
        calibre_web_url = "{url_scheme}://{url_base}:{url_port}".format(
            url_scheme=request.scheme,
            url_base=host,
            url_port=config.config_external_port or DEFAULT_PORT
        )
        log.debug('Kobo: Received unproxied request, changed request url to %s', calibre_web_url)
        kobo_resources["image_host"] = calibre_web_url
        kobo_resources["image_url_quality_template"] = unquote(calibre_web_url +
                                                               url_for("kobo.HandleCoverImageRequest",
                                                                       auth_token=kobo_auth.get_auth_token(),
                                                                       book_uuid="{ImageId}",
                                                                       width="{width}",
                                                                       height="{height}",
                                                                       Quality='{Quality}',
                                                                       isGreyscale='isGreyscale'))
        kobo_resources["image_url_template"] = unquote(calibre_web_url +
                                                       url_for("kobo.HandleCoverImageRequest",
                                                               auth_token=kobo_auth.get_auth_token(),
                                                               book_uuid="{ImageId}",
                                                               width="{width}",
                                                               height="{height}",
                                                               isGreyscale='false'))
        if config.config_hardcover_annotations_sync and bool(hardcover):
            kobo_resources["reading_services_host"] = calibre_web_url
    else:
        kobo_resources["image_host"] = spa.address(external=True).strip("/")
        kobo_resources["image_url_quality_template"] = unquote(url_for("kobo.HandleCoverImageRequest",
                                                                       auth_token=kobo_auth.get_auth_token(),
                                                                       book_uuid="{ImageId}",
                                                                       width="{width}",
                                                                       height="{height}",
                                                                       Quality='{Quality}',
                                                                       isGreyscale='isGreyscale',
                                                                       _external=True))
        kobo_resources["image_url_template"] = unquote(url_for("kobo.HandleCoverImageRequest",
                                                               auth_token=kobo_auth.get_auth_token(),
                                                               book_uuid="{ImageId}",
                                                               width="{width}",
                                                               height="{height}",
                                                               isGreyscale='false',
                                                               _external=True))
        if config.config_hardcover_annotations_sync and bool(hardcover):
            kobo_resources["reading_services_host"] = spa.address(external=True).strip("/")

    # When not proxying Kobo Store requests, point oauth_host to CWA and
    # serve dummy OAuth responses for unregistered devices.
    if not config.config_kobo_proxy:
        # Unproxied, the Kobo may send its Host header without the port, so build
        # these from the same base as image_host, which carries the external port;
        # otherwise the device calls port 80 and the sync fails silently (#1670).
        if current_app.wsgi_app.is_proxied:
            cwa_base_url = spa.address(external=True).strip("/")
        else:
            cwa_base_url = calibre_web_url
        kobo_resources["oauth_host"] = _oauth_issuer(kobo_auth.get_auth_token())
        # Device strips reading_services_host to scheme+host; keep it on CWA so its
        # reading-services calls hit us (see _kobo_reading_services_stub) instead of
        # Kobo cloud, which 401s our dummy token and aborts the sync.
        if not (config.config_hardcover_annotations_sync and bool(hardcover)):
            kobo_resources["reading_services_host"] = cwa_base_url

    response = make_response(jsonify({"Resources": kobo_resources}))
    response.headers["x-kobo-apitoken"] = "e30="

    return response


@kobo.route("/download/<book_id>/<book_format>")
@requires_kobo_auth
@download_required
def download_book(book_id, book_format):
    kobo_delivery.asked_for(current_user.id, book_id=book_id)
    return get_download_link(book_id, book_format, "kobo")


def NATIVE_KOBO_RESOURCES():
    return {
        "account_page": "https://www.kobo.com/account/settings",
        "account_page_rakuten": "https://my.rakuten.co.jp/",
        "add_device": "https://storeapi.kobo.com/v1/user/add-device",
        "add_entitlement": "https://storeapi.kobo.com/v1/library/{RevisionIds}",
        "affiliaterequest": "https://storeapi.kobo.com/v1/affiliate",
        "assets": "https://storeapi.kobo.com/v1/assets",
        "audiobook": "https://storeapi.kobo.com/v1/products/audiobooks/{ProductId}",
        "audiobook_detail_page": "https://www.kobo.com/{region}/{language}/audiobook/{slug}",
        "audiobook_get_credits": "https://www.kobo.com/{region}/{language}/audiobooks/plans",
        "audiobook_landing_page": "https://www.kobo.com/{region}/{language}/audiobooks",
        "audiobook_preview": "https://storeapi.kobo.com/v1/products/audiobooks/{Id}/preview",
        "audiobook_purchase_withcredit": "https://storeapi.kobo.com/v1/store/audiobook/{Id}",
        "audiobook_subscription_management": "https://www.kobo.com/{region}/{language}/account/subscriptions",
        "audiobook_subscription_orange_deal_inclusion_url": "https://authorize.kobo.com/inclusion",
        "audiobook_subscription_purchase": "https://www.kobo.com/{region}/{language}/checkoutoption/21C6D938-934B-4A91-B979-E14D70B2F280",
        "audiobook_subscription_tiers": "https://www.kobo.com/{region}/{language}/checkoutoption/21C6D938-934B-4A91-B979-E14D70B2F280",
        "authorproduct_recommendations": "https://storeapi.kobo.com/v1/products/books/authors/recommendations",
        "autocomplete": "https://storeapi.kobo.com/v1/products/autocomplete",
        "blackstone_header": {
            "key": "x-amz-request-payer",
            "value": "requester"
        },
        "book": "https://storeapi.kobo.com/v1/products/books/{ProductId}",
        "book_detail_page": "https://www.kobo.com/{region}/{language}/ebook/{slug}",
        "book_detail_page_rakuten": "https://books.rakuten.co.jp/rk/{crossrevisionid}",
        "book_landing_page": "https://www.kobo.com/ebooks",
        "book_subscription": "https://storeapi.kobo.com/v1/products/books/subscriptions",
        "browse_history": "https://storeapi.kobo.com/v1/user/browsehistory",
        "categories": "https://storeapi.kobo.com/v1/categories",
        "categories_page": "https://www.kobo.com/ebooks/categories",
        "category": "https://storeapi.kobo.com/v1/categories/{CategoryId}",
        "category_featured_lists": "https://storeapi.kobo.com/v1/categories/{CategoryId}/featured",
        "category_products": "https://storeapi.kobo.com/v1/categories/{CategoryId}/products",
        "checkout_borrowed_book": "https://storeapi.kobo.com/v1/library/borrow",
        "client_authd_referral": "https://authorize.kobo.com/api/AuthenticatedReferral/client/v1/getLink",
        "configuration_data": "https://storeapi.kobo.com/v1/configuration",
        "content_access_book": "https://storeapi.kobo.com/v1/products/books/{ProductId}/access",
        "customer_care_live_chat": "https://v2.zopim.com/widget/livechat.html?key=Y6gwUmnu4OATxN3Tli4Av9bYN319BTdO",
        "daily_deal": "https://storeapi.kobo.com/v1/products/dailydeal",
        "deals": "https://storeapi.kobo.com/v1/deals",
        "delete_entitlement": "https://storeapi.kobo.com/v1/library/{Ids}",
        "delete_tag": "https://storeapi.kobo.com/v1/library/tags/{TagId}",
        "delete_tag_items": "https://storeapi.kobo.com/v1/library/tags/{TagId}/items/delete",
        "device_auth": "https://storeapi.kobo.com/v1/auth/device",
        "device_refresh": "https://storeapi.kobo.com/v1/auth/refresh",
        "dictionary_host": "https://ereaderfiles.kobo.com",
        "discovery_host": "https://discovery.kobobooks.com",
        "ereaderdevices": "https://storeapi.kobo.com/v2/products/EReaderDeviceFeeds",
        "dropbox_link_account_poll": "https://authorize.kobo.com/{region}/{language}/LinkDropbox",
        "dropbox_link_account_start": "https://authorize.kobo.com/LinkDropbox/start",
        "eula_page": "https://www.kobo.com/termsofuse?style=onestore",
        "exchange_auth": "https://storeapi.kobo.com/v1/auth/exchange",
        "external_book": "https://storeapi.kobo.com/v1/products/books/external/{Ids}",
        "facebook_sso_page": "https://authorize.kobo.com/signin/provider/Facebook/login?returnUrl=http://kobo.com/",
        "featured_list": "https://storeapi.kobo.com/v1/products/featured/{FeaturedListId}",
        "featured_lists": "https://storeapi.kobo.com/v1/products/featured",
        "free_books_page": {
            "EN": "https://www.kobo.com/{region}/{language}/p/free-ebooks",
            "FR": "https://www.kobo.com/{region}/{language}/p/livres-gratuits",
            "IT": "https://www.kobo.com/{region}/{language}/p/libri-gratuiti",
            "NL": "https://www.kobo.com/{region}/{language}/List/bekijk-het-overzicht-van-gratis-ebooks/QpkkVWnUw8sxmgjSlCbJRg",
            "PT": "https://www.kobo.com/{region}/{language}/p/livros-gratis"
        },
        "fte_feedback": "https://storeapi.kobo.com/v1/products/ftefeedback",
        "funnel_metrics": "https://storeapi.kobo.com/v1/funnelmetrics",
        "get_download_keys": "https://storeapi.kobo.com/v1/library/downloadkeys",
        "get_download_link": "https://storeapi.kobo.com/v1/library/downloadlink",
        "get_tests_request": "https://storeapi.kobo.com/v1/analytics/gettests",
        "giftcard_epd_redeem_url": "https://www.kobo.com/{storefront}/{language}/redeem-ereader",
        "giftcard_redeem_url": "https://www.kobo.com/{storefront}/{language}/redeem",
        "googledrive_link_account_start": "https://authorize.kobo.com/{region}/{language}/linkcloudstorage/provider/google_drive",
        "gpb_flow_enabled": "False",
        "help_page": "https://www.kobo.com/help",
        "image_host": "https://cdn.kobo.com/book-images/",
        "image_url_quality_template": "https://cdn.kobo.com/book-images/{ImageId}/{Width}/{Height}/{Quality}/{IsGreyscale}/image.jpg",
        "image_url_template": "https://cdn.kobo.com/book-images/{ImageId}/{Width}/{Height}/false/image.jpg",
        "instapaper_enabled": "True",
        "instapaper_env_url": "https://www.instapaper.com/api/kobo",
        "instapaper_link_account_start": "https://authorize.kobo.com/{region}/{language}/linkinstapaper",
        "kobo_audiobooks_credit_redemption": "True",
        "kobo_audiobooks_enabled": "True",
        "kobo_audiobooks_orange_deal_enabled": "True",
        "kobo_audiobooks_subscriptions_enabled": "True",
        "kobo_display_price": "True",
        "kobo_dropbox_link_account_enabled": "True",
        "kobo_google_tax": "False",
        "kobo_googledrive_link_account_enabled": "True",
        "kobo_nativeborrow_enabled": "True",
        "kobo_onedrive_link_account_enabled": "False",
        "kobo_onestorelibrary_enabled": "False",
        "kobo_privacyCentre_url": "https://www.kobo.com/privacy",
        "kobo_redeem_enabled": "True",
        "kobo_shelfie_enabled": "False",
        "kobo_subscriptions_enabled": "True",
        "kobo_superpoints_enabled": "True",
        "kobo_wishlist_enabled": "True",
        "library_book": "https://storeapi.kobo.com/v1/user/library/books/{LibraryItemId}",
        "library_items": "https://storeapi.kobo.com/v1/user/library",
        "library_metadata": "https://storeapi.kobo.com/v1/library/{Ids}/metadata",
        "library_prices": "https://storeapi.kobo.com/v1/user/library/previews/prices",
        "library_search": "https://storeapi.kobo.com/v1/library/search",
        "library_sync": "https://storeapi.kobo.com/v1/library/sync",
        "love_dashboard_page": "https://www.kobo.com/{region}/{language}/kobosuperpoints",
        "love_points_redemption_page": "https://www.kobo.com/{region}/{language}/KoboSuperPointsRedemption?productId={ProductId}",
        "magazine_landing_page": "https://www.kobo.com/emagazines",
        "more_sign_in_options": "https://authorize.kobo.com/signin?returnUrl=http://kobo.com/#allProviders",
        "notebooks": "https://storeapi.kobo.com/api/internal/notebooks",
        "notifications_registration_issue": "https://storeapi.kobo.com/v1/notifications/registration",
        "oauth_host": "https://oauth.kobo.com",
        "password_retrieval_page": "https://www.kobo.com/passwordretrieval.html",
        "personalizedrecommendations": "https://storeapi.kobo.com/v2/users/personalizedrecommendations",
        "pocket_link_account_start": "https://authorize.kobo.com/{region}/{language}/linkpocket",
        "post_analytics_event": "https://storeapi.kobo.com/v1/analytics/event",
        "ppx_purchasing_url": "https://purchasing.kobo.com",
        "privacy_page": "https://www.kobo.com/privacypolicy?style=onestore",
        "product_nextread": "https://storeapi.kobo.com/v1/products/{ProductIds}/nextread",
        "product_prices": "https://storeapi.kobo.com/v1/products/{ProductIds}/prices",
        "product_recommendations": "https://storeapi.kobo.com/v1/products/{ProductId}/recommendations",
        "product_reviews": "https://storeapi.kobo.com/v1/products/{ProductIds}/reviews",
        "products": "https://storeapi.kobo.com/v1/products",
        "productsv2": "https://storeapi.kobo.com/v2/products",
        "provider_external_sign_in_page": "https://authorize.kobo.com/ExternalSignIn/{providerName}?returnUrl=http://kobo.com/",
        "purchase_buy": "https://www.kobo.com/checkoutoption/",
        "purchase_buy_templated": "https://www.kobo.com/{region}/{language}/checkoutoption/{ProductId}",
        "quickbuy_checkout": "https://storeapi.kobo.com/v1/store/quickbuy/{PurchaseId}/checkout",
        "quickbuy_create": "https://storeapi.kobo.com/v1/store/quickbuy/purchase",
        "rakuten_token_exchange": "https://storeapi.kobo.com/v1/auth/rakuten_token_exchange",
        "rating": "https://storeapi.kobo.com/v1/products/{ProductId}/rating/{Rating}",
        "reading_services_host": "https://readingservices.kobo.com",
        "reading_state": "https://storeapi.kobo.com/v1/library/{Ids}/state",
        "redeem_interstitial_page": "https://www.kobo.com",
        "registration_page": "https://authorize.kobo.com/signup?returnUrl=http://kobo.com/",
        "related_items": "https://storeapi.kobo.com/v1/products/{Id}/related",
        "remaining_book_series": "https://storeapi.kobo.com/v1/products/books/series/{SeriesId}",
        "rename_tag": "https://storeapi.kobo.com/v1/library/tags/{TagId}",
        "review": "https://storeapi.kobo.com/v1/products/reviews/{ReviewId}",
        "review_sentiment": "https://storeapi.kobo.com/v1/products/reviews/{ReviewId}/sentiment/{Sentiment}",
        "shelfie_recommendations": "https://storeapi.kobo.com/v1/user/recommendations/shelfie",
        "sign_in_page": "https://auth.kobobooks.com/ActivateOnWeb",
        "social_authorization_host": "https://social.kobobooks.com:8443",
        "social_host": "https://social.kobobooks.com",
        "store_home": "www.kobo.com/{region}/{language}",
        "store_host": "www.kobo.com",
        "store_newreleases": "https://www.kobo.com/{region}/{language}/List/new-releases/961XUjtsU0qxkFItWOutGA",
        "store_search": "https://www.kobo.com/{region}/{language}/Search?Query={query}",
        "store_top50": "https://www.kobo.com/{region}/{language}/ebooks/Top",
        "subs_landing_page": "https://www.kobo.com/{region}/{language}/plus",
        "subs_management_page": "https://www.kobo.com/{region}/{language}/account/subscriptions",
        "subs_plans_page": "https://www.kobo.com/{region}/{language}/plus/plans",
        "subs_purchase_buy_templated": "https://www.kobo.com/{region}/{language}/Checkoutoption/{ProductId}/{TierId}",
        "subscription_publisher_price_page": "https://www.kobo.com/{region}/{language}/subscriptionpublisherprice",
        "tag_items": "https://storeapi.kobo.com/v1/library/tags/{TagId}/Items",
        "tags": "https://storeapi.kobo.com/v1/library/tags",
        "taste_profile": "https://storeapi.kobo.com/v1/products/tasteprofile",
        "terms_of_sale_page": "https://authorize.kobo.com/{region}/{language}/terms/termsofsale",
        "update_accessibility_to_preview": "https://storeapi.kobo.com/v1/library/{EntitlementIds}/preview",
        "use_one_store": "True",
        "user_loyalty_benefits": "https://storeapi.kobo.com/v1/user/loyalty/benefits",
        "user_platform": "https://storeapi.kobo.com/v1/user/platform",
        "user_profile": "https://storeapi.kobo.com/v1/user/profile",
        "user_ratings": "https://storeapi.kobo.com/v1/user/ratings",
        "user_recommendations": "https://storeapi.kobo.com/v1/user/recommendations",
        "user_reviews": "https://storeapi.kobo.com/v1/user/reviews",
        "user_wishlist": "https://storeapi.kobo.com/v1/user/wishlist",
        "userguide_host": "https://ereaderfiles.kobo.com",
        "wishlist_page": "https://www.kobo.com/{region}/{language}/account/wishlist"
    }
