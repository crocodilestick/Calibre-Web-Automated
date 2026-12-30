# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Endpoint shapes follow Calibre-Web NextGen's /api/v1 shelves and magic shelves
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""Shelves and magic shelves.

Reads mirror the classic sidebar (render_template.get_sidebar_config) and
shelf.render_show_shelf: the same visibility check, the same fill_indexpage query and
so the same common_filters. Magic shelves mirror the sidebar list the global
before_request builds (g.magic_shelves_access) and web.render_magic_shelf.

Writes reuse cps/shelf.py's permission checks and helpers (check_shelf_edit_permissions,
shelf_name_is_unique, set_shelf_kobo_sync, delete_shelf_helper, set_shelf_order) and
the validation of the classic JSON magic shelf routes in cps/web.py.
"""

import sys
import time
from functools import wraps

from flask import g, jsonify, request
from flask import session as flask_session
from flask_babel import get_locale
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, InvalidRequestError, OperationalError
from sqlalchemy.orm.attributes import flag_modified

from . import api_v1, api_error, paging
from .serializers import serialize_pagination, serialize_shelf, site_path
from .page_counts import serialize_rows_with_pages
from .sorting import DEFAULT_SORT, SHELF_SORT_ORDERS, SORT_ORDERS, find_order, stored_sort, without_missing_pages
from .. import calibre_db, config, db, isoLanguages, kobo_sync_status, libraries, logger, magic_shelf, ub
from ..cw_login import current_user
from ..libraries import follows_library
from ..pagination import Pagination
from ..shelf import (check_shelf_edit_permissions, check_shelf_view_permissions, delete_shelf_helper,
                     log_shelf_activity, next_shelf_order, set_shelf_kobo_sync, set_shelf_order,
                     shelf_name_is_unique, sync_shelf_book_to_hardcover)
from ..string_helper import strip_whitespaces
from ..usermanagement import login_required_if_no_ano

log = logger.create()

def _visible_counts(shelf_ids):
    """{shelf_id: number of its books this user may see}."""
    if not shelf_ids:
        return {}
    rows = calibre_db.session.query(ub.BookShelf.shelf, func.count(db.Books.id)) \
        .join(db.Books, ub.BookShelf.book_id == db.Books.id) \
        .filter(ub.BookShelf.shelf.in_(shelf_ids)) \
        .filter(calibre_db.common_filters()) \
        .group_by(ub.BookShelf.shelf).all()
    return dict(rows)


def serialize_magic_shelf(shelf, count):
    data = {
        "id": shelf.id,
        "name": magic_shelf.display_name(shelf),
        "icon": shelf.icon,
        "is_public": bool(shelf.is_public),
        "is_system": bool(shelf.is_system),
        "is_owner": shelf.user_id == current_user.id,
        "kobo_sync": bool(shelf.kobo_sync),
        "count": count,
        # Only the owner (or an admin) may edit the rules, so only they see them.
        "rules": shelf.rules if (shelf.user_id == current_user.id or current_user.role_admin()) else None,
    }
    return data


@api_v1.route("/shelves")
@login_required_if_no_ano
@follows_library
def list_shelves():
    # The sidebar's query: own shelves plus public ones, by name.
    shelves = ub.session.query(ub.Shelf).filter(
        ub.shelves_shown(ub.Shelf, current_user)).order_by(ub.Shelf.name).all()
    counts = _visible_counts([s.id for s in shelves])
    return jsonify({"items": [serialize_shelf(s, counts.get(s.id, 0), s.user_id == current_user.id)
                              for s in shelves]})


@api_v1.route("/shelves/<int:shelf_id>")
@login_required_if_no_ano
@follows_library
def get_shelf(shelf_id):
    shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf_id).first()
    if not shelf or not check_shelf_view_permissions(shelf):
        return api_error("not_found", "Shelf does not exist or is not accessible", 404)
    sort = without_missing_pages(request.args.get("sort", "stored"), "stored")
    order = find_order(sort, SHELF_SORT_ORDERS)
    if order is None:
        return api_error("invalid_sort", "Unknown sort: {}".format(sort), 400)
    page, per_page = paging()
    joins = []
    if sort in ("authaz", "authza"):
        # fill_indexpage takes joins in groups of 3, then 2: the series group goes first.
        joins = [db.books_series_link, db.Books.id == db.books_series_link.c.book, db.Series]
    joins += [ub.BookShelf, ub.BookShelf.book_id == db.Books.id]
    entries, __, pagination = calibre_db.fill_indexpage(page, per_page, db.Books,
                                                        ub.BookShelf.shelf == shelf_id,
                                                        order + [ub.BookShelf.order.asc()],
                                                        True, config.config_read_column, *joins, random=False)
    data = serialize_shelf(shelf, pagination.total_count, shelf.user_id == current_user.id)
    data["sort"] = sort
    data["books"] = serialize_pagination(pagination, serialize_rows_with_pages(entries))
    return jsonify(data)


@api_v1.route("/shelves/<int:shelf_id>/downloads")
@login_required_if_no_ano
@follows_library
def shelf_downloads(shelf_id):
    """Every book on the shelf with its format files, like the classic download view
    (shelf.show_simpleshelf, shelfdown.html). Needs the download role."""
    shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf_id).first()
    if not shelf or not check_shelf_view_permissions(shelf):
        return api_error("not_found", "Shelf does not exist or is not accessible", 404)
    if not current_user.role_download():
        return api_error("forbidden", "You are not allowed to download books", 403)
    entries, __, __ = calibre_db.fill_indexpage(1, sys.maxsize, db.Books, ub.BookShelf.shelf == shelf_id,
                                                [ub.BookShelf.order.asc()], True, config.config_read_column,
                                                ub.BookShelf, ub.BookShelf.book_id == db.Books.id, random=False)
    items = []
    for entry in entries:
        book = getattr(entry, "Books", entry)
        items.append({
            "id": book.id,
            "title": book.title,
            "authors": [a.name.replace('|', ',') for a in db._ordered_authors(book)],
            "formats": [{
                "format": d.format,
                "size": d.uncompressed_size,
                "download_url": site_path("/download/{}/{}/{}.{}".format(
                    book.id, d.format.lower(), book.id, d.format.lower().replace("kepub", "kepub.epub"))),
            } for d in book.data],
        })
    return jsonify({"id": shelf.id, "name": shelf.name, "items": items})


@api_v1.route("/magic-shelves")
@login_required_if_no_ano
@follows_library
def list_magic_shelves():
    # Built for the sidebar by the app's before_request: visible, not hidden, sorted
    # by the user's setting, with cached counts that already respect common_filters.
    shelves = getattr(g, "magic_shelves_access", None) or []
    if libraries.chosen():  # the cached counts are for every book
        for shelf in shelves:
            shelf.book_count = magic_shelf.get_book_count_for_magic_shelf(shelf.id)
    return jsonify({"items": [serialize_magic_shelf(s, getattr(s, "book_count", None)) for s in shelves]})


@api_v1.route("/magic-shelves/<int:shelf_id>/books")
@login_required_if_no_ano
@follows_library
def magic_shelf_books(shelf_id):
    shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if not shelf or not ub.shows_shelf(shelf, current_user):
        return api_error("not_found", "Magic shelf does not exist or is not accessible", 404)
    sort = request.args.get("sort", "stored")
    resolved = without_missing_pages(stored_sort("magicshelf") if sort == "stored" else sort)
    order = find_order(resolved)
    if sort != "stored" and order is None:
        return api_error("invalid_sort", "Unknown sort: {}".format(sort), 400)
    page, per_page = paging()
    # `sort` is also the cache key, as in the classic view.
    books, total = magic_shelf.get_books_for_magic_shelf(
        shelf_id, page=page, page_size=per_page,
        sort_order=order or SORT_ORDERS[DEFAULT_SORT], sort_param=sort,
        # Opening the shelf runs its rules, so an edited or just read book shows at once; the
        # stored result keeps the pages after the first in step with it.
        bypass_cache=page == 1 or request.args.get("refresh") == "1")
    counts = flask_session.get("magic_shelf_counts")
    if counts is not None and not libraries.chosen():
        counts[str(shelf_id)] = {"count": total, "timestamp": time.time()}
        flask_session.modified = True
    data = serialize_magic_shelf(shelf, total)
    data["sort"] = sort
    data["books"] = serialize_pagination(Pagination(page, per_page, total), serialize_rows_with_pages(books))
    return jsonify(data)


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------

MAX_BOOK_IDS = 1000
SHELF_NAME_MAX = 100
MAGIC_SHELF_NAME_MAX = 100  # as in web.create_magic_shelf / edit_magic_shelf
MAGIC_SHELF_ICON_MAX = 64
DEFAULT_MAGIC_ICON = "\U0001FA84"  # the classic default, a magic wand


def _user_required(func_):
    """Writes need a real account, as the classic routes' user_login_required does.

    The API gate already let anonymous browsing through; answer it with JSON 401
    instead of the login redirect user_login_required would send.
    """
    @wraps(func_)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated or current_user.is_anonymous:
            return api_error("unauthorized", "Authentication required", 401)
        return func_(*args, **kwargs)
    return wrapper


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _is_bool(value):
    return isinstance(value, bool)


def _book_id_list(value, most=MAX_BOOK_IDS):
    """A list of distinct positive book ids, or None when `value` is not one."""
    if not isinstance(value, list) or (most and len(value) > most):
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in value):
        return None
    return list(dict.fromkeys(value))


def _db_error(exc):
    ub.session.rollback()
    log.error_or_exception("Settings Database error: {}".format(exc))
    return api_error("database_error", "The change could not be saved", 500)


def _editable_shelf(shelf_id):
    """(shelf, None) or (None, error response): 404 when invisible, 403 without edit rights."""
    shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf_id).first()
    if not shelf or not check_shelf_view_permissions(shelf):
        return None, api_error("not_found", "Shelf does not exist or is not accessible", 404)
    if not check_shelf_edit_permissions(shelf):
        return None, api_error("forbidden", "You are not allowed to edit this shelf", 403)
    return shelf, None


def _shelf_response(shelf, status=200):
    count = _visible_counts([shelf.id]).get(shelf.id, 0)
    return jsonify(serialize_shelf(shelf, count, shelf.user_id == current_user.id)), status


def _parse_shelf_fields(data, creating):
    """Validated {name, is_public, kobo_sync} subset of `data`, or an error response."""
    fields = {}
    if "name" in data or creating:
        name = data.get("name")
        if not isinstance(name, str) or not strip_whitespaces(name):
            return None, api_error("invalid_name", "A shelf name is required", 400)
        fields["name"] = strip_whitespaces(name)
        if len(fields["name"]) > SHELF_NAME_MAX:
            return None, api_error("invalid_name", "Shelf name too long (max 100 characters)", 400)
    for key in ("is_public", "kobo_sync"):
        if key in data:
            if not _is_bool(data[key]):
                return None, api_error("invalid_" + key, "{} must be a boolean".format(key), 400)
            fields[key] = data[key]
    return fields, None


@api_v1.route("/shelves", methods=["POST"])
@_user_required
def create_shelf():
    # shelf.create_edit_shelf for a new shelf.
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    fields, error = _parse_shelf_fields(data, creating=True)
    if error:
        return error
    is_public = 1 if fields.get("is_public") else 0
    if is_public and not current_user.role_edit_shelfs():
        return api_error("forbidden", "You are not allowed to create a public shelf", 403)
    if not shelf_name_is_unique(fields["name"], is_public):
        return api_error("duplicate_name", "A {} shelf with the name '{}' already exists".format(
            "public" if is_public else "private", fields["name"]), 409)
    shelf = ub.Shelf()
    try:
        set_shelf_kobo_sync(shelf, fields.get("kobo_sync"))
        shelf.name = fields["name"]
        shelf.is_public = is_public
        shelf.user_id = int(current_user.id)
        ub.session.add(shelf)
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    log.info("Shelf {} created".format(shelf.name))
    return _shelf_response(shelf, 201)


@api_v1.route("/shelves/<int:shelf_id>", methods=["PATCH"])
@_user_required
def update_shelf(shelf_id):
    # shelf.edit_shelf + create_edit_shelf; only the fields sent change.
    shelf, error = _editable_shelf(shelf_id)
    if error:
        return error
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    fields, error = _parse_shelf_fields(data, creating=False)
    if error:
        return error
    is_public = (1 if fields["is_public"] else 0) if "is_public" in fields else shelf.is_public
    if fields.get("is_public") and not current_user.role_edit_shelfs():
        return api_error("forbidden", "You are not allowed to create a public shelf", 403)
    if shelf.is_public and not is_public and shelf.user_id != current_user.id and not current_user.role_admin():
        # It would vanish for everybody but its owner, the one who did it included.
        return api_error("forbidden", "Only the owner of a shelf or an admin can make it private", 403)
    name = fields.get("name", shelf.name)
    if ("name" in fields or "is_public" in fields) and not shelf_name_is_unique(name, is_public, shelf_id):
        return api_error("duplicate_name", "A {} shelf with the name '{}' already exists".format(
            "public" if is_public else "private", name), 409)
    was_synced_public = kobo_sync_status.is_synced_public_shelf(shelf)
    try:
        if "kobo_sync" in fields:
            set_shelf_kobo_sync(shelf, fields["kobo_sync"])
        shelf.name = name
        shelf.is_public = is_public
        kobo_sync_status.public_shelf_sync_changed(shelf, was_synced_public)
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    log.info("Shelf {} changed".format(shelf.name))
    return _shelf_response(shelf)


@api_v1.route("/shelves/<int:shelf_id>", methods=["DELETE"])
@_user_required
def delete_shelf(shelf_id):
    shelf, error = _editable_shelf(shelf_id)
    if error:
        return error
    reason = libraries.needs_shelf(shelf_id)
    if reason:
        return api_error("library_in_use", reason, 409)
    try:
        # Also writes the ShelfArchive row Kobo sync uses to remove the shelf from devices.
        delete_shelf_helper(shelf)
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return "", 204


@api_v1.route("/shelves/<int:shelf_id>/books", methods=["POST"])
@_user_required
def add_shelf_books(shelf_id):
    # shelf.add_to_shelf / add_selected_to_shelf, for several books at once.
    shelf, error = _editable_shelf(shelf_id)
    if error:
        return error
    data = _json_body()
    book_ids = _book_id_list(data.get("book_ids")) if data is not None else None
    if not book_ids:
        return api_error("invalid_book_ids",
                         "book_ids must be a non-empty list of at most {} book ids".format(MAX_BOOK_IDS), 400)
    visible = {b.id: b for b in calibre_db.session.query(db.Books)
               .filter(db.Books.id.in_(book_ids)).filter(calibre_db.common_filters()).all()}
    present = {row.book_id for row in ub.session.query(ub.BookShelf.book_id)
               .filter(ub.BookShelf.shelf == shelf_id, ub.BookShelf.book_id.in_(book_ids))}
    order = next_shelf_order(shelf_id)
    results, added = [], []
    for book_id in book_ids:
        if book_id not in visible:
            results.append({"book_id": book_id, "status": "not_found"})
        elif book_id in present:
            results.append({"book_id": book_id, "status": "already_present"})
        else:
            shelf.books.append(ub.BookShelf(shelf=shelf.id, book_id=book_id, order=order))
            order += 1
            added.append(book_id)
            results.append({"book_id": book_id, "status": "added"})
    if added:
        try:
            ub.session.commit()
        except (OperationalError, InvalidRequestError) as exc:
            return _db_error(exc)
        for book_id in added:
            log_shelf_activity('SHELF_ADD', shelf, book_id, visible[book_id])
            sync_shelf_book_to_hardcover(shelf, visible[book_id])
    data = serialize_shelf(shelf, _visible_counts([shelf.id]).get(shelf.id, 0),
                           shelf.user_id == current_user.id)
    data["results"] = results
    return jsonify(data)


@api_v1.route("/shelves/<int:shelf_id>/books/<int:book_id>", methods=["DELETE"])
@_user_required
def remove_shelf_book(shelf_id, book_id):
    # shelf.remove_from_shelf
    shelf, error = _editable_shelf(shelf_id)
    if error:
        return error
    entry = ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelf_id,
                                                  ub.BookShelf.book_id == book_id).first()
    visible = calibre_db.session.query(db.Books.id).filter(db.Books.id == book_id) \
        .filter(calibre_db.common_filters()).first()
    if entry is None or visible is None:
        return api_error("not_found", "The book is not on this shelf", 404)
    try:
        ub.session.delete(entry)
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    log_shelf_activity('SHELF_REMOVE', shelf, book_id)
    return "", 204


@api_v1.route("/shelves/<int:shelf_id>/order", methods=["PUT"])
@_user_required
def order_shelf_books(shelf_id):
    """The classic order page's save: positions 0.. in the order given.

    Books on the shelf that the list leaves out (for example ones this user's filters
    hide) keep their relative order after the listed ones, so a filtered user can
    reorder what they see without dropping anything.
    """
    shelf, error = _editable_shelf(shelf_id)
    if error:
        return error
    data = _json_body()
    # A shelf may hold more books than one request may add.
    book_ids = _book_id_list(data.get("book_ids"), most=None) if data is not None else None
    if book_ids is None:
        return api_error("invalid_book_ids", "book_ids must be a list of book ids", 400)
    current = [row.book_id for row in ub.session.query(ub.BookShelf.book_id)
               .filter(ub.BookShelf.shelf == shelf_id).order_by(ub.BookShelf.order.asc())]
    on_shelf = {row.id for row in calibre_db.session.query(db.Books.id)
                .filter(db.Books.id.in_(current)).filter(calibre_db.common_filters())}
    unknown = [b for b in book_ids if b not in on_shelf]
    if unknown:
        return api_error("invalid_book_ids", "Not on this shelf: {}".format(
            ", ".join(str(b) for b in unknown)), 400)
    listed = set(book_ids)
    positions = {book_id: pos for pos, book_id in enumerate(book_ids + [b for b in current if b not in listed])}
    try:
        set_shelf_order(shelf_id, positions.__getitem__)
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return jsonify({"id": shelf.id, "book_ids": book_ids})


# Magic shelves -------------------------------------------------------------

def _system_template_key(shelf):
    """The SYSTEM_SHELF_TEMPLATES key of a system shelf, matched by name as the sidebar does."""
    if not shelf.is_system:
        return None
    return next((key for key, template in magic_shelf.SYSTEM_SHELF_TEMPLATES.items()
                 if template["name"] == shelf.name), None)


def _visible_magic_shelf(shelf_id):
    shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if shelf and ub.shows_shelf(shelf, current_user):
        return shelf
    return None


def _magic_not_found():
    return api_error("not_found", "Magic shelf does not exist or is not accessible", 404)


def _invalidate_magic_caches(shelf_id):
    """What web.edit_magic_shelf clears: the stored query cache and this session's sidebar count."""
    ub.session.query(ub.MagicShelfCache).filter_by(shelf_id=shelf_id).delete()
    counts = flask_session.get("magic_shelf_counts")
    if counts and str(shelf_id) in counts:
        del counts[str(shelf_id)]
        flask_session.modified = True


