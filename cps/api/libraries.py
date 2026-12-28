# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Libraries: adding and removing books, offers from other people, and the administrator's page.

The rules are in cps/libraries.py. /auth/me lists the libraries an account can switch to and the
ones it can put books into; children and the libraries they see are set with
PATCH /admin/users/<id> (is_child, check_uploads, libraries, approvers).
"""

from flask import jsonify, request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, InvalidRequestError, OperationalError

from . import api_v1, api_error
from .admin import _admin_required, _db_error
from .page_counts import serialize_rows_with_pages
from .. import book_filter, calibre_db, constants, db, libraries, logger, magic_shelf, ub
from ..cw_login import current_user
from ..string_helper import strip_whitespaces
from ..usermanagement import login_required_if_no_ano

log = logger.create()

NAME_MAX = 60
ICON_MAX = 100
MAX_BOOKS = 1000


def _kind(library, user):
    if library.owner_id is None:
        return "shared"
    return "own" if library.owner_id == user.id else "person"


def serialize_library(library, user=None):
    user = user or current_user
    return {"id": library.id, "name": libraries.name_of(library), "icon": library.icon or "",
            "kind": _kind(library, user), "is_private": bool(library.is_private),
            "can_change": libraries.may_change(user, library)}


def library_state(user):
    """What /auth/me says about libraries. ``library_targets[].asks``: the owner is asked first."""
    first = libraries.default(user)
    return {"is_child": user.limited(),
            "libraries": [serialize_library(library, user) for library in libraries.choices(user)],
            "default_library": first.id if first else None,
            "library_targets": [{**serialize_library(library, user), "asks": asks}
                                for library, asks in libraries.targets(user)],
            "library_offers": len(_open_offers(user)),
            "uploads_checked": libraries.checks_uploads(user),
            "child_requests": count_child_requests(user),
            "child_uploads": count_child_uploads(user)}


def count_child_uploads(user):
    """How many uploads of children wait for this account's answer."""
    return len(_still_here(libraries.child_uploads(user)))


def count_child_requests(user):
    """How many requests of children wait for this account's answer."""
    children = libraries.answers_for(user)
    if not children:
        return 0
    try:
        import cwa_external_downloads as downloads
        return downloads.list_requests(children, limit=1, waiting=True)[1]
    except Exception as ex:  # noqa: BLE001 - cwa.db may be busy; the page itself must load
        log.warning("Could not count the children's requests: %s", ex)
        return 0


def _book_ids(data):
    """The ids of a body, or None."""
    ids = data.get("book_ids") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not ids or len(ids) > MAX_BOOKS \
            or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return None
    return sorted(set(ids))


def _bad_ids():
    return api_error("invalid_book_ids", "book_ids must list 1 to {} books".format(MAX_BOOKS), 400)


def _visible_books(ids):
    return calibre_db.session.query(db.Books).filter(
        db.Books.id.in_(ids), calibre_db.common_filters(allow_show_archived=True)).all()


# ---------------------------------------------------------------------------
# Books in and out
# ---------------------------------------------------------------------------

@api_v1.route("/libraries/add", methods=["POST"])
@login_required_if_no_ano
def libraries_add():
    """Put books into libraries: {book_ids, libraries}. Answers the ids that got them and the
    ones whose owner is asked first."""
    data = request.get_json(silent=True)
    ids = _book_ids(data)
    if ids is None:
        return _bad_ids()
    try:
        wanted = libraries.checked_targets(current_user, data.get("libraries"))
    except libraries.NotATarget as exc:
        return api_error("invalid_library", str(exc), 400)
    books = _visible_books(ids)
    if not books:
        return api_error("not_found", "No such book", 404)
    try:
        added, offered = libraries.put(current_user, books, wanted)
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return jsonify({"added": added, "offered": offered, "books": len(books)})


