# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cwa-supervisor: the container's process manager, in place of s6-overlay.

tini is PID 1 and reaps orphans; this process runs under it as root and:

  1. reads FILE__NAME secrets into the environment and applies UMASK
  2. runs the start-up steps once, as root: cwa-user-setup, then
     scripts/cwa_init.py (cwa-init, calibre-binaries-setup, cwa-auto-library and
     the root part of cwa-process-recovery; CWA_INIT_SCRIPTS=bash runs the old
     s6 scripts instead, for one release)
  3. starts the web app as the app user, waits for its port, then starts the
     job worker (ingest, tasks, automation) as the app user
  4. restarts either one when it exits, with back-off (1 s doubling to 30 s,
     reset after a minute of uptime)
  5. probes the web app's /health/live like the s6 cwa-web-watchdog did (same
     settings: CWA_WATCHDOG, _INTERVAL, _TIMEOUT, _FAILURES, _GRACE); after the
     misses it sends SIGUSR1 (stack dump in the log) and then SIGKILL, and the
     restart above brings it back.
  6. on SIGTERM/SIGINT stops both (SIGTERM to each process group, SIGKILL after
     CWA_STOP_TIMEOUT seconds) and exits 0

CWA_INIT=s6 in the entrypoint brings back s6-overlay for one release.
Stdlib only: it must start even when the app's own dependencies are broken.
"""

import logging
import os
import pwd
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from cwa_paths import paths

log = logging.getLogger("cwa-supervisor")

APP_DIR = paths.APP_DIR
S6_DIR = os.environ.get("CWA_S6_DIR", "/etc/s6-overlay/s6-rc.d")
APP_USER = os.environ.get("CWA_APP_USER", "abc")

BACKOFF_START = 1.0
BACKOFF_MAX = 30.0
HEALTHY_AFTER = 60.0


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _truthy(value: Optional[str], default: bool = True) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


# ── environment ───────────────────────────────────────────────────────────
def load_file_secrets(env: Dict[str, str]) -> List[str]:
    """FILE__X=/run/secrets/x -> X=<file contents> (trailing newline dropped)."""
    loaded = []
    for key in sorted(k for k in env if k.startswith("FILE__")):
        name, path = key[len("FILE__"):], env[key]
        if not name:
            continue
        try:
            with open(path) as f:
                env[name] = f.read().rstrip("\n")
            loaded.append(name)
        except OSError:
            log.warning("cannot read secret file %s for FILE__%s", path, name)
    return loaded


def apply_umask(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    value = value.strip()
    if len(value) not in (3, 4) or any(c not in "01234567" for c in value):
        log.warning("ignoring invalid UMASK %r", value)
        return None
    mask = int(value, 8)
    os.umask(mask)
    return mask


# ── programs ──────────────────────────────────────────────────────────────
@dataclass
class Program:
    name: str
    argv: List[str]
    as_app_user: bool = True
    cwd: Optional[str] = None
    env: Dict[str, str] = field(default_factory=dict)
    proc: Optional[subprocess.Popen] = None
    started_at: float = 0.0
    restarts: int = 0
    next_start: float = 0.0
    backoff: float = BACKOFF_START


class AppUser:
    def __init__(self, name: str):
        self.name = name
        self.lookup()

    def lookup(self) -> None:
        """Read the user's ids. Called again after cwa-user-setup, which moves
        the user to PUID/PGID: ids read before that are the image's 911."""
        self.uid = self.gid = None
        self.home = None
        if os.getuid() != 0:
            return  # tests and non-root runs: keep the current user
        try:
            pw = pwd.getpwnam(self.name)
        except KeyError:
            log.warning("user %s not found; programs run as root", self.name)
            return
        self.uid, self.gid, self.home = pw.pw_uid, pw.pw_gid, pw.pw_dir

    def preexec(self) -> Optional[Callable[[], None]]:
        if self.uid is None:
            return None
        uid, gid, name = self.uid, self.gid, self.name

        def drop() -> None:
            os.initgroups(name, gid)
            os.setgid(gid)
            os.setuid(uid)
        return drop


def wait_for_port(port: int, timeout: float, stop: threading.Event, host: str = "127.0.0.1") -> bool:
    end = time.monotonic() + timeout
    while not stop.is_set() and time.monotonic() < end:
        for family, addr in ((socket.AF_INET, host), (socket.AF_INET6, "::1")):
            try:
                with socket.socket(family, socket.SOCK_STREAM) as s:
                    s.settimeout(1.0)
                    s.connect((addr, port))
                    return True
            except OSError:
                pass
        stop.wait(0.5)
    return False


