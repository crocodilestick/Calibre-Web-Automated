# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Route shapes follow Calibre-Web NextGen's /api/v1 book actions
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""Per-book actions: read status, archive, send to eReader, convert, and the task list.

Each route mirrors a classic view (web.toggle_read, web.toggle_archived,
web.send_to_ereader / send_to_selected_ereaders, editbooks.convert_bookformat,
tasks_status.get_email_status_json) and calls the same helpers, so Kobo sync
bookkeeping, CWA activity logging and worker tasks stay identical.
"""

from flask import jsonify, request
from sqlalchemy import and_
from sqlalchemy.exc import InvalidRequestError, OperationalError

from . import api_v1, api_error
from .serializers import read_status_name
from ..ereader_emails import bare_address, ereader_addresses, parse_ereader_email
from .. import calibre_db, config, db, helper, logger, ub
from .. import web as classic_web
from ..cw_login import current_user
from ..kobo_sync_status import change_archived_books, remove_synced_book, resend_books
from ..services.worker import WorkerThread
from ..tasks_status import render_task_status
from ..usermanagement import login_required_if_no_ano

log = logger.create()

_STATUS_VALUES = {
    "unread": ub.ReadBook.STATUS_UNREAD,
    "finished": ub.ReadBook.STATUS_FINISHED,
    "in_progress": ub.ReadBook.STATUS_IN_PROGRESS,
}


def _require_user():
    """The classic per-user routes use user_login_required: no anonymous guest."""
    if not current_user.is_authenticated or current_user.is_anonymous:
        return api_error("unauthorized", "Authentication required", 401)
    return None


def _json_body():
    data = request.get_json(silent=True)
    if data is None:
        return {}
    return data if isinstance(data, dict) else None


def _book_state(book_id):
    """(book, read_status, archived) as the classic detail page looks it up, or None."""
    return calibre_db.get_book_read_archived(book_id, config.config_read_column, allow_show_archived=True)


def _set_read_status(book_id, status):
    """helper.edit_book_read_status with an explicit target status instead of a boolean.

    Returns "" on success or an error message, like the helper.
    """
    if not config.config_read_column:
        book = ub.session.query(ub.ReadBook).filter(and_(ub.ReadBook.user_id == int(current_user.id),
                                                         ub.ReadBook.book_id == book_id)).first()
        if not book:
            book = ub.ReadBook(user_id=current_user.id, book_id=book_id)
        book.read_status = status
        if not book.kobo_reading_state:
            book.kobo_reading_state = ub.kobo_state_for(int(current_user.id), book_id)
        ub.session.merge(book)
        ub.session_commit("Book {} readbit set".format(book_id))
        return ""
    value = status == ub.ReadBook.STATUS_FINISHED
    try:
        calibre_db.create_functions(config)
        book = calibre_db.get_filtered_book(book_id, True)
        book_read_status = getattr(book, 'custom_column_' + str(config.config_read_column))
        if len(book_read_status):
            book_read_status[0].value = value
        else:
            cc_class = db.cc_classes[config.config_read_column]
            calibre_db.session.add(cc_class(value=value, book=book_id))
        calibre_db.session.commit()
    except (KeyError, AttributeError, IndexError):
        return "Custom Column No.{} does not exist in Calibre database".format(config.config_read_column)
    except (OperationalError, InvalidRequestError) as ex:
        calibre_db.session.rollback()
        return "Read status could not set: {}".format(getattr(ex, "orig", ex))
    return ""


@api_v1.route("/books/<int:book_id>/read", methods=["POST"])
@login_required_if_no_ano
def set_book_read(book_id):
    denied = _require_user()
    if denied:
        return denied
    data = _json_body()
    if data is None:
        return api_error("invalid_request", "Expected a JSON object", 400)
    status = data.get("status")
    if status is not None and status not in _STATUS_VALUES:
        return api_error("invalid_request", "status must be one of: finished, unread, in_progress", 400)
    if status == "in_progress" and config.config_read_column:
        return api_error("invalid_request", "The custom read column only stores read or unread", 400)
    if not _book_state(book_id):
        return api_error("not_found", "Book not found", 404)

    if status is None:
        message = helper.edit_book_read_status(book_id)
    else:
        message = _set_read_status(book_id, _STATUS_VALUES[status])
    if message:
        return api_error("read_status_failed", str(message), 400)
    __, read_status, __ = _book_state(book_id)
    return jsonify({"id": book_id, "read_status": read_status_name(read_status),
                    "read": read_status_name(read_status) == "finished"})


@api_v1.route("/books/<int:book_id>/archive", methods=["POST"])
@login_required_if_no_ano
def set_book_archived(book_id):
    denied = _require_user()
    if denied:
        return denied
    data = _json_body()
    if data is None:
        return api_error("invalid_request", "Expected a JSON object", 400)
    wanted = data.get("archived")
    if wanted is not None and not isinstance(wanted, bool):
        return api_error("invalid_request", "archived must be a boolean", 400)
    entries = _book_state(book_id)
    if not entries:
        return api_error("not_found", "Book not found", 404)
    archived = bool(entries[2])
    if wanted is None or wanted != archived:
        # web.toggle_archived: flip the bit, then force a Kobo resync of the book.
        archived = bool(change_archived_books(book_id, message="Book {} archive bit toggled".format(book_id)))
        if archived:
            resend_books([book_id], user_id=int(current_user.id))  # as removed
        else:
            remove_synced_book(book_id)
    return jsonify({"id": book_id, "archived": archived})


def _ereader_entries():
    """[(label, address)] from the user's eReader list; entries may read "Label <address>" (#1673)."""
    entries = []
    for entry in (current_user.kindle_mail or "").split(","):
        if not entry.strip():
            continue
        try:
            entries.append(parse_ereader_email(entry))
        except ValueError:
            entries.append(("", bare_address(entry)))
    return entries