def _parse_magic_fields(data, creating):
    fields = {}
    if "name" in data or creating:
        name = data.get("name")
        name = strip_whitespaces(name) if isinstance(name, str) else ""
        if not name:
            return None, api_error("invalid_name", "A shelf name is required", 400)
        if len(name) > MAGIC_SHELF_NAME_MAX:
            return None, api_error("invalid_name", "Shelf name too long (max 100 characters)", 400)
        fields["name"] = name
    if "rules" in data or creating:
        rules = data.get("rules")
        if not isinstance(rules, dict) or not isinstance(rules.get("rules"), list) or not rules["rules"]:
            return None, api_error("invalid_rules", "Rules are required", 400)
        try:
            built = magic_shelf.build_query_from_rules(rules, user_id=current_user.id) \
                if magic_shelf.well_formed(rules) else None
        except Exception:  # malformed nested structures
            built = None
        if built is None:
            return None, api_error("invalid_rules", "Invalid rules format", 400)
        fields["rules"] = rules
    if "icon" in data:
        icon = data["icon"]
        if (icon is not None and not isinstance(icon, str)) or (icon and len(icon) > MAGIC_SHELF_ICON_MAX):
            return None, api_error("invalid_icon", "icon must be a short string", 400)
        if icon and icon.startswith(magic_shelf.LINE_ICON_PREFIX) and not magic_shelf.parse_line_icon(icon):
            return None, api_error("invalid_icon", "Unknown line icon '{}'".format(icon), 400)
        fields["icon"] = icon or DEFAULT_MAGIC_ICON
    for key in ("is_public", "kobo_sync"):
        if key in data:
            if not _is_bool(data[key]):
                return None, api_error("invalid_" + key, key + " must be a boolean", 400)
            fields[key] = data[key]
    return fields, None


