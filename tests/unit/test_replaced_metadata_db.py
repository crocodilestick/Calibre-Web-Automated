# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""metadata.db swapped for another file while CWA has it open, as a sync tool does (#1701).
The old file's -wal must not be laid over the new file."""

import os
import sqlite3
import sys

import pytest

from cps.library import writer

pytestmark = [pytest.mark.unit,
              pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")]


@pytest.fixture
def library(tmp_path, monkeypatch):
    """An open library in WAL mode with a change that is only in the -wal so far."""
    monkeypatch.setattr(writer.tempfile, "gettempdir", lambda: str(tmp_path))
    path = str(tmp_path / "metadata.db")
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE books (title)")
    con.execute("INSERT INTO books VALUES ('old')")
    con.commit()
    writer.remember_db_files(path)
    yield path, con
    con.close()


def _swap(path):
    new = sqlite3.connect(path + ".new")
    new.execute("CREATE TABLE books (title)")
    new.execute("INSERT INTO books VALUES ('new')")
    new.commit()
    new.close()
    os.replace(path + ".new", path)


def _titles(path):
    con = sqlite3.connect(path)
    try:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        return [t for (t,) in con.execute("SELECT title FROM books")]
    finally:
        con.close()


def test_the_new_file_is_read_as_it_is(library):
    path, con = library
    _swap(path)
    assert writer.drop_wal_of_replaced_db(path)
    assert _titles(path) == ["new"]
    con.close()  # the last connection to the old file must not touch the new one
    assert _titles(path) == ["new"]


def test_a_second_process_leaves_the_new_wal_alone(library):
    path, __ = library
    _swap(path)
    assert writer.drop_wal_of_replaced_db(path)
    newer = sqlite3.connect(path)
    newer.execute("PRAGMA journal_mode=WAL")
    newer.execute("INSERT INTO books VALUES ('saved after the swap')")
    newer.commit()
    assert not writer.drop_wal_of_replaced_db(path)
    assert _titles(path) == ["new", "saved after the swap"]
    newer.close()


def test_the_wal_of_the_library_in_use_is_never_removed(library, monkeypatch):
    path, con = library
    assert not writer.drop_wal_of_replaced_db(path)
    # A share where the inode number of an open file changes: nothing was deleted.
    real = writer._file_id
    monkeypatch.setattr(writer, "_file_id", lambda p: [1, 2] if p == path else real(p))
    assert not writer.drop_wal_of_replaced_db(path)
    assert os.path.exists(path + "-wal")
    assert con.execute("SELECT title FROM books").fetchall() == [("old",)]
