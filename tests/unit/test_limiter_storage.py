# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Rate-limit counters shared by web worker processes (cps/services/limiter_storage.py):
with 3 workers the login limit must still allow 3 attempts, not 9."""

import multiprocessing
import time

import pytest
from flask import Flask
from flask_limiter import Limiter
from limits.storage import storage_from_string

from cps.services import limiter_storage

pytestmark = pytest.mark.unit


@pytest.fixture
def uri(tmp_path):
    return f"{limiter_storage.SCHEME}://{tmp_path / 'limits.db'}"


def test_the_scheme_is_registered(uri):
    assert isinstance(storage_from_string(uri), limiter_storage.SQLiteStorage)


def test_counts_expire_and_clear(uri):
    s = storage_from_string(uri)
    assert s.get("k") == 0
    assert s.incr("k", 1) == 1
    assert s.incr("k", 1) == 2
    assert s.get("k") == 2
    assert s.get_expiry("k") > time.time()
    time.sleep(1.1)
    assert s.get("k") == 0
    assert s.incr("k", 60, amount=3) == 3
    s.clear("k")
    assert s.get("k") == 0
    s.incr("a", 60)
    s.incr("b", 60)
    assert s.reset() == 2
    assert s.check()


def test_window_keeps_its_first_expiry(uri):
    s = storage_from_string(uri)
    s.incr("k", 2)
    first = s.get_expiry("k")
    time.sleep(0.2)
    s.incr("k", 2)
    assert s.get_expiry("k") == pytest.approx(first)


def _hammer(uri, n, out):
    s = storage_from_string(uri)
    for _ in range(n):
        s.incr("login/1.2.3.4", 60)
    out.put(True)


def test_three_processes_share_one_count(uri):
    ctx = multiprocessing.get_context("spawn")
    out = ctx.Queue()
    procs = [ctx.Process(target=_hammer, args=(uri, 50, out)) for _ in range(3)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    assert storage_from_string(uri).get("login/1.2.3.4") == 150


def test_flask_limiter_enforces_through_the_shared_file(uri):
    def app_with_limit():
        app = Flask(__name__)
        app.config.update(RATELIMIT_STORAGE_URI=uri)
        limiter = Limiter(key_func=lambda: "same-client", app=app)

        @app.route("/login")
        @limiter.limit("3/minute")
        def login():
            return "ok"
        return app

    # Two "workers" with their own Flask app and Limiter, one file.
    a, b = app_with_limit().test_client(), app_with_limit().test_client()
    codes = [c.get("/login").status_code for c in (a, b, a, b)]
    assert codes == [200, 200, 200, 429]


def test_wanted_only_with_several_workers(monkeypatch):
    monkeypatch.setenv("CWA_SERVER_MANAGED", "gunicorn")
    monkeypatch.setenv("CWA_WEB_WORKERS", "1")
    assert not limiter_storage.wanted()
    monkeypatch.setenv("CWA_WEB_WORKERS", "3")
    assert limiter_storage.wanted()
    monkeypatch.delenv("CWA_SERVER_MANAGED")
    assert not limiter_storage.wanted()  # the gevent server is one process


def test_default_uri_lives_in_the_state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_STATE_DIR", str(tmp_path / "state"))
    assert limiter_storage.default_uri() == f"{limiter_storage.SCHEME}://{tmp_path / 'state' / '.cwa-ratelimit.db'}"