def _magic_name_taken(user_id, name, exclude_id=None):
    # ub.MagicShelf is unique on (user_id, name, is_system); classic answers that with a 500.
    query = ub.session.query(ub.MagicShelf.id).filter(ub.MagicShelf.user_id == user_id,
                                                      ub.MagicShelf.name == name,
                                                      ub.MagicShelf.is_system == False)  # noqa: E712
    if exclude_id is not None:
        query = query.filter(ub.MagicShelf.id != exclude_id)
    return query.first() is not None


def _magic_response(shelf, status=200):
    return jsonify(serialize_magic_shelf(shelf, magic_shelf.get_book_count_for_magic_shelf(shelf.id))), status


@api_v1.route("/magic-shelves", methods=["POST"])
@_user_required
def create_magic_shelf():
    # web.create_magic_shelf
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    fields, error = _parse_magic_fields(data, creating=True)
    if error:
        return error
    if fields.get("is_public") and not current_user.role_edit_shelfs():
        return api_error("forbidden", "You are not allowed to create a public shelf", 403)
    if _magic_name_taken(current_user.id, fields["name"]):
        return api_error("duplicate_name", "You already have a magic shelf named '{}'".format(fields["name"]), 409)
    shelf = ub.MagicShelf(name=fields["name"], user_id=current_user.id, rules=fields["rules"],
                          icon=fields.get("icon") or DEFAULT_MAGIC_ICON,
                          kobo_sync=bool(fields.get("kobo_sync")),
                          is_public=1 if fields.get("is_public") else 0)
    try:
        ub.session.add(shelf)
        ub.session.commit()
    except (OperationalError, InvalidRequestError, IntegrityError) as exc:
        return _db_error(exc)
    log.info(f"User {current_user.id} created magic shelf '{shelf.name}' (ID: {shelf.id})")
    return _magic_response(shelf, 201)


