# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The cwa_jobs table: enqueue, claim, leases, retries, dead-letter, cancel."""

import multiprocessing
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_jobs  # noqa: E402
from cwa_jobs import JobStore  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "cwa.db")


@pytest.fixture
def store(db):
    s = JobStore(db)
    yield s
    s.close()


def test_enqueue_and_get(store):
    job_id = store.enqueue("ingest", {"path": "/x.epub"}, lane="writer", created_by="test")
    job = store.get(job_id)
    assert job.state == "queued" and job.kind == "ingest" and job.lane == "writer"
    assert job.payload == {"path": "/x.epub"}
    assert job.attempts == 0 and job.max_attempts == 3
    assert store.counts() == {"queued": 1}


def test_dedupe_key_returns_existing_active_job(store):
    a = store.enqueue("ingest", {"p": 1}, dedupe_key="ingest:/x.epub")
    b = store.enqueue("ingest", {"p": 2}, dedupe_key="ingest:/x.epub")
    assert a == b
    job = store.claim("w1", ["light"])
    store.complete(job.id, "w1", {"ok": 1})
    c = store.enqueue("ingest", {"p": 3}, dedupe_key="ingest:/x.epub")
    assert c != a  # finished jobs don't block a new one


def test_claim_order_lanes_delay_priority(store):
    low = store.enqueue("a", lane="light")
    high = store.enqueue("b", lane="light", priority=5)
    later = store.enqueue("c", lane="light", priority=9, delay=60)
    writer = store.enqueue("d", lane="writer")
    assert store.claim("w", ["light"]).id == high
    assert store.claim("w", ["light"]).id == low
    assert store.claim("w", ["light"]) is None  # 'later' isn't due yet
    assert store.claim("w", ["writer"]).id == writer
    assert store.get(later).state == "queued"


def test_claim_respects_kinds(store):
    store.enqueue("unknown_kind", lane="light")
    assert store.claim("w", ["light"], kinds=["noop"]) is None
    assert store.claim("w", ["light"], kinds=[]) is None
    assert store.claim("w", ["light"], kinds=["unknown_kind"]).kind == "unknown_kind"


def test_complete_records_result(store):
    job_id = store.enqueue("noop")
    job = store.claim("w", ["light"])
    assert job.state == "running" and job.attempts == 1 and job.worker_id == "w"
    assert store.complete(job_id, "w", {"answer": 42})
    done = store.get(job_id)
    assert done.state == "done" and done.result == {"answer": 42} and done.progress == 1.0
    assert done.finished_at is not None and done.lease_expires_at is None


def test_other_worker_cannot_finish_or_heartbeat(store):
    job_id = store.enqueue("noop")
    store.claim("w1", ["light"])
    assert store.heartbeat(job_id, "w2") is None
    assert not store.complete(job_id, "w2", {})
    assert store.fail(job_id, "w2", "x") is None
    assert store.get(job_id).state == "running"


def test_retryable_failure_retries_then_dead_letters(store):
    job_id = store.enqueue("flaky", max_attempts=3)
    for attempt in (1, 2):
        job = store.claim("w", ["light"])
        assert job.attempts == attempt
        assert store.fail(job_id, "w", "boom", retryable=True, backoff=0) == "queued"
    store.claim("w", ["light"])
    assert store.fail(job_id, "w", "boom", retryable=True, backoff=0) == "dead"
    dead = store.get(job_id)
    assert dead.state == "dead" and dead.error == "boom" and dead.attempts == 3


def test_retry_waits_for_backoff(store):
    job_id = store.enqueue("flaky")
    store.claim("w", ["light"])
    assert store.fail(job_id, "w", "later", retryable=True, backoff=60) == "queued"
    assert store.claim("w", ["light"]) is None
    assert store.get(job_id).not_before > time.time() + 50


def test_default_backoff_grows_and_caps():
    assert cwa_jobs.default_backoff(1) == 30
    assert cwa_jobs.default_backoff(2) == 120
    assert cwa_jobs.default_backoff(10) == 3600


def test_non_retryable_failure(store):
    job_id = store.enqueue("x")
    store.claim("w", ["light"])
    assert store.fail(job_id, "w", "bad input") == "failed"


def test_expired_lease_requeues_then_dead_letters(store):
    job_id = store.enqueue("x", max_attempts=2)
    store.claim("w", ["light"], lease_seconds=0.01)
    time.sleep(0.05)
    assert store.recover_expired() == [(job_id, "queued")]
    assert "stopped responding" in store.get(job_id).error
    store.claim("w", ["light"], lease_seconds=0.01)
    time.sleep(0.05)
    assert store.recover_expired() == [(job_id, "dead")]


