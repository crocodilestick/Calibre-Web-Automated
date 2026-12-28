# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import sqlite3
import sys
import subprocess
from pathlib import Path
from unittest import mock

import pytest


pytestmark = pytest.mark.unit


class StubWriter:
    """Stands in for the library writer: records calls, returns ids or raises."""

    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def add_book(self, path, **options):
        self.calls.append(("add_book", str(path), options))
        if self.error:
            raise self.error
        return mock.Mock(book_ids=[7], output="Added book id: 7")

    def add_format(self, book_id, path, **options):
        self.calls.append(("add_format", book_id, str(path)))
        if self.error:
            raise self.error

    def exclusive(self):
        import contextlib
        return contextlib.nullcontext()


class StubImportDb:
    def __init__(self):
        self.entries = []

    def import_add_entry(self, title, backup_enabled):
        self.entries.append((title, backup_enabled))


def build_processor(ingest_processor, tmp_path):
    processor = object.__new__(ingest_processor.NewBookProcessor)
    processor.target_format = "epub"
    processor.is_kindle_epub_fixer = False
    processor.cwa_settings = {
        "auto_ingest_automerge": "ignore",
        "auto_backup_imports": False,
    }
    processor.metadata_db = str(tmp_path / "metadata.db")
    processor.staging_dir = str(tmp_path / "staging")
    processor.calibre_env = {}
    processor.library_dir = str(tmp_path / "library")
    processor.last_added_book_id = None
    processor.last_added_book_ids = []
    processor.import_busy = False
    processor.db = StubImportDb()
    processor.filepath = str(tmp_path / "source.epub")
    processor.tmp_conversion_dir = str(tmp_path / "conversion")
    Path(processor.staging_dir).mkdir()
    Path(processor.library_dir).mkdir()
    Path(processor.tmp_conversion_dir).mkdir()
    return processor