MAGIC_PREVIEW_SAMPLE = 12


@api_v1.route("/magic-shelves/preview", methods=["POST"])
@_user_required
def preview_magic_shelf():
    """web.preview_magic_shelf: what unsaved rules would match, without storing anything.

    Body: {"rules": {...}, "shelf_id": optional}. With shelf_id the rules are evaluated for
    that shelf's owner (an admin editing someone's shelf sees what its owner will see), as
    get_books_for_magic_shelf does. Answers {"count", "books": newest first, at most 12}.
    """
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    rules = data.get("rules")
    if not isinstance(rules, dict) or not isinstance(rules.get("rules"), list) or not rules["rules"]:
        return api_error("invalid_rules", "Rules are required", 400)
    owner_id = current_user.id
    shelf_id = data.get("shelf_id")
    if shelf_id is not None:
        shelf = ub.session.query(ub.MagicShelf).get(shelf_id) if isinstance(shelf_id, int) else None
        if not shelf or (shelf.user_id != current_user.id and not current_user.role_admin()):
            return _magic_not_found()
        owner_id = shelf.user_id
    try:
        built = magic_shelf.build_query_from_rules(rules, user_id=owner_id) if magic_shelf.well_formed(rules) else None
    except Exception:  # malformed nested structures
        built = None
    if built is None:
        return api_error("invalid_rules", "Invalid rules format", 400)
    query = calibre_db.session.query(db.Books).filter(built).filter(calibre_db.common_filters())
    try:
        total = query.count()
        books = query.order_by(db.Books.timestamp.desc()).limit(MAGIC_PREVIEW_SAMPLE).all()
    except (OperationalError, InvalidRequestError) as exc:
        log.error("Magic shelf preview failed: %s", exc)
        return api_error("invalid_rules", "These rules could not be run", 400)
    return jsonify({"count": total, "books": serialize_rows_with_pages(books)})