@api_v1.route("/libraries/<int:library_id>/remove", methods=["POST"])
@login_required_if_no_ano
def libraries_remove(library_id):
    """Take books out of one library: {book_ids}. They stay in every other one. With
    "check": true nothing changes and the answer says how many are on this account's Kobo."""
    data = request.get_json(silent=True)
    ids = _book_ids(data)
    if ids is None:
        return _bad_ids()
    library = libraries.get(library_id)
    if library is None or not libraries.may_change(current_user, library):
        return api_error("not_found", "This library is gone, or you can't change it", 404)
    if data.get("check") is True:
        on_kobo = 0
        if library.owner_id == current_user.id and not current_user.kobo_only_shelves_sync:
            on_kobo = ub.session.query(func.count(ub.KoboSyncedBooks.book_id.distinct())).filter(
                ub.KoboSyncedBooks.user_id == current_user.id, ub.KoboSyncedBooks.book_id.in_(ids)).scalar()
        return jsonify({"on_kobo": on_kobo})
    books = _visible_books(ids)
    try:
        libraries.take_out(current_user, books, library)
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    return jsonify({"removed": len(books)})


def book_libraries(book, user):
    """For a book's page: the libraries that hold it, of those this account may know about, and
    who added it. A child only learns whether it is in its own."""
    if user.is_anonymous:
        return {"in_libraries": [], "added_by": None}
    known = {library.id: library for library in libraries.choices(user)}
    if not user.limited():
        known.update({library.id: library for library, _asks in libraries.targets(user) if not library.is_private
                      or library.owner_id == user.id})
    mine = libraries.own(user)
    if mine is not None:
        known[mine.id] = mine
    inside = libraries.of_book(book.id, known.values())
    return {"in_libraries": [serialize_library(library, user) for library in inside],
            "added_by": None if user.limited() else libraries.added_by(book.id, book.uuid)}


# ---------------------------------------------------------------------------
# Offers
# ---------------------------------------------------------------------------

def _open_offers(user):
    """[(row, name of who offers, book)] of the books that are still there and not held for review."""
    return _still_here(libraries.offers(user))


def _still_here(found):
    """Rows that start with a LibraryBook, each with its book at the end; without the ones whose
    book is gone or held for review."""
    if not found:
        return []
    with book_filter.whole_library():
        books = {book.id: book for book in calibre_db.session.query(db.Books).filter(
            db.Books.id.in_({row[0].book_id for row in found}), calibre_db.not_held()).all()}
    return [(*row, books[row[0].book_id]) for row in found
            if row[0].book_id in books and books[row[0].book_id].uuid == row[0].book_uuid]


@api_v1.route("/libraries/offers")
@login_required_if_no_ano
def libraries_offers():
    """Books other people put forward for your library, and who you always accept from."""
    found = _open_offers(current_user)
    with book_filter.whole_library():
        shown = serialize_rows_with_pages([book for _row, _name, book in found])
    trusted = ub.session.query(ub.User.id, ub.User.name).join(
        ub.LibraryTrust, ub.LibraryTrust.from_user_id == ub.User.id).filter(
        ub.LibraryTrust.user_id == current_user.id).order_by(ub.User.name)
    return jsonify({
        "items": [{"book": book, "from": {"id": row.by_user_id, "name": name} if name else None, "at": row.at}
                  for (row, name, _book), book in zip(found, shown)],
        "trusted": [{"id": user_id, "name": name} for user_id, name in trusted]})


@api_v1.route("/libraries/offers", methods=["POST"])
@login_required_if_no_ano
def libraries_answer():
    """{book_ids, accept}. "No" is remembered: the same book isn't offered again."""
    data = request.get_json(silent=True)
    ids = _book_ids(data)
    if ids is None:
        return _bad_ids()
    if not isinstance(data.get("accept"), bool):
        return api_error("invalid_value", "accept must be true or false", 400)
    try:
        answered = libraries.answer(current_user, ids, data["accept"])
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    if data["accept"] and answered:
        _auto_send(_visible_books(answered), current_user)
    return jsonify({"answered": answered, "left": len(_open_offers(current_user))})


@api_v1.route("/libraries/child-uploads")
@login_required_if_no_ano
def libraries_child_uploads():
    """What children uploaded and this adult is to look at first."""
    found = _still_here(libraries.child_uploads(current_user))
    with book_filter.whole_library():
        shown = serialize_rows_with_pages([row[-1] for row in found])
    return jsonify({"items": [{"book": book, "child": {"id": child_id, "name": name}, "at": row.at}
                              for (row, name, child_id, _book), book in zip(found, shown)]})


