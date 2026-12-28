# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""KOReader sync setup.

GET    /koreader/setup          whether sync is on, what to type into a reading app, and
                                where to download the optional plugin
GET    /koreader/plugin.zip     the plugin, zipped from the koreader/plugins folder;
                                ?with=zenos,bookshelf,look adds those (koreader_bundle)
POST   /koreader/bundle         {parts}: fetch the plugins those parts need, then answer
                                with the zip's address and what could not be fetched
GET    /koreader/devices        the user's sync passwords (one per device) and the
                                devices that have synced
POST   /koreader/sync-passwords {name}: a new password for one device; the only
                                response that ever contains it
PATCH  /koreader/sync-passwords/<id>  {name}: rename it
DELETE /koreader/sync-passwords/<id>  revoke it; that device stops syncing
POST   /koreader/sync-password  (older one-password flow) replace all with one
DELETE /koreader/sync-password  remove them all
GET    /koreader/pair/<code>    the device waiting with that pairing code
POST   /koreader/pair/<code>    {name?}: approve it; CWA makes the device's sync password
DELETE /koreader/pair/<code>    refuse it

``sync_url`` is for apps that speak the KOSync protocol (KOReader's built-in Progress
sync, Readest). ``server_url`` is for the CWA plugin, which adds /kosync itself.
"""

import os
from datetime import timezone

from flask import jsonify, request, send_file, url_for
from sqlalchemy.exc import SQLAlchemyError

from . import api_v1, api_error
from .. import koreader_bundle, logger, ub
from ..cw_login import current_user
from ..progress_syncing.settings import is_koreader_sync_enabled
from ..progress_syncing.sync_password import (add_sync_password, create_sync_password, delete_sync_password,
                                              has_sync_password, list_sync_passwords, rename_sync_password,
                                              revoke_sync_password)

log = logger.create()

PLUGIN_FILENAME = "koplugin.zip"
BUNDLE_FILENAME = "cwa-koreader.zip"


def _plugin_available():
    return os.path.isfile(os.path.join(koreader_bundle.PLUGIN_DIR, "main.lua"))


def _parts(names):
    """The parts among these names, in one order whatever order they came in."""
    return [part for part in koreader_bundle.PARTS if part in names]


def _addon_json(addon_id):
    addon = koreader_bundle.ADDONS[addon_id]
    return {key: addon[key] for key in ("name", "version", "folder", "page", "size")}


def _login_error():
    # The kosync endpoints authenticate a real account, so anonymous browsing gets nothing here.
    if not current_user.is_authenticated or current_user.is_anonymous:
        return api_error("unauthorized", "Authentication required", 401)
    return None


@api_v1.route("/koreader/setup")
def koreader_setup():
    error = _login_error()
    if error:
        return error
    enabled = is_koreader_sync_enabled()
    available = _plugin_available()
    return jsonify({
        "enabled": enabled,
        "server_url": request.url_root,
        "sync_url": request.url_root.rstrip("/") + "/kosync",
        "has_sync_password": has_sync_password(current_user.id),
        "username": current_user.name,
        "plugin": {
            "available": enabled and available,
            "url": url_for("api_v1.koreader_plugin") if enabled and available else None,
            "filename": PLUGIN_FILENAME,
            "folder": koreader_bundle.PLUGIN_FOLDER,
        },
        "extras": {part: [_addon_json(a) for a in addons] for part, addons in koreader_bundle.PARTS.items()},
        "can_configure": bool(current_user.role_admin()),
    })


@api_v1.route("/koreader/plugin.zip")
def koreader_plugin():
    error = _login_error()
    if error:
        return error
    if not is_koreader_sync_enabled() or not _plugin_available():
        return api_error("not_found", "The KOReader plugin is not available", 404)
    parts = _parts(request.args.get("with", "").split(","))
    return send_file(koreader_bundle.build(request.url_root, parts), mimetype="application/zip", as_attachment=True,
                     download_name=BUNDLE_FILENAME if parts else PLUGIN_FILENAME, max_age=0)


@api_v1.route("/koreader/bundle", methods=["POST"])
def koreader_bundle_prepare():
    error = _login_error()
    if error:
        return error
    if not is_koreader_sync_enabled() or not _plugin_available():
        return api_error("not_found", "The KOReader plugin is not available", 404)
    body = request.get_json(silent=True)
    names = body.get("parts") if isinstance(body, dict) else None
    if not isinstance(names, list) or not set(map(str, names)) <= set(koreader_bundle.PARTS):
        return api_error("invalid_parts", "Unknown part", 400)
    parts = _parts(names)
    missing = koreader_bundle.fetch(parts)
    return jsonify({
        "url": url_for("api_v1.koreader_plugin", **({"with": ",".join(parts)} if parts else {})),
        "filename": BUNDLE_FILENAME if parts else PLUGIN_FILENAME,
        "missing": [_addon_json(a) for a in missing],
    })


@api_v1.route("/koreader/sync-password", methods=["POST"])
def koreader_sync_password_create():
    error = _login_error()
    if error:
        return error
    if not is_koreader_sync_enabled():
        return api_error("koreader_sync_disabled", "KOReader sync is turned off on this server", 409)
    try:
        password = create_sync_password(current_user.id)
    except SQLAlchemyError as e:
        log.error("Could not save a sync password: %s", e)
        return api_error("database_error", "The sync password could not be created", 500)
    resp = jsonify({"password": password})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@api_v1.route("/koreader/sync-password", methods=["DELETE"])
def koreader_sync_password_delete():
    error = _login_error()
    if error:
        return error
    try:
        delete_sync_password(current_user.id)
    except SQLAlchemyError as e:
        log.error("Could not remove a sync password: %s", e)
        return api_error("database_error", "The sync password could not be removed", 500)
    return jsonify({"has_sync_password": False})


def _iso(value):
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def _password_json(row):
    return {"id": row.id, "name": row.name, "created": _iso(row.created), "last_used": _iso(row.last_used),
            "last_device": row.last_device}


def _devices(user_id):
    """Each app that has synced: its latest name, when, and how many books."""
    from ..progress_syncing.models import KOSyncProgress
    from ..progress_syncing.web_reader import WEB_DEVICE_ID
    rows = (ub.session.query(KOSyncProgress.device, KOSyncProgress.device_id, KOSyncProgress.timestamp,
                             KOSyncProgress.document)
            .filter(KOSyncProgress.user_id == user_id)
            .order_by(KOSyncProgress.timestamp.desc()).all())
    seen = {}
    for device, device_id, at, document in rows:
        if device_id == WEB_DEVICE_ID:
            continue
        key = device_id or device
        entry = seen.setdefault(key, {"device": device, "device_id": device_id, "last_sync": _iso(at), "books": set()})
        entry["books"].add(document)
    return [{**e, "books": len(e["books"])} for e in seen.values()]


@api_v1.route("/koreader/devices")
def koreader_devices():
    error = _login_error()
    if error:
        return error
    try:
        passwords = [_password_json(r) for r in list_sync_passwords(current_user.id)]
        devices = _devices(current_user.id)
    except SQLAlchemyError as e:
        log.error("Could not list KOReader devices: %s", e)
        return api_error("database_error", "Your devices could not be loaded", 500)
    return jsonify({"passwords": passwords, "devices": devices})


@api_v1.route("/koreader/sync-passwords", methods=["POST"])
def koreader_sync_passwords_add():
    error = _login_error()
    if error:
        return error
    if not is_koreader_sync_enabled():
        return api_error("koreader_sync_disabled", "KOReader sync is turned off on this server", 409)
    body = request.get_json(silent=True) or {}
    name = body.get("name")
    if name is not None and not isinstance(name, str):
        return api_error("invalid_name", "name must be text", 400)
    try:
        row, password = add_sync_password(current_user.id, name)
    except SQLAlchemyError as e:
        log.error("Could not save a sync password: %s", e)
        return api_error("database_error", "The sync password could not be created", 500)
    resp = jsonify({"password": password, "item": _password_json(row)})
    resp.headers["Cache-Control"] = "no-store"
    return resp, 201


@api_v1.route("/koreader/sync-passwords/<int:password_id>", methods=["PATCH"])
def koreader_sync_passwords_rename(password_id):
    error = _login_error()
    if error:
        return error
    name = (request.get_json(silent=True) or {}).get("name")
    if not isinstance(name, str) or not name.strip():
        return api_error("invalid_name", "Give the device a name", 400)
    try:
        row = rename_sync_password(current_user.id, password_id, name)
    except SQLAlchemyError as e:
        log.error("Could not rename a sync password: %s", e)
        return api_error("database_error", "The device could not be renamed", 500)
    if row is None:
        return api_error("not_found", "No such device", 404)
    return jsonify(_password_json(row))


@api_v1.route("/koreader/sync-passwords/<int:password_id>", methods=["DELETE"])
def koreader_sync_passwords_revoke(password_id):
    error = _login_error()
    if error:
        return error
    try:
        removed = revoke_sync_password(current_user.id, password_id)
    except SQLAlchemyError as e:
        log.error("Could not revoke a sync password: %s", e)
        return api_error("database_error", "The device could not be removed", 500)
    if not removed:
        return api_error("not_found", "No such device", 404)
    return jsonify({"has_sync_password": has_sync_password(current_user.id)})


def _send_json(shelf):
    from .. import calibre_db, db
    books = 0
    if shelf is not None:
        ids = [row.book_id for row in ub.session.query(ub.BookShelf.book_id).filter(ub.BookShelf.shelf == shelf.id)]
        if ids:
            books = (calibre_db.session.query(db.Books.id).filter(db.Books.id.in_(ids))
                     .filter(calibre_db.common_filters()).count())
    return {
        "shelf": None if shelf is None else {"id": shelf.id, "name": shelf.name, "books": books},
        "catalog_url": request.host_url.rstrip("/") + url_for("opds.feed_send_to_device"),
    }


@api_v1.route("/koreader/send-to-device")
def koreader_send_to_device():
    """The Send to device shelf and the OPDS address KOReader syncs it from."""
    error = _login_error()
    if error:
        return error
    from ..send_to_device import send_shelf
    try:
        return jsonify(_send_json(send_shelf(current_user)))
    except SQLAlchemyError as e:
        log.error("Could not read the Send to device shelf: %s", e)
        return api_error("database_error", "The Send to device shelf could not be loaded", 500)


@api_v1.route("/koreader/send-to-device", methods=["POST"])
def koreader_send_to_device_create():
    """Make the Send to device shelf; answers with the existing one when it is there."""
    error = _login_error()
    if error:
        return error
    from ..send_to_device import send_shelf
    try:
        existed = send_shelf(current_user) is not None
        shelf = send_shelf(current_user, create=True)
    except SQLAlchemyError as e:
        log.error("Could not create the Send to device shelf: %s", e)
        return api_error("database_error", "The Send to device shelf could not be created", 500)
    return jsonify(_send_json(shelf)), 200 if existed else 201


# Highlights KOReader's exporter sent (protocols/notes.py)

@api_v1.route("/books/<int:book_id>/highlights")
def book_highlights(book_id):
    """The signed-in user's highlights in one book. ?format=AZW3 gives each ``cfi`` in that
    file rather than in the book's EPUB; null when only the text can find it there."""
    error = _login_error()
    if error:
        return error
    from .. import calibre_db, db
    from ..progress_syncing.highlights import book_highlights as highlights_of, cfi_format
    visible = (calibre_db.session.query(db.Books.id).filter(db.Books.id == book_id)
               .filter(calibre_db.common_filters(allow_show_archived=True)).first())
    if not visible:
        return api_error("not_found", "Book not found", 404)
    try:
        fmt = (request.args.get("format") or "").upper() or None
        formats = [f.upper() for (f,) in calibre_db.session.query(db.Data.format).filter(db.Data.book == book_id)] \
            if fmt else []
        items = highlights_of(current_user.id, book_id, fmt, cfi_format(formats))
    except SQLAlchemyError as e:
        log.error("Could not read highlights: %s", e)
        return api_error("database_error", "Highlights could not be loaded", 500)
    return jsonify({"items": items})