RULE_VALUES_LIMIT = 50


def _rule_value_columns(field):
    """(relationship of Books, value column) a rule field takes its values from, or None."""
    if field in ("author", "tag", "series", "publisher", "language", "format"):
        model, column = magic_shelf.FIELD_MAP[field]
        return getattr(db.Books, magic_shelf.RELATIONSHIP_MAP[field]), getattr(model, column)
    if field.startswith("cc_") and field[3:].isdigit():
        known = calibre_db.get_cc_columns(config, filter_config_custom_read=True)
        column = next((c for c in known if c.id == int(field[3:]) and c.datatype == "text"), None)
        relationship = getattr(db.Books, "custom_column_{}".format(column.id), None) if column else None
        if relationship is not None and column.id in db.cc_classes:
            return relationship, db.cc_classes[column.id].value
    return None


@api_v1.route("/magic-shelves/values")
@_user_required
def magic_shelf_values():
    """The values a field has in the library, for the suggestions of the rule editor and the
    book edit page.

    ?field=author|tag|series|publisher|language|format|cc_<id of a text column>&q=part of a
    name. Answers {"field", "total", "items": [{"value", "label", "count"}]}, at most 50 items:
    names that start with q first, then the ones with most books. Only books the user may see
    count, so a name that only hidden books have never shows. With all=1, field=language goes on
    to every other known language, with count 0: a book may be the first in its language.
    """
    result = field_values(request.args.get("field") or "", request.args.get("q"),
                          every_language=request.args.get("all") == "1")
    if result is None:
        return api_error("invalid_field", "This field has no list of values", 400)
    return jsonify(result)