@api_v1.route("/libraries/child-uploads", methods=["POST"])
@login_required_if_no_ano
def libraries_answer_uploads():
    """{child, book_ids, accept}. A book that is turned down stays in CWA, out of the child's
    sight."""
    data = request.get_json(silent=True)
    ids = _book_ids(data)
    if ids is None:
        return _bad_ids()
    if not isinstance(data.get("accept"), bool):
        return api_error("invalid_value", "accept must be true or false", 400)
    child = ub.session.query(ub.User).filter(ub.User.id == data.get("child")).first() \
        if type(data.get("child")) is int else None
    if child is None or child.id not in libraries.answers_for(current_user):
        return api_error("not_found", "No such child", 404)
    try:
        answered = libraries.answer_uploads(current_user, child.id, ids, data["accept"])
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    if data["accept"] and answered:
        with book_filter.whole_library():
            _auto_send(calibre_db.session.query(db.Books).filter(db.Books.id.in_(answered)).all(), child)
    return jsonify({"answered": answered, "left": count_child_uploads(current_user)})


@api_v1.route("/libraries/my-uploads")
@login_required_if_no_ano
def libraries_my_uploads():
    """For a child: its uploads that wait for a grown-up, and the latest that were turned down.
    Only the titles, because the rest of the book isn't theirs to see yet, and who said no."""
    if not current_user.limited() or current_user.is_anonymous:
        return jsonify({"items": []})
    rows = libraries.own_uploads(current_user)
    with book_filter.whole_library():
        titles = {(book_id, uuid): title for book_id, uuid, title in calibre_db.session.query(
            db.Books.id, db.Books.uuid, db.Books.title).filter(db.Books.id.in_([row.book_id for row in rows]))}
    names = dict(ub.session.query(ub.User.id, ub.User.name).filter(
        ub.User.id.in_({row.by_user_id for row in rows if row.state == libraries.DECLINED})).all())
    items = [{"title": titles[(row.book_id, row.book_uuid)], "waiting": row.state == libraries.OFFERED, "at": row.at,
              "denied_by": names.get(row.by_user_id)}
             for row in rows if (row.book_id, row.book_uuid) in titles]
    declined = [item for item in items if not item["waiting"]][:10]
    return jsonify({"items": [item for item in items if item["waiting"]] + declined})


def _auto_send(books, user):
    """New books go to the e-reader of people who turned that on; these are new to them."""
    if not (user.auto_send_enabled and user.kindle_mail):
        return
    from ..services.worker import WorkerThread
    from ..tasks.auto_send import TaskAutoSend
    for book in books:
        WorkerThread.add(user.name, TaskAutoSend(
            "Auto-sending '{}' to user's eReader(s)".format(book.title), book.id, user.id, 0), hidden=False)


@api_v1.route("/libraries/trust/<int:user_id>", methods=["PUT", "DELETE"])
@login_required_if_no_ano
def libraries_trust(user_id):
    """Always accept books from this person (PUT), or ask again (DELETE)."""
    if libraries.own(current_user) is None or current_user.limited():
        return api_error("no_library", "You have no library of your own", 409)
    if request.method == "PUT" and (user_id == current_user.id or not ub.session.query(ub.User.id).filter(
            ub.User.id == user_id, ub.User.is_child == False).first()):  # noqa: E712
        return api_error("not_found", "No such person", 404)
    libraries.trust(current_user, user_id, request.method == "PUT")
    if request.method == "PUT":  # what already waits from them goes in too
        waiting = [row.book_id for row, _name in libraries.offers(current_user) if row.by_user_id == user_id]
        libraries.answer(current_user, waiting, True)
    ub.session.commit()
    return "", 204


@api_v1.route("/libraries/own", methods=["PATCH"])
@login_required_if_no_ano
def libraries_own():
    """{is_private}: keep the books that are only in your library to yourself."""
    data = request.get_json(silent=True)
    mine = libraries.own(current_user)
    if mine is None or current_user.limited():
        return api_error("no_library", "You have no library of your own", 409)
    if not isinstance(data, dict) or not isinstance(data.get("is_private"), bool):
        return api_error("invalid_value", "is_private must be true or false", 400)
    mine.is_private = data["is_private"]
    ub.session.query(ub.MagicShelfCache).delete()
    ub.session.commit()
    return jsonify(serialize_library(mine))


