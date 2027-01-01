# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Route shapes loosely follow Calibre-Web NextGen's /api/v1/admin
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""Administration: users, configuration, registration domains, LDAP import, scheduled
tasks, updates, mail server, info, logs, restart.

Every route needs the admin role and reuses the classic admin views' logic in
cps/admin.py, so both surfaces validate and save in exactly the same way:

* users: the checks of admin.edit_list_user / _handle_edit_user / _handle_new_user
  (Guest protections, last-admin protection, password policy, unique name and e-mail,
  registration domain check) and admin._delete_user;
* basic configuration: admin.apply_basic_configuration, fed with a form built from the
  current settings plus the requested changes, so a PATCH only changes what it names;
* library path: admin.apply_db_configuration (the classic database configuration page);
* UI configuration: admin.apply_view_configuration;
* registration domains: the classic ajax domain routes (admin.domain_pattern and friends);
* LDAP import: admin.run_ldap_import, the work of admin.import_ldap_users;
* scheduled tasks: admin.apply_scheduled_tasks_configuration, plus run-now and cancel
  (schedule.run_scheduled_tasks_now / end_scheduled_tasks), which classic does not offer;
* updates: admin.get_update_status / get_updater_status, or CWA's update notice when the
  Calibre-Web updater is disabled (it is in CWA: updating means pulling a new image);
* mail: admin.apply_smtp_settings, helper.send_test_mail and services.gmail.setup_gmail;
* restart / shutdown: admin.stop_server.

Secrets (mail and LDAP passwords, OAuth client secrets, Hardcover and Goodreads keys,
the rate limiter URI) are never returned: GET reports "<name>_set" booleans instead, and
a secret only changes when a new value is sent.
"""

import os
from functools import wraps

import json
import re

from flask import jsonify, request
from flask import session as flask_session
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy import func, or_, text
from sqlalchemy.exc import IntegrityError, InvalidRequestError, OperationalError
from werkzeug.security import generate_password_hash

from . import api_v1, api_error, paging
from .serializers import SIDEBAR_VISIBILITY_BITS, serialize_pagination, serialize_user
from .. import admin as classic
from .. import calibre_db, config, constants, db, helper, kobo_sync_status, libraries, logger, services, ub
from .. import schedule, send_title, updater_thread
from ..cw_babel import get_available_translations
from ..cw_login import current_user
from ..pagination import Pagination
from ..string_helper import strip_whitespaces

log = logger.create()

# Named role flags, as serialize_user reports them, and the classic form's checkbox names.
ROLE_BITS = {
    "admin": constants.ROLE_ADMIN,
    "upload": constants.ROLE_UPLOAD,
    "edit": constants.ROLE_EDIT,
    "download": constants.ROLE_DOWNLOAD,
    "delete_books": constants.ROLE_DELETE_BOOKS,
    "edit_shelfs": constants.ROLE_EDIT_SHELFS,
    "viewer": constants.ROLE_VIEWER,
    "passwd": constants.ROLE_PASSWD,
}
ROLE_FORM_KEYS = {name: key for key, bit in constants.ALL_ROLES.items()
                  for name, b in ROLE_BITS.items() if b == bit}
# Roles the classic user table refuses for the Guest account.
GUEST_FORBIDDEN_ROLES = {"admin", "passwd", "edit_shelfs"}

# Every sidebar entry the classic user editor can toggle, plus the detail page's random books.
SIDEBAR_BITS = dict(SIDEBAR_VISIBILITY_BITS, recent=constants.SIDEBAR_RECENT,
                    detail_random=constants.DETAIL_RANDOM)

RESTRICTION_FIELDS = {
    "allowed_tags": "allowed_tags",
    "denied_tags": "denied_tags",
    "allowed_column_values": "allowed_column_value",
    "denied_column_values": "denied_column_value",
}

# GET /admin/users?sort=: the columns the classic user table sorts by.
USER_SORT_COLUMNS = {
    "id": ub.User.id,
    "name": ub.User.name,
    "email": ub.User.email,
    "kindle_mail": ub.User.kindle_mail,
    "locale": ub.User.locale,
    "default_language": ub.User.default_language,
    "role": ub.User.role,
    "kobo_only_shelves_sync": ub.User.kobo_only_shelves_sync,
    "kobo_sync_public_shelves": ub.User.kobo_sync_public_shelves,
}

MAX_LOG_LINES = 2000
DEFAULT_LOG_LINES = 200
MAX_LOG_BYTES = 4 * 1024 * 1024


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _admin_required(func_):
    @wraps(func_)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or current_user.is_anonymous:
            return api_error("unauthorized", "Authentication required", 401)
        if not current_user.role_admin():
            return api_error("forbidden", "Administrator rights required", 403)
        return func_(*args, **kwargs)
    return wrapper


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


class _Invalid(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def response(self):
        return api_error(self.code, self.message, self.status)


def _split_list(value):
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def _string_list(key, value):
    """Comma-joined restriction string from a list of names, as the classic UI stores it."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _Invalid("invalid_" + key, "{} must be a list of strings".format(key))
    cleaned = []
    for item in value:
        item = strip_whitespaces(item)
        if "," in item:
            raise _Invalid("invalid_" + key, "{} entries can't contain commas".format(key))
        if item and item not in cleaned:
            cleaned.append(item)
    return ",".join(cleaned)


def _bool_map(key, value, allowed):
    if not isinstance(value, dict):
        raise _Invalid("invalid_" + key, "{} must be an object of booleans".format(key))
    for name, flag in value.items():
        if name not in allowed:
            raise _Invalid("invalid_" + key, "Unknown {} entry: {}".format(key, name))
        if not isinstance(flag, bool):
            raise _Invalid("invalid_" + key, "{}.{} must be a boolean".format(key, name))
    return value


def _apply_bits(current, changes, bits):
    for name, flag in changes.items():
        if flag:
            current |= bits[name]
        else:
            current &= ~bits[name]
    return current


def _book_language_codes():
    # The choices admin.edit_list_user accepts for a user's default book language.
    languages = calibre_db.session.query(db.Languages) \
        .join(db.books_languages_link) \
        .join(db.Books) \
        .filter(calibre_db.common_filters()) \
        .group_by(text('books_languages_link.lang_code')).all()
    return [lang.lang_code for lang in languages] + ["all"]


def _db_error(exc):
    ub.session.rollback()
    log.error_or_exception("Settings Database error: {}".format(exc))
    return api_error("database_error", "The change could not be saved", 500)


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

def serialize_admin_user(user):
    data = serialize_user(user)
    data["sidebar"] = {key: bool(user.check_visibility(bit)) for key, bit in SIDEBAR_BITS.items()}
    data.update({
        "email": user.email or "",
        "kindle_mail": user.kindle_mail or "",
        "kindle_mail_subject": user.kindle_mail_subject or "",
        "default_language": user.default_language,
        "kobo_only_shelves_sync": bool(user.kobo_only_shelves_sync),
        "kobo_sync_public_shelves": bool(user.kobo_sync_public_shelves),
        "is_child": user.limited(),
        "check_uploads": bool(user.check_uploads),
        "libraries": [i for (i,) in ub.session.query(ub.LibraryAccess.library_id)
                      .filter(ub.LibraryAccess.user_id == user.id)],
        "approvers": [i for (i,) in ub.session.query(ub.ChildApprover.user_id)
                      .filter(ub.ChildApprover.child_id == user.id)],
    })
    for key, attr in RESTRICTION_FIELDS.items():
        data[key] = _split_list(getattr(user, attr, ""))
    return data


def _visible_users():
    # The classic user list hides the Guest account unless anonymous browsing is on.
    query = ub.session.query(ub.User)
    if not config.config_anonbrowse:
        query = query.filter(ub.User.role.op('&')(constants.ROLE_ANONYMOUS) != constants.ROLE_ANONYMOUS)
    return query


def _get_user(user_id):
    return _visible_users().filter(ub.User.id == user_id).first()


def _other_admins(user):
    return ub.session.query(ub.User).filter(
        ub.User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN,
        ub.User.id != user.id).count()


def _validate_user_fields(user, data, creating):
    """Raise _Invalid for anything the classic user editor or user table would refuse."""
    is_guest = not creating and user.name == "Guest"
    for key in ("name", "email", "password", "kindle_mail", "kindle_mail_subject", "locale",
                "default_language"):
        if key in data and not isinstance(data[key], str):
            raise _Invalid("invalid_" + key, "{} must be a string".format(key))
    for key in ("kobo_only_shelves_sync", "kobo_sync_public_shelves", "check_uploads"):
        if key in data and not isinstance(data[key], bool):
            raise _Invalid("invalid_" + key, "{} must be a boolean".format(key))
    roles = _bool_map("roles", data["roles"], ROLE_BITS) if "roles" in data else {}
    sidebar = _bool_map("sidebar", data["sidebar"], SIDEBAR_BITS) if "sidebar" in data else {}

    child = data.get("is_child", bool(user.is_child))
    if not isinstance(child, bool):
        raise _Invalid("invalid_is_child", "is_child must be a boolean")
    if data.get("is_child") and roles.get("admin", (user.role or 0) & constants.ROLE_ADMIN):
        raise _Invalid("admin_account", "An administrator sees every book, so the account can't be a child's")
    for key in ("libraries", "approvers"):
        ids = data.get(key)
        if ids is not None and (not isinstance(ids, list) or not all(_is_int(i) for i in ids)):
            raise _Invalid("invalid_" + key, "{} must be a list of ids".format(key))
        if ids and not child:
            raise _Invalid("not_a_child", "Only a child's account has {}".format(key))
    if set(data.get("libraries") or []) - {library.id for library in libraries.shared()}:
        raise _Invalid("invalid_libraries", "This library does not exist")
    if data.get("approvers"):
        adults = {i for (i,) in ub.session.query(ub.User.id).filter(
            ub.User.is_child == False, ub.User.role.op("&")(constants.ROLE_ANONYMOUS) == 0)}  # noqa: E712
        if set(data["approvers"]) - adults:
            raise _Invalid("invalid_approvers", "Only an adult with an account can answer a child's requests")
    if "name" in data and data["name"] != user.name:
        problem = libraries.folder_problem(data["name"].strip(), user_id=user.id or 0)
        if problem:
            raise _Invalid("invalid_name", problem, 409)

    if is_guest:
        if "name" in data and data["name"] != user.name:
            raise _Invalid("guest_protected", "Guest Name can't be changed")
        if "locale" in data:
            raise _Invalid("guest_protected", "Guest's Locale is determined automatically and can't be set")
        if "password" in data:
            raise _Invalid("guest_protected", "The Guest account has no password")
        if any(roles.get(r) for r in GUEST_FORBIDDEN_ROLES):
            raise _Invalid("guest_protected", "Guest can't have this role")
        if sidebar.get("read_and_unread"):
            raise _Invalid("guest_protected", "Guest can't have this view")
    if not creating and roles.get("admin") is False and user.role_admin() and not _other_admins(user):
        raise _Invalid("last_admin", "No admin user remaining, can't remove admin role")
    if "name" in data and not strip_whitespaces(data["name"]):
        raise _Invalid("invalid_name", "A user name is required")
    if "name" in data and strip_whitespaces(data["name"]) == "Guest" and not is_guest:
        raise _Invalid("invalid_name", "Guest Name can't be changed")
    if "locale" in data and data["locale"] not in get_available_translations():
        raise _Invalid("invalid_locale", "No Valid Locale Given")
    if "default_language" in data and data["default_language"] not in _book_language_codes():
        raise _Invalid("invalid_default_language", "No Valid Book Language Given")
    return roles, sidebar


