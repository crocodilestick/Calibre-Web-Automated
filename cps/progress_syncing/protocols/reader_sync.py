# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""CWA's sync API for reading apps: highlights, notes, bookmarks, progress and status.

Made for apps built on foliate-js, such as Readest, whose positions are EPUB CFIs like
the web reader's. Apps sign in with HTTP Basic, using the CWA username and either the
account password or a sync password from the KOReader settings page (the same check
and wrong-password pacing as KOSync). The web app may read with its session cookie;
changes need Basic, so a cookie alone can never write.

Under ``/api/sync/v1``:

* ``GET  /hello``                         who is signed in, the API version
* ``POST /match``                         the library book for a file: ``{hash, title, authors, filename}``
* ``GET  /books/<id>``                    title, authors, progress, read status
* ``PUT  /books/<id>/progress``           ``{cfi, fraction, device?}``
* ``PUT  /books/<id>/status``             ``{status: unread|reading|finished}``
* ``GET  /books/<id>/annotations``        all, or ``?since=<ISO time>`` for changes, deletes included
* ``POST /books/<id>/annotations``        create; the same kind and CFI updates the existing one
* ``PUT  /annotations/<id>``              change note, color, style, text, chapter
* ``DELETE /annotations/<id>``            delete (kept as a tombstone for other devices)
* ``POST /books/<id>/annotations/batch``  ``{ops: [{op: create|update|delete, ...}]}`` in one go

