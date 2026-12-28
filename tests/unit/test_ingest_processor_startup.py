# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import subprocess
import sys
import textwrap
import importlib
import inspect
from pathlib import Path

import pytest


pytestmark = pytest.mark.unit


def test_import_and_missing_target_skip_heavy_startup(tmp_path):
    config_processed_books = Path("/config/processed_books")
    config_processed_books_existed = config_processed_books.exists()
    script = textwrap.dedent(
        """
        import os
        import sys
        from pathlib import Path

        scripts_dir = Path(os.environ["CWA_TEST_SCRIPTS_DIR"])
        tmp_path = Path(os.environ["CWA_TEST_TMPDIR"])
        sys.path.insert(0, str(scripts_dir))

        import ingest_processor

        lock_path = tmp_path / "ingest_processor.lock"
        if lock_path.exists():
            raise AssertionError("default lock was created during import")
        if ingest_processor.process_lock is not None:
            raise AssertionError("default process lock was initialized during import")

        result = ingest_processor.main(str(tmp_path / "missing.epub"))
        if result not in (0, None):
            raise AssertionError(f"missing target returned unexpected status: {result!r}")
        if lock_path.exists():
            raise AssertionError("default lock was created for missing target")
        if ingest_processor.process_lock is not None:
            raise AssertionError("process lock was initialized for missing target")
        """
    )
    env = os.environ.copy()
    env["TMPDIR"] = str(tmp_path)
    env["CWA_TEST_TMPDIR"] = str(tmp_path)
    env["CWA_TEST_SCRIPTS_DIR"] = str(Path(__file__).resolve().parents[2] / "scripts")

    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "[ingest-processor] Skipping missing ingest target:" in result.stdout
    assert "File did not become ready in time or vanished" not in result.stdout
    assert not (tmp_path / "ingest_processor.lock").exists()
    if not config_processed_books_existed:
        assert not config_processed_books.exists()


def test_a_held_lock_means_busy_and_is_tried_again_next_file(monkeypatch, tmp_path):
    """A warm runner calls process() many times: a lock held by another process makes
    one call return 2 (busy, retry later), and the next call tries the lock again."""
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    ingest_processor = importlib.import_module("ingest_processor")
    monkeypatch.setattr(ingest_processor, "process_lock", None)
    monkeypatch.setattr(ingest_processor, "_lock_depth", 0)

    acquire_calls = 0

    class ContendedLock:
        def acquire(self, timeout=5):
            nonlocal acquire_calls
            acquire_calls += 1
            assert timeout == 10
            return False

        def release(self):
            pass

    monkeypatch.setattr(ingest_processor, "ProcessLock", ContendedLock)
    book = tmp_path / "book.epub"
    book.write_bytes(b"x")

    assert ingest_processor.process(str(book)) == 2
    assert ingest_processor.process(str(book)) == 2
    assert acquire_calls == 2
    assert book.exists()            # a busy file stays for the retry


