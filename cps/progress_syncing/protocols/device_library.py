# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The library as a KOReader device keeps it: an index, book details, placeholders and files.

Part of the sync API (reader_sync), with the same sign-in, under ``/api/sync/v1``:

* ``GET  /library?scope=``           every book the device may have: ``[id, version, status]``
* ``GET  /library/scopes``           the libraries and shelves ``scope`` can name
* ``GET  /library/shelves``          the user's shelves with their book ids, for KOReader's collections
* ``GET  /library/reading``          the books being read, last read first: ``{id, percentage, at}``
* ``POST /library/books``            ``{ids: [...]}``, at most 100: file name, title, series, ...
* ``GET  /books/<id>/placeholder``   the small stand-in file (progress_syncing.placeholder)
* ``GET  /books/<id>/file``          the real book, for accounts that may download; ``?ending=pdf`` (epub,
                                     cbz) refuses one of another kind than the file it is for
* ``GET  /books/<id>/place``         where to open it, in KOReader's own terms

The index is always complete, never "changes since": locking an account, a tag rule, a hold
and an archive all change what a user may see without touching the book's modified date.
Send its ETag back as If-None-Match to get a 304 when nothing changed.

A device removes books that left the index, so the index must not be short by mistake. When
the user's library or restrictions can't be applied, other routes show no books; this one
answers with an error, and the device keeps what it has.
"""

import hashlib
import os
from datetime import timezone

from flask import Response, jsonify, request
from sqlalchemy import and_, func
from ... import calibre_db, config, db, libraries, logger, magic_shelf, ub
from .. import placeholder
from .reader_sync import _STATUS_NAMES, _body, _error, _iso, _progress, _user, _visible_book, reader_sync

log = logger.create()

# What a device gets, best first, and the ending KOReader needs.
FORMATS = {"EPUB": "epub", "KEPUB": "kepub.epub", "PDF": "pdf", "CBZ": "cbz"}
MAX_DETAILS = 100
MAX_SCOPES = 200
MAX_NAME_BYTES = 180
MAX_READING = 50


class ScopeError(Exception):
    """The index can't be trusted to be complete; ``args`` are _error()'s."""


def _pick_format(rows):
    """(format, size) of the file a device gets from (format, size) pairs, or None."""
    sizes = {fmt.upper(): size for fmt, size in rows}
    fmt = next((f for f in FORMATS if f in sizes), None)
    return (fmt, sizes[fmt] or 0) if fmt else None


def _ending(fmt):
    return FORMATS[fmt].rpartition(".")[2]


def _book_format(book):
    return _pick_format((d.format, d.uncompressed_size) for d in book.data)


def _version(last_modified, fmt, size):
    """The book's own version, then the placeholder's: a download only compares the first."""
    raw = "{}|{}|{}".format(last_modified, fmt, size)
    return "{}.{}".format(hashlib.sha256(raw.encode()).hexdigest()[:12], placeholder.BUILD)


def _check_restrictions(user):
    """Raise ScopeError where CalibreDB._restrictions() would quietly hide every book."""
    try:
        libraries.restriction(user, strict=True)
    except Exception as e:
        log.error("Sync API: the library of %s can't be applied: %s", user.name, e)
        raise ScopeError("library_unusable", "Your library's rules can't be applied. Ask your administrator.", 503)
    column = config.config_restricted_column
    if column and (user.allowed_column_value or user.denied_column_value) \
            and (column not in db.cc_classes or not hasattr(db.Books, "custom_column_" + str(column))):
        log.error("Sync API: custom column %s, which restricts %s, does not exist", column, user.name)
        raise ScopeError("restriction_unusable", "Your account's restrictions can't be applied. "
                                                 "Ask your administrator.", 503)


def _shelves(model, user):
    return ub.session.query(model).filter(ub.shelves_shown(model, user))


def _choices(user):
    """The libraries to choose from. An adult's own is what "all" already gives."""
    return [x for x in libraries.choices(user) if user.limited() or x.owner_id != user.id]


def _matching(condition, name):
    """Ids of the books ``condition()`` describes, or an error when its rules can't be applied."""
    try:
        # Read strictly: a skipped rule would change what is on the device.
        return {row[0] for row in calibre_db.session.query(db.Books.id).filter(condition())}
    except Exception as e:
        log.error("Sync API: the rules of %s can't be applied: %s", name, e)
        raise ScopeError("scope_unusable", "The rules of “{}” can't be applied".format(name), 503)


