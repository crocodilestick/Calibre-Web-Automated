# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Unit tests for the book lookup behind the cover routes (#1509).

Serving a cover reads the book's id, path and has_cover. The relationships on
db.Books are lazy='selectin' (templates read them after the session has closed,
#1067), so a query that returns a Books row also runs one SELECT per relationship.
On a page of covers that is ten or more statements per cover, one cover at a time.
get_book_for_cover() must stay at one statement, keep the visibility filter, and
leave a book that a later full load can still complete.
"""

from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from cps import db, helper

pytestmark = pytest.mark.unit


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A CalibreDB over a two-book library: one visible, one tagged 'hidden'."""
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _attach(dbapi_connection, _record):
        dbapi_connection.execute("attach database ? as calibre", (str(tmp_path / "metadata.db"),))

    db.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    now = datetime(2024, 1, 1)
    ids = {}
    for title, tag in (("Visible", "fiction"), ("Hidden", "hidden")):
        book = db.Books(title, title, "Author", now, now, "1.0", now, "Author/" + title, True, [], [])
        book.authors.append(db.Authors("Author of " + title, "Author"))
        book.tags.append(db.Tags(tag))
        session.add(book)
        session.flush()
        ids[title] = book.id
    session.commit()
    session.expunge_all()

    monkeypatch.setattr(db.CalibreDB, "session_factory", None)
    calibre = db.CalibreDB.__new__(db.CalibreDB)
    calibre.session = session
    # Stands in for the per-user filter: common_filters() reads current_user.
    monkeypatch.setattr(calibre, "common_filters",
                        lambda allow_show_archived=False: ~db.Books.tags.any(db.Tags.name == "hidden"),
                        raising=False)

    statements = []
    event.listen(engine, "before_cursor_execute",
                 lambda conn, cursor, statement, *args: statements.append(statement))
    yield calibre, ids, statements
    session.close()
    engine.dispose()


def test_cover_lookup_runs_one_statement(library):
    calibre, ids, statements = library

    book = calibre.get_book_for_cover(ids["Visible"], allow_show_archived=True)

    # everything get_book_cover_internal() reads, without a further query
    assert (book.id, book.path, book.has_cover) == (ids["Visible"], "Author/Visible", True)
    assert len(statements) == 1, statements


def test_cover_lookup_keeps_the_visibility_filter(library):
    calibre, ids, _ = library

    assert calibre.get_book_for_cover(ids["Hidden"], allow_show_archived=True) is None


def test_later_full_load_completes_the_book(library):
    """The session keeps the cover lookup's partly loaded book. A later
    get_filtered_book() for the same id must still fill in the relationships, so
    reading them once the book is detached does not raise (#1067, #1536)."""
    calibre, ids, _ = library
    partial = calibre.get_book_for_cover(ids["Visible"], allow_show_archived=True)

    book = calibre.get_filtered_book(ids["Visible"], allow_show_archived=True)
    calibre.session.expunge(book)

    assert book is partial
    assert [author.name for author in book.authors] == ["Author of Visible"]
    assert [tag.name for tag in book.tags] == ["fiction"]
    assert book.title == "Visible"


def test_get_book_cover_uses_the_cover_lookup():
    with patch.object(helper, "calibre_db") as calibre, \
            patch.object(helper, "get_book_cover_internal", return_value="response") as internal:
        assert helper.get_book_cover(42, 2) == "response"

    calibre.get_book_for_cover.assert_called_once_with(42, allow_show_archived=True)
    calibre.get_filtered_book.assert_not_called()
    internal.assert_called_once_with(calibre.get_book_for_cover.return_value, resolution=2)