def _set_user_fields(user, data, roles, sidebar, creating):
    """Apply validated fields; helper checks that need the database raise _Invalid."""
    try:
        if "name" in data and (creating or data["name"] != user.name):
            user.name = helper.check_username(data["name"])
    except Exception as ex:
        raise _Invalid("name_taken", str(ex), 409)
    if "email" in data:
        try:
            new_email = helper.valid_email(data["email"])
        except Exception as ex:
            raise _Invalid("invalid_email", str(ex))
        if not new_email:
            raise _Invalid("invalid_email", "Email can't be empty and has to be a valid Email")
        if creating or new_email != user.email:
            try:
                user.email = helper.check_email(new_email)
            except Exception as ex:
                raise _Invalid("email_taken", str(ex), 409)
    if "password" in data:
        try:
            user.password = generate_password_hash(helper.valid_password(data["password"]))
        except Exception as ex:
            raise _Invalid("password_policy", str(ex))
        if not creating:
            ub.end_other_sessions(user.id)
    if "kindle_mail" in data:
        try:
            user.kindle_mail = helper.valid_email(data["kindle_mail"]) if data["kindle_mail"] else ""
        except Exception as ex:
            raise _Invalid("invalid_kindle_mail", str(ex))
    if "kindle_mail_subject" in data:
        user.kindle_mail_subject = data["kindle_mail_subject"].strip()
    if "locale" in data:
        user.locale = data["locale"]
    if "default_language" in data:
        user.default_language = data["default_language"]
    if roles:
        user.role = _apply_bits(user.role or 0, roles, ROLE_BITS)
    if sidebar:
        user.sidebar_view = _apply_bits(user.sidebar_view or 0, sidebar, SIDEBAR_BITS)
    for key, attr in RESTRICTION_FIELDS.items():
        if key in data:
            setattr(user, attr, _string_list(key, data[key]))
    if "kobo_only_shelves_sync" in data:
        old_state = user.kobo_only_shelves_sync
        user.kobo_only_shelves_sync = int(data["kobo_only_shelves_sync"])
        # As in the classic editor: switching to "only selected shelves" archives what
        # was synced from other shelves.
        if not creating and old_state == 0 and user.kobo_only_shelves_sync == 1:
            kobo_sync_status.update_on_sync_shelfs(user.id)
    if "kobo_sync_public_shelves" in data:
        old_public = user.kobo_sync_public_shelves or 0
        user.kobo_sync_public_shelves = int(data["kobo_sync_public_shelves"])
        if not creating:
            kobo_sync_status.update_on_public_shelves_change(user.id, old_public, user.kobo_sync_public_shelves)
    if "check_uploads" in data:
        user.check_uploads = data["check_uploads"]
    if "is_child" in data:
        if creating:
            user.is_child = data["is_child"]
        else:
            libraries.set_child(user, data["is_child"])


def _set_library_fields(user, data):
    """What refers to an account by its id, so for a new one after it was saved."""
    if data.get("libraries") is not None:
        libraries.set_access(user, data["libraries"])
    if data.get("approvers") is not None:
        libraries.set_approvers(user, data["approvers"])


@api_v1.route("/admin/users")
@_admin_required
def admin_list_users():
    # admin.list_users: optional search over name, e-reader and e-mail addresses, by id.
    query = _visible_users()
    search = request.args.get("q", "").strip()
    if search:
        like = "%" + search.lower() + "%"
        query = query.filter(or_(func.lower(ub.User.name).ilike(like),
                                 func.lower(ub.User.kindle_mail).ilike(like),
                                 func.lower(ub.User.email).ilike(like)))
    sort = request.args.get("sort", "id")
    column = USER_SORT_COLUMNS.get(sort)
    if column is None:
        return api_error("invalid_sort", "Unknown sort column: {}".format(sort), 400)
    order = request.args.get("order", "asc").lower()
    if order not in ("asc", "desc"):
        return api_error("invalid_order", "order must be asc or desc", 400)
    page, per_page = paging()
    total = query.count()
    ordering = [column.desc() if order == "desc" else column.asc()]
    if sort != "id":
        ordering.append(ub.User.id.asc())
    users = query.order_by(*ordering).offset((page - 1) * per_page).limit(per_page).all()
    return jsonify(serialize_pagination(Pagination(page, per_page, total),
                                        [serialize_admin_user(u) for u in users]))


@api_v1.route("/admin/users/options")
@_admin_required
def admin_user_options():
    """The choices the classic user table (admin.edit_user_table) offers for its editable columns."""
    tags = calibre_db.session.query(db.Tags).join(db.books_tags_link).join(db.Books) \
        .filter(calibre_db.common_filters()).group_by(text('books_tags_link.tag')) \
        .order_by(db.Tags.name).all()
    custom_values = []
    if config.config_restricted_column:
        try:
            custom_values = sorted({str(v.value) for v in calibre_db.session.query(
                db.cc_classes[config.config_restricted_column]).all()})
        except (KeyError, AttributeError, IndexError):
            log.error("Custom Column No.{} does not exist in Calibre database".format(
                config.config_restricted_column))
    return jsonify({
        "locales": sorted(get_available_translations()),
        "languages": [{"code": "all", "name": "Show All"}] +
                     [{"code": lang.lang_code, "name": lang.name} for lang in calibre_db.speaking_language()],
        "tags": [t.name for t in tags],
        "restricted_column": bool(config.config_restricted_column),
        "column_values": custom_values,
        "libraries": [{"id": library.id, "name": library.name}
                      for library in sorted(libraries.shared(), key=lambda lib: lib.name.casefold())],
        "adults": [{"id": user_id, "name": name} for user_id, name in ub.session.query(ub.User.id, ub.User.name).filter(
            ub.User.is_child == False,  # noqa: E712
            ub.User.role.op("&")(constants.ROLE_ANONYMOUS) == 0).order_by(ub.User.name)],
        "kobo_support": bool(services.kobo) and bool(config.config_kobo_sync),
        "roles": list(ROLE_BITS),
        "sidebar": list(SIDEBAR_BITS),
        "sort_columns": list(USER_SORT_COLUMNS),
        "current_user_id": current_user.id,
    })


@api_v1.route("/admin/users/table-settings")
@_admin_required
def admin_user_table_settings():
    # admin.update_table_settings stores the classic table's column visibility here.
    return jsonify({"columns": (current_user.view_settings or {}).get("useredit", {})})


@api_v1.route("/admin/users/table-settings", methods=["PUT"])
@_admin_required
def admin_save_user_table_settings():
    data = _json_body()
    columns = data.get("columns") if data else None
    if not isinstance(columns, dict) or not all(isinstance(v, bool) for v in columns.values()):
        return api_error("invalid_columns", "columns must be an object of booleans", 400)
    user = ub.session.query(ub.User).filter(ub.User.id == current_user.id).first()
    settings = dict(user.view_settings or {})
    settings["useredit"] = columns
    user.view_settings = settings
    try:
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return jsonify({"columns": columns})


def _bulk_ids(data):
    ids = data.get("user_ids") if data else None
    if not isinstance(ids, list) or not ids or not all(_is_int(i) for i in ids):
        raise _Invalid("invalid_user_ids", "user_ids must be a non-empty list of user ids")
    return list(dict.fromkeys(ids))


def _restriction_change(key, current, value):
    """A full list replaces the restriction; {"add": [...], "remove": [...]} edits it, like the
    classic table's add/remove actions (admin.prepare_tags)."""
    if isinstance(value, list):
        return _string_list(key, value)
    if not isinstance(value, dict) or set(value) - {"add", "remove"}:
        raise _Invalid("invalid_" + key, "{} must be a list or an object with add/remove lists".format(key))
    add = _split_list(_string_list(key, value.get("add", [])))
    remove = set(_split_list(_string_list(key, value.get("remove", []))))
    saved = [x for x in _split_list(current) if x not in remove]
    saved.extend(x for x in add if x not in saved)
    return ",".join(saved)


BULK_FIELDS = {"roles", "sidebar", "locale", "default_language", "kobo_only_shelves_sync",
               "kobo_sync_public_shelves", "is_child", "check_uploads", "libraries", "approvers"} | set(RESTRICTION_FIELDS)


