# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""One web worker runs the timed jobs.

Every web worker process has its own APScheduler. With several gunicorn workers each
would run the nightly tasks, the duplicate scan and the Hardcover fetch once, so the
first worker to take an flock on a file in the state dir becomes the leader and only it
registers those jobs. The kernel drops the lock when the leader exits, however it dies;
the other workers try again every POLL_SECONDS and one of them takes over.

The leader also watches for work the others hand it:
  * a scheduled-tasks settings save in another worker bumps the "schedule" counter; the
    leader reloads the settings and registers the jobs again;
  * a one-off job (auto-send, Convert Library, EPUB Fixer) lives in the APScheduler of
    the worker that served the request. If that worker died before the run time, the
    row in cwa.db stays "scheduled"; the leader runs it. cwa.db moves a row to
    "dispatched" only once, so a job can never run twice.

With one worker that process is always the leader and nothing changes. Standard library
only, apart from what on_elected and the hooks do.
"""

import fcntl
import os
import threading

from . import generation

SCHEDULE = "schedule"     # generation counter bumped by a scheduled-tasks settings save
CWA_SCHEDULE = "cwa-schedule"     # the same for the schedules on the CWA settings pages
POLL_SECONDS = 15

_state = threading.Lock()
_fd = None                # held for the life of the process once we lead
_thread = None
_stop = threading.Event()
_started = False          # start() ran in this process


def lock_path():
    return os.path.join(generation.shared_dir(), ".cwa-scheduler-leader.lock")


def is_leader():
    return _fd is not None


def try_acquire():
    """Take the leader lock if nobody holds it. True when this process leads."""
    global _fd
    with _state:
        if _fd is not None:
            return True
        fd = os.open(lock_path(), os.O_RDWR | os.O_CREAT, 0o666)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        try:
            os.ftruncate(fd, 0)
            os.write(fd, str(os.getpid()).encode("ascii"))
        except OSError:
            pass
        _fd = fd
        return True


def release():
    """Give up the lead (tests, shutdown). Jobs already registered stay registered."""
    global _fd
    with _state:
        if _fd is not None:
            os.close(_fd)
            _fd = None


def start(on_elected, on_tick=None, log=None, poll_seconds=None):
    """Run on_elected() once this process leads: now if the lock is free, else from a
    daemon thread as soon as the leader is gone. While leading, on_tick() runs every
    poll_seconds from the same thread. Returns True when this process leads already."""
    global _thread, _started
    _started = True
    interval = POLL_SECONDS if poll_seconds is None else poll_seconds
    generation.mark_seen(SCHEDULE)
    generation.mark_seen(CWA_SCHEDULE)

    def _run(fn, what):
        try:
            fn()
        except Exception as exc:  # never let a job kill the election thread
            if log:
                log.error("Scheduler leader: %s failed: %s", what, exc)

    leading = try_acquire()
    if leading:
        if log:
            log.info("This web worker (pid %s) runs the scheduled tasks", os.getpid())
        _run(on_elected, "registering scheduled tasks")

    def _loop():
        elected = leading
        while not _stop.wait(interval):
            if not elected:
                if not try_acquire():
                    continue
                elected = True
                if log:
                    log.info("Web worker %s took over the scheduled tasks", os.getpid())
                _run(on_elected, "registering scheduled tasks")
                continue
            if on_tick:
                _run(on_tick, "leader check")

    _stop.clear()
    _thread = threading.Thread(target=_loop, name="cwa-scheduler-leader", daemon=True)
    _thread.start()
    return leading


def stop():
    """Stop the election thread (tests)."""
    global _thread, _started
    _started = False
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=5)
        _thread = None


def request_reschedule(counter=SCHEDULE):
    """Tell the leader the scheduled-tasks settings changed. Returns True when this
    process is the leader (or no election runs here) and should re-register itself."""
    if is_leader() or not _started:
        generation.mark_seen(counter)
        return True
    generation.bump(counter)
    return False


def reschedule_requested(counter=SCHEDULE):
    """True once, when another worker asked the leader to re-register."""
    value = generation.behind(counter)
    if value is None:
        return False
    generation.mark_seen(counter, value)
    return True