def test_heartbeat_extends_lease_and_records_progress(store):
    job_id = store.enqueue("x")
    store.claim("w", ["light"], lease_seconds=0.05)
    assert store.heartbeat(job_id, "w", lease_seconds=60, progress=0.5, message="half") == "running"
    time.sleep(0.1)
    assert store.recover_expired() == []
    job = store.get(job_id)
    assert job.progress == 0.5 and job.message == "half"


def test_cancel_queued_and_running(store):
    queued = store.enqueue("x")
    assert store.request_cancel(queued) == "cancelled"
    running = store.enqueue("y")
    store.claim("w", ["light"])
    assert store.request_cancel(running) == "cancel_requested"
    assert store.heartbeat(running, "w") == "cancel_requested"
    assert store.mark_cancelled(running, "w")
    assert store.get(running).state == "cancelled"
    assert store.request_cancel(999) is None


def test_failure_after_cancel_request_counts_as_cancelled(store):
    job_id = store.enqueue("y")
    store.claim("w", ["light"])
    store.request_cancel(job_id)
    assert store.fail(job_id, "w", "killed", retryable=True) == "cancelled"


def test_prune_only_old_finished(store):
    old = store.enqueue("x")
    store.claim("w", ["light"])
    store.complete(old, "w")
    store.con.execute("UPDATE cwa_jobs SET finished_at = ? WHERE id = ?", (time.time() - 40 * 86400, old))
    fresh = store.enqueue("y")
    assert store.prune(30) == 1
    assert store.get(old) is None and store.get(fresh) is not None


def test_wait_returns_finished_job(store, db):
    job_id = store.enqueue("x")
    other = JobStore(db)
    other.claim("w", ["light"])
    other.complete(job_id, "w", {"v": 1})
    other.close()
    assert store.wait(job_id, timeout=1).result == {"v": 1}


def test_worker_status_alive_and_paused(store):
    assert not store.worker_alive()
    store.worker_register("w1", version="t", lanes=["writer"])
    assert store.worker_alive()
    store.set_paused(True, "restore")
    assert store.paused()
    assert store.worker_heartbeat("w1", current_jobs=[3], jobs_done=2) is True
    store.set_paused(False)
    assert store.worker_heartbeat("w1", current_jobs=[3], jobs_done=2) is False
    row = store.workers()[0]
    assert row["current_jobs"] == "3" and row["jobs_done"] == 2 and row["pid"] == os.getpid()
    store.con.execute("UPDATE cwa_worker_status SET heartbeat_at = ?", (time.time() - 120,))
    assert not store.worker_alive()
    store.worker_unregister("w1")
    assert store.workers() == []


def test_writer_busy(store):
    store.enqueue("x", lane="writer")
    assert not store.writer_busy()
    store.claim("w", ["writer"])
    assert store.writer_busy()


def test_schema_is_idempotent(db):
    JobStore(db).close()
    s = JobStore(db)
    s.enqueue("x")
    s.close()
    assert JobStore(db).counts() == {"queued": 1}


def _claimer(db, worker_id, out_queue):
    s = JobStore(db)
    got = []
    while True:
        job = s.claim(worker_id, ["light"])
        if job is None:
            break
        got.append(job.id)
        s.complete(job.id, worker_id)
    s.close()
    out_queue.put(got)


def test_concurrent_claims_never_double_claim(db):
    s = JobStore(db)
    ids = {s.enqueue("x") for _ in range(300)}
    s.close()
    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_claimer, args=(db, f"w{i}", q)) for i in range(4)]
    for p in procs:
        p.start()
    results = [q.get(timeout=120) for _ in procs]
    for p in procs:
        p.join(timeout=30)
    claimed = [i for r in results for i in r]
    assert len(claimed) == len(set(claimed)) == 300
    assert set(claimed) == ids