def _ereader_emails():
    return [address for __, address in _ereader_entries()]


@api_v1.route("/ereaders")
@login_required_if_no_ano
def list_ereaders():
    """The send-to-eReader options of the classic detail page; ?book_id= adds that book's formats."""
    result = {
        "emails": _ereader_emails(),
        "ereaders": [{"address": address, "label": label} for label, address in _ereader_entries()],
        "subject": current_user.kindle_mail_subject or "",
        "allow_additional_emails": bool(getattr(current_user, "allow_additional_ereader_emails", True)),
        "mail_configured": bool(config.get_mail_server_configured()),
        "can_send": bool(current_user.role_download()),
    }
    book_id = request.args.get("book_id", type=int)
    if book_id is not None:
        entries = _book_state(book_id)
        if not entries:
            return api_error("not_found", "Book not found", 404)
        result["book_id"] = book_id
        result["formats"] = [{"format": f["format"], "convert": f["convert"], "text": str(f["text"])}
                             for f in helper.check_send_to_ereader(entries[0]) or []]
    return jsonify(result)


def send_recipients(emails):
    """(recipients, None) for a send's "email" field, or (None, error response).
    Empty means the user's own addresses (web.send_to_ereader); a string or list picks
    some of them and/or extra ones (web.send_to_selected_ereaders)."""
    if isinstance(emails, list) and all(isinstance(e, str) for e in emails):
        emails = ",".join(emails)
    if emails is None or emails == "":
        if not current_user.kindle_mail:
            return None, api_error("no_ereader_email", "Please update your profile with a valid eReader Email", 400)
        return current_user.kindle_mail, None
    if not isinstance(emails, str):
        return None, api_error("invalid_request", "email must be a string or a list of strings", 400)
    try:
        recipients = helper.valid_email(emails)
    except Exception as ex:
        return None, api_error("invalid_email", str(ex), 400)
    if not recipients:
        return None, api_error("invalid_request", "No email addresses selected", 400)
    if not getattr(current_user, "allow_additional_ereader_emails", True):
        allowed = [e.lower() for e in _ereader_emails()]
        if any(e.lower() not in allowed for e in ereader_addresses(recipients)):
            return None, api_error("forbidden", "Additional email addresses are disabled for your account", 403)
    return recipients, None


