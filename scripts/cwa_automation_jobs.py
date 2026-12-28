# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The s6 bash services that remained, as job worker services and jobs.

  metadata-change-detector  -> service "metadata-change-watcher" + job "cover_enforce" (writer)
  cwa-auto-zipper           -> service "auto-zipper" + job "auto_zip" (light), daily at 23:59 local
  cwa-checksum-backfill     -> job "checksum_backfill" (writer), queued once per worker start
  cwa-process-recovery      -> stale conversion temp cleanup at worker start (the root-only
                               ownership fixes stay in s6 until cwa init moves to Python)

Load with ``cwa_worker.py --handlers ...,cwa_automation_jobs``. The tools
themselves (cover_enforcer.py, auto_zip.py, generate_book_checksums.py) are
unchanged; each runs as a child the worker can time out and kill.
"""

import datetime
import glob
import json
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from typing import List, Optional

import cwa_jobs
from cwa_jobs import JobError, LANE_LIGHT, LANE_WRITER
from cwa_ingest_jobs import (InotifyUnavailable, InotifyWatcher, PollWatcher, poll_interval_for,
                             watch_mode)
from cwa_paths import paths
from cwa_worker import CommandTimeout, handler, service

log = logging.getLogger("cwa.automation")

COVER_ENFORCE_KIND = "cover_enforce"
AUTO_ZIP_KIND = "auto_zip"
CHECKSUM_KIND = "checksum_backfill"

LOG_EXTENSIONS = (".json", ".log")
ENFORCER_BUSY_EXIT = 2
ENFORCER_TIMEOUT = 15 * 60
ENFORCE_BATCH = 100        # jobs one run may take
ENFORCE_SECONDS = 20       # it starts no new book after this long, so imports wait no longer
EDITED_AGAIN = "the book was edited again meanwhile"
# Below ingest (priority 0): a burst of edits queues one cover_enforce job per log,
# each a full ebook-polish of the book (10 s to minutes on real files). They share
# the writer lane with ingest, so new books go first.
COVER_ENFORCE_PRIORITY = -10
ZIP_TIME = "23:59"
CHECKSUM_TABLE = "book_format_checksums"
# The web app creates the checksum table at start, but only while KOReader sync
# is on (enabling it later creates it and queues this job). The job waits
# about a minute for it, then ends as skipped: on a default install it never comes.
CHECKSUM_WAIT_ATTEMPTS = 6
CHECKSUM_WAIT_BACKOFF = 10.0
STALE_TEMP_MINUTES = 60


def _script(name: str, env_override: str) -> List[str]:
    custom = os.environ.get(env_override)
    if custom:
        return [custom]
    return [sys.executable, os.path.join(paths.scripts_dir(), name)]


# ── metadata change logs -> cover_enforce ─────────────────────────────────
def is_change_log(path: str) -> bool:
    return os.path.basename(path).lower().endswith(LOG_EXTENSIONS)


def submit_change_log(store: cwa_jobs.JobStore, path: str) -> Optional[int]:
    if not is_change_log(path):
        return None
    name = os.path.basename(path)
    return store.enqueue(COVER_ENFORCE_KIND, {"log": name}, lane=LANE_WRITER,
                         dedupe_key=f"cover_enforce:{name}", max_attempts=40,
                         priority=COVER_ENFORCE_PRIORITY, created_by="metadata-change-watcher")


@service("metadata-change-watcher")
def metadata_change_watcher(worker) -> None:
    stop = worker.stop_event
    root = paths.metadata_change_logs_dir()
    store = cwa_jobs.JobStore(worker.db_path)
    try:
        os.makedirs(root, exist_ok=True)

        def submit(path: str) -> None:
            submit_change_log(store, path)

        def rescan(top: str) -> None:
            for path in sorted(glob.glob(os.path.join(top, "*"))):
                if os.path.isfile(path):
                    submit(path)

        mode, why = watch_mode()
        inotify = None
        if mode == "inotify":
            try:
                inotify = InotifyWatcher(root)
            except InotifyUnavailable as e:
                mode, why = "poll", str(e)
        poller = PollWatcher(root) if mode == "poll" else None
        log.info("watching metadata change logs in %s (%s: %s)", root, mode, why)
        # cover_enforcer deletes each log it handles, so anything still here was
        # written while nothing was watching (bash lost these).
        rescan(root)
        poll_interval = poll_interval_for("CWA_METADATA_POLL_INTERVAL")
        next_poll = 0.0
        while not stop.is_set():
            if inotify is not None:
                try:
                    inotify.read(1.0, submit, rescan)
                except InotifyUnavailable as e:
                    log.warning("%s; switching to polling", e)
                    inotify.close()
                    inotify = None
                    poller = PollWatcher(root)
                    poller._index.clear()
            else:
                now = time.monotonic()
                if now >= next_poll:
                    poller.scan(submit)
                    next_poll = now + poll_interval
                stop.wait(min(1.0, max(0.05, next_poll - time.monotonic())))
        if inotify is not None:
            inotify.close()
    finally:
        store.close()


@handler(COVER_ENFORCE_KIND, lane=LANE_WRITER, lease_seconds=60)
def cover_enforce(ctx, payload):
    """Update the files of this log's book, and with the same calibre those of the next ones.

    Starting calibre costs seconds and a book far less, so waiting jobs are done together.
    A batch starts no new book after ENFORCE_SECONDS: imports share this lane and go first."""
    logs = {ctx.job.id: _log_name(payload)}
    logs.update((job.id, _log_name(job.payload)) for job in ctx.claim_more(ENFORCE_BATCH - 1))
    folder = paths.metadata_change_logs_dir()
    present = [name for name in logs.values() if name and os.path.exists(os.path.join(folder, name))]
    results = {name: {} for name in logs.values() if name not in present}
    failure = None
    if present:
        with tempfile.TemporaryDirectory(prefix="cwa-enforce-") as tmp:
            report = os.path.join(tmp, "results")
            try:
                proc = ctx.run(_script("cover_enforcer.py", "CWA_COVER_ENFORCER_CMD")
                               + ["--results", report, "--seconds", str(ENFORCE_SECONDS), "--logs", *present],
                               timeout=ENFORCER_TIMEOUT, check=False, capture=False)
                if proc.returncode == ENFORCER_BUSY_EXIT:
                    raise JobError("cover enforcer busy", retryable=True, backoff=15)
                if proc.returncode != 0:
                    failure = JobError(f"cover_enforcer.py exited with {proc.returncode}", retryable=True)
            except CommandTimeout as e:
                failure = e
            results.update(_read_results(report))

    done, lead = [], None
    for job_id, name in logs.items():
        result = results.get(name)
        if job_id == ctx.job.id:
            lead = result
        elif result is None:
            continue   # not reached: back to the queue, without using an attempt
        elif result.get("again"):
            ctx.fail_extra(job_id, EDITED_AGAIN, retryable=True, backoff=1)
        elif result.get("error"):
            # the enforcer recorded the failure and deleted the log; another try would find nothing
            ctx.fail_extra(job_id, result["error"])
        else:
            done.append((job_id, {"log": name}))
    if done:
        ctx.complete_extras(done)
    if lead is None:
        raise failure or JobError("cover_enforcer.py did not report back", retryable=True)
    if lead.get("again"):
        raise JobError(EDITED_AGAIN, retryable=True, backoff=1)
    if lead.get("error"):
        raise JobError(lead["error"], retryable=False)
    return {"log": logs[ctx.job.id], "books_in_batch": len(done) + 1}


def _log_name(payload) -> str:
    return os.path.basename(str(payload.get("log") or ""))


def _read_results(path: str) -> dict:
    results = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    result = json.loads(line)
                    results[result["log"]] = result
                except (ValueError, KeyError):
                    pass   # the last line of a run that was killed
    except FileNotFoundError:
        pass
    return results


# ── daily auto-zip ────────────────────────────────────────────────────────
def next_zip_time(now: datetime.datetime, at: str = ZIP_TIME) -> datetime.datetime:
    """Next local wall-clock ``at`` after ``now`` (naive local time)."""
    hour, minute = (int(x) for x in at.split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += datetime.timedelta(days=1)
    return target


@service("auto-zipper")
def auto_zipper(worker) -> None:
    stop = worker.stop_event
    at = os.environ.get("CWA_AUTO_ZIP_TIME", ZIP_TIME)
    store = cwa_jobs.JobStore(worker.db_path)
    try:
        while not stop.is_set():
            target = next_zip_time(datetime.datetime.now(), at)
            log.info("auto-zip next runs at %s", target.strftime("%Y-%m-%d %H:%M"))
            # wake at least once a minute so clock changes (DST, NTP) are followed
            while not stop.is_set() and datetime.datetime.now() < target:
                stop.wait(min(60.0, max(0.5, (target - datetime.datetime.now()).total_seconds())))
            if stop.is_set():
                return
            day = target.strftime("%Y-%m-%d")
            store.enqueue(AUTO_ZIP_KIND, {"date": day}, lane=LANE_LIGHT,
                          dedupe_key=f"auto_zip:{day}", max_attempts=1, created_by="auto-zipper")
            stop.wait(61)
    finally:
        store.close()


ZIP_ERRORS = {
    1: "auto_zip.py could not start (see the log above)",
    2: "auto_zip.py failed while zipping today's files",
    3: "auto_zip.py failed to remove the files it zipped",
}


# Only what CWA copied and still has in the library or replaced on purpose. failed/ and
# duplicates/ may hold the only copy of a file.
CLEANED_BACKUPS = ("imported", "converted", "fixed_originals", "duplicate_resolutions")


def remove_old_backups(days: int, now: Optional[float] = None) -> int:
    """Delete backups made more than `days` days ago; 0 keeps them all. Returns how many went."""
    if days <= 0:
        return 0
    oldest = (now or time.time()) - days * 86400
    removed = 0
    for kind in CLEANED_BACKUPS:
        folder = paths.processed_books_dir(kind)
        if not os.path.isdir(folder):
            continue
        with os.scandir(folder) as entries:
            entries = list(entries)
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
                # A copy can carry the date of the original file; ctime is when it was made.
                if max(info.st_mtime, info.st_ctime) >= oldest:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path)
                else:
                    os.remove(entry.path)
                removed += 1
            except OSError as e:
                log.warning("could not remove old backup %s: %s", entry.path, e)
    if removed:
        log.info("removed %s backup(s) older than %s days", removed, days)
    return removed


def _backup_keep_days() -> int:
    from cwa_db import CWA_DB
    return int(CWA_DB().cwa_settings.get("backup_keep_days") or 0)


@handler(AUTO_ZIP_KIND, lane=LANE_LIGHT, lease_seconds=60)
def auto_zip(ctx, payload):
    try:
        remove_old_backups(_backup_keep_days())
    except Exception as e:
        log.warning("could not remove old backups: %s", e)
    proc = ctx.run(_script("auto_zip.py", "CWA_AUTO_ZIP_CMD"), timeout=3600, check=False, capture=False)
    if proc.returncode != 0:
        raise JobError(ZIP_ERRORS.get(proc.returncode, f"auto_zip.py exited with {proc.returncode}"))
    return {"date": payload.get("date")}


# ── checksum backfill ─────────────────────────────────────────────────────
def checksum_table_ready(library: str) -> bool:
    db = os.path.join(library, "metadata.db")
    if not os.path.exists(db):
        return False
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                              (CHECKSUM_TABLE,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return False
    return row is not None


@handler(CHECKSUM_KIND, lane=LANE_WRITER, lease_seconds=60)
def checksum_backfill(ctx, payload):
    library = paths.library_dir()
    if not checksum_table_ready(library):
        wait = int(os.environ.get("CWA_CHECKSUM_WAIT_ATTEMPTS", CHECKSUM_WAIT_ATTEMPTS))
        if ctx.job.attempts >= wait:
            log.info("no %s table (KOReader sync off?); checksum backfill skipped", CHECKSUM_TABLE)
            return {"skipped": f"no {CHECKSUM_TABLE} table"}
        raise JobError(f"waiting for the web app to create {CHECKSUM_TABLE} in {library}/metadata.db",
                       retryable=True, backoff=CHECKSUM_WAIT_BACKOFF)
    cmd = _script("generate_book_checksums.py", "CWA_CHECKSUM_CMD") + ["--library-path", library,
                                                                       "--batch-size", "50"]
    proc = ctx.run(cmd, timeout=6 * 3600, check=False, capture=False)
    if proc.returncode != 0:
        # bash carried on too: KOReader sync works without the backfill, it only matches fewer books
        raise JobError(f"generate_book_checksums.py exited with {proc.returncode}")
    return {"library": library}


# ── start-up recovery ─────────────────────────────────────────────────────
def cleanup_conversion_temps(minutes: int = STALE_TEMP_MINUTES, now: Optional[float] = None) -> int:
    """What cwa-process-recovery's find calls did, limited to names CWA makes.

    In the conversion temp folder: staging* folders, *.tmp and *_converting_*
    files older than ``minutes``. In the system temp folder only the staging*
    folders, those a killed cover_enforce left, and *_converting_* files at its
    top level: outside Docker it is shared with every other program.
    """
    now = time.time() if now is None else now
    cutoff = now - minutes * 60
    removed = 0

    def old(path: str) -> bool:
        try:
            return os.lstat(path).st_mtime < cutoff
        except OSError:
            return False

    def drop(path: str) -> None:
        nonlocal removed
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            removed += 1
        except OSError as e:
            log.debug("could not remove %s: %s", path, e)

    conv = paths.conversion_tmp_dir()
    if os.path.isdir(conv):
        for dirpath, dirs, files in os.walk(conv):
            for d in list(dirs):
                if d.startswith("staging") and old(os.path.join(dirpath, d)):
                    drop(os.path.join(dirpath, d))
                    dirs.remove(d)
            for f in files:
                if (f.endswith(".tmp") or "_converting_" in f) and old(os.path.join(dirpath, f)):
                    drop(os.path.join(dirpath, f))
    sys_tmp = os.environ.get("TMPDIR") or "/tmp"
    if os.path.isdir(sys_tmp) and os.path.abspath(sys_tmp) != os.path.abspath(conv):
        try:
            names = os.listdir(sys_tmp)
        except OSError:
            names = []
        for name in names:
            path = os.path.join(sys_tmp, name)
            is_staging = name.startswith(("staging", "cwa-enforce-", "cwa-opf-")) and os.path.isdir(path)
            if (is_staging or "_converting_" in name) and old(path):
                drop(path)
    return removed


def boot_time() -> float:
    """When PID 1 started (the container, or the host outside Docker), as epoch seconds."""
    try:
        with open("/proc/stat") as f:
            btime = next(float(line.split()[1]) for line in f if line.startswith("btime "))
        with open("/proc/1/stat") as f:
            ticks = float(f.read().rsplit(")", 1)[1].split()[19])
        return btime + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, StopIteration, ValueError, IndexError):
        return 0.0


def queue_checksum_backfill(store: cwa_jobs.JobStore, since: Optional[float] = None) -> Optional[int]:
    """Once per boot, like the s6 oneshot: the worker recycles itself every few
    hundred jobs and must not rescan the library each time."""
    since = boot_time() if since is None else since
    for job in store.list(kind=CHECKSUM_KIND, limit=5):
        if job.state in cwa_jobs.ACTIVE_STATES or (job.finished_at or 0) >= since:
            return None
    return store.enqueue(CHECKSUM_KIND, {}, lane=LANE_WRITER, dedupe_key="checksum_backfill",
                         max_attempts=CHECKSUM_WAIT_ATTEMPTS + 2, created_by="automation-startup")


@service("automation-startup")
def automation_startup(worker) -> None:
    removed = cleanup_conversion_temps()
    if removed:
        log.info("removed %d stale conversion temp file(s)", removed)
    store = cwa_jobs.JobStore(worker.db_path)
    try:
        queue_checksum_backfill(store)
    finally:
        store.close()
