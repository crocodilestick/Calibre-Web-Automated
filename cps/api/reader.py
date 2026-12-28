# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's reader: where to open a book and where to save the place.

One bookmark per user, book and format; the position is passed on to KOReader and Kobo
(progress_syncing.web_reader). Three kinds of reader share it:

* flow: foliate, for books and comics; the place is an epubcfi(...)
* page: the PDF.js and DjVu viewers in a frame (web.read_book), PDF.js under the app's own
  bars; the place is "page:12"
* audio: the player; the place is "time:73.5", in seconds
"""

import io
import os
import re
import tempfile
from datetime import timedelta

from flask import jsonify, request, send_file

from . import api_v1, api_error
from .serializers import author_name, cover_url_for, site_path
from .. import calibre_db, config, constants, db, logger, reader_files, ub
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano

log = logger.create()

# Formats the web app opens, in the order it picks one when none is asked for. Only EPUB
# positions reach KOReader as an exact place; every format saves a web bookmark
# and the read status and percentage (the Kobo bookmark), like EPUB.
_REPACKED = ("CBR", "CBT", "CB7", "TXT")  # opened as a CBZ or FB2 made by reader_files
_PAGED = ("PDF", "DJVU", "DJV")
_AUDIO = ("M4B",) + tuple(sorted(f.upper() for f in constants.EXTENSIONS_AUDIO if f != "m4b"))
READER_FORMATS = ("EPUB", "KEPUB", "AZW3", "MOBI", "AZW", "FB2", "CBZ", "CBR", "CBT", "CB7", "PDF", "DJVU", "DJV",
                  "TXT") + _AUDIO
_MOBI_FORMATS = ("AZW3", "MOBI", "AZW")
_MAX_CFI = 4096
_PLACE = {"flow": re.compile(r"epubcfi\(.*", re.S), "page": re.compile(r"page:[1-9]\d{0,6}"),
          "audio": re.compile(r"time:\d{1,9}(\.\d{1,3})?")}


def _kind(fmt):
    return "page" if fmt in _PAGED else "audio" if fmt in _AUDIO else "flow"


def _mobi_encrypted(path):
    """Whether a MOBI/AZW file is DRM protected (PalmDOC header encryption field).

    foliate cannot tell and would draw scrambled text, so the API refuses these.
    Unreadable or odd files are left to the reader to fail on."""
    try:
        with open(path, "rb") as f:
            head = f.read(86)
            if len(head) < 82 or head[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
                return False
            f.seek(int.from_bytes(head[78:82], "big") + 12)
            return int.from_bytes(f.read(2), "big") != 0
    except OSError:
        return False


def _format_path(book, fmt):
    data = next((d for d in book.data if d.format.upper() == fmt), None)
    if data is None or config.config_use_google_drive:
        return None
    return os.path.join(config.get_book_path(), book.path, data.name + "." + fmt.lower())


def _can_save():
    return bool(current_user.is_authenticated and not current_user.is_anonymous)


def _book_and_format(book_id, wanted):
    """(book, FORMAT) or an api_error response."""
    if not current_user.role_viewer():
        return None, api_error("forbidden", "You are not allowed to read books in the browser", 403)
    book = calibre_db.get_filtered_book(book_id)
    if not book:
        return None, api_error("not_found", "Book not found", 404)
    have = [d.format.upper() for d in book.data]
    if wanted:
        fmt = wanted.upper()
        if fmt not in have:
            return None, api_error("format_not_found", "The book has no {} file".format(fmt), 404)
        if fmt not in READER_FORMATS:
            return None, api_error("unsupported_format", "The web app can't read {} files".format(fmt), 422)
    else:
        fmt = next((f for f in READER_FORMATS if f in have), None)
        if fmt is None:
            return None, api_error("unsupported_format", "The book has no format the web app reads", 422)
    return (book, fmt), None


def _drm_error(book, fmt):
    if fmt in _MOBI_FORMATS:
        path = _format_path(book, fmt)
        if path and _mobi_encrypted(path):
            return api_error("drm_protected",
                             "This {} file is protected with DRM, so it can't be opened in the browser".format(fmt),
                             422)
    return None


def _bookmark(book_id, fmt):
    if not _can_save():
        return None
    return (ub.session.query(ub.Bookmark)
            .filter(ub.Bookmark.user_id == int(current_user.id), ub.Bookmark.book_id == book_id,
                    ub.Bookmark.format == fmt)
            .first())


def _start(book_id, fmt):
    """Where to open, with only places this kind of reader understands."""
    start = {"source": "none"}
    bookmark = _bookmark(book_id, fmt)
    if not _can_save():
        return start
    try:
        from ..progress_syncing.web_reader import start_position
        start = start_position(current_user, book_id, fmt, bookmark)
    except Exception as e:
        log.warning("Reader: could not work out the start position for book %s: %s", book_id, e)
        if bookmark is not None and bookmark.bookmark_key:
            start = {"cfi": bookmark.bookmark_key, "source": "web"}
    # The readers of CWA 4 kept bare numbers for comics (a page) and audio (seconds).
    kind = _kind(fmt)
    places = [{k: v for k, v in start.items() if k != "others"}] + start.get("others", [])
    usable = []
    for place in places:
        cfi = place.get("cfi")
        if kind == "audio" and cfi and re.fullmatch(r"\d{1,9}(\.\d+)?", cfi):
            place["cfi"] = "time:{:.1f}".format(float(cfi))
        elif cfi and not _PLACE[kind].fullmatch(cfi):
            del place["cfi"]
        if place["source"] != "none" and any(k in place for k in ("cfi", "fraction", "percentage")):
            usable.append(place)
    return dict(usable[0], others=usable[1:]) if usable else {"source": "none"}


def _file_url(book, fmt):
    ext = fmt.lower()
    if fmt in _REPACKED:
        return site_path("/api/v1/books/{}/reader/file/{}/book.{}".format(book.id, ext, "fb2" if fmt == "TXT" else "cbz"))
    if fmt in _PAGED:
        return site_path("/read/{}/{}?viewer=1".format(book.id, ext))
    return site_path("/show/{}/{}/book.{}".format(book.id, ext, "epub" if ext == "kepub" else ext))


def _log_open(book, fmt):
    """A READ row in the activity log, for stats and the recap."""
    if not _can_save():
        return
    try:
        import json
        from cwa_db import CWA_DB
        CWA_DB().log_activity(user_id=int(current_user.id), user_name=current_user.name, event_type="READ",
                              item_id=book.id, item_title=book.title,
                              extra_data=json.dumps({"format": fmt, "source": "web_app"}))
    except Exception as e:
        log.debug("Reader: could not log the read: %s", e)


@api_v1.route("/books/<int:book_id>/reader")
@login_required_if_no_ano
def reader_open(book_id):
    found, err = _book_and_format(book_id, request.args.get("format"))
    if err:
        return err
    book, fmt = found
    err = _drm_error(book, fmt)
    if err:
        return err
    start = _start(book_id, fmt)
    _log_open(book, fmt)
    return jsonify({
        "book_id": book.id,
        "title": book.title,
        "authors": [author_name(a) for a in db._ordered_authors(book)],
        "format": fmt,
        "formats": [f for f in READER_FORMATS if f in {d.format.upper() for d in book.data}],
        "kind": _kind(fmt),
        "file_url": _file_url(book, fmt),
        "cover_url": cover_url_for(book, "lg"),
        "start": start,
        "can_save": _can_save(),
        "user_id": int(current_user.id) if _can_save() else None,
        "can_download": bool(current_user.role_download()),
    })


@api_v1.route("/books/<int:book_id>/reader/file/<fmt>/<name>")
@login_required_if_no_ano
def reader_file(book_id, fmt, name):
    """A comic as a CBZ, a text as an FB2; `name` only gives the reader the extension."""
    found, err = _book_and_format(book_id, fmt)
    if err:
        return err
    book, fmt = found
    if fmt not in _REPACKED:
        return api_error("unsupported_format", "This format opens as it is", 422)
    data = next(d for d in book.data if d.format.upper() == fmt)
    path = _format_path(book, fmt)
    from_drive = None
    try:
        if config.config_use_google_drive:
            from ..gdriveutils import getFileFromEbooksFolder
            drive_file = getFileFromEbooksFolder(book.path, "{}.{}".format(data.name, fmt.lower()))
            if drive_file is None:
                return api_error("file_missing", "The file is missing from the library", 404)
            handle, from_drive = tempfile.mkstemp(prefix="cwa-reader-")
            os.close(handle)
            drive_file.GetContentFile(from_drive)
            path, etag = from_drive, None
        elif not path or not os.path.isfile(path):
            return api_error("file_missing", "The file is missing from the library", 404)
        else:
            stat = os.stat(path)
            etag = "r1-{:x}-{:x}".format(stat.st_mtime_ns, stat.st_size)
            if etag in request.if_none_match:
                return "", 304, {"ETag": '"{}"'.format(etag), "Cache-Control": "private, no-cache"}
        if fmt == "TXT":
            with open(path, "rb") as f:
                language = book.languages[0].lang_code if book.languages else ""
                out = io.BytesIO(reader_files.text_to_fb2(f.read(), book.title, language))
        else:
            out = reader_files.comic_to_cbz(path)
    except reader_files.CantRepack as exc:
        return api_error("unreadable_file", str(exc), 422)
    finally:
        if from_drive:
            os.remove(from_drive)
    response = send_file(out, mimetype="application/x-fictionbook+xml" if fmt == "TXT" else "application/vnd.comicbook+zip",
                         etag=etag or False)
    # Same user, same file: skip the unpacking when the book is opened again.
    response.headers["Cache-Control"] = "private, no-cache"
    return response


@api_v1.route("/books/<int:book_id>/reader/position", methods=["PUT"])
@login_required_if_no_ano
def reader_save(book_id):
    if not _can_save():
        return api_error("unauthorized", "Sign in to keep your place", 401)
    body = request.get_json(silent=True) or {}
    found, err = _book_and_format(book_id, body.get("format"))
    if err:
        return err
    __, fmt = found
    cfi = body.get("cfi")
    if not isinstance(cfi, str) or len(cfi) > _MAX_CFI or not _PLACE[_kind(fmt)].fullmatch(cfi):
        return api_error("invalid_cfi", "cfi must be an epubcfi(...), page:N or time:SECONDS, as the format has it", 400)
    fraction = body.get("fraction")
    if fraction is not None:
        if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not 0 <= fraction <= 1:
            return api_error("invalid_fraction", "fraction must be a number from 0 to 1", 400)
        fraction = float(fraction)
    from ..progress_syncing.web_reader import save_position
    save_position(current_user, book_id, fmt, cfi, fraction)
    return "", 204


@api_v1.route("/books/<int:book_id>/reader/session", methods=["PUT"])
@login_required_if_no_ano
def reader_session(book_id):
    """Time spent reading in the browser: ``{key, elapsed, seconds, fraction?}``.

    ``key`` names the sitting and stays the same while it goes on; ``elapsed`` is the seconds
    since it began by the browser's own count, so a wrong clock there does no harm; ``seconds``
    is how many of them were spent reading."""
    if not _can_save():
        return api_error("unauthorized", "Sign in to keep your reading time", 401)
    if not calibre_db.get_filtered_book(book_id, allow_show_archived=True):
        return api_error("not_found", "Book not found", 404)
    from ..progress_syncing import sessions
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    key, elapsed, seconds, fraction = (body.get(k) for k in ("key", "elapsed", "seconds", "fraction"))

    def number(value, top):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= top
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,64}", key):
        return api_error("invalid_session", "key must be 8 to 64 letters, digits or dashes", 400)
    if not number(elapsed, 7 * 86400) or not number(seconds, sessions.MAX_SECONDS) or seconds > elapsed + 1 \
            or not (fraction is None or number(fraction, 1)):
        return api_error("invalid_session", "elapsed, seconds and fraction must be numbers that fit together", 400)
    now = sessions.utcnow()
    percent = None if fraction is None else fraction * 100
    sessions.record(int(current_user.id), book_id, "web", key, now - timedelta(seconds=int(elapsed)), int(seconds),
                    ended=now, start_percent=percent, end_percent=percent)
    return "", 204
