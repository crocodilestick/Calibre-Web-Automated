# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Libraries > Folders and files > Originals folder: what CWA has seen there and what to do with it.

The worker does the scanning and copying (scripts/kept_originals.py). These routes read
its records in cwa.db and leave it requests there; they never touch the folder's files.
"""

import os

from flask import jsonify, request

import kept_originals
import shared_originals
from cwa_db import CWA_DB
from cwa_paths import paths

from . import api_v1, api_error, paging
from .cwa import _json_body, admin_only
from .serializers import serialize_pagination
from ..pagination import Pagination

# What a client may set, and the mode the worker reads. "new_only" becomes "on" once the
# worker has noted the files already there.
_MODES = {"on": kept_originals.ON, "paused": kept_originals.PAUSED, "new_only": kept_originals.BASELINE}
_LINK_PROBLEMS = {
    "other_mount": "A hard link can’t cross mounts. Mount one folder that holds both the originals folder and the "
                   "library, and point CWA at the two inside it. Nothing was changed.",
    "not_allowed": "CWA isn’t allowed to make hard links between the originals folder and the library. Give the user "
                   "CWA runs as (PUID and PGID) ownership of the originals, or keep copies.",
    "no_library": "CWA can’t find the library’s folder.",
}
_MODE_NAMES = {stored: name for name, stored in _MODES.items()}


def _store():
    CWA_DB().close()     # creates the tables when the worker has not run yet
    return kept_originals.Store()


def _overview(store):
    status = kept_originals.read_status()
    counts = store.counts()
    mode = store.mode()
    problem = kept_originals.folder_problem()
    kind, _sep, other = (problem or "").partition(":")
    shared, shared_bytes = shared_originals.totals(store.con)
    return {
        "folder": paths.originals_dir(),
        # CWA's own folder below the config folder; false for one the admin set or mounted
        "built_in": paths.originals_dir() == paths.default_originals_dir(),
        # whether CWA can create a library's folder in it
        "writable": not problem and os.access(paths.originals_dir(), os.W_OK | os.X_OK),
        "mount": paths.DEFAULT_ORIGINALS_DIR,
        "ingest_folder": paths.ingest_dir(),
        "problem": kind or None,
        "problem_folder": other or None,
        # null: the worker has not looked at the folder yet
        "mode": _MODE_NAMES.get(mode, mode),
        "found": status.get("found"),
        "to_copy": status.get("to_copy") or 0,
        "importing": len(store.waiting()),
        "unreadable": status.get("unreadable") or 0,
        "blocked": status.get("blocked"),
        "scanned_at": status.get("scanned_at"),
        "counts": counts,
        "hard_links": shared_originals.hard_links_on(store.con),
        # books whose copy in the library was replaced by a clone or a link, so far
        "shared": shared,
        "shared_bytes": shared_bytes,
    }


@api_v1.route("/admin/originals")
@admin_only
def originals_overview():
    with _store() as store:
        return jsonify(_overview(store))


@api_v1.route("/admin/originals", methods=["PATCH"])
@admin_only
def originals_set():
    body = _json_body()
    mode, links = body.get("mode"), body.get("hard_links")
    if links is not None and not isinstance(links, bool):
        return api_error("invalid_value", "hard_links must be true or false", 400)
    if (mode is not None or links is None) and (not isinstance(mode, str) or mode not in _MODES):
        return api_error("invalid_value", "mode must be one of: " + ", ".join(_MODES), 400)
    if links:
        problem = shared_originals.hard_link_problem()
        if problem:
            return api_error("conflict", _LINK_PROBLEMS[problem], 409)
    with _store() as store:
        if links is not None:
            shared_originals.set_hard_links(store.con, links)
        if mode is None:
            return jsonify(_overview(store))
        if mode == "new_only" and store.mode() == kept_originals.ON:
            return api_error("conflict", "Books in the folder are already being imported. Pause it first.", 409)
        store.set_mode(_MODES[mode])
        return jsonify(_overview(store))


@api_v1.route("/admin/originals/files")
@admin_only
def originals_files():
    page, per_page = paging()
    status = request.args.get("status") or None
    if status is not None and status not in kept_originals.STATUSES:
        return api_error("invalid_value", "status must be one of: " + ", ".join(kept_originals.STATUSES), 400)
    with _store() as store:
        items, total = store.listing(status, (request.args.get("q") or "").strip(), per_page, (page - 1) * per_page)
    return jsonify(serialize_pagination(Pagination(page, per_page, total), items))


@api_v1.route("/admin/originals/import-again", methods=["POST"])
@admin_only
def originals_import_again():
    """Import one file once more. The path must be one the worker recorded."""
    path = _json_body().get("path")
    if not isinstance(path, str) or not path:
        return api_error("invalid_value", "path is required", 400)
    with _store() as store:
        if store.mode() != kept_originals.ON:
            return api_error("conflict", "Importing from the originals folder is paused.", 409)
        if not store.has(path):
            return api_error("not_found", "CWA has no record of this file", 404)
        if not os.path.isfile(os.path.join(paths.originals_dir(), path)):
            return api_error("not_found", "The file is no longer in the originals folder", 404)
        store.request_again(path)
        return jsonify(_overview(store))
