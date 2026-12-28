# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Worker jobs that fill in calibre 9's page counts (cps/library/page_counter.py).

A service checks every few minutes for books waiting for a count and queues one
``page_count`` job on the light lane. Each job counts for at most a minute and a half,
so lookups and post-import steps queued behind it wait little; while books remain, the
service queues the next one soon after.

    CWA_PAGE_COUNT=0                    turn it off
    CWA_PAGE_COUNT_JOB_SECONDS=90       time budget for one job
    CWA_PAGE_COUNT_IDLE_SECONDS=600     how often to look when nothing was waiting
"""

import logging
import os
import shutil
import time

import cwa_jobs
from cwa_ingest_batch import _load_cps_file
from cwa_jobs import LANE_LIGHT
from cwa_paths import paths
from cwa_worker import handler, service

log = logging.getLogger("cwa-worker.page-count")

KIND = "page_count"
DEDUPE = "page_count"
BUSY_POLL_SECONDS = 20.0


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def enabled() -> bool:
    return os.environ.get("CWA_PAGE_COUNT", "1").strip().lower() not in ("0", "false", "no", "off")


def counter():
    return _load_cps_file("library/page_counter.py", "cwa_page_counter")


def writer_module():
    return _load_cps_file("library/writer.py", "cwa_library_writer")


def _library():
    """(library_dir, metadata.db path, writer) for the configured library."""
    library_dir = paths.library_dir()
    wm = writer_module()
    writer = wm.get_writer(library_dir)
    return library_dir, wm.library_db_path(library_dir, writer.env), writer


@handler(KIND, lane=LANE_LIGHT, lease_seconds=60.0)
def page_count(ctx, payload):
    library_dir, db_path, writer = _library()
    pc = counter()
    calibre_debug = writer_module()._find_calibre_debug(writer.calibredb or shutil.which("calibredb") or "calibredb")
    budget = float(payload.get("seconds") or _env_float("CWA_PAGE_COUNT_JOB_SECONDS", 90.0))
    deadline = time.monotonic() + budget

    def progress(done, total):
        ctx.progress(done / total if total else None, f"counted pages in {done} of {total} book(s)")

    def should_stop():
        try:
            ctx.check_cancelled()
        except Exception:
            return True
        return False

    try:
        stats = pc.count_pending(library_dir, db_path, calibre_debug=calibre_debug, lock=writer.exclusive,
                                 env=writer.env, max_books=int(payload.get("max_books") or 500),
                                 deadline=deadline, should_stop=should_stop, progress=progress)
    except pc.HelperError as e:
        raise cwa_jobs.JobError(f"page count helper: {e}", retryable=True, backoff=300.0)
    log.info("page counts: %s", stats)
    return stats


@service("page-count-scheduler")
def page_count_scheduler(worker) -> None:
    if not enabled():
        log.info("page counting is off (CWA_PAGE_COUNT=0)")
        return
    stop = worker.stop_event
    idle = _env_float("CWA_PAGE_COUNT_IDLE_SECONDS", 600.0)
    store = cwa_jobs.JobStore(worker.db_path)
    try:
        # Let the web app and ingest settle after a start.
        if stop.wait(_env_float("CWA_PAGE_COUNT_START_DELAY", 60.0)):
            return
        while not stop.is_set():
            wait = idle
            try:
                library_dir, db_path, _ = _library()
                waiting = counter().pending_count(db_path)
                last = store.list(kind=KIND, limit=1)
                broken = bool(last) and last[0].state in (cwa_jobs.FAILED, cwa_jobs.DEAD)
                if waiting and not broken:
                    store.enqueue(KIND, {}, lane=LANE_LIGHT, dedupe_key=DEDUPE, max_attempts=2)
                    wait = BUSY_POLL_SECONDS
                elif waiting:
                    # The last run failed (no calibre, helper crashed): try again at the idle pace.
                    store.enqueue(KIND, {}, lane=LANE_LIGHT, dedupe_key=DEDUPE, max_attempts=1, delay=idle)
            except Exception as e:
                log.warning("page count check failed: %s", e)
            if stop.wait(wait):
                return
    finally:
        store.close()