@api_v1.route("/admin/users/bulk", methods=["POST"])
@_admin_required
def admin_bulk_update_users():
    """admin.edit_list_user for several users at once; all users change or none do."""
    data = _json_body()
    try:
        ids = _bulk_ids(data)
        changes = data.get("changes")
        if not isinstance(changes, dict) or not changes:
            raise _Invalid("invalid_changes", "changes must be a non-empty object")
        unknown = set(changes) - BULK_FIELDS
        if unknown:
            raise _Invalid("invalid_changes", "Fields can't be bulk edited: {}".format(", ".join(sorted(unknown))))
        users = _visible_users().filter(ub.User.id.in_(ids)).all()
        if len(users) != len(ids):
            return api_error("not_found", "User not found", 404)
        plain = {k: v for k, v in changes.items() if k not in RESTRICTION_FIELDS}
        for user in users:
            try:
                roles, sidebar = _validate_user_fields(user, plain, creating=False)
                _set_user_fields(user, plain, roles, sidebar, creating=False)
                _set_library_fields(user, plain)
                for key, attr in RESTRICTION_FIELDS.items():
                    if key in changes:
                        setattr(user, attr, _restriction_change(key, getattr(user, attr, "") or "", changes[key]))
            except _Invalid as inv:
                inv.message = "{}: {}".format(user.name, inv.message)
                raise
        ub.session.flush()
        if not ub.session.query(ub.User).filter(
                ub.User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN).count():
            raise _Invalid("last_admin", "No admin user remaining, can't remove admin role")
        ub.session.commit()
    except _Invalid as inv:
        ub.session.rollback()
        return inv.response()
    except IntegrityError as exc:
        ub.session.rollback()
        log.error("An unknown error occurred while changing users: {}".format(str(exc)))
        return api_error("conflict", "The change conflicts with another account", 409)
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    log.info("Bulk edit of users {}: {}".format(ids, sorted(changes)))
    return jsonify({"updated": len(users), "items": [serialize_admin_user(u) for u in users]})


@api_v1.route("/admin/users/bulk-delete", methods=["POST"])
@_admin_required
def admin_bulk_delete_users():
    """admin.delete_user for several ids: each user is deleted on its own (admin._delete_user),
    refusals are reported per user. Unlike classic you can never delete your own account."""
    try:
        ids = _bulk_ids(_json_body())
    except _Invalid as inv:
        return inv.response()
    users = {u.id: u for u in ub.session.query(ub.User).filter(ub.User.id.in_(ids)).all()}
    deleted, errors = [], []
    for uid in ids:
        user = users.get(uid)
        if user is None:
            errors.append({"id": uid, "name": None, "code": "not_found", "message": "User not found"})
            continue
        name = user.name
        if user.id == current_user.id:
            errors.append({"id": uid, "name": name, "code": "self", "message": "You can't delete your own account"})
        elif name == "Guest":
            errors.append({"id": uid, "name": name, "code": "guest_protected", "message": "Can't delete Guest User"})
        elif not _other_admins(user):
            errors.append({"id": uid, "name": name, "code": "last_admin",
                           "message": "No admin user remaining, can't delete user"})
        else:
            try:
                classic._delete_user(user)
                deleted.append(uid)
            except Exception as ex:
                ub.session.rollback()
                log.error("Deleting user {} failed: {}".format(name, ex))
                errors.append({"id": uid, "name": name, "code": "delete_failed", "message": str(ex)})
    return jsonify({"deleted": deleted, "errors": errors})


@api_v1.route("/admin/users/<int:user_id>")
@_admin_required
def admin_get_user(user_id):
    user = _get_user(user_id)
    if not user:
        return api_error("not_found", "User not found", 404)
    return jsonify(serialize_admin_user(user))


@api_v1.route("/admin/users", methods=["POST"])
@_admin_required
def admin_create_user():
    # admin._handle_new_user, with the new-user form's defaults for anything not sent.
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    for key in ("name", "email", "password"):
        if not isinstance(data.get(key), str) or not data[key]:
            return api_error("missing_fields", "Oops! Please complete all fields.", 400)
    user = ub.User()
    user.role = config.config_default_role
    user.sidebar_view = config.config_default_show
    user.locale = config.config_default_locale
    user.default_language = config.config_default_language
    user.allowed_tags = config.config_allowed_tags
    user.denied_tags = config.config_denied_tags
    user.allowed_column_value = config.config_allowed_column_value
    user.denied_column_value = config.config_denied_column_value
    user.kobo_only_shelves_sync = 0
    user.theme = 1  # new users get the dark theme, as in the classic form
    try:
        roles, sidebar = _validate_user_fields(user, data, creating=True)
        _set_user_fields(user, data, roles, sidebar, creating=True)
    except _Invalid as inv:
        return inv.response()
    if config.config_public_reg and not helper.check_valid_domain(user.email):
        log.info("E-mail: {} for new user is not from valid domain".format(user.email))
        return api_error("invalid_domain", "E-mail is not from valid domain", 400)
    try:
        ub.session.add(user)
        ub.session.flush()
        _set_library_fields(user, data)
        ub.session.commit()
        libraries.start()  # its folders
    except IntegrityError:
        ub.session.rollback()
        log.error("Found an existing account for {} or {}".format(user.name, user.email))
        return api_error("conflict", "An account already exists for this Email or name.", 409)
    except OperationalError as exc:
        return _db_error(exc)
    log.debug("User {} created".format(user.name))
    return jsonify(serialize_admin_user(user)), 201


@api_v1.route("/admin/users/<int:user_id>", methods=["PATCH"])
@_admin_required
def admin_update_user(user_id):
    user = _get_user(user_id)
    if not user:
        return api_error("not_found", "User not found", 404)
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    try:
        roles, sidebar = _validate_user_fields(user, data, creating=False)
        old_name = user.name
        _set_user_fields(user, data, roles, sidebar, creating=False)
        _set_library_fields(user, data)
        ub.session.commit()
        library = libraries.own(user)
        if library is not None and user.name != old_name:
            libraries.renamed(library, old_name)
    except _Invalid as inv:
        ub.session.rollback()
        return inv.response()
    except IntegrityError as exc:
        ub.session.rollback()
        log.error("An unknown error occurred while changing user: {}".format(str(exc)))
        return api_error("conflict", "The change conflicts with another account", 409)
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return jsonify(serialize_admin_user(user))


@api_v1.route("/admin/users/<int:user_id>", methods=["DELETE"])
@_admin_required
def admin_delete_user(user_id):
    user = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
    if not user:
        return api_error("not_found", "User not found", 404)
    # The same two refusals admin._delete_user raises, reported with their own codes.
    if not _other_admins(user):
        return api_error("last_admin", "No admin user remaining, can't delete user", 400)
    if user.name == "Guest":
        return api_error("guest_protected", "Can't delete Guest User", 400)
    name = user.name if libraries.own(user) else None
    try:
        classic._delete_user(user)
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    if name:
        libraries.drop_folders(name)
    return "", 204


@api_v1.route("/admin/users/<int:user_id>/reset-password", methods=["POST"])
@_admin_required
def admin_reset_password(user_id):
    # admin.reset_user_password: a new random password, sent to the user's e-mail.
    if not ub.session.query(ub.User).filter(ub.User.id == user_id).first():
        return api_error("not_found", "User not found", 404)
    ret, name = helper.reset_password(user_id)
    if ret == 1:
        ub.end_other_sessions(user_id)
        ub.session_commit()
        log.debug("Password for user %s reset", name)
        return jsonify({"reset": True, "user": name})
    if ret == 2:
        return api_error("mail_not_configured", "Please configure the SMTP mail settings.", 409)
    if ret == 3:
        return api_error("no_email", "Password for user {} was not reset because the user has no email address"
                         .format(name), 409)
    log.error("An unknown error occurred. Please try again later.")
    return api_error("reset_failed", "An unknown error occurred. Please try again later.", 500)


@api_v1.route("/admin/users/<int:user_id>/kobo-sync-reset", methods=["POST"])
@_admin_required
def admin_kobo_sync_reset(user_id):
    # admin.ajax_fullsync: forget what was synced so the next Kobo sync sends everything.
    if not ub.session.query(ub.User).filter(ub.User.id == user_id).first():
        return api_error("not_found", "User not found", 404)
    count = ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.user_id == user_id).delete()
    ub.session.query(ub.KoboSentBook).filter(ub.KoboSentBook.user_id == user_id).delete()
    ub.session_commit("{} sync entries deleted".format(count))
    return jsonify({"deleted": count})


# ---------------------------------------------------------------------------
# Basic configuration
# ---------------------------------------------------------------------------

BOOL, INT, STR, SECRET, READONLY = "bool", "int", "str", "secret", "readonly"

