# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Conversions and emailed books that a restart must not lose.

They wait in the memory of the web worker that was asked for them. So each one is also kept
as a small file in the config folder, and the web worker that runs the timed jobs queues
those of a worker that is gone again. The file of a conversion goes when it has ended, that
of an email when sending starts: nobody should get a book twice.

A web worker holds a lock on a file of its own for as long as it lives, and each kept task
names that file: when its lock is free, the worker is gone.
"""

import fcntl
import json
import os
import threading
import uuid

from cps import logger
from cps import paths as cwa_paths

from . import generation

log = logger.create()

# A book that takes the whole server down each time must not do so for ever.
MAX_STARTS = 3

_lock = threading.Lock()
_mine = None        # (pid, name of our lock file, its descriptor)


def _dir():
    path = cwa_paths.config_path(".cwa_kept_tasks")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _file(task_id):
    return os.path.join(_dir(), f"{task_id}.json")


def _lock_file(owner):
    return os.path.join(generation.shared_dir(), f".cwa-kept-tasks-{owner}.lock")


def _owner():
    global _mine
    with _lock:
        if _mine is None or _mine[0] != os.getpid():
            name = uuid.uuid4().hex
            path = _lock_file(name)
            fd = os.open(path + ".new", os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            os.rename(path + ".new", path)      # never there without its lock
            _mine = (os.getpid(), name, fd)
        return _mine[1]


def _gone(owner):
    """Whether the web worker that kept a task has ended."""
    if _mine is not None and _mine[:2] == (os.getpid(), owner):
        return False
    try:
        fd = os.open(_lock_file(owner), os.O_RDWR)
    except FileNotFoundError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


def keep(task_id, starts=0, **task):
    """Remember a task until forget(). ``task``: the arguments to queue it again."""
    try:
        path = _file(task_id)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"owner": _owner(), "starts": starts, "task": task}, f)
        os.replace(path + ".tmp", path)
    except (OSError, TypeError) as ex:      # it still runs, it only won't survive a restart
        log.warning("Could not note the task of book %s: %s", task.get("book_id"), ex)


def started(task_id):
    """Count a start, so that a conversion that never gets to its end is given up."""
    try:
        with open(_file(task_id), encoding="utf-8") as f:
            kept = json.load(f)
        keep(task_id, kept["starts"] + 1, **kept["task"])
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError) as ex:
        log.warning("Could not note that a task has started: %s", ex)


def forget(task_id):
    try:
        os.remove(_file(task_id))
    except FileNotFoundError:
        pass
    except OSError as ex:
        log.warning("Could not remove the note of a task: %s", ex)


def _remove_locks_of_the_gone():
    before, after = _lock_file("\n").split("\n")
    for name in os.listdir(os.path.dirname(before)):
        path = os.path.join(os.path.dirname(before), name)
        if path.startswith(before) and path.endswith(after) and _gone(path[len(before):-len(after)]):
            try:
                os.remove(path)
            except OSError:
                pass


def queue_again(add):
    """Queue the tasks of web workers that are gone with add(starts=..., **task),
    which returns an error message or None. Only the leader calls this. Returns how many."""
    queued = 0
    for name in sorted(os.listdir(_dir())):
        path = os.path.join(_dir(), name)
        if not name.endswith(".json"):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                kept = json.load(f)
            owner, starts, task = kept["owner"], kept["starts"], kept["task"]
        except FileNotFoundError:
            continue                        # it has just ended
        except (OSError, ValueError, KeyError, TypeError) as ex:
            log.warning("Could not read the note of a task, removing it: %s", ex)
            forget(name[:-len(".json")])
            continue
        if not _gone(owner):
            continue
        book_id = task.get("book_id")
        if starts >= MAX_STARTS:
            log.error("Gave up converting book %s: the server stopped each of the %s times it was tried",
                      book_id, starts)
        else:
            try:
                error = add(starts=starts, **task)
            except Exception as ex:
                log.error_or_exception(ex)
                error = ex
            if error:
                log.warning("Could not queue the task of book %s again after a restart: %s", book_id, error)
            else:
                queued += 1
        forget(name[:-len(".json")])
    _remove_locks_of_the_gone()
    if queued:
        log.info("Queued %s task(s) again that a restart had stopped", queued)
    return queued