def test_successful_import_marks_batch_dirty_without_hot_loop_http_calls(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    monkeypatch.setenv("CWA_INGEST_BATCH_DIRTY_FILE", str(tmp_path / "batch_dirty"))

    import ingest_processor

    source = tmp_path / "source.epub"
    source.write_bytes(b"book")
    processor = build_processor(ingest_processor, tmp_path)

    requests_mock = mock.Mock()
    monkeypatch.setattr(ingest_processor, "requests", requests_mock)

    writer = StubWriter()
    with mock.patch.object(processor, "library_writer", return_value=writer), \
        mock.patch.object(ingest_processor, "gdrive_sync_if_enabled"), \
        mock.patch.object(processor, "fetch_metadata_if_enabled"), \
        mock.patch.object(processor, "trigger_auto_send_if_enabled"), \
        mock.patch.object(processor, "generate_book_checksums"):
        processor.add_book_to_library(str(source))

    assert writer.calls[0][0] == "add_book"
    assert writer.calls[0][2]["automerge"] == "ignore"
    assert processor.last_added_book_id == 7
    assert (tmp_path / "batch_dirty").exists()
    assert processor.db.entries == [("source", "False")]

    called_urls = [call.args[0] for call in requests_mock.post.call_args_list if call.args]
    assert not any("/cwa-internal/reconnect-db" in url for url in called_urls)
    assert not any("/duplicates/invalidate-cache" in url for url in called_urls)
    assert not any("/cwa-internal/queue-duplicate-scan" in url for url in called_urls)


def test_failed_import_does_not_mark_batch_dirty(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    monkeypatch.setenv("CWA_INGEST_BATCH_DIRTY_FILE", str(tmp_path / "batch_dirty"))

    import ingest_processor

    source = tmp_path / "source.epub"
    source.write_bytes(b"book")
    processor = build_processor(ingest_processor, tmp_path)

    error = ingest_processor.WriterError("calibredb add failed (exit 1)", returncode=1, output="failed")

    with mock.patch.object(processor, "library_writer", return_value=StubWriter(error)), \
        mock.patch.object(processor, "backup") as backup_mock:
        processor.add_book_to_library(str(source))

    assert not (tmp_path / "batch_dirty").exists()
    backup_mock.assert_called_once()
    assert processor.import_busy is False


def test_busy_library_is_retried_not_failed(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    monkeypatch.setenv("CWA_INGEST_BATCH_DIRTY_FILE", str(tmp_path / "batch_dirty"))

    import ingest_processor

    source = tmp_path / "source.epub"
    source.write_bytes(b"book")
    processor = build_processor(ingest_processor, tmp_path)

    error = ingest_processor.WriterError("Another process is still writing to this library", busy=True)
    with mock.patch.object(processor, "library_writer", return_value=StubWriter(error)), \
        mock.patch.object(processor, "backup") as backup_mock:
        processor.add_book_to_library(str(source))

    assert processor.import_busy is True
    backup_mock.assert_not_called()  # not moved to failed/
    assert not (tmp_path / "batch_dirty").exists()


def test_successful_add_format_marks_batch_dirty(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    monkeypatch.setenv("CWA_INGEST_BATCH_DIRTY_FILE", str(tmp_path / "batch_dirty"))

    import ingest_processor

    source = tmp_path / "source.epub"
    source.write_bytes(b"book")
    processor = build_processor(ingest_processor, tmp_path)
    processor.filepath = str(source)

    writer = StubWriter()
    with mock.patch.object(processor, "_validate_book_exists", return_value=True), \
        mock.patch.object(processor, "library_writer", return_value=writer), \
        mock.patch.object(ingest_processor, "gdrive_sync_if_enabled"):
        processor.add_format_to_book(7, str(source))

    assert writer.calls[0][:2] == ("add_format", 7)
    assert (tmp_path / "batch_dirty").exists()


def test_split_library_checksum_uses_metadata_db_not_books_root(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    monkeypatch.setattr("cps.progress_syncing.settings.is_koreader_sync_enabled", lambda: True)

    import ingest_processor
    monkeypatch.setattr(ingest_processor, "_koreader_sync_maybe_on", lambda: True)

    processor = build_processor(ingest_processor, tmp_path)
    metadata_dir = tmp_path / "metadata"
    metadata_dir.mkdir()
    processor.metadata_db = str(metadata_dir / "metadata.db")

    book_path = "Author/Book (7)"
    format_name = "Book - Author"
    book_dir = Path(processor.library_dir) / book_path
    book_dir.mkdir(parents=True)
    ebook_path = book_dir / f"{format_name}.epub"
    ebook_path.write_bytes(b"epub")

    with sqlite3.connect(processor.metadata_db) as con:
        con.execute(
            "CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, path TEXT, timestamp TEXT)"
        )
        con.execute("CREATE TABLE data (book INTEGER, format TEXT, name TEXT)")
        con.execute(
            "INSERT INTO books (id, title, path, timestamp) VALUES (?, ?, ?, ?)",
            (7, "Book", book_path, "2026-01-01"),
        )
        con.execute(
            "INSERT INTO data (book, format, name) VALUES (?, ?, ?)",
            (7, "EPUB", format_name),
        )

    with mock.patch(
        "cps.progress_syncing.checksums.calculate_koreader_partial_md5",
        return_value="a" * 32,
    ) as calculate_mock, mock.patch(
        "cps.progress_syncing.checksums.store_checksum",
        return_value=True,
    ) as store_mock:
        processor.generate_book_checksums("Book", book_id=7)

    calculate_mock.assert_called_once_with(str(ebook_path))
    store_mock.assert_called_once()
    assert not (Path(processor.library_dir) / "metadata.db").exists()


def test_koreader_sync_off_skips_checksums_without_importing_cps(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    import ingest_processor
    cwa = tmp_path / "cwa.db"
    with sqlite3.connect(cwa) as con:
        con.execute("CREATE TABLE cwa_settings (koreader_sync_enabled INTEGER)")
        con.execute("INSERT INTO cwa_settings VALUES (0)")
    monkeypatch.setattr(ingest_processor.paths, "cwa_db_path", lambda: str(cwa))
    assert ingest_processor._koreader_sync_maybe_on() is False
    with sqlite3.connect(cwa) as con:
        con.execute("UPDATE cwa_settings SET koreader_sync_enabled = 1")
    assert ingest_processor._koreader_sync_maybe_on() is True
    monkeypatch.setattr(ingest_processor.paths, "cwa_db_path", lambda: str(tmp_path / "missing" / "cwa.db"))
    assert ingest_processor._koreader_sync_maybe_on() is True   # unreadable: let cps decide


def test_request_notification_works_without_the_runtime(monkeypatch, tmp_path, capsys):
    # The job worker's batch path calls this without initialize_runtime(), so the
    # module-level requests is still None there.
    import types
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    import ingest_processor
    import sqlite3
    app_db = tmp_path / "app.db"
    with sqlite3.connect(app_db) as con:
        con.execute("CREATE TABLE settings (config_certfile TEXT, config_keyfile TEXT)")
    monkeypatch.setenv("CWA_APP_DB_PATH", str(app_db))
    posted = []
    fake = types.ModuleType("requests")
    fake.post = lambda url, **kw: posted.append((url, kw["json"])) or types.SimpleNamespace(status_code=200)
    monkeypatch.setitem(sys.modules, "requests", fake)
    monkeypatch.setattr(ingest_processor, "requests", None)
    monkeypatch.setattr(ingest_processor, "get_internal_api_headers", lambda: {})
    # The real one warns when this machine's app.db has no TLS settings
    monkeypatch.setattr(ingest_processor, "get_internal_api_url", lambda path: "http://127.0.0.1:8083" + path)
    ingest_processor.notify_request_imported("ref-1")
    assert posted and posted[0][0].endswith("/cwa-internal/external-download-imported")
    assert posted[0][1] == {"client_ref": "ref-1"}
    assert "WARN" not in capsys.readouterr().out