@api_v1.route("/koreader/statistics")
def koreader_statistics():
    """Where to point KOReader's statistics sync, and when each device last sent its history."""
    error = _login_error()
    if error:
        return error
    from ..progress_syncing.koreader_statistics import last_uploads
    return jsonify({"server_url": request.url_root.rstrip("/") + "/kosync/statistics",
                    "uploads": [{"password_id": u["password_id"], "at": u["at"].isoformat()}
                                for u in last_uploads(current_user.id)]})


@api_v1.route("/koreader/highlights")
def koreader_highlights():
    """Where to point KOReader's exporter, and each book it has sent highlights for."""
    error = _login_error()
    if error:
        return error
    from .. import calibre_db, db
    from ..progress_syncing.highlights import list_notes
    try:
        notes = list_notes(current_user.id)
    except SQLAlchemyError as e:
        log.error("Could not list highlight notes: %s", e)
        return api_error("database_error", "Highlights could not be loaded", 500)
    ids = [n.book_id for n in notes if n.book_id]
    titles = {}
    if ids:
        titles = dict(calibre_db.session.query(db.Books.id, db.Books.title)
                      .filter(db.Books.id.in_(ids)).filter(calibre_db.common_filters(allow_show_archived=True)))
    books = []
    for n in notes:
        book_id = n.book_id if n.book_id in titles else None
        books.append({"title": n.title, "book_id": book_id, "book_title": titles.get(book_id),
                      "highlights": n.highlights, "updated": _iso(n.modified)})
    root = request.url_root.rstrip("/")
    return jsonify({"server_url": root + "/kosync/notes", "readest_url": root + "/grimmory", "books": books})


