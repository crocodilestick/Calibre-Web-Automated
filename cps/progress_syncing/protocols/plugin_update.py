# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The CWA plugin for KOReader updates itself from here (cwaupdate.lua), without a cable.

Part of the sync API (reader_sync), with the same sign-in, under ``/api/sync/v1``:

* ``GET /plugin``             ``{version, build, files: [{name, size, sha256}]}``
* ``GET /plugin/file?name=``  one of those files

``?look=1`` on both adds the files of the CWA look, for a device whose download had them.
"""

from flask import jsonify, request, send_file

from ... import koreader_bundle, logger
from .reader_sync import _error, reader_sync

log = logger.create()


def _look():
    return request.args.get("look") == "1"


@reader_sync.route("/plugin")
def plugin_list():
    try:
        return jsonify(koreader_bundle.plugin_list(_look()))
    except (OSError, AttributeError) as e:  # not in this install, or without a version
        log.warning("The KOReader plugin can't be read: %s", e)
        return _error("not_found", "This server has no KOReader plugin", 404)


@reader_sync.route("/plugin/file")
def plugin_file():
    path = dict(koreader_bundle.plugin_files(_look())).get(request.args.get("name"))
    if path is None:
        return _error("not_found", "No such file in the plugin", 404)
    answer = send_file(path, mimetype="application/octet-stream", conditional=False, etag=False)
    answer.headers["Cache-Control"] = "private, no-store, no-transform"
    return answer
