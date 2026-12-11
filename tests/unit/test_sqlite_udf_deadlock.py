# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Regression tests for the web process freezing for good (#1647, #1355, #1464, #1217).

cps.py shares one SQLite connection between threads. Re-registering the Python SQL
functions (lower, title_sort, uuid4) on that connection while another thread runs a
query that calls one of them is a lock-order deadlock: sqlite3's create_function holds
the GIL and waits for the connection mutex, while the querying thread holds the mutex
and waits for the GIL. The functions are now registered once, when the connection is
created, and create_functions() leaves a registered connection alone.

The deadlock tests run in a child process with a timeout, so a regression fails the
test instead of hanging the suite.
"""

import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.pool import StaticPool

from cps import db

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]

_CHILD = textwrap.dedent(r'''
    import sys, threading, time
    sys.path.insert(0, sys.argv[1])
    sys.path.insert(0, sys.argv[1] + "/scripts")
    from types import SimpleNamespace
    from sqlalchemy import create_engine, event, text
    from sqlalchemy.orm import scoped_session, sessionmaker
    from sqlalchemy.pool import StaticPool
    from cps import db

    mode = sys.argv[2]
    in_udf = threading.Event()
    widen = threading.Event()
    real_lcase = db.lcase

    def slow_lcase(value):
        # Hold the connection mutex long enough for the main thread to collide with it.
        if widen.is_set() and not in_udf.is_set():
            in_udf.set()
            time.sleep(0.5)
        return real_lcase(value)

    db.lcase = slow_lcase
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    event.listen(engine, "connect", db._on_sqlite_connect)
    db.CalibreDB.session_factory = scoped_session(sessionmaker(bind=engine))
    db.CalibreDB.config = SimpleNamespace(config_title_regex=r"^(A|The|An)\s+")
    db.CalibreDB._init = True

    main_db = db.CalibreDB(init=True)
    main_db.session.execute(text("CREATE TABLE books (title TEXT)"))
    main_db.session.execute(text("INSERT INTO books VALUES ('École'), ('The Book')"))
    main_db.session.commit()

    rows = []
    def worker():
        worker_db = db.CalibreDB(init=True)  # its own session, same shared connection
        rows.extend(worker_db.session.execute(text("SELECT lower(title) FROM books")).all())

    widen.set()
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    assert in_udf.wait(5), "worker never reached the UDF"

    if mode == "patched":
        # What request handlers and task constructors do on every call.
        db.CalibreDB(expire_on_commit=False, init=True)
        main_db.create_functions(db.CalibreDB.config)
    else:
        # The old behaviour: register again on the shared connection.
        raw = main_db.session.connection().connection.driver_connection
        db._register_sqlite_functions(raw)

    thread.join(5)
    assert not thread.is_alive()
    assert sorted(r[0] for r in rows) == ["ecole", "the book"], rows
    print("COMPLETED", flush=True)
''')


def _run_child(mode, timeout):
    return subprocess.run([sys.executable, "-c", _CHILD, str(REPO_ROOT), mode],
                          capture_output=True, text=True, timeout=timeout)


def test_create_functions_during_a_udf_query_does_not_deadlock():
    result = _run_child("patched", timeout=30)
    assert result.returncode == 0, result.stderr
    assert "COMPLETED" in result.stdout


def test_reregistering_on_the_shared_connection_still_deadlocks():
    """Control: proves the child really reproduces #1355, so the test above means something."""
    with pytest.raises(subprocess.TimeoutExpired):
        _run_child("legacy", timeout=6)


@pytest.fixture
def calibre_engine(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    event.listen(engine, "connect", db._on_sqlite_connect)
    monkeypatch.setattr(db.CalibreDB, "session_factory", scoped_session(sessionmaker(bind=engine)))
    monkeypatch.setattr(db.CalibreDB, "config", SimpleNamespace(config_title_regex=r"^(A|The|An)\s+"))
    monkeypatch.setattr(db.CalibreDB, "_init", True)
    yield engine
    db.CalibreDB.session_factory.remove()


def test_functions_exist_on_a_new_connection_without_create_functions(calibre_engine):
    with calibre_engine.connect() as conn:
        assert conn.execute(text("SELECT lower('Éa')")).scalar() == "ea"
        assert conn.execute(text("SELECT title_sort('The Hobbit')")).scalar() == "Hobbit, The"
        assert len(conn.execute(text("SELECT uuid4()")).scalar()) == 36


def test_title_sort_follows_config_changes_without_reregistering(calibre_engine, monkeypatch):
    with calibre_engine.connect() as conn:
        monkeypatch.setattr(db.CalibreDB, "config", SimpleNamespace(config_title_regex=r"^(Der|Die)\s+"))
        assert conn.execute(text("SELECT title_sort('Die Verwandlung')")).scalar() == "Verwandlung, Die"
        assert conn.execute(text("SELECT title_sort('The Hobbit')")).scalar() == "The Hobbit"
        monkeypatch.setattr(db.CalibreDB, "config", None)
        assert conn.execute(text("SELECT title_sort('  The Hobbit ')")).scalar() == "The Hobbit"
        assert conn.execute(text("SELECT title_sort(NULL)")).scalar() is None


def test_create_functions_is_a_no_op_on_a_registered_connection(calibre_engine, monkeypatch):
    calls = []
    calibre = db.CalibreDB(init=True)
    monkeypatch.setattr(db, "_register_sqlite_functions", lambda conn: calls.append(conn))
    calibre.create_functions(db.CalibreDB.config)
    calibre.create_functions()
    assert calls == []


def test_create_functions_registers_on_a_connection_that_missed_the_hook(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})  # no connect hook
    monkeypatch.setattr(db.CalibreDB, "session_factory", scoped_session(sessionmaker(bind=engine)))
    monkeypatch.setattr(db.CalibreDB, "_init", True)
    monkeypatch.setattr(db.CalibreDB, "config", None)  # no title regex left over from other tests
    calibre = db.CalibreDB(init=True)  # init_session calls create_functions
    assert calibre.session.execute(text("SELECT title_sort('A Tale')")).scalar() == "A Tale"
    assert calibre.session.execute(text("SELECT lower('ÀB')")).scalar() == "ab"
    db.CalibreDB.session_factory.remove()


def test_reconnect_task_opens_its_session_on_the_worker_thread():
    """The task is built inside the /cwa-internal/reconnect-db request; its constructor must
    not open a calibre session there. run() executes on the worker thread."""
    import ast
    tree = ast.parse((REPO_ROOT / "cps/tasks/database.py").read_text(encoding="utf-8"))
    task = next(node for node in tree.body
                if isinstance(node, ast.ClassDef) and node.name == "TaskReconnectDatabase")
    methods = {node.name: node for node in task.body if isinstance(node, ast.FunctionDef)}

    def builds_calibre_db(function):
        return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                   and node.func.attr == "CalibreDB" for node in ast.walk(function))

    assert not builds_calibre_db(methods["__init__"])
    assert builds_calibre_db(methods["run"])
