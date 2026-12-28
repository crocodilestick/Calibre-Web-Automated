# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Renaming a book moves its folder. The library must never end up pointing at a place the
files are not in: not when two edits rename at once, not when the save fails afterwards."""

import os
import shutil
import sqlite3

import pytest
from sqlalchemy.exc import OperationalError

pytestmark = pytest.mark.unit


@pytest.fixture
def book(api_app):
    """Book 5 with a real file; its row and folder are put back afterwards."""
    from cps import config
    library = config.get_book_path()
    metadata_db = os.path.join(library, "metadata.db")

    def row():
        con = sqlite3.connect(metadata_db)
        try:
            return con.execute("SELECT path, data.name FROM books JOIN data ON data.book = books.id"
                               " WHERE books.id = 5").fetchone()
        finally:
            con.close()

    def stored():
        path, name = row()
        return os.path.join(library, path, name + ".epub")

    first, first_row = stored(), row()
    os.makedirs(os.path.dirname(first), exist_ok=True)
    with open(first, "wb") as f:
        f.write(b"PK book five")
    yield stored
    shutil.rmtree(os.path.join(library, row()[0]), ignore_errors=True)
    con = sqlite3.connect(metadata_db)  # other tests expect the seeded names
    con.create_function("title_sort", 1, lambda t: t)
    con.execute("UPDATE books SET path = ? WHERE id = 5", first_row[:1])
    con.execute("UPDATE data SET name = ? WHERE book = 5", first_row[1:])
    con.commit()
    con.close()


def _rename(client, **fields):
    return client.patch("/api/v1/books/5", json=fields)


def test_a_failed_save_moves_the_files_back(admin_client, book, monkeypatch):
    from cps import editbooks
    before = book()

    def locked(*_args, **_kwargs):
        raise OperationalError("COMMIT", {}, Exception("database is locked"))

    with monkeypatch.context() as patch:
        patch.setattr(editbooks, "commit_book_edit", locked)
        assert _rename(admin_client, title="Never saved").status_code == 500
    assert book() == before
    assert open(before, "rb").read() == b"PK book five"
    folder = os.path.dirname(os.path.dirname(before))
    assert not any(name.startswith("Never saved") for name in os.listdir(folder))


def test_a_book_renamed_by_another_edit_meanwhile_is_found(admin_client, book, monkeypatch):
    """The other edit commits after this request read the book and before it moves anything."""
    from cps import config, helper
    library = config.get_book_path()
    real = helper._reload_location

    def moved_first(local_book):
        old = book()
        new = os.path.join(library, "Anne Nonymous", "Other name (5)", "Other name - Anne Nonymous.epub")
        os.makedirs(os.path.dirname(new))
        os.rename(old, new)
        session = helper.object_session(local_book)
        session.flush()
        # Written past the session, as a commit from another connection would be.
        raw = session.connection()
        raw.exec_driver_sql("UPDATE books SET path = 'Anne Nonymous/Other name (5)' WHERE id = 5")
        raw.exec_driver_sql("UPDATE data SET name = 'Other name - Anne Nonymous' WHERE book = 5")
        real(local_book)

    monkeypatch.setattr(helper, "_reload_location", moved_first)
    assert _rename(admin_client, title="Second name").status_code == 200
    assert "Second name (5)" in book()
    assert open(book(), "rb").read() == b"PK book five"
    monkeypatch.undo()
    assert _rename(admin_client, title="Secret Diary").status_code == 200
