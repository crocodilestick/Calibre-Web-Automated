# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The former s6 services on the cwa worker: metadata change logs -> cover
enforcer, the daily auto-zip, the checksum backfill, start-up temp cleanup."""

import datetime
import os
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_automation_jobs as aj  # noqa: E402
import cwa_jobs  # noqa: E402
import cwa_worker  # noqa: E402
from cwa_jobs import JobStore  # noqa: E402

# Importing the module registered its services in the shared table; in-process
# Worker tests elsewhere would start them (and queue a checksum job). The tests
# here run real worker processes, which load the module themselves.
for _name in ("metadata-change-watcher", "auto-zipper", "automation-startup"):
    cwa_worker.SERVICES.pop(_name, None)

pytestmark = pytest.mark.unit

WORKER = ROOT / "scripts" / "cwa_worker.py"


def _wait_for(pred, timeout=20.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return False


def _tool(path: Path, body: str) -> str:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg, state, lib, ingest, conv, systmp = (tmp_path / n for n in
                                             ("config", "state", "library", "ingest", "conv", "systmp"))
    for d in (cfg, state, lib, ingest, conv, systmp):
        d.mkdir()
    calls = tmp_path / "calls.log"
    calls.touch()
    logs = state / "metadata_change_logs"
    values = {
        "CWA_CONFIG_DIR": str(cfg),
        "CWA_STATE_DIR": str(state),
        "CWA_LIBRARY_DIR": str(lib),
        "CWA_INGEST_DIR": str(ingest),
        "CWA_TMP_DIR": str(conv),
        "TMPDIR": str(systmp),
        "CWA_METADATA_POLL_INTERVAL": "0.3",
        # the enforcer deletes the log it handled; exit 2 once when told to be busy
        "CWA_COVER_ENFORCER_CMD": _tool(tmp_path / "enforcer.sh",
            f'results=$2; shift 5\n'     # --results FILE --seconds N --logs NAME...
            f'echo "enforce $*" >> "{calls}"\n'
            f'if [ -e "{tmp_path}/busy_once" ]; then rm "{tmp_path}/busy_once"; exit 2; fi\n'
            f'for log in "$@"; do\n'
            f'  case $log in *-13.json) error=\'"broken"\';; *) error=null;; esac\n'
            f'  case $log in *-99.json) exit 0;; esac\n'    # out of time from here on
            f'  rm -f "{logs}/$log"; echo "{{\\"log\\": \\"$log\\", \\"error\\": $error}}" >> "$results"\n'
            f'done\n'),
        "CWA_CHECKSUM_CMD": _tool(tmp_path / "checksums.sh", f'echo "checksum $*" >> "{calls}"\n'),
        "CWA_AUTO_ZIP_CMD": _tool(tmp_path / "zip.sh", f'echo "zip" >> "{calls}"\n'),
    }
    for k, v in values.items():
        monkeypatch.setenv(k, v)
    for k in ("NETWORK_SHARE_MODE", "CWA_WATCH_MODE", "WATCH_FOLDER", "CWA_DB_PATH"):
        monkeypatch.delenv(k, raising=False)
    return type("Env", (), {"tmp": tmp_path, "cfg": cfg, "lib": lib, "logs": logs, "conv": conv,
                            "systmp": systmp, "calls": calls, "db": str(cfg / "cwa.db")})


def _calls(env):
    return env.calls.read_text().splitlines()


def _spawn(env, extra=None):
    e = dict(os.environ)
    e["PYTHONPATH"] = str(ROOT / "scripts")
    e.update(extra or {})
    return subprocess.Popen(
        [sys.executable, str(WORKER), "--db", env.db, "--handlers", "cwa_automation_jobs", "--allow-root",
         "--sweep-seconds", "1"],
        env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _make_checksum_table(lib):
    con = sqlite3.connect(lib / "metadata.db")
    con.execute("CREATE TABLE book_format_checksums (id INTEGER PRIMARY KEY)")
    con.commit()
    con.close()


# ── pure parts ────────────────────────────────────────────────────────────
def test_next_zip_time_is_today_or_tomorrow():
    morning = datetime.datetime(2026, 12, 19, 8, 0)
    assert aj.next_zip_time(morning) == datetime.datetime(2026, 12, 19, 23, 59)
    late = datetime.datetime(2026, 12, 19, 23, 59, 30)
    assert aj.next_zip_time(late) == datetime.datetime(2026, 12, 20, 23, 59)
    assert aj.next_zip_time(morning, "07:30") == datetime.datetime(2026, 12, 20, 7, 30)


def test_only_change_logs_are_submitted():
    assert aj.is_change_log("/x/20261219-5.json")
    assert aj.is_change_log("/x/a.LOG")
    assert not aj.is_change_log("/x/.20261219-5.json.swp")
    assert not aj.is_change_log("/x/cover.jpg")


def test_cleanup_removes_only_old_cwa_temps(env):
    old = time.time() - 2 * 3600

    def make(path, is_dir=False, age=old):
        path.parent.mkdir(parents=True, exist_ok=True)
        if is_dir:
            path.mkdir()
            (path / "inner.epub").write_bytes(b"x")
        else:
            path.write_bytes(b"x")
        os.utime(path, (age, age))
        return path

    gone = [make(env.conv / "staging_abc", True), make(env.conv / "sub" / "book.tmp"),
            make(env.conv / "book_converting_1.epub"), make(env.systmp / "staging_q", True),
            make(env.systmp / "x_converting_y"), make(env.systmp / "cwa-opf-q", True),
            make(env.systmp / "cwa-enforce-q", True)]
    kept = [make(env.conv / "staging_new", True, age=time.time()),
            make(env.conv / "book.epub"),
            make(env.systmp / "someone_elses.tmp"),          # the shared temp folder keeps *.tmp
            make(env.systmp / "deep" / "staging_z", True)]   # and is not walked
    assert aj.cleanup_conversion_temps() == len(gone)
    assert not any(p.exists() for p in gone)
    assert all(p.exists() for p in kept)


def test_checksum_backfill_is_queued_once_per_boot(env):
    s = JobStore(env.db)
    try:
        first = aj.queue_checksum_backfill(s, since=time.time() - 60)
        assert first
        assert aj.queue_checksum_backfill(s, since=time.time() - 60) is None   # still queued
        s.con.execute("UPDATE cwa_jobs SET state = 'done', finished_at = ? WHERE id = ?", (time.time(), first))
        s.con.commit()
        assert aj.queue_checksum_backfill(s, since=time.time() - 60) is None   # done since boot
        assert aj.queue_checksum_backfill(s, since=time.time() + 1)            # a later boot
    finally:
        s.close()


def test_ingest_goes_before_queued_cover_jobs(env):
    env.logs.mkdir()
    s = JobStore(env.db)
    try:
        for i in range(3):
            path = env.logs / f"2026121900000{i}-{i}.json"
            path.write_text("{}")
            aj.submit_change_log(s, str(path))
        ingest = s.enqueue("ingest_file", {"path": "/x/book.epub"}, lane=cwa_jobs.LANE_WRITER)
        job = s.claim("w1", [cwa_jobs.LANE_WRITER])
        assert job.id == ingest
        assert s.claim("w1", [cwa_jobs.LANE_WRITER]).kind == aj.COVER_ENFORCE_KIND
    finally:
        s.close()


# ── a real worker ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("mode", ["inotify", "poll"])
def test_worker_enforces_change_logs_and_backfills_checksums(env, mode):
    env.logs.mkdir()
    (env.logs / "20261219000000-1.json").write_text("{}")   # written while nothing watched
    (env.tmp / "busy_once").touch()
    proc = _spawn(env, {"CWA_WATCH_MODE": mode})
    try:
        assert _wait_for(lambda: not (env.logs / "20261219000000-1.json").exists(), 30)
        (env.logs / "20261219000001-2.json").write_text("{}")
        (env.logs / ".scratch.swp").write_text("")
        assert _wait_for(lambda: not (env.logs / "20261219000001-2.json").exists(), 30)
        # no table yet: the backfill waits instead of running against nothing
        time.sleep(0.5)
        assert not any(c.startswith("checksum") for c in _calls(env))
        _make_checksum_table(env.lib)
        s = JobStore(env.db)
        try:
            job = s.list(kind=aj.CHECKSUM_KIND, limit=1)[0]
            # skip the 10 s back-off so the test doesn't wait for it
            s.con.execute("UPDATE cwa_jobs SET not_before = 0 WHERE id = ?", (job.id,))
            s.con.commit()
            assert _wait_for(lambda: s.get(job.id).state == "done", 30)
        finally:
            s.close()
    finally:
        proc.terminate()
        out, _ = proc.communicate(timeout=30)
    calls = _calls(env)
    enforced = [c for c in calls if c.startswith("enforce")]
    # the first log met a busy enforcer once and was retried
    assert enforced.count("enforce 20261219000000-1.json") == 2, out
    assert enforced.count("enforce 20261219000001-2.json") == 1, out
    assert not any(".swp" in c for c in calls)
    assert [c for c in calls if c.startswith("checksum")] == [f"checksum --library-path {env.lib} --batch-size 50"]


def test_waiting_change_logs_share_one_run(env, monkeypatch):
    monkeypatch.setattr(aj, "ENFORCE_BATCH", 5)
    env.logs.mkdir()
    s = JobStore(env.db)
    names = [f"20261219000000-{n}.json" for n in (1, 13, 3, 99, 5, 6)]
    for name in names[:2] + names[3:]:      # 3 was handled with another edit already
        (env.logs / name).write_text("{}")
    ids = [aj.submit_change_log(s, str(env.logs / name)) for name in names]
    w = cwa_worker.Worker(db_path=env.db, lanes=[cwa_jobs.LANE_WRITER])
    try:
        w.run_job(s, s.claim(w.worker_id, [cwa_jobs.LANE_WRITER]))
        assert _calls(env) == [f"enforce {names[0]} {names[1]} {names[3]} {names[4]}"]
        jobs = [s.get(i) for i in ids]
        assert [j.state for j in jobs] == ["done", "failed", "done", "queued", "queued", "queued"]
        assert jobs[1].error == "broken"
        assert [j.attempts for j in jobs[3:]] == [0, 0, 0]
    finally:
        s.close()


def test_auto_zip_job_runs_the_tool(env):
    s = JobStore(env.db)
    s.enqueue(aj.AUTO_ZIP_KIND, {"date": "2026-12-19"}, lane=cwa_jobs.LANE_LIGHT, max_attempts=1)
    s.close()
    out = subprocess.run(
        [sys.executable, str(WORKER), "--db", env.db, "--handlers", "cwa_automation_jobs", "--allow-root", "--once"],
        env={**os.environ, "PYTHONPATH": str(ROOT / "scripts")}, capture_output=True, text=True, timeout=60)
    s = JobStore(env.db)
    try:
        states = {j.kind: j.state for j in s.list(limit=10)}
    finally:
        s.close()
    assert states.get(aj.AUTO_ZIP_KIND) == "done", out.stdout + out.stderr
    assert "zip" in _calls(env)


def test_checksum_backfill_is_skipped_when_the_table_never_comes(env):
    # KOReader sync off (the default): the web app never creates the table
    s = JobStore(env.db)
    job = aj.queue_checksum_backfill(s, since=time.time() - 60)
    s.close()
    run = lambda: subprocess.run(  # noqa: E731
        [sys.executable, str(WORKER), "--db", env.db, "--handlers", "cwa_automation_jobs", "--allow-root", "--once"],
        env={**os.environ, "PYTHONPATH": str(ROOT / "scripts"), "CWA_CHECKSUM_WAIT_ATTEMPTS": "2"},
        capture_output=True, text=True, timeout=60)
    s = JobStore(env.db)
    try:
        for _ in range(2):
            run()
            s.con.execute("UPDATE cwa_jobs SET not_before = 0 WHERE id = ?", (job,))
            s.con.commit()
        j = s.get(job)
        assert (j.state, j.attempts) == ("done", 2), (j.state, j.attempts, j.error)
        assert j.result == {"skipped": "no book_format_checksums table"}
    finally:
        s.close()
    assert not any(c.startswith("checksum") for c in _calls(env))


def test_old_backups_are_removed_only_when_asked(env, monkeypatch):
    root = Path(aj.paths.processed_books_dir())
    old_dir = root / "duplicate_resolutions" / "20260101_000000_group_abcdef01"
    (old_dir / "book_7").mkdir(parents=True)
    (old_dir / "book_7" / "book.epub").write_text("x")
    for kind in ("imported", "converted", "fixed_originals", "failed", "duplicates"):
        (root / kind).mkdir(parents=True, exist_ok=True)
        (root / kind / "old.epub").write_text("x")
    os.utime(root / "imported" / "old.epub", (0, 0))  # an old file copied in just now
    assert aj.remove_old_backups(0, now=time.time() + 1e9) == 0
    assert aj.remove_old_backups(30) == 0
    assert aj.remove_old_backups(30, now=time.time() + 31 * 86400) == 4
    left = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
    assert left == ["duplicates/old.epub", "failed/old.epub"]
