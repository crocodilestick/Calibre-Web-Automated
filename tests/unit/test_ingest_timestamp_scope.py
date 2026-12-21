# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Regression tests ensuring ingest timestamp updates only touch confirmed imported book IDs."""

import importlib
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit


def _make_processor(monkeypatch, tmp_path, stdout, automerge="overwrite"):
    try:
        import fcntl  # noqa: F401
    except ImportError:
        monkeypatch.setitem(
            sys.modules,
            "fcntl",
            SimpleNamespace(flock=lambda *a, **k: None, LOCK_EX=2, LOCK_NB=4, LOCK_UN=8),
        )
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    ingest_processor = importlib.import_module("ingest_processor")

    staging_dir = tmp_path / "staging"
    staging_dir.mkdir()
    ingest_file = tmp_path / "new-book.epub"
    ingest_file.write_bytes(b"ebook bytes")

    metadata_db = tmp_path / "metadata.db"
    with sqlite3.connect(metadata_db) as con:
        con.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, timestamp TEXT, last_modified TEXT)")
        # Book 10: edited concurrently (last_modified >> timestamp), MUST NOT be touched
        con.execute(
            "INSERT INTO books VALUES (10, '2020-01-01 00:00:00+00:00', '2026-12-20 23:00:00+00:00')"
        )
        # Book 11 & 12: target imported/merged books
        con.execute(
            "INSERT INTO books VALUES (11, '2019-05-05 00:00:00+00:00', '2026-12-20 23:00:01+00:00')"
        )
        con.execute(
            "INSERT INTO books VALUES (12, '2018-04-04 00:00:00+00:00', '2026-12-20 23:00:02+00:00')"
        )
        con.commit()

    processor = ingest_processor.NewBookProcessor.__new__(ingest_processor.NewBookProcessor)
    processor.target_format = "epub"
    processor.is_kindle_epub_fixer = False
    processor.cwa_settings = {
        "auto_ingest_automerge": automerge,
        "auto_backup_imports": False,
    }
    processor.staging_dir = str(staging_dir)
    processor.library_dir = str(tmp_path / "library")
    processor.calibre_env = {}
    processor.filepath = str(ingest_file)
    processor.metadata_db = str(metadata_db)
    processor.last_added_book_id = None
    processor.last_added_book_ids = []
    processor._title_sort_regex = ingest_processor.NewBookProcessor._get_title_sort_regex()

    processor.backup = lambda *a, **k: None
    processor.db = SimpleNamespace(import_add_entry=lambda *a, **k: None)
    processor.fetch_metadata_if_enabled = lambda *a, **k: None
    processor._fix_unicode_path = lambda *a, **k: None
    processor.trigger_auto_send_if_enabled = lambda *a, **k: None
    processor.generate_book_checksums = lambda *a, **k: None
    monkeypatch.setattr(ingest_processor, "mark_ingest_batch_dirty", lambda: None)
    monkeypatch.setattr(ingest_processor, "gdrive_sync_if_enabled", lambda: None)
    monkeypatch.setattr(
        ingest_processor.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(
            args=a[0] if a else [], returncode=0, stdout=stdout, stderr=""
        ),
    )
    return processor, ingest_file, metadata_db


def test_overwrite_import_only_updates_confirmed_book_ids_not_unrelated_rows(monkeypatch, tmp_path):
    processor, ingest_file, metadata_db = _make_processor(
        monkeypatch, tmp_path, "Added book ids: 11, 12\n", automerge="overwrite"
    )
    processor.add_book_to_library(str(ingest_file), text=True, format="epub")

    with sqlite3.connect(metadata_db) as con:
        rows = dict(con.execute("SELECT id, timestamp FROM books").fetchall())

    # Unrelated concurrently-edited book 10 MUST keep its original timestamp
    assert rows[10] == "2020-01-01 00:00:00+00:00"
    # Both confirmed imported books 11 and 12 must be updated to current UTC
    assert rows[11] != "2019-05-05 00:00:00+00:00"
    assert rows[12] != "2018-04-04 00:00:00+00:00"
    assert rows[11].endswith("+00:00")
    assert rows[12].endswith("+00:00")


def test_merged_overwrite_updates_only_merged_book_id(monkeypatch, tmp_path):
    processor, ingest_file, metadata_db = _make_processor(
        monkeypatch, tmp_path, "Merged book ids: 11\n", automerge="overwrite"
    )
    processor.add_book_to_library(str(ingest_file), text=True, format="epub")

    with sqlite3.connect(metadata_db) as con:
        rows = dict(con.execute("SELECT id, timestamp FROM books").fetchall())

    assert rows[10] == "2020-01-01 00:00:00+00:00"
    assert rows[12] == "2018-04-04 00:00:00+00:00"
    assert rows[11] != "2019-05-05 00:00:00+00:00"
    assert rows[11].endswith("+00:00")


def test_unparseable_calibredb_output_modifies_zero_timestamps(monkeypatch, tmp_path):
    processor, ingest_file, metadata_db = _make_processor(
        monkeypatch, tmp_path, "Localized or unexpected calibredb output\n", automerge="overwrite"
    )
    processor.add_book_to_library(str(ingest_file), text=True, format="epub")

    # Fallback still resolves last_added_book_id for existing #1693 contract...
    assert processor.last_added_book_id == 12
    # ...but unconfirmed fallback IDs must NEVER have their timestamps overwritten.
    with sqlite3.connect(metadata_db) as con:
        rows = dict(con.execute("SELECT id, timestamp FROM books").fetchall())

    assert rows[10] == "2020-01-01 00:00:00+00:00"
    assert rows[11] == "2019-05-05 00:00:00+00:00"
    assert rows[12] == "2018-04-04 00:00:00+00:00"


def test_no_unscoped_global_timestamp_update_remains():
    src = (Path(__file__).resolve().parents[2] / "scripts" / "ingest_processor.py").read_text(encoding="utf-8")
    assert "UPDATE books SET timestamp = last_modified WHERE timestamp < last_modified" not in src
