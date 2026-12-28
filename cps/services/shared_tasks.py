# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""One task list across several web workers.

Background tasks run in the web worker that queued them (see worker.WorkerThread), so
with several workers the Tasks page showed only those of whichever worker answered.
Each worker therefore writes its own list to a small file under the shared state dir,
and WorkerThread.tasks adds the other workers' lists to its own. A cancel for a task
that lives elsewhere is left in a file its worker reads within a second.

A worker holds a lock on its ``<pid>.lock`` for as long as it lives. Files whose lock is
free belong to a worker that is gone, and the next reader removes them.

With a single web worker nothing here runs.
"""

import fcntl
import json
import os
import threading
from collections import namedtuple
from datetime import datetime

from cps import logger

from . import generation, web_workers

log = logger.create()

POLL_SECONDS = 1.0        # progress and cancels, while this worker has unfinished tasks
MIN_INTERVAL = 0.2        # between two writes, however many tasks are queued at once
FINISHED_SHOWN = 20       # finished tasks on the merged list, like one WorkerThread keeps

# the status constants of cps.services.worker, repeated to avoid an import cycle
STAT_WAITING, STAT_FAIL, STAT_STARTED, STAT_FINISH_SUCCESS, STAT_ENDED, STAT_CANCELLED = range(6)
_TERMINAL = (STAT_FAIL, STAT_FINISH_SUCCESS, STAT_ENDED, STAT_CANCELLED)

QueuedTask = namedtuple('QueuedTask', 'num, user, added, task, hidden')

_lock = threading.Lock()
_publisher = None


def enabled():
    return web_workers.several()


def _dir():
    path = os.path.join(generation.shared_dir(), ".cwa-web-tasks")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


# ── a task as JSON ────────────────────────────────────────────────────────
def _encode_text(value):
    """Lazy translations stay translatable: each viewer reads them in their own language."""
    if value is None or type(value) is str:
        return value
    if type(value).__name__ == "LazyString":
        args, kwargs = getattr(value, "_args", ()), getattr(value, "_kwargs", {})
        if len(args) == 1 and type(args[0]) is str:
            return {"msgid": args[0], "vars": {k: v if isinstance(v, (int, float)) else str(v)
                                                for k, v in kwargs.items()}}
    return str(value)


def _decode_text(value):
    if isinstance(value, dict):
        from flask_babel import lazy_gettext
        return lazy_gettext(value["msgid"], **value["vars"])
    return value


def _encode_time(value):
    return value.isoformat() if value else None


def _decode_time(value):
    return datetime.fromisoformat(value) if value else None


def _encode(queued):
    task = queued.task
    book_id = getattr(task, "book_id", None)
    if book_id is None:
        book_id = getattr(task, "bookId", None)
    recipient = getattr(task, "recipient", None)
    return {
        "num": queued.num,
        "user": str(queued.user),
        "added": _encode_time(queued.added),
        "hidden": bool(queued.hidden),
        "cls": type(task).__name__,
        "id": str(task.id),
        "name": _encode_text(task.name),
        "message": _encode_text(task.message),
        "error": _encode_text(task.error),
        "stat": task.stat,
        "progress": float(task.progress or 0),
        "start_time": _encode_time(task.start_time),
        "end_time": _encode_time(task.end_time),
        "cancellable": bool(task.is_cancellable),
        "scheduled": bool(task.scheduled),
        "full_scan": bool(getattr(task, "full_scan", False)),
        "book_id": book_id if isinstance(book_id, int) else None,
        "recipient": recipient if isinstance(recipient, str) else None,
    }


class RemoteTask:
    """Another worker's task. Reads like a CalibreTask; changing it changes nothing there."""

    self_cleanup = False

    def __init__(self, row):
        self.id = row["id"]
        self.name = _decode_text(row["name"])
        self.message = _decode_text(row["message"])
        self.error = _decode_text(row["error"])
        self.stat = row["stat"]
        self.progress = row["progress"]
        self.start_time = _decode_time(row["start_time"])
        self.end_time = _decode_time(row["end_time"])
        self.is_cancellable = row["cancellable"]
        self.scheduled = row["scheduled"]
        self.full_scan = row["full_scan"]
        self.book_id = row["book_id"]
        self.recipient = row["recipient"]

    @property
    def runtime(self):
        return (self.end_time or datetime.now()) - (self.start_time or datetime.now())

    @property
    def dead(self):
        return self.stat in _TERMINAL

    def __str__(self):
        return str(self.name)


_view_classes = {}


def _view(row):
    """The view's class is named like the task's, for code that checks
    ``task.__class__.__name__``."""
    name = row["cls"]
    cls = _view_classes.get(name)
    if cls is None:
        cls = _view_classes[name] = type(name, (RemoteTask,), {})
    return cls(row)