# group -> [(api key, config attribute / form field, kind)], in the classic page's order.
BASIC_FIELDS = {
    "server": [
        ("port", "config_port", READONLY),
        ("certfile", "config_certfile", STR),
        ("keyfile", "config_keyfile", STR),
        ("update_channel", "config_updatechannel", INT),
        ("trusted_hosts", "config_trustedhosts", STR),
    ],
    "logging": [
        ("log_level", "config_log_level", INT),
        ("logfile", "config_logfile", STR),
        ("access_log", "config_access_log", BOOL),
        ("access_logfile", "config_access_logfile", STR),
    ],
    "features": [
        ("unicode_filename", "config_unicode_filename", BOOL),
        ("embed_metadata", "config_embed_metadata", BOOL),
        ("uploading", "config_uploading", BOOL),
        ("upload_formats", "config_upload_formats", STR),
        ("anonymous_browsing", "config_anonbrowse", BOOL),
        ("public_registration", "config_public_reg", BOOL),
        ("register_email", "config_register_email", BOOL),
        ("remote_login", "config_remote_login", BOOL),
        ("kobo_sync", "config_kobo_sync", BOOL),
        ("kobo_proxy", "config_kobo_proxy", BOOL),
        ("kobo_sync_magic_shelves", "config_kobo_sync_magic_shelves", BOOL),
        ("external_port", "config_external_port", INT),
        ("hardcover_sync", "config_hardcover_sync", BOOL),
        ("hardcover_annotations_sync", "config_hardcover_annotations_sync", BOOL),
        ("use_goodreads", "config_use_goodreads", BOOL),
        ("goodreads_api_key", "config_goodreads_api_key", SECRET),
        ("reverse_proxy_login", "config_allow_reverse_proxy_header_login", BOOL),
        ("reverse_proxy_header_name", "config_reverse_proxy_login_header_name", STR),
        ("reverse_proxy_auto_create_users", "config_reverse_proxy_auto_create_users", BOOL),
        ("reverse_proxy_access_team_domain", "config_reverse_proxy_access_team_domain", STR),
        ("reverse_proxy_access_aud", "config_reverse_proxy_access_aud", STR),
        ("kobo_pages_column", "config_kobo_pages_cc", INT),
        ("kobo_words_column", "config_kobo_words_cc", INT),
        ("kobo_subtitle_column", "config_kobo_subtitle_cc", INT),
        ("kobo_subtitle_prefix", "config_kobo_subtitle_prefix", STR),
        ("kobo_subtitle_suffix", "config_kobo_subtitle_suffix", STR),
        ("request_url", "config_request_url", STR),
        ("request_label", "config_request_label", STR),
    ],
    # calibre, kepubify and unar/unrar are found automatically: GET /admin/tools shows them.
    "binaries": [
        ("calibre_options", "config_calibre", STR),
    ],
    "security": [
        ("disable_standard_login", "config_disable_standard_login", BOOL),
        ("oauth_group_admin_management", "config_enable_oauth_group_admin_management", BOOL),
        ("ratelimiter", "config_ratelimiter", BOOL),
        ("limiter_uri", "config_limiter_uri", SECRET),
        ("limiter_options", "config_limiter_options", STR),
        ("check_extensions", "config_check_extensions", BOOL),
        ("session_protection", "config_session", INT),
        ("password_policy", "config_password_policy", BOOL),
        ("password_min_length", "config_password_min_length", INT),
        ("password_number", "config_password_number", BOOL),
        ("password_lower", "config_password_lower", BOOL),
        ("password_upper", "config_password_upper", BOOL),
        ("password_character", "config_password_character", BOOL),
        ("password_special", "config_password_special", BOOL),
    ],
    "ldap": [
        ("provider_url", "config_ldap_provider_url", STR),
        ("port", "config_ldap_port", INT),
        ("encryption", "config_ldap_encryption", INT),
        ("cacert_path", "config_ldap_cacert_path", STR),
        ("cert_path", "config_ldap_cert_path", STR),
        ("key_path", "config_ldap_key_path", STR),
        ("authentication", "config_ldap_authentication", INT),
        ("service_username", "config_ldap_serv_username", STR),
        ("service_password", "config_ldap_serv_password_e", SECRET),
        ("dn", "config_ldap_dn", STR),
        ("user_object", "config_ldap_user_object", STR),
        ("openldap", "config_ldap_openldap", BOOL),
        ("auto_create_users", "config_ldap_auto_create_users", BOOL),
        ("group_object_filter", "config_ldap_group_object_filter", STR),
        ("group_name", "config_ldap_group_name", STR),
        ("group_members_field", "config_ldap_group_members_field", STR),
        ("member_user_object", "config_ldap_member_user_object", STR),
    ],
}

# The classic database configuration page; changed through admin.apply_db_configuration.
LIBRARY_FIELDS = [
    ("calibre_dir", "config_calibre_dir", STR),
    ("split_library", "config_calibre_split", BOOL),
    ("split_library_dir", "config_calibre_split_dir", STR),
]

LOGIN_TYPES = {"standard": constants.LOGIN_STANDARD, "ldap": constants.LOGIN_LDAP,
               "oauth": constants.LOGIN_OAUTH}

# Generic OIDC provider: api key -> (form field suffix, oauthblueprints element key, secret)
GENERIC_OAUTH_FIELDS = {
    "client_id": ("client_id", "oauth_client_id", False),
    "client_secret": ("client_secret", "oauth_client_secret", True),
    "metadata_url": ("metadata_url", "metadata_url", False),
    "server_url": ("server_url", "oauth_base_url", False),
    "auth_url": ("auth_url", "oauth_authorize_url", False),
    "token_url": ("token_url", "oauth_token_url", False),
    "userinfo_url": ("userinfo_url", "oauth_userinfo_url", False),
    "scope": ("scope", "scope", False),
    "username_mapper": ("username_mapper", "username_mapper", False),
    "email_mapper": ("email_mapper", "email_mapper", False),
    "login_button": ("login_button", "login_button", False),
    "admin_group": ("admin_group", "oauth_admin_group", False),
}


def _field_value(attr, kind):
    value = getattr(config, attr, None)
    if kind == BOOL:
        return bool(value)
    return value


def _serialize_fields(fields):
    out = {}
    for key, attr, kind in fields:
        if kind == SECRET:
            out[key + "_set"] = bool(getattr(config, attr, None))
        else:
            out[key] = _field_value(attr, kind)
    return out


_OAUTH_COLUMNS = ("oauth_client_id", "oauth_client_secret", "oauth_base_url", "oauth_authorize_url",
                  "oauth_token_url", "oauth_userinfo_url", "oauth_admin_group", "metadata_url", "scope",
                  "username_mapper", "email_mapper", "login_button", "active")


def _oauth_providers():
    """The OAuth blueprints, with their stored settings read back from the oauthProvider table.

    The blueprints are built once at start-up, so after a save (which needs a restart to take
    effect) the table is what holds the values the admin entered.
    """
    elements = []
    for element in list(getattr(classic.oauth_bb, "oauthblueprints", None) or []):
        merged = dict(element)
        row = ub.session.query(ub.OAuthProvider).filter(ub.OAuthProvider.id == element["id"]).first()
        if row is not None:
            for column in _OAUTH_COLUMNS:
                merged[column] = getattr(row, column)
        elements.append(merged)
    return elements


def _serialize_oauth():
    providers = []
    for element in _oauth_providers():
        name = element["provider_name"]
        entry = {"id": element["id"], "provider": name, "active": bool(element.get("active"))}
        if name == "generic":
            for key, (__, ele_key, secret) in GENERIC_OAUTH_FIELDS.items():
                if secret:
                    entry[key + "_set"] = bool(element.get(ele_key))
                else:
                    entry[key] = element.get(ele_key)
        else:
            entry["client_id"] = element.get("oauth_client_id")
            entry["client_secret_set"] = bool(element.get("oauth_client_secret"))
        providers.append(entry)
    return {"redirect_host": getattr(config, "config_oauth_redirect_host", "") or "", "providers": providers}


# Custom column pickers on the basic config: api key -> calibre datatypes it accepts.
COLUMN_FIELDS = {
    "kobo_pages_column": ("int",),
    "kobo_words_column": ("int",),
    "kobo_subtitle_column": ("text", "comments"),
}


def _column_choices(datatypes):
    columns = calibre_db.session.query(db.CustomColumns) \
        .filter(db.CustomColumns.datatype.in_(datatypes), db.CustomColumns.mark_for_delete == 0) \
        .order_by(db.CustomColumns.name).all() if calibre_db.session is not None else []
    return [{"value": 0, "label": "None"}] + [{"value": c.id, "label": c.name} for c in columns]


def _check_columns(group, changes, fields):
    for key, datatypes in fields.items():
        if key in changes and changes[key] not in [c["value"] for c in _column_choices(datatypes)]:
            raise _Invalid("invalid_column", "{}.{} is not a {} custom column".format(
                group, key, " or ".join(datatypes)))


def _basic_config_payload():
    data = {group: _serialize_fields(fields) for group, fields in BASIC_FIELDS.items()}
    data["choices"] = {"features": {key: _column_choices(types) for key, types in COLUMN_FIELDS.items()}}
    login_type = {v: k for k, v in LOGIN_TYPES.items()}.get(config.config_login_type, "standard")
    data["login"] = {"type": login_type,
                     "ldap_available": bool(classic.feature_support.get("ldap")),
                     "oauth_available": bool(classic.feature_support.get("oauth"))}
    data["oauth"] = _serialize_oauth()
    data["library"] = _serialize_fields(LIBRARY_FIELDS)
    data["library"]["configured"] = bool(config.db_configured)
    return data


def _check_value(group, key, kind, value):
    if kind == READONLY:
        raise _Invalid("read_only", "{}.{} can't be changed".format(group, key))
    if kind == BOOL and not isinstance(value, bool):
        raise _Invalid("invalid_value", "{}.{} must be a boolean".format(group, key))
    if kind == INT:
        nullable = (group, key) == ("features", "external_port")
        if not (_is_int(value) or (nullable and value is None)):
            raise _Invalid("invalid_value", "{}.{} must be an integer".format(group, key))
    if kind in (STR, SECRET) and not isinstance(value, str):
        raise _Invalid("invalid_value", "{}.{} must be a string".format(group, key))


def _group_changes(data, group, fields):
    changes = data.get(group, {})
    if not isinstance(changes, dict):
        raise _Invalid("invalid_value", "{} must be an object".format(group))
    known = {key: (attr, kind) for key, attr, kind in fields}
    for key, value in changes.items():
        if key not in known:
            raise _Invalid("unknown_field", "Unknown setting: {}.{}".format(group, key))
        _check_value(group, key, known[key][1], value)
    return changes


