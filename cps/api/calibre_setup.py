# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Server > Calibre, on a pip install only (``cwa`` sets CWA_INSTALL_KIND=pip).
The Docker image ships calibre, so there ``available`` is false and the card is hidden.

* GET  /admin/calibre          status, machine check, last install job
* POST /admin/calibre/install  queue the install on the job worker (cwa_calibre_jobs)
"""

import os
import sys

from flask import jsonify

from . import api_v1, api_error
from .admin import _admin_required, _json_body
from .. import logger
from .. import paths as cwa_paths

log = logger.create()

KIND = "calibre_install"

# what a pip install can't do until calibre is there (shown on the card)
NEEDS_CALIBRE = [
    "Importing formats other than EPUB (MOBI, AZW3, PDF, CBZ, FB2…) and converting them on import",
    "Converting books, and sending to a Kindle when that needs a conversion",
    "Writing edited covers and metadata into the book files",
    "Covers taken from newly imported EPUBs, and page counts",
]


def _installer():
    scripts = cwa_paths.scripts_dir()
    if scripts not in sys.path:
        sys.path.insert(1, scripts)
    import cwa_calibre_install
    return cwa_calibre_install


def _store():
    from ..services import task_jobs
    return task_jobs.store()


def available() -> bool:
    return os.environ.get("CWA_INSTALL_KIND", "").strip().lower() == "pip"


def _job_view(job):
    if job is None:
        return None
    return {"id": job.id, "state": job.state, "progress": job.progress, "message": job.message,
            "error": (job.error or "").strip().splitlines()[-1] if job.error else None,
            "result": job.result, "created_at": job.created_at, "finished_at": job.finished_at}


def _payload(run_version=True):
    inst = _installer()
    st = inst.status(run_version=run_version)
    jobs = _store().list(kind=KIND, limit=1)
    job = jobs[0] if jobs else None
    return {"available": True, "status": st, "machine": inst.check_machine(),
            "needs_calibre": NEEDS_CALIBRE, "job": _job_view(job)}


@api_v1.route("/admin/calibre")
@_admin_required
def calibre_setup_status():
    if not available():
        return jsonify({"available": False})
    return jsonify(_payload())


@api_v1.route("/admin/calibre/install", methods=["POST"])
@_admin_required
def calibre_setup_install():
    if not available():
        return api_error("not_available", "Calibre comes with the Docker image; nothing to install", 409)
    body = _json_body() or {}
    inst = _installer()
    check = inst.check_machine()
    if not check["ok"]:
        return api_error("unsupported", "; ".join(check["problems"]), 409)
    store = _store()
    store.enqueue(KIND, {"force": bool(body.get("force"))}, dedupe_key=KIND, created_by="settings")
    return jsonify(_payload(run_version=False)), 202
