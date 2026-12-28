# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The WebDAV requests KOReader's statistics sync makes, answered by CWA. No plugin needed.

In KOReader: add a WebDAV cloud storage with CWA's ``<root>/kosync/statistics`` as the
address, the CWA username and a sync password. Then Reading statistics -> Settings ->
Cloud sync, and pick that storage. KOReader then calls:

* ``PROPFIND`` with ``Depth: 1`` to browse for a folder. One folder, ``KOReader``, is shown,
  since picking a folder is easier there than picking the top;
* ``GET <folder>/statistics.sqlite3``: 200, or 404 before the first sync;
* ``PUT <folder>/statistics.sqlite3`` with ``If-Match`` when the GET gave an ETag. A 412 makes
  it start over, without end in some versions, so the ETag is a strong one and a proxy that
  weakened it (``W/``) is forgiven.

Only that one file is taken. See plugins/cloudstorage.koplugin in KOReader for the client side.
"""

import hashlib
import os
import tempfile
from email.utils import formatdate
from xml.sax.saxutils import escape

from flask import Response, g, make_response, request, send_file

from ... import csrf, logger
from .. import koreader_statistics as statistics
from ..sync_password import note_use
from .kosync import (ERROR_UNAUTHORIZED_USER, KOSyncError, _require_kosync_enabled, authenticate_user,
                     handle_sync_error, kosync)

log = logger.create()

BASE = "/kosync/statistics"
FOLDER = "KOReader"
_METHODS = "OPTIONS, PROPFIND, GET, HEAD, PUT"


def _signed_in():
    """(user, sync password id or None, None) or (None, None, error response)."""
    blocked = _require_kosync_enabled()
    if blocked:
        return None, None, blocked
    try:
        user = authenticate_user()
    except KOSyncError as e:
        return None, None, handle_sync_error(e)
    if not user:
        resp = make_response(handle_sync_error(KOSyncError(ERROR_UNAUTHORIZED_USER, "Unauthorized")))
        resp.headers["WWW-Authenticate"] = 'Basic realm="CWA"'
        return None, None, resp
    password = g.get("kosync_password")
    password_id = password.id if password is not None else None
    note_use(password)
    return user, password_id, None


def _etag(path):
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
    except FileNotFoundError:
        return None
    return digest.hexdigest()[:32]


def _entry(href, path=None):
    if path is None:
        props = "<D:resourcetype><D:collection/></D:resourcetype>"
    else:
        stat = os.stat(path)
        props = ("<D:resourcetype/><D:getcontentlength>{}</D:getcontentlength><D:getlastmodified>{}</D:getlastmodified>"
                 .format(stat.st_size, formatdate(stat.st_mtime, usegmt=True)))
    return ("<D:response><D:href>{}</D:href><D:propstat><D:prop>{}</D:prop>"
            "<D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>").format(escape(href), props)


@csrf.exempt
@kosync.route(BASE, methods=["PROPFIND", "OPTIONS"], provide_automatic_options=False)
@kosync.route(BASE + "/", methods=["PROPFIND", "OPTIONS"], provide_automatic_options=False)
@kosync.route(BASE + "/" + FOLDER, methods=["PROPFIND", "OPTIONS"], provide_automatic_options=False)
@kosync.route(BASE + "/" + FOLDER + "/", methods=["PROPFIND", "OPTIONS"], provide_automatic_options=False)
def statistics_folder():
    user, password_id, error = _signed_in()
    if error:
        return error
    if request.method == "OPTIONS":
        return Response(status=200, headers={"DAV": "1", "Allow": _METHODS})
    here = request.script_root + request.path.rstrip("/")
    entries = [_entry(here + "/")]
    if request.headers.get("Depth", "1") != "0":
        if here.endswith("/" + FOLDER):
            path = statistics.file_path(user.id, password_id)
            if os.path.isfile(path):
                entries.append(_entry(here + "/" + statistics.FILE_NAME, path))
        else:
            entries.append(_entry("{}/{}/".format(here, FOLDER)))
    body = '<?xml version="1.0" encoding="utf-8"?><D:multistatus xmlns:D="DAV:">{}</D:multistatus>'.format(
        "".join(entries))
    return Response(body, status=207, content_type="application/xml; charset=utf-8", headers={"DAV": "1"})


def _receive(path):
    """The request body in a file beside ``path``, or None when it is too large."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".upload")
    size = 0
    with os.fdopen(handle, "wb") as out:
        while chunk := request.stream.read(1 << 20):
            size += len(chunk)
            if size > statistics.MAX_BYTES:
                break
            out.write(chunk)
    if size > statistics.MAX_BYTES:
        os.remove(temporary)
        return None
    return temporary


@csrf.exempt
@kosync.route(BASE + "/" + statistics.FILE_NAME, methods=["GET", "PUT"])
@kosync.route(BASE + "/" + FOLDER + "/" + statistics.FILE_NAME, methods=["GET", "PUT"])
def statistics_file():
    user, password_id, error = _signed_in()
    if error:
        return error
    path = statistics.file_path(user.id, password_id)
    etag = _etag(path)
    if request.method == "GET":
        if etag is None:
            return Response("Nothing synced yet", status=404, content_type="text/plain")
        answer = send_file(path, mimetype="application/octet-stream", conditional=False, etag=False)
        answer.headers["ETag"] = '"{}"'.format(etag)
        answer.headers["Cache-Control"] = "private, no-store, no-transform"
        return answer

    wanted = (request.headers.get("If-Match") or "").strip()
    if wanted and wanted != "*":
        if wanted[:2].upper() == "W/":
            wanted = wanted[2:].strip()
        # Some proxies add a suffix for the compressed form ("abc-gzip").
        if etag is None or not wanted.strip('"').startswith(etag):
            return Response("Changed since it was read", status=412, content_type="text/plain")
    temporary = None
    try:
        temporary = _receive(path)
        if temporary is None:
            return Response("Too large", status=413, content_type="text/plain")
        result = statistics.save_upload(user.id, password_id, temporary)
    except statistics.NotStatistics as e:
        log.warning("%s sent a file that is not KOReader's statistics: %s", user.name, e)
        return Response("Not a KOReader statistics file", status=422, content_type="text/plain")
    except Exception as e:
        log.error("Could not take in KOReader statistics from %s: %s", user.name, e)
        return Response("Could not save the statistics", status=500, content_type="text/plain")
    finally:
        if temporary and os.path.exists(temporary):
            os.remove(temporary)
    log.info("KOReader statistics from %s: %d books, %d new sittings", user.name, result["books"], result["new"])
    return Response(status=201 if etag is None else 204)
