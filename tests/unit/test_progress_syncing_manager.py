# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Unit Tests for Progress Syncing Manager Module"""

import pytest
import sqlite3
from datetime import datetime

from cps.progress_syncing.checksums import (
    store_checksum,
    calculate_and_store_checksum,
    CHECKSUM_VERSION
)
from cps.progress_syncing.models import ensure_checksum_table


@pytest.fixture(autouse=True)
def koreader_sync_enabled(monkeypatch):
    """Checksums are only written with KOReader sync on; most tests assume it is."""
    monkeypatch.setattr("cps.progress_syncing.settings.is_koreader_sync_enabled", lambda: True)


@pytest.fixture
def test_db(tmp_path):
    """Create a test database with checksum table."""
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    ensure_checksum_table(conn)
    yield conn
    conn.close()


@pytest.fixture
def test_file(tmp_path):
    """Create a test file."""
    file_path = tmp_path / "test.epub"
    file_path.write_bytes(b"Test content for checksum calculation")
    return str(file_path)


@pytest.mark.unit
class TestStoreChecksum:
    """Test store_checksum function."""

    class TestWithNewChecksum:
        """When storing a new checksum"""

        def test_returns_true(self, test_db):
            result = store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            assert result is True

        @pytest.mark.parametrize("sqlalchemy", (False, True))
        def test_makes_a_missing_table(self, tmp_path, sqlalchemy):
            path = str(tmp_path / "metadata.db")
            if sqlalchemy:
                from sqlalchemy import create_engine
                conn = create_engine("sqlite:///" + path).connect()
            else:
                conn = sqlite3.connect(path)
            assert store_checksum(1, 'EPUB', 'abc123', db_connection=conn) is True
            conn.close()
            assert sqlite3.connect(path).execute("SELECT checksum FROM book_format_checksums").fetchall() == [("abc123",)]

        def test_stores_book_id(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            cursor = test_db.execute("SELECT book FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == 1

        def test_stores_format(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            cursor = test_db.execute("SELECT format FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == 'EPUB'

        def test_stores_checksum(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            cursor = test_db.execute("SELECT checksum FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == 'abc123'

        def test_uses_default_version(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            cursor = test_db.execute("SELECT version FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == CHECKSUM_VERSION

        def test_accepts_custom_version(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', version='custom', db_connection=test_db)
            cursor = test_db.execute("SELECT version FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == 'custom'

        def test_normalizes_format_to_uppercase(self, test_db):
            store_checksum(1, 'epub', 'abc123', db_connection=test_db)
            cursor = test_db.execute("SELECT format FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == 'EPUB'

    class TestWithDuplicateChecksum:
        """When storing the same checksum twice"""

        def test_returns_true(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            result = store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            assert result is True

        def test_does_not_create_duplicate(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            cursor = test_db.execute("SELECT COUNT(*) FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == 1

    class TestWithMultipleChecksums:
        """When storing multiple checksums"""

        def test_allows_different_checksums_for_same_book(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            store_checksum(1, 'EPUB', 'def456', db_connection=test_db)
            cursor = test_db.execute("SELECT COUNT(*) FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == 2

        def test_allows_same_checksum_different_format(self, test_db):
            store_checksum(1, 'EPUB', 'abc123', db_connection=test_db)
            store_checksum(1, 'PDF', 'abc123', db_connection=test_db)
            cursor = test_db.execute("SELECT COUNT(*) FROM book_format_checksums WHERE book = 1")
            assert cursor.fetchone()[0] == 2


@pytest.mark.unit
class TestCalculateAndStoreChecksum:
    """Test calculate_and_store_checksum function."""

    def test_returns_checksum_string(self, test_file, test_db):
        checksum = calculate_and_store_checksum(1, 'EPUB', test_file, db_connection=test_db)
        assert isinstance(checksum, str)

    def test_checksum_has_correct_length(self, test_file, test_db):
        checksum = calculate_and_store_checksum(1, 'EPUB', test_file, db_connection=test_db)
        assert len(checksum) == 32

    def test_stores_in_database(self, test_file, test_db):
        checksum = calculate_and_store_checksum(1, 'EPUB', test_file, db_connection=test_db)
        cursor = test_db.execute(
            "SELECT checksum FROM book_format_checksums WHERE book = 1"
        )
        assert cursor.fetchone()[0] == checksum

    def test_returns_none_for_missing_file(self, test_db):
        result = calculate_and_store_checksum(1, 'EPUB', '/nonexistent/file.epub', db_connection=test_db)
        assert result is None

    def test_does_not_store_if_calculation_fails(self, test_db):
        calculate_and_store_checksum(1, 'EPUB', '/nonexistent/file.epub', db_connection=test_db)
        cursor = test_db.execute("SELECT COUNT(*) FROM book_format_checksums")
        assert cursor.fetchone()[0] == 0


@pytest.mark.unit
class TestKoreaderSyncDisabled:
    """With KOReader sync off nothing is written (the table may not even exist)."""

    @pytest.fixture(autouse=True)
    def koreader_sync_disabled(self, monkeypatch):
        monkeypatch.setattr("cps.progress_syncing.settings.is_koreader_sync_enabled", lambda: False)

    def test_store_checksum_skips_write(self, test_db):
        assert store_checksum(1, 'EPUB', 'abc123', db_connection=test_db) is False
        assert test_db.execute("SELECT COUNT(*) FROM book_format_checksums").fetchone()[0] == 0

    def test_store_checksum_skips_when_table_missing(self, tmp_path):
        conn = sqlite3.connect(str(tmp_path / "no_table.db"))
        try:
            assert store_checksum(1, 'EPUB', 'abc123', db_connection=conn) is False
        finally:
            conn.close()

    def test_calculate_and_store_skips(self, test_file, test_db):
        assert calculate_and_store_checksum(1, 'EPUB', test_file, db_connection=test_db) is None
        assert test_db.execute("SELECT COUNT(*) FROM book_format_checksums").fetchone()[0] == 0


@pytest.mark.unit
class TestIsKoreaderSyncEnabled:
    """The flag is read straight from cwa.db without building a full CWA_DB."""

    def _make_db(self, tmp_path, value):
        conn = sqlite3.connect(str(tmp_path / "cwa.db"))
        conn.execute("CREATE TABLE cwa_settings (koreader_sync_enabled SMALLINT DEFAULT 0 NOT NULL)")
        conn.execute("INSERT INTO cwa_settings VALUES (?)", (value,))
        conn.commit()
        conn.close()

    @pytest.mark.parametrize("value,expected", [(1, True), (0, False)])
    def test_reads_flag(self, tmp_path, monkeypatch, value, expected):
        from cps.progress_syncing import settings
        monkeypatch.undo()  # drop the module-wide "enabled" patch
        monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
        self._make_db(tmp_path, value)
        assert settings.is_koreader_sync_enabled() is expected