def probe(port: int, timeout: float, schemes=("http", "https")) -> Optional[str]:
    """The scheme that got an answer from /health/live, or None.

    Any HTTP status counts as alive, as in the s6 cwa-web-watchdog: a 500 still
    proves the server answers. A stuck web worker exits by itself and gunicorn
    replaces it; this is for the whole server not answering. https is tried for
    TLS-only setups (certificate not checked: it is our own process)."""
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    for scheme in schemes:
        url = f"{scheme}://127.0.0.1:{port}/health/live"
        try:
            with urllib.request.urlopen(url, timeout=timeout, context=ctx if scheme == "https" else None):
                return scheme
        except urllib.error.HTTPError:
            return scheme
        except Exception:
            continue
    return None


class Supervisor:
    def __init__(self, oneshots: List[Program], web: Program, others: List[Program], *,
                 port: int, user: Optional[AppUser] = None):
        self.oneshots = oneshots
        self.web = web
        self.others = others
        self.port = port
        self.user = user or AppUser(APP_USER)
        self.stop_event = threading.Event()
        self.stop_timeout = _env_float("CWA_STOP_TIMEOUT", 8.0)
        self.ready_timeout = _env_float("CWA_WEB_READY_TIMEOUT", 300.0)
        self.watchdog_on = _truthy(os.environ.get("CWA_WATCHDOG"))
        self.watchdog_interval = _env_float("CWA_WATCHDOG_INTERVAL", 30.0)
        self.watchdog_timeout = _env_float("CWA_WATCHDOG_TIMEOUT", 10.0)
        self.watchdog_misses = int(_env_float("CWA_WATCHDOG_FAILURES", 6))
        self.watchdog_grace = _env_float("CWA_WATCHDOG_GRACE", 180.0)
        self.watchdog_kills = 0

    # programs
    def _spawn(self, prog: Program) -> None:
        env = dict(os.environ)
        env.update(prog.env)
        if prog.as_app_user and self.user.home:
            env.setdefault("HOME", self.user.home)
        preexec = self.user.preexec() if prog.as_app_user else None
        log.info("starting %s", prog.name)
        try:
            prog.proc = subprocess.Popen(prog.argv, cwd=prog.cwd, env=env, preexec_fn=preexec,
                                         start_new_session=True)
        except OSError as e:
            log.error("cannot start %s: %s", prog.name, e)
            prog.proc = None
            self._schedule_restart(prog, time.monotonic())
            return
        prog.started_at = time.monotonic()

    def _schedule_restart(self, prog: Program, now: float) -> None:
        if now - prog.started_at >= HEALTHY_AFTER:
            prog.backoff = BACKOFF_START
        prog.next_start = now + prog.backoff
        prog.backoff = min(BACKOFF_MAX, prog.backoff * 2)
        prog.restarts += 1

    def run_oneshot(self, prog: Program) -> int:
        if self.stop_event.is_set():
            return -1
        self._spawn(prog)
        if prog.proc is None:
            return -1
        while True:
            try:
                code = prog.proc.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if self.stop_event.is_set():
                    self._stop_group(prog)
                    return -1
        if code != 0:
            log.warning("%s exited with %s; carrying on", prog.name, code)
        prog.proc = None
        return code

    def _signal_group(self, prog: Program, sig: int) -> None:
        proc = prog.proc
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:
            proc.send_signal(sig)

    def _stop_group(self, prog: Program) -> None:
        if prog.proc is None:
            return
        self._signal_group(prog, signal.SIGTERM)
        try:
            prog.proc.wait(timeout=self.stop_timeout)
        except subprocess.TimeoutExpired:
            log.warning("%s did not stop in %.0f s; killing it", prog.name, self.stop_timeout)
            self._signal_group(prog, signal.SIGKILL)
            prog.proc.wait()
        # what the leader left behind in its group (tools mid-run)
        try:
            os.killpg(prog.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    # watchdog
    def _watchdog(self) -> None:
        misses = 0
        schemes = ("http", "https")
        while not self.stop_event.wait(self.watchdog_interval):
            web = self.web
            if web.proc is None or web.proc.poll() is not None:
                misses = 0
                continue
            if time.monotonic() - web.started_at < self.watchdog_grace:
                continue
            answered = probe(self.port, self.watchdog_timeout, schemes)
            if answered:
                schemes = (answered,)
                misses = 0
                continue
            misses += 1
            log.warning("web app missed health probe %d/%d", misses, self.watchdog_misses)
            if misses >= self.watchdog_misses:
                log.error("web app is not answering; dumping stacks and restarting it")
                self.watchdog_kills += 1
                self._signal_group(web, signal.SIGUSR1)
                self.stop_event.wait(2.0)
                self._signal_group(web, signal.SIGKILL)
                misses = 0

    # main loop
    def request_stop(self, *_args) -> None:
        if not self.stop_event.is_set():
            log.info("stop requested")
        self.stop_event.set()

    def run(self) -> int:
        for prog in self.oneshots:
            self.run_oneshot(prog)
        if self.stop_event.is_set():
            return 0
        self.user.lookup()
        if self.user.uid is not None:
            log.info("running programs as %s (uid %s, gid %s)", self.user.name, self.user.uid, self.user.gid)
        self._spawn(self.web)
        if not wait_for_port(self.port, self.ready_timeout, self.stop_event):
            if not self.stop_event.is_set():
                log.warning("web app not listening on %d after %.0f s; starting the rest anyway",
                            self.port, self.ready_timeout)
        long_running = [self.web] + self.others
        for prog in self.others:
            if not self.stop_event.is_set():
                self._spawn(prog)
        if self.watchdog_on:
            threading.Thread(target=self._watchdog, name="watchdog", daemon=True).start()
        while not self.stop_event.wait(0.5):
            now = time.monotonic()
            for prog in long_running:
                if prog.proc is not None:
                    code = prog.proc.poll()
                    if code is None:
                        continue
                    # tools it started in its own group must not outlive it
                    try:
                        os.killpg(prog.proc.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
                    prog.proc = None
                    self._schedule_restart(prog, now)
                    log.warning("%s exited with %s; restarting in %.0f s", prog.name, code,
                                prog.next_start - now)
                elif now >= prog.next_start:
                    self._spawn(prog)
        # stop the worker first so it is not left without the web app's schema, then the web app
        for prog in reversed(long_running):
            self._stop_group(prog)
        return 0


# ── the container's plan ──────────────────────────────────────────────────
def _s6_step(name: str, as_app_user: bool = False) -> Program:
    return Program(name, ["bash", os.path.join(S6_DIR, name, "run")], as_app_user=as_app_user)


def container_plan() -> Supervisor:
    python = sys.executable or "python3"
    legacy = os.environ.get("CWA_AUTOMATION", "worker").strip().lower() == "legacy"
    oneshots = [Program("cwa-user-setup", ["/usr/local/bin/cwa-user-setup"], as_app_user=False)]
    if os.environ.get("CWA_INIT_SCRIPTS", "python").strip().lower() == "bash":
        # the s6 bash versions, for one release, in case the port misses something
        oneshots += [_s6_step(n) for n in ("cwa-init", "calibre-binaries-setup", "cwa-auto-library",
                                           "cwa-process-recovery")]
    else:
        # cwa-init, calibre-binaries-setup, cwa-auto-library and the root part of
        # cwa-process-recovery, ported (scripts/cwa_init.py)
        oneshots.append(Program("cwa-init", [python, os.path.join(APP_DIR, "scripts", "cwa_init.py")],
                                as_app_user=False, cwd=APP_DIR))
    web = Program("web", [python, os.path.join(APP_DIR, "cps.py")], cwd=APP_DIR,
                  env={"CALIBRE_DBPATH": paths.config_dir()})
    # The ingest-service script picks the worker (or the legacy bash watcher) and its handlers.
    others = [Program("worker", ["bash", os.path.join(S6_DIR, "cwa-ingest-service", "run")])]
    if legacy:
        others += [_s6_step("metadata-change-detector"), _s6_step("cwa-auto-zipper")]
        # a oneshot that s6 ran once the web app was up; idle afterwards so it isn't restarted
        backfill = os.path.join(S6_DIR, "cwa-checksum-backfill", "run")
        others.append(Program("cwa-checksum-backfill",
                              ["bash", "-c", f'bash "{backfill}"; exec sleep infinity'], as_app_user=False))
    return Supervisor(oneshots, web, others, port=web_port())


def web_port() -> int:
    try:
        return int(os.environ.get("CWA_PORT_OVERRIDE") or 8083)
    except ValueError:
        return 8083


# ── a pip install's plan (cwa run) ───────────────────────────────────────
def host_plan(init: List[str], web: List[str], worker: List[str], *, app_dir: str,
              scripts_dir: str) -> Supervisor:
    """Same restarts and watchdog as the image, without users or s6: every
    program runs as whoever started ``cwa run`` (systemd's User=)."""
    return Supervisor([Program("cwa-init", init, as_app_user=False, cwd=app_dir)],
                      Program("web", web, as_app_user=False, cwd=app_dir),
                      [Program("worker", worker, as_app_user=False, cwd=scripts_dir)],
                      port=web_port())


def serve(sup: Supervisor) -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="[cwa-supervisor] %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, sup.request_stop)
    signal.signal(signal.SIGINT, sup.request_stop)
    signal.signal(signal.SIGHUP, sup.request_stop)
    return sup.run()


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="[cwa-supervisor] %(levelname)s %(message)s")
    loaded = load_file_secrets(os.environ)
    for name in loaded:
        log.info("%s set from FILE__%s", name, name)
    apply_umask(os.environ.get("UMASK"))
    return serve(container_plan())


if __name__ == "__main__":
    sys.exit(main())
