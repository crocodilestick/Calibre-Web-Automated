# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The job table in cwa.db: what the web app asks for, what the worker does.

Standard library only, so both the web process (which imports scripts/
modules) and the worker can use it without loading Flask.

A job moves through these states:

    queued ──claim──▶ running ──complete──▶ done
       ▲                │  │
       │   retryable    │  └──fail(retryable=False)──▶ failed
       └──(attempts <   │
           max_attempts)┤──fail, attempts used up──▶ dead   (the dead-letter list)
                        │
                        └──lease expired (worker died)──▶ queued again, or dead

    queued/running ──request_cancel──▶ cancel_requested ──▶ cancelled

``attempts`` counts claims, so a job whose worker is killed mid-run uses up
an attempt too and cannot loop forever. Every write runs in its own short
``BEGIN IMMEDIATE`` transaction, so two workers never claim the same row.
"""

import json
import os
import signal
import socket
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from cwa_paths import paths as _paths

QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
DEAD = "dead"
CANCEL_REQUESTED = "cancel_requested"
CANCELLED = "cancelled"

ACTIVE_STATES = (QUEUED, RUNNING, CANCEL_REQUESTED)
# Spelled out as in the index cwa_jobs_dedupe: SQLite uses that index only when it can see that the
# states match, not with "?". Without it each new job read all waiting ones.
_ACTIVE = "state IN ('queued', 'running', 'cancel_requested')"
FINISHED_STATES = (DONE, FAILED, DEAD, CANCELLED)

LANE_WRITER = "writer"  # anything that writes to the Calibre library; one at a time
LANE_LIGHT = "light"    # zips, clean-up, backfills, emails
LANE_FETCH = "fetch"    # metadata lookups: mostly waiting for other websites
LANE_STORY = "story"    # web story downloads, which can take hours each

METADATA_FETCH_KIND = "metadata_fetch"    # scripts/cwa_metadata_jobs.py; queued by ingest
METADATA_GAPS_KIND = "metadata_gaps"      # ... and by Settings > Metadata
METADATA_REPAIR_KIND = "metadata_repair"  # ... and by its page for books with wrong metadata
METADATA_REFRESH_KIND = "metadata_refresh"    # ... and for books somebody chose (cps/api/metadata_refresh.py)
FETCH_LANE_ENV = "CWA_METADATA_FETCH_LANE"   # "1" while the worker that started us runs that lane

DEFAULT_LEASE_SECONDS = 60
DEFAULT_MAX_ATTEMPTS = 3
WORKER_STALE_SECONDS = 30

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cwa_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    lane TEXT NOT NULL DEFAULT 'light',
    payload TEXT NOT NULL DEFAULT '{}',
    state TEXT NOT NULL DEFAULT 'queued',
    priority INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    not_before REAL NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    heartbeat_at REAL,
    lease_expires_at REAL,
    worker_id TEXT,
    progress REAL,
    message TEXT,
    result TEXT,
    error TEXT,
    dedupe_key TEXT,
    created_by TEXT,
    child_pgid TEXT
);
CREATE INDEX IF NOT EXISTS cwa_jobs_claim ON cwa_jobs (state, lane, not_before, priority, id);
CREATE INDEX IF NOT EXISTS cwa_jobs_kind ON cwa_jobs (kind, state);
CREATE UNIQUE INDEX IF NOT EXISTS cwa_jobs_dedupe ON cwa_jobs (dedupe_key)
    WHERE dedupe_key IS NOT NULL AND state IN ('queued', 'running', 'cancel_requested');
CREATE TABLE IF NOT EXISTS cwa_worker_status (
    worker_id TEXT PRIMARY KEY,
    pid INTEGER,
    host TEXT,
    version TEXT,
    started_at REAL,
    heartbeat_at REAL,
    lanes TEXT,
    watch_mode TEXT,
    current_jobs TEXT,
    jobs_done INTEGER NOT NULL DEFAULT 0,
    rss_bytes INTEGER,
    stopping INTEGER NOT NULL DEFAULT 0,
    services TEXT
);
CREATE TABLE IF NOT EXISTS cwa_worker_control (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    paused INTEGER NOT NULL DEFAULT 0,
    paused_reason TEXT,
    paused_at REAL
);
INSERT OR IGNORE INTO cwa_worker_control (id, paused) VALUES (1, 0);
"""


