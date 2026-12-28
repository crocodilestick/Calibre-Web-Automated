# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import functools
import threading
import abc
import uuid
import time

try:
    import queue
except ImportError:
    import Queue as queue
from datetime import datetime
from collections import namedtuple

from cps import logger

log = logger.create()

# task 'status' consts
STAT_WAITING = 0
STAT_FAIL = 1
STAT_STARTED = 2
STAT_FINISH_SUCCESS = 3
STAT_ENDED = 4
STAT_CANCELLED = 5

# Only retain this many tasks in dequeued list
TASK_CLEANUP_TRIGGER = 20

QueuedTask = namedtuple('QueuedTask', 'num, user, added, task, hidden')


def _get_main_thread():
    for t in threading.enumerate():
        if t.__class__.__name__ == '_MainThread':
            return t
    raise Exception("main thread not found?!")


class ImprovedQueue(queue.Queue):
    def to_list(self):
        """
        Returns a copy of all items in the queue without removing them.
        """

        with self.mutex:
            return list(self.queue)


# Class for all worker tasks in the background
class WorkerThread(threading.Thread):
    _instance = None
    _instance_lock = threading.Lock()

    @classmethod
    def get_instance(cls):
        # Requests run on several threads. Two that both found no instance each started a
        # worker, and the second one's task list then waited for ever for the file lock the
        # first holds (shared_tasks.Publisher), and every request that queued a task with it.
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = WorkerThread()
            return cls._instance

    def __init__(self):
        threading.Thread.__init__(self)

        self.dequeued = list()

        self.doLock = threading.Lock()
        self.queue = ImprovedQueue()
        self.num = 0
        self.start()

    @classmethod
    def add(cls, user, task, hidden=False):
        from . import task_jobs
        if task_jobs.active():
            try:
                if task_jobs.enqueue(user, task, hidden) is not None:
                    return
            except Exception as ex:  # the job table must never lose a task
                log.warning("Could not queue %s on the job worker (%s); running it here", task, ex)
        ins = cls.get_instance()
        username = user if user is not None else 'System'
        log.debug("Add Task for user: {} - {}".format(username, task))
        highest_job = _max_job_id()
        with ins.doLock:        # each task its own number, in the order they are queued
            ins.num = max(ins.num, highest_job) + 1
            ins.queue.put(QueuedTask(
                num=ins.num,
                user=username,
                added=datetime.now(),
                task=task,
                hidden=hidden
            ))
        _changed(ins)

    @property
    def own_tasks(self):
        """The tasks this process runs."""
        with self.doLock:
            tasks = self.queue.to_list() + self.dequeued
        return sorted(tasks, key=lambda x: x.num)

    @property
    def tasks(self):
        """Every task, those of the other web workers and the job worker included."""
        from . import shared_tasks
        return shared_tasks.with_others(self.tasks_added_here)

    @property
    def tasks_added_here(self):
        """This process's tasks and the jobs, whose numbers can be compared with ``marker``."""
        return sorted(self.own_tasks + _job_tasks(), key=lambda x: x.num)

    @property
    def marker(self):
        """The highest task number so far, for "tasks added since" checks."""
        return max(self.num, _max_job_id())

    def cleanup_tasks(self):
        with self.doLock:
            dead = []
            alive = []
            for x in self.dequeued:
                (dead if x.task.dead else alive).append(x)

            # if the ones that we need to keep are within the trigger, do nothing else
            delta = len(self.dequeued) - len(dead)
            if delta > TASK_CLEANUP_TRIGGER:
                ret = alive
            else:
                # otherwise, loop off the oldest dead tasks until we hit the target trigger
                # A cancelled task may lack end_time; discard it as the oldest.
                ret = sorted(
                    dead, key=lambda y: y.task.end_time or datetime.min
                )[-TASK_CLEANUP_TRIGGER:] + alive

            self.dequeued = sorted(ret, key=lambda y: y.num)

    # Main thread loop starting the different tasks
    def run(self):
        main_thread = _get_main_thread()
        while main_thread.is_alive():
            try:
                # this blocks until something is available. This can cause issues when the main thread dies - this
                # thread will remain alive. We implement a timeout to unblock every second which allows us to check if
                # the main thread is still alive.
                # We don't use a daemon here because we don't want the tasks to just be abruptly halted, leading to
                # possible file / database corruption
                item = self.queue.get(timeout=1)
            except queue.Empty:
                time.sleep(1)
                continue

            with self.doLock:
                # add to list so that in-progress tasks show up
                self.dequeued.append(item)
            _changed(self)

            # once we hit our trigger, start cleaning up dead tasks
            if len(self.dequeued) > TASK_CLEANUP_TRIGGER:
                self.cleanup_tasks()

            # sometimes tasks (like Upload) don't actually have work to do and are created as already finished
            if item.task.stat is STAT_WAITING:
                # CalibreTask.start() should wrap all exceptions in its own error handling
                item.task.start(self)

            # remove self_cleanup tasks and hidden "System Tasks" from list
            if item.task.self_cleanup or item.hidden:
                # cleanup_tasks may have dropped it already (a cancelled one goes first)
                with self.doLock:
                    self.dequeued = [x for x in self.dequeued if x is not item]

            _changed(self)
            self.queue.task_done()

    def end_task(self, task_id):
        from . import task_jobs
        if str(task_id).startswith("job-"):
            task_jobs.cancel(task_id)
            return
        ins = self.get_instance()
        if not ins.end_own_task(task_id):
            from . import shared_tasks
            shared_tasks.cancel(task_id)

    def end_own_task(self, task_id):
        """Cancel a task of this process. False if it isn't here."""
        for __, __, __, task, __ in self.own_tasks:
            if str(task.id) == str(task_id):
                if task.is_cancellable:
                    if task.stat == STAT_WAITING:
                        task.stat = STAT_CANCELLED
                        task.done_event.set()       # it never runs: let go of wait_for()
                    else:
                        task.stat = STAT_ENDED
                    _changed(self)
                return True
        return False

    def cancel_tasks_for_book(self, book_id):
        """Cancel all pending tasks associated with a specific book ID
        
        Args:
            book_id: The book ID whose tasks should be cancelled
            
        Returns:
            int: Number of tasks cancelled
        """
        cancelled_count = 0
        try:
            from . import task_jobs
            if task_jobs.mode() == "jobs":
                cancelled_count += task_jobs.cancel_for_book(book_id)
        except Exception as e:
            log.warning("[worker] Could not cancel queued jobs for book %s: %s", book_id, e)
        try:
            from . import shared_tasks
            cancelled_count += shared_tasks.cancel_for_book(book_id)
        except Exception as e:
            log.warning("[worker] Could not cancel other web workers' tasks for book %s: %s", book_id, e)
        return cancelled_count + self.get_instance().cancel_own_tasks_for_book(book_id)

    def cancel_own_tasks_for_book(self, book_id):
        """Cancel this process's waiting tasks of a book. Returns how many."""
        cancelled_count = 0
        try:
            with self.doLock:
                # Access queue and dequeued directly to avoid recursive lock from .tasks property
                tasks_snapshot = list(self.queue.to_list() + self.dequeued)
        except Exception as e:
            log.warning("[worker] Could not get tasks snapshot: %s", str(e))
            return 0
        
        # Process outside the lock to avoid deadlock
        tasks_to_cancel = []
        for queued_task in tasks_snapshot:
            task = queued_task.task
            # Check if task has a book_id attribute and it matches
            if hasattr(task, 'book_id') and task.book_id == book_id:
                # Only cancel if task is waiting or scheduled
                if task.stat in (STAT_WAITING,) and task.is_cancellable:
                    tasks_to_cancel.append((task, 'book_id'))
            # Also check for scheduled tasks with bookId attribute (some tasks use different naming)
            elif hasattr(task, 'bookId') and task.bookId == book_id:
                if task.stat in (STAT_WAITING,) and task.is_cancellable:
                    tasks_to_cancel.append((task, 'bookId'))
        
        # Cancel tasks without holding the main lock
        for task, attr_name in tasks_to_cancel:
            try:
                task.stat = STAT_CANCELLED
                task.error = f"Cancelled: Book {book_id} was removed from library"
                task.done_event.set()
                log.info("[worker] Cancelled task %s for book %s", task.name, book_id)
                cancelled_count += 1
            except Exception as e:
                log.warning("[worker] Failed to cancel task %s: %s", task.name, str(e))

        if cancelled_count:
            _changed(self)
        return cancelled_count

    def has_active_task_of_type(self, task_class_name, extra_check=None):
        """Check if there is an active (non-terminal) task of the given class name.

        Args:
            task_class_name: The __name__ of the task class to match.
            extra_check: Optional callable(task) -> bool for additional filtering.

        Returns:
            bool: True if an active matching task exists.
        """
        terminal_stats = {STAT_FINISH_SUCCESS, STAT_FAIL, STAT_ENDED, STAT_CANCELLED}
        try:
            for __, __, __, task, __ in self.tasks:
                if getattr(task, "stat", None) in terminal_stats:
                    continue
                if task.__class__.__name__ != task_class_name:
                    continue
                if extra_check is None or extra_check(task):
                    return True
        except Exception:
            pass
        return False


