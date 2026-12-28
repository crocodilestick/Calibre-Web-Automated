# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
The global calibre_db must hand each thread its own session and connection.

Found by the soak harness (tests/soak): with one session shared between the web thread
and a worker thread, a request running a query that calls lower() and a duplicate scan
reading rows deadlock at 0% CPU. sqlite3 reads each fetched column while holding the
GIL, and that takes the connection mutex; the other thread holds the mutex inside
sqlite3_step and waits for the GIL to run lower(). Registering functions only once
(test_sqlite_udf_deadlock.py) does not prevent this; separate connections do.
"""

import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.pool import QueuePool

from cps import db

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]

_CHILD = textwrap.dedent(r'''
    import os, sys, tempfile, threading, time
    sys.path.insert(0, sys.argv[1])
    sys.path.insert(0, sys.argv[1] + "/scripts")
    from sqlalchemy import create_engine, event, text
    from sqlalchemy.orm import scoped_session, sessionmaker
    from sqlalchemy.pool import QueuePool, StaticPool
    from cps import db

    mode = sys.argv[2]
    path = os.path.join(tempfile.mkdtemp(), "books.db")
    pool = StaticPool if mode == "shared" else QueuePool
    engine = create_engine("sqlite:///" + path, poolclass=pool,
                           connect_args={"check_same_thread": False, "timeout": 30})
    event.listen(engine, "connect", db._on_sqlite_connect)
    db.CalibreDB.session_factory = scoped_session(sessionmaker(bind=engine))
    db.CalibreDB.config = None
    db.CalibreDB._init = True

    calibre = db.CalibreDB(init=True)  # like the module-level calibre_db, built on the main thread
    calibre.session.execute(text("CREATE TABLE books (title TEXT)"))
    calibre.session.execute(text("INSERT INTO books VALUES " + ",".join(f"('Title {i}')" for i in range(3000))))
    calibre.session.commit()

    if mode == "shared":
        shared = calibre.session                      # the old behaviour: one Session for all threads
        get = lambda: shared
    else:
        get = lambda: calibre.session

    deadline = time.monotonic() + 3
    def reader():                                    # the duplicate scan: plain rows, no UDF
        while time.monotonic() < deadline:
            get().execute(text("SELECT title FROM books")).fetchall()

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    while time.monotonic() < deadline:               # a request: a query that calls lower()
        get().execute(text("SELECT lower(title) FROM books")).fetchall()
    thread.join(10)
    assert not thread.is_alive()
    print("COMPLETED", flush=True)
''')


def _run_child(mode, timeout):
    return subprocess.run([sys.executable, "-c", _CHILD, str(REPO_ROOT), mode],
                          capture_output=True, text=True, timeout=timeout)


def test_udf_query_and_row_reads_on_two_threads_do_not_deadlock():
    result = _run_child("per_thread", timeout=60)
    assert result.returncode == 0, result.stderr
    assert "COMPLETED" in result.stdout


def test_one_session_shared_by_two_threads_deadlocks():
    """Control: proves the child reproduces the soak-harness freeze."""
    with pytest.raises(subprocess.TimeoutExpired):
        _run_child("shared", timeout=15)


def test_each_thread_gets_its_own_session(monkeypatch):
    engine = create_engine("sqlite://", poolclass=QueuePool, connect_args={"check_same_thread": False})
    event.listen(engine, "connect", db._on_sqlite_connect)
    factory = scoped_session(sessionmaker(bind=engine))
    monkeypatch.setattr(db.CalibreDB, "session_factory", factory)
    monkeypatch.setattr(db.CalibreDB, "config", None)
    monkeypatch.setattr(db.CalibreDB, "_init", True)
    calibre = db.CalibreDB(expire_on_commit=False, init=True)
    here = calibre.session
    assert calibre.session is here
    assert here.expire_on_commit is False

    seen = {}
    thread = threading.Thread(target=lambda: seen.update(session=calibre.session,
                                                         expire=calibre.session.expire_on_commit))
    thread.start()
    thread.join()
    assert seen["session"] is not here
    assert seen["expire"] is False

    calibre.session = None  # dispose() marks an instance disconnected this way
    assert calibre.session is None
    factory.remove()
