# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Tests for the cwa-web-watchdog s6 service.

A hung cps.py keeps its port open and never answers (#1647). The watchdog must dump the
hung process's thread stacks and kill it, and must leave a responsive server alone.
The tests run the real run script against small stand-in servers.
"""

import os
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_SCRIPT = REPO_ROOT / "root/etc/s6-overlay/s6-rc.d/cwa-web-watchdog/run"

needs_tools = pytest.mark.skipif(not (shutil.which("curl") and shutil.which("pgrep")),
                                 reason="needs curl and pgrep")

# Accepts connections and never answers: what a deadlocked cps.py looks like from outside.
HUNG_SERVER = textwrap.dedent('''
    import faulthandler, signal, socket, sys, time
    faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", int(sys.argv[1])))
    server.listen(16)
    held = []
    while True:
        conn, _ = server.accept()
        held.append(conn)   # read nothing, answer nothing
''')

HEALTHY_SERVER = textwrap.dedent('''
    import sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/health/live" else 404)
            self.end_headers()
            self.wfile.write(b"ok")
        def log_message(self, *args):
            pass
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
''')


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(source, port, tmp_path):
    # A unique script path makes the process easy to find with pgrep -f.
    script = tmp_path / f"fake-cps-{uuid.uuid4().hex}.py"
    script.write_text(source)
    stderr = open(tmp_path / "server.err", "w")
    proc = subprocess.Popen([sys.executable, str(script), str(port)], stderr=stderr)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    return proc, str(script)


def _run_watchdog(port, pattern, max_checks, **extra):
    env = dict(os.environ,
               CWA_WATCHDOG_TEST_MODE="1",
               CWA_PORT_OVERRIDE=str(port),
               CWA_WATCHDOG_INTERVAL="1",
               CWA_WATCHDOG_TIMEOUT="1",
               CWA_WATCHDOG_FAILURES="2",
               CWA_WATCHDOG_GRACE="0",
               CWA_WATCHDOG_MAX_CHECKS=str(max_checks),
               CWA_WATCHDOG_PROCESS_PATTERN=pattern,
               **extra)
    return subprocess.run(["bash", str(RUN_SCRIPT)], env=env, capture_output=True,
                          text=True, timeout=60)


@needs_tools
def test_hung_server_gets_a_stack_dump_and_is_killed(tmp_path):
    port = _free_port()
    proc, pattern = _start_server(HUNG_SERVER, port, tmp_path)
    try:
        result = _run_watchdog(port, pattern, max_checks=4)
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == -9, result.stdout
    assert "Printing its thread stacks" in result.stdout
    # faulthandler's dump, written by the hung process itself
    assert "most recent call first" in (tmp_path / "server.err").read_text()


@needs_tools
def test_responsive_server_is_left_alone(tmp_path):
    port = _free_port()
    proc, pattern = _start_server(HEALTHY_SERVER, port, tmp_path)
    try:
        result = _run_watchdog(port, pattern, max_checks=4)
        assert proc.poll() is None, result.stdout
        assert "did not answer" not in result.stdout
    finally:
        proc.kill()


@needs_tools
def test_disabled_watchdog_never_checks(tmp_path):
    env = dict(os.environ, CWA_WATCHDOG_TEST_MODE="1", CWA_WATCHDOG="false")
    proc = subprocess.Popen(["bash", str(RUN_SCRIPT)], env=env, stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(1)
        assert proc.poll() is None  # sleeps forever so s6 doesn't restart it in a loop
    finally:
        proc.kill()
        out = proc.communicate()[0]
    assert "Disabled" in out