def _changed(worker):
    from . import shared_tasks
    shared_tasks.changed(worker)


def _job_tasks():
    """Tasks on the job worker's table (CWA_TASKS=jobs), shown with the local ones."""
    from . import task_jobs
    if task_jobs.mode() != "jobs":
        return []
    try:
        return task_jobs.queued_tasks()
    except Exception as e:
        log.warning("[worker] Could not read background jobs: %s", e)
        return []


def _max_job_id():
    from . import task_jobs
    if task_jobs.mode() != "jobs":
        return 0
    try:
        return task_jobs.max_job_id()
    except Exception:
        return 0


def wait_for(task, timeout):
    """Wait for a task queued with WorkerThread.add. Returns (finished, stat, error)."""
    if getattr(task, "job_id", None) is not None:
        from . import task_jobs
        return task_jobs.wait(task, timeout)
    finished = task.done_event.wait(timeout=timeout)
    return finished, task.stat, task.error


class CalibreTask:
    __metaclass__ = abc.ABCMeta

    def __init_subclass__(cls, **kwargs):
        """Remember the arguments each task was built with, so it can be stored
        as a job and rebuilt in the task runner (see task_jobs)."""
        super().__init_subclass__(**kwargs)
        init = cls.__dict__.get("__init__")
        if init is None:
            return

        @functools.wraps(init)
        def __init__(self, *args, **kw):
            if "_spec" not in self.__dict__:   # the outermost constructor only
                self.__dict__["_spec"] = (args, kw)
            init(self, *args, **kw)
        cls.__init__ = __init__

    def __init__(self, message):
        self._progress = 0
        self.stat = STAT_WAITING
        self.error = None
        self.start_time = None
        self.end_time = None
        self.message = message
        self.id = uuid.uuid4()
        self.self_cleanup = False
        self._scheduled = False
        self.done_event = threading.Event()

    @abc.abstractmethod
    def run(self, worker_thread):
        """The main entry-point for this task"""
        raise NotImplementedError

    @abc.abstractmethod
    def name(self):
        """Provides the caller some human-readable name for this class"""
        raise NotImplementedError

    @abc.abstractmethod
    def is_cancellable(self):
        """Does this task gracefully handle being cancelled (STAT_ENDED, STAT_CANCELLED)?"""
        raise NotImplementedError

    def start(self, *args):
        self.start_time = datetime.now()
        self.stat = STAT_STARTED

        # catch any unhandled exceptions in a task and automatically fail it
        try:
            self.run(*args)
        except Exception as ex:
            self._handleError(str(ex))
            log.error_or_exception(ex)

        self.end_time = datetime.now()
        self.done_event.set()       # also when run() returned early because it was cancelled

    @property
    def stat(self):
        return self._stat

    @stat.setter
    def stat(self, x):
        self._stat = x

    @property
    def progress(self):
        return self._progress

    @progress.setter
    def progress(self, x):
        if not 0 <= x <= 1:
            raise ValueError("Task progress should within [0, 1] range")
        self._progress = x

    @property
    def error(self):
        return self._error

    @error.setter
    def error(self, x):
        self._error = x

    @property
    def runtime(self):
        return (self.end_time or datetime.now()) - self.start_time

    @property
    def dead(self):
        """Determines whether or not this task can be garbage collected

        We have a separate dictating this because there may be certain tasks that want to override this
        """
        # By default, we're good to clean a task if it's "Done"
        return self.stat in (STAT_FINISH_SUCCESS, STAT_FAIL, STAT_ENDED, STAT_CANCELLED)

    @property
    def self_cleanup(self):
        return self._self_cleanup

    @self_cleanup.setter
    def self_cleanup(self, is_self_cleanup):
        self._self_cleanup = is_self_cleanup

    @property
    def scheduled(self):
        return self._scheduled

    @scheduled.setter
    def scheduled(self, is_scheduled):
        self._scheduled = is_scheduled

    def _handleError(self, error_message):
        self.stat = STAT_FAIL
        self.progress = 1
        self.error = error_message
        self.done_event.set()

    def _handleSuccess(self):
        self.stat = STAT_FINISH_SUCCESS
        self.progress = 1
        self.done_event.set()

    def __str__(self):
        # name may be a lazy translation (N_), which __str__ must not return as-is
        return str(self.name)
