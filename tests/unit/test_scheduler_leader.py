# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Only one web worker runs the timed jobs (cps/services/scheduler_leader.py); another
takes over when it dies, and one-off jobs of a dead worker still run once."""

import datetime
import multiprocessing
import os
import signal
import time

import pytest

from cps.services import generation as gen
from cps.services import scheduler_leader as leader

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(gen, "_seen", {})
    monkeypatch.setattr(gen, "_cache", {})
    yield tmp_path
    leader.stop()
    leader.release()


def _worker(state, log_path):
    """A stand-in web worker: registers its jobs once it leads, then idles."""
    os.environ["CWA_STATE_DIR"] = state

    def on_elected():
        with open(log_path, "a") as fh:
            fh.write(f"{os.getpid()}\n")

    leader.start(on_elected, poll_seconds=0.1)
    time.sleep(120)


def _elections(log_path):
    try:
        with open(log_path) as fh:
            return [int(line) for line in fh if line.strip()]
    except FileNotFoundError:
        return []


def _wait_for(predicate, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_one_of_three_workers_leads_and_another_takes_over_when_it_is_killed(state_dir):
    log_path = str(state_dir / "elections.log")
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_worker, args=(str(state_dir), log_path)) for _ in range(3)]
    for p in procs:
        p.start()
    try:
        # Each new process imports the app first, which takes a while on a busy CI runner.
        assert _wait_for(lambda: len(_elections(log_path)) >= 1, timeout=90)
        time.sleep(1.0)  # several polls: nobody else may register while the leader lives
        first = _elections(log_path)
        assert len(first) == 1

        os.kill(first[0], signal.SIGKILL)
        assert _wait_for(lambda: len(_elections(log_path)) >= 2, timeout=90)
        time.sleep(1.0)
        after = _elections(log_path)
        assert len(after) == 2
        assert after[1] != first[0]
        assert after[1] in {p.pid for p in procs}
    finally:
        for p in procs:
            if p.is_alive():
                p.kill()
            p.join(10)


def test_a_single_worker_leads_at_once():
    calls = []
    assert leader.start(lambda: calls.append(1), poll_seconds=0.05) is True
    assert calls == [1]
    assert leader.is_leader()
    time.sleep(0.2)
    assert calls == [1]


def test_without_an_election_the_process_registers_itself():
    assert leader.request_reschedule() is True
    assert gen.current(leader.SCHEDULE) == 0


def _bump_reschedule(state):
    os.environ["CWA_STATE_DIR"] = state
    leader._started = True  # an elected-out worker saving the settings
    assert leader.request_reschedule() is False


def test_a_settings_save_in_another_worker_reaches_the_leader_once(state_dir):
    ticks = []
    leader.start(lambda: None, on_tick=lambda: ticks.append(leader.reschedule_requested()),
                 poll_seconds=0.05)
    assert leader.request_reschedule() is True  # the leader's own save: no hand-off

    ctx = multiprocessing.get_context("spawn")
    p = ctx.Process(target=_bump_reschedule, args=(str(state_dir),))
    p.start()
    p.join(30)
    assert p.exitcode == 0

    assert _wait_for(lambda: True in ticks, timeout=5)
    time.sleep(0.3)
    assert ticks.count(True) == 1


def test_the_lock_file_is_released_when_the_leader_lets_go():
    assert leader.try_acquire()
    leader.release()
    assert not leader.is_leader()
    assert leader.try_acquire()


# --- one-off jobs left behind by a dead worker ------------------------------------------

class _FakeDB:
    def __init__(self, rows, dispatched=()):
        self.rows = rows
        self.dispatched = set(dispatched)
        self.cwa_settings = {"auto_send_delay_minutes": 3}

    def scheduled_get_overdue(self):
        return self.rows

    def scheduled_mark_dispatched(self, row_id):
        if row_id in self.dispatched:
            return False
        self.dispatched.add(row_id)
        return True


def test_orphaned_one_off_jobs_run_once(monkeypatch):
    from cps import schedule

    queued = []
    monkeypatch.setattr(schedule.WorkerThread, "add",
                        staticmethod(lambda user, task, hidden=False: queued.append((user, type(task).__name__))))
    rows = [
        {"id": 1, "job_type": "auto_send", "book_id": 5, "user_id": 2, "username": "ann", "title": "Dune"},
        {"id": 2, "job_type": "convert_library", "username": "admin"},
        {"id": 3, "job_type": "epub_fixer", "username": None},
        {"id": 4, "job_type": "auto_send", "book_id": 6, "user_id": 2, "username": "ann"},  # ran elsewhere
        {"id": 5, "job_type": "something_new"},
    ]
    db = _FakeDB(rows, dispatched={4})

    assert schedule.adopt_orphaned_jobs(db) == 3
    assert queued == [("ann", "TaskAutoSend"), ("admin", "TaskConvertLibraryRun"),
                      ("System", "TaskEpubFixerRun")]
    # A second sweep finds them dispatched and queues nothing.
    assert schedule.adopt_orphaned_jobs(db) == 0


def test_rehydrated_jobs_in_the_past_are_moved_to_now():
    from cps import schedule

    past = datetime.datetime.now() - datetime.timedelta(minutes=5)
    future = datetime.datetime.now() + datetime.timedelta(minutes=5)
    assert schedule._not_in_past(past) > datetime.datetime.now()
    assert schedule._not_in_past(future) == future


def test_overdue_query_window(tmp_path, monkeypatch):
    import sqlite3
    import sys

    from cps import paths as cwa_paths
    sys.path.insert(1, cwa_paths.scripts_dir())
    from cwa_db import CWA_DB

    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE cwa_scheduled_jobs (id INTEGER PRIMARY KEY, job_type TEXT, book_id INTEGER,"
                " user_id INTEGER, username TEXT, title TEXT, run_at_utc TEXT, created_at_utc TEXT,"
                " state TEXT, scheduler_job_id TEXT)")
    now = datetime.datetime.utcnow()

    def at(seconds_ago, state="scheduled"):
        stamp = (now - datetime.timedelta(seconds=seconds_ago)).strftime('%Y-%m-%dT%H:%M:%SZ')
        con.execute("INSERT INTO cwa_scheduled_jobs(job_type, run_at_utc, state) VALUES ('epub_fixer', ?, ?)",
                    (stamp, state))

    at(30)                 # not overdue long enough: its own worker may still run it
    at(600)                # orphaned
    at(600, "dispatched")  # already ran
    at(7200)               # missed during downtime: left alone, as before
    at(-600)               # in the future

    db = CWA_DB.__new__(CWA_DB)
    db.con, db.cur = con, con.cursor()
    rows = db.scheduled_get_overdue()
    assert [r["id"] for r in rows] == [2]