# ── this worker's list ────────────────────────────────────────────────────
class Publisher:
    def __init__(self, worker):
        self.worker = worker
        self.pid = os.getpid()
        self.base = os.path.join(_dir(), str(self.pid))
        self._written = None
        self._wake = threading.Event()
        self._fd = self._claim()
        for leftover in (".json", ".cancel"):   # an earlier process had our pid
            _remove(self.base + leftover)
        threading.Thread(target=self._loop, name="cwa-shared-tasks", daemon=True).start()

    def _claim(self):
        """Lock our file. A reader clearing up after an earlier process with this pid may
        delete it between open and lock, hence the check that the name still leads to it."""
        path = self.base + ".lock"
        while True:
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                try:
                    if os.stat(path).st_ino == os.fstat(fd).st_ino:
                        return fd
                except FileNotFoundError:
                    pass
            except BaseException:
                os.close(fd)
                raise
            os.close(fd)

    def notify(self):
        self._wake.set()

    def publish(self):
        """Write the list if it changed. True while any task is unfinished."""
        rows = [_encode(q) for q in self.worker.own_tasks]
        text = json.dumps(rows)
        if text != self._written:
            temporary = self.base + ".tmp"
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(temporary, self.base + ".json")
            self._written = text
        return any(row["stat"] not in _TERMINAL for row in rows)

    def take_cancels(self):
        path = self.base + ".cancel"
        if not os.path.exists(path):
            return
        with open(path, "r+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            lines = fh.read().splitlines()
            fh.seek(0)
            fh.truncate()
        for line in lines:
            ask = json.loads(line)
            if "task" in ask:
                self.worker.end_own_task(ask["task"])
            elif "book" in ask:
                self.worker.cancel_own_tasks_for_book(ask["book"])

    def _loop(self):
        busy, pause = True, threading.Event()
        while True:
            self._wake.wait(POLL_SECONDS if busy else None)
            self._wake.clear()
            try:
                self.take_cancels()
                busy = self.publish()
            except Exception as e:      # a full disk must not end the thread
                log.warning("[tasks] Could not share this web worker's task list: %s", e)
                busy = True
            pause.wait(MIN_INTERVAL)


def changed(worker):
    """This worker's list changed: let the others see it."""
    global _publisher
    if not enabled():
        return
    try:
        with _lock:
            if _publisher is None or _publisher.pid != os.getpid():
                _publisher = Publisher(worker)
            # Never a second Publisher in this process: it would wait for the lock of the first.
            _publisher.worker = worker
        _publisher.notify()
    except Exception as e:              # the task itself must run regardless
        log.warning("[tasks] Could not share this web worker's task list: %s", e)


# ── the other workers' lists ──────────────────────────────────────────────
def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _alive(base):
    """Whether the worker that wrote these files still runs; clears up if not."""
    try:
        fd = os.open(base + ".lock", os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        for suffix in (".json", ".cancel", ".tmp", ".lock"):    # .lock last: it guards the rest
            _remove(base + suffix)
        return False
    finally:
        os.close(fd)


def _others():
    """(base path, rows) of every other live worker."""
    folder, me = _dir(), str(os.getpid())
    for name in sorted(os.listdir(folder)):
        pid, suffix = os.path.splitext(name)
        if suffix != ".lock" or pid == me:
            continue
        base = os.path.join(folder, pid)
        if not _alive(base):
            continue
        try:
            with open(base + ".json", encoding="utf-8") as fh:
                yield base, json.load(fh)
        except (OSError, ValueError):
            continue                    # nothing published yet


def with_others(own):
    """``own`` plus the other workers' tasks, oldest first."""
    if not enabled():
        return own
    try:
        remote = [QueuedTask(num=row["num"], user=row["user"], added=_decode_time(row["added"]),
                             task=_view(row), hidden=row["hidden"])
                  for __, rows in _others() for row in rows]
    except Exception as e:
        log.warning("[tasks] Could not read the other web workers' tasks: %s", e)
        return own
    if not remote:
        return own
    everything = own + remote
    finished = sorted((q for q in everything if q.task.dead), key=lambda q: q.task.end_time or q.added)
    dropped = {id(q) for q in finished[:-FINISHED_SHOWN]}
    return sorted((q for q in everything if id(q) not in dropped), key=lambda q: q.added)


def _ask(base, message):
    fd = os.open(base + ".cancel", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.write(json.dumps(message) + "\n")


def cancel(task_id):
    """Ask the worker that has this task to cancel it. True if one has it."""
    if not enabled():
        return False
    for base, rows in _others():
        if any(row["id"] == str(task_id) and row["cancellable"] for row in rows):
            _ask(base, {"task": str(task_id)})
            return True
    return False


def cancel_for_book(book_id):
    """Ask the other workers to cancel a book's waiting tasks. Returns how many they have."""
    count = 0
    if enabled():
        for base, rows in _others():
            waiting = sum(1 for row in rows if row["book_id"] == book_id
                          and row["stat"] == STAT_WAITING and row["cancellable"])
            if waiting:
                _ask(base, {"book": book_id})
                count += waiting
    return count