def test_the_lock_is_released_after_each_file(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    ingest_processor = importlib.import_module("ingest_processor")
    monkeypatch.setattr(ingest_processor, "process_lock", None)
    monkeypatch.setattr(ingest_processor, "_lock_depth", 0)
    events = []

    class Lock:
        def acquire(self, timeout=5):
            events.append("acquire")
            return True

        def release(self):
            events.append("release")

    class Boom(Exception):
        pass

    def broken_processor(path):
        raise Boom()

    monkeypatch.setattr(ingest_processor, "ProcessLock", Lock)
    monkeypatch.setattr(ingest_processor, "initialize_runtime", lambda: True)
    monkeypatch.setattr(ingest_processor, "NewBookProcessor", broken_processor)
    book = tmp_path / "book.epub"
    book.write_bytes(b"x")
    with pytest.raises(Boom):
        ingest_processor.process(str(book))
    assert events == ["acquire", "release"]
    assert ingest_processor._lock_depth == 0


def test_plain_import_path_does_not_load_cps(monkeypatch, tmp_path):
    """GDrive, metadata fetch and auto-send are the only steps that need the web app's
    modules; with them off nothing imports cps."""
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    ingest_processor = importlib.import_module("ingest_processor")
    loaded = []
    monkeypatch.setattr(ingest_processor, "_cps_loaded", False)
    monkeypatch.setattr(ingest_processor, "_load_optional_cps_modules", lambda: loaded.append(True))
    monkeypatch.setattr(ingest_processor, "_gdrive_enabled_in_app_db", lambda: False)
    ingest_processor.gdrive_sync_if_enabled()
    nbp = ingest_processor.NewBookProcessor.__new__(ingest_processor.NewBookProcessor)
    nbp.cwa_settings = {"auto_metadata_fetch_enabled": 0}
    nbp.fetch_metadata_if_enabled(book_id=1)
    assert loaded == []
    monkeypatch.setattr(ingest_processor, "_gdrive_enabled_in_app_db", lambda: True)
    ingest_processor.gdrive_sync_if_enabled()
    assert loaded == [True]


def test_optional_cps_modules_retry_after_partial_load(monkeypatch, tmp_path):
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    ingest_processor = importlib.import_module("ingest_processor")
    source = inspect.getsource(ingest_processor._load_optional_cps_modules)

    assert "if _GDRIVE_AVAILABLE and _CPS_AVAILABLE:" in source
    assert "if _GDRIVE_AVAILABLE or _CPS_AVAILABLE:" not in source


@pytest.mark.parametrize("has_token_column,expected", [(True, "saved-token"), (False, None)])
def test_saved_hardcover_token_reaches_the_import_process(monkeypatch, tmp_path, has_token_column, expected):
    """Auto-fetch runs here, and the Hardcover provider reads its token from the config."""
    import sqlite3
    from types import SimpleNamespace
    ingest_processor = importlib.import_module("ingest_processor")
    db = tmp_path / "app.db"
    columns = ("config_use_google_drive, config_google_drive_folder, config_calibre_dir, "
               "config_certfile, config_keyfile")
    with sqlite3.connect(db) as con:
        con.execute(f"CREATE TABLE settings ({columns}{', config_hardcover_token' if has_token_column else ''})")
        con.execute("INSERT INTO settings VALUES (0, NULL, '/books', NULL, NULL%s)"
                    % (", 'saved-token'" if has_token_column else ""))
    config = SimpleNamespace()
    monkeypatch.setattr(ingest_processor, "_cps_config", config)
    monkeypatch.setattr(ingest_processor, "get_app_db_path", lambda: str(db))
    ingest_processor._load_cps_settings_from_app_db()
    assert config.config_calibre_dir == "/books"
    assert getattr(config, "config_hardcover_token", None) == expected


@pytest.mark.parametrize("split,books_folder", [(0, "/library"), (1, "/files")])
def test_the_import_process_knows_the_books_folder(monkeypatch, tmp_path, split, books_folder):
    """Saving a fetched cover asks the config for it, and renaming a book for the file name rule."""
    import sqlite3
    from types import SimpleNamespace
    from cps.config_sql import ConfigSQL
    ingest_processor = importlib.import_module("ingest_processor")
    db = tmp_path / "app.db"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE settings (config_use_google_drive, config_google_drive_folder, config_calibre_dir, "
                    "config_certfile, config_keyfile, config_hardcover_token, config_calibre_split, "
                    "config_calibre_split_dir, config_unicode_filename)")
        con.execute("INSERT INTO settings VALUES (0, NULL, '/library', NULL, NULL, NULL, ?, '/files', 1)", (split,))
    config = SimpleNamespace()
    monkeypatch.setattr(ingest_processor, "_cps_config", config)
    monkeypatch.setattr(ingest_processor, "get_app_db_path", lambda: str(db))
    ingest_processor._load_cps_settings_from_app_db()
    assert ConfigSQL.get_book_path(config) == books_folder
    assert config.config_unicode_filename is True
