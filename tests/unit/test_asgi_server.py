# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The gunicorn/uvicorn server shell (cps/asgi.py, cps/serve.py) and the calibre query lock."""

import os
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("a2wsgi")

from fastapi.testclient import TestClient  # noqa: E402
from flask import Flask  # noqa: E402

from cps import asgi, db, serve  # noqa: E402

pytestmark = pytest.mark.unit


def _flask_app(gate=None):
    app = Flask("t")

    @app.route("/slow")
    def slow():
        if gate is not None:
            gate.wait(10)
        return "done"

    @app.route("/hello")
    def hello():
        return "hello"
    return app


def test_flask_is_served_and_health_is_answered_by_the_shell():
    client = TestClient(asgi.create_asgi_app(_flask_app()))
    assert client.get("/hello").text == "hello"
    live = client.get("/health/live")
    assert live.status_code == 200 and live.text == "ok"
    assert live.headers["cache-control"] == "no-store"
    assert client.get("/health/status").json()["busy"] == 0


def test_requests_reach_the_access_log():
    lines = []
    log = type("Log", (), {"info": lambda self, *args: lines.append(args[0] % args[1:])})()
    app = _flask_app()
    app.wsgi_app = asgi._logged(app.wsgi_app, log)
    client = TestClient(asgi.create_asgi_app(app))
    client.get("/hello?a=1")
    client.get("/missing")
    assert '"GET /hello?a=1 HTTP/1.1" 200 5 ' in lines[0]
    assert '"GET /missing HTTP/1.1" 404 ' in lines[1]


def test_health_turns_503_when_every_flask_thread_is_stuck(monkeypatch):
    monkeypatch.setattr(asgi, "WEB_THREADS", 2)
    monkeypatch.setattr(asgi, "STUCK_SECONDS", 0.2)
    gate = threading.Event()
    shell = asgi.create_asgi_app(_flask_app(gate))
    client = TestClient(shell)
    threads = [threading.Thread(target=client.get, args=("/slow",)) for _ in range(2)]
    for t in threads:
        t.start()
    try:
        deadline = time.monotonic() + 5
        while shell.state.in_flight.snapshot()["busy"] < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.3)
        stuck = client.get("/health/live")
        assert stuck.status_code == 503
        assert stuck.json()["status"] == "stuck"
    finally:
        gate.set()
        for t in threads:
            t.join(10)
    assert shell.state.in_flight.snapshot()["busy"] == 0
    assert client.get("/health/live").status_code == 200


def test_gunicorn_options(monkeypatch, tmp_path):
    monkeypatch.delenv("CWA_BIND", raising=False)
    monkeypatch.setenv("CWA_WEB_WORKERS", "1")
    options = serve.gunicorn_options(["cps.py", "-p", str(tmp_path / "app.db")])
    assert options["worker_class"] == "cps.serve.CWAUvicornWorker"
    assert options["workers"] == 1
    assert options["preload_app"] is False
    assert options["bind"] == serve._default_bind(options["bind"][0].rsplit(":", 1)[1] and int(options["bind"][0].rsplit(":", 1)[1]))
    assert "certfile" not in options
    assert serve.CWAUvicornWorker.CONFIG_KWARGS["proxy_headers"] is False

    monkeypatch.setenv("CWA_BIND", "127.0.0.1:9999")
    assert serve.gunicorn_options(["cps.py", "-p", str(tmp_path / "app.db")])["bind"] == ["127.0.0.1:9999"]


def test_only_plain_selects_take_the_calibre_query_lock():
    from sqlalchemy import select, text, update
    assert db._is_read(select(db.Books.id))
    assert db._is_read(text("  SELECT 1"))
    assert not db._is_read(text("UPDATE books SET title = 'x'"))
    assert not db._is_read(update(db.Books).values(title="x"))


def test_default_bind_never_doubles_a_dual_stack_socket(monkeypatch):
    monkeypatch.setattr(serve, "_ipv6_available", lambda: True)
    monkeypatch.setattr(serve, "_dual_stack", lambda: True)
    assert serve._default_bind(8083) == ["[::]:8083"]
    monkeypatch.setattr(serve, "_dual_stack", lambda: False)
    assert serve._default_bind(8083) == ["0.0.0.0:8083", "[::]:8083"]
    monkeypatch.setattr(serve, "_ipv6_available", lambda: False)
    assert serve._default_bind(8083) == ["0.0.0.0:8083"]


def test_flask_gets_the_undecoded_path():
    """OPDS search tells a + for a space from a real plus by it."""
    from flask import request
    app = Flask("t")

    @app.route("/raw/<path:_rest>")
    def raw(_rest):
        return request.environ["RAW_URI"]
    reply = TestClient(asgi.create_asgi_app(app)).get("/raw/a+b%2Bc?x=1")
    assert reply.text == "/raw/a+b%2Bc"


def _certificate(folder, name):
    from datetime import datetime, timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + timedelta(days=1)).sign(key, hashes.SHA256()))
    (folder / f"{name}.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / f"{name}.key").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(folder / f"{name}.pem"), str(folder / f"{name}.key")


def test_a_restart_picks_up_a_new_certificate(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr("sys.argv", ["cps.py", "-p", str(tmp_path / "app.db")])
    monkeypatch.setenv("CWA_BIND", "127.0.0.1:9999")
    cert, key = _certificate(tmp_path, "one")
    other_key = _certificate(tmp_path, "two")[1]
    con = sqlite3.connect(tmp_path / "app.db")
    con.execute("CREATE TABLE settings (config_certfile TEXT, config_keyfile TEXT)")
    con.execute("INSERT INTO settings VALUES ('', '')")
    con.commit()
    app = serve.CWAApplication(serve.gunicorn_options())
    assert not app.cfg.is_ssl
    for used_key, https in ((key, True), (other_key, False)):   # a wrong pair would stop every worker
        con.execute("UPDATE settings SET config_certfile = ?, config_keyfile = ?", (cert, used_key))
        con.commit()
        app.reload()    # what gunicorn does on SIGHUP
        assert bool(app.cfg.is_ssl) is https
    con.close()


def test_a_restart_replaces_every_worker(monkeypatch):
    import signal
    from cps.server import WebServer
    sent = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(threading, "Timer", lambda delay, call: SimpleNamespace(start=call))
    WebServer._stop_managed(True)
    WebServer._stop_managed(False)
    assert sent == [(os.getppid(), signal.SIGHUP), (os.getppid(), signal.SIGTERM)]
