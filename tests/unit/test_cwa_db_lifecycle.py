# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests for CWA_DB one-time schema initialization, WAL mode, and connection cleanup."""

import os
import sqlite3
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from cwa_db import CWA_DB


def test_second_cwa_db_instance_skips_schema_ddl_and_updates(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))

    # First instance initializes schema and enables WAL
    with CWA_DB() as first:
        mode = first.cur.execute("PRAGMA journal_mode;").fetchone()[0]
        assert mode.lower() == "wal"
        assert first.cwa_settings is not None

    # Subsequent instances against the same cwa.db must NOT re-run DDL or default-settings writes
    def _forbid(*_args, **_kwargs):
        raise AssertionError("Schema migration/DDL must not re-run on already-initialized cwa.db")

    monkeypatch.setattr(CWA_DB, "make_tables", _forbid)
    monkeypatch.setattr(CWA_DB, "ensure_settings_schema_match", _forbid)
    monkeypatch.setattr(CWA_DB, "match_stat_table_columns_with_schema", _forbid)
    monkeypatch.setattr(CWA_DB, "ensure_scheduled_jobs_schema", _forbid)
    monkeypatch.setattr(CWA_DB, "set_default_settings", _forbid)

    with CWA_DB() as second:
        assert second.tables
        assert second.schema
        assert second.cwa_default_settings
        assert isinstance(second.cwa_settings, dict)
        assert "auto_metadata_enforcement" in second.cwa_settings

    # Connection must be closed on context-manager exit
    assert second.con is None
    assert second.cur is None


def test_deleted_and_recreated_db_triggers_fresh_schema_init(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))

    with CWA_DB() as first:
        first.update_cwa_settings({"auto_backup_imports": False})

    # Delete DB file (and WAL/SHM sidecars) to simulate fresh DB at same path
    for name in ("cwa.db", "cwa.db-wal", "cwa.db-shm"):
        p = tmp_path / name
        if p.exists():
            p.unlink()

    # Recreating cwa.db at the same path (even if the OS reuses the inode) must recover automatically.
    with CWA_DB() as recreated:
        assert recreated.cwa_settings["auto_backup_imports"] in (1, True)


def test_cwa_db_close_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    db = CWA_DB()
    con = db.con
    db.close()
    db.close()  # second close must not raise
    with pytest.raises(sqlite3.ProgrammingError):
        con.execute("SELECT 1")


def test_dropped_table_invalidates_schema_version_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    with CWA_DB() as first:
        first.cur.execute("DROP TABLE hardcover_auto_fetch_stats")
        first.con.commit()

    # PRAGMA schema_version changed -> CWA_DB must automatically restore the missing table
    with CWA_DB() as reopened:
        row = reopened.cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='hardcover_auto_fetch_stats'"
        ).fetchone()
        assert row is not None


def test_network_share_mode_skips_wal_unless_explicitly_opted_in(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    monkeypatch.setenv("NETWORK_SHARE_MODE", "true")
    monkeypatch.delenv("CWA_LOCAL_CONFIG_WAL", raising=False)

    with CWA_DB() as db:
        mode = db.cur.execute("PRAGMA journal_mode;").fetchone()[0]
        assert mode.lower() != "wal"

    monkeypatch.setenv("CWA_LOCAL_CONFIG_WAL", "true")
    with CWA_DB(force_init=True) as db_wal:
        mode = db_wal.cur.execute("PRAGMA journal_mode;").fetchone()[0]
        assert mode.lower() == "wal"


def test_failed_init_closes_partially_opened_connection(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    opened_cons = []
    real_connect = CWA_DB.connect_to_db

    def tracking_connect(self):
        con, cur = real_connect(self)
        opened_cons.append(con)
        return con, cur

    monkeypatch.setattr(CWA_DB, "connect_to_db", tracking_connect)
    monkeypatch.setattr(CWA_DB, "make_tables", lambda self: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))

    with pytest.raises(sqlite3.OperationalError):
        CWA_DB(force_init=True)

    assert len(opened_cons) == 1
    with pytest.raises(sqlite3.ProgrammingError):
        opened_cons[0].execute("SELECT 1")


def test_render_title_template_guards_cwa_db_creation():
    src = (Path(__file__).resolve().parents[2] / "cps" / "render_template.py").read_text(encoding="utf-8")
    fn = src[src.index("def render_title_template"):]
    assert "cwa_db = None\n    try:\n        cwa_db = CWA_DB()" in fn
    assert "if cwa_db is not None:" in fn
    assert "finally:\n            cwa_db.close()" in fn


def test_connect_failure_raises_sqlite_error_not_system_exit(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))

    def fail_connect(*_args, **_kwargs):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(sqlite3, "connect", fail_connect)

    # Must propagate as sqlite3.OperationalError (subclass of Exception), NEVER SystemExit
    with pytest.raises(sqlite3.OperationalError):
        CWA_DB(force_init=True)