class JobError(Exception):
    """Raised by a job handler. ``retryable`` decides between a retry and failed."""

    def __init__(self, message: str, retryable: bool = False, backoff: Optional[float] = None):
        super().__init__(message)
        self.retryable = retryable
        self.backoff = backoff


@dataclass
class Job:
    id: int
    kind: str
    lane: str
    payload: dict
    state: str
    attempts: int
    max_attempts: int
    priority: int
    not_before: float
    created_at: float
    started_at: Optional[float]
    finished_at: Optional[float]
    heartbeat_at: Optional[float]
    lease_expires_at: Optional[float]
    worker_id: Optional[str]
    progress: Optional[float]
    message: Optional[str]
    result: Any
    error: Optional[str]
    dedupe_key: Optional[str]
    created_by: Optional[str]
    child_pgid: Optional[str] = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Job":
        data = {k: v for k, v in dict(row).items() if k in cls.__dataclass_fields__}
        data["payload"] = _loads(data.get("payload")) or {}
        data["result"] = _loads(data.get("result"))
        return cls(**data)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _loads(text):
    if text is None or text == "":
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _dumps(value) -> Optional[str]:
    if value is None:
        return None
    return json.dumps(value, default=str)


def _pid_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def process_start_time(pid: int) -> Optional[str]:
    """Field 22 of /proc/<pid>/stat: tells a process apart from a later one
    that reused its pid."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def kill_recorded_group(child: Optional[str]) -> bool:
    """SIGKILL a process group recorded by set_child, if its leader is still
    the same process. Returns True if a signal was sent."""
    if not child:
        return False
    pgid_text, _, started = str(child).partition(":")
    try:
        pgid = int(pgid_text)
    except ValueError:
        return False
    if pgid <= 1 or not started or process_start_time(pgid) != started:
        return False
    try:
        os.killpg(pgid, signal.SIGKILL)
        return True
    except OSError:
        return False


def default_backoff(attempts: int) -> float:
    """Seconds before retry number ``attempts``: 30 s, 2 min, 8 min, capped at 1 h."""
    return float(min(3600, 30 * (4 ** max(0, attempts - 1))))


class JobStore:
    """Thread-safe as long as each thread uses its own JobStore."""

    def __init__(self, db_path: Optional[str] = None, timeout: float = 30.0):
        self.db_path = db_path or _paths.cwa_db_path()
        directory = os.path.dirname(self.db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        self.con = sqlite3.connect(self.db_path, timeout=timeout, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
        try:
            self.con.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            pass  # e.g. a network share that can't do WAL; the default journal still works
        self._ensure_schema()

    # ── plumbing ──────────────────────────────────────────────────────────
    def close(self) -> None:
        self.con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _ensure_schema(self) -> None:
        self.con.executescript(_SCHEMA)
        cols = {r["name"] for r in self.con.execute("PRAGMA table_info(cwa_jobs)").fetchall()}
        if "child_pgid" not in cols:  # tables made before the column existed
            try:
                self.con.execute("ALTER TABLE cwa_jobs ADD COLUMN child_pgid TEXT")
            except sqlite3.OperationalError:
                pass  # another process added it first
        cols = {r["name"] for r in self.con.execute("PRAGMA table_info(cwa_worker_status)").fetchall()}
        if "services" not in cols:
            try:
                self.con.execute("ALTER TABLE cwa_worker_status ADD COLUMN services TEXT")
            except sqlite3.OperationalError:
                pass

    def _tx(self):
        return _Transaction(self.con)

    # ── web side ──────────────────────────────────────────────────────────
    def enqueue(self, kind: str, payload: Optional[dict] = None, *, lane: str = LANE_LIGHT,
                dedupe_key: Optional[str] = None, priority: int = 0, delay: float = 0.0,
                max_attempts: int = DEFAULT_MAX_ATTEMPTS, created_by: Optional[str] = None) -> int:
        """Add a job and return its id. With a dedupe_key that is already queued or
        running, nothing is added and the existing job's id is returned."""
        with self._tx():
            return self._insert(kind, payload, lane, dedupe_key, priority, delay, max_attempts,
                                created_by, time.time())

    def enqueue_many(self, kind: str, items: list, *, lane: str = LANE_LIGHT, priority: int = 0,
                     max_attempts: int = DEFAULT_MAX_ATTEMPTS, created_by: Optional[str] = None,
                     chunk: int = 500) -> list:
        """enqueue() for many (payload, dedupe_key) pairs, one transaction per chunk
        instead of one per job (a startup sweep of a big ingest folder). Returns the ids."""
        ids = []
        for start in range(0, len(items), chunk):
            now = time.time()
            with self._tx():
                for payload, dedupe_key in items[start:start + chunk]:
                    ids.append(self._insert(kind, payload, lane, dedupe_key, priority, 0.0,
                                            max_attempts, created_by, now))
        return ids

    def enqueue_or_merge(self, kind: str, payload: dict, *, dedupe_key: str, lane: str = LANE_LIGHT,
                         max_attempts: int = DEFAULT_MAX_ATTEMPTS, created_by: Optional[str] = None) -> int:
        """enqueue(), but when a job with ``dedupe_key`` is still queued, ``payload``'s keys
        are merged into that job's payload instead (a running one is left alone)."""
        with self._tx():
            row = self.con.execute(
                f"SELECT id, state, payload FROM cwa_jobs WHERE dedupe_key = ? AND {_ACTIVE}",
                (dedupe_key,)).fetchone()
            if row:
                if row["state"] == QUEUED:
                    merged = dict(_loads(row["payload"]) or {})
                    merged.update(payload)
                    self.con.execute("UPDATE cwa_jobs SET payload = ? WHERE id = ?",
                                     (_dumps(merged), row["id"]))
                return int(row["id"])
            return self._insert(kind, payload, lane, dedupe_key, 0, 0.0, max_attempts, created_by, time.time())

    def _insert(self, kind, payload, lane, dedupe_key, priority, delay, max_attempts, created_by, now) -> int:
        if dedupe_key is not None:
            row = self.con.execute(
                f"SELECT id FROM cwa_jobs WHERE dedupe_key = ? AND {_ACTIVE}",
                (dedupe_key,)).fetchone()
            if row:
                return int(row["id"])
        cur = self.con.execute(
            "INSERT INTO cwa_jobs (kind, lane, payload, state, priority, max_attempts, not_before,"
            " created_at, dedupe_key, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (kind, lane, _dumps(payload or {}), QUEUED, priority, max_attempts,
             now + max(0.0, delay), now, dedupe_key, created_by))
        return int(cur.lastrowid)

    def get(self, job_id: int) -> Optional[Job]:
        row = self.con.execute("SELECT * FROM cwa_jobs WHERE id = ?", (job_id,)).fetchone()
        return Job.from_row(row) if row else None

    def state(self, job_id: int) -> Optional[str]:
        """The job's state alone: a cheap read the worker makes every second for cancels."""
        row = self.con.execute("SELECT state FROM cwa_jobs WHERE id = ?", (job_id,)).fetchone()
        return row[0] if row else None

    def list(self, *, states: Optional[Iterable[str]] = None, kind: Optional[str] = None,
             limit: int = 100) -> list:
        sql = "SELECT * FROM cwa_jobs"
        where, args = [], []
        if states:
            states = list(states)
            where.append("state IN (%s)" % ",".join("?" * len(states)))
            args.extend(states)
        if kind:
            where.append("kind = ?")
            args.append(kind)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return [Job.from_row(r) for r in self.con.execute(sql, args).fetchall()]

    def counts(self) -> dict:
        rows = self.con.execute("SELECT state, COUNT(*) AS n FROM cwa_jobs GROUP BY state").fetchall()
        return {r["state"]: r["n"] for r in rows}

    def request_cancel(self, job_id: int) -> Optional[str]:
        """Queued jobs are cancelled at once; running ones are asked to stop.
        Returns the job's state afterwards, or None if there is no such job."""
        now = time.time()
        with self._tx():
            row = self.con.execute("SELECT state FROM cwa_jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return None
            state = row["state"]
            if state == QUEUED:
                self.con.execute("UPDATE cwa_jobs SET state = ?, finished_at = ? WHERE id = ?",
                                 (CANCELLED, now, job_id))
                return CANCELLED
            if state == RUNNING:
                self.con.execute("UPDATE cwa_jobs SET state = ? WHERE id = ?", (CANCEL_REQUESTED, job_id))
                return CANCEL_REQUESTED
            return state

    def wait(self, job_id: int, timeout: float, poll: float = 0.25) -> Optional[Job]:
        """Poll until the job finishes or ``timeout`` passes; returns the last view of it."""
        deadline = time.monotonic() + timeout
        job = self.get(job_id)
        while job is not None and job.state not in FINISHED_STATES and time.monotonic() < deadline:
            time.sleep(poll)
            job = self.get(job_id)
        return job

    # ── worker side ───────────────────────────────────────────────────────
    def claim(self, worker_id: str, lanes: Iterable[str],
              lease_seconds: float = DEFAULT_LEASE_SECONDS, kinds: Optional[Iterable[str]] = None) -> Optional[Job]:
        """Take the next due job in one of ``lanes``, or None."""
        lanes = list(lanes)
        now = time.time()
        sql = ("SELECT id FROM cwa_jobs WHERE state = ? AND not_before <= ? AND lane IN (%s)"
               % ",".join("?" * len(lanes)))
        args = [QUEUED, now, *lanes]
        if kinds is not None:
            kinds = list(kinds)
            if not kinds:
                return None
            sql += " AND kind IN (%s)" % ",".join("?" * len(kinds))
            args.extend(kinds)
        sql += " ORDER BY priority DESC, id ASC LIMIT 1"
        with self._tx():
            row = self.con.execute(sql, args).fetchone()
            if not row:
                return None
            self.con.execute(
                "UPDATE cwa_jobs SET state = ?, attempts = attempts + 1, worker_id = ?, started_at = ?,"
                " heartbeat_at = ?, lease_expires_at = ?, progress = NULL, message = NULL, error = NULL"
                " WHERE id = ?",
                (RUNNING, worker_id, now, now, now + lease_seconds, row["id"]))
            job = self.con.execute("SELECT * FROM cwa_jobs WHERE id = ?", (row["id"],)).fetchone()
        return Job.from_row(job)

    def claim_batch(self, worker_id: str, kind: str, lane: str, limit: int,
                    lease_seconds: float = DEFAULT_LEASE_SECONDS) -> list:
        """Take up to ``limit`` due jobs of one kind at once (oldest first), for
        handlers that process several jobs together. Each stays its own job:
        its own lease, attempts, result or error."""
        if limit <= 0:
            return []
        now = time.time()
        with self._tx():
            rows = self.con.execute(
                "SELECT id FROM cwa_jobs WHERE state = ? AND not_before <= ? AND lane = ? AND kind = ?"
                " ORDER BY priority DESC, id ASC LIMIT ?", (QUEUED, now, lane, kind, int(limit))).fetchall()
            ids = [int(r["id"]) for r in rows]
            if not ids:
                return []
            marks = ",".join("?" * len(ids))
            self.con.execute(
                "UPDATE cwa_jobs SET state = ?, attempts = attempts + 1, worker_id = ?, started_at = ?,"
                " heartbeat_at = ?, lease_expires_at = ?, progress = NULL, message = NULL, error = NULL"
                f" WHERE id IN ({marks})", (RUNNING, worker_id, now, now, now + lease_seconds, *ids))
            jobs = self.con.execute(f"SELECT * FROM cwa_jobs WHERE id IN ({marks}) ORDER BY id", ids).fetchall()
        return [Job.from_row(r) for r in jobs]

    def release(self, job_id: int, worker_id: str) -> bool:
        """Hand back a claimed job that was never started: queued again at once,
        and the claim does not count as an attempt."""
        with self._tx():
            cur = self.con.execute(
                "UPDATE cwa_jobs SET state = CASE WHEN state = ? THEN ? ELSE ? END,"
                " finished_at = CASE WHEN state = ? THEN ? ELSE NULL END,"
                " attempts = MAX(0, attempts - 1), worker_id = NULL, lease_expires_at = NULL, started_at = NULL"
                " WHERE id = ? AND worker_id = ? AND state IN (?, ?)",
                (CANCEL_REQUESTED, CANCELLED, QUEUED, CANCEL_REQUESTED, time.time(),
                 job_id, worker_id, RUNNING, CANCEL_REQUESTED))
            return cur.rowcount == 1

    def heartbeat(self, job_id: int, worker_id: str, lease_seconds: float = DEFAULT_LEASE_SECONDS,
                  progress: Optional[float] = None, message: Optional[str] = None) -> Optional[str]:
        """Renew the lease. Returns the job's state (cancel_requested means stop),
        or None when this worker no longer holds the job."""
        now = time.time()
        with self._tx():
            row = self.con.execute("SELECT state, worker_id FROM cwa_jobs WHERE id = ?", (job_id,)).fetchone()
            if not row or row["worker_id"] != worker_id or row["state"] not in (RUNNING, CANCEL_REQUESTED):
                return None
            sets = ["heartbeat_at = ?", "lease_expires_at = ?"]
            args: list = [now, now + lease_seconds]
            if progress is not None:
                sets.append("progress = ?")
                args.append(progress)
            if message is not None:
                sets.append("message = ?")
                args.append(message)
            args.append(job_id)
            self.con.execute(f"UPDATE cwa_jobs SET {', '.join(sets)} WHERE id = ?", args)
            return row["state"]

    def complete(self, job_id: int, worker_id: str, result: Any = None, message: Optional[str] = None) -> bool:
        return self._finish(job_id, worker_id, DONE, result=result, message=message, progress=1.0)

    def complete_many(self, done: list, worker_id: str) -> list:
        """complete() for many (job_id, result) pairs in one transaction; one commit
        instead of one per job. Returns the ids that were completed."""
        now = time.time()
        finished = []
        with self._tx():
            for job_id, result in done:
                cur = self.con.execute(
                    "UPDATE cwa_jobs SET state = ?, result = ?, progress = 1.0, finished_at = ?,"
                    " lease_expires_at = NULL WHERE id = ? AND worker_id = ? AND state IN (?, ?)",
                    (DONE, _dumps(result), now, job_id, worker_id, RUNNING, CANCEL_REQUESTED))
                if cur.rowcount == 1:
                    finished.append(job_id)
        return finished

    def mark_cancelled(self, job_id: int, worker_id: str, message: Optional[str] = None) -> bool:
        return self._finish(job_id, worker_id, CANCELLED, message=message)

    def fail(self, job_id: int, worker_id: str, error: str, *, retryable: bool = False,
             backoff: Optional[float] = None) -> Optional[str]:
        """Record a failure. Returns the new state: queued (will retry), failed or dead."""
        now = time.time()
        with self._tx():
            row = self.con.execute("SELECT state, worker_id, attempts, max_attempts FROM cwa_jobs WHERE id = ?",
                                   (job_id,)).fetchone()
            if not row or row["worker_id"] != worker_id or row["state"] not in (RUNNING, CANCEL_REQUESTED):
                return None
            if row["state"] == CANCEL_REQUESTED:
                new_state, not_before = CANCELLED, None
            elif not retryable:
                new_state, not_before = FAILED, None
            elif row["attempts"] >= row["max_attempts"]:
                new_state, not_before = DEAD, None
            else:
                delay = default_backoff(row["attempts"]) if backoff is None else backoff
                new_state, not_before = QUEUED, now + delay
            if new_state == QUEUED:
                self.con.execute(
                    "UPDATE cwa_jobs SET state = ?, not_before = ?, error = ?, worker_id = NULL,"
                    " lease_expires_at = NULL WHERE id = ?", (QUEUED, not_before, error, job_id))
            else:
                self.con.execute(
                    "UPDATE cwa_jobs SET state = ?, error = ?, finished_at = ?, lease_expires_at = NULL"
                    " WHERE id = ?", (new_state, error, now, job_id))
            return new_state

    def _finish(self, job_id, worker_id, state, *, result=None, message=None, progress=None) -> bool:
        now = time.time()
        with self._tx():
            cur = self.con.execute(
                "UPDATE cwa_jobs SET state = ?, result = ?, message = COALESCE(?, message),"
                " progress = COALESCE(?, progress), finished_at = ?, lease_expires_at = NULL"
                " WHERE id = ? AND worker_id = ? AND state IN (?, ?)",
                (state, _dumps(result), message, progress, now, job_id, worker_id, RUNNING, CANCEL_REQUESTED))
            return cur.rowcount == 1

    def recover_expired(self, now: Optional[float] = None) -> list:
        """Return jobs whose worker stopped renewing the lease to the queue,
        or to the dead-letter list when their attempts are used up."""
        now = time.time() if now is None else now
        changed = []
        with self._tx():
            rows = self.con.execute(
                "SELECT id, state, attempts, max_attempts FROM cwa_jobs"
                " WHERE state IN (?, ?) AND lease_expires_at IS NOT NULL AND lease_expires_at < ?",
                (RUNNING, CANCEL_REQUESTED, now)).fetchall()
            for row in rows:
                if row["state"] == CANCEL_REQUESTED:
                    new_state = CANCELLED
                elif row["attempts"] >= row["max_attempts"]:
                    new_state = DEAD
                else:
                    new_state = QUEUED
                if new_state == QUEUED:
                    self.con.execute(
                        "UPDATE cwa_jobs SET state = ?, worker_id = NULL, lease_expires_at = NULL,"
                        " error = 'worker stopped responding; requeued' WHERE id = ?", (QUEUED, row["id"]))
                else:
                    self.con.execute(
                        "UPDATE cwa_jobs SET state = ?, finished_at = ?, lease_expires_at = NULL,"
                        " error = COALESCE(error, 'worker stopped responding') WHERE id = ?",
                        (new_state, now, row["id"]))
                changed.append((int(row["id"]), new_state))
        return changed

    def set_child(self, job_id: int, worker_id: str, child: Optional[str]) -> None:
        """Record the process group a job's tool runs in (``pgid:starttime``),
        so a later worker can kill it if this one dies."""
        self.con.execute("UPDATE cwa_jobs SET child_pgid = ? WHERE id = ? AND worker_id = ?",
                         (child, job_id, worker_id))

    def release_orphans(self, worker_id: str) -> list:
        """At worker start: jobs held by an earlier worker process on this host
        that is gone (crash, container restart) get their lease ended now
        instead of when it would run out, then go through recover_expired.
        Worker ids are ``host:pid:random``; a pid that is ours or no longer
        exists cannot be that worker any more."""
        host, _, _ = worker_id.partition(":")
        rows = self.con.execute("SELECT id, worker_id, child_pgid FROM cwa_jobs"
                                " WHERE state IN (?, ?) AND worker_id IS NOT NULL",
                                (RUNNING, CANCEL_REQUESTED)).fetchall()
        stale = []
        for row in rows:
            parts = str(row["worker_id"]).split(":")
            if len(parts) != 3 or parts[0] != host or row["worker_id"] == worker_id:
                continue
            try:
                pid = int(parts[1])
            except ValueError:
                continue
            if pid == os.getpid() or not _pid_exists(pid):
                stale.append(int(row["id"]))
                kill_recorded_group(row["child_pgid"])
        if not stale:
            return []
        now = time.time()
        with self._tx():
            for job_id in stale:
                self.con.execute("UPDATE cwa_jobs SET lease_expires_at = ? WHERE id = ? AND state IN (?, ?)",
                                 (now - 1, job_id, RUNNING, CANCEL_REQUESTED))
        return self.recover_expired(now)

    def prune(self, older_than_days: float = 30.0) -> int:
        cutoff = time.time() - older_than_days * 86400
        with self._tx():
            cur = self.con.execute(
                "DELETE FROM cwa_jobs WHERE state IN (?, ?, ?, ?) AND finished_at IS NOT NULL AND finished_at < ?",
                (*FINISHED_STATES, cutoff))
            return cur.rowcount

    # ── worker status ─────────────────────────────────────────────────────
    def worker_register(self, worker_id: str, *, version: str = "", lanes: Iterable[str] = (),
                        watch_mode: str = "") -> None:
        now = time.time()
        with self._tx():
            self.con.execute(
                "INSERT INTO cwa_worker_status (worker_id, pid, host, version, started_at, heartbeat_at, lanes,"
                " watch_mode, jobs_done, stopping) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0)"
                " ON CONFLICT(worker_id) DO UPDATE SET pid = excluded.pid, host = excluded.host,"
                " version = excluded.version, started_at = excluded.started_at,"
                " heartbeat_at = excluded.heartbeat_at, lanes = excluded.lanes,"
                " watch_mode = excluded.watch_mode, jobs_done = 0, stopping = 0",
                (worker_id, os.getpid(), socket.gethostname(), version, now, now, ",".join(lanes), watch_mode))

    def worker_heartbeat(self, worker_id: str, *, current_jobs: Iterable[int] = (), jobs_done: int = 0,
                         rss_bytes: Optional[int] = None, stopping: bool = False,
                         services: Optional[Iterable[str]] = None) -> bool:
        """Returns the paused flag the web app may have set. ``services``: the
        worker's background services running right now (ingest-watcher, ...)."""
        with self._tx():
            self.con.execute(
                "UPDATE cwa_worker_status SET heartbeat_at = ?, current_jobs = ?, jobs_done = ?, rss_bytes = ?,"
                " stopping = ?, services = COALESCE(?, services) WHERE worker_id = ?",
                (time.time(), ",".join(str(j) for j in current_jobs), jobs_done, rss_bytes,
                 1 if stopping else 0, None if services is None else ",".join(sorted(services)), worker_id))
        return self.paused()

    def worker_unregister(self, worker_id: str) -> None:
        with self._tx():
            self.con.execute("DELETE FROM cwa_worker_status WHERE worker_id = ?", (worker_id,))

    def workers(self) -> list:
        return [dict(r) for r in self.con.execute(
            "SELECT * FROM cwa_worker_status ORDER BY started_at").fetchall()]

    def worker_alive(self, max_age: float = WORKER_STALE_SECONDS) -> bool:
        row = self.con.execute("SELECT MAX(heartbeat_at) AS hb FROM cwa_worker_status").fetchone()
        return bool(row and row["hb"] and time.time() - row["hb"] <= max_age)

    def set_paused(self, paused: bool, reason: Optional[str] = None) -> None:
        """Ask every worker, running or started later, to stop claiming writer-lane
        jobs (e.g. while an admin restores the library). Running jobs finish."""
        with self._tx():
            self.con.execute("UPDATE cwa_worker_control SET paused = ?, paused_reason = ?, paused_at = ? WHERE id = 1",
                             (1 if paused else 0, reason if paused else None, time.time() if paused else None))

    def paused(self) -> bool:
        row = self.con.execute("SELECT paused FROM cwa_worker_control WHERE id = 1").fetchone()
        return bool(row and row["paused"])

    def writer_busy(self) -> bool:
        """True while any writer-lane job is running (the restore waits for this)."""
        row = self.con.execute("SELECT 1 FROM cwa_jobs WHERE lane = ? AND state IN (?, ?) LIMIT 1",
                               (LANE_WRITER, RUNNING, CANCEL_REQUESTED)).fetchone()
        return row is not None


class _Transaction:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def __enter__(self):
        self.con.execute("BEGIN IMMEDIATE")
        return self.con

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.con.execute("COMMIT")
        else:
            self.con.execute("ROLLBACK")
        return False