def _basic_form(data):
    """The form the classic page would post: current settings overlaid with `data`."""
    to_save = {}
    for group, fields in BASIC_FIELDS.items():
        changes = _group_changes(data, group, fields)
        for key, attr, kind in fields:
            if kind == BOOL:
                if changes.get(key, _field_value(attr, kind)):
                    to_save[attr] = "on"
            elif key in changes:
                value = changes[key]
                to_save[attr] = "" if value is None else str(value)

    # Fields the classic handler reads unconditionally, so they always carry a value.
    if "config_external_port" not in to_save:
        port = config.config_external_port
        to_save["config_external_port"] = "" if port is None else str(port)
    to_save.setdefault("config_password_min_length", str(config.config_password_min_length))
    to_save.setdefault("config_ldap_provider_url", config.config_ldap_provider_url or "")
    member_filter = to_save.get("config_ldap_member_user_object", config.config_ldap_member_user_object)
    to_save["ldap_import_user_filter"] = "1" if member_filter else "0"

    login = data.get("login", {})
    if not isinstance(login, dict) or set(login) - {"type"}:
        raise _Invalid("unknown_field", "login only accepts a type")
    if "type" in login:
        login_type = LOGIN_TYPES.get(login["type"]) if isinstance(login["type"], str) else None
        if login_type is None:
            raise _Invalid("invalid_value", "login.type must be one of: {}".format(", ".join(LOGIN_TYPES)))
        if login_type == constants.LOGIN_LDAP and not classic.feature_support.get("ldap"):
            raise _Invalid("unavailable", "LDAP login is not available on this server")
        if login_type == constants.LOGIN_OAUTH and not classic.feature_support.get("oauth"):
            raise _Invalid("unavailable", "OAuth login is not available on this server")
        to_save["config_login_type"] = str(login_type)

    _oauth_form(data.get("oauth", {}), to_save)
    return to_save


def _oauth_form(oauth, to_save):
    if not isinstance(oauth, dict) or set(oauth) - {"redirect_host", "providers"}:
        raise _Invalid("unknown_field", "oauth accepts redirect_host and providers")
    if "redirect_host" in oauth:
        if not isinstance(oauth["redirect_host"], str):
            raise _Invalid("invalid_value", "oauth.redirect_host must be a string")
        to_save["config_oauth_redirect_host"] = oauth["redirect_host"]
    changes = oauth.get("providers", {})
    if not isinstance(changes, dict):
        raise _Invalid("invalid_value", "oauth.providers must be an object keyed by provider")
    elements = {e["provider_name"]: e for e in _oauth_providers()}
    for name in changes:
        if name not in elements or not isinstance(changes[name], dict):
            raise _Invalid("unknown_field", "Unknown OAuth provider: {}".format(name))
    for name, element in elements.items():
        sent = changes.get(name, {})
        if name == "generic":
            allowed = GENERIC_OAUTH_FIELDS
            for key, (suffix, ele_key, secret) in GENERIC_OAUTH_FIELDS.items():
                value = sent.get(key)
                if value is None or (secret and value == ""):
                    # Left out, or an empty secret: keep what is stored.
                    value = element.get(ele_key)
                to_save["config_generic_oauth_" + suffix] = value
        else:
            allowed = {"client_id": None, "client_secret": None}
            prefix = "config_{}_oauth_".format(element["id"])
            to_save[prefix + "client_id"] = sent.get("client_id", element.get("oauth_client_id"))
            to_save[prefix + "client_secret"] = sent.get("client_secret") or element.get("oauth_client_secret")
        for key, value in sent.items():
            if key not in allowed:
                raise _Invalid("unknown_field", "Unknown setting: oauth.providers.{}.{}".format(name, key))
            if not isinstance(value, str):
                raise _Invalid("invalid_value", "oauth.providers.{}.{} must be a string".format(name, key))


def _library_form(changes):
    to_save = {}
    for key, attr, kind in LIBRARY_FIELDS:
        value = changes.get(key, _field_value(attr, kind))
        if kind == BOOL:
            if value:
                to_save[attr] = "on"
        else:
            to_save[attr] = value or ""
    # Keep the Google Drive state the classic page would post back unchanged.
    if config.config_use_google_drive:
        to_save["config_use_google_drive"] = "on"
    if config.config_google_drive_folder:
        to_save["config_google_drive_folder"] = config.config_google_drive_folder
    return to_save


def _pop_magic_shelves(data):
    """Kobo magic shelf sync sits with the Kobo features but isn't on the classic basic
    config form (classic saves it with the CWA settings), so it is saved on its own."""
    features = data.get("features")
    if not isinstance(features, dict) or "kobo_sync_magic_shelves" not in features:
        return None
    value = features.pop("kobo_sync_magic_shelves")
    if not isinstance(value, bool):
        raise _Invalid("invalid_value", "features.kobo_sync_magic_shelves must be a boolean")
    return value


# Request button (#1297). Not on the classic form, so saved on its own like the above.
REQUEST_FIELDS = (("request_url", "config_request_url"), ("request_label", "config_request_label"))
REQUEST_URL_MAX = 2048
REQUEST_LABEL_MAX = 60


def safe_request_url(value):
    """An http(s) URL or a path on this server ("/request"); anything else (javascript:,
    data:, protocol-relative "//host") is refused. Returns the trimmed URL or None."""
    url = (value or "").strip()
    if not url or len(url) > REQUEST_URL_MAX or any(c in url for c in "\r\n\t\x00 "):
        return None
    if url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    if parts.scheme.lower() in ("http", "https") and parts.netloc:
        return url
    return None


def _pop_request_link(data):
    features = data.get("features")
    if not isinstance(features, dict):
        return {}
    out = {}
    for key, attr in REQUEST_FIELDS:
        if key not in features:
            continue
        value = features.pop(key)
        if not isinstance(value, str):
            raise _Invalid("invalid_value", "features.{} must be a string".format(key))
        value = value.strip()
        if key == "request_url" and value and safe_request_url(value) is None:
            raise _Invalid("invalid_request_url",
                           "features.request_url must be an http(s) address or a path starting with /")
        if key == "request_label" and len(value) > REQUEST_LABEL_MAX:
            raise _Invalid("invalid_value", "features.request_label is too long (at most {} characters)".format(
                REQUEST_LABEL_MAX))
        out[attr] = value
    return out


def _config_failure(code, message):
    # As admin._configuration_result: log, and drop the half-applied in-memory changes.
    log.error(message)
    config.load()
    return api_error(code, message, 400)


@api_v1.route("/admin/config")
@_admin_required
def admin_get_config():
    return jsonify(_basic_config_payload())


def _tool_status(key, label, path, version, used_for):
    from .. import converter
    found = bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)
    if not found:
        version = None
    elif version in (converter._NOT_INSTALLED, converter._EXECUTION_ERROR):
        found, version = False, None
    return {"key": key, "label": label, "path": path or "", "found": found,
            "version": version, "used_for": used_for}


@api_v1.route("/admin/tools")
@_admin_required
def admin_tools():
    """calibre, kepubify and unar/unrar as CWA finds them right now (nothing is configured:
    cps/paths.py looks at the CWA_* overrides, PATH and the usual install places)."""
    from .. import converter
    from . import calibre_setup
    calibre = config.config_converterpath
    tools = [
        _tool_status("calibre", "Calibre", calibre, _short_version(converter.get_calibre_version(), r"calibre ([\d.]+)"),
                     "Importing and converting formats other than EPUB, writing metadata into book files, "
                     "sending to a Kindle when that needs a conversion"),
        _tool_status("kepubify", "Kepubify", config.config_kepubifypath,
                     _short_version(converter.get_kepubify_version(), r"kepubify\s+(v?[\d.]+)"),
                     "Faster KEPUB files for Kobo (Calibre makes them when Kepubify is missing)"),
        _tool_status("rar", "unar / unrar", config.config_rarfile_location,
                     _short_version(converter.get_unar_version(), r"(?:unar v|UNRAR |v)([\d.]+)"),
                     "Reading CBR comics"),
    ]
    return jsonify({"tools": tools, "calibre_dir": config.config_binariesdir or "",
                    "pip_install": calibre_setup.available(),
                    "overrides": ["CWA_CALIBRE_DIR", "CWA_KEPUBIFY_PATH", "CWA_UNRAR_PATH"],
                    # overrides in effect: a wrong one is the first thing to check when a tool is missing
                    "overrides_set": {k: os.environ[k] for k in ("CWA_CALIBRE_DIR", "CWA_KEPUBIFY_PATH",
                                                                 "CWA_UNRAR_PATH") if os.environ.get(k, "").strip()}})


def _short_version(text_out, pattern):
    if not text_out:
        return text_out
    m = re.search(pattern, str(text_out))
    return m.group(1) if m else str(text_out).strip().splitlines()[0][:80]


@api_v1.route("/admin/config", methods=["PATCH"])
@_admin_required
def admin_update_config():
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    known = set(BASIC_FIELDS) | {"login", "oauth", "library"}
    unknown = set(data) - known
    if unknown:
        return api_error("unknown_field", "Unknown settings group: {}".format(", ".join(sorted(unknown))), 400)
    try:
        if "library" in data:
            # The classic library page saves on its own; so does this, to keep a failure
            # in one form from leaving the other half applied.
            if len(data) > 1:
                raise _Invalid("invalid_body", "Send library changes in a request of their own")
            changes = _group_changes(data, "library", LIBRARY_FIELDS)
            form = _library_form(changes)
        else:
            magic_shelves = _pop_magic_shelves(data)
            request_link = _pop_request_link(data)
            form = _basic_form(data)
            _check_columns("features", data.get("features", {}), COLUMN_FIELDS)
    except _Invalid as inv:
        return inv.response()

    if "library" in data:
        try:
            error, gdrive_error, warning = classic.apply_db_configuration(form)
        except (OperationalError, InvalidRequestError) as exc:
            config.load()
            return _db_error(exc)
        if error:
            return _config_failure("invalid_library", error)
        warnings = [w for w in (warning, gdrive_error) if isinstance(w, str) and w]
        return jsonify({"config": _basic_config_payload(), "restart_required": False, "warnings": warnings})

    # The classic LDAP helper saves before it validates, so a rejected LDAP setup would
    # otherwise stay stored (and switch the login type); put those settings back.
    ldap_attrs = ["config_login_type"] + [attr for __, attr, kind in BASIC_FIELDS["ldap"] if kind != SECRET]
    before = {attr: getattr(config, attr) for attr in ldap_attrs}
    error, reboot, warning = classic.apply_basic_configuration(form)
    if error:
        response = _config_failure("invalid_config", error)
        changed = {attr: value for attr, value in before.items() if getattr(config, attr) != value}
        if changed:
            for attr, value in changed.items():
                setattr(config, attr, value)
            config.save()
        return response
    if magic_shelves is not None:
        config.config_kobo_sync_magic_shelves = magic_shelves
        config.save()
    if request_link:
        for attr, value in request_link.items():
            setattr(config, attr, value)
        config.save()
    if warning:
        log.warning(warning)
    return jsonify({"config": _basic_config_payload(), "restart_required": bool(reboot),
                    "warnings": [warning] if warning else []})


