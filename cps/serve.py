# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Run CWA under gunicorn, which supervises uvicorn worker process(es).

cps.py stays the process the container starts and watches: it becomes the gunicorn
arbiter. The arbiter never builds the Flask app (no database, no threads); each worker
builds its own after the fork. Gunicorn restarts a worker that exits, and kills and
replaces one whose event loop stops answering for CWA_WORKER_TIMEOUT seconds, after a
SIGABRT that makes faulthandler print every thread's stack.

Settings (environment):
  CWA_WEB_WORKERS     worker processes (default min(4, usable cores), services/web_workers.py;
                      set 1 for the old single process). With more, one worker runs the
                      scheduled tasks (services/scheduler_leader.py), settings saves and
                      reconnects reach the others (services/generation.py) and rate
                      limits are counted in a shared file (services/limiter_storage.py)
  CWA_WEB_THREADS     Flask threads per worker (default 32, cps/asgi.py)
  CWA_WORKER_TIMEOUT  seconds without a heartbeat before a worker is replaced (default 120)
  CWA_BIND            listen address, default 0.0.0.0:<port> plus [::]:<port> when IPv6 works
  CWA_SERVER=gevent   use the old single-thread gevent server instead
"""

import faulthandler
import contextlib
import os
import signal
import socket
import sqlite3
import sys

from gunicorn.app.base import BaseApplication
from uvicorn_worker import UvicornWorker

from . import constants
from .cli import CliParameter


class CWAUvicornWorker(UvicornWorker):
    # ProxyFix in the Flask app already handles X-Forwarded-*; letting uvicorn rewrite the
    # client address too would apply the headers twice.
    CONFIG_KWARGS = {"loop": "auto", "http": "auto", "proxy_headers": False,
                     "lifespan": "off", "access_log": False, "server_header": False}

    def init_process(self):
        # gunicorn's base worker exits when its parent changes, but only from its own run
        # loop, which the uvicorn worker replaces. Without this an arbiter killed with -9
        # leaves the worker running unsupervised on the port, and every restart of cps.py
        # fails with "Connection in use". The kernel sends SIGTERM when the arbiter dies;
        # callback_notify below is the fallback where prctl is unavailable.
        _die_with_parent(self.ppid)
        if self.cfg.workers > 1 and self.cfg.reuse_port:
            self.sockets = list(self.sockets) + _own_listeners(self.sockets, self.log)
        super().init_process()

    async def callback_notify(self):
        if os.getppid() != self.ppid:
            self.log.warning("Arbiter %s is gone; worker %s shutting down", self.ppid, os.getpid())
            self.alive = False
            os.kill(os.getpid(), signal.SIGTERM)  # uvicorn's graceful shutdown
            return
        if self._exit_if_stuck():
            return
        self.notify()

    def _exit_if_stuck(self):
        """Every Flask thread has been busy for CWA_STUCK_SECONDS: dump the stacks and
        exit so the arbiter starts a fresh worker. The other workers keep serving."""
        in_flight = getattr(getattr(getattr(self, "wsgi", None), "state", None), "in_flight", None)
        if in_flight is None:
            return False
        from .asgi import stuck_state
        state = stuck_state(in_flight)
        if not state:
            return False
        self.log.error("Worker %s is stuck (%s of %s threads busy, oldest request %.0f s); "
                       "dumping stacks and exiting so a fresh worker takes over",
                       os.getpid(), state["busy"], state["threads"], state["oldest_seconds"])
        try:
            faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
            sys.stderr.flush()
        except Exception:
            pass
        # Not a graceful shutdown: the stuck threads would hold it until the arbiter's
        # graceful timeout. Exit code 1 (3 and 4 would make the arbiter stop).
        os._exit(1)
        return True  # only reached in tests, where os._exit is replaced

    def init_signals(self):
        super().init_signals()
        # Replace gunicorn's log-reopen handler and the default SIGABRT action with stack
        # dumps. SIGUSR1: the web watchdog's (or a human's) request. SIGABRT: sent by the
        # arbiter just before it kills a worker that stopped answering.
        faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)
        faulthandler.enable(file=sys.stderr, all_threads=True)


def _own_listeners(shared, log=None):
    """A listening socket of this worker's own on each shared address (SO_REUSEPORT).

    All workers accept from the arbiter's socket, and a worker accepts on its event loop,
    which stays free while its Flask threads are busy, so one worker ended up with every
    connection (soak: one of three workers at 110% CPU, two idle). The kernel spreads new
    connections evenly over the sockets of a SO_REUSEPORT group, so with a socket per
    worker each one gets its share. The arbiter's socket stays in the group, so workers
    keep accepting from it too, or its share would never be answered.
    """
    own = []
    if not hasattr(socket, "SO_REUSEPORT"):
        return own
    for listener in shared:
        try:
            if listener.type != socket.SOCK_STREAM or listener.family not in (socket.AF_INET, socket.AF_INET6):
                continue
            sock = socket.socket(listener.family, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            if listener.family == socket.AF_INET6:
                v6only = listener.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY)
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, v6only)
            sock.bind(listener.getsockname())
            sock.listen(2048)
            sock.setblocking(False)
            own.append(sock)
        except OSError as exc:
            try:
                sock.close()
            except Exception:
                pass
            if log:
                log.warning("Worker %s: no own listener on %s (%s); sharing the arbiter's",
                            os.getpid(), listener.getsockname(), exc)
    return own


def _die_with_parent(parent_pid):
    """Ask Linux to SIGTERM this process when its parent exits (PR_SET_PDEATHSIG)."""
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        PR_SET_PDEATHSIG = 1
        libc.prctl(PR_SET_PDEATHSIG, signal.SIGTERM, 0, 0, 0)
    except (OSError, AttributeError):
        return False
    # The parent may have died between fork and prctl.
    if os.getppid() != parent_pid:
        os.kill(os.getpid(), signal.SIGTERM)
    return True


def _ipv6_available():
    if not socket.has_ipv6:
        return False
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
            s.bind(("::1", 0))
        return True
    except OSError:
        return False


def _dual_stack():
    """True when an IPv6 wildcard socket also accepts IPv4 (Linux default, Docker)."""
    try:
        with open("/proc/sys/net/ipv6/bindv6only") as f:
            return f.read().strip() == "0"
    except OSError:
        return False


def _default_bind(port):
    # A dual-stack [::] socket already takes IPv4; binding 0.0.0.0 next to it fails with
    # "Connection in use". Only where [::] is IPv6-only do both get bound.
    if not _ipv6_available():
        return [f"0.0.0.0:{port}"]
    if _dual_stack():
        return [f"[::]:{port}"]
    return [f"0.0.0.0:{port}", f"[::]:{port}"]


def _tls_paths(settings_path, cli):
    """Certificate and key, as the old server picked them: CLI flags first, then app.db."""
    if cli.certfilepath == "":
        return None, None
    cert, key = cli.certfilepath, cli.keyfilepath
    if not (cert and key) and settings_path and os.path.exists(settings_path):
        try:
            con = sqlite3.connect(f"file:{settings_path}?mode=ro", uri=True)
            try:
                row = con.execute("SELECT config_certfile, config_keyfile FROM settings LIMIT 1").fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            row = None
        if row:
            cert, key = cert or row[0], key or row[1]
    if not (cert and key and os.path.isfile(cert) and os.path.isfile(key)):
        return None, None
    problem = tls_problem(cert, key)
    if problem:     # no worker would start, and nobody could open the settings to correct it
        print(f"Not using HTTPS: {cert} and {key} can't be used together: {problem}", file=sys.stderr, flush=True)
        return None, None
    return cert, key


def tls_problem(cert, key):
    """Why the server can't use this certificate and key, or None."""
    import ssl
    try:
        # An encrypted key would otherwise ask for its password on the terminal.
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password=lambda: "")
    except (OSError, ValueError) as ex:
        return str(ex)
    return None