def _queue_marker():
    return WorkerThread.get_instance().marker


def _queued_since(marker):
    """Tasks this request added for the current user, rendered like the task list."""
    queued = [t for t in WorkerThread.get_instance().tasks_added_here
              if t.num > marker and t.user == current_user.name]
    return render_task_status(queued)


@api_v1.route("/books/<int:book_id>/send", methods=["POST"])
@login_required_if_no_ano
def send_book(book_id):
    if not current_user.role_download():
        return api_error("forbidden", "You are not allowed to download or send books", 403)
    data = _json_body()
    if data is None:
        return api_error("invalid_request", "Expected a JSON object", 400)
    entries = _book_state(book_id)
    if not entries:
        return api_error("not_found", "Book not found", 404)
    if not config.get_mail_server_configured():
        return api_error("mail_not_configured", "Please configure the SMTP mail settings first", 400)

    book_format = data.get("format")
    convert = data.get("convert")
    if not isinstance(book_format, str) or not book_format.strip():
        return api_error("invalid_request", "format is required", 400)
    if convert is not None and (not isinstance(convert, int) or isinstance(convert, bool)):
        return api_error("invalid_request", "convert must be 0, 1 or 2", 400)
    options = [f for f in helper.check_send_to_ereader(entries[0]) or []
               if f["format"].lower() == book_format.strip().lower()
               and (convert is None or f["convert"] == convert)]
    if not options:
        return api_error("format_not_available", "This format can't be sent to an eReader", 400)
    option = options[0]

    recipients, error = send_recipients(data.get("email"))
    if error:
        return error

    marker = _queue_marker()
    result = helper.send_mail(book_id, option["format"], int(option["convert"]), recipients,
                              config.get_book_path(), current_user.name, current_user.kindle_mail_subject)
    if result is not None:
        return api_error("send_failed", str(result), 400)
    ub.update_download(book_id, int(current_user.id))
    classic_web.log_email_activity(book_id, option["format"])
    return jsonify({
        "queued": True,
        "book_id": book_id,
        "format": option["format"],
        "convert": option["convert"],
        "recipients": [e.strip() for e in recipients.split(",") if e.strip()],
        "tasks": _queued_since(marker),
    }), 202


@api_v1.route("/books/<int:book_id>/convert", methods=["POST"])
@login_required_if_no_ano
def convert_book(book_id):
    # editbooks.edit_required
    if not (current_user.role_edit() or current_user.role_admin()):
        return api_error("forbidden", "You are not allowed to edit books", 403)
    data = _json_body()
    if data is None:
        return api_error("invalid_request", "Expected a JSON object", 400)
    if not calibre_db.get_filtered_book(book_id, allow_show_archived=True):
        return api_error("not_found", "Book not found", 404)
    book_format_from, book_format_to = data.get("from"), data.get("to")
    if not (isinstance(book_format_from, str) and book_format_from.strip()
            and isinstance(book_format_to, str) and book_format_to.strip()):
        return api_error("invalid_request", "Source or destination format for conversion missing", 400)

    log.info('converting: book id: %s from: %s to: %s', book_id, book_format_from, book_format_to)
    marker = _queue_marker()
    rtn = helper.convert_book_format(book_id, config.get_book_path(), book_format_from.strip().upper(),
                                     book_format_to.strip().upper(), current_user.name)
    if rtn is not None:
        return api_error("convert_failed", str(rtn), 400)
    tasks = _queued_since(marker)
    return jsonify({
        "queued": True,
        "book_id": book_id,
        "from": book_format_from.strip().upper(),
        "to": book_format_to.strip().upper(),
        "task_id": tasks[-1]["task_id"] if tasks else None,
        "tasks": tasks,
    }), 202


@api_v1.route("/tasks")
@login_required_if_no_ano
def list_tasks():
    denied = _require_user()
    if denied:
        return denied
    # render_task_status shows admins every user's tasks, others only their own.
    return jsonify({"items": render_task_status(WorkerThread.get_instance().tasks)})