KOReader (cwasync.koplugin) names places with XPointers, not CFIs. It adds
``?positions=xpointer`` to the list, which then also gives each annotation's ``pos0`` and
``pos1`` (``null`` when CWA cannot place it exactly in KOReader's terms), and may create
with ``pos0`` and ``pos1`` instead of ``cfi``. CWA converts between the two
(progress_syncing.positions); a KOReader highlight it cannot convert keeps ``cfi`` empty,
still syncs to other KOReader devices, and is left out of CFI lists. ``client_id`` is the
app's own id: creating again with the same one updates instead of duplicating, so a
queued change can safely be sent twice.

The device_library module adds the routes KOReader uses to keep the library on a device,
plugin_update those its CWA plugin updates itself from.

Times are ISO 8601 in UTC. ``now`` in a list response is the value to send as
``since`` next time.
"""

from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request
from sqlalchemy import and_, or_
from sqlalchemy.exc import SQLAlchemyError

from ... import csrf, logger, ub
from ...cw_login import current_user
from ..kobo_highlights import color_name as kobo_color
from ..models import (EXPORT_SOURCE, KOBO_SOURCE, READ_ONLY_SOURCES, ReaderAnnotation,
                      ensure_reader_annotation_table)
from ..sync_password import note_use
from .kosync import KOSyncError, authenticate_user, get_book_by_checksum, is_valid_key_field

log = logger.create()

API_VERSION = 1
reader_sync = Blueprint("reader_sync", __name__, url_prefix="/api/sync/v1")
csrf.exempt(reader_sync)

KINDS = ("highlight", "bookmark")
STATUSES = {"unread": ub.ReadBook.STATUS_UNREAD, "reading": ub.ReadBook.STATUS_IN_PROGRESS,
            "finished": ub.ReadBook.STATUS_FINISHED}
_STATUS_NAMES = {v: k for k, v in STATUSES.items()}
MAX_CFI = 4096
MAX_TEXT = 64 * 1024
MAX_SHORT = 256
_table_ready = False


def _error(code, message, status):
    resp = jsonify({"error": {"code": code, "message": message}})
    if status == 401:
        resp.headers["WWW-Authenticate"] = 'Basic realm="CWA"'
    return resp, status


def _ensure_table():
    global _table_ready
    if not _table_ready:
        ensure_reader_annotation_table(ub.session.get_bind())
        _table_ready = True


@reader_sync.before_request
def _sign_in():
    """Basic (or KOSync x-auth) for apps; the web app's session for reads only."""
    if request.method == "OPTIONS":
        return None
    _ensure_table()
    has_credentials = request.headers.get("Authorization") or request.headers.get("x-auth-user")
    if not has_credentials and request.method in ("GET", "HEAD") \
            and current_user.is_authenticated and not current_user.is_anonymous:
        g.sync_user = current_user._get_current_object()
        return None
    try:
        user = authenticate_user()
    except KOSyncError as e:
        return _error("too_many_attempts", str(e) or "Too many wrong passwords; wait a minute", 429)
    if not user:
        return _error("unauthorized", "Sign in with your CWA username and password or sync password", 401)
    note_use(g.get("kosync_password"))
    g.sync_user = user
    g._login_user = user  # library filters (hidden tags, languages, archive) read current_user
    return None


def _user():
    return g.sync_user


def _iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_time(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def _now():
    # app.db stores naive UTC; keep comparisons in one form.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _visible_book(book_id):
    from ... import calibre_db
    return calibre_db.get_filtered_book(book_id)


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _text(data, key, limit, default=None):
    """(value, error). Missing keys give ``default``."""
    if key not in data or data[key] is None:
        return default, None
    value = data[key]
    if not isinstance(value, str) or len(value) > limit:
        return None, "{} must be text, at most {} characters".format(key, limit)
    return value, None


def _annotation_json(a, xpointers=False):
    out = {
        "id": a.id,
        "book_id": a.book_id,
        "kind": a.kind,
        "cfi": a.cfi,
        "text": a.text or "",
        "note": a.note or "",
        "color": (kobo_color(a.color) if a.source == KOBO_SOURCE else a.color) or "",
        "style": a.style or "",
        "chapter": a.chapter or "",
        "device": a.device or "",
        "client_id": a.client_id,
        "created": _iso(a.created),
        "updated": _iso(a.updated),
        "deleted": _iso(a.deleted),
        "source": a.source or "",
    }
    if xpointers:
        out["pos0"], out["pos1"] = a.pos0, a.pos1
    return out


@reader_sync.route("/hello")
def hello():
    user = _user()
    return jsonify({"server": "Calibre-Web Automated", "api": API_VERSION, "user": user.name})


@reader_sync.route("/match", methods=["POST"])
def match():
    """The library book an app's file is. ``hash`` is the KOReader partial MD5 (Readest's
    book hash); title and authors are the fallback, as for KOSync."""
    data = _body()
    if data is None:
        return _error("invalid_body", "Expected a JSON object", 400)
    found = None
    digest = data.get("hash")
    if isinstance(digest, str) and is_valid_key_field(digest):
        book_id, fmt = get_book_by_checksum(digest)[:2]
        if book_id:
            found = (book_id, fmt)
    if found is None:
        from ..document_links import find_book, remember_link
        hit = find_book({k: data.get(k) for k in ("title", "authors", "filename")})
        if hit:
            found = hit
            if isinstance(digest, str) and is_valid_key_field(digest):
                remember_link(digest, *hit)
    book = _visible_book(found[0]) if found else None
    if not book:
        return _error("not_found", "No single library book matches this file", 404)
    return jsonify(_book_json(book, found[1]))


def _read_status(book_id):
    row = (ub.session.query(ub.ReadBook)
           .filter(ub.ReadBook.user_id == _user().id, ub.ReadBook.book_id == book_id).first())
    return _STATUS_NAMES.get(row.read_status if row else ub.ReadBook.STATUS_UNREAD, "unread")


def _progress(book):
    from ..web_reader import start_position
    fmt = next((d.format.upper() for d in book.data if d.format.upper() in ("EPUB", "KEPUB")), None)
    if not fmt:
        return None
    bookmark = (ub.session.query(ub.Bookmark)
                .filter(ub.Bookmark.user_id == _user().id, ub.Bookmark.book_id == book.id,
                        ub.Bookmark.format == fmt).first())
    try:
        place = start_position(_user(), book.id, fmt, bookmark)
    except Exception as e:
        log.warning("Sync API: could not read the position of book %s: %s", book.id, e)
        return None
    if place.get("source") == "none":
        return None
    pct = place.get("percentage")
    if pct is None and place.get("fraction") is not None:
        pct = place["fraction"] * 100
    return {"cfi": place.get("cfi"), "percentage": pct, "source": place.get("source"),
            "device": place.get("device"), "at": place.get("at")}


def _book_json(book, fmt=None):
    from ...api.serializers import author_name
    return {
        "book_id": book.id,
        "title": book.title,
        "authors": [author_name(a) for a in book.authors],
        "format": fmt,
        "formats": sorted({d.format.upper() for d in book.data}),
        "status": _read_status(book.id),
        "progress": _progress(book),
    }


@reader_sync.route("/books/<int:book_id>")
def book_info(book_id):
    book = _visible_book(book_id)
    if not book:
        return _error("not_found", "Book not found", 404)
    return jsonify(_book_json(book))


@reader_sync.route("/books/<int:book_id>/progress", methods=["PUT"])
def put_progress(book_id):
    book = _visible_book(book_id)
    if not book:
        return _error("not_found", "Book not found", 404)
    data = _body()
    if data is None:
        return _error("invalid_body", "Expected a JSON object", 400)
    cfi = data.get("cfi")
    if not isinstance(cfi, str) or not cfi.startswith("epubcfi(") or len(cfi) > MAX_CFI:
        return _error("invalid_cfi", "cfi must be an epubcfi(...) string", 400)
    fraction = data.get("fraction")
    if fraction is not None and (isinstance(fraction, bool) or not isinstance(fraction, (int, float))
                                 or not 0 <= fraction <= 1):
        return _error("invalid_fraction", "fraction must be a number from 0 to 1", 400)
    fmt = str(data.get("format") or "").upper() or \
        next((d.format.upper() for d in book.data if d.format.upper() in ("EPUB", "KEPUB")), None)
    if fmt not in ("EPUB", "KEPUB") or fmt not in {d.format.upper() for d in book.data}:
        return _error("unsupported_format", "Positions are kept for EPUB and KEPUB files", 422)
    from ..web_reader import save_position
    device = data.get("device")
    device = device.strip()[:MAX_SHORT] if isinstance(device, str) else None
    save_position(_user(), book_id, fmt, cfi, None if fraction is None else float(fraction), device=device)
    return jsonify({"progress": _progress(book), "status": _read_status(book_id)})


@reader_sync.route("/books/<int:book_id>/status", methods=["PUT"])
def put_status(book_id):
    if not _visible_book(book_id):
        return _error("not_found", "Book not found", 404)
    data = _body() or {}
    status = data.get("status")
    if status not in STATUSES:
        return _error("invalid_status", "status must be unread, reading or finished", 400)
    from ...api.actions import _set_read_status
    message = _set_read_status(book_id, STATUSES[status])
    if message:
        return _error("status_not_saved", message, 500)
    return jsonify({"status": status})


class _Book:
    """The library EPUB of one book, looked up once per request."""

    def __init__(self, book_id):
        self.book_id, self._path, self._looked = book_id, None, False
        self._kepub, self._kepub_looked = None, False

    @property
    def kepub(self):
        if not self._kepub_looked:
            from ..web_reader import library_kepub_path
            self._kepub, self._kepub_looked = library_kepub_path(self.book_id), True
        return self._kepub

    @property
    def path(self):
        if not self._looked:
            from ..web_reader import library_epub_path
            self._path, self._looked = library_epub_path(self.book_id), True
        return self._path


def _fill_xpointers(rows, book):
    """Give rows with a CFI, and Kobo highlights, their XPointers, once; returns whether
    any changed."""
    from .. import kobo_highlights
    from ..positions import cfi_range_to_xpointers
    if not book.path:
        return False
    kobo = [a for a in rows if a.source == KOBO_SOURCE and a.pos0 is None and a.deleted is None]
    # The Kobo reads the KEPUB CWA made from the library EPUB: its ranges map through it.
    changed = kobo_highlights.place(kobo, book.path, book.kepub) if kobo else False
    for a in rows:
        if a.pos0 or a.deleted is not None or a.source == KOBO_SOURCE or not a.cfi:
            continue
        ends = cfi_range_to_xpointers(book.path, a.cfi)
        if ends:
            a.pos0, a.pos1 = ends
            changed = True
    return changed


@reader_sync.route("/books/<int:book_id>/annotations")
def list_annotations(book_id):
    if not _visible_book(book_id):
        return _error("not_found", "Book not found", 404)
    xpointers = request.args.get("positions") == "xpointer"
    now = _now()
    query = ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.user_id == _user().id,
                                                      ReaderAnnotation.book_id == book_id,
                                                      # these have no place in the book
                                                      ReaderAnnotation.source != EXPORT_SOURCE)
    if not xpointers:
        # Kobo highlights have no CFI, so CFI apps could not place them.
        query = query.filter(ReaderAnnotation.source.notin_(READ_ONLY_SOURCES))
        # KOReader highlights CWA could not turn into a CFI: a CFI app cannot place them.
        query = query.filter(ReaderAnnotation.cfi != "")
    since_raw = request.args.get("since")
    if since_raw:
        since = _parse_time(since_raw)
        if since is None:
            return _error("invalid_since", "since must be an ISO 8601 time", 400)
        changed = ReaderAnnotation.updated > since
        if xpointers:
            # Kobo highlights never placed yet are new to KOReader, however old they are.
            changed = or_(changed, and_(ReaderAnnotation.source == KOBO_SOURCE, ReaderAnnotation.pos0.is_(None),
                                        ReaderAnnotation.deleted.is_(None)))
        query = query.filter(changed)
    else:
        query = query.filter(ReaderAnnotation.deleted.is_(None))
    rows = query.order_by(ReaderAnnotation.id).all()
    if xpointers and _fill_xpointers(rows, _Book(book_id)):
        try:
            ub.session.commit()  # a cache: the list is right either way
        except SQLAlchemyError as e:
            ub.session.rollback()
            log.warning("Sync API: could not keep XPointers for book %s: %s", book_id, e)
    if xpointers:
        # Kobo highlights go to KOReader only once their range maps onto the book (read-only:
        # the writes below leave Kobo rows alone, and the Kobo keeps its own).
        rows = [a for a in rows if a.source != KOBO_SOURCE or a.pos0]
    return jsonify({"annotations": [_annotation_json(a, xpointers) for a in rows], "now": _iso(now)})


_XPOINTER_PREFIX = "/body/"


def _xpointer(data, key):
    value = data.get(key)
    if value is None:
        return None, None
    if not isinstance(value, str) or not value.startswith(_XPOINTER_PREFIX) or len(value) > MAX_CFI:
        return None, "{} must be a KOReader XPointer".format(key)
    return value, None


def _fields(data, partial, book=None):
    """Validated column values from a request body, or an error string."""
    values = {}
    for key, limit in (("text", MAX_TEXT), ("note", MAX_TEXT), ("color", MAX_SHORT),
                       ("style", MAX_SHORT), ("chapter", MAX_SHORT * 4), ("device", MAX_SHORT)):
        value, err = _text(data, key, limit)
        if err:
            return None, err
        if value is not None:
            values[key] = value
    if partial:
        return values, None
    kind = data.get("kind", "highlight")
    if kind not in KINDS:
        return None, "kind must be highlight or bookmark"
    values["kind"] = kind
    client_id, err = _text(data, "client_id", MAX_SHORT)
    if err:
        return None, err
    if client_id:
        values["client_id"] = client_id
    created = _parse_time(data.get("created"))
    if created is not None:
        values["created"] = created
    cfi = data.get("cfi")
    if cfi is not None:
        if not isinstance(cfi, str) or not cfi.startswith("epubcfi(") or len(cfi) > MAX_CFI:
            return None, "cfi must be an epubcfi(...) string"
        values["cfi"] = cfi
        return values, None
    pos0, err0 = _xpointer(data, "pos0")
    pos1, err1 = _xpointer(data, "pos1")
    if err0 or err1:
        return None, err0 or err1
    if not pos0:
        return None, "cfi must be an epubcfi(...) string, or pos0 and pos1 KOReader XPointers"
    pos1 = pos1 or pos0
    from ..positions import xpointers_to_cfi_range
    values["pos0"], values["pos1"] = pos0, pos1
    values["cfi"] = (xpointers_to_cfi_range(book.path, pos0, pos1) if book and book.path else None) or ""
    return values, None


def _existing(book_id, values):
    """The annotation a create should update instead: same client id, else the same place."""
    base = ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.user_id == _user().id,
                                                     ReaderAnnotation.book_id == book_id,
                                                     ReaderAnnotation.source.notin_(READ_ONLY_SOURCES))
    order = (ReaderAnnotation.deleted.isnot(None), ReaderAnnotation.id.desc())
    if values.get("client_id"):
        row = base.filter(ReaderAnnotation.client_id == values["client_id"]).order_by(*order).first()
        if row is not None:
            return row
    # Two devices making the same selection make the same place: keep one annotation.
    if values["cfi"]:
        return base.filter(ReaderAnnotation.kind == values["kind"],
                           ReaderAnnotation.cfi == values["cfi"]).order_by(*order).first()
    return base.filter(ReaderAnnotation.kind == values["kind"], ReaderAnnotation.pos0 == values["pos0"],
                       ReaderAnnotation.pos1 == values["pos1"]).order_by(*order).first()


