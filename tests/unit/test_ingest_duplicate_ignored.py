# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Regression tests for issue #1693.

With ``auto_ingest_automerge`` set to ``ignore``, dropping a book that is
already in the library makes ``calibredb add`` import nothing: it prints
only the "not added as they already exist" notice, with no Added/Merged
book ids. The ingest processor used to fall back to the most recently
modified book and run the post-import steps (metadata fetch, auto-send,
checksums, timestamp update) on that unrelated book. A duplicate that
calibredb ignores must end the ingest with no other book touched, while
a genuinely unparseable calibredb output keeps the existing fallback.
"""

import importlib
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest


pytestmark = pytest.mark.unit

DUPLICATE_NOTICE = (
    "The following books were not added as they already exist in the "
    "database (see --duplicates option or --automerge option):\n"
    "\tdup-test\n"
)


def _make_processor(monkeypatch, tmp_path, calibredb_stdout, calibredb_stderr):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    ingest_processor = importlib.import_module("ingest_processor")

    staging_dir = tmp_path / "staging"
    staging_dir.mkdir()
    ingest_file = tmp_path / "dup-test.epub"
    ingest_file.write_bytes(b"duplicate ebook bytes")

    # A pre-existing, recently edited book (id 16) that must not be touched.
    metadata_db = tmp_path / "metadata.db"
    with sqlite3.connect(metadata_db) as con:
        con.execute(
            "CREATE TABLE books (id INTEGER PRIMARY KEY, "
            "timestamp TEXT, last_modified TEXT)"
        )
        con.execute(
            "INSERT INTO books VALUES (16, '2020-01-01 00:00:00+00:00', "
            "'2026-12-01 00:00:00+00:00')"
        )

    processor = ingest_processor.NewBookProcessor.__new__(
        ingest_processor.NewBookProcessor
    )
    processor.target_format = "epub"
    processor.is_kindle_epub_fixer = False
    processor.cwa_settings = {
        "auto_ingest_automerge": "ignore",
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

    calls = []
    processor.backup = lambda *a, **k: calls.append(("backup", a, k))
    processor.db = SimpleNamespace(
        import_add_entry=lambda *a, **k: calls.append(("import_add_entry", a, k))
    )
    processor.fetch_metadata_if_enabled = lambda *a, **k: calls.append(
        ("fetch_metadata", a, k)
    )
    processor.trigger_auto_send_if_enabled = lambda *a, **k: calls.append(
        ("auto_send", a, k)
    )
    processor.generate_book_checksums = lambda *a, **k: calls.append(
        ("checksums", a, k)
    )
    monkeypatch.setattr(
        ingest_processor, "mark_ingest_batch_dirty", lambda: calls.append(("dirty",))
    )
    monkeypatch.setattr(
        ingest_processor, "gdrive_sync_if_enabled", lambda: calls.append(("gdrive",))
    )
    # The library writer runs calibredb add; it hands back calibredb's output.
    output = (calibredb_stdout or "") + "\n" + (calibredb_stderr or "")
    processor.library_writer = lambda: SimpleNamespace(
        add_book=lambda *a, **k: SimpleNamespace(book_ids=[], output=output)
    )
    processor.import_busy = False
    processor.original_sha256 = None
    return processor, ingest_file, metadata_db, calls


def _timestamp(metadata_db, book_id=16):
    with sqlite3.connect(metadata_db) as con:
        return con.execute(
            "SELECT timestamp FROM books WHERE id = ?", (book_id,)
        ).fetchone()[0]


def test_ignored_duplicate_touches_no_other_book(monkeypatch, tmp_path):
    processor, ingest_file, metadata_db, calls = _make_processor(
        monkeypatch, tmp_path, "", DUPLICATE_NOTICE
    )

    processor.add_book_to_library(str(ingest_file))

    assert processor.last_added_book_id is None
    assert processor.last_added_book_ids == []
    assert processor.last_import_was_duplicate is True
    # No backup/import entry and none of the post-import steps ran.
    assert calls == []
    # The recently edited book keeps its old timestamp.
    assert _timestamp(metadata_db) == "2020-01-01 00:00:00+00:00"


def test_added_book_still_runs_post_import_steps(monkeypatch, tmp_path):
    processor, ingest_file, metadata_db, calls = _make_processor(
        monkeypatch, tmp_path, "Added book ids: 42\n", ""
    )

    processor.add_book_to_library(str(ingest_file))

    assert processor.last_added_book_id == 42
    assert processor.last_import_was_duplicate is False
    assert ("fetch_metadata", (), {"book_id": 42}) in calls
    assert ("auto_send", (), {"book_id": 42, "book_path": str(ingest_file)}) in calls


def test_unparseable_output_keeps_existing_fallback(monkeypatch, tmp_path):
    processor, ingest_file, metadata_db, calls = _make_processor(
        monkeypatch, tmp_path, "some unexpected calibredb output\n", ""
    )

    processor.add_book_to_library(str(ingest_file))

    # Not a duplicate notice: the most-recently-modified fallback is kept.
    assert processor.last_added_book_id == 16
    assert processor.last_import_was_duplicate is False
    assert ("fetch_metadata", (), {"book_id": 16}) in calls


def test_added_book_is_on_the_review_list_before_the_fetch(monkeypatch, tmp_path):
    processor, ingest_file, metadata_db, calls = _make_processor(
        monkeypatch, tmp_path, "Merged book ids: 42\n", ""
    )
    processor.ingest_folder = str(tmp_path)
    processor.uploaded_by, processor.request_ref = 3, None
    monkeypatch.setattr(importlib.import_module("book_review"), "record_imports",
                        lambda entries, db: calls.append(("review", entries, db)))

    processor.add_book_to_library(str(ingest_file))

    names = [c[0] for c in calls]
    assert names.index("review") < names.index("fetch_metadata")
    (_, (entry,), db), = [c for c in calls if c[0] == "review"]
    assert (entry["book_id"], entry["source"], entry["uploaded_by"], db) == (42, "upload", 3, str(metadata_db))
    assert entry["merged"] is processor.last_import_was_merge is True


def test_the_upload_page_learns_what_became_of_the_file(monkeypatch, tmp_path):
    processor, ingest_file, _, _ = _make_processor(monkeypatch, tmp_path, "Added book ids: 42\n", "")
    outcome_of = importlib.import_module("ingest_processor")._outcome_of
    processor.filename, processor.ingest_ignored_formats = "dup-test.epub", ["txt"]
    processor.last_import_was_duplicate = False
    assert outcome_of(processor) == {}  # a failed conversion never gets as far as adding a book
    processor.add_book_to_library(str(ingest_file))
    assert outcome_of(processor) == {"book_id": 42}
    processor.last_import_was_duplicate, processor.duplicate_of = True, 7
    assert outcome_of(processor) == {"duplicate": True, "book_id": 7}
    processor.filename = "notes.txt"
    assert outcome_of(processor) == {"ignored": True}
