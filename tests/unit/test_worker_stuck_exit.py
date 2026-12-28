# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A web worker whose Flask threads are all stuck exits by itself (cps/serve.py), so the
arbiter replaces it. With several workers an outside health probe reaches only one of
them, so each worker has to notice on its own."""

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

import pytest

pytestmark = pytest.mark.unit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

APP = '''
import threading
from flask import Flask
from cps.asgi import create_asgi_app

flask_app = Flask(__name__)
forever = threading.Event()

@flask_app.route("/hang")
def hang():
    forever.wait()
    return "never"

@flask_app.route("/pid")
def pid():
    import os
    return str(os.getpid())

app = create_asgi_app(flask_app)
'''


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url, timeout=5):
    req = urllib.request.Request(url, headers={"Connection": "close"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode()


def _fire_and_forget(url):
    def go():
        try:
            _get(url, timeout=60)
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_a_stuck_worker_dumps_its_stacks_and_is_replaced(tmp_path):
    (tmp_path / "stuckapp.py").write_text(APP)
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    log = tmp_path / "gunicorn.log"
    env = dict(os.environ, PYTHONPATH=f"{tmp_path}{os.pathsep}{ROOT}",
               CWA_WEB_THREADS="2", CWA_STUCK_SECONDS="1")
    with open(log, "w") as out:
        arbiter = subprocess.Popen(
            [sys.executable, "-m", "gunicorn", "-k", "cps.serve.CWAUvicornWorker", "-w", "1",
             "-b", f"127.0.0.1:{port}", "--timeout", "4", "stuckapp:app"],
            env=env, cwd=tmp_path, stdout=out, stderr=subprocess.STDOUT)
    try:
        first = None
        for _ in range(100):
            try:
                first = _get(base + "/pid")
                break
            except Exception:
                time.sleep(0.1)
        assert first, log.read_text()

        for _ in range(2):  # take both Flask threads
            _fire_and_forget(base + "/hang")

        second = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            time.sleep(0.5)
            try:
                pid = _get(base + "/pid", timeout=2)
            except Exception:
                continue
            if pid != first:
                second = pid
                break
        text = log.read_text()
        assert second, text
        assert f"Worker {first} is stuck" in text
        assert "in hang" in text  # faulthandler dump names the stuck frame
        assert arbiter.poll() is None  # the arbiter kept going
    finally:
        arbiter.terminate()
        try:
            arbiter.wait(15)
        except subprocess.TimeoutExpired:
            arbiter.kill()


def test_stuck_state_needs_every_thread_busy_past_the_limit(monkeypatch):
    from cps import asgi

    monkeypatch.setattr(asgi, "WEB_THREADS", 2)
    monkeypatch.setattr(asgi, "STUCK_SECONDS", 10)
    flight = asgi.InFlight()
    flight.begin()
    assert asgi.stuck_state(flight) is None          # one of two busy
    flight.begin()
    assert asgi.stuck_state(flight) is None          # both busy, but young
    monkeypatch.setattr(asgi.time, "monotonic", lambda: time.monotonic_ns() / 1e9 + 60)
    assert asgi.stuck_state(flight)["busy"] == 2