# ---------------------------------------------------------------------------
# Registration domains
# ---------------------------------------------------------------------------

def _serialize_domain(entry):
    return {"id": entry.id, "domain": classic.domain_display(entry.domain), "allow": bool(entry.allow)}


def _domain_value(data):
    value = data.get("domain")
    if not isinstance(value, str) or not strip_whitespaces(value):
        raise _Invalid("invalid_domain", "domain must be a non-empty string")
    return classic.domain_pattern(strip_whitespaces(value))


def _domain_taken(pattern, allow, exclude_id=None):
    query = ub.session.query(ub.Registration).filter(ub.Registration.domain == pattern,
                                                     ub.Registration.allow == allow)
    if exclude_id is not None:
        query = query.filter(ub.Registration.id != exclude_id)
    return query.first() is not None


@api_v1.route("/admin/domains")
@_admin_required
def admin_list_domains():
    # admin.list_domain for both lists: e-mail domains allowed / denied for registration.
    entries = ub.session.query(ub.Registration).order_by(ub.Registration.id.asc()).all()
    return jsonify({"allowed": [_serialize_domain(e) for e in entries if e.allow],
                    "denied": [_serialize_domain(e) for e in entries if not e.allow]})


@api_v1.route("/admin/domains", methods=["POST"])
@_admin_required
def admin_add_domain():
    # admin.add_domain; "*" and "?" are wildcards, matching is case-insensitive.
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    if set(data) - {"domain", "allow"}:
        return api_error("unknown_field", "Only domain and allow can be set", 400)
    try:
        pattern = _domain_value(data)
    except _Invalid as inv:
        return inv.response()
    if not isinstance(data.get("allow"), bool):
        return api_error("invalid_allow", "allow must be a boolean", 400)
    allow = int(data["allow"])
    if _domain_taken(pattern, allow):
        return api_error("domain_exists", "This domain is already in the list", 409)
    entry = ub.Registration(domain=pattern, allow=allow)
    try:
        ub.session.add(entry)
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    log.info("Registering Domains added {}".format(pattern))
    return jsonify(_serialize_domain(entry)), 201


@api_v1.route("/admin/domains/<int:domain_id>", methods=["PATCH"])
@_admin_required
def admin_edit_domain(domain_id):
    # admin.edit_domain: only the domain changes, the entry stays in its list.
    entry = ub.session.query(ub.Registration).filter(ub.Registration.id == domain_id).first()
    if not entry:
        return api_error("not_found", "Domain not found", 404)
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    if set(data) - {"domain"}:
        return api_error("unknown_field", "Only domain can be changed", 400)
    try:
        pattern = _domain_value(data)
    except _Invalid as inv:
        return inv.response()
    if _domain_taken(pattern, entry.allow, exclude_id=entry.id):
        return api_error("domain_exists", "This domain is already in the list", 409)
    entry.domain = pattern
    try:
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    log.info("Registering Domains edited {}".format(pattern))
    return jsonify(_serialize_domain(entry))


@api_v1.route("/admin/domains/<int:domain_id>", methods=["DELETE"])
@_admin_required
def admin_delete_domain(domain_id):
    # admin.delete_domain: removing the last allowed domain allows every domain ("*.*") again.
    entry = ub.session.query(ub.Registration).filter(ub.Registration.id == domain_id).first()
    if not entry:
        return api_error("not_found", "Domain not found", 404)
    try:
        ub.session.delete(entry)
        ub.session.commit()
        log.info("Registering Domains deleted {}".format(domain_id))
        classic.ensure_allowed_domain()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return "", 204


# ---------------------------------------------------------------------------
# LDAP user import
# ---------------------------------------------------------------------------

@api_v1.route("/admin/ldap/import", methods=["POST"])
@_admin_required
def admin_ldap_import():
    # admin.import_ldap_users: members of the configured group become users with the
    # new-user defaults; existing names are skipped.
    if not services.ldap:
        return api_error("ldap_unavailable", "LDAP support is not available on this server", 409)
    if config.config_login_type != constants.LOGIN_LDAP:
        return api_error("ldap_not_enabled", "The login type is not LDAP", 409)
    result = classic.run_ldap_import()
    if result["error"]:
        return api_error("ldap_error", result["error"], 502)
    return jsonify({"imported": result["imported"], "skipped": result["skipped"],
                    "failures": [{"user": f["user"], "message": f["message"]} for f in result["failures"]]})


# ---------------------------------------------------------------------------
# Scheduled tasks
# ---------------------------------------------------------------------------

SCHEDULE_TASKS = {
    "generate_book_covers": "schedule_generate_book_covers",
    "metadata_backup": "schedule_metadata_backup",
    "reconnect": "schedule_reconnect",
}


def _schedule_payload():
    return {
        "start_time": config.schedule_start_time,
        "duration": config.schedule_duration,
        "tasks": {key: bool(getattr(config, attr)) for key, attr in SCHEDULE_TASKS.items()},
        "scheduler_available": bool(classic.feature_support.get("scheduler")),
        "active_tasks": len(schedule.active_scheduled_tasks()),
    }


@api_v1.route("/admin/schedule")
@_admin_required
def admin_get_schedule():
    return jsonify(_schedule_payload())


@api_v1.route("/admin/schedule", methods=["PATCH"])
@_admin_required
def admin_update_schedule():
    # admin.update_scheduledtasks: start hour 0-23, duration 1-60 minutes; saving cancels
    # running scheduled tasks and registers them again with the new settings.
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    unknown = set(data) - {"start_time", "duration", "tasks"}
    if unknown:
        return api_error("unknown_field", "Unknown setting: {}".format(sorted(unknown)[0]), 400)
    if "start_time" in data and not (_is_int(data["start_time"]) and 0 <= data["start_time"] <= 23):
        return api_error("invalid_start_time", "Invalid start time for task specified (0-23)", 400)
    if "duration" in data and not (_is_int(data["duration"]) and 0 < data["duration"] <= 60):
        return api_error("invalid_duration", "Invalid duration for task specified (1-60 minutes)", 400)
    try:
        tasks = _bool_map("tasks", data["tasks"], SCHEDULE_TASKS) if "tasks" in data else {}
    except _Invalid as inv:
        return inv.response()
    to_save = {"schedule_start_time": str(data.get("start_time", config.schedule_start_time)),
               "schedule_duration": str(data.get("duration", config.schedule_duration))}
    for key, attr in SCHEDULE_TASKS.items():
        if tasks.get(key, bool(getattr(config, attr))):
            to_save[attr] = "on"
    errors = classic.apply_scheduled_tasks_configuration(to_save)
    if errors:
        config.load()
        return api_error("schedule_not_saved", errors[0], 500)
    return jsonify(_schedule_payload())


@api_v1.route("/admin/schedule/run", methods=["POST"])
@_admin_required
def admin_run_schedule():
    """Run the enabled scheduled tasks now instead of waiting for the start time.

    Not offered by the classic page. Refused while an earlier scheduled run is still
    waiting or running, so the same tasks are never queued twice.
    """
    if not classic.feature_support.get("scheduler"):
        return api_error("scheduler_unavailable", "The task scheduler is not available", 503)
    if schedule.active_scheduled_tasks():
        return api_error("already_running", "Scheduled tasks are already running", 409)
    names = schedule.run_scheduled_tasks_now(getattr(current_user, "name", None))
    return jsonify({"started": names}), 202


@api_v1.route("/admin/schedule/cancel", methods=["POST"])
@_admin_required
def admin_cancel_schedule():
    """Stop the scheduled tasks that are waiting or running, as the end of the window does."""
    return jsonify({"cancelled": schedule.end_scheduled_tasks()})


# ---------------------------------------------------------------------------
# Updates
# ---------------------------------------------------------------------------

UPDATER_DISABLED_MESSAGE = ("The built-in updater is disabled in Calibre-Web Automated; "
                            "to update, pull the new Docker image")


@api_v1.route("/admin/update")
@_admin_required
def admin_update_check():
    if classic.feature_support.get("updater"):
        # admin.get_update_status: the Calibre-Web updater's check of the release channel.
        return jsonify({"updater_available": True,
                        "status": json.loads(updater_thread.get_available_updates("GET") or "{}")})
    # CWA ships without it: compare the installed version with GitHub's newest release
    # (cps.cwa_release). ?force=1 is "Check again".
    from .. import cwa_release
    if request.args.get("notice") in ("1", "true"):
        # The notice on every admin's pages: what the daily check found, without asking anybody.
        return jsonify({"updater_available": False, **cwa_release.notice()})
    info = cwa_release.status(force=request.args.get("force") in ("1", "true"))
    return jsonify({"updater_available": False, "message": UPDATER_DISABLED_MESSAGE, **info})


