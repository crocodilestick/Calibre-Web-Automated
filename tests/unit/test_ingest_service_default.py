"""cwa-ingest-service/run picks the Python worker (with the batched native writer)
by default; CWA_AUTOMATION=legacy keeps the bash watcher for one release."""

import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "root/etc/s6-overlay/s6-rc.d/cwa-ingest-service/run"

# The script drops root via s6-setuidgid; as root (CI containers) run it as nobody.
AS_USER = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups"] if os.geteuid() == 0 else []


@pytest.fixture
def base(tmp_path):
    """A work dir the unprivileged user can enter (pytest's tmp root is 0700 for root)."""
    if not AS_USER:
        yield tmp_path
        return
    d = Path(tempfile.mkdtemp(prefix="cwa-ingest-run-"))
    d.chmod(0o755)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _run(tmp_path, **env):
    app = tmp_path / "app"
    (app / "scripts").mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "python3"
    fake.write_text('#!/bin/sh\necho "python3 $* writer=${CWA_LIBRARY_WRITER} cwd=$(pwd)"\n')
    fake.chmod(0o755)
    full = {"PATH": f"{bindir}:/usr/bin:/bin", "CWA_APP_DIR": str(app), "HOME": str(tmp_path)}
    full.update(env)
    if AS_USER:
        for p in (tmp_path, app, app / "scripts", bindir):
            p.chmod(0o755)
    # bash, not the with-contenv shebang. The legacy branch runs a watcher loop
    # forever, so stop the whole process group after a moment.
    proc = subprocess.Popen([*AS_USER, "bash", str(RUN)], env=full, cwd=tmp_path, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=3)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
    return out


def test_worker_with_native_writer_is_the_default(base):
    out = _run(base)
    assert "STARTING CWA WORKER" in out
    assert "cwa_worker.py --handlers cwa_ingest_jobs,cwa_tasks,cwa_page_count_jobs,cwa_automation_jobs,cwa_metadata_jobs,cwa_story_jobs,cwa_merge_jobs" in out
    assert "writer=native" in out
    assert f"cwd={base / 'app' / 'scripts'}" in out


def test_explicit_cache_writer_is_kept(base):
    out = _run(base, CWA_LIBRARY_WRITER="cache")
    assert "writer=cache" in out


def test_explicit_calibredb_writer_is_kept(base):
    out = _run(base, CWA_LIBRARY_WRITER="calibredb")
    assert "writer=calibredb" in out


def test_legacy_opt_out_skips_the_worker(base):
    out = _run(base, CWA_AUTOMATION="legacy")
    assert "STARTING CWA WORKER" not in out
    assert "cwa_worker.py" not in out
    assert "CWA_AUTOMATION=legacy" in out


@pytest.mark.parametrize("abc_uid, allowed", [("0", True), ("911", False)])
def test_worker_may_run_as_root_only_with_puid_0(base, abc_uid, allowed):
    """With PUID=0 abc is root. The worker refuses root unless told, so without the flag it
    never started and nothing was imported (#1572)."""
    bindir = base / "stubs"
    bindir.mkdir()
    # Already dropped to abc by the time the worker starts, so both answers are abc's uid
    (bindir / "id").write_text(f"#!/bin/sh\necho {abc_uid}\n")
    (bindir / "id").chmod(0o755)
    bindir.chmod(0o755)
    out = _run(base, PATH=f"{bindir}:{base / 'bin'}:/usr/bin:/bin")
    assert "cwa_worker.py" in out
    assert ("--allow-root" in out) is allowed
