# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Libraries > Another Calibre library: copy its books into this one.

* GET    /admin/library-merge         the last or current run
* POST   /admin/library-merge/check   {folder}: what is in there, nothing is changed
* POST   /admin/library-merge         start: {folder, libraries, keep_both, columns}
* DELETE /admin/library-merge         stop; what was copied stays

scripts/library_merge.py reads the other library, scripts/cwa_merge_jobs.py copies it.
"""

from flask import jsonify

import library_merge as merge
from . import api_v1, api_error
from .admin import _admin_required, _json_body
from .. import libraries, logger
from ..cw_login import current_user
from ..services import task_jobs

log = logger.create()


def _store():
    return task_jobs.store()


def _last():
    jobs = _store().list(kind=merge.JOB_KIND, limit=1)
    return jobs[0] if jobs else None


def _view(job):
    if job is None:
        return {"job": None}
    error = (job.error or "").strip().splitlines()
    return {"job": {"state": job.state, "folder": job.payload.get("folder"), "progress": job.progress,
                    "message": job.message, "error": error[-1] if error else None, "result": job.result,
                    "finished_at": job.finished_at}}


@api_v1.route("/admin/library-merge")
@_admin_required
def library_merge_state():
    return jsonify(_view(_last()))


def _folder(body):
    folder = body.get("folder")
    return folder.strip() if isinstance(folder, str) else ""


@api_v1.route("/admin/library-merge/check", methods=["POST"])
@_admin_required
def library_merge_check():
    try:
        return jsonify(merge.look(_folder(_json_body())))
    except merge.MergeError as exc:
        return api_error("not_usable", str(exc), 409)
    except OSError as exc:
        log.warning("Could not look into the other library: %s", exc)
        return api_error("not_readable", "CWA can’t read this folder: {}".format(exc.strerror or exc), 409)


@api_v1.route("/admin/library-merge", methods=["POST"])
@_admin_required
def library_merge_start():
    body = _json_body()
    if not all(isinstance(body.get(key, False), bool) for key in ("keep_both", "columns")):
        return api_error("invalid_value", "keep_both and columns must be true or false", 400)
    wanted = body.get("libraries")
    try:
        if wanted is not None:
            wanted = libraries.checked_targets(current_user, wanted)
        found = merge.look(_folder(body))
    except libraries.NotATarget as exc:
        return api_error("invalid_library", str(exc), 400)
    except merge.MergeError as exc:
        return api_error("not_usable", str(exc), 409)
    last = _last()
    if last is not None and last.state in ("queued", "running", "cancel_requested"):
        return api_error("running", "A library is being copied already", 409)
    _store().enqueue(merge.JOB_KIND, {
        "folder": found["folder"], "libraries": wanted, "user_id": current_user.id,
        "keep_both": bool(body.get("keep_both")), "columns": bool(body.get("columns")),
        # books up to here were in CWA before; two alike in the other library stay two
        "below": libraries.library_books.highest_book_id(libraries._metadata_db()),
    }, lane="story", dedupe_key=merge.JOB_KIND, created_by="settings")
    log.info("Copying the library in %s was started by %s", found["folder"], current_user.name)
    return jsonify(_view(_last())), 202


@api_v1.route("/admin/library-merge", methods=["DELETE"])
@_admin_required
def library_merge_stop():
    job = _last()
    if job is not None:
        _store().request_cancel(job.id)
    return jsonify(_view(_last()))