def _create(book_id, data, book):
    """(row, status) or (None, error message). Does not commit."""
    values, err = _fields(data, partial=False, book=book)
    if err:
        return None, err
    now = _now()
    row = _existing(book_id, values)
    status = 200
    if row is None:
        row = ReaderAnnotation(user_id=_user().id, book_id=book_id, created=now)
        ub.session.add(row)
        status = 201
    else:
        values.pop("created", None)  # keep when it was first made
        if row.deleted is not None:  # highlighting the same words again starts afresh
            row.note = row.color = row.style = ""
    if row.client_id and values.get("client_id") and row.client_id != values["client_id"]:
        values.pop("client_id")  # the same place from another device keeps the first id
    for key, value in values.items():
        setattr(row, key, value)
    row.updated, row.deleted = now, None
    return row, status


@reader_sync.route("/books/<int:book_id>/annotations", methods=["POST"])
def create_annotation(book_id):
    if not _visible_book(book_id):
        return _error("not_found", "Book not found", 404)
    data = _body()
    if data is None:
        return _error("invalid_body", "Expected a JSON object", 400)
    try:
        row, status = _create(book_id, data, _Book(book_id))
        if row is None:
            return _error("invalid_annotation", status, 400)
        ub.session.commit()
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Sync API: could not save an annotation for book %s: %s", book_id, e)
        return _error("not_saved", "The annotation could not be saved", 500)
    return jsonify(_annotation_json(row, xpointers=bool(row.pos0))), status


