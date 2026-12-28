"""Web-app background tasks on the job table (CWA_TASKS=jobs): cps/services/task_jobs.py,
the WorkerThread facade, cps/task_runner.Runner and the worker handler scripts/cwa_tasks.py."""

import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "scripts", ROOT / "tests" / "fixtures"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import cwa_jobs  # noqa: E402
import cps.helper  # noqa: E402,F401  (the app's import order; see task_runner.init_runtime)
from cps.services import task_jobs, worker  # noqa: E402
from cps.services.worker import (WorkerThread, STAT_WAITING, STAT_STARTED, STAT_FAIL,  # noqa: E402
                                 STAT_FINISH_SUCCESS, STAT_CANCELLED)
import task_jobs_sample as sample  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    """CWA_TASKS=jobs with a live (registered) job worker, on a scratch cwa.db."""
    monkeypatch.setenv("CWA_TASKS", "jobs")
    st = cwa_jobs.JobStore(str(tmp_path / "cwa.db"))
    st.worker_register("w-test", version="t", lanes=["writer", "light"])
    monkeypatch.setattr(task_jobs._local, "store", st, raising=False)
    monkeypatch.setitem(task_jobs._worker_seen, "at", 0.0)
    sample.RAN.clear()
    yield st
    st.close()


def _only_job(st):
    rows = st.list(kind=task_jobs.KIND_LIGHT) + st.list(kind=task_jobs.KIND_WRITER)
    assert len(rows) == 1, rows
    return rows[0]


# ── spec capture ──────────────────────────────────────────────────────────
def test_constructor_arguments_are_captured_outermost_only():
    t = sample.TaskSampleChild(7)
    assert t._spec == ((7,), {})          # not the parent's ("child of", 7)


def test_spec_round_trip_keeps_dates_and_markup():
    from markupsafe import Markup
    when = datetime(2026, 12, 19, 10, 30)
    t = sample.TaskSample(Markup("<a href='/b/3'>Book</a>"), 3, when=when, settings={"k": [1, 2]})
    spec = task_jobs.spec_of(t)
    json.dumps(spec)
    assert spec["book_id"] == 3 and spec["cls"] == "TaskSample" and spec["cancellable"] is True
    rebuilt = task_jobs.build(json.loads(json.dumps(spec)))
    assert type(rebuilt) is sample.TaskSample
    assert rebuilt.message == "<a href='/b/3'>Book</a>"
    assert rebuilt.when == when and rebuilt.settings == {"k": [1, 2]}


def test_objects_and_local_only_kinds_are_not_portable():
    with pytest.raises(task_jobs.NotPortable):
        task_jobs.spec_of(sample.TaskHoldsObject(object()))
    from cps.tasks.database import TaskReconnectDatabase
    with pytest.raises(task_jobs.NotPortable):
        task_jobs.spec_of(TaskReconnectDatabase())


# ── WorkerThread facade ───────────────────────────────────────────────────
def test_thread_mode_keeps_the_old_queue(jobs, monkeypatch):
    monkeypatch.setenv("CWA_TASKS", "thread")
    t = sample.TaskSample("m", 1)
    WorkerThread.add("alice", t)
    assert t.done_event.wait(10)
    assert jobs.list() == []
    assert sample.RAN and sample.RAN[-1][0] == 1


def test_jobs_mode_stores_the_task_and_lists_it_from_the_table(jobs):
    t = sample.TaskSample("send it", 42, settings={"x": 1})
    WorkerThread.add("alice", t)
    job = _only_job(jobs)
    assert job.kind == task_jobs.KIND_LIGHT and job.lane == "light" and job.max_attempts == 1
    assert job.payload["user"] == "alice" and job.payload["book_id"] == 42
    assert t.job_id == job.id and not sample.RAN        # not run in this process
    queued = [q for q in WorkerThread.get_instance().tasks
              if q.num == job.id and isinstance(q.task, task_jobs.JobTaskView)]
    assert len(queued) == 1
    q = queued[0]
    assert q.user == "alice" and q.task.__class__.__name__ == "TaskSample"
    assert q.task.stat == STAT_WAITING and q.task.message == "send it" and q.task.id == f"job-{job.id}"
    assert WorkerThread.get_instance().marker >= job.id
    assert WorkerThread.get_instance().has_active_task_of_type("TaskSample")


@pytest.mark.parametrize("ends", ["fails", "is cancelled", "is cleaned up"])
def test_a_cover_can_be_made_again_after_its_job(jobs, monkeypatch, ends):
    """The job ends in another process, which can't drop this one's mark."""
    from cps import helper
    monkeypatch.setattr(helper, "_pending_thumbnail_books", {})
    assert helper._claim_thumbnails(5)
    helper._queue_thumbnails(None, 5, sample.TaskSample, "cover", 5)
    job = _only_job(jobs)
    assert not helper._claim_thumbnails(5)      # queued: not twice
    if ends == "is cancelled":
        jobs.request_cancel(job.id)
    elif ends == "fails":
        jobs.con.execute("UPDATE cwa_jobs SET state = ? WHERE id = ?", (cwa_jobs.FAILED, job.id))
    else:
        jobs.con.execute("DELETE FROM cwa_jobs WHERE id = ?", (job.id,))
    assert helper._claim_thumbnails(5)


