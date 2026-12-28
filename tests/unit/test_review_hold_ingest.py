# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""scripts/book_review.py: books held for review are hidden from before the import until an
admin approves them, also when the import is killed half way."""

import signal
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import book_review
from cps import ub

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def dbs(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CWA_APP_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    for model in (ub.BookReview, ub.BookReviewFloor):
        model.__table__.create(engine)
    _run(tmp_path / "metadata.db", "CREATE TABLE books (id INTEGER PRIMARY KEY AUTOINCREMENT, uuid TEXT)",
         "CREATE TABLE library_id (id INTEGER PRIMARY KEY, uuid TEXT)", "INSERT INTO library_id VALUES (1, 'lib')",
         *(f"INSERT INTO books (uuid) VALUES ('old-{i}')" for i in range(1, 4)))
    _setting(tmp_path, 1)
    return str(tmp_path / "metadata.db")


def _run(path, *statements):
    con = sqlite3.connect(path)
    rows = [con.execute(s).fetchall() for s in statements][-1]
    con.commit()
    con.close()
    return rows


def _setting(tmp_path, value):
    _run(tmp_path / "cwa.db", "CREATE TABLE IF NOT EXISTS cwa_settings (hold_new_books INT)",
         "DELETE FROM cwa_settings", f"INSERT INTO cwa_settings VALUES ({value})")


def _add(db, uuid):
    return _run(db, f"INSERT INTO books (uuid) VALUES ('{uuid}')", "SELECT MAX(id) FROM books")[0][0]


def _held():
    return dict(_run(book_review.paths.app_db_path(), "SELECT book_id, held FROM book_review"))


def _entry(book_id, merged=False, path="/ingest/anna/a.epub"):
    return {**book_review.origin(path, "/ingest"), "book_id": book_id, "merged": merged}


def test_new_books_are_held_and_books_they_join_are_not(dbs):
    assert book_review.begin_import(dbs) is True
    new = _add(dbs, "new")
    assert book_review.is_held(new)           # before it has a row
    assert not book_review.is_held(2)
    book_review.record_imports([_entry(new), _entry(2, merged=True)], dbs)
    assert book_review.settle_import(dbs)
    assert _held() == {new: 1, 2: 0}
    assert book_review.is_held(new) and not book_review.is_held(2)


def test_with_the_setting_off_nothing_is_held(dbs, tmp_path):
    _setting(tmp_path, 0)
    assert book_review.begin_import(dbs) is False
    new = _add(dbs, "new")
    book_review.record_imports([_entry(new)], dbs)
    book_review.settle_import(dbs)
    assert _held() == {new: 0} and not book_review.is_held(new)


KILLED = """
import os, signal, sqlite3, sys
sys.path.insert(0, sys.argv[2])
import book_review
book_review.begin_import(sys.argv[1])
con = sqlite3.connect(sys.argv[1])
con.execute("INSERT INTO books (uuid) VALUES ('killed')")
con.commit()
os.kill(os.getpid(), signal.SIGKILL)
"""


@pytest.mark.parametrize("still_on", [1, 0])
def test_a_killed_import_leaks_nothing(dbs, tmp_path, still_on):
    done = subprocess.run([sys.executable, "-c", KILLED, dbs, str(REPO / "scripts")], timeout=60)
    assert done.returncode == -signal.SIGKILL
    assert book_review.is_held(4) and _held() == {}
    _setting(tmp_path, still_on)              # switching off does not let it out either
    assert book_review.begin_import(dbs) is bool(still_on)
    assert _held() == {4: 1}
    new = _add(dbs, "new")
    # The retried job finds its book again and now says where it came from.
    book_review.record_imports([_entry(4), _entry(new)], dbs)
    assert book_review.settle_import(dbs)
    assert _held() == {4: 1, new: still_on}
    assert _run(book_review.paths.app_db_path(), "SELECT uploader, filename FROM book_review WHERE book_id = 4") == [
        ("anna", "a.epub")]


def test_start_settles_a_killed_import(dbs, monkeypatch):
    import cwa_ingest_batch
    import cwa_ingest_jobs
    monkeypatch.setattr(cwa_ingest_batch, "writer_module", lambda: type("W", (), {
        "library_db_path": staticmethod(lambda lib: dbs)}))
    book_review.begin_import(dbs)
    new = _add(dbs, "new")
    cwa_ingest_jobs.recover_on_start()
    assert _held() == {new: 1}
    assert _run(book_review.paths.app_db_path(), "SELECT * FROM book_review_floor") == []


def test_rows_that_cannot_be_written_keep_the_books_hidden(dbs, tmp_path):
    book_review.begin_import(dbs)
    new = _add(dbs, "new")
    app_db = tmp_path / "app.db"
    lock = sqlite3.connect(app_db)
    lock.execute("BEGIN IMMEDIATE")
    try:
        real, book_review._app_db = book_review._app_db, lambda: sqlite3.connect(
            f"file:{app_db}?mode=rw", uri=True, timeout=0.05)
        try:
            assert book_review.record_imports([_entry(new)], dbs) == 0
            assert book_review.settle_import(dbs) is False
        finally:
            book_review._app_db = real
    finally:
        lock.rollback()
        lock.close()
    assert book_review.is_held(new)


@pytest.mark.parametrize("break_it", ["DROP TABLE book_review_floor", None])
def test_no_floor_no_import(dbs, tmp_path, break_it):
    if break_it:
        _run(tmp_path / "app.db", break_it)
    else:
        (tmp_path / "app.db").unlink()
    with pytest.raises(book_review.HoldError):
        book_review.begin_import(dbs)
    _setting(tmp_path, 0)
    assert book_review.begin_import(dbs) is False
    assert (tmp_path / "app.db").exists() is bool(break_it)


def test_an_unreadable_setting_stops_the_import(dbs, tmp_path):
    (tmp_path / "cwa.db").write_bytes(b"not a database" * 100)
    with pytest.raises(book_review.HoldError):
        book_review.begin_import(dbs)
    (tmp_path / "cwa.db").unlink()            # no settings at all: nobody turned it on
    assert book_review.begin_import(dbs) is False


def test_a_floor_from_another_library_holds_nothing(dbs):
    book_review.begin_import(dbs)
    _run(dbs, "UPDATE library_id SET uuid = 'other'", "INSERT INTO books (uuid) VALUES ('theirs')")
    assert book_review.settle_import(dbs)
    assert _held() == {}


def test_cleaning_up_never_shows_a_held_book(dbs, tmp_path):
    book_review.begin_import(dbs)
    new = _add(dbs, "new")
    book_review.settle_import(dbs)
    _run(tmp_path / "app.db", "UPDATE book_review SET added_at = '2020-01-01T00:00:00Z'")
    assert book_review.clean(dbs) == 0 and book_review.is_held(new)
    _run(dbs, f"DELETE FROM books WHERE id = {new}")
    assert book_review.clean(dbs) == 1


def test_an_older_table_gets_the_column(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    ub.Base.metadata.create_all(engine)
    _run(tmp_path / "app.db", "DROP TABLE book_review", "DROP TABLE book_review_floor",
         "CREATE TABLE book_review (id INTEGER PRIMARY KEY, book_id INTEGER, book_uuid TEXT, reviewed_at TEXT)")
    ub.add_missing_tables(engine, sessionmaker(bind=engine)())
    assert "held" in {row[1] for row in _run(tmp_path / "app.db", "PRAGMA table_info(book_review)")}
    assert _run(tmp_path / "app.db", "SELECT * FROM book_review_floor") == []


def test_first_start_after_an_upgrade_has_nothing_to_settle(dbs, tmp_path, capsys):
    """The ingest worker can start before the web server has added the table to the old app.db."""
    _run(tmp_path / "app.db", "DROP TABLE book_review_floor")
    assert book_review.settle_import(dbs) is True
    assert capsys.readouterr().out == ""
    # An import that should be held is still refused when the floor can't be saved.
    with pytest.raises(book_review.HoldError):
        book_review.begin_import(dbs)