def _own_annotation(annotation_id):
    row = ub.session.get(ReaderAnnotation, annotation_id)
    if row is None or row.user_id != _user().id or row.source in READ_ONLY_SOURCES \
            or not _visible_book(row.book_id):
        return None
    return row


@reader_sync.route("/annotations/<int:annotation_id>", methods=["PUT"])
def update_annotation(annotation_id):
    row = _own_annotation(annotation_id)
    if row is None or row.deleted is not None:
        return _error("not_found", "Annotation not found", 404)
    data = _body()
    if data is None:
        return _error("invalid_body", "Expected a JSON object", 400)
    values, err = _fields(data, partial=True)
    if err:
        return _error("invalid_annotation", err, 400)
    try:
        for key, value in values.items():
            setattr(row, key, value)
        row.updated = _now()
        ub.session.commit()
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Sync API: could not update annotation %s: %s", annotation_id, e)
        return _error("not_saved", "The annotation could not be saved", 500)
    return jsonify(_annotation_json(row))


@reader_sync.route("/annotations/<int:annotation_id>", methods=["DELETE"])
def delete_annotation(annotation_id):
    row = _own_annotation(annotation_id)
    if row is None:
        return _error("not_found", "Annotation not found", 404)
    if row.deleted is None:
        try:
            row.deleted = row.updated = _now()
            ub.session.commit()
        except SQLAlchemyError as e:
            ub.session.rollback()
            log.error("Sync API: could not delete annotation %s: %s", annotation_id, e)
            return _error("not_saved", "The annotation could not be deleted", 500)
    return "", 204


