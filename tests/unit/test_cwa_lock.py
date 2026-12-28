"""scripts/cwa_lock.py: single-instance locks that a killed holder cannot leave behind."""

import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"

_CHILD = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, sys.argv[1])
    import cwa_lock
    ok = cwa_lock.acquire(sys.argv[2])
    print("got" if ok else "busy", flush=True)
    if ok and len(sys.argv) > 3:
        time.sleep(600)
""")


def _child(tmp_path, name, hold=False):
    env = dict(os.environ, TMPDIR=str(tmp_path))
    args = [sys.executable, "-c", _CHILD, str(SCRIPTS), name] + (["hold"] if hold else [])
    return subprocess.Popen(args, stdout=subprocess.PIPE, text=True, env=env)


def _try(tmp_path, name):
    p = _child(tmp_path, name)
    out = p.stdout.readline().strip()
    p.wait(timeout=30)
    return out


def test_second_process_is_refused_while_first_lives(tmp_path):
    holder = _child(tmp_path, "svc", hold=True)
    try:
        assert holder.stdout.readline().strip() == "got"
        assert _try(tmp_path, "svc") == "busy"
        assert _try(tmp_path, "other") == "got"      # names are independent
    finally:
        holder.kill()
        holder.wait()


@pytest.mark.parametrize("sig", [signal.SIGKILL, signal.SIGTERM])
def test_killed_holder_leaves_no_lock(tmp_path, sig):
    holder = _child(tmp_path, "svc", hold=True)
    assert holder.stdout.readline().strip() == "got"
    holder.send_signal(sig)
    holder.wait()
    assert (tmp_path / "svc.lock").exists()            # the file stays...
    assert _try(tmp_path, "svc") == "got"              # ...but means nothing


def test_leftover_file_from_old_scheme_does_not_block(tmp_path):
    (tmp_path / "svc.lock").touch()
    assert _try(tmp_path, "svc") == "got"


def test_holder_writes_its_pid(tmp_path):
    holder = _child(tmp_path, "svc", hold=True)
    try:
        assert holder.stdout.readline().strip() == "got"
        assert (tmp_path / "svc.lock").read_text() == str(holder.pid)
    finally:
        holder.kill()
        holder.wait()


def test_in_process_acquire_release_and_is_held(tmp_path, monkeypatch):
    sys.path.insert(0, str(SCRIPTS))
    import cwa_lock
    monkeypatch.setattr(cwa_lock, "lock_path", lambda name: str(tmp_path / f"{name}.lock"))
    assert not cwa_lock.is_held("svc")
    assert cwa_lock.acquire("svc")
    assert cwa_lock.acquire("svc")                     # re-entrant within a process
    assert cwa_lock.is_held("svc")
    cwa_lock.release("svc")
    assert not cwa_lock.is_held("svc")


def test_spawned_tool_does_not_inherit_the_lock(tmp_path):
    """A tool the holder started (e.g. ebook-convert) must not keep the lock alive."""
    code = textwrap.dedent("""
        import subprocess, sys, time
        sys.path.insert(0, sys.argv[1])
        import cwa_lock
        assert cwa_lock.acquire("svc")
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], close_fds=False)
        print(p.pid, flush=True)
        time.sleep(600)
    """)
    env = dict(os.environ, TMPDIR=str(tmp_path))
    holder = subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS)], stdout=subprocess.PIPE, text=True, env=env)
    grandchild = int(holder.stdout.readline())
    try:
        holder.kill()
        holder.wait()
        assert _try(tmp_path, "svc") == "got"
    finally:
        os.kill(grandchild, signal.SIGKILL)