def _scope_ids(user, scope):
    """The ids ``scope`` names, or None for everything the user may see. "all" is the user's
    own library where there is one, as for a Kobo."""
    if scope in ("", "all"):
        library = libraries.device_library(user)
        return None if library is None else _matching(lambda: libraries.holds(library, strict=True), libraries.name_of(library))
    parts = scope.split(",")
    if len(parts) > MAX_SCOPES:
        raise ScopeError("invalid_scope", "Too many shelves", 400)
    wanted = set()
    for part in parts:
        kind, _sep, number = part.strip().partition(":")
        if kind not in ("library", "shelf", "magic") or not (number.isascii() and number.isdigit()):
            raise ScopeError("invalid_scope", "scope must be all, or library:<id>, shelf:<id>, magic:<id>", 400)
        number = int(number[:18])
        if kind == "shelf":
            found = _shelves(ub.Shelf, user).filter(ub.Shelf.id == number).first()
        elif kind == "magic":
            found = _shelves(ub.MagicShelf, user).filter(ub.MagicShelf.id == number).first()
        else:
            found = next((x for x in libraries.choices(user) if x.id == number), None)
        if found is None:
            raise ScopeError("scope_gone", "A library or shelf chosen for this device is gone. Choose again.", 409)
        if kind == "shelf":
            wanted.update(row[0] for row in
                          ub.session.query(ub.BookShelf.book_id).filter(ub.BookShelf.shelf == number))
        elif kind == "magic":
            wanted |= _matching(lambda: magic_shelf.build_strict_filter(found.rules, found.user_id), found.name)
        else:
            wanted |= _matching(lambda: libraries.holds(found, strict=True), libraries.name_of(found))
    return wanted


def _no_download():
    if _user().role_download():
        return None
    return _error("download_not_allowed", "Your account may not download books", 403)


@reader_sync.route("/library")
def library_index():
    blocked = _no_download()
    if blocked:
        return blocked
    user = _user()
    calibre_db.ensure_session()
    try:
        _check_restrictions(user)
        wanted = _scope_ids(user, request.args.get("scope", "all"))
    except ScopeError as e:
        return _error(*e.args)
    files = {}
    for book_id, fmt, size in calibre_db.session.query(db.Data.book, db.Data.format, db.Data.uncompressed_size):
        files.setdefault(book_id, []).append((fmt, size))
    statuses = dict(ub.session.query(ub.ReadBook.book_id, ub.ReadBook.read_status)
                    .filter(ub.ReadBook.user_id == user.id).all())
    books, skipped = [], 0
    for book_id, modified in (calibre_db.session.query(db.Books.id, db.Books.last_modified)
                              .filter(calibre_db.common_filters()).order_by(db.Books.id)):
        if wanted is not None and book_id not in wanted:
            continue
        file = _pick_format(files.get(book_id, ()))
        if file is None:
            skipped += 1
            continue
        books.append([book_id, _version(modified, *file), _STATUS_NAMES.get(statuses.get(book_id), "unread")])
    # ``count`` lets a device check that it has the whole list. ``skipped``: no format it can take.
    resp = jsonify({"books": books, "count": len(books), "skipped": skipped})
    resp.headers["Cache-Control"] = "private, no-cache"
    resp.add_etag()
    return resp.make_conditional(request)


@reader_sync.route("/library/scopes")
def library_scopes():
    user = _user()

    def named(rows, kind):
        return sorted(({"scope": "{}:{}".format(kind, row.id), "name": name or ""} for row, name in rows),
                      key=lambda x: x["name"].casefold())

    return jsonify({"libraries": named(((x, libraries.name_of(x)) for x in _choices(user)), "library"),
                    "shelves": named(((x, x.name) for x in _shelves(ub.Shelf, user)), "shelf"),
                    "magic_shelves": named(((x, x.name) for x in _shelves(ub.MagicShelf, user)), "magic")})


@reader_sync.route("/library/shelves")
def library_shelves():
    """``send`` is the id of the Send to device shelf, whose books a device downloads by itself."""
    from ...send_to_device import send_shelf
    user = _user()
    calibre_db.ensure_session()
    try:
        # Restrictions that can't be applied would look like emptied shelves.
        _check_restrictions(user)
    except ScopeError as e:
        return _error(*e.args)
    visible = {row[0] for row in calibre_db.session.query(db.Books.id).filter(calibre_db.common_filters())}
    shelves = _shelves(ub.Shelf, user).all()
    books = {shelf.id: [] for shelf in shelves}
    for shelf_id, book_id in (ub.session.query(ub.BookShelf.shelf, ub.BookShelf.book_id)
                              .filter(ub.BookShelf.shelf.in_(books)).order_by(ub.BookShelf.order, ub.BookShelf.id)):
        if book_id in visible:
            books[shelf_id].append(book_id)
    send = send_shelf(user)
    return jsonify({"shelves": [{"id": s.id, "name": s.name or "", "books": books[s.id]}
                                for s in sorted(shelves, key=lambda s: ((s.name or "").casefold(), s.id))],
                    "send": send.id if send else None})