MAX_BATCH = 500


def _batch_target(book_id, op):
    """The user's annotation in this book that an update or delete names, by id or client_id."""
    query = ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.user_id == _user().id,
                                                      ReaderAnnotation.book_id == book_id,
                                                      ReaderAnnotation.source.notin_(READ_ONLY_SOURCES))
    if isinstance(op.get("id"), int) and not isinstance(op.get("id"), bool):
        return query.filter(ReaderAnnotation.id == op["id"]).first()
    if isinstance(op.get("client_id"), str) and op["client_id"]:
        return (query.filter(ReaderAnnotation.client_id == op["client_id"])
                .order_by(ReaderAnnotation.id.desc()).first())
    return None


@reader_sync.route("/books/<int:book_id>/annotations/batch", methods=["POST"])
def batch_annotations(book_id):
    """Apply a device's queued changes in order and in one transaction.

    Each op gets a result ``{index, status, annotation?, error?}``; status is ``created``,
    ``updated``, ``deleted``, ``not_found`` or ``invalid``. A not_found delete means the
    annotation is already gone, which is what the device wanted.
    """
    if not _visible_book(book_id):
        return _error("not_found", "Book not found", 404)
    data = _body()
    ops = data.get("ops") if data else None
    if not isinstance(ops, list) or len(ops) > MAX_BATCH:
        return _error("invalid_body", "Expected {{ops: [...]}} with at most {} ops".format(MAX_BATCH), 400)
    book = _Book(book_id)
    results = []
    try:
        for index, op in enumerate(ops):
            kind = op.get("op") if isinstance(op, dict) else None
            if kind == "create":
                row, status = _create(book_id, op, book)
                if row is None:
                    results.append({"index": index, "status": "invalid", "error": status})
                    continue
                ub.session.flush()
                results.append({"index": index, "status": "created" if status == 201 else "updated",
                                "annotation": _annotation_json(row, xpointers=True)})
            elif kind in ("update", "delete"):
                row = _batch_target(book_id, op)
                if row is None or (kind == "update" and row.deleted is not None):
                    results.append({"index": index, "status": "not_found"})
                    continue
                if kind == "delete":
                    if row.deleted is None:
                        row.deleted = row.updated = _now()
                    results.append({"index": index, "status": "deleted", "annotation": _annotation_json(row, True)})
                    continue
                values, err = _fields(op, partial=True)
                if err:
                    results.append({"index": index, "status": "invalid", "error": err})
                    continue
                for key, value in values.items():
                    setattr(row, key, value)
                row.updated = _now()
                results.append({"index": index, "status": "updated", "annotation": _annotation_json(row, True)})
            else:
                results.append({"index": index, "status": "invalid", "error": "op must be create, update or delete"})
        ub.session.commit()
    except SQLAlchemyError as e:
        ub.session.rollback()
        log.error("Sync API: could not apply a batch for book %s: %s", book_id, e)
        return _error("not_saved", "The changes could not be saved", 500)
    return jsonify({"results": results, "now": _iso(_now())})


from . import device_library, plugin_update  # noqa: E402,F401  add their routes to the blueprint above
