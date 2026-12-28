"""Web uploads go straight onto the job table as "ready" ingest jobs: cps/services/ingest_queue.py."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_jobs  # noqa: E402
from cps.services import ingest_queue, task_jobs  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture
def store(tmp_path, monkeypatch):
    st = cwa_jobs.JobStore(str(tmp_path / "cwa.db"))
    monkeypatch.setattr(task_jobs._local, "store", st, raising=False)
    monkeypatch.setitem(task_jobs._worker_seen, "at", 0.0)
    yield st
    st.close()


def test_upload_is_queued_ready_when_the_worker_runs(store):
    store.worker_register("w-test", version="t", lanes=["writer", "light"])
    jid = ingest_queue.queue_ready("/ingest/a.epub")
    job = store.get(jid)
    assert job.kind == "ingest_file" and job.lane == "writer"
    assert job.payload == {"path": "/ingest/a.epub", "source": "upload", "ready": True}
    assert job.max_attempts == 40


def test_no_worker_leaves_it_to_the_watcher(store):
    assert ingest_queue.queue_ready("/ingest/a.epub") is None
    assert store.list(kind="ingest_file") == []


def test_a_broken_job_table_never_fails_the_upload(monkeypatch):
    monkeypatch.setattr(task_jobs, "worker_alive", lambda: True)
    monkeypatch.setattr(task_jobs, "store", lambda: (_ for _ in ()).throw(OSError("locked")))
    assert ingest_queue.queue_ready("/ingest/a.epub") is None
