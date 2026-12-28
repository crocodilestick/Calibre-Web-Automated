# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Ingest on the cwa worker: filters, watchers, the ingest and follow-up jobs,
and a real worker process importing a folder of books."""

import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_ingest_jobs as ij  # noqa: E402
import cwa_jobs  # noqa: E402
import cwa_worker  # noqa: E402
from cwa_jobs import JobStore  # noqa: E402

pytestmark = pytest.mark.unit

FAKE = ROOT / "tests" / "fixtures" / "fake_ingest_processor.py"
WORKER = ROOT / "scripts" / "cwa_worker.py"


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    ingest = tmp_path / "ingest"
    run = tmp_path / "run"
    for d in (cfg, ingest, run):
        d.mkdir()
    wrapper = tmp_path / "processor.sh"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    followup = tmp_path / "followup.sh"
    followup.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" --post-batch-follow-up\n')
    followup.chmod(followup.stat().st_mode | stat.S_IEXEC)
    values = {
        "CWA_CONFIG_DIR": str(cfg),
        "CWA_INGEST_DIR": str(ingest),
        "CWA_RUNTIME_DIR": str(run),
        "CWA_INGEST_PROCESSOR_CMD": str(wrapper),
        "CWA_INGEST_POST_BATCH_CMD": str(followup),
        "CWA_INGEST_BATCH_DIRTY_FILE": str(cfg / "cwa_ingest_batch_dirty"),
        "CWA_INGEST_STABLE_INTERVAL": "0.02",
        "CWA_INGEST_BATCH_QUIET_SECONDS": "0.3",
        "CWA_INGEST_POLL_INTERVAL": "0.3",
        "CWA_INGEST_SAFETY_TIMEOUT": "30",
        "FAKE_INGEST_LOG": str(tmp_path / "calls.log"),
    }
    for k, v in values.items():
        monkeypatch.setenv(k, v)
    for k in ("NETWORK_SHARE_MODE", "CWA_WATCH_MODE", "WATCH_FOLDER", "CWA_DB_PATH"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "calls.log").touch()
    return type("Env", (), {"cfg": cfg, "ingest": ingest, "run": run, "tmp": tmp_path,
                            "db": str(cfg / "cwa.db"), "log": tmp_path / "calls.log"})


def _calls(env):
    return [line.split(" ", 1)[1] for line in env.log.read_text().splitlines()]


def _book(folder, name, data=b"book", age=0.0):
    p = Path(folder) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if age:
        t = time.time() - age
        os.utime(p, (t, t))
    return str(p)


def _wait_for(pred, timeout=20.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return False


# ── filters ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name,ok", [
    ("a.epub", True), ("A.EPUB", True), ("x.kfx-zip", True), ("y.m4b", True), ("z.cbz", True),
    ("a.epub.part", False), ("a.crdownload", False), ("a.epub.uploading", False), ("a.download", False),
    ("a.cwa.json", False), ("a.cwa.failed.json", False), ("notes.md", True), ("notes.nfo", False), ("noext", False),
])
def test_supported_filter(name, ok):
    assert ij.is_supported(f"/in/{name}") is ok


def test_cleanup_stale_temps_only_removes_old_temp_files(tmp_path):
    old_part = _book(tmp_path, "sub/a.epub.part", age=3 * 3600)
    new_part = _book(tmp_path, "b.epub.part")
    old_book = _book(tmp_path, "c.epub", age=3 * 3600)
    assert ij.cleanup_stale_temps(str(tmp_path), 120) == 1
    assert not os.path.exists(old_part)
    assert os.path.exists(new_part) and os.path.exists(old_book)
    assert ij.cleanup_stale_temps(str(tmp_path), 0) == 0


def test_existing_files_oldest_first(tmp_path):
    b = _book(tmp_path, "b.epub", age=10)
    a = _book(tmp_path, "sub/a.pdf", age=100)
    _book(tmp_path, "c.epub.part", age=1000)
    assert ij.existing_files(str(tmp_path)) == [a, b]


# ── queueing ──────────────────────────────────────────────────────────────
def test_submitter_dedupes_repeats(env):
    store = JobStore(env.db)
    sub = ij.Submitter(store, ttl=120)
    path = _book(env.ingest, "a.epub")
    first = sub.submit(path)
    assert first is not None
    assert sub.submit(path) is None                        # same stat, recent
    sub._recent.clear()
    assert sub.submit(path) == first                       # still queued: folded in
    assert sub.submit(str(env.ingest / "gone.epub")) is None
    assert sub.submit(_book(env.ingest, "x.epub.part")) is None
    store.con.execute("UPDATE cwa_jobs SET state = 'done'")
    store.con.commit()
    assert sub.submit(path) is None                        # done, unchanged, recent
    with open(path, "ab") as f:
        f.write(b"more")
    again = sub.submit(path)                               # rewritten: new job
    assert again not in (None, first)
    job = store.get(again)
    assert job.lane == "writer" and job.payload["path"] == path
    store.close()


@pytest.mark.parametrize("submit", ["submit", "submit_many"])
def test_the_same_file_dropped_in_again_is_imported_again(env, submit):
    """Copied with its date kept, it looks the same as the one imported a minute ago."""
    def drop():
        path = _book(env.ingest, "a.epub", age=3600)
        os.utime(path, (1_700_000_000, 1_700_000_000))
        return path

    def queue(path):
        return sub.submit(path) if submit == "submit" else next(iter(sub.submit_many([path])), None)

    store = JobStore(env.db)
    sub = ij.Submitter(store, ttl=120)
    path = drop()
    first = queue(path)
    assert queue(path) is None                             # its job is still waiting
    time.sleep(0.05)
    store.claim("w", ["writer"])
    store.complete(first, "w")
    assert queue(path) is None                             # the file the job left there
    os.unlink(path)
    time.sleep(0.05)
    again = queue(drop())
    assert again not in (None, first)
    assert queue(path) is None
    store.close()


def test_retry_queue_file_lists_busy_retries(env):
    store = JobStore(env.db)
    a = store.enqueue(ij.INGEST_KIND, {"path": "/in/a.epub"}, lane="writer")
    store.enqueue(ij.INGEST_KIND, {"path": "/in/b.epub"}, lane="writer")
    store.con.execute("UPDATE cwa_jobs SET attempts = 1 WHERE id = ?", (a,))
    store.con.commit()
    text = ij.write_retry_queue(store)
    assert text == "/in/a.epub\n"
    assert (env.cfg / "cwa_ingest_retry_queue").read_text() == "/in/a.epub\n"
    store.close()


# ── watchers ──────────────────────────────────────────────────────────────
def test_poll_watcher_reports_existing_once_and_changes_again(tmp_path):
    old = _book(tmp_path, "old.epub", age=60)
    w = ij.PollWatcher(str(tmp_path), stabilize=1.5)
    seen = []
    w.scan(seen.append)
    assert seen == [old]
    w.scan(seen.append)
    assert seen == [old]
    new = _book(tmp_path, "new.epub")
    w.scan(seen.append)                 # first sighting: not yet
    assert seen == [old]
    w.scan(seen.append)
    w.scan(seen.append)                 # two equal scans
    assert seen == [old, new]
    with open(old, "ab") as f:
        f.write(b"x")
    t = time.time() - 60
    os.utime(old, (t, t))
    w.scan(seen.append)
    assert seen == [old, new, old]


def _inotify_or_skip(root):
    try:
        return ij.InotifyWatcher(str(root))
    except ij.InotifyUnavailable as e:
        pytest.skip(f"inotify unavailable: {e}")


def test_inotify_watcher_reports_writes_moves_and_new_dirs(tmp_path):
    root = tmp_path / "in"
    root.mkdir()
    w = _inotify_or_skip(root)
    files, rescans = [], []
    try:
        a = _book(root, "a.epub")
        outside = _book(tmp_path, "b.epub")
        moved = str(root / "b.epub")
        os.rename(outside, moved)
        sub = root / "sub"
        sub.mkdir()
        for _ in range(5):
            w.read(0.2, files.append, rescans.append)
        c = _book(sub, "c.epub")
        for _ in range(5):
            w.read(0.2, files.append, rescans.append)
    finally:
        w.close()
    assert a in files and moved in files and c in files
    assert str(sub) in rescans


def test_watchers_leave_the_folder_of_imported_files_alone(tmp_path):
    """Each imported file waits there in folders of its own: watching those took more time than
    the import itself."""
    root = tmp_path / "in"
    old = root / ij.import_safety.ASIDE / "0"
    old.mkdir(parents=True)
    _book(old, "old.epub")
    w = _inotify_or_skip(root)
    files, rescans = [], []
    try:
        watched = len(w._wd)
        shutil.rmtree(root / ij.import_safety.ASIDE)
        new = root / ij.import_safety.ASIDE / "1" / "Author"
        new.mkdir(parents=True)
        _book(new, "new.epub")
        for _ in range(5):
            w.read(0.1, files.append, rescans.append)
    finally:
        w.close()
    assert (watched, files, rescans) == (1, [], [])
    assert ij.existing_files(str(root)) == [] == list(ij.PollWatcher(str(root))._files())


def test_a_long_list_of_recent_files_is_pruned_now_and_then(env):
    sub = ij.Submitter(None, ttl=120)
    sub._recent = {str(i): (None, 0.0, i) for i in range(600)}
    sub._prune(1000.0)
    assert not sub._recent
    sub._recent = {str(i): (None, 0.0, i) for i in range(600)}
    sub._prune(1009.0)
    assert len(sub._recent) == 600
    sub._prune(1010.0)
    assert not sub._recent


def test_inotify_watcher_reports_hardlinked_files(tmp_path):
    """A hardlink only raises IN_CREATE, never IN_CLOSE_WRITE (#1396)."""
    root = tmp_path / "in"
    (root / "sub").mkdir(parents=True)
    source = _book(tmp_path, "linked.epub")
    w = _inotify_or_skip(root)
    files = []
    try:
        for _ in range(2):
            w.read(0.1, files.append, lambda d: None)
        target = str(root / "sub" / "linked.epub")
        os.link(source, target)
        for _ in range(5):
            w.read(0.2, files.append, lambda d: None)
    finally:
        w.close()
    assert target in files


# ── jobs, run by an in-process worker ─────────────────────────────────────
def _run_once(env):
    assert cwa_worker.Worker(db_path=env.db).run(once=True) == 0


def test_ingest_success_marks_batch_and_queues_followup(env):
    path = _book(env.ingest, "good.epub")
    store = JobStore(env.db)
    jid = store.enqueue(ij.INGEST_KIND, {"path": path}, lane="writer")
    store.close()
    _run_once(env)
    store = JobStore(env.db)
    assert store.get(jid).state == "done"
    assert not os.path.exists(path)
    assert (env.cfg / "cwa_ingest_status").read_text().strip() == "idle"
    assert (env.run / "cwa_ingest_batch_last_success").exists()
    follow = store.list(kind=ij.FOLLOWUP_KIND)
    assert len(follow) == 1
    store.close()
    assert _calls(env) == [path]


def test_ingest_error_fails_without_retry(env):
    path = _book(env.ingest, "bad.epub")
    store = JobStore(env.db)
    jid = store.enqueue(ij.INGEST_KIND, {"path": path}, lane="writer")
    store.close()
    _run_once(env)
    store = JobStore(env.db)
    job = store.get(jid)
    assert job.state == "failed" and "exited with 1" in job.error
    assert store.list(kind=ij.FOLLOWUP_KIND) == []
    store.close()


def test_ingest_busy_retries_then_imports(env):
    path = _book(env.ingest, "busy.epub")
    store = JobStore(env.db)
    jid = store.enqueue(ij.INGEST_KIND, {"path": path}, lane="writer", max_attempts=ij.BUSY_MAX_ATTEMPTS)
    store.close()
    _run_once(env)
    store = JobStore(env.db)
    job = store.get(jid)
    assert job.state == "queued" and job.attempts == 1
    assert job.not_before - time.time() > ij.BUSY_BACKOFF_SECONDS - 5
    assert ij.write_retry_queue(store) == path + "\n"
    store.con.execute("UPDATE cwa_jobs SET not_before = 0 WHERE id = ?", (jid,))
    store.con.commit()
    store.close()
    _run_once(env)
    store = JobStore(env.db)
    assert store.get(jid).state == "done"
    assert ij.write_retry_queue(store) == ""
    store.close()


def test_safety_timeout_moves_file_to_failed(env, monkeypatch):
    monkeypatch.setenv("CWA_INGEST_SAFETY_TIMEOUT", "1")
    path = _book(env.ingest, "hang.epub", data=b"precious")
    store = JobStore(env.db)
    jid = store.enqueue(ij.INGEST_KIND, {"path": path}, lane="writer")
    store.close()
    start = time.monotonic()
    _run_once(env)
    assert time.monotonic() - start < 15
    store = JobStore(env.db)
    job = store.get(jid)
    assert job.state == "failed" and "safety timeout" in job.error
    store.close()
    assert not os.path.exists(path)
    backups = list((env.cfg / "processed_books" / "failed").iterdir())
    assert len(backups) == 1 and backups[0].name.endswith("_safety_timeout_hang.epub")
    assert backups[0].read_bytes() == b"precious"


def test_missing_file_is_skipped(env):
    store = JobStore(env.db)
    jid = store.enqueue(ij.INGEST_KIND, {"path": str(env.ingest / "gone.epub")}, lane="writer")
    store.close()
    _run_once(env)
    store = JobStore(env.db)
    assert store.get(jid).result == {"skipped": "missing"}
    store.close()
    assert _calls(env) == []


def _followup(env):
    store = JobStore(env.db)
    jid = ij.enqueue_followup(store)
    store.con.execute("UPDATE cwa_jobs SET not_before = 0 WHERE id = ?", (jid,))
    store.con.commit()
    store.close()
    return jid


def test_followup_waits_for_quiet_then_runs_once(env):
    dirty = env.cfg / "cwa_ingest_batch_dirty"
    _book(env.ingest, "waiting.epub")
    dirty.touch()
    jid = _followup(env)
    _run_once(env)
    store = JobStore(env.db)
    job = store.get(jid)
    assert job.state == "queued" and "still waiting" in job.error
    store.close()
    assert _calls(env) == []
    os.remove(env.ingest / "waiting.epub")
    t = time.time() - 10
    os.utime(dirty, (t, t))
    store = JobStore(env.db)
    store.con.execute("UPDATE cwa_jobs SET not_before = 0 WHERE id = ?", (jid,))
    store.con.commit()
    store.close()
    _run_once(env)
    store = JobStore(env.db)
    assert store.get(jid).state == "done"
    store.close()
    assert _calls(env) == ["--post-batch-follow-up"]
    assert not dirty.exists() and not Path(str(dirty) + ".running").exists()


def test_followup_failure_restores_dirty_marker(env, monkeypatch):
    monkeypatch.setenv("FAKE_FOLLOWUP_EXIT", "3")
    dirty = env.cfg / "cwa_ingest_batch_dirty"
    dirty.touch()
    t = time.time() - 10
    os.utime(dirty, (t, t))
    jid = _followup(env)
    _run_once(env)
    store = JobStore(env.db)
    job = store.get(jid)
    assert job.state == "queued" and "exited with 3" in job.error
    store.close()
    assert dirty.exists() and not Path(str(dirty) + ".running").exists()


def test_followup_skips_without_dirty_marker(env):
    jid = _followup(env)
    _run_once(env)
    store = JobStore(env.db)
    assert store.get(jid).result == {"skipped": "nothing imported"}
    store.close()


def test_recover_on_start_restores_interrupted_followup(env):
    running = Path(str(env.cfg / "cwa_ingest_batch_dirty") + ".running")
    running.touch()
    (env.cfg / "cwa_ingest_status").write_text("processing:x.epub:2026-01-01 00:00:00\n")
    ij.recover_on_start()
    assert (env.cfg / "cwa_ingest_batch_dirty").exists() and not running.exists()
    assert (env.cfg / "cwa_ingest_status").read_text().strip() == "idle"


def test_watch_mode_rules(monkeypatch):
    monkeypatch.setattr(ij, "is_docker_desktop", lambda: False)
    monkeypatch.delenv("CWA_WATCH_MODE", raising=False)
    monkeypatch.setenv("NETWORK_SHARE_MODE", "TRUE")
    assert ij.watch_mode()[0] == "poll"
    monkeypatch.setenv("NETWORK_SHARE_MODE", "false")
    assert ij.watch_mode()[0] == "inotify"
    monkeypatch.setenv("CWA_WATCH_MODE", "poll")
    assert ij.watch_mode()[0] == "poll"
    monkeypatch.delenv("CWA_WATCH_MODE")
    monkeypatch.setattr(ij, "is_docker_desktop", lambda: True)
    assert ij.watch_mode()[0] == "poll"
    # an explicit inotify wins over NETWORK_SHARE_MODE and Docker Desktop (local ingest folder)
    monkeypatch.setenv("NETWORK_SHARE_MODE", "true")
    monkeypatch.setenv("CWA_WATCH_MODE", "INOTIFY")
    assert ij.watch_mode() == ("inotify", "CWA_WATCH_MODE=inotify")


def test_poll_interval_for(monkeypatch):
    for k in ("CWA_INGEST_POLL_INTERVAL", "CWA_POLL_INTERVAL"):
        monkeypatch.delenv(k, raising=False)
    assert ij.poll_interval_for("CWA_INGEST_POLL_INTERVAL") == 5.0
    monkeypatch.setenv("CWA_POLL_INTERVAL", "2.5")
    assert ij.poll_interval_for("CWA_INGEST_POLL_INTERVAL") == 2.5
    monkeypatch.setenv("CWA_INGEST_POLL_INTERVAL", "1")
    assert ij.poll_interval_for("CWA_INGEST_POLL_INTERVAL") == 1.0
    monkeypatch.setenv("CWA_INGEST_POLL_INTERVAL", "0")
    monkeypatch.setenv("CWA_POLL_INTERVAL", "nope")
    assert ij.poll_interval_for("CWA_INGEST_POLL_INTERVAL") == 5.0


# ── a real worker process ─────────────────────────────────────────────────
def _spawn(env, extra_env=None):
    e = dict(os.environ)
    e["PYTHONPATH"] = str(ROOT / "scripts")
    e.update(extra_env or {})
    return subprocess.Popen(
        [sys.executable, str(WORKER), "--db", env.db, "--handlers", "cwa_ingest_jobs", "--allow-root",
         "--sweep-seconds", "1"],
        env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


@pytest.mark.parametrize("mode", ["inotify", "poll"])
def test_worker_imports_a_folder_and_runs_one_followup(env, mode):
    pre = [_book(env.ingest, f"pre{i}.epub", age=60 - i) for i in range(2)]
    proc = _spawn(env, {"CWA_WATCH_MODE": mode, "CWA_INGEST_BUSY_BACKOFF": "0.5"})
    try:
        # Write the new books only once the watcher is up and has queued the
        # waiting ones; a fixed sleep raced the worker's start on slow runners.
        def pre_queued():
            if not os.path.exists(env.db):
                return False
            s = JobStore(env.db)
            try:
                queued = {j.payload.get("path") for j in s.list(kind=ij.INGEST_KIND, limit=10)}
            finally:
                s.close()
            return set(pre) <= queued
        assert _wait_for(pre_queued, timeout=30), "watcher never queued the waiting books"
        new = []
        for i in range(4):
            # write via a temp name and rename in, as browsers and sync tools do
            part = _book(env.ingest, f"Young readers/Some series [2024]/new{i}.epub.part", data=b"x" * (1000 + i))
            final = part[:-len(".part")]
            os.rename(part, final)
            new.append(final)
        _book(env.ingest, "busy.epub")
        new.append(str(env.ingest / "busy.epub"))
        everything = pre + new

        def finished():
            calls = _calls(env)
            return (all(not os.path.exists(p) for p in everything)
                    and "--post-batch-follow-up" in calls)
        ok = _wait_for(finished, timeout=60)
    finally:
        proc.terminate()
        out, _ = proc.communicate(timeout=30)
    assert ok, out
    calls = _calls(env)
    imports = [c for c in calls if c != "--post-batch-follow-up"]
    # every book imported exactly once (busy.epub: one busy try + one import)
    assert sorted(set(imports)) == sorted(everything), out
    assert imports.count(str(env.ingest / "busy.epub")) == 2
    assert len(imports) == len(everything) + 1
    # pre-existing books go first, oldest first
    assert imports[:2] == pre
    # one follow-up for the whole batch, after the last import
    assert calls.count("--post-batch-follow-up") == 1
    assert calls[-1] == "--post-batch-follow-up"
    assert proc.returncode == 0
    store = JobStore(env.db)
    assert store.counts().get("failed", 0) == 0 and store.counts().get("dead", 0) == 0
    store.close()


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def test_worker_crash_mid_import_kills_old_child_and_imports_once(env):
    """SIGKILL the worker while a book imports. The next worker must kill the
    import it left running (not leave two importers on one library), and
    import the book once more without waiting for the lease to run out."""
    book = _book(env.ingest, "slow.epub")
    hold = Path(book + ".hold")
    hold.touch()
    first = _spawn(env)
    try:
        assert _wait_for(lambda: len(_calls(env)) == 1, timeout=20)
        store = JobStore(env.db)
        assert _wait_for(lambda: (store.list(kind=ij.INGEST_KIND) or [None])[0] is not None
                         and store.list(kind=ij.INGEST_KIND)[0].child_pgid, timeout=10)
        job = store.list(kind=ij.INGEST_KIND)[0]
        old_child = int(job.child_pgid.split(":")[0])
        store.close()
        first.kill()
        first.wait(timeout=10)   # not communicate(): the orphaned import still holds its stdout
    finally:
        if first.poll() is None:
            first.kill()
        first.stdout.close()
    assert _pid_alive(old_child)            # the crash left the import running

    second = _spawn(env)
    try:
        assert _wait_for(lambda: not _pid_alive(old_child), timeout=10)
        assert _wait_for(lambda: len(_calls(env)) == 2, timeout=20)
        hold.unlink()
        store = JobStore(env.db)
        assert _wait_for(lambda: store.get(job.id).state == "done", timeout=20)
        assert store.get(job.id).attempts == 2
        store.close()
    finally:
        second.terminate()
        out, _ = second.communicate(timeout=30)
    assert "held by a worker that is gone" in out
    assert not os.path.exists(book)
    assert _calls(env).count(book) == 2


def test_worker_handles_a_large_batch(env):
    books = [_book(env.ingest, f"b{i:03d}.epub", data=os.urandom(64)) for i in range(150)]
    proc = _spawn(env, {"CWA_INGEST_STABLE_CHECKS": "1"})
    try:
        ok = _wait_for(lambda: "--post-batch-follow-up" in _calls(env), timeout=120)
    finally:
        proc.terminate()
        out, _ = proc.communicate(timeout=30)
    assert ok, out[-3000:]
    calls = _calls(env)
    assert calls[:-1] == books           # each once, oldest first
    assert calls[-1] == "--post-batch-follow-up"
    store = JobStore(env.db)
    assert store.counts() == {"done": 151}
    store.close()


def test_inotify_works_with_a_descriptor_above_1023(tmp_path):
    """select() rejects fds >= 1024; a busy process can get one."""
    script = tmp_path / "fd.py"
    script.write_text(
        "import os, sys, resource\n"
        f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
        "soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)\n"
        "if hard != resource.RLIM_INFINITY and hard < 1200: sys.exit(77)\n"
        "resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, 1200), hard))\n"
        "held = [os.open(os.devnull, os.O_RDONLY) for _ in range(1100)]\n"
        "import cwa_ingest_jobs as ij\n"
        "try:\n"
        "    w = ij.InotifyWatcher(sys.argv[1])\n"
        "except ij.InotifyUnavailable:\n"
        "    sys.exit(77)\n"
        "assert w.fd > 1023, w.fd\n"
        "open(os.path.join(sys.argv[1], 'a.epub'), 'w').write('x')\n"
        "got = []\n"
        "w.read(2.0, got.append, got.append)\n"
        "assert got == [os.path.join(sys.argv[1], 'a.epub')], got\n")
    watched = tmp_path / "in"
    watched.mkdir()
    r = subprocess.run([sys.executable, str(script), str(watched)], capture_output=True, text=True)
    if r.returncode == 77:
        pytest.skip("cannot raise the fd limit or no inotify here")
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("path, ok", [
    ("/cwa-book-ingest/book.epub", True),
    ("/cwa-book-ingest/@eaDir/book.epub", False),
    ("/cwa-book-ingest/@eaDir/book.pdf@SynoResource", False),
    ("/cwa-book-ingest/book.epub@SynoEAStream", False),
    ("/cwa-book-ingest/#recycle/old.epub", False),
    ("/cwa-book-ingest/__MACOSX/book.epub", False),
])
def test_nas_metadata_is_never_ingested(path, ok):
    """#431: Synology @eaDir copies and sidecars are not books."""
    assert ij.is_supported(path) is ok


def test_zipped_fb2_is_ingested():
    """#59: book.fb2.zip is picked up (the processor stores it as .fbz)."""
    assert ij.is_supported("/cwa-book-ingest/Книга.fb2.zip")
    assert not ij.is_supported("/cwa-book-ingest/archive.zip")


@pytest.mark.parametrize("name", ["._Dune.epub", ".DS_Store", "sub/._Dune.pdf"])
def test_macos_metadata_never_reaches_the_worker(tmp_path, name):
    """#1242: the worker path filters AppleDouble files too (the soak rig imported one)."""
    junk = _book(tmp_path, name, age=10)
    book = _book(tmp_path, "Dune.epub", age=5)
    assert not ij.is_supported(junk)
    assert ij.existing_files(str(tmp_path)) == [book]
    assert ij.is_supported(str(tmp_path / "._hidden author" / "Dune.epub"))


# ── files the web app wrote itself ("ready": no size check) ───────────────
def test_ready_upload_merges_into_the_watchers_queued_job(env):
    store = JobStore(env.db)
    path = _book(env.ingest, "up.epub")
    watcher_job = ij.Submitter(store).submit(path)          # the watcher saw the rename first
    jid = store.enqueue_or_merge(ij.INGEST_KIND, {"path": path, "source": "upload", "ready": True},
                                 dedupe_key=f"ingest:{path}", lane="writer")
    assert jid == watcher_job
    assert store.get(jid).payload == {"path": path, "source": "upload", "ready": True}
    assert len(store.list(kind=ij.INGEST_KIND)) == 1
    assert ij.Submitter(store).submit(path) == jid           # a later event folds in too
    store.close()


def test_ready_upload_skips_the_size_check(env, monkeypatch):
    path = _book(env.ingest, "up.epub")
    waited = []
    monkeypatch.setattr(ij, "wait_for_stable_file", lambda p, ctx=None, source="watch": waited.append(p) or True)
    monkeypatch.setattr(ij.cwa_ingest_batch, "enabled", lambda: False)
    monkeypatch.setattr(ij, "_process_one", lambda ctx, p: {"imported": p})
    assert ij.ingest_file(None, {"path": path, "ready": True}) == {"imported": path}
    assert waited == []
    ij.ingest_file(None, {"path": path})
    assert waited == [path]


def test_web_queue_matches_the_ingest_job_settings():
    src = (ROOT / "cps" / "services" / "ingest_queue.py").read_text()
    assert f'INGEST_KIND = "{ij.INGEST_KIND}"' in src
    assert f"INGEST_MAX_ATTEMPTS = {ij.BUSY_MAX_ATTEMPTS}" in src
    assert f'LANE = "{cwa_jobs.LANE_WRITER}"' in src
    assert 'f"ingest:{path}"' in src and 'dedupe_key=f"ingest:{path}"' in Path(ij.__file__).read_text()