@api_v1.route("/admin/update", methods=["POST"])
@_admin_required
def admin_update_start():
    if not classic.feature_support.get("updater"):
        return api_error("updater_disabled", UPDATER_DISABLED_MESSAGE, 501)
    # admin.get_updater_status with start=True: wake the updater thread.
    updater_thread.status = 0
    updater_thread.resume()
    return jsonify({"started": True, "status": updater_thread.get_update_status()}), 202


# ---------------------------------------------------------------------------
# UI configuration
# ---------------------------------------------------------------------------

VIEW_FIELDS = [
    ("title", "config_calibre_web_title", STR),
    ("books_per_page", "config_books_per_page", INT),
    ("random_books", "config_random_books", INT),
    ("authors_max", "config_authors_max", INT),
    ("theme", "config_theme", INT),
    ("columns_to_ignore", "config_columns_to_ignore", STR),
    ("read_column", "config_read_column", INT),
    ("restricted_column", "config_restricted_column", INT),
    ("subtitle_column", "config_subtitle_column", INT),
    ("title_regex", "config_title_regex", STR),
]
CONFIG_RESTRICTIONS = {
    "allowed_tags": "config_allowed_tags",
    "denied_tags": "config_denied_tags",
    "allowed_column_values": "config_allowed_column_value",
    "denied_column_values": "config_denied_column_value",
}
VIEW_MINIMUMS = {"books_per_page": 1, "random_books": 1, "authors_max": 0, "read_column": 0,
                 "restricted_column": 0, "subtitle_column": 0}


def _custom_columns(*datatypes):
    return calibre_db.session.query(db.CustomColumns) \
        .filter(db.CustomColumns.datatype.in_(datatypes), db.CustomColumns.mark_for_delete == 0).all()


def _view_config_payload():
    default_role = config.config_default_role or 0
    default_show = config.config_default_show or 0
    defaults = {
        "roles": {name: bool(default_role & bit) for name, bit in ROLE_BITS.items()},
        "sidebar": {name: bool(default_show & bit) for name, bit in SIDEBAR_BITS.items()},
        "locale": config.config_default_locale,
        "default_language": config.config_default_language,
    }
    for key, attr in CONFIG_RESTRICTIONS.items():
        defaults[key] = _split_list(getattr(config, attr, ""))
    # The view form posts every field back; unset strings must still be strings.
    view = {}
    for key, attr, kind in VIEW_FIELDS:
        value = getattr(config, attr, None)
        view[key] = "" if kind == STR and value is None else value
    return {
        "view": view,
        "new_user_defaults": defaults,
        "choices": {
            "read_columns": [{"id": c.id, "name": c.name} for c in _custom_columns("bool")],
            "restricted_columns": [{"id": c.id, "name": c.name} for c in _custom_columns("text", "enumeration")],
            "subtitle_columns": [{"id": c.id, "name": c.name}
                                 for c in _custom_columns("text") + _custom_columns("comments")],
            "locales": sorted(get_available_translations()),
            "languages": [{"code": lang.lang_code, "name": lang.name} for lang in calibre_db.speaking_language()],
        },
    }


@api_v1.route("/admin/view-config")
@_admin_required
def admin_get_view_config():
    return jsonify(_view_config_payload())


@api_v1.route("/admin/view-config", methods=["PATCH"])
@_admin_required
def admin_update_view_config():
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    try:
        if set(data) - {"view", "new_user_defaults"}:
            raise _Invalid("unknown_field", "Unknown settings group: {}".format(
                ", ".join(sorted(set(data) - {"view", "new_user_defaults"}))))
        view = _group_changes(data, "view", VIEW_FIELDS)
        for key, minimum in VIEW_MINIMUMS.items():
            if key in view and view[key] < minimum:
                raise _Invalid("invalid_value", "view.{} must be at least {}".format(key, minimum))
        if "theme" in view and view["theme"] not in (0, 1):
            raise _Invalid("invalid_value", "view.theme must be 0 or 1")
        defaults = data.get("new_user_defaults", {})
        if not isinstance(defaults, dict):
            raise _Invalid("invalid_value", "new_user_defaults must be an object")
        allowed = {"roles", "sidebar", "locale", "default_language"} | set(CONFIG_RESTRICTIONS)
        if set(defaults) - allowed:
            raise _Invalid("unknown_field", "Unknown setting: new_user_defaults.{}".format(
                sorted(set(defaults) - allowed)[0]))
        roles = _bool_map("roles", defaults["roles"], ROLE_BITS) if "roles" in defaults else {}
        sidebar = _bool_map("sidebar", defaults["sidebar"], SIDEBAR_BITS) if "sidebar" in defaults else {}
        for key in ("locale", "default_language"):
            if key in defaults and not isinstance(defaults[key], str):
                raise _Invalid("invalid_value", "new_user_defaults.{} must be a string".format(key))
        if "locale" in defaults and defaults["locale"] not in get_available_translations():
            raise _Invalid("invalid_locale", "No Valid Locale Given")
        if "default_language" in defaults and defaults["default_language"] not in \
                [lang.lang_code for lang in calibre_db.speaking_language()] + ["all"]:
            raise _Invalid("invalid_default_language", "No Valid Book Language Given")
        restrictions = {CONFIG_RESTRICTIONS[k]: _string_list(k, defaults[k])
                        for k in CONFIG_RESTRICTIONS if k in defaults}
        # Checked up front so a bad column never leaves other fields applied in memory.
        if not classic.check_valid_read_column(str(view.get("read_column", config.config_read_column))):
            raise _Invalid("invalid_read_column", "Invalid Read Column")
        if not classic.check_valid_restricted_column(
                str(view.get("restricted_column", config.config_restricted_column))):
            raise _Invalid("invalid_restricted_column", "Invalid Restricted Column")
        if not classic.check_valid_subtitle_column(
                str(view.get("subtitle_column", config.config_subtitle_column))):
            raise _Invalid("invalid_subtitle_column", "Invalid Subtitle Column")
    except _Invalid as inv:
        return inv.response()

    # The complete form the classic page posts: every field, checked roles and sidebar entries.
    to_save = {}
    for key, attr, __ in VIEW_FIELDS:
        value = view.get(key, getattr(config, attr, None))
        to_save[attr] = "" if value is None else str(value)
    to_save["config_default_locale"] = defaults.get("locale", config.config_default_locale)
    to_save["config_default_language"] = defaults.get("default_language", config.config_default_language)
    role = _apply_bits(config.config_default_role or 0, roles, ROLE_BITS)
    for name, bit in ROLE_BITS.items():
        if role & bit:
            to_save[ROLE_FORM_KEYS[name]] = "on"
    show = _apply_bits(config.config_default_show or 0, sidebar, SIDEBAR_BITS)
    for shift in range(1, constants.SIDEBAR_DUPLICATES.bit_length()):
        if show & (1 << shift):
            to_save["show_{}".format(1 << shift)] = "on"
    if show & constants.DETAIL_RANDOM:
        to_save["Show_detail_random"] = "on"

    error = classic.apply_view_configuration(to_save)
    if error:
        config.load()
        return api_error("invalid_config", error, 400)
    if restrictions:
        for attr, value in restrictions.items():
            setattr(config, attr, value)
        config.save()
    return jsonify(_view_config_payload())


# ---------------------------------------------------------------------------
# Mail server
# ---------------------------------------------------------------------------

MAIL_SERVER_TYPES = {"smtp": 0, "gmail": 1}


def _mail_payload():
    size = config.mail_size or 0
    return {
        "server_type": {v: k for k, v in MAIL_SERVER_TYPES.items()}.get(config.mail_server_type, "smtp"),
        "server": config.mail_server,
        "port": config.mail_port,
        "encryption": config.mail_use_ssl,
        "login": config.mail_login,
        "password_set": bool(config.mail_password_e),
        "from": config.mail_from,
        "max_size_mb": size // (1024 * 1024),
        "gmail_authorized": bool(config.mail_gmail_token),
        "gmail_available": bool(classic.feature_support.get("gmail")),
        "configured": bool(config.get_mail_server_configured()),
        "send_title_template": config.config_send_title_template or "",
        "send_title_fields": list(send_title.FIELDS),
        # Where the title gets written from; "" means sent books keep their own title.
        "ebook_meta_path": send_title.ebook_meta_path(config.config_binariesdir),
    }


MAIL_FIELDS = {
    "server_type": None, "server": "mail_server", "port": "mail_port", "encryption": "mail_use_ssl",
    "login": "mail_login", "password": "mail_password_e", "from": "mail_from",
    "max_size_mb": "mail_size", "revoke_gmail": None, "send_title_template": None,
}


@api_v1.route("/admin/mail")
@_admin_required
def admin_get_mail():
    return jsonify(_mail_payload())


