# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The part of Grimmory's REST API that Readest's "Grimmory" integration calls, under /grimmory.

Until Readest has a Calibre-Web Automated entry of its own, a Readest user picks
Grimmory, enters ``<cwa>/grimmory`` as the server, and signs in with the CWA username
and a sync password (or the account password). Highlights, bookmarks, progress and
read status then sync both ways with CWA. Everything is stored where the native sync
API (reader_sync, /api/sync/v1) keeps it, so switching to that later loses nothing.

Readest does the merging: it lists, creates, updates and deletes, and pairs its notes
with the server's by CFI, which foliate-js makes the same in Readest and CWA's reader.
It finds a book by listing the library and hashing a dozen 1 KB ranges of each file
of the right size (KOReader's partial MD5), so files are listed with their sizes and
served with Range support. Only what Readest calls is here; book notes (Readest's
Notebook and excerpts) are accepted and not kept. Reading sessions go to ``reading_session``,
for the reader's own statistics.

Client side: apps/readest-app/src/services/grimmory/GrimmoryClient.ts in Readest.
"""

import glob
import os
import shutil
import threading
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, request, send_file
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.exc import SQLAlchemyError

from ... import config, csrf, logger, ub
from .. import sessions
from ..models import READ_ONLY_SOURCES, KOSyncAppPassword, ReaderAnnotation
from ..sync_password import note_use
from . import reader_sync
from .kosync import KOSyncError, check_credentials

log = logger.create()

grimmory_bridge = Blueprint("grimmory_bridge", __name__, url_prefix="/grimmory")
csrf.exempt(grimmory_bridge)

TOKEN_MAX_AGE = 2 * 60 * 60  # Readest signs in again on a 401, with the password it keeps
_SALT = "cwa-grimmory-bridge"
_STATUS_IN = {"UNREAD": "unread", "READING": "reading", "READ": "finished"}  # PAUSED: no CWA equivalent
_STATUS_OUT = {"unread": "UNREAD", "reading": "READING", "finished": "READ"}
_PUBLIC = {"grimmory_bridge.login"}


def _error(message, status):
    return jsonify({"message": message, "status": status}), status


def _serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt=_SALT)


@grimmory_bridge.before_request
def _sign_in():
    if request.endpoint in _PUBLIC or request.method == "OPTIONS":
        return None
    reader_sync._ensure_table()
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return _error("Authentication required", 401)
    try:
        data = _serializer().loads(auth[7:], max_age=TOKEN_MAX_AGE)
    except (SignatureExpired, BadSignature):
        return _error("Token expired or invalid", 401)
    user = ub.session.get(ub.User, data.get("u")) if isinstance(data, dict) else None
    if user is None:
        return _error("Token expired or invalid", 401)
    pw_id = data.get("p")
    if pw_id is not None:
        # A token from a sync password ends when that password is removed.
        row = ub.session.get(KOSyncAppPassword, pw_id)
        if row is None or row.user_id != user.id:
            return _error("Token expired or invalid", 401)
        note_use(row)
    g.sync_user = user
    g._login_user = user  # library filters (hidden tags, languages, archive) read current_user
    return None


@grimmory_bridge.route("/api/v1/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    username, password = data.get("username"), data.get("password")
    if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
        return _error("Username and password are required", 400)
    g.pop("kosync_password", None)
    try:
        user = check_credentials(username, password)
    except KOSyncError as e:
        return _error(str(e) or "Too many wrong passwords; wait a minute", 429)
    if not user:
        return _error("Invalid username or password", 401)
    row = g.get("kosync_password")
    token = _serializer().dumps({"u": user.id, "p": row.id if row is not None else None})
    return jsonify({"accessToken": token, "refreshToken": token, "isDefaultPassword": False})


@grimmory_bridge.route("/api/v1/version")
def version():
    from ... import constants
    return jsonify({"current": "cwa-{}".format(getattr(constants, "INSTALLED_VERSION", "") or "5")})


# --- books -----------------------------------------------------------------------------

def _zone_less(value):
    """Grimmory's datetimes carry no zone; CWA's are UTC."""
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat(timespec="seconds")


# --- the file a download gives ----------------------------------------------------------
# With "embed metadata" on, a CWA download (web, OPDS, KOReader) is calibredb's export of
# the book, not the stored file. Readest finds its copy of a book here by size and by
# hashing ranges of /content, so the bridge sizes and serves the same bytes: one export per
# book, format and version, kept in the temp folder.

_export_lock = threading.Lock()


def _stored_path(book, data):
    return os.path.join(config.get_book_path(), book.path, "{}.{}".format(data.name, data.format.lower()))


def _exports_embed(fmt):
    from ... import helper
    return fmt != "kepub" and bool(config.config_binariesdir) and helper._embed_on_download(fmt)


def _export_path(book, data, stored):
    from ...file_helper import get_temp_dir
    st = os.stat(stored)
    changed = book.last_modified.timestamp() if book.last_modified else 0
    key = "{}-{}-{}-{}-{}".format(book.id, data.format.lower(), int(st.st_mtime), st.st_size, int(changed))
    return os.path.join(get_temp_dir(), "grimmory", key + "." + data.format.lower())


def _served_path(book, data, export=True):
    """The file a download of this format gives; None if the stored file is missing.
    With export=False an export not made yet is not made (the stored file stands in)."""
    stored = _stored_path(book, data)
    if not os.path.isfile(stored):
        return None
    fmt = data.format.lower()
    if not _exports_embed(fmt):
        return stored
    cached = _export_path(book, data, stored)
    if os.path.isfile(cached) or not export:
        return cached if os.path.isfile(cached) else stored
    with _export_lock:
        if os.path.isfile(cached):  # Readest asks for a dozen ranges at once
            return cached
        from ... import embed_helper
        folder, name = embed_helper.do_calibre_export(book.id, fmt)
        exported = os.path.join(folder, name + "." + fmt) if folder and name else None
        if not exported or not os.path.isfile(exported):
            log.warning("Could not embed metadata in book %s for Readest; serving the file as stored", book.id)
            return stored
        os.makedirs(os.path.dirname(cached), exist_ok=True)
        for old in glob.glob(os.path.join(os.path.dirname(cached), "{}-{}-*".format(book.id, fmt))):
            os.remove(old)
        shutil.move(exported, cached)
        if os.path.isdir(folder) and not os.listdir(folder):
            os.rmdir(folder)
    return cached


def _file(book, data):
    fmt = data.format.upper()
    path = _served_path(book, data, export=False)
    size = os.path.getsize(path) if path else (data.uncompressed_size or 0)
    return {
        "id": data.id,
        "bookId": book.id,
        "fileName": "{}.{}".format(data.name, fmt.lower()),
        "fileSizeKb": size // 1024,
        "bookType": fmt,
        "extension": fmt.lower(),
    }


def _files(book):
    """Primary file first: EPUB when there is one, as Readest reads it best."""
    data = sorted(book.data, key=lambda d: (d.format.upper() != "EPUB", d.format.upper()))
    return [_file(book, d) for d in data]


def _book_json(book, with_progress=False):
    files = _files(book)
    from ...api.serializers import author_name
    out = {
        "id": book.id,
        "title": book.title,
        "metadata": {"title": book.title, "authors": [author_name(a) for a in book.authors]},
        "primaryFile": files[0] if files else None,
        "alternativeFormats": files[1:],
    }
    if with_progress:
        out["readStatus"] = _STATUS_OUT.get(reader_sync._read_status(book.id), "UNREAD")
        place = reader_sync._progress(book)
        if place:
            out["epubProgress"] = {"cfi": place.get("cfi"), "percentage": place.get("percentage")}
            at = reader_sync._parse_time(place.get("at"))
            out["lastReadTime"] = at.isoformat(timespec="seconds") + "Z" if at else None
    return out


@grimmory_bridge.route("/api/v1/books")
def list_books():
    from ... import calibre_db
    from ...db import Books
    calibre_db.ensure_session()
    books = (calibre_db.session.query(Books)
             .options(*calibre_db._book_load_options())
             .filter(calibre_db.common_filters())
             .order_by(Books.id).all())
    return jsonify([_book_json(b) for b in books])


@grimmory_bridge.route("/api/v1/books/<int:book_id>")
def get_book(book_id):
    book = reader_sync._visible_book(book_id)
    if not book:
        return _error("Book not found", 404)
    return jsonify(_book_json(book, with_progress=True))


@grimmory_bridge.route("/api/v1/books/<int:book_id>/content")
def book_content(book_id):
    if not g.sync_user.role_download():  # as OPDS and Kobo sync
        return _error("You are not allowed to download books", 403)
    book = reader_sync._visible_book(book_id)
    if not book or not book.data:
        return _error("Book not found", 404)
    wanted = (request.args.get("bookType") or "").upper()
    data = next((d for d in book.data if d.format.upper() == wanted), None) if wanted else None
    if data is None:
        data = sorted(book.data, key=lambda d: (d.format.upper() != "EPUB", d.format.upper()))[0]
    path = _served_path(book, data)
    if not path:
        return _error("File not found", 404)
    # conditional=True answers Range requests with 206 and Content-Range.
    return send_file(path, conditional=True,
                     download_name="{}.{}".format(data.name, data.format.lower()))


@grimmory_bridge.route("/api/v1/books/progress", methods=["POST"])
def post_progress():
    data = request.get_json(silent=True) or {}
    book = reader_sync._visible_book(data.get("bookId")) if isinstance(data.get("bookId"), int) else None
    if not book:
        return _error("Book not found", 404)
    cfi, percent = None, None
    file_progress = data.get("fileProgress") or {}
    epub_progress = data.get("epubProgress") or {}
    if isinstance(file_progress, dict) and file_progress.get("positionData"):
        cfi, percent = file_progress.get("positionData"), file_progress.get("progressPercent")
    elif isinstance(epub_progress, dict):
        cfi, percent = epub_progress.get("cfi"), epub_progress.get("percentage")
    if not isinstance(cfi, str) or not cfi.startswith("epubcfi(") or len(cfi) > reader_sync.MAX_CFI:
        # A PDF page or a comic: CWA keeps EPUB places only. Not an error for Readest.
        return "", 200
    fraction = None
    if isinstance(percent, (int, float)) and not isinstance(percent, bool):
        fraction = min(max(float(percent) / 100.0, 0.0), 1.0)
    fmt = next((d.format.upper() for d in book.data if d.format.upper() in ("EPUB", "KEPUB")), None)
    if not fmt:
        return "", 200
    from ..web_reader import save_position
    save_position(g.sync_user, book.id, fmt, cfi, fraction, device="Readest")
    return "", 200


@grimmory_bridge.route("/api/v1/books/status", methods=["POST"])
def post_status():
    data = request.get_json(silent=True) or {}
    status = _STATUS_IN.get(data.get("status"))
    ids = data.get("bookIds")
    if not isinstance(ids, list):
        return _error("bookIds must be a list", 400)
    if status is None:
        return "", 200
    from ...api.actions import _set_read_status
    for book_id in ids:
        if isinstance(book_id, int) and reader_sync._visible_book(book_id):
            message = _set_read_status(book_id, reader_sync.STATUSES[status])
            if message:
                return _error(message, 500)
    return "", 200


# --- annotations and bookmarks ---------------------------------------------------------

def _rows(book_id, kind):
    return (ub.session.query(ReaderAnnotation)
            .filter(ReaderAnnotation.user_id == g.sync_user.id, ReaderAnnotation.book_id == book_id,
                    ReaderAnnotation.kind == kind, ReaderAnnotation.deleted.is_(None),
                    ReaderAnnotation.source.notin_(READ_ONLY_SOURCES),
                    ReaderAnnotation.cfi != "")  # KOReader highlights without a CFI: Readest can't place them
            .order_by(ReaderAnnotation.id).all())


# Readest sends Grimmory its five colours as hex, and shows any value it does not know as
# yellow. CWA keeps names, which the web reader and the KOReader plugin share.
_COLOR_HEX = {"yellow": "#FACC15", "green": "#4ADE80", "blue": "#60A5FA", "violet": "#A78BFA", "red": "#F87171"}
_COLOR_NAMES = {v: k for k, v in _COLOR_HEX.items()}
# KOReader's other colours, as the nearest of the five.
_COLOR_NEAREST = {"purple": "violet", "pink": "red", "orange": "yellow", "olive": "green", "cyan": "blue"}


def _color_out(color):
    name = (color or "").lower()
    return _COLOR_HEX.get(_COLOR_NEAREST.get(name, name), color) or None


def _color_in(value):
    """The colour to keep; None when there is none. Colours of the reader's own stay as sent."""
    value = _text(value, reader_sync.MAX_SHORT)
    return _COLOR_NAMES.get(value.upper(), value) if value else value


def _annotation_json(a):
    return {"id": a.id, "bookId": a.book_id, "cfi": a.cfi, "text": a.text or "", "color": _color_out(a.color),
            "style": a.style or "highlight", "note": a.note or None, "chapterTitle": a.chapter or None,
            "createdAt": _zone_less(a.created), "updatedAt": _zone_less(a.updated)}


def _bookmark_json(a):
    return {"id": a.id, "bookId": a.book_id, "cfi": a.cfi, "pageNumber": None, "title": a.text or None,
            "notes": a.note or None, "createdAt": _zone_less(a.created), "updatedAt": _zone_less(a.updated)}


def _text(value, limit):
    return value[:limit] if isinstance(value, str) else None


def _create(kind, data):
    book_id = data.get("bookId")
    cfi = data.get("cfi")
    if not isinstance(book_id, int) or not reader_sync._visible_book(book_id):
        return None, _error("Book not found", 404)
    if not isinstance(cfi, str) or not cfi.startswith("epubcfi(") or len(cfi) > reader_sync.MAX_CFI:
        return None, _error("cfi must be an EPUB CFI", 400)
    existing = (ub.session.query(ReaderAnnotation)
                .filter(ReaderAnnotation.user_id == g.sync_user.id, ReaderAnnotation.book_id == book_id,
                        ReaderAnnotation.kind == kind, ReaderAnnotation.cfi == cfi).first())
    if existing is not None and existing.deleted is None:
        # As Grimmory: the client pairs the two on its next pass.
        return None, _error("An annotation already exists at this position", 409)
    now = reader_sync._now()
    row = existing or ReaderAnnotation(user_id=g.sync_user.id, book_id=book_id, kind=kind, cfi=cfi, created=now)
    if existing is None:
        ub.session.add(row)
    row.deleted, row.updated, row.device = None, now, "Readest"
    return row, None


def _commit(row, serialize, status=200):
    try:
        ub.session.commit()
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Grimmory bridge: could not save: %s", e)
        return _error("Could not save", 500)
    return jsonify(serialize(row)), status


def _own(annotation_id, kind):
    row = ub.session.get(ReaderAnnotation, annotation_id)
    if row is None or row.user_id != g.sync_user.id or row.kind != kind or row.deleted is not None \
            or row.source in READ_ONLY_SOURCES or not reader_sync._visible_book(row.book_id):
        return None
    return row


def _delete(annotation_id, kind):
    row = _own(annotation_id, kind)
    if row is None:
        return _error("Not found", 404)
    row.deleted = row.updated = reader_sync._now()
    try:
        ub.session.commit()
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Grimmory bridge: could not delete: %s", e)
        return _error("Could not delete", 500)
    return "", 204


@grimmory_bridge.route("/api/v1/annotations/book/<int:book_id>")
def list_annotations(book_id):
    if not reader_sync._visible_book(book_id):
        return _error("Book not found", 404)
    return jsonify([_annotation_json(a) for a in _rows(book_id, "highlight")])


@grimmory_bridge.route("/api/v1/annotations", methods=["POST"])
def create_annotation():
    data = request.get_json(silent=True) or {}
    row, err = _create("highlight", data)
    if err:
        return err
    row.text = _text(data.get("text"), reader_sync.MAX_TEXT) or ""
    row.note = _text(data.get("note"), reader_sync.MAX_TEXT) or ""
    row.color = _color_in(data.get("color")) or ""
    row.style = _text(data.get("style"), reader_sync.MAX_SHORT) or "highlight"
    row.chapter = _text(data.get("chapterTitle"), reader_sync.MAX_SHORT * 4) or ""
    return _commit(row, _annotation_json, 200)


@grimmory_bridge.route("/api/v1/annotations/<int:annotation_id>", methods=["PUT"])
def update_annotation(annotation_id):
    row = _own(annotation_id, "highlight")
    if row is None:
        return _error("Not found", 404)
    data = request.get_json(silent=True) or {}
    # A missing or null field is left as it is; an empty note clears it.
    for key, column, limit in (("color", "color", reader_sync.MAX_SHORT), ("style", "style", reader_sync.MAX_SHORT),
                               ("note", "note", reader_sync.MAX_TEXT)):
        value = _color_in(data.get(key)) if key == "color" else _text(data.get(key), limit)
        # Readest cannot show orange or purple: its nearest colour coming back is no change.
        if value is not None and not (key == "color" and _color_out(value) == _color_out(row.color)):
            setattr(row, column, value)
    row.updated = reader_sync._now()
    return _commit(row, _annotation_json)


@grimmory_bridge.route("/api/v1/annotations/<int:annotation_id>", methods=["DELETE"])
def delete_annotation(annotation_id):
    return _delete(annotation_id, "highlight")


@grimmory_bridge.route("/api/v1/bookmarks/book/<int:book_id>")
def list_bookmarks(book_id):
    if not reader_sync._visible_book(book_id):
        return _error("Book not found", 404)
    return jsonify([_bookmark_json(a) for a in _rows(book_id, "bookmark")])


@grimmory_bridge.route("/api/v1/bookmarks", methods=["POST"])
def create_bookmark():
    data = request.get_json(silent=True) or {}
    row, err = _create("bookmark", data)
    if err:
        return err
    row.text = _text(data.get("title"), reader_sync.MAX_SHORT) or ""
    row.note = ""
    return _commit(row, _bookmark_json, 200)


@grimmory_bridge.route("/api/v1/bookmarks/<int:annotation_id>", methods=["PUT"])
def update_bookmark(annotation_id):
    row = _own(annotation_id, "bookmark")
    if row is None:
        return _error("Not found", 404)
    data = request.get_json(silent=True) or {}
    title, notes = _text(data.get("title"), reader_sync.MAX_SHORT), _text(data.get("notes"), reader_sync.MAX_TEXT)
    if title is not None:
        row.text = title
    if notes is not None:
        row.note = notes
    row.updated = reader_sync._now()
    return _commit(row, _bookmark_json)


@grimmory_bridge.route("/api/v1/bookmarks/<int:annotation_id>", methods=["DELETE"])
def delete_bookmark(annotation_id):
    return _delete(annotation_id, "bookmark")


# --- accepted, not kept ----------------------------------------------------------------

@grimmory_bridge.route("/api/v1/book-notes/book/<int:book_id>")
@grimmory_bridge.route("/api/v2/book-notes/book/<int:book_id>")
def list_book_notes(book_id):
    return jsonify([])


@grimmory_bridge.route("/api/v1/book-notes", methods=["POST"])
@grimmory_bridge.route("/api/v2/book-notes", methods=["POST"])
def save_book_note():
    # Readest's Notebook and excerpts have no place in CWA yet; it retries on its next pass.
    return _error("Book notes are not kept by Calibre-Web Automated", 501)


@grimmory_bridge.route("/api/v1/book-notes/<int:note_id>", methods=["DELETE"])
@grimmory_bridge.route("/api/v2/book-notes/<int:note_id>", methods=["DELETE"])
def delete_book_note(note_id):
    return "", 204


@grimmory_bridge.route("/api/v1/reading-sessions/book/<int:book_id>")
def list_sessions(book_id):
    return jsonify({"content": [], "page": {"number": 0, "totalPages": 0}})


@grimmory_bridge.route("/api/v1/reading-sessions", methods=["POST"])
def post_session():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Expected a JSON object", 400)
    book_id = data.get("bookId")
    book = reader_sync._visible_book(book_id) if isinstance(book_id, int) else None
    if not book:
        return _error("Book not found", 404)
    started, ended = _session_time(data.get("startTime")), _session_time(data.get("endTime"))
    seconds = data.get("durationSeconds")
    now = sessions.utcnow()
    if started is None or ended is None or ended < started or ended > now + timedelta(days=1):
        return "", 200  # nothing usable; not worth an error in the reader's face
    length = (ended - started).total_seconds()
    seconds = min(seconds, length) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else length

    def percent(name):
        value = data.get(name)
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    try:
        sessions.record(g.sync_user.id, book.id, "readest", "{}:{:%Y%m%d%H%M%S}".format(book.id, started),
                        started, max(seconds, 0), ended=ended, start_percent=percent("startProgress"),
                        end_percent=percent("endProgress"))
    except SQLAlchemyError as e:
        log.error("Could not save a reading session from Readest: %s", e)
        return _error("Could not save the session", 500)
    return "", 200


def _session_time(value):
    """A time in naive UTC, from ISO text (no zone means UTC, as Grimmory has it) or None."""
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if when.tzinfo is not None:
            when = when.astimezone(timezone.utc).replace(tzinfo=None)
    except (ValueError, OverflowError):
        return None
    return when.replace(microsecond=0) if when.year >= 2010 else None