# Highlights as files: Markdown or CSV, one book or all of them

_EXPORT_TYPES = {"md": "text/markdown; charset=utf-8", "csv": "text/csv; charset=utf-8"}


def _visible_books(ids):
    """{book_id: (title, authors)} for the ids the signed-in user may see."""
    from .. import calibre_db, db
    if not ids:
        return {}
    rows = (calibre_db.session.query(db.Books).filter(db.Books.id.in_(list(ids)))
            .filter(calibre_db.common_filters(allow_show_archived=True)))
    return {b.id: (b.title, ", ".join(a.name.replace("|", ",") for a in b.authors)) for b in rows}


def _filename(stem):
    """An ASCII fallback and the UTF-8 name for Content-Disposition."""
    import re
    from urllib.parse import quote
    stem = " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", stem).split()).strip(".")[:120] or "highlights"
    ascii_stem = " ".join(re.sub(r"[^A-Za-z0-9 ._()-]+", "", stem).split()) or "highlights"
    return ascii_stem, quote(stem)


def _export(book_id=None):
    from datetime import datetime
    from flask import make_response
    from ..progress_syncing import highlight_export
    error = _login_error()
    if error:
        return error
    kind = (request.args.get("format") or "md").lower()
    if kind == "markdown":
        kind = "md"
    if kind not in _EXPORT_TYPES:
        return api_error("bad_request", "format must be md or csv", 400)
    if book_id is not None and not _visible_books({book_id}):
        return api_error("not_found", "Book not found", 404)
    try:
        books = highlight_export.collect(current_user.id, _visible_books, book_id)
    except SQLAlchemyError as e:
        log.error("Could not export highlights: %s", e)
        return api_error("database_error", "Highlights could not be exported", 500)
    if book_id is not None and not books:
        return api_error("not_found", "No highlights in this book", 404)
    now = datetime.now()
    body = highlight_export.to_markdown(books, now) if kind == "md" else highlight_export.to_csv(books)
    stem = (books[0]["title"] + " highlights") if book_id is not None else "highlights " + now.strftime("%Y-%m-%d")
    plain, encoded = _filename(stem)
    response = make_response(body)
    response.headers["Content-Type"] = _EXPORT_TYPES[kind]
    response.headers["Content-Disposition"] = "attachment; filename=\"{0}.{1}\"; filename*=UTF-8''{2}.{1}".format(
        plain, kind, encoded)
    return response