@reader_sync.route("/library/reading")
def library_reading():
    """What this user is reading, in any app, for progress on placeholders and "continue
    reading" lists. ``at`` is a Unix time, ``percentage`` 0 to 100 or null."""
    user = _user()
    calibre_db.ensure_session()
    # Every app's percentage and time end up on the Kobo bookmark (kosync.update_book_read_status).
    at = func.coalesce(ub.KoboBookmark.last_modified, ub.ReadBook.last_modified)
    rows = (ub.session.query(ub.ReadBook.book_id, ub.KoboBookmark.progress_percent, at)
            .outerjoin(ub.KoboReadingState, and_(ub.KoboReadingState.user_id == ub.ReadBook.user_id,
                                                 ub.KoboReadingState.book_id == ub.ReadBook.book_id))
            .outerjoin(ub.KoboBookmark, ub.KoboBookmark.kobo_reading_state_id == ub.KoboReadingState.id)
            .filter(ub.ReadBook.user_id == user.id, ub.ReadBook.read_status == ub.ReadBook.STATUS_IN_PROGRESS)
            .order_by(at.desc()).all())
    visible = {row[0] for row in calibre_db.session.query(db.Books.id)
               .filter(db.ids_in(db.Books.id, {row[0] for row in rows})).filter(calibre_db.common_filters())}
    books, seen = [], set()
    for book_id, percentage, when in rows:
        if book_id in visible and book_id not in seen and when is not None and len(books) < MAX_READING:
            seen.add(book_id)
            when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
            books.append({"id": book_id, "percentage": percentage, "at": int(when.timestamp())})
    return jsonify({"books": books})


def _author_names(book):
    from ...api.serializers import author_name
    return [author_name(a) for a in book.authors]


def file_name(book, fmt):
    """What the device calls the file. The id keeps two books with one title apart; the
    device keeps the first name it was given, since KOReader files history by path."""
    from ...helper import get_valid_filename
    authors = _author_names(book)
    name = " - ".join([book.title or "Book"] + authors[:1])
    try:
        name = get_valid_filename(name, replace_whitespace=False)
    except ValueError:  # nothing usable left
        name = "Book"
    name = "".join("_" if c in '\\/:*?"<>|' or ord(c) < 32 else c for c in name)
    name = name.encode("utf-8", "ignore")[:MAX_NAME_BYTES].decode("utf-8", "ignore").strip(" .") or "Book"
    return "{} [{}].{}".format(name, book.id, FORMATS[fmt])


@reader_sync.route("/library/books", methods=["POST"])
def library_books():
    """Details for a batch. ``missing`` lists ids this user can't have (any more)."""
    data = _body()
    ids = data.get("ids") if data else None
    if not isinstance(ids, list) or len(ids) > MAX_DETAILS \
            or not all(isinstance(i, int) and not isinstance(i, bool) and 0 < i < 2 ** 63 for i in ids):
        return _error("invalid_body", "Expected {{ids: [...]}} with at most {} book ids".format(MAX_DETAILS), 400)
    user = _user()
    calibre_db.ensure_session()
    rows = calibre_db.session.query(db.Books).filter(db.Books.id.in_(ids)).filter(calibre_db.common_filters()).all()
    statuses = dict(ub.session.query(ub.ReadBook.book_id, ub.ReadBook.read_status)
                    .filter(ub.ReadBook.user_id == user.id, ub.ReadBook.book_id.in_(ids)).all())
    # Every app's percentage ends up on the Kobo bookmark (kosync.update_book_read_status).
    percentages = dict(ub.session.query(ub.KoboReadingState.book_id, ub.KoboBookmark.progress_percent)
                       .join(ub.KoboBookmark, ub.KoboBookmark.kobo_reading_state_id == ub.KoboReadingState.id)
                       .filter(ub.KoboReadingState.user_id == user.id, ub.KoboReadingState.book_id.in_(ids)).all())
    shelves = {}
    for book_id, shelf_id in (ub.session.query(ub.BookShelf.book_id, ub.BookShelf.shelf)
                              .join(ub.Shelf, ub.Shelf.id == ub.BookShelf.shelf)
                              .filter(ub.shelves_shown(ub.Shelf, user),
                                      ub.BookShelf.book_id.in_(ids))):
        shelves.setdefault(book_id, set()).add(shelf_id)
    books = []
    for book in rows:
        file = _book_format(book)
        if file is None:
            continue
        books.append({
            "id": book.id,
            "version": _version(book.last_modified, *file),
            "format": file[0],
            "file_name": file_name(book, file[0]),
            "size": file[1],  # of the stored file; metadata written on download changes it a little
            "title": book.title,
            "authors": _author_names(book),
            "tags": [t.name for t in book.tags],
            "series": book.series[0].name if book.series else None,
            "series_index": book.series_index if book.series else None,
            "status": _STATUS_NAMES.get(statuses.get(book.id), "unread"),
            "percentage": percentages.get(book.id),
            "shelves": sorted(shelves.get(book.id, ())),
        })
    found = {b["id"] for b in books}
    return jsonify({"books": books, "missing": sorted({i for i in ids if i not in found})})