# ---------------------------------------------------------------------------
# For administrators
# ---------------------------------------------------------------------------

def _count(library):
    return calibre_db.session.query(func.count(db.Books.id)).filter(
        libraries.holds(library), calibre_db.not_held()).scalar()


def _admin_library(library):
    return {**serialize_library(library), "rules": library.rules, "count": _count(library),
            "folder": libraries.folder_name(library), "folder_missing": libraries.folder_missing(library),
            "seen_by": [name for (name,) in ub.session.query(ub.User.name).join(
                ub.LibraryAccess, ub.LibraryAccess.user_id == ub.User.id).filter(
                ub.LibraryAccess.library_id == library.id).order_by(ub.User.name)]}


@api_v1.route("/admin/libraries")
@_admin_required
def admin_libraries():
    """The shared libraries, everybody's own, and the settings."""
    row = libraries.settings()
    owned = {library.owner_id: library for library in ub.session.query(ub.Library).filter(
        ub.Library.owner_id.isnot(None))}
    access, approvers = {}, {}
    for user_id, library_id in ub.session.query(ub.LibraryAccess.user_id, ub.LibraryAccess.library_id):
        access.setdefault(user_id, []).append(library_id)
    for child_id, user_id in ub.session.query(ub.ChildApprover.child_id, ub.ChildApprover.user_id):
        approvers.setdefault(child_id, []).append(user_id)
    people = []
    for user in ub.session.query(ub.User).order_by(func.lower(ub.User.name)):
        library = owned.get(user.id)
        people.append({"id": user.id, "name": user.name, "is_guest": user.role_anonymous(),
                       "is_admin": user.role_admin(), "is_child": user.limited(),
                       "check_uploads": bool(user.check_uploads),
                       "libraries": access.get(user.id, []), "approvers": approvers.get(user.id, []),
                       "count": _count(library) if library else None,
                       "folder_missing": bool(library) and libraries.folder_missing(library)})
    return jsonify({"items": [_admin_library(library) for library in sorted(
                        libraries.shared(), key=lambda lib: (lib.name or "").casefold())],
                    "people": people, "personal": row.personal, "needs_decision": libraries.needs_decision(),
                    "loose_to_all": bool(row.loose_to_all), "in_no_library": _in_none().count()})


def _in_none():
    query = calibre_db.session.query(db.Books.id).filter(calibre_db.not_held())
    for library in ub.session.query(ub.Library):
        query = query.filter(~libraries.holds(library))
    return query


@api_v1.route("/admin/libraries/unclaimed")
@_admin_required
def admin_libraries_unclaimed():
    """The books that are in no library, newest first, at most 200."""
    books = calibre_db.session.query(db.Books).filter(db.Books.id.in_(
        _in_none().order_by(db.Books.id.desc()).limit(200))).order_by(db.Books.id.desc()).all()
    return jsonify({"items": serialize_rows_with_pages(books), "total": _in_none().count()})


