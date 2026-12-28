# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Background tasks on the job worker's table (``cwa_jobs`` in cwa.db).

With ``CWA_TASKS=jobs`` and a live job worker, ``WorkerThread.add`` stores a
task as a job instead of running it in the web process. The worker runs it in a
long-lived ``cps.task_runner`` process, so every web worker process sees the
same queue on the Tasks page and none of them does the work itself.

A task is stored as its class plus the arguments it was built with (captured by
``CalibreTask.__init_subclass__``). Anything that does not survive JSON, and
the task kinds in ``LOCAL_ONLY``, keeps running in-process as before.
"""

import json
import os
import sys
import threading
import time
from collections import namedtuple
from datetime import datetime
from typing import Optional

from cps import logger
from cps import paths as cwa_paths

log = logger.create()

KIND_LIGHT = "web_task"
KIND_WRITER = "web_task_write"
KINDS = (KIND_LIGHT, KIND_WRITER)

# Tasks that write to the Calibre library run in the writer lane, one at a time
# with ingest; everything else in the light lane.
WRITER_TASKS = frozenset({"TaskConvert", "TaskConvertLibraryRun", "TaskEpubFixerRun"})
# Tasks that must run in the process that queued them: a reconnect resets that
# process's own engine; the Hardcover lookup runs for hours, and
# the light lane has e-mails to send. So does a move from another book server.
LOCAL_ONLY = frozenset({"TaskReconnectDatabase", "TaskAutoHardcoverID", "TaskMoveIn"})

FINISHED_SHOWN = 20       # finished tasks kept on the Tasks page, like WorkerThread
_WORKER_CHECK_SECONDS = 10.0

# the status constants of cps.services.worker, repeated to avoid an import cycle
STAT_WAITING, STAT_FAIL, STAT_STARTED, STAT_FINISH_SUCCESS, STAT_ENDED, STAT_CANCELLED = range(6)
_TERMINAL = (STAT_FAIL, STAT_FINISH_SUCCESS, STAT_ENDED, STAT_CANCELLED)

QueuedTask = namedtuple('QueuedTask', 'num, user, added, task, hidden')


def mode() -> str:
    return (os.environ.get("CWA_TASKS") or "thread").strip().lower()


def _jobs_module():
    scripts = cwa_paths.scripts_dir()
    if scripts not in sys.path:
        sys.path.insert(1, scripts)
    import cwa_jobs
    return cwa_jobs


_local = threading.local()


def store():
    st = getattr(_local, "store", None)
    if st is None:
        st = _jobs_module().JobStore()
        _local.store = st
    return st


_worker_seen = {"at": 0.0, "alive": False}


def worker_alive() -> bool:
    now = time.monotonic()
    if now - _worker_seen["at"] > _WORKER_CHECK_SECONDS:
        try:
            _worker_seen["alive"] = bool(store().worker_alive())
        except Exception as e:
            log.warning("[tasks] could not read the job worker's status: %s", e)
            _worker_seen["alive"] = False
        _worker_seen["at"] = now
    return _worker_seen["alive"]


def active() -> bool:
    """True when tasks go to the job table (and the Tasks page reads it)."""
    return mode() == "jobs" and worker_alive()


# ── spec: the task's class and constructor arguments as JSON ──────────────
class NotPortable(Exception):
    pass


def _encode(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return {"__datetime__": value.isoformat()}
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise NotPortable("dict with non-string keys")
        return {k: _encode(v) for k, v in value.items()}
    # flask_babel lazy strings and markupsafe.Markup are text already rendered for this request
    if type(value).__name__ in ("LazyString", "Markup"):
        return str(value)
    raise NotPortable(f"cannot store a {type(value).__name__}")


def decode(value):
    if isinstance(value, list):
        return [decode(v) for v in value]
    if isinstance(value, dict):
        if set(value) == {"__datetime__"}:
            return datetime.fromisoformat(value["__datetime__"])
        return {k: decode(v) for k, v in value.items()}
    return value


def spec_of(task) -> dict:
    cls = type(task)
    if cls.__name__ in LOCAL_ONLY:
        raise NotPortable("runs in the web process")
    captured = getattr(task, "_spec", None)
    if captured is None:
        raise NotPortable("constructor arguments were not captured")
    args, kwargs = captured
    spec = {
        "module": cls.__module__,
        "cls": cls.__name__,
        "args": _encode(list(args)),
        "kwargs": _encode(dict(kwargs)),
        "scheduled": bool(getattr(task, "scheduled", False)),
        "name": str(task.name),
        "message": str(task.message) if task.message else "",
        "cancellable": bool(task.is_cancellable),
    }
    book_id = getattr(task, "book_id", None)
    if book_id is None:
        book_id = getattr(task, "bookId", None)
    if isinstance(book_id, int):
        spec["book_id"] = book_id
    json.dumps(spec)  # anything left over fails here, not in the worker
    return spec


def build(spec: dict):
    """The task object a spec describes (in the task runner)."""
    import importlib
    module = importlib.import_module(spec["module"])
    cls = getattr(module, spec["cls"])
    task = cls(*decode(spec.get("args") or []), **decode(spec.get("kwargs") or {}))
    task.scheduled = bool(spec.get("scheduled"))
    return task


def enqueue(user: Optional[str], task, hidden: bool = False) -> Optional[int]:
    """Store the task as a job. Returns its id, or None if it must run in-process."""
    try:
        spec = spec_of(task)
    except (NotPortable, TypeError, ValueError) as e:
        log.debug("[tasks] %s runs in-process: %s", type(task).__name__, e)
        return None
    spec["user"] = user if user is not None else "System"
    spec["hidden"] = bool(hidden)
    kind = KIND_WRITER if spec["cls"] in WRITER_TASKS else KIND_LIGHT
    lane = "writer" if kind == KIND_WRITER else "light"
    # Tasks never ran twice in the old queue either: one attempt, a failure is final.
    job_id = store().enqueue(kind, spec, lane=lane, max_attempts=1, created_by=spec["user"])
    task.job_id = job_id
    log.debug("[tasks] queued %s as job %s for %s", spec["cls"], job_id, spec["user"])
    return job_id


# ── what the Tasks page shows for a job ───────────────────────────────────
class JobTaskView:
    """Reads like a CalibreTask for the Tasks page and the status helpers."""

    def __init__(self, job):
        payload = job.payload or {}
        result = job.result if isinstance(job.result, dict) else {}
        self.job_id = job.id
        self.id = f"job-{job.id}"
        self.name = payload.get("name") or payload.get("cls") or job.kind
        self.message = payload.get("message") or ""
        self.is_cancellable = bool(payload.get("cancellable"))
        self.scheduled = bool(payload.get("scheduled"))
        self.self_cleanup = False
        self.book_id = payload.get("book_id")
        self.error = result.get("error") or job.error
        self.stat = _stat_of(job, result)
        progress = result.get("progress", job.progress)
        if self.stat in _TERMINAL:
            progress = 1
        self.progress = max(0.0, min(1.0, float(progress or 0)))
        started = job.started_at
        self.start_time = datetime.fromtimestamp(started) if started else None
        self.end_time = datetime.fromtimestamp(job.finished_at) if job.finished_at else None

    @property
    def runtime(self):
        return (self.end_time or datetime.now()) - (self.start_time or datetime.now())

    @property
    def dead(self):
        return self.stat in _TERMINAL

    def __str__(self):
        return str(self.name)


def _stat_of(job, result) -> int:
    state = job.state
    if state == "queued":
        return STAT_WAITING
    if state in ("running", "cancel_requested"):
        return STAT_STARTED
    if state == "done":
        stat = result.get("stat")
        return stat if stat in _TERMINAL else STAT_FINISH_SUCCESS
    if state == "cancelled":
        return STAT_CANCELLED
    return STAT_FAIL


_view_classes = {}


def view_of(job) -> JobTaskView:
    """A view whose class is named like the task's, for code that checks
    ``task.__class__.__name__``."""
    name = (job.payload or {}).get("cls") or "JobTask"
    cls = _view_classes.get(name)
    if cls is None:
        cls = _view_classes[name] = type(name, (JobTaskView,), {})
    return cls(job)


def queued_tasks() -> list:
    """Active jobs and the latest finished ones, as WorkerThread.tasks entries."""
    st = store()
    jobs_mod = _jobs_module()
    rows = []
    for kind in KINDS:
        rows += st.list(states=jobs_mod.ACTIVE_STATES, kind=kind, limit=500)
        rows += st.list(states=jobs_mod.FINISHED_STATES, kind=kind, limit=FINISHED_SHOWN)
    out = []
    for job in rows:
        payload = job.payload or {}
        hidden = bool(payload.get("hidden"))
        if hidden and job.state in jobs_mod.FINISHED_STATES:
            continue  # like WorkerThread: hidden tasks leave the list when they end
        view = view_of(job)
        out.append(QueuedTask(num=job.id, user=payload.get("user") or job.created_by or "System",
                              added=datetime.fromtimestamp(job.created_at), task=view, hidden=hidden))
    finished = sorted((q for q in out if q.task.dead), key=lambda q: q.num)[-FINISHED_SHOWN:]
    running = [q for q in out if not q.task.dead]
    return sorted(finished + running, key=lambda q: q.num)


def max_job_id() -> int:
    row = store().con.execute(
        "SELECT MAX(id) FROM cwa_jobs WHERE kind IN (?, ?)", KINDS).fetchone()
    return int(row[0] or 0)


def ended(job_id: int) -> bool:
    """Whether a job has finished, one way or the other. An unreadable table counts as not yet."""
    try:
        job = store().get(job_id)
    except Exception as e:
        log.warning("[tasks] could not read job %s: %s", job_id, e)
        return False
    return job is None or job.state in _jobs_module().FINISHED_STATES


def cancel(task_id: str) -> bool:
    if not str(task_id).startswith("job-"):
        return False
    try:
        job_id = int(str(task_id)[4:])
    except ValueError:
        return False
    job = store().get(job_id)
    if job is None or not (job.payload or {}).get("cancellable"):
        return True
    store().request_cancel(job_id)
    return True


def cancel_for_book(book_id: int) -> int:
    """Cancel waiting jobs of a book that left the library."""
    count = 0
    for queued in queued_tasks():
        view = queued.task
        if view.book_id == book_id and view.stat == STAT_WAITING and view.is_cancellable:
            if store().request_cancel(view.job_id):
                count += 1
    return count


def wait(task, timeout: float):
    """Block until a task queued as a job ends. Returns (finished, stat, error)."""
    job = store().wait(task.job_id, timeout)
    if job is None or job.state not in _jobs_module().FINISHED_STATES:
        return False, STAT_STARTED, None
    view = view_of(job)
    return True, view.stat, view.error