def field_values(field, term, *where, every_language=False, archived=False):
    """magic_shelf_values' answer, counting only the books that meet the conditions; None for a
    field without a list. archived: count archived books too, as the search shows them."""
    columns = _rule_value_columns(field)
    if columns is None:
        return None
    relationship, column = columns
    rows = calibre_db.session.query(column, func.count(db.Books.id.distinct())) \
        .select_from(db.Books).join(relationship) \
        .filter(calibre_db.common_filters(archived), *where) \
        .group_by(column).all()
    items = []
    for value, count in rows:
        if not value:
            continue
        label = value
        if field == "author":
            value = label = value.replace("|", ",")  # calibre keeps a comma in a name as "|"
        elif field == "language":
            label = isoLanguages.get_language_name(get_locale(), value)
        items.append({"value": value, "label": label, "count": count})
    if field == "language" and every_language:
        present = {i["value"] for i in items}
        items += [{"value": code, "label": name, "count": 0}
                  for code, name in (isoLanguages.get_language_names(get_locale()) or {}).items() if code not in present]
    # Matched here and not in SQL, whose LIKE only ignores the case of plain ASCII letters.
    term = strip_whitespaces(term or "").casefold()
    if term:
        # A language is found by its code too, which then comes first. "pokemon" finds "Pokémon",
        # as the search does: not finding it would have people add a second one.
        plain = db.lcase(term)
        items = [i for i in items if term in i["label"].casefold() or (plain.strip() and plain in db.lcase(i["label"]))
                 or (field == "language" and term == i["value"])]
    items.sort(key=lambda i: (field != "language" or term != i["value"],
                              not i["label"].casefold().startswith(term), -i["count"], i["label"].casefold()))
    return {"field": field, "total": len(items), "items": items[:RULE_VALUES_LIMIT]}


