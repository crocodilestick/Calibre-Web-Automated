# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The cwa worker process: lanes, leases, cancel, timeouts, crash recovery."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "scripts", ROOT / "tests" / "fixtures"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import cwa_worker  # noqa: E402
import worker_test_handlers  # noqa: E402,F401  (registers test_* handlers)
from cwa_jobs import JobStore  # noqa: E402

pytestmark = pytest.mark.unit

WORKER = ROOT / "scripts" / "cwa_worker.py"


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "cwa.db")


def _store(db):
    return JobStore(db)


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # A zombie still answers kill(0); check its state
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split()[2] != "Z"
    except OSError:
        return True


def _spawn_worker(db, *extra):
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "scripts"), str(ROOT / "tests" / "fixtures")])
    return subprocess.Popen(
        [sys.executable, str(WORKER), "--db", db, "--handlers", "worker_test_handlers", "--allow-root", *extra],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _wait_for(pred, timeout=20.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return False


def test_run_once_runs_every_due_job(db, tmp_path):
    out = tmp_path / "touched"
    s = _store(db)
    ids = [s.enqueue("test_touch", {"path": str(out)}, lane="writer") for _ in range(3)]
    noop = s.enqueue("noop", {"echo": "hi"}, lane="light")
    s.close()
    assert cwa_worker.Worker(db_path=db).run(once=True) == 0
    s = _store(db)
    assert [s.get(i).state for i in ids] == ["done"] * 3
    assert s.get(noop).result == {"ok": True, "echo": "hi"}
    assert out.read_text().split() == [str(i) for i in ids]  # writer lane is serial and in order
    assert s.workers() == []  # unregistered on exit
    s.close()


def test_unknown_kind_fails_without_retry(db):
    s = _store(db)
    # Only kinds with a handler are claimed, so an unknown kind stays queued
    job = s.enqueue("does_not_exist", lane="light")
    s.close()
    cwa_worker.Worker(db_path=db).run(once=True)
    s = _store(db)
    assert s.get(job).state == "queued"
    w = cwa_worker.Worker(db_path=db)
    claimed = s.claim(w.worker_id, ["light"])
    assert w.run_job(s, claimed) == "failed"
    assert "no handler" in s.get(job).error
    s.close()


def test_handler_errors(db):
    s = _store(db)
    flaky = s.enqueue("test_flaky", lane="writer", max_attempts=2)
    boom = s.enqueue("test_boom", lane="writer")
    s.close()
    cwa_worker.Worker(db_path=db).run(once=True)
    s = _store(db)
    assert s.get(flaky).state == "dead" and s.get(flaky).attempts == 2
    assert s.get(boom).state == "failed" and "ValueError: handler bug" in s.get(boom).error
    s.close()


def test_progress_is_written_while_running(db):
    s = _store(db)
    job = s.enqueue("test_sleep", {"seconds": 1.5}, lane="writer")
    s.close()
    cwa_worker.Worker(db_path=db).run(once=True)
    s = _store(db)
    done = s.get(job)
    assert done.state == "done" and done.message == "sleeping" and done.progress == 1.0
    s.close()


def test_timeout_kills_the_whole_process_group(db, tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    s = _store(db)
    job = s.enqueue("test_spawn", {"pidfile": str(pidfile), "timeout": 1}, lane="writer", max_attempts=1)
    s.close()
    started = time.monotonic()
    cwa_worker.Worker(db_path=db).run(once=True)
    assert time.monotonic() - started < 20
    s = _store(db)
    assert s.get(job).state == "dead" and "timed out" in s.get(job).error
    s.close()
    grandchild = int(pidfile.read_text())
    assert _wait_for(lambda: not _pid_alive(grandchild), 10), "sleep 60 survived the timeout"


def test_cancel_running_job_kills_its_tools(db, tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    s = _store(db)
    job = s.enqueue("test_spawn", {"pidfile": str(pidfile)}, lane="writer")
    s.close()
    proc = _spawn_worker(db)
    try:
        assert _wait_for(lambda: pidfile.exists() and pidfile.read_text().strip())
        s = _store(db)
        assert s.request_cancel(job) == "cancel_requested"
        assert _wait_for(lambda: s.get(job).state == "cancelled", 15)
        s.close()
        grandchild = int(pidfile.read_text())
        assert _wait_for(lambda: not _pid_alive(grandchild), 10)
    finally:
        proc.terminate()
        proc.wait(timeout=30)


def test_cancel_reaches_a_long_lease_job_within_seconds(db, tmp_path):
    started = tmp_path / "started"
    s = _store(db)
    job = s.enqueue("test_sleep_long_lease", {"seconds": 30, "started": str(started)}, lane="writer")
    s.close()
    proc = _spawn_worker(db)
    try:
        assert _wait_for(started.exists)
        s = _store(db)
        assert s.request_cancel(job) == "cancel_requested"
        t0 = time.monotonic()
        assert _wait_for(lambda: s.get(job).state == "cancelled", 10)
        assert time.monotonic() - t0 < 4, "cancel waited for the lease renewal"
        s.close()
    finally:
        proc.terminate()
        proc.wait(timeout=30)


def test_sigkill_mid_job_is_recovered_by_next_worker(db, tmp_path):
    started, done = tmp_path / "started", tmp_path / "done"
    s = _store(db)
    job = s.enqueue("test_sleep", {"seconds": 30, "started": str(started), "done": str(done)}, lane="writer")
    s.close()
    first = _spawn_worker(db)
    assert _wait_for(started.exists)
    first.kill()  # SIGKILL: no clean-up, lease left behind
    first.wait(timeout=10)
    s = _store(db)
    assert s.get(job).state == "running" and s.get(job).attempts == 1
    # Make the retry quick, then let a fresh worker pick it up after the lease expires
    s.con.execute("UPDATE cwa_jobs SET payload = ? WHERE id = ?",
                  ('{"seconds": 0.2, "done": "%s"}' % done, job))
    s.close()
    second = _spawn_worker(db, "--sweep-seconds", "1")
    try:
        s = _store(db)
        assert _wait_for(lambda: s.get(job).state == "done", 45), s.get(job)
        assert s.get(job).attempts == 2
        assert done.read_text() == "done\n"  # ran to the end exactly once
        s.close()
    finally:
        second.terminate()
        out, _ = second.communicate(timeout=30)
    # released at start, without waiting for the lease to run out
    assert "held by a worker that is gone; now queued" in out


def test_sigterm_finishes_current_job_then_exits(db, tmp_path):
    started, done = tmp_path / "started", tmp_path / "done"
    s = _store(db)
    job = s.enqueue("test_sleep", {"seconds": 1, "started": str(started), "done": str(done)}, lane="writer")
    s.close()
    proc = _spawn_worker(db)
    assert _wait_for(started.exists)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=30) == 0
    s = _store(db)
    assert s.get(job).state == "done" and s.workers() == []
    s.close()


def test_recycles_after_max_jobs(db, tmp_path):
    out = tmp_path / "touched"
    s = _store(db)
    for _ in range(5):
        s.enqueue("test_touch", {"path": str(out)}, lane="writer")
    s.close()
    w = cwa_worker.Worker(db_path=db, max_jobs=2)
    w.run(once=False)  # returns once it decides to recycle
    assert w.recycle_reason == "ran 2 jobs"
    s = _store(db)
    assert s.counts() == {"done": 2, "queued": 3}
    s.close()


def test_paused_worker_leaves_writer_jobs(db, tmp_path):
    s = _store(db)
    writer = s.enqueue("test_touch", {"path": str(tmp_path / "x")}, lane="writer")
    light = s.enqueue("noop", lane="light")
    s.set_paused(True, "restore")
    s.close()
    w = cwa_worker.Worker(db_path=db)
    w.run(once=True)
    s = _store(db)
    assert s.get(writer).state == "queued" and s.get(light).state == "done"
    s.set_paused(False)
    s.close()
    cwa_worker.Worker(db_path=db).run(once=True)
    s = _store(db)
    assert s.get(writer).state == "done"
    s.close()


def test_refuses_root_without_flag(db):
    if os.geteuid() != 0:
        pytest.skip("only meaningful as root")
    assert cwa_worker.main(["--db", db, "--once"]) == 2


def test_batch_handler_finishes_each_job_on_its_own(db):
    s = _store(db)
    lead = s.enqueue("test_batch", {}, lane="writer")
    ok1 = s.enqueue("test_batch", {}, lane="writer")
    bad = s.enqueue("test_batch", {"fail": True}, lane="writer")
    ok2 = s.enqueue("test_batch", {}, lane="writer")
    other = s.enqueue("test_touch", {"path": os.devnull}, lane="writer")
    s.close()
    w = cwa_worker.Worker(db_path=db, lanes=["writer"])
    store = _store(db)
    job = store.claim(w.worker_id, ["writer"], kinds=["test_batch"])
    assert job.id == lead
    assert w.run_job(store, job) == "done"
    assert store.get(lead).result == {"lead": True, "handled": [ok1, bad, ok2]}
    assert store.get(ok1).result == {"batched_with": lead}
    assert store.get(bad).state == "failed" and store.get(bad).error == "bad item"
    assert store.get(ok2).state == "done"
    assert store.get(other).state == "queued"          # other kinds are not swept in
    store.close()


def test_unfinished_batch_jobs_go_back_without_using_an_attempt(db):
    s = _store(db)
    lead = s.enqueue("test_batch", {"boom": True}, lane="writer")
    rest = [s.enqueue("test_batch", {}, lane="writer", max_attempts=1) for _ in range(3)]
    s.close()
    w = cwa_worker.Worker(db_path=db, lanes=["writer"])
    store = _store(db)
    job = store.claim(w.worker_id, ["writer"], kinds=["test_batch"])
    assert w.run_job(store, job) == "failed"
    for jid in rest:
        j = store.get(jid)
        assert (j.state, j.attempts, j.worker_id) == ("queued", 0, None)
    # max_attempts=1 jobs can still run: the release refunded the claim
    store.con.execute("UPDATE cwa_jobs SET payload = '{}' WHERE id = ?", (rest[0],))
    job = store.claim(w.worker_id, ["writer"], kinds=["test_batch"])
    assert job.id == rest[0]
    assert w.run_job(store, job) == "done"
    assert all(store.get(j).state == "done" for j in rest)
    store.close()


def test_stopped_batch_releases_the_rest(db):
    s = _store(db)
    lead = s.enqueue("test_batch", {}, lane="writer")
    a = s.enqueue("test_batch", {}, lane="writer")
    stop = s.enqueue("test_batch", {"stop": True}, lane="writer")
    b = s.enqueue("test_batch", {}, lane="writer")
    s.close()
    w = cwa_worker.Worker(db_path=db, lanes=["writer"])
    store = _store(db)
    assert w.run_job(store, store.claim(w.worker_id, ["writer"], kinds=["test_batch"])) == "done"
    assert store.get(lead).state == "done" and store.get(a).state == "done"
    assert store.get(stop).state == "queued" and store.get(b).state == "queued"
    store.close()


def test_batch_leases_are_renewed_and_crash_requeues_each(db):
    s = _store(db)
    lead = s.enqueue("test_batch", {"sleep": 60}, lane="writer")
    rest = [s.enqueue("test_batch", {}, lane="writer") for _ in range(3)]
    s.close()
    proc = _spawn_worker(db, "--lanes", "writer")
    try:
        s = _store(db)
        assert _wait_for(lambda: all(s.get(j).state == "running" for j in [lead, *rest]), 20)
        first = {j: s.get(j).lease_expires_at for j in rest}
        time.sleep(2.5)                                # past the 1.5 s lease
        assert all(s.get(j).state == "running" for j in rest)
        assert all(s.get(j).lease_expires_at > first[j] for j in rest)
        proc.kill()
        proc.wait(timeout=10)
        # leases run out a little apart, so keep sweeping until every job is back
        assert _wait_for(lambda: (s.recover_expired(), all(s.get(j).state == "queued" for j in [lead, *rest]))[1],
                         10)
        assert all(s.get(j).state == "queued" for j in [lead, *rest])
        s.close()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate()


def test_running_services_are_tracked_for_the_heartbeat(db):
    import threading
    w = cwa_worker.Worker(db_path=db, lanes=["light"])
    started, release = threading.Event(), threading.Event()
    crashes = []

    def steady(worker):
        started.set()
        release.wait(5)

    def flaky(worker):
        crashes.append(1)
        raise RuntimeError("boom")
    t1 = threading.Thread(target=w._run_service, args=("steady", steady), daemon=True)
    t2 = threading.Thread(target=w._run_service, args=("flaky", flaky), daemon=True)
    t1.start()
    t2.start()
    assert started.wait(5)
    _wait_for(lambda: crashes)
    assert "steady" in w._services_up and "flaky" not in w._services_up
    release.set()
    t1.join(5)
    assert "steady" not in w._services_up
    w.stop_event.set()
    t2.join(10)


def test_lane_survives_a_locked_database(db, tmp_path, monkeypatch):
    import sqlite3
    import threading
    monkeypatch.setattr(cwa_worker, "RESTART_SECONDS", 0.01)
    claim, failures = JobStore.claim, []

    def locked_twice(self, *args, **kwargs):
        if len(failures) < 2:
            failures.append(1)
            raise sqlite3.OperationalError("database is locked")
        return claim(self, *args, **kwargs)

    monkeypatch.setattr(JobStore, "claim", locked_twice)
    with _store(db) as store:
        job_id = store.enqueue("test_touch", {"path": str(tmp_path / "ran")}, lane="writer")
    w = cwa_worker.Worker(db_path=db, lanes=["writer"])
    lane = threading.Thread(target=w._lane_loop, args=("writer", False), daemon=True)
    lane.start()
    try:
        with _store(db) as store:
            assert _wait_for(lambda: store.get(job_id).state == "done")
        assert len(failures) == 2 and lane.is_alive()
    finally:
        w.stop_event.set()
        lane.join(5)


def test_lease_renewal_survives_a_locked_database(db, monkeypatch):
    import sqlite3
    import threading
    heartbeat, calls = JobStore.heartbeat, []

    def locked_once(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return heartbeat(self, *args, **kwargs)

    w = cwa_worker.Worker(db_path=db, lanes=["writer"])
    with _store(db) as store:
        store.enqueue("test_touch", {}, lane="writer")
        job = store.claim(w.worker_id, ["writer"], lease_seconds=1.5)
        monkeypatch.setattr(JobStore, "heartbeat", locked_once)
        ctx = cwa_worker.JobContext(store, job, w.worker_id, 1.5)
        stop = threading.Event()
        ticker = threading.Thread(target=w._tick, args=(ctx, 1.5, stop), daemon=True)
        ticker.start()
        try:
            _wait_for(lambda: len(calls) >= 3)
            assert len(calls) >= 3 and ticker.is_alive() and not ctx.lost_event.is_set()
        finally:
            stop.set()
            ticker.join(5)