@api_v1.route("/books/<int:book_id>/highlights/export")
def book_highlights_export(book_id):
    """?format=md|csv: the signed-in user's highlights in one book, as a download."""
    return _export(book_id)


@api_v1.route("/highlights/export")
def highlights_export():
    """?format=md|csv: the signed-in user's highlights in every book, as a download."""
    return _export()


@api_v1.route("/highlights/summary")
def highlights_summary():
    """How many highlights the signed-in user has, and in how many books."""
    from ..progress_syncing import highlight_export
    error = _login_error()
    if error:
        return error
    try:
        books = highlight_export.collect(current_user.id, _visible_books)
    except SQLAlchemyError as e:
        log.error("Could not count highlights: %s", e)
        return api_error("database_error", "Highlights could not be loaded", 500)
    return jsonify({"books": len(books), "highlights": highlight_export.count(books)})


# QR pairing: the device's side is progress_syncing/protocols/pairing.py

def _pairing_call(fn, *args):
    from ..progress_syncing import pairing
    try:
        return fn(*args), None
    except pairing.PairingError as e:
        return None, api_error(e.code, e.message, e.status)
    except SQLAlchemyError as e:
        log.error("Could not read or save a device pairing: %s", e)
        return None, api_error("database_error", "The pairing could not be saved", 500)


@api_v1.route("/koreader/pair/<code>")
def koreader_pair_show(code):
    error = _login_error()
    if error:
        return error
    from ..progress_syncing import pairing
    found, error = _pairing_call(pairing.describe, current_user.id, code)
    return error or jsonify(found)


@api_v1.route("/koreader/pair/<code>", methods=["POST"])
def koreader_pair_approve(code):
    error = _login_error()
    if error:
        return error
    if not is_koreader_sync_enabled():
        return api_error("koreader_sync_disabled", "KOReader sync is turned off on this server", 409)
    name = (request.get_json(silent=True) or {}).get("name")
    if name is not None and not isinstance(name, str):
        return api_error("invalid_name", "name must be text", 400)
    from ..progress_syncing import pairing
    row, error = _pairing_call(pairing.approve, current_user.id, code, name)
    if not error:
        from ..send_to_device import first_send_shelf
        try:
            first_send_shelf(current_user)  # the plugin downloads what is put on it
        except SQLAlchemyError as e:
            log.warning("Paired, but without a Send to device shelf: %s", e)
    return error or jsonify({"paired": True, "item": _password_json(row)})


@api_v1.route("/koreader/pair/<code>", methods=["DELETE"])
def koreader_pair_refuse(code):
    error = _login_error()
    if error:
        return error
    from ..progress_syncing import pairing
    _, error = _pairing_call(pairing.refuse, current_user.id, code)
    return error or jsonify({"refused": True})