def test_writer_tasks_use_the_writer_lane(jobs):
    from cps.tasks.convert import TaskConvert
    WorkerThread.add("bob", TaskConvert("/x/b.epub", 5, "EPUB -> MOBI", {"old_book_format": "EPUB"}, ""))
    job = _only_job(jobs)
    assert job.kind == task_jobs.KIND_WRITER and job.lane == "writer"


def test_not_portable_task_still_runs_in_process(jobs):
    t = sample.TaskHoldsObject(object())
    WorkerThread.add(None, t)
    assert t.done_event.wait(10)
    assert jobs.list() == []


def test_without_a_live_worker_tasks_run_in_process(jobs, monkeypatch):
    jobs.worker_unregister("w-test")
    monkeypatch.setitem(task_jobs._worker_seen, "at", 0.0)
    t = sample.TaskSample("m", 9)
    WorkerThread.add("alice", t)
    assert t.done_event.wait(10)
    assert jobs.list() == []


def test_end_task_and_cancel_for_book_reach_the_table(jobs):
    WorkerThread.add("alice", sample.TaskSample("a", 1))
    WorkerThread.add("alice", sample.TaskSample("b", 2))
    a, b = sorted(jobs.list(), key=lambda j: j.id)
    WorkerThread.get_instance().end_task(f"job-{a.id}")
    assert jobs.get(a.id).state == cwa_jobs.CANCELLED
    assert WorkerThread.get_instance().cancel_tasks_for_book(2) >= 1
    assert jobs.get(b.id).state == cwa_jobs.CANCELLED
    views = {q.num: q.task for q in WorkerThread.get_instance().tasks
             if isinstance(q.task, task_jobs.JobTaskView)}
    assert views[a.id].stat == STAT_CANCELLED and views[a.id].dead


def test_views_map_job_states(jobs):
    WorkerThread.add("alice", sample.TaskSample("a", 1))
    job = _only_job(jobs)
    claimed = jobs.claim("w-test", ["light"])
    assert claimed.id == job.id
    view = task_jobs.view_of(jobs.get(job.id))
    assert view.stat == STAT_STARTED and view.start_time is not None
    jobs.fail(job.id, "w-test", "boom", retryable=False)
    view = task_jobs.view_of(jobs.get(job.id))
    assert view.stat == STAT_FAIL and view.error == "boom" and view.progress == 1


def test_wait_for_follows_the_job(jobs):
    t = sample.TaskSample("a", 1)
    WorkerThread.add("alice", t)

    jobs_ref = jobs

    def finish_with_own_store():
        own = cwa_jobs.JobStore(jobs_ref.db_path)
        time.sleep(0.3)
        j = own.claim("w-test", ["light"])
        own.complete(j.id, "w-test", {"stat": STAT_FINISH_SUCCESS})
        own.close()
    other = threading.Thread(target=finish_with_own_store)
    other.start()
    finished, stat, error = worker.wait_for(t, 10)
    other.join()
    assert finished and stat == STAT_FINISH_SUCCESS and error is None


# ── the runner (in-process) ───────────────────────────────────────────────
def _collect(monkeypatch):
    from cps import task_runner
    sent = []
    monkeypatch.setattr(task_runner, "send", lambda msg: sent.append(msg))
    return task_runner, sent


def test_runner_runs_a_task_and_reports_done(monkeypatch):
    task_runner, sent = _collect(monkeypatch)
    sample.RAN.clear()
    spec = task_jobs.spec_of(sample.TaskSample("m", 11, when=datetime(2026, 1, 2)))
    task_runner.Runner().run(5, spec)
    assert sample.RAN == [(11, datetime(2026, 1, 2), {})]
    assert sent[-1]["op"] == "done" and sent[-1]["job"] == 5 and sent[-1]["stat"] == STAT_FINISH_SUCCESS


def test_runner_reports_a_failing_task(monkeypatch):
    task_runner, sent = _collect(monkeypatch)
    spec = task_jobs.spec_of(sample.TaskSample("m", 1, settings={"fail": True}))
    task_runner.Runner().run(6, spec)
    assert sent[-1]["stat"] == STAT_FAIL and "sample failure" in sent[-1]["error"]


