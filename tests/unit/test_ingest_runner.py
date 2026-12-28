# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The warm ingest runner: one child imports file after file for the job worker."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_ingest_jobs as ij  # noqa: E402
import cwa_worker  # noqa: E402
from cwa_jobs import JobStore  # noqa: E402

pytestmark = pytest.mark.unit

FAKE_RUNNER = ROOT / "tests" / "fixtures" / "fake_ingest_runner.py"


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg, ingest, run = tmp_path / "config", tmp_path / "ingest", tmp_path / "run"
    for d in (cfg, ingest, run):
        d.mkdir()
    values = {
        "CWA_CONFIG_DIR": str(cfg),
        "CWA_INGEST_DIR": str(ingest),
        "CWA_RUNTIME_DIR": str(run),
        "CWA_INGEST_RUNNER_CMD": f"{sys.executable} {FAKE_RUNNER}",
        "CWA_INGEST_POST_BATCH_CMD": "true",
        "CWA_INGEST_BATCH_DIRTY_FILE": str(cfg / "cwa_ingest_batch_dirty"),
        "CWA_INGEST_STABLE_INTERVAL": "0.02",
        "CWA_INGEST_SAFETY_TIMEOUT": "30",
        "FAKE_INGEST_LOG": str(tmp_path / "calls.log"),
    }
    for k, v in values.items():
        monkeypatch.setenv(k, v)
    for k in ("CWA_INGEST_PROCESSOR_CMD", "CWA_INGEST_RUNNER", "CWA_DB_PATH", "FAKE_RUNNER_DIE_ON"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(ij.cwa_ingest_batch, "enabled", lambda: False)
    (tmp_path / "calls.log").touch()
    yield type("Env", (), {"cfg": cfg, "ingest": ingest, "db": str(cfg / "cwa.db"),
                           "log": tmp_path / "calls.log"})
    ij.stop_runner()


def _book(env, name, data=b"book"):
    p = env.ingest / name
    p.write_bytes(data)
    return str(p)


def _enqueue(env, *paths):
    store = JobStore(env.db)
    ids = [store.enqueue(ij.INGEST_KIND, {"path": p}, lane="writer") for p in paths]
    store.close()
    return ids


def _run_once(env):
    assert cwa_worker.Worker(db_path=env.db).run(once=True) == 0


def _jobs(env, ids):
    store = JobStore(env.db)
    try:
        return [store.get(i) for i in ids]
    finally:
        store.close()


def _pids(env):
    return [line.split(" ", 1)[0] for line in env.log.read_text().splitlines()]


def test_one_runner_imports_file_after_file(env):
    paths = [_book(env, f"book{i}.pdf") for i in range(3)]
    ids = _enqueue(env, *paths)
    for _ in paths:
        _run_once(env)
    assert [j.state for j in _jobs(env, ids)] == ["done"] * 3
    assert not any(os.path.exists(p) for p in paths)
    assert [j.result["book_id"] for j in _jobs(env, ids)] == [7] * 3   # the upload page links to it
    assert len(set(_pids(env))) == 1          # the same warm process every time


def test_exit_codes_mean_what_the_script_meant(env):
    bad, busy = _book(env, "bad.pdf"), _book(env, "busy.pdf")
    ids = _enqueue(env, bad, busy)
    _run_once(env)
    _run_once(env)
    jb, jy = _jobs(env, ids)
    assert jb.state == "failed" and "exited with 1" in jb.error
    assert jy.state == "queued" and jy.attempts == 1    # busy: retried later


def test_safety_timeout_kills_the_runner_and_the_next_file_gets_a_new_one(env, monkeypatch):
    monkeypatch.setenv("CWA_INGEST_SAFETY_TIMEOUT", "1")
    hang = _book(env, "hang.pdf", b"precious")
    ids = _enqueue(env, hang)
    start = time.monotonic()
    _run_once(env)
    assert time.monotonic() - start < 15
    (job,) = _jobs(env, ids)
    assert job.state == "failed" and "safety timeout" in job.error
    backups = list((env.cfg / "processed_books" / "failed").iterdir())
    assert len(backups) == 1 and backups[0].read_bytes() == b"precious"
    monkeypatch.setenv("CWA_INGEST_SAFETY_TIMEOUT", "30")
    ok = _book(env, "ok.pdf")
    (jid,) = _enqueue(env, ok)
    _run_once(env)
    assert _jobs(env, [jid])[0].state == "done"
    first, second = _pids(env)
    assert first != second


def test_a_runner_that_dies_mid_import_fails_that_file_only(env, monkeypatch):
    monkeypatch.setenv("FAKE_RUNNER_DIE_ON", "crash.pdf")
    crash, ok = _book(env, "crash.pdf"), _book(env, "ok.pdf")
    ids = _enqueue(env, crash, ok)
    _run_once(env)
    _run_once(env)
    jc, jo = _jobs(env, ids)
    assert jc.state == "failed" and "ingest runner died" in jc.error
    assert os.path.exists(crash)              # kept for a look; nothing deleted it
    assert jo.state == "done"


def test_runner_is_recycled_after_max_jobs(env, monkeypatch):
    monkeypatch.setenv("CWA_INGEST_RUNNER_MAX_JOBS", "2")
    paths = [_book(env, f"b{i}.pdf") for i in range(3)]
    _enqueue(env, *paths)
    for _ in paths:
        _run_once(env)
    pids = _pids(env)
    assert pids[0] == pids[1] != pids[2]


def test_runner_that_cannot_start_falls_back_to_the_script(env, monkeypatch, tmp_path):
    fake = ROOT / "tests" / "fixtures" / "fake_ingest_processor.py"
    monkeypatch.setenv("CWA_INGEST_RUNNER_CMD", "false")
    monkeypatch.setattr(ij, "processor_command", lambda *a: [sys.executable, str(fake), *a])
    p = _book(env, "book.pdf")
    (jid,) = _enqueue(env, p)
    _run_once(env)
    assert _jobs(env, [jid])[0].state == "done"


def test_off_switch_and_custom_processor_skip_the_runner(monkeypatch):
    monkeypatch.delenv("CWA_INGEST_PROCESSOR_CMD", raising=False)
    monkeypatch.delenv("CWA_INGEST_RUNNER", raising=False)
    assert ij.runner_enabled()
    monkeypatch.setenv("CWA_INGEST_RUNNER", "0")
    assert not ij.runner_enabled()
    monkeypatch.delenv("CWA_INGEST_RUNNER")
    monkeypatch.setenv("CWA_INGEST_PROCESSOR_CMD", "/bin/true")
    assert not ij.runner_enabled()


def test_real_runner_speaks_the_protocol(tmp_path):
    """scripts/ingest_runner.py itself: ready, then one done per file, same process."""
    env = dict(os.environ, TMPDIR=str(tmp_path), CWA_CONFIG_DIR=str(tmp_path / "config"),
               CWA_INGEST_RUNNER_IDLE="30")
    proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "ingest_runner.py")], env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        ready = json.loads(proc.stdout.readline())
        assert ready["op"] == "ready" and ready["pid"] == proc.pid
        for job in (1, 2):
            proc.stdin.write((json.dumps({"op": "run", "job": job, "path": str(tmp_path / "gone.epub")}) + "\n").encode())
            proc.stdin.flush()
            done = json.loads(proc.stdout.readline())
            assert done == {"op": "done", "job": job, "exit": 0, "error": None, "outcome": {}}
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
    assert b"Skipping missing ingest target" in proc.stderr.read()


def test_real_runner_exits_when_idle(tmp_path):
    env = dict(os.environ, TMPDIR=str(tmp_path), CWA_CONFIG_DIR=str(tmp_path / "config"),
               CWA_INGEST_RUNNER_IDLE="1")
    proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "ingest_runner.py")], env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        assert json.loads(proc.stdout.readline())["op"] == "ready"
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
