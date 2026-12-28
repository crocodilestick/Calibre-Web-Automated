# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Hand a file the web app itself put in the ingest folder straight to the job worker.

The ingest watcher would find the file too, but it then waits for the file's size to
hold still, because another program may still be copying it in. A web upload is
written in full under a temporary name and renamed into place, so it is complete
the moment it appears: the job queued here says so ("ready") and ingest starts on it
at once. The watcher's own event for the same file folds into this job (same dedupe
key); if it got there first, its queued job is marked ready instead.
"""

from typing import Optional

from cps import logger
from cps.services import task_jobs

log = logger.create()

# Must match scripts/cwa_ingest_jobs.py (INGEST_KIND, BUSY_MAX_ATTEMPTS, the watcher's
# dedupe key and lane); tests/unit/test_ingest_queue.py checks they do.
INGEST_KIND = "ingest_file"
INGEST_MAX_ATTEMPTS = 40
LANE = "writer"


def dedupe_key(path: str) -> str:
    return f"ingest:{path}"


def queue_ready(path: str, source: str = "upload") -> Optional[int]:
    """Queue ``path`` for import without the size check. None when the job worker is
    not running (the watcher, or the legacy ingest service, picks the file up as before)."""
    try:
        if not task_jobs.worker_alive():
            return None
        return task_jobs.store().enqueue_or_merge(
            INGEST_KIND, {"path": path, "source": source, "ready": True},
            dedupe_key=dedupe_key(path), lane=LANE, max_attempts=INGEST_MAX_ATTEMPTS,
            created_by="web-upload")
    except Exception as e:
        log.debug("Could not queue %s for ingest directly (the watcher will): %s", path, e)
        return None