@api_v1.route("/admin/libraries/settings", methods=["PATCH"])
@_admin_required
def admin_library_settings():
    """{personal, loose_to_all}. Turning ``personal`` off deletes every adult's own library; the
    books stay."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data or set(data) - {"personal", "loose_to_all"} \
            or not all(isinstance(v, bool) for v in data.values()):
        return api_error("invalid_body", "Expected personal and loose_to_all, true or false", 400)
    row = libraries.settings()
    gone = []
    try:
        if "loose_to_all" in data:
            row.loose_to_all = data["loose_to_all"]
        if "personal" in data and data["personal"] != row.personal:
            if not data["personal"]:
                children = {i for (i,) in ub.session.query(ub.User.id).filter(ub.User.is_child == True)}  # noqa: E712
                gone = [libraries.name_of(library) for library in ub.session.query(ub.Library)
                        if library.owner_id is not None and library.owner_id not in children]
            libraries.set_personal(data["personal"])
        ub.session.commit()
    except (OperationalError, InvalidRequestError, IntegrityError) as exc:
        return _db_error(exc)
    for name in gone:
        libraries.drop_folders(name)
    libraries.start()
    return admin_libraries()


def _fields(data, library):
    """(fields to set, error)"""
    fields = {}
    if "name" in data or library is None:
        name = strip_whitespaces(data["name"]) if isinstance(data.get("name"), str) else ""
        if not name or len(name) > NAME_MAX:
            return None, api_error("invalid_name", "A library needs a name of at most {} characters".format(NAME_MAX), 400)
        problem = libraries.folder_problem(name, library.id if library else None)
        if problem:
            return None, api_error("invalid_name", problem, 409)
        fields["name"] = name
    if "icon" in data:
        icon = data["icon"] or ""
        if not isinstance(icon, str) or len(icon) > ICON_MAX or (
                icon.startswith(magic_shelf.LINE_ICON_PREFIX) and not magic_shelf.parse_line_icon(icon)):
            return None, api_error("invalid_icon", "Unknown icon", 400)
        fields["icon"] = icon
    if "rules" in data:
        rules = data["rules"]
        if rules is not None:
            try:
                magic_shelf.build_strict_filter(rules, current_user.id)
            except magic_shelf.UnusableRule as exc:
                return None, api_error("invalid_rules", "A library can't use these rules: {}".format(exc), 400)
        fields.update(rules=rules, rules_user_id=current_user.id if rules else None)
    return fields, None


@api_v1.route("/admin/libraries", methods=["POST"])
@_admin_required
def admin_create_library():
    """A new shared library: {name, icon?, rules?, originals_folder?}."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    fields, error = _fields(data, None)
    if error:
        return error
    library = ub.Library(**fields)
    try:
        ub.session.add(library)
        ub.session.commit()
    except (OperationalError, InvalidRequestError, IntegrityError) as exc:
        return _db_error(exc)
    libraries.make_folders(library, originals=data.get("originals_folder") is not False)
    log.info("Library '%s' (%s) created", library.name, library.id)
    return jsonify(_admin_library(library)), 201


def _shared(library_id):
    library = libraries.get(library_id)
    return library if library is not None and library.owner_id is None else None


@api_v1.route("/admin/libraries/<int:library_id>", methods=["PATCH"])
@_admin_required
def admin_update_library(library_id):
    library = _shared(library_id)
    data = request.get_json(silent=True)
    if library is None:
        return api_error("not_found", "Library not found", 404)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    fields, error = _fields(data, library)
    if error:
        return error
    old = library.name
    try:
        for key, value in fields.items():
            setattr(library, key, value)
        ub.session.query(ub.MagicShelfCache).delete()
        ub.session.commit()
    except (OperationalError, InvalidRequestError, IntegrityError) as exc:
        return _db_error(exc)
    libraries.renamed(library, old)
    return jsonify(_admin_library(library))


@api_v1.route("/admin/libraries/<int:library_id>", methods=["DELETE"])
@_admin_required
def admin_delete_library(library_id):
    """The books stay. Children who could see it don't see them any more, unless another library
    of theirs holds them."""
    library = _shared(library_id)
    if library is None:
        return api_error("not_found", "Library not found", 404)
    name = library.name
    try:
        libraries.delete(library)
        ub.session.query(ub.MagicShelfCache).delete()
        ub.session.commit()
    except (OperationalError, InvalidRequestError) as exc:
        return _db_error(exc)
    libraries.drop_folders(name)
    log.info("Library '%s' (%s) deleted", name, library_id)
    return "", 204


@api_v1.route("/admin/libraries/children", methods=["PUT"])
@_admin_required
def admin_set_children():
    """Say who is a child, for the question an installation with several accounts gets once:
    {user_ids}."""
    data = request.get_json(silent=True)
    ids = data.get("user_ids") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return api_error("invalid_user_ids", "user_ids must be a list of user ids", 400)
    users = ub.session.query(ub.User).filter(
        ub.User.role.op("&")(constants.ROLE_ANONYMOUS | constants.ROLE_ADMIN) == 0).all()
    for user in users:
        libraries.set_child(user, user.id in ids)
    ub.session.commit()
    libraries.start()
    return admin_libraries()
