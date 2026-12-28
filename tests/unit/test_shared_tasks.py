# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Tasks list across several web workers (cps/services/shared_tasks.py).

Tasks run in the process that queued them, so with 4 web workers each refresh of the
Tasks page showed a random quarter of them. The other web workers here are real
processes, each with its own WorkerThread."""

import multiprocessing
import os
import time

import pytest

from cps.services import shared_tasks
from cps.services.worker import (CalibreTask, WorkerThread, STAT_CANCELLED, STAT_ENDED, STAT_FINISH_SUCCESS,
                                 STAT_STARTED, STAT_WAITING)

pytestmark = pytest.mark.unit


class TaskShared(CalibreTask):
    """Runs until cancelled, or not at all when ``instant``."""

    def __init__(self, message, book_id=None, instant=False):
        super().__init__(message)
        self.book_id = book_id
        self.instant = instant

    def run(self, worker_thread):
        self.progress = 0.5
        while not self.instant and self.stat == STAT_STARTED:
            time.sleep(0.02)
        if self.instant:
            self._handleSuccess()

    @property
    def name(self):
        from flask_babel import lazy_gettext
        return lazy_gettext("Upload")

    @property
    def is_cancellable(self):
        return True


def _web_worker(messages, instant):
    for message in messages:
        WorkerThread.add("alice", TaskShared(message, book_id=7, instant=instant))
    time.sleep(120)


@pytest.fixture
def several(monkeypatch, tmp_path):
    monkeypatch.setenv("CWA_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("CWA_SERVER_MANAGED", "gunicorn")
    monkeypatch.setenv("CWA_WEB_WORKERS", "3")
    monkeypatch.setattr(WorkerThread, "_instance", None)
    monkeypatch.setattr(shared_tasks, "_publisher", None)
    return tmp_path


@pytest.fixture
def web_worker(several):
    started = []

    def start(*messages, instant=False):
        process = multiprocessing.get_context("spawn").Process(target=_web_worker, args=(messages, instant))
        process.start()
        started.append(process)
        return process
    yield start
    for process in started:
        process.kill()
        process.join(10)


def _tasks():
    return {str(q.task.message): q.task for q in WorkerThread.get_instance().tasks}


def _wait_for(predicate, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_every_worker_lists_every_task(web_worker):
    web_worker("a", "b")
    web_worker("c")
    WorkerThread.add("alice", TaskShared("mine", instant=True))
    assert _wait_for(lambda: set(_tasks()) == {"a", "b", "c", "mine"}
                     and _tasks()["a"].progress == _tasks()["c"].progress == 0.5
                     and _tasks()["mine"].stat == STAT_FINISH_SUCCESS)
    tasks = _tasks()
    assert (tasks["a"].stat, tasks["b"].stat, tasks["c"].stat) == (STAT_STARTED, STAT_WAITING, STAT_STARTED)
    assert type(tasks["a"]).__name__ == "TaskShared"
    assert type(tasks["a"].name).__name__ == "LazyString"       # each viewer's own language
    assert tasks["a"].runtime.total_seconds() >= 0
    assert WorkerThread.get_instance().has_active_task_of_type("TaskShared")
    # what a request queued itself is told apart by number, which only this process counts
    assert [str(q.task.message) for q in WorkerThread.get_instance().tasks_added_here] == ["mine"]


def test_a_cancel_reaches_the_worker_that_runs_the_task(web_worker):
    web_worker("running", "waiting")
    assert _wait_for(lambda: len(_tasks()) == 2 and _tasks()["running"].stat == STAT_STARTED)
    worker = WorkerThread.get_instance()
    worker.end_task(_tasks()["waiting"].id)
    assert _wait_for(lambda: _tasks()["waiting"].stat == STAT_CANCELLED)
    assert _tasks()["running"].stat == STAT_STARTED
    worker.end_task(_tasks()["running"].id)
    assert _wait_for(lambda: _tasks()["running"].stat == STAT_ENDED)


def test_deleting_a_book_cancels_its_waiting_tasks_everywhere(web_worker):
    web_worker("running", "waiting")
    assert _wait_for(lambda: len(_tasks()) == 2 and _tasks()["running"].stat == STAT_STARTED)
    assert WorkerThread.get_instance().cancel_tasks_for_book(8) == 0
    assert WorkerThread.get_instance().cancel_tasks_for_book(7) == 1
    assert _wait_for(lambda: _tasks()["waiting"].stat == STAT_CANCELLED)
    assert _tasks()["running"].stat == STAT_STARTED


def test_a_killed_workers_tasks_leave_the_list(web_worker, several):
    process = web_worker("lost")
    assert _wait_for(lambda: "lost" in _tasks())
    process.kill()
    process.join(10)
    assert _tasks() == {}
    assert os.listdir(several / ".cwa-web-tasks") == []


def test_finished_tasks_are_capped_over_all_workers(web_worker):
    web_worker(*[f"a{i}" for i in range(15)], instant=True)
    web_worker(*[f"b{i}" for i in range(15)], instant=True)
    web_worker("running")

    def capped():
        tasks = _tasks()  # one look: the workers write in between
        return ("running" in tasks and tasks["running"].stat == STAT_STARTED
                and len(tasks) == shared_tasks.FINISHED_SHOWN + 1
                and sum(t.dead for t in tasks.values()) == shared_tasks.FINISHED_SHOWN)
    assert _wait_for(capped)


def test_an_earlier_process_with_the_same_pid(several):
    folder = several / ".cwa-web-tasks"
    folder.mkdir()
    (folder / f"{os.getpid()}.json").write_text("[]")
    (folder / f"{os.getpid()}.cancel").write_text('{"book": 7}\n')
    WorkerThread.add("alice", TaskShared("mine", book_id=7, instant=True))
    assert _wait_for(lambda: "mine" in (folder / f"{os.getpid()}.json").read_text()
                     if (folder / f"{os.getpid()}.json").exists() else False)
    assert _wait_for(lambda: _tasks()["mine"].stat == STAT_FINISH_SUCCESS)


def test_a_single_web_worker_shares_nothing(several, monkeypatch):
    monkeypatch.setenv("CWA_WEB_WORKERS", "1")
    WorkerThread.add("alice", TaskShared("mine", instant=True))
    assert _wait_for(lambda: _tasks()["mine"].stat == STAT_FINISH_SUCCESS)
    assert not (several / ".cwa-web-tasks").exists()
