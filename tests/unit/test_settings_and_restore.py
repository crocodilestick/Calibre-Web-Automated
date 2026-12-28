# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Settings shared by several web workers, the shared log files, the ends of scheduled tasks,
the zipped backups and the database side of "Restore Calibre database"."""

import io
import logging
import sqlite3
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import scoped_session, sessionmaker

from cps import config_sql, file_helper, logger, schedule
from cps.library import restore
from cps.services import worker as w

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


# ── settings and several web workers ──────────────────────────────────────
@pytest.fixture
def two_workers(tmp_path, monkeypatch):
    """The same settings table, loaded by two processes' worth of ConfigSQL."""
    monkeypatch.setenv("CWA_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(logger, "setup", lambda *a, **k: logger.LOG_TO_STDOUT)
    key, made = Fernet.generate_key(), []
    for _ in range(2):
        engine = create_engine(f"sqlite:///{tmp_path}/app.db")
        config_sql._Base.metadata.create_all(engine)
        session = scoped_session(sessionmaker(bind=engine))
        if not session.query(config_sql._Settings).count():
            session.add(config_sql._Settings())
            session.commit()
        config = config_sql.ConfigSQL()
        config.init_config(session, key, SimpleNamespace(logpath=""))
        session.remove()    # as the server does after every request
        made.append((config, session))
    yield made
    for _, session in made:
        session.remove()


def test_a_worker_reads_the_settings_another_one_saved(two_workers):
    (one, one_session), (two, _) = two_workers
    one.config_calibre_web_title = "Mine"
    one.save()
    one_session.remove()
    two.load()
    assert two.config_calibre_web_title == "Mine"


def test_a_save_keeps_what_another_worker_saved_before(two_workers):
    (one, one_session), (two, two_session) = two_workers
    one.config_calibre_web_title = "Mine"
    one.save()
    one_session.remove()
    two.config_books_per_page = 7       # this worker hasn't caught up yet
    two.save()
    two_session.remove()
    one.load()
    assert (one.config_calibre_web_title, one.config_books_per_page) == ("Mine", 7)


# ── log files ─────────────────────────────────────────────────────────────
def test_a_log_rotated_by_one_worker_is_followed_by_the_other(tmp_path):
    path = tmp_path / "access.log"
    handlers = [logger.SharedRotatingFileHandler(str(path), maxBytes=200, backupCount=50, encoding="utf-8")
                for _ in range(2)]
    for number in range(60):
        handlers[number % 2].handle(logging.makeLogRecord({"msg": f"line {number}."}))
    for handler in handlers:
        handler.close()
    text = "".join(p.read_text() for p in tmp_path.glob("access.log*"))
    assert [n for n in range(60) if f"line {n}." not in text] == []
    assert max(p.stat().st_size for p in tmp_path.glob("access.log*")) <= 200


# ── the end of the nightly window ─────────────────────────────────────────
def test_ending_the_window_leaves_finished_tasks_alone(monkeypatch):
    def task(name, stat, cancellable=True):
        return (None, None, None, SimpleNamespace(id=name, stat=stat, scheduled=True, is_cancellable=cancellable), None)
    ended = []
    fake = SimpleNamespace(end_task=ended.append, tasks=[
        task("done", w.STAT_FINISH_SUCCESS), task("failed", w.STAT_FAIL), task("running", w.STAT_STARTED),
        task("waiting", w.STAT_WAITING), task("stubborn", w.STAT_STARTED, cancellable=False)])
    monkeypatch.setattr(schedule.WorkerThread, "get_instance", lambda: fake)
    assert schedule.end_scheduled_tasks() == 2
    assert ended == ["running", "waiting"]


# ── uploads ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("extension, detected", [
    ("cbr", "application/vnd.rar"), ("cbr", "application/x-rar"), ("m4b", "audio/mp4"), ("azw3", "application/x-mobipocket-ebook"),
    ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("chm", "application/vnd.ms-htmlhelp"), ("md", "text/x-script.python"), ("txt", "text/csv")])
def test_types_libmagic_reports_are_accepted_for_their_format(monkeypatch, extension, detected):
    monkeypatch.setattr(file_helper, "error", None)
    monkeypatch.setattr(file_helper, "magic", SimpleNamespace(
        Magic=lambda mime: SimpleNamespace(from_buffer=lambda data: detected)), raising=False)
    assert file_helper.validate_mime_type(io.BytesIO(b"x"), [extension])
    assert not file_helper.validate_mime_type(io.BytesIO(b"x"), ["epub"])


