# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
A request keeps one calibre session even when a reconnect swaps session_factory.

Found by the container soak: right after the ingest processor called
/cwa-internal/reconnect-db, searches failed with "Object '<Authors>' is already attached
to session X (this is Y)" because the request had loaded authors through the old registry
and then got a session from the new one.
"""

import pytest
from flask import Flask
from sqlalchemy import create_engine, text
from sqlalchemy.orm import scoped_session, sessionmaker

from cps import db

pytestmark = pytest.mark.unit


def _factory():
    engine = create_engine("sqlite://")
    return scoped_session(sessionmaker(bind=engine))


@pytest.fixture
def calibre(monkeypatch):
    monkeypatch.setattr(db.CalibreDB, "session_factory", _factory())
    monkeypatch.setattr(db.CalibreDB, "_init", True)
    monkeypatch.setattr(db.CalibreDB, "config", None)
    inst = db.CalibreDB()
    inst.init_session()
    return inst


def test_request_keeps_its_session_across_a_factory_swap(calibre, monkeypatch):
    app = Flask(__name__)
    with app.test_request_context("/"):
        first = calibre.session
        first.execute(text("SELECT 1"))
        monkeypatch.setattr(db.CalibreDB, "session_factory", _factory())  # reconnect
        assert calibre.session is first
        db.release_request_session()
        assert calibre.session is not first
        assert calibre.session is db.CalibreDB.session_factory()


def test_requests_do_not_share_a_pinned_session(calibre):
    app = Flask(__name__)
    with app.test_request_context("/"):
        first = calibre.session
    with app.test_request_context("/"):
        assert calibre.session is first  # same thread, same scoped registry
        db.release_request_session()
        assert calibre.session is first  # registry still hands back its session


def test_outside_a_request_the_registry_decides(calibre, monkeypatch):
    before = calibre.session
    monkeypatch.setattr(db.CalibreDB, "session_factory", _factory())
    assert calibre.session is not before


def test_pinned_request_survives_the_disconnect_window(calibre):
    # Container soak: a classic page got None ("'NoneType' object has no attribute 'query'")
    # while a reconnect on another request had the instance marked disconnected.
    app = Flask(__name__)
    with app.test_request_context("/"):
        first = calibre.session  # pin
        calibre.session = None   # dispose() on another request
        assert calibre.session is first


def test_unpinned_access_sees_the_disconnect(calibre):
    calibre.session = None
    assert calibre.session is None
    app = Flask(__name__)
    with app.test_request_context("/"):
        assert calibre.session is None


def test_dispose_moves_the_reconnecting_request_off_its_pin(calibre, monkeypatch):
    app = Flask(__name__)
    monkeypatch.setattr(db.CalibreDB, "instances", {calibre})
    with app.test_request_context("/"):
        calibre.session
        db.CalibreDB.dispose()
        assert db._pinned_request_session() is None


def test_worker_thread_waits_for_a_running_reconnect(calibre, monkeypatch):
    # Devbox soak: a duplicate scan started 12 ms into an admin reconnect and failed with
    # "'NoneType' object has no attribute 'query'". Worker threads have no pin, so they
    # wait for the reconnect (which holds _reconnect_lock) instead of getting None.
    import threading
    import time

    got = {}
    with db.CalibreDB._reconnect_lock:
        calibre.session = None  # dispose()
        assert calibre.session is None  # the reconnecting thread itself never waits

        def worker():
            got["session"] = calibre.session

        t = threading.Thread(target=worker)
        t.start()
        time.sleep(0.2)
        assert t.is_alive()  # waiting on the reconnect
        monkeypatch.setattr(db.CalibreDB, "session_factory", _factory())
        calibre.init_session()  # setup_db()
    t.join(5)
    assert got["session"] is not None
    got["session"].execute(text("SELECT 1"))


def test_wait_is_bounded(calibre, monkeypatch):
    import threading

    monkeypatch.setattr(db, "RECONNECT_WAIT_SECONDS", 0.1)
    got = {}
    with db.CalibreDB._reconnect_lock:
        calibre.session = None

        def worker():
            got["session"] = calibre.session

        t = threading.Thread(target=worker)
        t.start()
        t.join(5)
    assert not t.is_alive()
    assert got["session"] is None


def test_new_instances_wait_while_a_reconnect_walks_the_instance_set(monkeypatch):
    # Soak: background tasks failed with "Set changed size during iteration" when they
    # created a CalibreDB while dispose()/setup_db() walked CalibreDB.instances.
    import threading
    import time

    monkeypatch.setattr(db.CalibreDB, "_init", False)
    keep = [db.CalibreDB() for _ in range(5)]
    for inst in keep:
        inst.init_db()
    errors = []
    stop = threading.Event()

    def creator():
        for _ in range(2000):
            if stop.is_set():
                return
            inst = db.CalibreDB()
            inst.init_db()
            keep.append(inst)
            time.sleep(0.0001)

    t = threading.Thread(target=creator)
    t.start()
    try:
        for _ in range(50):
            with db.CalibreDB._reconnect_lock:
                try:
                    for n, _inst in enumerate(db.CalibreDB.instances):
                        if n >= 5:
                            break
                        time.sleep(0.001)
                except RuntimeError as exc:
                    errors.append(exc)
            time.sleep(0.001)
    finally:
        stop.set()
        t.join(5)
    assert not errors
