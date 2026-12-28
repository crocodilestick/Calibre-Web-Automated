# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cwa-supervisor (the s6 replacement): start-up order, restarts with
back-off, the health watchdog, clean stop, FILE__ secrets and UMASK."""

import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_supervisor as cs  # noqa: E402

pytestmark = pytest.mark.unit

FAKE_WEB = ROOT / "tests" / "fixtures" / "supervisor_fake_web.py"


def _wait_for(pred, timeout=15.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return False


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie waiting for tini (here: nobody) counts as gone
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


@pytest.fixture
def rig(tmp_path, monkeypatch):
    log = tmp_path / "events.log"
    log.touch()
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("CWA_STOP_TIMEOUT", "3")
    monkeypatch.setenv("CWA_WEB_READY_TIMEOUT", "15")
    monkeypatch.setenv("CWA_WATCHDOG", "false")
    port = _free_port()

    def sh(name, script):
        return cs.Program(name, ["sh", "-c", script], as_app_user=False)

    def make(oneshots=(), others=()):
        web = cs.Program("web", [sys.executable, str(FAKE_WEB), str(port)], as_app_user=False)
        sup = cs.Supervisor(list(oneshots), web, list(others), port=port, user=cs.AppUser("nobody-here"))
        t = threading.Thread(target=sup.run, daemon=True)
        t.start()
        return sup, t

    def events():
        return log.read_text().splitlines()

    yield type("Rig", (), {"log": log, "port": port, "sh": staticmethod(sh), "make": staticmethod(make),
                           "events": staticmethod(events), "tmp": tmp_path})


def _stop(sup, t):
    sup.request_stop()
    t.join(timeout=20)
    assert not t.is_alive(), "supervisor did not stop"


def test_oneshots_run_in_order_before_the_web_app_and_worker_after_it(rig):
    log = rig.log
    oneshots = [rig.sh(f"step{i}", f'echo "oneshot {i}" >> "{log}"') for i in range(3)]
    oneshots.insert(1, rig.sh("broken", f'echo "oneshot broken" >> "{log}"; exit 3'))
    worker = rig.sh("worker", f'echo "worker" >> "{log}"; exec sleep 300')
    sup, t = rig.make(oneshots, [worker])
    try:
        assert _wait_for(lambda: "worker" in rig.events())
    finally:
        _stop(sup, t)
    ev = [e.split()[0] + (" " + e.split()[1] if e.startswith("oneshot") else "") for e in rig.events()
          if not e.startswith("grandchild")]
    # a failing step does not stop the start; the worker waits for the web app's port
    assert ev == ["oneshot 0", "oneshot broken", "oneshot 1", "oneshot 2", "web", "worker"]


def test_a_crashing_program_is_restarted_with_back_off(rig):
    worker = rig.sh("worker", f'echo "worker $(date +%s.%N)" >> "{rig.log}"; exit 1')
    sup, t = rig.make(others=[worker])
    try:
        assert _wait_for(lambda: sum(e.startswith("worker") for e in rig.events()) >= 3, 15)
    finally:
        _stop(sup, t)
    times = [float(e.split()[1]) for e in rig.events() if e.startswith("worker")]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert gaps[0] >= 0.9 and gaps[1] >= 1.9, gaps   # 1 s, then 2 s


def test_stop_ends_every_program_and_its_tools(rig):
    worker = rig.sh("worker", f'sleep 300 & echo "tool $!" >> "{rig.log}"; wait')
    sup, t = rig.make(others=[worker])
    try:
        assert _wait_for(lambda: any(e.startswith("tool") for e in rig.events()))
    finally:
        _stop(sup, t)
    pids = [int(e.split()[1]) for e in rig.events() if e.split()[0] in ("web", "grandchild", "tool")]
    assert len(pids) == 3
    assert _wait_for(lambda: not any(_alive(p) for p in pids), 5), [p for p in pids if _alive(p)]


def test_watchdog_restarts_a_web_app_that_stops_answering(rig, monkeypatch):
    monkeypatch.setenv("CWA_WATCHDOG", "true")
    monkeypatch.setenv("CWA_WATCHDOG_INTERVAL", "0.2")
    monkeypatch.setenv("CWA_WATCHDOG_FAILURES", "2")
    monkeypatch.setenv("CWA_WATCHDOG_TIMEOUT", "0.3")
    monkeypatch.setenv("CWA_WATCHDOG_GRACE", "0")
    monkeypatch.setenv("FAKE_HANG", "1")
    sup, t = rig.make()
    try:
        assert _wait_for(lambda: sum(e.startswith("web") for e in rig.events()) >= 2, 20)
        first = int(next(e for e in rig.events() if e.startswith("web")).split()[1])
        assert not _alive(first)
        assert sup.watchdog_kills >= 1
    finally:
        _stop(sup, t)


@pytest.mark.parametrize("status", ["200", "503"])
def test_watchdog_leaves_an_answering_web_app_alone(rig, monkeypatch, status):
    # any answer counts, as in the s6 watchdog: a stuck web worker exits by itself
    monkeypatch.setenv("FAKE_HEALTH_STATUS", status)
    monkeypatch.setenv("CWA_WATCHDOG", "true")
    monkeypatch.setenv("CWA_WATCHDOG_INTERVAL", "0.2")
    monkeypatch.setenv("CWA_WATCHDOG_FAILURES", "2")
    monkeypatch.setenv("CWA_WATCHDOG_GRACE", "0")
    sup, t = rig.make()
    try:
        assert _wait_for(lambda: any(e.startswith("web") for e in rig.events()))
        time.sleep(1.5)
        assert sum(e.startswith("web") for e in rig.events()) == 1
        assert sup.watchdog_kills == 0
    finally:
        _stop(sup, t)


def test_file_secrets_become_env_vars(tmp_path):
    secret = tmp_path / "pw"
    secret.write_text("hunter2\n")
    env = {"FILE__CWA_PASSWORD": str(secret), "FILE__MISSING": str(tmp_path / "nope"), "OTHER": "x"}
    assert cs.load_file_secrets(env) == ["CWA_PASSWORD"]
    assert env["CWA_PASSWORD"] == "hunter2"
    assert "MISSING" not in env


def test_umask_is_validated():
    old = os.umask(0o022)
    try:
        assert cs.apply_umask("002") == 0o002
        assert os.umask(0o022) == 0o002
        assert cs.apply_umask("999") is None
        assert cs.apply_umask("") is None
    finally:
        os.umask(old)


def test_container_plan_matches_the_s6_order(monkeypatch):
    monkeypatch.delenv("CWA_AUTOMATION", raising=False)
    monkeypatch.delenv("CWA_INIT_SCRIPTS", raising=False)
    sup = cs.container_plan()
    assert [p.name for p in sup.oneshots] == ["cwa-user-setup", "cwa-init"]
    assert sup.oneshots[1].argv[-1].endswith("scripts/cwa_init.py")
    assert os.path.exists(sup.oneshots[1].argv[-1])
    assert not any(p.as_app_user for p in sup.oneshots)
    assert sup.web.as_app_user and sup.web.argv[-1].endswith("cps.py")
    assert [p.name for p in sup.others] == ["worker"] and sup.others[0].as_app_user
    for p in sup.others:
        script = p.argv[1].replace(cs.S6_DIR, str(ROOT / "root/etc/s6-overlay/s6-rc.d"))
        assert os.path.exists(script), script
    monkeypatch.setenv("CWA_INIT_SCRIPTS", "bash")
    sup = cs.container_plan()
    assert [p.name for p in sup.oneshots] == ["cwa-user-setup", "cwa-init", "calibre-binaries-setup",
                                              "cwa-auto-library", "cwa-process-recovery"]
    for p in sup.oneshots[1:]:
        script = p.argv[1].replace(cs.S6_DIR, str(ROOT / "root/etc/s6-overlay/s6-rc.d"))
        assert os.path.exists(script), script
    monkeypatch.delenv("CWA_INIT_SCRIPTS")
    monkeypatch.setenv("CWA_AUTOMATION", "legacy")
    assert [p.name for p in cs.container_plan().others] == ["worker", "metadata-change-detector",
                                                           "cwa-auto-zipper", "cwa-checksum-backfill"]


def test_app_user_is_looked_up_after_the_setup_steps(rig, monkeypatch):
    """cwa-user-setup moves the user to PUID/PGID; ids read before it are the image's
    911, and programs started with them can't write /config."""
    ids = {"uid": 911}
    monkeypatch.setattr(cs.os, "getuid", lambda: 0)
    monkeypatch.setattr(cs.pwd, "getpwnam",
                        lambda name: type("pw", (), {"pw_uid": ids["uid"], "pw_gid": ids["uid"], "pw_dir": "/config"}))
    user = cs.AppUser("abc")
    assert user.uid == 911
    seen = []
    monkeypatch.setattr(cs.AppUser, "preexec", lambda self: seen.append(self.uid) or None)

    setup = rig.sh("cwa-user-setup", "true")
    web = cs.Program("web", [sys.executable, str(FAKE_WEB), str(rig.port)])
    sup = cs.Supervisor([setup], web, [], port=rig.port, user=user)
    orig = sup.run_oneshot

    def run_oneshot(prog):
        code = orig(prog)
        ids["uid"] = 1234   # what cwa-user-setup does
        return code
    sup.run_oneshot = run_oneshot
    t = threading.Thread(target=sup.run, daemon=True)
    t.start()
    try:
        assert _wait_for(lambda: any(e.startswith("web") for e in rig.events()))
    finally:
        _stop(sup, t)
    assert seen and seen[0] == 1234