# Do not install setproctitle: gunicorn would rename the processes, and the web watchdog
# finds cps.py by its command line.


class CWAApplication(BaseApplication):
    def __init__(self, options):
        self.options = options
        self.loaded = False
        super().__init__()

    def load_config(self):
        if self.loaded:     # a restart (SIGHUP) also picks up a new certificate
            self.options = gunicorn_options()
        self.loaded = True
        for key, value in self.options.items():
            self.cfg.set(key, value)
        # Gunicorn 24+ opens a control socket under $HOME by default. In the container HOME is
        # /root while the app runs as abc, so it only logs "Permission denied" on every boot.
        if "control_socket_disable" in self.cfg.settings:
            self.cfg.set("control_socket_disable", True)

    def load(self):
        # Each worker builds the app itself (no preload). Building it creates and migrates
        # app.db and cwa.db on a first boot; two workers doing that at once failed with
        # "table user already exists". So workers build it one at a time.
        from .asgi import create_asgi_app
        with _boot_lock():
            return create_asgi_app()


@contextlib.contextmanager
def _boot_lock():
    import fcntl
    from .services import generation
    fd = os.open(os.path.join(generation.shared_dir(), ".cwa-web-boot.lock"), os.O_RDWR | os.O_CREAT, 0o666)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def gunicorn_options(argv=None):
    saved = sys.argv
    if argv is not None:
        sys.argv = argv
    try:
        cli = CliParameter()
        cli.init()
    finally:
        sys.argv = saved
    port = constants.DEFAULT_PORT
    if os.environ.get("CWA_BIND"):
        bind = [b.strip() for b in os.environ["CWA_BIND"].split(",") if b.strip()]
    elif cli.ip_address:
        host = f"[{cli.ip_address}]" if ":" in cli.ip_address else cli.ip_address
        bind = [f"{host}:{port}"]
    else:
        bind = _default_bind(port)
    from .services import web_workers
    workers = web_workers.count()
    options = {
        "bind": bind,
        "workers": workers,
        "worker_class": "cps.serve.CWAUvicornWorker",
        "timeout": int(os.environ.get("CWA_WORKER_TIMEOUT", "120")),
        "graceful_timeout": 30,
        "keepalive": 5,
        "preload_app": False,
        # Lets each worker add a listener of its own on the same port (_own_listeners).
        "reuse_port": workers > 1,
        "accesslog": None,
        "errorlog": "-",
        "loglevel": os.environ.get("CWA_GUNICORN_LOGLEVEL", "info"),
    }
    cert, key = _tls_paths(cli.settings_path, cli)
    if cert:
        options.update(certfile=cert, keyfile=key)
    return options


def run():
    """Start gunicorn in this process. Returns its exit code."""
    os.environ["CWA_SERVER_MANAGED"] = "gunicorn"
    options = gunicorn_options()
    # Exported so every worker, and the modules that ask (rate limits, keep-alive cap),
    # see the number the arbiter chose.
    os.environ["CWA_WEB_WORKERS"] = str(options["workers"])
    try:
        CWAApplication(options).run()
    except SystemExit as exc:
        return exc.code or 0
    return 0
