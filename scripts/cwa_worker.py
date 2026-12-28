# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cwa worker: one long-running process that runs the jobs in cwa.db.

    python3 scripts/cwa_worker.py            # run until stopped
    python3 scripts/cwa_worker.py --once     # run every due job, then exit

Each lane runs in its own thread and takes one job at a time:

* ``writer``: everything that writes to the Calibre library (ingest, cover
  enforcement, Convert Library, EPUB Fixer). Serial, so these never race.
* ``light``: lookups, zips, clean-up, backfills.

While a job runs, a ticker renews its lease. If the worker dies, the lease
runs out and the next worker start (or a running worker's sweep) puts the
job back in the queue, until its attempts are used up.

External tools go through :meth:`JobContext.run`: the child gets its own
process group, and a timeout or a cancel kills the whole group, so no
ebook-convert is left behind.

The worker exits on its own after ``--max-jobs`` jobs or ``--max-rss-mb``
of memory, and its supervisor (s6 or systemd) starts a fresh one.

Handlers register with :func:`handler`, long-running threads (the ingest
folder watcher) with :func:`service`. The image starts it in place of the bash
ingest service when ``CWA_AUTOMATION=worker``, with
``--handlers cwa_ingest_jobs``.
"""

import argparse
import contextlib
import importlib
import logging
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import uuid
from typing import Callable, Dict, Iterable, Optional

import cwa_jobs
from cwa_jobs import JobError, JobStore, LANE_FETCH, LANE_LIGHT, LANE_STORY, LANE_WRITER

# Run as a script, this file is __main__; handler modules import "cwa_worker".
# Make both names the same module so they register into one HANDLERS table.
if __name__ == "__main__":
    sys.modules.setdefault("cwa_worker", sys.modules[__name__])

log = logging.getLogger("cwa-worker")

HEARTBEAT_SECONDS = 10.0
SWEEP_SECONDS = 30.0
PRUNE_SECONDS = 24 * 3600.0
IDLE_POLL_SECONDS = 1.0
RESTART_SECONDS = 5.0     # after a lane or service crashed
# how often a running job looks for a cancel from the UI; the lease renews less often
CANCEL_POLL_SECONDS = 1.0


class JobCancelled(Exception):
    """Raised inside a handler when the job was cancelled."""


class CommandTimeout(JobError):
    """Raised by :meth:`JobContext.run` when the tool ran past its timeout."""

    def __init__(self, message: str, timeout: float):
        super().__init__(message, retryable=True)
        self.timeout = timeout


class _Handler:
    def __init__(self, kind: str, lane: str, func: Callable, lease_seconds: float):
        self.kind = kind
        self.lane = lane
        self.func = func
        self.lease_seconds = lease_seconds


HANDLERS: Dict[str, _Handler] = {}
SERVICES: Dict[str, Callable] = {}


def handler(kind: str, lane: str = LANE_LIGHT, lease_seconds: float = cwa_jobs.DEFAULT_LEASE_SECONDS):
    """Register ``func(ctx, payload) -> result`` for jobs of ``kind``.

    Raise :class:`cwa_jobs.JobError` to fail (``retryable=True`` to retry).
    Any other exception fails the job as not retryable, with its traceback.
    """
    def wrap(func):
        HANDLERS[kind] = _Handler(kind, lane, func, lease_seconds)
        return func
    return wrap


def service(name: str):
    """Register ``func(worker)``: a long-running thread started with the worker
    (not with ``--once``), such as the ingest folder watcher. It should return
    when ``worker.stop_event`` is set. If it raises, it is restarted after a pause.
    """
    def wrap(func):
        SERVICES[name] = func
        return func
    return wrap


@handler("noop", lane=LANE_LIGHT)
def _noop(ctx, payload):
    """Does nothing; used by health checks and tests."""
    return {"ok": True, "echo": payload.get("echo")}


def _rss_bytes() -> Optional[int]:
    try:
        with open("/proc/self/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    try:
        import resource
        # ru_maxrss is KiB on Linux; a peak, but better than nothing elsewhere
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024
    except Exception:
        return None


class JobContext:
    """What a handler gets besides its payload."""

    def __init__(self, store: JobStore, job: cwa_jobs.Job, worker_id: str, lease_seconds: float):
        self.job = job
        self.worker_id = worker_id
        self._store = store
        self._lease = lease_seconds
        self._lock = threading.Lock()
        self.cancel_event = threading.Event()
        self.lost_event = threading.Event()  # the lease was taken away
        self._progress = None
        self._message = None
        self._children = set()
        self._extra: Dict[int, cwa_jobs.Job] = {}   # jobs claimed with claim_more()
        self.cancelled_extra: set = set()          # of those, ids cancelled or lost meanwhile

    # handlers call these
    def progress(self, fraction: Optional[float] = None, message: Optional[str] = None) -> None:
        with self._lock:
            if fraction is not None:
                self._progress = max(0.0, min(1.0, float(fraction)))
            if message is not None:
                self._message = message

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set() or self.lost_event.is_set():
            raise JobCancelled("cancelled" if self.cancel_event.is_set() else "lease lost")

    # batches: more jobs of the same kind handled by this one call
    def claim_more(self, limit: int, kind: Optional[str] = None) -> list:
        """Claim up to ``limit`` more due jobs (default: this job's kind and lane).
        The worker renews their leases with this one's. Finish each with
        :meth:`complete_extra` or :meth:`fail_extra`; any left unfinished when
        the handler returns or raises go back to the queue without using an
        attempt."""
        jobs = self._store.claim_batch(self.worker_id, kind or self.job.kind, self.job.lane, limit,
                                       lease_seconds=self._lease)
        with self._lock:
            for j in jobs:
                self._extra[j.id] = j
        return jobs

    def extra_ids(self) -> list:
        with self._lock:
            return list(self._extra)

    def complete_extra(self, job_id: int, result=None, message: Optional[str] = None) -> bool:
        with self._lock:
            self._extra.pop(job_id, None)
        return self._store.complete(job_id, self.worker_id, result, message)

    def complete_extras(self, done: list) -> list:
        """complete_extra for many (job_id, result) pairs, in one transaction."""
        with self._lock:
            for job_id, _ in done:
                self._extra.pop(job_id, None)
        return self._store.complete_many(done, self.worker_id)

    def fail_extra(self, job_id: int, error: str, *, retryable: bool = False,
                   backoff: Optional[float] = None) -> Optional[str]:
        with self._lock:
            self._extra.pop(job_id, None)
        return self._store.fail(job_id, self.worker_id, error, retryable=retryable, backoff=backoff)

    def release_extra(self, job_id: int) -> bool:
        """Hand one claimed job back untouched (queued again, attempt refunded)."""
        with self._lock:
            self._extra.pop(job_id, None)
        return self._store.release(job_id, self.worker_id)

    def _release_extra(self) -> None:
        for job_id in self.extra_ids():
            self._store.release(job_id, self.worker_id)
        with self._lock:
            self._extra.clear()

    @property
    def store(self) -> JobStore:
        """The lane's job store (use only from the handler's own thread)."""
        return self._store

    def run(self, cmd, *, timeout: Optional[float] = None, check: bool = True,
            env: Optional[dict] = None, cwd: Optional[str] = None,
            capture: bool = True) -> subprocess.CompletedProcess:
        """Run an external tool in its own process group.

        A timeout raises CommandTimeout (a retryable JobError); a cancel raises
        JobCancelled. Either way the whole process group is killed first.
        With ``capture=False`` the tool writes straight to the worker's own
        stdout and stderr (the container log), and the result holds no output.
        """
        self.check_cancelled()
        pipe = subprocess.PIPE if capture else None
        proc = subprocess.Popen(cmd, stdout=pipe, stderr=pipe, text=True,
                                env=env, cwd=cwd, start_new_session=True)
        with self._lock:
            self._children.add(proc)
        started = cwa_jobs.process_start_time(proc.pid)
        if started:
            try:
                self._store.set_child(self.job.id, self.worker_id, f"{proc.pid}:{started}")
            except Exception:
                pass  # only used to clean up after a crash
        deadline = None if timeout is None else time.monotonic() + timeout
        try:
            while True:
                try:
                    out, err = proc.communicate(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if self.cancel_event.is_set() or self.lost_event.is_set():
                        _kill_group(proc)
                        proc.communicate()
                        self.check_cancelled()
                    if deadline is not None and time.monotonic() > deadline:
                        _kill_group(proc)
                        proc.communicate()
                        raise CommandTimeout(f"{os.path.basename(str(cmd[0]))} timed out after {timeout:.0f} s",
                                             timeout)
        finally:
            with self._lock:
                self._children.discard(proc)
            try:
                self._store.set_child(self.job.id, self.worker_id, None)
            except Exception:
                pass
        result = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
        if check and proc.returncode != 0:
            tail = (err or out or "").strip().splitlines()[-5:]
            raise JobError(f"{os.path.basename(str(cmd[0]))} exited with {proc.returncode}: " + " | ".join(tail))
        return result

    @contextlib.contextmanager
    def adopt(self, proc: subprocess.Popen):
        """Treat a long-lived helper process (started with start_new_session) as this
        job's child while it works for it: a cancel or shutdown kills its process
        group, and a crashed worker's successor kills it (release_orphans)."""
        with self._lock:
            self._children.add(proc)
        started = cwa_jobs.process_start_time(proc.pid)
        if started:
            try:
                self._store.set_child(self.job.id, self.worker_id, f"{proc.pid}:{started}")
            except Exception:
                pass
        try:
            yield proc
        finally:
            with self._lock:
                self._children.discard(proc)
            if started:
                try:
                    self._store.set_child(self.job.id, self.worker_id, None)
                except Exception:
                    pass

    # the ticker calls these
    def _snapshot(self):
        with self._lock:
            return self._progress, self._message

    def _kill_children(self):
        with self._lock:
            children = list(self._children)
        for proc in children:
            _kill_group(proc)


def _kill_group(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        pgid = os.getpgid(proc.pid)
    except OSError:
        return
    for sig, wait in ((signal.SIGTERM, 5.0), (signal.SIGKILL, 5.0)):
        try:
            os.killpg(pgid, sig)
        except OSError:
            return
        try:
            proc.wait(timeout=wait)
            break
        except subprocess.TimeoutExpired:
            continue
    # Children that left the leader behind are still in the group
    try:
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        pass


class Worker:
    def __init__(self, *, db_path: Optional[str] = None,
                 lanes: Iterable[str] = (LANE_WRITER, LANE_LIGHT, LANE_FETCH, LANE_STORY),
                 max_jobs: int = 500, max_rss_mb: int = 1024, worker_id: Optional[str] = None,
                 version: str = "", sweep_seconds: float = SWEEP_SECONDS):
        self.db_path = db_path
        self.lanes = list(lanes)
        self.max_jobs = max_jobs
        self.max_rss = max_rss_mb * 1024 * 1024 if max_rss_mb else 0
        self.worker_id = worker_id or f"{os.uname().nodename}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        self.version = version
        self.sweep_seconds = sweep_seconds
        self.stop_event = threading.Event()
        self.paused = threading.Event()
        self.jobs_done = 0
        self.recycle_reason = None
        self._current: Dict[str, int] = {}
        self._lock = threading.Lock()
        self._services_up: set = set()   # reported in the heartbeat (Stats > Services)
        self._store = JobStore(db_path)

    # ── one job ───────────────────────────────────────────────────────────
    def run_job(self, store: JobStore, job: cwa_jobs.Job) -> str:
        spec = HANDLERS.get(job.kind)
        if spec is None:
            store.fail(job.id, self.worker_id, f"no handler for job kind '{job.kind}'", retryable=False)
            return cwa_jobs.FAILED
        ctx = JobContext(store, job, self.worker_id, spec.lease_seconds)
        # The claim used the lane's longest lease; switch to this handler's own
        store.heartbeat(job.id, self.worker_id, spec.lease_seconds)
        ticker_stop = threading.Event()
        ticker = threading.Thread(target=self._tick, args=(ctx, spec.lease_seconds, ticker_stop),
                                  name=f"lease-{job.id}", daemon=True)
        ticker.start()
        try:
            result = spec.func(ctx, job.payload)
            if ctx.lost_event.is_set():
                state = None
            else:
                state = cwa_jobs.DONE if store.complete(job.id, self.worker_id, result) else None
        except JobCancelled:
            state = cwa_jobs.CANCELLED if store.mark_cancelled(job.id, self.worker_id, "cancelled") else None
        except JobError as e:
            state = store.fail(job.id, self.worker_id, str(e), retryable=e.retryable, backoff=e.backoff)
        except Exception:
            state = store.fail(job.id, self.worker_id, traceback.format_exc(limit=8), retryable=False)
        finally:
            ticker_stop.set()
            ticker.join(timeout=5)
            ctx._release_extra()
        log.info("job %s %s (%s) -> %s", job.id, job.kind, f"attempt {job.attempts}", state or "lease lost")
        with self._lock:
            self.jobs_done += 1
        return state or "lost"

    def _tick(self, ctx: JobContext, lease: float, stop: threading.Event):
        store = JobStore(self.db_path)
        try:
            interval = max(0.2, lease / 3.0)
            poll = min(interval, CANCEL_POLL_SECONDS)
            next_beat = time.monotonic() + interval
            while not stop.wait(poll):
                if time.monotonic() < next_beat:
                    # between lease renewals only look for a cancel, so a click on
                    # the Tasks page reaches the job within a second
                    if not ctx.cancel_event.is_set():
                        try:
                            if store.state(ctx.job.id) == cwa_jobs.CANCEL_REQUESTED:
                                ctx.cancel_event.set()
                                ctx._kill_children()
                        except sqlite3.Error:
                            pass
                    continue
                next_beat = time.monotonic() + interval
                progress, message = ctx._snapshot()
                try:
                    state = store.heartbeat(ctx.job.id, self.worker_id, lease, progress, message)
                except sqlite3.Error as e:   # try again at the next poll, before the lease runs out
                    log.warning("could not renew job %s: %s", ctx.job.id, e)
                    next_beat = 0.0
                    continue
                if state is None:
                    ctx.lost_event.set()
                    ctx._kill_children()
                    return
                if state == cwa_jobs.CANCEL_REQUESTED:
                    ctx.cancel_event.set()
                    ctx._kill_children()
                for extra_id in ctx.extra_ids():
                    try:
                        extra_state = store.heartbeat(extra_id, self.worker_id, lease)
                    except sqlite3.Error as e:
                        log.warning("could not renew job %s: %s", extra_id, e)
                        next_beat = 0.0
                        continue
                    if extra_state in (None, cwa_jobs.CANCEL_REQUESTED):
                        with ctx._lock:
                            ctx.cancelled_extra.add(extra_id)
        finally:
            store.close()

    # ── lanes ─────────────────────────────────────────────────────────────
    def _kinds_for(self, lane: str):
        return [k for k, h in HANDLERS.items() if h.lane == lane]

    def _lane_loop(self, lane: str, once: bool):
        """Keep the lane running: an error outside a job (cwa.db locked while asking for the
        next one) would end this thread, and nothing else runs the lane's jobs."""
        while not self.stop_event.is_set():
            try:
                self._run_lane(lane, once)
                return
            except Exception:
                if once:
                    raise
                log.error("lane %s crashed; restarting in %g s\n%s", lane, RESTART_SECONDS,
                          traceback.format_exc(limit=8))
                self.stop_event.wait(RESTART_SECONDS)

    def _run_lane(self, lane: str, once: bool):
        store = JobStore(self.db_path)
        try:
            while not self.stop_event.is_set():
                if lane == LANE_WRITER and self.paused.is_set():
                    if once:
                        return
                    self.stop_event.wait(IDLE_POLL_SECONDS)
                    continue
                kinds = self._kinds_for(lane)
                lease = max((HANDLERS[k].lease_seconds for k in kinds), default=cwa_jobs.DEFAULT_LEASE_SECONDS)
                job = store.claim(self.worker_id, [lane], lease_seconds=lease, kinds=kinds)
                if job is None:
                    if once:
                        return
                    self.stop_event.wait(IDLE_POLL_SECONDS)
                    continue
                with self._lock:
                    self._current[lane] = job.id
                try:
                    self.run_job(store, job)
                finally:
                    with self._lock:
                        self._current.pop(lane, None)
                self._check_recycle()
        finally:
            store.close()

    def _check_recycle(self):
        with self._lock:
            if LANE_STORY in self._current:
                return   # a new worker would have to wait for it, and imports with it: recycle afterwards
        if self.max_jobs and self.jobs_done >= self.max_jobs:
            self.recycle_reason = f"ran {self.jobs_done} jobs"
        elif self.max_rss:
            rss = _rss_bytes()
            if rss and rss > self.max_rss:
                self.recycle_reason = f"memory {rss // (1024 * 1024)} MB"
        if self.recycle_reason and not self.stop_event.is_set():
            log.info("recycling: %s; finishing current jobs and exiting", self.recycle_reason)
            self.stop_event.set()

    # ── housekeeping ──────────────────────────────────────────────────────
    def _housekeeping(self, last: dict, now: float):
        if now - last.get("heartbeat", 0) >= HEARTBEAT_SECONDS:
            with self._lock:
                current = list(self._current.values())
                services = sorted(self._services_up)
            paused = self._store.worker_heartbeat(self.worker_id, current_jobs=current, jobs_done=self.jobs_done,
                                                  rss_bytes=_rss_bytes(), stopping=self.stop_event.is_set(),
                                                  services=services)
            (self.paused.set if paused else self.paused.clear)()
            last["heartbeat"] = now
        if now - last.get("sweep", 0) >= self.sweep_seconds:
            for job_id, state in self._store.recover_expired():
                log.warning("job %s had no live worker; now %s", job_id, state)
            last["sweep"] = now
        if now - last.get("prune", 0) >= PRUNE_SECONDS:
            removed = self._store.prune()
            if removed:
                log.info("pruned %s finished jobs older than 30 days", removed)
            last["prune"] = now

    def run(self, once: bool = False) -> int:
        # Tells ingest (in this process and its children) that metadata fetching can go to
        # its own lane instead of running inside the import.
        fetches = LANE_FETCH in self.lanes and cwa_jobs.METADATA_FETCH_KIND in self._kinds_for(LANE_FETCH)
        os.environ[cwa_jobs.FETCH_LANE_ENV] = "1" if fetches else "0"
        self._store.worker_register(self.worker_id, version=self.version, lanes=self.lanes)
        for job_id, state in self._store.release_orphans(self.worker_id):
            log.warning("job %s was held by a worker that is gone; now %s", job_id, state)
        last: dict = {}
        self._housekeeping(last, time.time())  # recover jobs a dead worker left behind
        threads = [threading.Thread(target=self._lane_loop, args=(lane, once), name=f"lane-{lane}", daemon=True)
                   for lane in self.lanes]
        for t in threads:
            t.start()
        if not once:
            for name, func in SERVICES.items():
                threading.Thread(target=self._run_service, args=(name, func), name=f"svc-{name}",
                                 daemon=True).start()
        try:
            while any(t.is_alive() for t in threads):
                self._housekeeping(last, time.time())
                for t in threads:
                    t.join(timeout=0.5)
        finally:
            self.stop_event.set()
            for t in threads:
                t.join(timeout=60)
            self._store.worker_unregister(self.worker_id)
            self._store.close()
            os.environ.pop(cwa_jobs.FETCH_LANE_ENV, None)
        return 0

    def _run_service(self, name: str, func: Callable):
        while not self.stop_event.is_set():
            with self._lock:
                self._services_up.add(name)
            try:
                func(self)
                return
            except Exception:
                with self._lock:
                    self._services_up.discard(name)
                log.error("service %s crashed; restarting in %g s\n%s", name, RESTART_SECONDS,
                          traceback.format_exc(limit=8))
                self.stop_event.wait(RESTART_SECONDS)
            finally:
                with self._lock:
                    self._services_up.discard(name)

    def stop(self, *_):
        log.info("stop requested; finishing current jobs")
        self.stop_event.set()


def _load_extra_handlers(names: Iterable[str]) -> None:
    for name in names:
        name = name.strip()
        if name:
            importlib.import_module(name)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="cwa-worker", description="Run CWA's background jobs.")
    parser.add_argument("--once", action="store_true", help="run every due job, then exit")
    parser.add_argument("--lanes", default=f"{LANE_WRITER},{LANE_LIGHT},{LANE_FETCH},{LANE_STORY}")
    parser.add_argument("--max-jobs", type=int, default=int(os.environ.get("CWA_WORKER_MAX_JOBS", 500)))
    parser.add_argument("--max-rss-mb", type=int, default=int(os.environ.get("CWA_WORKER_MAX_RSS_MB", 1024)))
    parser.add_argument("--db", default=None, help="path to cwa.db (default: from cps/paths.py)")
    parser.add_argument("--sweep-seconds", type=float, default=SWEEP_SECONDS,
                        help="how often to requeue jobs whose worker died")
    parser.add_argument("--handlers", default=os.environ.get("CWA_WORKER_HANDLERS", ""),
                        help="comma-separated modules that register extra handlers")
    parser.add_argument("--allow-root", action="store_true", help="run even as root (not recommended)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=os.environ.get("CWA_WORKER_LOG_LEVEL", "INFO"),
                        format="[cwa-worker] %(asctime)s %(levelname)s %(message)s")

    if hasattr(os, "geteuid") and os.geteuid() == 0 and not args.allow_root:
        log.error("refusing to run as root: files it writes would be owned by root. "
                  "Run it as the app user (abc in Docker), or pass --allow-root.")
        return 2

    _load_extra_handlers(args.handlers.split(","))
    worker = Worker(db_path=args.db, lanes=[l.strip() for l in args.lanes.split(",") if l.strip()],
                    max_jobs=args.max_jobs, max_rss_mb=args.max_rss_mb, sweep_seconds=args.sweep_seconds)
    signal.signal(signal.SIGTERM, worker.stop)
    signal.signal(signal.SIGINT, worker.stop)
    log.info("started %s (lanes: %s, pid %s)", worker.worker_id, ",".join(worker.lanes), os.getpid())
    return worker.run(once=args.once)


if __name__ == "__main__":
    sys.exit(main())
