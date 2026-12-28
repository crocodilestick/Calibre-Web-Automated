# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Ad-hoc admin maintenance actions and diagnostic downloads.

Each route reuses the classic admin action it replaces:

* metadata backup: admin.queue_metadata_backup (helper.set_all_metadata_dirty);
* thumbnail cache: admin.update_thumbnails (helper.update_thumbnail_cache);
* reconnect the Calibre DB: admin.shutdown with parameter 2 (calibre_db.reconnect_db);
* duplicate cache: duplicates.invalidate_cache (CWA_DB.invalidate_duplicate_cache);
* restore the Calibre DB: admin.restore_calibre_db; the body must carry {"confirm": "RESTORE"};
* debug pack: debug_info.send_debug; Calibre-Web logs: admin.download_log;
* CWA service logs: the current-log and log-archive download routes in cwa_functions.

Downloads only serve whitelisted log names or archive files that pass the classic
secure_filename + directory containment checks; nothing else on disk is reachable.
"""

import os

from flask import Response, jsonify, send_file

from . import api_v1, api_error
from .admin import _admin_required, _json_body
from .cwa import _archived_log_path
from .. import admin as classic
from .. import calibre_db, config, cwa_functions, debug_info, helper, logger, ub

log = logger.create()

RESTORE_LOCK = "/tmp/restore_calibre_db.lock"
RESTORE_WORD = "RESTORE"


def _calibre_web_log(name):
    if name == "main":
        return logger.get_logfile(config.config_logfile)
    return logger.get_accesslogfile(config.config_access_logfile)


# Current logs by public name. Anything else must be a file in the CWA log archive.
_CURRENT_LOGS = {
    "main": lambda: _calibre_web_log("main"),
    "access": lambda: _calibre_web_log("access"),
    "convert-library": lambda: cwa_functions.CONVERT_LIBRARY_LOG,
    "epub-fixer": lambda: cwa_functions.EPUB_FIXER_LOG,
}


@api_v1.route("/admin/maintenance/metadata-backup", methods=["POST"])
@_admin_required
def maintenance_metadata_backup():
    log.warning("Queuing all books for metadata backup")
    helper.set_all_metadata_dirty()
    return jsonify({"message": "Books queued for metadata backup, check Tasks for the result"}), 202


@api_v1.route("/admin/maintenance/thumbnails", methods=["POST"])
@_admin_required
def maintenance_thumbnails():
    log.info("Update of Cover cache requested")
    from ..tasks.thumbnail import TaskGenerateCoverThumbnails
    try:
        task_id = helper.update_thumbnail_cache()
        book_count = len(TaskGenerateCoverThumbnails.get_books_with_covers())
    except Exception as exc:
        log.error("Error starting thumbnail refresh: %s", exc)
        return api_error("thumbnail_refresh_failed", "Failed to start thumbnail refresh: {}".format(exc), 500)
    if book_count:
        message = "Thumbnail cache refresh started for {} book(s). This may take a few minutes.".format(book_count)
    else:
        message = "No books with covers found to process."
    return jsonify({"message": message, "book_count": book_count,
                    "task_id": str(task_id) if task_id else None}), 202


@api_v1.route("/admin/maintenance/reconnect-db", methods=["POST"])
@_admin_required
def maintenance_reconnect_db():
    log.warning("reconnecting to Calibre database")
    calibre_db.reconnect_db(config, ub.app_DB_path)
    return jsonify({"message": "Database reconnected"})


@api_v1.route("/admin/maintenance/duplicates-cache", methods=["POST"])
@_admin_required
def maintenance_invalidate_duplicates():
    from cwa_db import CWA_DB
    try:
        ok = CWA_DB().invalidate_duplicate_cache()
    except Exception as exc:
        log.error("[cwa-duplicates] Error invalidating cache: %s", exc)
        ok = False
    if not ok:
        return api_error("invalidate_failed", "Failed to invalidate the duplicate cache", 500)
    log.info("[cwa-duplicates] Cache invalidated - will refresh on next status check")
    return jsonify({"message": "Duplicate cache invalidated; it is rebuilt on the next duplicate check"})


@api_v1.route("/admin/maintenance/restore-calibre-db", methods=["POST"])
@_admin_required
def maintenance_restore_calibre_db():
    data = _json_body() or {}
    if data.get("confirm") != RESTORE_WORD:
        return api_error("confirmation_required", 'Send {"confirm": "RESTORE"} to run the restore', 400)
    if os.path.exists(RESTORE_LOCK):
        return api_error("restore_in_progress", "A restore is already in progress", 409)
    ok, message = classic.restore_calibre_db()
    if not ok:
        return api_error("restore_failed", str(message), 500)
    return jsonify({"message": str(message)})


@api_v1.route("/admin/maintenance/debug")
@_admin_required
def maintenance_debug_pack():
    return debug_info.send_debug()


def _current_log_path(name):
    """The file of a current log, or None: it is off, goes to the console or isn't there yet."""
    path = _CURRENT_LOGS[name]()
    if path in (logger.LOG_TO_STDOUT, logger.LOG_TO_STDERR) or not path or not os.path.isfile(path):
        return None
    if name in ("main", "access") and not logger.is_valid_logfile(path):
        return None
    return path


@api_v1.route("/admin/maintenance/logs")
@_admin_required
def maintenance_logs():
    """The current logs that can be downloaded right now."""
    return jsonify({"current": [name for name in _CURRENT_LOGS if _current_log_path(name)
                                or (name == "main" and logger.is_stream(config.config_logfile))]})


@api_v1.route("/admin/maintenance/logs/<name>")
@_admin_required
def maintenance_download_log(name):
    """A current log by name (main, access, convert-library, epub-fixer) or an archived CWA log."""
    if name == "main" and logger.is_stream(config.config_logfile):
        # Streamed to the container output: offer what this process kept in memory.
        content, _ = logger.RECENT_LOG.tail(logger.RECENT_LOG.capacity)
        return Response("\n".join(content) + "\n", mimetype="text/plain",
                        headers={"Content-Disposition": 'attachment; filename="calibre-web-recent.log"'})
    if name in _CURRENT_LOGS:
        path = _current_log_path(name)
        if not path:
            return api_error("log_unavailable", "This log is not written to a file", 404)
        if name in ("main", "access"):
            # Same as the classic route: the log and its rotated parts in one file.
            return debug_info.assemble_logfiles(path)
        return send_file(path, as_attachment=True, download_name=os.path.basename(path))
    path = _archived_log_path(name)
    if not path:
        return api_error("not_found", "No such log", 404)
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))
