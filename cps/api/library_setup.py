# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The first library setup (/setup): the only admin pages that work without a library.

* GET  /admin/library/setup  is there a library, and the folders worth offering
* POST /admin/library/setup  {"path", "create"}: open the library in a folder, or start an
  empty one there

Changing the folder later is PATCH /admin/config {"library": ...}; both save through
admin.apply_db_configuration.
"""

import os
import shutil

from flask import jsonify
from sqlalchemy.exc import InvalidRequestError, OperationalError

from . import api_error, api_v1
from .admin import _admin_required, _db_error, _json_body, _library_form
from .. import admin as classic
from .. import config, logger
from .. import paths as cwa_paths

log = logger.create()


def _has_library(path):
    return bool(path) and os.path.isfile(os.path.join(path, "metadata.db"))


def _payload():
    current = config.config_calibre_dir or ""
    default = cwa_paths.library_mount_dir()
    return {
        "configured": bool(config.db_configured),
        # The folder it had, when a library that worked before went missing.
        "previous": current,
        "suggested": current or default,
        "suggested_has_library": _has_library(current or default),
        "google_drive": bool(config.config_use_google_drive),
        "google_drive_available": bool(classic.feature_support.get("gdrive")),
    }


@api_v1.route("/admin/library/setup")
@_admin_required
def library_setup():
    return jsonify(_payload())


@api_v1.route("/admin/library/setup", methods=["POST"])
@_admin_required
def library_setup_save():
    if config.db_configured:
        return api_error("already_configured", "This server already has a library", 409)
    data = _json_body()
    if data is None or not isinstance(data.get("path"), str) or not isinstance(data.get("create", False), bool):
        return api_error("invalid_body", "Expected {\"path\": \"...\", \"create\": false}", 400)
    path = data["path"].strip()
    if os.path.basename(path).lower() == "metadata.db":
        path = os.path.dirname(path)
    if not os.path.isabs(path):
        return api_error("invalid_path", "Enter the full path of a folder on the server, starting with /", 400)
    path = os.path.normpath(path)

    created = None
    if data.get("create"):
        if _has_library(path):
            return api_error("library_exists", "This folder already holds a library. Open it instead.", 409)
        created = os.path.join(path, "metadata.db")
        try:
            os.makedirs(path, exist_ok=True)
            shutil.copyfile(os.path.join(cwa_paths.empty_library_dir(), "metadata.db"), created)
        except OSError as exc:
            log.error("Can't create a library in %s: %s", path, exc)
            return api_error("not_writable", "Can't write to this folder: {}".format(exc.strerror or exc), 409)
    # With Google Drive on, metadata.db comes from there (apply_db_configuration fetches it).
    elif not _has_library(path) and not config.config_use_google_drive:
        return api_error("no_library", "There is no metadata.db in this folder", 404)

    try:
        error, gdrive_error, warning = classic.apply_db_configuration(_library_form({"calibre_dir": path}))
    except (OperationalError, InvalidRequestError) as exc:
        config.load()
        return _db_error(exc)
    if error or not config.db_configured:
        if created:
            os.remove(created)
        config.load()
        return api_error("invalid_library", str(error or "This library can't be opened"), 409)
    warnings = [str(w) for w in (warning, gdrive_error) if isinstance(w, str) and w]
    return jsonify({**_payload(), "warnings": warnings})