@api_v1.route("/magic-shelves/<int:shelf_id>", methods=["PATCH"])
@_user_required
def update_magic_shelf(shelf_id):
    # web.edit_magic_shelf: the owner or an admin may edit.
    shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if not shelf or not (ub.shows_shelf(shelf, current_user) or current_user.role_admin()):
        return _magic_not_found()
    if shelf.user_id != current_user.id and not current_user.role_admin():
        return api_error("forbidden", "You are not allowed to edit this magic shelf", 403)
    data = _json_body()
    if data is None:
        return api_error("invalid_body", "Expected a JSON object", 400)
    fields, error = _parse_magic_fields(data, creating=False)
    if error:
        return error
    if fields.get("name") == magic_shelf.display_name(shelf):
        # Unchanged, maybe the translated name of a built-in shelf: the stored one stays.
        del fields["name"]
    if "is_public" in fields and fields["is_public"] != (shelf.is_public == 1) \
            and not current_user.role_edit_shelfs():
        return api_error("forbidden", "Permission denied to change public status", 403)
    if "name" in fields and _magic_name_taken(shelf.user_id, fields["name"], exclude_id=shelf.id) \
            and not shelf.is_system:
        return api_error("duplicate_name", "A magic shelf named '{}' already exists".format(fields["name"]), 409)
    try:
        for key in ("name", "rules", "icon"):
            if key in fields:
                setattr(shelf, key, fields[key])
        if "is_public" in fields:
            shelf.is_public = 1 if fields["is_public"] else 0
        if "kobo_sync" in fields:
            shelf.kobo_sync = bool(fields["kobo_sync"])
        flag_modified(shelf, "rules")
        _invalidate_magic_caches(shelf.id)
        ub.session.commit()
    except (OperationalError, InvalidRequestError, IntegrityError) as exc:
        return _db_error(exc)
    log.info(f"User {current_user.id} updated magic shelf {shelf_id} ('{shelf.name}')")
    return _magic_response(shelf)