# ── zipped backups ────────────────────────────────────────────────────────
def test_a_second_zip_on_one_day_keeps_the_first(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import auto_zip
    for kind in ("converted", "failed", "imported", "fixed_originals"):
        (tmp_path / kind).mkdir()
    monkeypatch.setattr(auto_zip.paths, "processed_books_dir", lambda *p: str(tmp_path.joinpath(*p)))
    monkeypatch.setattr(auto_zip, "CWA_DB", lambda: SimpleNamespace(cwa_settings={"auto_zip_backups": True}))
    import os
    for name in ("one.epub", "two.epub"):
        (tmp_path / "imported" / name).write_text(name)
        os.utime(tmp_path / "imported" / name, (0, 0))      # a copy keeps the date of the original
        zipper = auto_zip.AutoZipper()
        assert zipper.zip_todays_books()
        zipper.remove_zipped_files()
    found = [Path(n).name for z in (tmp_path / "imported").iterdir() for n in zipfile.ZipFile(z).namelist()]
    assert sorted(found) == ["one.epub", "two.epub"]


# ── Restore Calibre database ──────────────────────────────────────────────
def _database(path, title):
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE books (title TEXT)")
    con.execute("INSERT INTO books VALUES (?)", (title,))
    con.commit()
    return con


def _titles(path):
    con = sqlite3.connect(path)
    try:
        return [t for t, in con.execute("SELECT title FROM books")]
    finally:
        con.close()


def test_a_backup_has_the_changes_still_in_the_wal_file(tmp_path):
    live = _database(tmp_path / "metadata.db", "New")
    restore.back_up_database(str(tmp_path / "metadata.db"), str(tmp_path / "backup.db"))
    assert _titles(tmp_path / "backup.db") == ["New"]
    live.close()


def test_a_damaged_database_is_backed_up_as_it_is(tmp_path):
    (tmp_path / "metadata.db").write_bytes(b"not a database" * 500)
    restore.back_up_database(str(tmp_path / "metadata.db"), str(tmp_path / "backup.db"))
    assert (tmp_path / "backup.db").read_bytes() == b"not a database" * 500
    assert not restore.is_healthy(str(tmp_path / "metadata.db"))


def test_open_connections_see_the_rebuilt_database(tmp_path):
    live = _database(tmp_path / "metadata.db", "Old")
    _database(tmp_path / "rebuilt.db", "Rebuilt").close()
    assert restore.replace_contents(str(tmp_path / "rebuilt.db"), str(tmp_path / "metadata.db")) is True
    assert live.execute("SELECT title FROM books").fetchall() == [("Rebuilt",)]
    live.execute("INSERT INTO books VALUES ('Added')")
    live.commit()
    live.close()
    assert _titles(tmp_path / "metadata.db") == ["Rebuilt", "Added"]


def test_an_unreadable_database_is_replaced(tmp_path):
    (tmp_path / "metadata.db").write_bytes(b"\0" * 8192)
    (tmp_path / "metadata.db-wal").write_bytes(b"junk")
    _database(tmp_path / "rebuilt.db", "Rebuilt").close()
    assert restore.replace_contents(str(tmp_path / "rebuilt.db"), str(tmp_path / "metadata.db")) is False
    assert _titles(tmp_path / "metadata.db") == ["Rebuilt"]


def test_the_rebuild_never_points_calibre_at_the_live_database(tmp_path):
    calibre = tmp_path / "calibre-debug"
    calibre.write_text(f"#!{sys.executable}\nimport os, shutil, sys\n"
                       "print(os.environ.get('CALIBRE_OVERRIDE_DATABASE_PATH'))\n"
                       f"shutil.copy({str(tmp_path / 'made.db')!r}, os.path.join(sys.argv[4], 'metadata.db'))\n")
    calibre.chmod(0o755)
    _database(tmp_path / "made.db", "Rebuilt").close()
    (tmp_path / "out").mkdir()
    rebuilt, output = restore.rebuild(str(calibre), str(tmp_path), str(tmp_path / "out"),
                                      {"CALIBRE_OVERRIDE_DATABASE_PATH": "/live/metadata.db"})
    assert output.strip() == "None"
    assert _titles(rebuilt) == ["Rebuilt"]


@pytest.mark.parametrize("damaged", [False, True])
def test_books_calibre_cannot_rebuild_are_noticed(tmp_path, damaged):
    paths = ["Author/Kept (1)", "Author/Without opf (2)", "Author/No files (3)"]
    for path in paths[:2] + ["Author/Deleted from the library (4)"]:
        (tmp_path / path).mkdir(parents=True)
        (tmp_path / path / "book.epub").touch()
    (tmp_path / paths[2]).mkdir()
    (tmp_path / paths[2] / "cover.jpg").touch()
    for name, books in (("metadata.db", paths), ("rebuilt.db", paths[:1])):
        con = sqlite3.connect(tmp_path / name)
        con.execute("CREATE TABLE books (path TEXT)")
        con.executemany("INSERT INTO books VALUES (?)", [(p,) for p in books])
        con.commit()
        con.close()
    if damaged:
        (tmp_path / "metadata.db").write_bytes(b"not a database" * 500)
    missing = restore.left_out(str(tmp_path / "metadata.db"), str(tmp_path / "rebuilt.db"), str(tmp_path))
    # without the old database there is no telling a deleted book's folder from a lost book
    assert missing == (["Author/Deleted from the library (4)"] if damaged else []) + [paths[1]]