def _device_book(book_id):
    """(book, (format, size)) or (None, error response)."""
    book = _visible_book(book_id)
    file = _book_format(book) if book else None
    if file is None:
        return None, _error("not_found", "Book not found", 404)
    return book, file


def _cover_path(book):
    if book.has_cover and not config.config_use_google_drive:
        return os.path.join(config.get_book_path(), book.path, "cover.jpg")
    return None


@reader_sync.route("/books/<int:book_id>/cover")
def book_cover(book_id):
    """CWA's cover for a download that can't hold one: a PDF goes out as it is stored."""
    book, file = _device_book(book_id)
    if book is None:
        return file
    data = placeholder.cover_jpeg(_cover_path(book), badge=False)
    if data is None:
        return _error("no_cover", "This book has no cover", 404)
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "private, no-cache"})


@reader_sync.route("/books/<int:book_id>/placeholder")
def book_placeholder(book_id):
    book, file = _device_book(book_id)
    if book is None:
        return file
    version = _version(book.last_modified, *file)
    data = placeholder.build({
        "book_id": book.id, "format": file[0], "version": version, "title": book.title,
        "authors": _author_names(book), "tags": [t.name for t in book.tags],
        "series": book.series[0].name if book.series else None, "series_index": book.series_index,
        "language": book.languages[0].lang_code if book.languages else None}, _cover_path(book))
    resp = Response(data, mimetype="application/octet-stream")
    resp.headers["Cache-Control"] = "private, no-cache"
    resp.headers["X-CWA-Version"] = version
    return resp


@reader_sync.route("/books/<int:book_id>/file")
def book_file(book_id):
    blocked = _no_download()
    if blocked:
        return blocked
    book, file = _device_book(book_id)
    if book is None:
        return file
    ending = request.args.get("ending")
    if ending and ending != _ending(file[0]):
        return _error("format_changed", "CWA now gives this book as {}. Sync the library to get it. If you downloaded "
                                        "this copy, delete it first.".format(file[0]), 409)
    from ...helper import get_download_link
    return get_download_link(book_id, file[0].lower(), "koreader")


@reader_sync.route("/books/<int:book_id>/place")
def book_place(book_id):
    """Where KOReader should open the book, so the plugin can set it before opening.

    ``progress`` is an XPointer, or a page number for PDF and CBZ; null when no place is
    known exactly. The same answer as Progress sync gives, found by book instead of checksum.
    """
    book, file = _device_book(book_id)
    if book is None:
        return file
    from ..positions import cfi_to_xpointer
    from ..web_reader import kosync_place_from_kobo, _kosync_row, library_epub_path, usable_by
    fmt, user = file[0], _user()
    place = {"progress": None, "percentage": None, "device": None, "at": None}
    row = _kosync_row(user.id, book_id, fmt)
    if fmt == "EPUB":
        try:
            kobo = kosync_place_from_kobo(user.id, book_id, row)
        except Exception as e:
            log.debug("Sync API: Kobo place of book %s not mapped: %s", book_id, e)
            kobo = None
        if kobo:
            return jsonify({"progress": kobo["progress"], "percentage": kobo["percentage"], "device": "Kobo",
                            "at": _iso(kobo["at"])})
    if row is not None and usable_by(row, fmt):
        # Another format of the same book shares the row: an XPointer means nothing in a PDF.
        exact = str(row.progress or "")
        fits = exact.isdigit() if fmt in ("PDF", "CBZ") else exact.startswith("/body")
        place = {"progress": exact if fits else None, "percentage": row.percentage, "device": row.device,
                 "at": _iso(row.timestamp)}
    elif fmt == "EPUB":
        # Nothing was synced from KOReader; the web reader's or an app's own place still counts.
        saved = _progress(book)
        if saved:
            path = library_epub_path(book_id)
            place = {"progress": cfi_to_xpointer(path, saved["cfi"]) if path and saved["cfi"] else None,
                     "percentage": saved["percentage"], "device": saved["device"], "at": saved["at"]}
    return jsonify(place)