def test_runner_cancel_reaches_the_task(monkeypatch):
    task_runner, sent = _collect(monkeypatch)
    runner = task_runner.Runner()
    spec = task_jobs.spec_of(sample.TaskWaitsForCancel())
    th = threading.Thread(target=runner.run, args=(7, spec))
    th.start()
    time.sleep(0.3)
    runner.cancel(7)
    th.join(10)
    assert not th.is_alive()
    from cps.services.worker import STAT_ENDED
    assert sent[-1]["op"] == "done" and sent[-1]["stat"] == STAT_ENDED


def test_runner_queues_subtasks_on_the_table(jobs, monkeypatch):
    task_runner, sent = _collect(monkeypatch)
    spec = task_jobs.spec_of(sample.TaskSample("m", 20, settings={"subtask": True}))
    task_runner.Runner().run(8, spec)
    job = _only_job(jobs)
    assert job.payload["book_id"] == 21 and job.payload["user"] == "alice"


# ── the worker handler with a fake runner process ─────────────────────────
FAKE_RUNNER = r'''
import json, sys, time
mode = sys.argv[1]
def send(m):
    sys.stdout.write(json.dumps(m) + "\n"); sys.stdout.flush()
print("calibre chatter before ready, not JSON", flush=True)
if mode == "nostart":
    sys.exit(3)
send({"op": "ready", "pid": 1})
for line in sys.stdin:
    msg = json.loads(line)
    if msg["op"] != "run":
        continue
    job = msg["job"]
    if mode == "crash":
        sys.exit(9)
    send({"op": "progress", "job": job, "progress": 0.5, "message": "half"})
    if mode == "cancel":
        for line2 in sys.stdin:
            if json.loads(line2).get("op") == "cancel":
                send({"op": "done", "job": job, "stat": 4, "error": None, "progress": 1})
                break
        continue
    stat = 1 if mode == "fail" else 3
    send({"op": "done", "job": job, "stat": stat, "error": "bad" if stat == 1 else None, "progress": 1})
'''


@pytest.fixture
def handler_env(tmp_path, monkeypatch):
    fake = tmp_path / "fake_runner.py"
    fake.write_text(FAKE_RUNNER)
    import cwa_tasks

    def use(mode):
        monkeypatch.setenv("CWA_TASK_RUNNER_CMD", f"{sys.executable} {fake} {mode}")
        for r in cwa_tasks._runners.values():
            r.stop()
        cwa_tasks._runners.clear()
    yield cwa_tasks, use
    for r in cwa_tasks._runners.values():
        r.stop()
    cwa_tasks._runners.clear()


class _Ctx:
    def __init__(self, job_id=1):
        self.job = SimpleNamespace(id=job_id)
        self.cancel_event = threading.Event()
        self.lost_event = threading.Event()
        self.seen = []

    def progress(self, fraction=None, message=None):
        self.seen.append((fraction, message))


def test_handler_runs_a_task_through_the_runner(handler_env):
    cwa_tasks, use = handler_env
    use("ok")
    ctx = _Ctx(3)
    result = cwa_tasks.web_task(ctx, {"cls": "TaskSample", "message": "m"})
    assert result["stat"] == STAT_FINISH_SUCCESS
    assert (0.5, "half") in ctx.seen
    first = cwa_tasks._runners["light"].proc.pid
    cwa_tasks.web_task(_Ctx(4), {"cls": "TaskSample"})
    assert cwa_tasks._runners["light"].proc.pid == first      # the runner is kept


def test_handler_failed_task_fails_the_job(handler_env):
    cwa_tasks, use = handler_env
    use("fail")
    with pytest.raises(cwa_jobs.JobError) as e:
        cwa_tasks.web_task(_Ctx(), {"cls": "TaskSample"})
    assert "bad" in str(e.value) and not e.value.retryable


def test_handler_runner_crash_fails_the_job_and_restarts_next_time(handler_env):
    cwa_tasks, use = handler_env
    use("crash")
    with pytest.raises(cwa_jobs.JobError) as e:
        cwa_tasks.web_task_write(_Ctx(), {"cls": "TaskConvert"})
    assert not e.value.retryable
    use("ok")
    assert cwa_tasks.web_task_write(_Ctx(2), {"cls": "TaskConvert"})["stat"] == STAT_FINISH_SUCCESS


def test_handler_runner_that_never_starts_is_retryable(handler_env, monkeypatch):
    cwa_tasks, use = handler_env
    use("nostart")
    with pytest.raises(cwa_jobs.JobError) as e:
        cwa_tasks.web_task(_Ctx(), {"cls": "TaskSample"})
    assert e.value.retryable


def test_handler_forwards_cancel(handler_env):
    cwa_tasks, use = handler_env
    use("cancel")
    ctx = _Ctx(5)
    threading.Timer(0.5, ctx.cancel_event.set).start()
    result = cwa_tasks.web_task(ctx, {"cls": "TaskWaitsForCancel"})
    assert result["stat"] == 4