@api_v1.route("/magic-shelves/<int:shelf_id>", methods=["DELETE"])
@_user_required
def delete_magic_shelf(shelf_id):
    # web.delete_magic_shelf: the owner, or anyone with the edit-shelves role for a public one.
    shelf = _visible_magic_shelf(shelf_id)
    if not shelf:
        return _magic_not_found()
    if shelf.user_id != current_user.id and not current_user.role_edit_shelfs():
        return api_error("forbidden", "You are not allowed to delete this magic shelf", 403)
    if shelf.is_system:
        return api_error("system_shelf",
                         "System shelves cannot be deleted. You can hide them instead.", 400)
    try:
        _invalidate_magic_caches(shelf_id)
        ub.session.query(ub.HiddenMagicShelfTemplate).filter_by(shelf_id=shelf_id).delete()
        ub.session.delete(shelf)
        ub.session.commit()
    except (OperationalError, InvalidRequestError, IntegrityError) as exc:
        return _db_error(exc)
    log.info(f"User {current_user.id} deleted magic shelf {shelf_id}")
    return "", 204


def _set_magic_hidden(shelf_id, hidden):
    """web.hide_magic_shelf / unhide_magic_shelf for other users' public shelves; for the
    user's own system shelves the template-key row the profile page writes."""
    shelf = _visible_magic_shelf(shelf_id)
    if not shelf:
        return _magic_not_found()
    if shelf.user_id == current_user.id:
        template_key = _system_template_key(shelf)
        if template_key is None:
            return api_error("own_shelf", "You cannot hide your own shelves. Delete them instead.", 400)
        identity = {"template_key": template_key}
    else:
        identity = {"shelf_id": shelf_id}
    rows = ub.session.query(ub.HiddenMagicShelfTemplate).filter_by(user_id=current_user.id, **identity)
    try:
        if not hidden:
            rows.delete(synchronize_session=False)
        elif rows.first() is None:
            ub.session.add(ub.HiddenMagicShelfTemplate(user_id=current_user.id, **identity))
        ub.session.commit()
    except (OperationalError, InvalidRequestError, IntegrityError) as exc:
        return _db_error(exc)
    log.info(f"User {current_user.id} {'hid' if hidden else 'unhid'} magic shelf {shelf_id}")
    return jsonify({"id": shelf_id, "is_hidden": hidden})


@api_v1.route("/magic-shelves/<int:shelf_id>/hide", methods=["POST"])
@_user_required
def hide_magic_shelf(shelf_id):
    return _set_magic_hidden(shelf_id, True)


@api_v1.route("/magic-shelves/<int:shelf_id>/unhide", methods=["POST"])
@_user_required
def unhide_magic_shelf(shelf_id):
    return _set_magic_hidden(shelf_id, False)