@api_v1.route("/admin/mail", methods=["PATCH"])
@_admin_required
def admin_update_mail():
    # admin.update_mailsettings. Gmail sign-in is POST /admin/mail/gmail/authorize;
    # revoking it works here.
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    unknown = set(data) - set(MAIL_FIELDS)
    if unknown:
        return api_error("unknown_field", "Unknown setting: {}".format(sorted(unknown)[0]), 400)
    for key in ("server", "login", "password", "from"):
        if key in data and not isinstance(data[key], str):
            return api_error("invalid_value", "{} must be a string".format(key), 400)
    if "server_type" in data and data["server_type"] not in MAIL_SERVER_TYPES:
        return api_error("invalid_value", "server_type must be smtp or gmail", 400)
    if "port" in data and not (_is_int(data["port"]) and 0 < data["port"] < 65536):
        return api_error("invalid_value", "port must be between 1 and 65535", 400)
    if "encryption" in data and data["encryption"] not in (0, 1, 2):
        return api_error("invalid_value", "encryption must be 0 (none), 1 (STARTTLS) or 2 (SSL/TLS)", 400)
    if "max_size_mb" in data and not (_is_int(data["max_size_mb"]) and data["max_size_mb"] > 0):
        return api_error("invalid_value", "max_size_mb must be a positive integer", 400)
    if "revoke_gmail" in data and not isinstance(data["revoke_gmail"], bool):
        return api_error("invalid_value", "revoke_gmail must be a boolean", 400)
    if "send_title_template" in data:
        if not isinstance(data["send_title_template"], str):
            return api_error("invalid_value", "send_title_template must be a string", 400)
        try:
            title_template = send_title.validate(data["send_title_template"])
        except send_title.TemplateError as exc:
            return api_error("invalid_template", str(exc), 400)
        # A template-only save (its own section on the page) leaves the server settings alone.
        config.config_send_title_template = title_template
        if set(data) == {"send_title_template"}:
            try:
                config.save()
            except (OperationalError, InvalidRequestError) as exc:
                return _db_error(exc)
            return jsonify(_mail_payload())

    to_save = {
        "mail_server_type": str(MAIL_SERVER_TYPES.get(data.get("server_type"), config.mail_server_type)),
        "mail_server": data.get("server", config.mail_server or ""),
        "mail_port": str(data.get("port", config.mail_port)),
        "mail_use_ssl": str(data.get("encryption", config.mail_use_ssl)),
        "mail_login": data.get("login", config.mail_login or ""),
        "mail_from": data.get("from", config.mail_from or ""),
        "mail_size": str(data.get("max_size_mb", (config.mail_size or 0) // (1024 * 1024))),
    }
    if data.get("password"):
        to_save["mail_password_e"] = data["password"]
    classic._config_int(to_save, "mail_server_type")
    if data.get("revoke_gmail"):
        config.mail_gmail_token = {}
        try:
            flag_modified(config, "mail_gmail_token")
        except AttributeError:
            pass
    else:
        classic.apply_smtp_settings(to_save)
    try:
        config.save()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return jsonify(_mail_payload())


@api_v1.route("/admin/mail/title-preview", methods=["POST"])
@_admin_required
def admin_mail_title_preview():
    """What a title template makes of a couple of real books: one in a series, one not."""
    data = _json_body()
    if data is None or not isinstance(data.get("template"), str):
        return api_error("invalid_body", "Expected {\"template\": \"...\"}", 400)
    try:
        template = send_title.validate(data["template"])
    except send_title.TemplateError as exc:
        return api_error("invalid_template", str(exc), 400)
    newest = calibre_db.session.query(db.Books).order_by(db.Books.timestamp.desc())
    samples = [newest.filter(db.Books.series.any()).first(), newest.filter(~db.Books.series.any()).first()]
    return jsonify({"template": template, "samples": [
        {"id": book.id, "title": book.title, "sent": send_title.render_for_book(template, book)}
        for book in samples if book is not None]})


@api_v1.route("/admin/mail/test", methods=["POST"])
@_admin_required
def admin_test_mail():
    # The classic "Save and send test e-mail" button: queued to the admin's own address.
    if not current_user.email:
        return api_error("no_email", "Please configure your e-mail address first...", 400)
    result = helper.send_test_mail(current_user.email, current_user.name)
    if result is not None:
        return api_error("mail_failed", "There was an error sending the Test e-mail: {}".format(result), 500)
    return jsonify({"queued": True, "recipient": current_user.email}), 202


@api_v1.route("/admin/mail/gmail/authorize", methods=["POST"])
@_admin_required
def admin_gmail_authorize():
    """Refresh the stored Gmail sign-in, or start one: then the answer has the address of
    Google's consent page, and POST /admin/mail/gmail/finish takes the address it ends on.

    Google's installed-app flow returns to http://localhost, which only a browser on this host
    could reach; pasting that address back makes it work from anywhere.
    """
    gmail = services.gmail
    if not gmail:
        return api_error("gmail_unavailable", "Gmail support is not available on this server", 501)
    try:
        token = gmail.setup_gmail(config.mail_gmail_token or {}, interactive=False)
    except gmail.GmailNotConfigured as exc:
        return api_error("gmail_not_configured", str(exc), 409)
    except gmail.InteractiveAuthorizationRequired:
        return _start_gmail_consent(gmail)
    except gmail.RefreshError as exc:
        # Google dropped the refresh token (password changed, access removed): sign in again.
        log.error("Gmail sign-in could not be refreshed: %s", exc)
        return _start_gmail_consent(gmail)
    except Exception as exc:  # e.g. network failures
        log.error("Gmail authorization failed: %s", exc)
        return api_error("gmail_error", "Gmail authorization failed: {}".format(exc), 502)
    return _store_gmail(token)


def _start_gmail_consent(gmail):
    try:
        url, started = gmail.start_consent()
    except Exception as exc:
        log.error("Gmail sign-in could not be started: %s", exc)
        return api_error("gmail_error", "Google sign-in could not be started. Check gmail.json: {}".format(exc), 502)
    flask_session["gmail_consent"] = started
    return jsonify({"authorized": False, "consent_url": url, "mail": _mail_payload()})


@api_v1.route("/admin/mail/gmail/finish", methods=["POST"])
@_admin_required
def admin_gmail_finish():
    gmail = services.gmail
    if not gmail:
        return api_error("gmail_unavailable", "Gmail support is not available on this server", 501)
    data = _json_body()
    if data is None or not isinstance(data.get("address"), str):
        return api_error("invalid_body", "Expected {\"address\": \"http://localhost/?...\"}", 400)
    try:
        token = gmail.finish_consent(data["address"], flask_session.get("gmail_consent"))
    except gmail.ConsentRefused as exc:
        return api_error("gmail_refused", str(exc), 400)
    except Exception as exc:
        log.error("Gmail authorization failed: %s", exc)
        return api_error("gmail_error", "Gmail authorization failed: {}".format(exc), 502)
    flask_session.pop("gmail_consent", None)
    return _store_gmail(token)


def _store_gmail(token):
    config.mail_gmail_token = token
    config.mail_server_type = MAIL_SERVER_TYPES["gmail"]
    try:
        config.save()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return jsonify({"authorized": True, "email": token.get("email") or "", "mail": _mail_payload()})


# ---------------------------------------------------------------------------
# Info, logs, restart
# ---------------------------------------------------------------------------

@api_v1.route("/admin/info")
@_admin_required
def admin_info():
    # The classic statistics/about page (about.package_versions) and the admin page header.
    from ..about import collect_stats
    cwa_version, kepubify_version, calibre_version = classic.cwa_get_package_versions()
    return jsonify({
        "versions": {str(k): str(v) for k, v in collect_stats().items()},
        "packages": {"calibre_web_automated": cwa_version.strip(), "kepubify": kepubify_version.strip(),
                     "calibre": calibre_version.strip()},
        "stats": {
            "books": calibre_db.session.query(db.Books).count(),
            "authors": calibre_db.session.query(db.Authors).count(),
            "categories": calibre_db.session.query(db.Tags).count(),
            "series": calibre_db.session.query(db.Series).count(),
            "users": ub.session.query(ub.User).count(),
        },
        "features": {k: bool(v) for k, v in classic.feature_support.items()},
        "library_dir": config.config_calibre_dir,
    })


def _tail(path, lines):
    """The last `lines` lines of `path`, reading at most MAX_LOG_BYTES from its end."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        end = f.tell()
        block = 64 * 1024
        data = b""
        pos = end
        while pos > 0 and data.count(b"\n") <= lines and end - pos < MAX_LOG_BYTES:
            step = min(block, pos, MAX_LOG_BYTES - (end - pos))
            pos -= step
            f.seek(pos)
            data = f.read(step) + data
    text_lines = data.decode("utf-8", errors="replace").splitlines()
    truncated = pos > 0 or len(text_lines) > lines
    return text_lines[-lines:] if lines else [], truncated


@api_v1.route("/admin/logs")
@_admin_required
def admin_logs():
    # The files the classic log viewer (admin.send_logfile) serves.
    name = request.args.get("name", "main")
    raw = request.args.get("lines", str(DEFAULT_LOG_LINES))
    if not raw.isdigit():
        return api_error("invalid_lines", "lines must be a non-negative integer", 400)
    lines = min(int(raw), MAX_LOG_LINES)
    if name == "main" and logger.is_stream(config.config_logfile):
        # CWA streams the main log to the container output; serve what this process has
        # logged since it started instead (the classic viewer shows nothing here).
        content, truncated = logger.RECENT_LOG.tail(lines)
        return jsonify({"name": name, "enabled": True, "source": "memory",
                        "capacity": logger.RECENT_LOG.capacity, "lines": content, "truncated": truncated})
    if name == "main":
        path = logger.get_logfile(config.config_logfile)
        enabled = config.config_logfile not in (logger.LOG_TO_STDOUT, logger.LOG_TO_STDERR)
    elif name == "access":
        path = logger.get_accesslogfile(config.config_access_logfile)
        enabled = bool(config.config_access_log)
    else:
        return api_error("invalid_name", "name must be main or access", 400)
    if path in (logger.LOG_TO_STDOUT, logger.LOG_TO_STDERR) or not os.path.isfile(path):
        return api_error("log_unavailable", "This log is not written to a file", 404)
    try:
        content, truncated = _tail(path, lines)
    except OSError as exc:
        log.error("Could not read log file %s: %s", path, exc)
        return api_error("log_unavailable", "The log file could not be read", 500)
    return jsonify({"name": name, "enabled": enabled, "source": "file", "lines": content, "truncated": truncated})


@api_v1.route("/admin/restart", methods=["POST"])
@_admin_required
def admin_restart():
    classic.stop_server(True)
    return jsonify({"status": "restarting"}), 202


@api_v1.route("/admin/shutdown", methods=["POST"])
@_admin_required
def admin_shutdown():
    classic.stop_server(False)
    return jsonify({"status": "shutting_down"}), 202
