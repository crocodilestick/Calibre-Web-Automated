# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""One action on many books: the classic books table's selection actions.

Mirrors editbooks.delete_selected_books / archive_selected_books / read_selected_books,
shelf.add_selected_to_shelf / massadd and web.send_to_selected_ereaders, calling the same
helpers as the single-book /api/v1 routes (actions.py, edit.py, shelves.py) so side
effects (Kobo resync, activity logs, duplicate refresh, worker tasks) are identical.
Each book gets its own result; one failing book never stops the others.
"""

from flask import jsonify, request
from sqlalchemy.exc import InvalidRequestError, OperationalError

from . import api_v1, api_error
from . import actions as api_actions
from . import shelves as api_shelves
from .. import calibre_db, config, db, editbooks, helper, logger, ub
from .. import web as classic_web
from ..cw_login import current_user
from ..kobo_sync_status import change_archived_books, remove_synced_book, resend_books
from ..shelf import log_shelf_activity, next_shelf_order, sync_shelf_book_to_hardcover
from ..usermanagement import login_required_if_no_ano

log = logger.create()

MAX_BULK_IDS = 500
ACTIONS = ("delete", "archive", "unarchive", "read", "unread", "add_to_shelf", "remove_from_shelf", "send", "convert",
           "kobo_resend")

# Source format for a bulk conversion, best first (the single-book page lets the user pick).
CONVERT_SOURCES = ("EPUB", "AZW3", "MOBI", "KEPUB", "FB2", "DOCX", "RTF", "HTMLZ", "TXT", "PDF")


class _Results:
    def __init__(self):
        self.ok = []
        self.failed = []

    def fail(self, book_id, code, message):
        self.failed.append({"id": book_id, "code": code, "message": str(message)})

    def not_found(self, book_id):
        self.fail(book_id, "not_found", "Book not found")


def _book_ids(value):
    if not isinstance(value, list) or not value or len(value) > MAX_BULK_IDS:
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in value):
        return None
    return list(dict.fromkeys(value))


def _is_user():
    return current_user.is_authenticated and not current_user.is_anonymous


def _bulk_delete(book_ids, res, _data):
    if not current_user.role_delete_books():
        return api_error("forbidden", "You are missing permissions to delete books", 403)
    for book_id in book_ids:
        book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
        if not book:
            res.not_found(book_id)
            continue
        status, message = editbooks.delete_book_or_format(book, book_id, "", refresh_duplicates=False)
        if status != "ok":
            res.fail(book_id, "delete_failed", message)
            continue
        if message:
            log.warning("Deleting book %s: %s", book_id, message)
        res.ok.append(book_id)
    if res.ok:
        # editbooks.delete_selected_books: one duplicate refresh for the whole batch.
        editbooks._refresh_duplicates_after_bulk_deletion(res.ok)
        editbooks._queue_duplicate_scan_after_change(res.ok)
    return None


def _bulk_archive(wanted):
    def run(book_ids, res, _data):
        for book_id in book_ids:
            entries = api_actions._book_state(book_id)
            if not entries:
                res.not_found(book_id)
                continue
            try:
                if bool(entries[2]) != wanted:
                    # change_archived_books toggles when state is falsy, so only call it on a change.
                    change_archived_books(book_id, message="Book {} archive bit set to: {}".format(book_id, wanted))
                    if wanted:
                        resend_books([book_id], user_id=int(current_user.id))  # as removed
                    else:
                        remove_synced_book(book_id)
                res.ok.append(book_id)
            except (OperationalError, InvalidRequestError) as exc:
                ub.session.rollback()
                res.fail(book_id, "archive_failed", exc)
        return None
    return run


def _bulk_read(status):
    def run(book_ids, res, _data):
        for book_id in book_ids:
            if not api_actions._book_state(book_id):
                res.not_found(book_id)
                continue
            message = api_actions._set_read_status(book_id, status)
            if message:
                res.fail(book_id, "read_status_failed", message)
            else:
                res.ok.append(book_id)
        return None
    return run


def _shelf_from(data):
    shelf_id = data.get("shelf_id")
    if not isinstance(shelf_id, int) or isinstance(shelf_id, bool):
        return None, api_error("invalid_request", "shelf_id is required", 400)
    return api_shelves._editable_shelf(shelf_id)


def _visible_books(book_ids):
    return {b.id: b for b in calibre_db.session.query(db.Books)
            .filter(db.Books.id.in_(book_ids)).filter(calibre_db.common_filters()).all()}


def _bulk_add_to_shelf(book_ids, res, data):
    # shelf.add_selected_to_shelf / massadd, as POST /shelves/<id>/books does it.
    shelf, error = _shelf_from(data)
    if error:
        return error
    visible = _visible_books(book_ids)
    present = {row.book_id for row in ub.session.query(ub.BookShelf.book_id)
               .filter(ub.BookShelf.shelf == shelf.id, ub.BookShelf.book_id.in_(book_ids))}
    order = next_shelf_order(shelf.id)
    added = []
    for book_id in book_ids:
        if book_id not in visible:
            res.not_found(book_id)
        elif book_id in present:
            res.ok.append(book_id)  # already there: the goal is met
        else:
            shelf.books.append(ub.BookShelf(shelf=shelf.id, book_id=book_id, order=order))
            order += 1
            added.append(book_id)
    if added:
        try:
            ub.session.commit()
        except (OperationalError, InvalidRequestError) as exc:
            ub.session.rollback()
            log.error_or_exception("Settings Database error: {}".format(exc))
            for book_id in added:
                res.fail(book_id, "database_error", "The change could not be saved")
            return None
        for book_id in added:
            log_shelf_activity('SHELF_ADD', shelf, book_id, visible[book_id])
            sync_shelf_book_to_hardcover(shelf, visible[book_id])
        res.ok.extend(added)
    return None


def _bulk_remove_from_shelf(book_ids, res, data):
    shelf, error = _shelf_from(data)
    if error:
        return error
    visible = _visible_books(book_ids)
    entries = {e.book_id: e for e in ub.session.query(ub.BookShelf)
               .filter(ub.BookShelf.shelf == shelf.id, ub.BookShelf.book_id.in_(book_ids))}
    removed = []
    for book_id in book_ids:
        if book_id not in visible or book_id not in entries:
            res.fail(book_id, "not_found", "The book is not on this shelf")
            continue
        ub.session.delete(entries[book_id])
        removed.append(book_id)
    if removed:
        try:
            ub.session.commit()
        except (OperationalError, InvalidRequestError) as exc:
            ub.session.rollback()
            log.error_or_exception("Settings Database error: {}".format(exc))
            for book_id in removed:
                res.fail(book_id, "database_error", "The change could not be saved")
            return None
        for book_id in removed:
            log_shelf_activity('SHELF_REMOVE', shelf, book_id)
        res.ok.extend(removed)
    return None


def _bulk_send(book_ids, res, data):
    # web.send_to_ereader for each book, in the first sendable format (or the preferred
    # `format` when the book has it), to the user's own addresses or to `email`: the
    # addresses picked in the send dialog, as for one book (#722).
    if not current_user.role_download():
        return api_error("forbidden", "You are not allowed to download or send books", 403)
    if not config.get_mail_server_configured():
        return api_error("mail_not_configured", "Please configure the SMTP mail settings first", 400)
    recipients, error = api_actions.send_recipients(data.get("email"))
    if error:
        return error
    preferred = data.get("format")
    if preferred is not None and not isinstance(preferred, str):
        return api_error("invalid_request", "format must be a string", 400)
    preferred = (preferred or "").strip().lower()
    for book_id in book_ids:
        entries = api_actions._book_state(book_id)
        if not entries:
            res.not_found(book_id)
            continue
        options = helper.check_send_to_ereader(entries[0]) or []
        option = next((o for o in options if preferred and o["format"].lower() == preferred), None) \
            or (options[0] if options else None)
        if option is None:
            res.fail(book_id, "format_not_available", "No format of this book can be sent to an eReader")
            continue
        result = helper.send_mail(book_id, option["format"], int(option["convert"]), recipients,
                                  config.get_book_path(), current_user.name, current_user.kindle_mail_subject)
        if result is not None:
            res.fail(book_id, "send_failed", result)
            continue
        ub.update_download(book_id, int(current_user.id))
        classic_web.log_email_activity(book_id, option["format"])
        res.ok.append(book_id)
    return None


def _bulk_convert(book_ids, res, data):
    # actions.convert_book for each book: queue one conversion to `to` from the best format
    # the book has. Books that already have the target format count as done.
    if not (current_user.role_edit() or current_user.role_admin()):
        return api_error("forbidden", "You are not allowed to edit books", 403)
    target = data.get("to")
    if not isinstance(target, str) or not target.strip():
        return api_error("invalid_request", "to (the format to convert to) is required", 400)
    target = target.strip().upper()
    for book_id in book_ids:
        book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
        if not book:
            res.not_found(book_id)
            continue
        have = [d.format.upper() for d in book.data]
        if target in have:
            res.ok.append(book_id)
            continue
        source = next((f for f in CONVERT_SOURCES if f in have), have[0] if have else None)
        if source is None:
            res.fail(book_id, "format_not_available", "The book has no file to convert")
            continue
        error = helper.convert_book_format(book_id, config.get_book_path(), source, target, current_user.name)
        if error is not None:
            res.fail(book_id, "convert_failed", error)
        else:
            res.ok.append(book_id)
    return None


def _bulk_kobo_resend(book_ids, res, data):
    # #216: a sync that timed out can leave books marked as sent that never arrived. Forget them
    # for this user's Kobo and touch last_modified, so the next sync delivers them again (also
    # when only synced shelves are sent, which filters on last_modified).
    if not config.config_kobo_sync:
        return api_error("kobo_sync_disabled", "Kobo sync is not enabled on this server", 400)
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    touched = []
    for book_id in book_ids:
        book = calibre_db.get_book(book_id) if api_actions._book_state(book_id) else None
        if not book:
            res.not_found(book_id)
            continue
        book.last_modified = now
        touched.append(book_id)
    if not touched:
        return None
    try:
        resend_books(touched, user_id=int(current_user.id))
        calibre_db.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        ub.session.rollback()
        calibre_db.session.rollback()
        log.error_or_exception("Database error: {}".format(exc))
        for book_id in touched:
            res.fail(book_id, "database_error", "The change could not be saved")
        return None
    res.ok.extend(touched)
    return None


_HANDLERS = {
    "delete": _bulk_delete,
    "archive": _bulk_archive(True),
    "unarchive": _bulk_archive(False),
    "read": _bulk_read(ub.ReadBook.STATUS_FINISHED),
    "unread": _bulk_read(ub.ReadBook.STATUS_UNREAD),
    "add_to_shelf": _bulk_add_to_shelf,
    "remove_from_shelf": _bulk_remove_from_shelf,
    "send": _bulk_send,
    "convert": _bulk_convert,
    "kobo_resend": _bulk_kobo_resend,
}


@api_v1.route("/books/bulk", methods=["POST"])
@login_required_if_no_ano
def bulk_books():
    if not _is_user():
        return api_error("unauthorized", "Authentication required", 401)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_request", "Expected a JSON object", 400)
    action = data.get("action")
    if action not in _HANDLERS:
        return api_error("invalid_action", "action must be one of: {}".format(", ".join(ACTIONS)), 400)
    book_ids = _book_ids(data.get("book_ids"))
    if book_ids is None:
        return api_error("invalid_book_ids",
                         "book_ids must be a non-empty list of at most {} book ids".format(MAX_BULK_IDS), 400)
    res = _Results()
    error = _HANDLERS[action](book_ids, res, data)
    if error:
        return error
    return jsonify({"action": action, "ok": res.ok, "failed": res.failed})
