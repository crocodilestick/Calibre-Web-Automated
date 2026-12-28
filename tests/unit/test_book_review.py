# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""scripts/book_review.py: the rows ingest and the metadata fetch write for the Review page."""

import sqlite3

import pytest

import book_review
from cps import ub

pytestmark = pytest.mark.unit


@pytest.fixture
def dbs(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CWA_APP_DB_PATH", str(tmp_path / "app.db"))
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    ub.BookReview.__table__.create(engine)
    ub.BookReviewFloor.__table__.create(engine)
    metadata_db = tmp_path / "metadata.db"
    con = sqlite3.connect(metadata_db)
    con.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, uuid TEXT)")
    con.executemany("INSERT INTO books VALUES (?, ?)", [(i, f"uuid-{i}") for i in range(1, 1201)])
    con.commit()
    con.close()
    return str(metadata_db)


def _rows(where="1=1"):
    con = sqlite3.connect(book_review.paths.app_db_path())
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(f"SELECT * FROM book_review WHERE {where} ORDER BY book_id")]
    con.close()
    return rows


def _entry(book_id, merged=False, path="/ingest/a.epub", **kwargs):
    return {**book_review.origin(path, "/ingest", **kwargs), "book_id": book_id, "merged": merged}


@pytest.mark.parametrize("path, kwargs, source, uploaded_by, uploader, filename", [
    ("/ingest/Dune.epub", {}, "folder", None, None, "Dune.epub"),
    ("/ingest/anna/Dune.epub", {}, "folder", None, "anna", "Dune.epub"),
    ("/ingest/new_7_20261222_211500_123456_Dune.epub", {}, "upload", 7, None, "Dune.epub"),
    ("/ingest/Dune.epub", {"uploaded_by": 3}, "upload", 3, None, "Dune.epub"),
    ("/ingest/Dune.epub", {"client_ref": "r1"}, "request", None, None, "Dune.epub"),
    ("/ingest/new_7_wonders.epub", {}, "folder", None, None, "new_7_wonders.epub"),
])
def test_origin(path, kwargs, source, uploaded_by, uploader, filename):
    got = book_review.origin(path, "/ingest", **kwargs)
    assert (got["source"], got["uploaded_by"], got["uploader"], got["filename"]) == (
        source, uploaded_by, uploader, filename)


def test_a_large_batch_is_recorded_once_per_book(dbs):
    assert book_review.record_imports([_entry(i) for i in range(1, 1201)] + [_entry(5, merged=True)], dbs) == 1200
    rows = _rows()
    assert len(rows) == 1200
    assert rows[4]["merged"] == 0        # new in this batch, whatever joined it afterwards
    assert rows[0]["book_uuid"] == "uuid-1"


def test_books_no_longer_in_the_library_are_left_out(dbs):
    assert book_review.record_imports([_entry(1), _entry(99999)], dbs) == 1


def test_a_second_file_keeps_a_waiting_books_row(dbs):
    book_review.record_imports([_entry(1)], dbs)
    first = _rows()[0]
    assert book_review.record_imports([_entry(1, merged=True, path="/ingest/other.epub")], dbs) == 0
    assert _rows() == [first]


def test_a_reviewed_book_waits_again_after_a_merge(dbs):
    book_review.record_imports([_entry(1)], dbs)
    con = sqlite3.connect(book_review.paths.app_db_path())
    con.execute("UPDATE book_review SET reviewed_at = 'x', redo = '{}'")
    con.commit()
    con.close()
    assert book_review.record_imports([_entry(1, merged=True)], dbs) == 1
    row = _rows()[0]
    assert (row["reviewed_at"], row["redo"], row["merged"]) == (None, None, 1)


def test_missing_app_db_or_table_never_raises_or_creates_one(tmp_path, monkeypatch, dbs):
    missing = tmp_path / "elsewhere" / "app.db"
    monkeypatch.setenv("CWA_APP_DB_PATH", str(missing))
    assert book_review.record_imports([_entry(1)], dbs) == 0
    assert not missing.exists()
    old = tmp_path / "old.db"
    sqlite3.connect(old).execute("CREATE TABLE user (id INTEGER)")
    monkeypatch.setenv("CWA_APP_DB_PATH", str(old))
    assert book_review.record_imports([_entry(1)], dbs) == 0


def test_clean_drops_old_rows_and_rows_of_deleted_books(dbs):
    book_review.record_imports([_entry(i) for i in range(1, 6)], dbs)
    con = sqlite3.connect(book_review.paths.app_db_path())
    con.execute("UPDATE book_review SET added_at = '2020-01-01T00:00:00Z' WHERE book_id IN (1, 2, 3)")
    con.execute("UPDATE book_review SET reviewed_at = strftime('%Y-%m-%dT%H:%M:%SZ') WHERE book_id = 2")
    con.execute("UPDATE book_review SET added_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-1 day'), "
                "book_uuid = 'gone' WHERE book_id = 4")
    con.execute("UPDATE book_review SET book_uuid = 'too new to judge' WHERE book_id = 5")
    con.commit()
    con.close()
    assert book_review.clean(dbs) == 3
    assert [r["book_id"] for r in _rows()] == [2, 5]      # 2 was reviewed just now


def test_clean_leaves_the_list_alone_when_the_library_cannot_be_read(dbs, tmp_path):
    book_review.record_imports([_entry(1)], dbs)
    assert book_review.clean(str(tmp_path / "missing.db")) == 0
    assert len(_rows()) == 1