def test_release_orphans_only_touches_dead_workers_on_this_host(tmp_path):
    import socket
    import subprocess as sp
    import sys as _sys
    s = JobStore(str(tmp_path / "cwa.db"))
    host = socket.gethostname()
    me = f"{host}:{os.getpid()}:aaaaaa"
    dead = sp.Popen([_sys.executable, "-c", "pass"])
    dead.wait()
    alive = sp.Popen([_sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    child = sp.Popen([_sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    try:
        ids = {}
        for name, wid in (("dead", f"{host}:{dead.pid}:bbbbbb"),
                          ("alive", f"{host}:{alive.pid}:cccccc"),
                          ("other_host", f"elsewhere:{dead.pid}:dddddd"),
                          ("same_pid", f"{host}:{os.getpid()}:eeeeee")):
            jid = s.enqueue("noop", {}, lane="light")
            assert s.claim(wid, ["light"], lease_seconds=600).id == jid
            ids[name] = jid
        s.set_child(ids["dead"], f"{host}:{dead.pid}:bbbbbb",
                    f"{child.pid}:{cwa_jobs.process_start_time(child.pid)}")
        changed = dict(s.release_orphans(me))
        assert changed == {ids["dead"]: "queued", ids["same_pid"]: "queued"}
        assert s.get(ids["alive"]).state == "running"
        assert s.get(ids["other_host"]).state == "running"
        assert child.wait(timeout=10) == -9          # the dead worker's tool was killed
    finally:
        for p in (alive, child):
            if p.poll() is None:
                p.kill()
                p.wait()
        s.close()


def test_kill_recorded_group_refuses_a_reused_pid(tmp_path):
    import subprocess as sp
    import sys as _sys
    p = sp.Popen([_sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    try:
        assert not cwa_jobs.kill_recorded_group(f"{p.pid}:1")   # wrong start time
        assert p.poll() is None
        assert not cwa_jobs.kill_recorded_group(None)
        assert not cwa_jobs.kill_recorded_group("1:whatever")
        assert cwa_jobs.kill_recorded_group(f"{p.pid}:{cwa_jobs.process_start_time(p.pid)}")
        assert p.wait(timeout=10) == -9
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def test_complete_many_in_one_transaction(store):
    ids = [store.enqueue("noop") for _ in range(3)]
    for _ in ids:
        store.claim("w", ["light"])
    other = store.enqueue("noop")
    store.claim("w2", ["light"])
    done = store.complete_many([(ids[0], {"n": 0}), (ids[1], None), (other, {}), (ids[2], {"n": 2})], "w")
    assert done == [ids[0], ids[1], ids[2]]          # another worker's job is left alone
    assert [store.get(i).state for i in ids] == ["done"] * 3
    assert store.get(ids[0]).result == {"n": 0} and store.get(ids[0]).progress == 1.0
    assert store.get(other).state == "running"


def test_enqueue_many_chunks_and_dedupes(store):
    first = store.enqueue("ingest", {"path": "/a"}, dedupe_key="ingest:/a")
    ids = store.enqueue_many("ingest", [({"path": "/a"}, "ingest:/a"), ({"path": "/b"}, "ingest:/b"),
                                        ({"path": "/c"}, "ingest:/c")], lane="writer", chunk=2)
    assert ids[0] == first and len(set(ids)) == 3
    assert store.get(ids[2]).payload == {"path": "/c"} and store.get(ids[2]).lane == "writer"


def test_worker_heartbeat_lists_running_services(store, db):
    store.worker_register("w1", version="t", lanes=["light"])
    store.worker_heartbeat("w1", services=["metadata-change-watcher", "ingest-watcher"])
    assert store.workers()[0]["services"] == "ingest-watcher,metadata-change-watcher"
    store.worker_heartbeat("w1")   # None keeps the last list
    assert store.workers()[0]["services"] == "ingest-watcher,metadata-change-watcher"
    store.worker_heartbeat("w1", services=[])
    assert store.workers()[0]["services"] == ""


def test_old_worker_status_table_gets_the_services_column(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE cwa_worker_status (worker_id TEXT PRIMARY KEY, pid INTEGER, host TEXT, version TEXT,"
                " started_at REAL, heartbeat_at REAL, lanes TEXT, watch_mode TEXT, current_jobs TEXT,"
                " jobs_done INTEGER NOT NULL DEFAULT 0, rss_bytes INTEGER, stopping INTEGER NOT NULL DEFAULT 0)")
    con.commit()
    con.close()
    s = JobStore(path)
    try:
        s.worker_register("w1")
        s.worker_heartbeat("w1", services=["ingest-watcher"])
        assert s.workers()[0]["services"] == "ingest-watcher"
    finally:
        s.close()


def test_a_new_job_is_compared_through_the_index(store):
    """With 50,000 waiting files, reading them all for each new one kept the database locked for minutes."""
    asked = []
    store.con.set_trace_callback(asked.append)
    store.enqueue("ingest", {}, dedupe_key="ingest:/a")
    store.enqueue_or_merge("ingest", {}, dedupe_key="ingest:/b")
    store.con.set_trace_callback(None)
    lookups = [sql for sql in asked if "WHERE dedupe_key" in sql]
    assert len(lookups) == 3
    for sql in lookups:
        plan = " ".join(row[3] for row in store.con.execute("EXPLAIN QUERY PLAN " + sql))
        assert "cwa_jobs_dedupe" in plan, plan
