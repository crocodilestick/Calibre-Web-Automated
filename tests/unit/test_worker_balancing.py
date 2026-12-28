# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Connections spread over several web workers (cps/serve.py _own_listeners,
cps/asgi.py KeepAliveLimit). Soak: without them one of three workers took every
connection and the other two idled."""

import asyncio
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from cps import asgi, serve

pytestmark = pytest.mark.unit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _run(app, scope):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent


async def _ok_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"text/plain"), (b"connection", b"keep-alive")]})
    await send({"type": "http.response.body", "body": b"ok"})


def _connection_header(sent):
    start = next(m for m in sent if m["type"] == "http.response.start")
    return [v for k, v in start["headers"] if k == b"connection"]


def test_every_nth_request_on_a_connection_closes_it():
    app = asgi.KeepAliveLimit(_ok_app, 3)
    a = {"type": "http", "client": ("10.0.0.1", 5000), "server": ("0.0.0.0", 8083)}
    b = {"type": "http", "client": ("10.0.0.1", 5001), "server": ("0.0.0.0", 8083)}
    headers = [_connection_header(_run(app, scope)) for scope in (a, a, b, a, a)]
    assert headers == [[b"keep-alive"], [b"keep-alive"], [b"keep-alive"], [b"close"], [b"keep-alive"]]


def test_non_http_scopes_pass_through():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    asyncio.run(asgi.KeepAliveLimit(app, 1)({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]


def test_the_count_table_stays_bounded():
    app = asgi.KeepAliveLimit(_ok_app, 1000)
    for port in range(20500):
        _run(app, {"type": "http", "client": ("10.0.0.2", port), "server": ("x", 1)})
    assert len(app._counts) <= 20000


def test_only_used_with_several_workers(monkeypatch):
    monkeypatch.setenv("CWA_SERVER_MANAGED", "gunicorn")
    monkeypatch.setenv("CWA_WEB_WORKERS", "1")
    assert asgi._keepalive_requests() == 0
    monkeypatch.setenv("CWA_WEB_WORKERS", "3")
    assert asgi._keepalive_requests() == 20
    monkeypatch.setenv("CWA_KEEPALIVE_REQUESTS", "0")
    assert asgi._keepalive_requests() == 0


@pytest.mark.skipif(not hasattr(socket, "SO_REUSEPORT"), reason="needs SO_REUSEPORT")
def test_own_listener_joins_the_shared_port():
    shared = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    shared.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    shared.bind(("127.0.0.1", 0))
    shared.listen(16)
    try:
        own = serve._own_listeners([shared])
        assert len(own) == 1
        assert own[0].getsockname() == shared.getsockname()
        own[0].close()
    finally:
        shared.close()


def test_without_reuseport_on_the_shared_socket_the_worker_just_shares_it():
    shared = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    shared.bind(("127.0.0.1", 0))
    shared.listen(16)
    try:
        assert serve._own_listeners([shared]) == []
    finally:
        shared.close()


def test_gunicorn_sets_reuse_port_only_for_several_workers(monkeypatch):
    monkeypatch.setenv("CWA_WEB_WORKERS", "1")
    assert serve.gunicorn_options(["cps.py"])["reuse_port"] is False
    monkeypatch.setenv("CWA_WEB_WORKERS", "3")
    assert serve.gunicorn_options(["cps.py"])["reuse_port"] is True


APP = '''
import os, time
from flask import Flask
from cps.asgi import create_asgi_app

flask_app = Flask(__name__)

@flask_app.route("/pid")
def pid():
    time.sleep(0.05)
    return str(os.getpid())

app = create_asgi_app(flask_app)
'''


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_new_connections_reach_every_worker(tmp_path):
    (tmp_path / "pidapp.py").write_text(APP)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, PYTHONPATH=f"{tmp_path}{os.pathsep}{ROOT}", CWA_WEB_WORKERS="3")
    arbiter = subprocess.Popen(
        [sys.executable, "-m", "gunicorn", "-k", "cps.serve.CWAUvicornWorker", "-w", "3",
         "--reuse-port", "-b", f"127.0.0.1:{port}", "pidapp:app"],
        env=env, cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        pids = set()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and len(pids) < 3:
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{port}/pid", headers={"Connection": "close"})
                with urllib.request.urlopen(req, timeout=5) as r:
                    pids.add(r.read().decode())
            except Exception:
                time.sleep(0.1)
        assert len(pids) == 3
    finally:
        arbiter.terminate()
        try:
            arbiter.wait(15)
        except subprocess.TimeoutExpired:
            arbiter.kill()
