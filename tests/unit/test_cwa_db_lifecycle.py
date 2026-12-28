# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests for CWA_DB one-time schema initialization and connection cleanup."""

import os
import sqlite3
import sys
import threading
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import cwa_db
from cwa_db import CWA_DB


@pytest.fixture(autouse=True)
def own_database(tmp_path, monkeypatch):
    """Keep this test's cwa.db to its own thread. CWA_DB_PATH counts for the whole process, so
    a background job left over from an earlier test (a delayed duplicate scan, say) would open
    the file while a test here deletes and recreates it."""
    test_thread = threading.current_thread()
    usual_dir = cwa_db.paths.cwa_db_dir
    monkeypatch.setattr(
        cwa_db.paths,
        "cwa_db_dir",
        lambda: str(tmp_path) if threading.current_thread() is test_thread else usual_dir(),
    )


def test_second_cwa_db_instance_skips_schema_ddl_and_updates(monkeypatch):

    with CWA_DB() as first:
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


def test_deleted_and_recreated_db_triggers_fresh_schema_init(tmp_path):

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


def test_cwa_db_close_is_idempotent():
    db = CWA_DB()
    con = db.con
    db.close()
    db.close()  # second close must not raise
    with pytest.raises(sqlite3.ProgrammingError):
        con.execute("SELECT 1")


def test_dropped_table_invalidates_schema_version_cache():
    with CWA_DB() as first:
        first.cur.execute("DROP TABLE hardcover_auto_fetch_stats")
        first.con.commit()

    # PRAGMA schema_version changed -> CWA_DB must automatically restore the missing table
    with CWA_DB() as reopened:
        row = reopened.cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='hardcover_auto_fetch_stats'"
        ).fetchone()
        assert row is not None


def test_force_init_runs_setup_again(monkeypatch):
    CWA_DB().close()
    calls = []
    original = CWA_DB.make_tables
    monkeypatch.setattr(CWA_DB, "make_tables", lambda self: calls.append(1) or original(self))
    CWA_DB(force_init=True).close()
    assert calls == [1]
