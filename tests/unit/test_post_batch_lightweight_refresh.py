# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests verifying post-batch refresh skips destructive dispose/reconnect on routine writes
while still triggering full reconnect on external file replacement or custom-column changes."""

import ast
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import scoped_session, sessionmaker

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = REPO_ROOT / "cps" / "db.py"
TASK_DB_PATH = REPO_ROOT / "cps" / "tasks" / "database.py"
CWA_FN_PATH = REPO_ROOT / "cps" / "cwa_functions.py"


def _load_refresh_methods():
    source = DB_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(DB_PATH))
    cls_node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CalibreDB")
    wanted = {
        "_stat_db_identity",
        "_read_cc_schema_signature",
        "_probe_reconnect_state",
        "_needs_full_reconnect",
        "refresh_after_external_write",
    }
    methods = [n for n in cls_node.body if isinstance(n, ast.FunctionDef) and n.name in wanted]
    shim = ast.ClassDef(name="MiniCalibreDB", bases=[], keywords=[], body=methods, decorator_list=[])
    mod = ast.fix_missing_locations(ast.Module(body=[shim], type_ignores=[]))
    ns = {"os": os, "text": text, "log": SimpleNamespace(warning=lambda *a, **k: None)}
    exec(compile(mod, str(DB_PATH), "exec"), ns)
    Mini = ns["MiniCalibreDB"]
    Mini._reconnect_lock = threading.RLock()
    return Mini


def _make_metadata_db(path: Path, cc_rows=()):
    with closing(sqlite3.connect(path)) as con:
        con.execute("CREATE TABLE IF NOT EXISTS books (id INTEGER PRIMARY KEY, title TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS custom_columns (id INTEGER PRIMARY KEY, datatype TEXT)")
        for cc_id, dtype in cc_rows:
            con.execute("INSERT INTO custom_columns (id, datatype) VALUES (?, ?)", (cc_id, dtype))
        con.commit()


def test_internal_reconnect_route_uses_lightweight_task():
    cwa_fn_src = CWA_FN_PATH.read_text(encoding="utf-8")
    assert "TaskReconnectDatabase(lightweight=True)" in cwa_fn_src

    task_src = TASK_DB_PATH.read_text(encoding="utf-8")
    assert "refresh_after_external_write" in task_src
    # Constructor must still never instantiate CalibreDB (issue #1355)
    tree = ast.parse(task_src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "TaskReconnectDatabase")
    init_fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    assert "CalibreDB" not in ast.unparse(init_fn)


def test_routine_book_insert_uses_lightweight_refresh_without_reconnect(tmp_path):
    Mini = _load_refresh_methods()
    db_file = tmp_path / "metadata.db"
    _make_metadata_db(db_file, cc_rows=[(1, "text")])

    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    factory = scoped_session(sessionmaker(bind=engine, future=True))
    try:
        Mini._init = True
        Mini.engine = engine
        Mini.session_factory = factory
        Mini._db_file_identity = Mini._stat_db_identity(str(db_file))
        with engine.connect() as conn:
            Mini._cc_schema_signature = Mini._read_cc_schema_signature(conn)

        reconnect_called = []
        inst = Mini()
        inst.reconnect_db = lambda cfg, app: reconnect_called.append((cfg, app))

        # Seed a row and prime an open scoped session's identity map BEFORE external edit
        from sqlalchemy import Column, Integer, String
        from sqlalchemy.orm import declarative_base
        Base = declarative_base()

        class Book(Base):
            __tablename__ = "books"
            id = Column(Integer, primary_key=True)
            title = Column(String)

        with closing(sqlite3.connect(db_file)) as ext:
            ext.execute("INSERT INTO books (id, title) VALUES (1, 'Original Title')")
            ext.commit()
        primed = factory().query(Book).filter(Book.id == 1).one()
        assert primed.title == "Original Title"

        # External process (calibredb) updates row 1 and inserts row 2
        with closing(sqlite3.connect(db_file)) as ext:
            ext.execute("UPDATE books SET title = 'Updated Externally' WHERE id = 1")
            ext.execute("INSERT INTO books (id, title) VALUES (2, 'Newly Ingested')")
            ext.commit()

        cfg = SimpleNamespace(config_calibre_dir=str(tmp_path))
        used_lightweight = inst.refresh_after_external_write(cfg, "/config/app.db")

        assert used_lightweight is True
        assert reconnect_called == []
        # Stale identity map was cleared, so both the external update and insert are visible
        refreshed = factory().query(Book).filter(Book.id == 1).one()
        assert refreshed.title == "Updated Externally"
        assert factory().execute(text("SELECT title FROM books WHERE id = 2")).scalar() == "Newly Ingested"
        factory.remove()
    finally:
        engine.dispose()


def test_transient_probe_error_does_not_trigger_destructive_reconnect(tmp_path, monkeypatch):
    Mini = _load_refresh_methods()
    db_file = tmp_path / "metadata.db"
    _make_metadata_db(db_file, cc_rows=[(1, "text")])

    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    factory = scoped_session(sessionmaker(bind=engine, future=True))
    try:
        Mini._init = True
        Mini.engine = engine
        Mini.session_factory = factory
        Mini._db_file_identity = Mini._stat_db_identity(str(db_file))
        with engine.connect() as conn:
            Mini._cc_schema_signature = Mini._read_cc_schema_signature(conn)

        reconnect_called = []
        inst = Mini()
        inst.reconnect_db = lambda cfg, app: reconnect_called.append((cfg, app))

        # Case 1: transient SQLite busy/connect failure during schema probe
        monkeypatch.setattr(Mini, "_read_cc_schema_signature", classmethod(lambda cls, conn: None))
        cfg = SimpleNamespace(config_calibre_dir=str(tmp_path))
        assert inst.refresh_after_external_write(cfg, "/config/app.db") is True
        assert reconnect_called == []

        # Case 2: transient stat failure (e.g. brief network hiccup)
        monkeypatch.setattr(Mini, "_stat_db_identity", classmethod(lambda cls, p: None))
        assert inst.refresh_after_external_write(cfg, "/config/app.db") is True
        assert reconnect_called == []
    finally:
        engine.dispose()


def test_custom_column_schema_change_triggers_full_reconnect(tmp_path):
    Mini = _load_refresh_methods()
    db_file = tmp_path / "metadata.db"
    _make_metadata_db(db_file, cc_rows=[(1, "text")])

    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    factory = scoped_session(sessionmaker(bind=engine, future=True))
    try:
        Mini._init = True
        Mini.engine = engine
        Mini.session_factory = factory
        Mini._db_file_identity = Mini._stat_db_identity(str(db_file))
        with engine.connect() as conn:
            Mini._cc_schema_signature = Mini._read_cc_schema_signature(conn)

        # Add a new custom column externally
        with closing(sqlite3.connect(db_file)) as ext:
            ext.execute("INSERT INTO custom_columns (id, datatype) VALUES (2, 'enumeration')")
            ext.commit()

        reconnect_called = []
        inst = Mini()
        inst.reconnect_db = lambda cfg, app: reconnect_called.append((cfg, app))

        cfg = SimpleNamespace(config_calibre_dir=str(tmp_path))
        used_lightweight = inst.refresh_after_external_write(cfg, "/config/app.db")

        assert used_lightweight is False
        assert len(reconnect_called) == 1
    finally:
        engine.dispose()


def test_external_atomic_file_replacement_triggers_full_reconnect(tmp_path):
    Mini = _load_refresh_methods()
    db_file = tmp_path / "metadata.db"
    _make_metadata_db(db_file, cc_rows=[(1, "text")])

    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    factory = scoped_session(sessionmaker(bind=engine, future=True))
    try:
        Mini._init = True
        Mini.engine = engine
        Mini.session_factory = factory
        # Simulate prior identity from a different inode (atomic temp-file + rename replacement)
        old_id = Mini._stat_db_identity(str(db_file))
        Mini._db_file_identity = (old_id[0], old_id[1], old_id[2] + 1)
        with engine.connect() as conn:
            Mini._cc_schema_signature = Mini._read_cc_schema_signature(conn)

        reconnect_called = []
        inst = Mini()
        inst.reconnect_db = lambda cfg, app: reconnect_called.append((cfg, app))

        cfg = SimpleNamespace(config_calibre_dir=str(tmp_path))
        used_lightweight = inst.refresh_after_external_write(cfg, "/config/app.db")

        assert used_lightweight is False
        assert len(reconnect_called) == 1
    finally:
        engine.dispose()
