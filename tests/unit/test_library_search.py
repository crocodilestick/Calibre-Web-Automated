# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Unit tests for the simple search of the library (CalibreDB.get_search_results).

It has to find a book by any of its names, page the result in the requested order and
keep the ids of the whole result, without running lower() for every name of every book.
"""

import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, true
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cps import db, ub

pytestmark = pytest.mark.unit

# Some tests reload SQLAlchemy; its lazy imports must keep finding the copy cps.db was built with
SQLALCHEMY = {name: module for name, module in sys.modules.items() if name.split(".")[0] == "sqlalchemy"}

USER = SimpleNamespace(id=1)
CONFIG = SimpleNamespace(config_read_column=0, config_columns_to_ignore=None)

# id: title, authors, tag, series, publisher
LIBRARY = {
    1: ("Válka s mloky", ["Karel Čapek"], "Sci-fi", None, "Borový"),
    2: ("Good Omens", ["Terry Pratchett", "Neil Gaiman"], "Fantasy", None, "Gollancz"),
    3: ("Mort", ["Terry Pratchett"], "Fantasy", "Discworld", "Gollancz"),
    4: ("Sourcery", ["Terry Pratchett"], "Fantasy", "Discworld", "Gollancz"),
    5: ("The Discworld Companion", ["Stephen Briggs"], "Reference", None, "Gollancz"),
}


def fill(connection):
    """Write LIBRARY to the tables, one row per name: books share authors, tags and so on."""
    ids = {}

    def link(book_id, name, model, table, column):
        if (model, name) not in ids:
            ids[model, name] = len(ids) + 1
            values = {"id": ids[model, name], "name": name, "sort": name}
            connection.execute(model.__table__.insert(),
                               {key: values[key] for key in values if key in model.__table__.c})
        connection.execute(table.insert(), {"book": book_id, column: ids[model, name]})

    for book_id, (title, authors, tag, series, publisher) in LIBRARY.items():
        connection.execute(db.Books.__table__.insert(), {"id": book_id, "title": title, "sort": title})
        for author in authors:
            link(book_id, author, db.Authors, db.books_authors_link, "author")
        link(book_id, tag, db.Tags, db.books_tags_link, "tag")
        link(book_id, publisher, db.Publishers, db.books_publishers_link, "publisher")
        if series:
            link(book_id, series, db.Series, db.books_series_link, "series")
    connection.commit()


@pytest.fixture
def calibre(monkeypatch):
    for name, module in SQLALCHEMY.items():
        monkeypatch.setitem(sys.modules, name, module)
    engine = create_engine("sqlite://", poolclass=StaticPool)
    event.listen(engine, "connect", lambda connection, __: connection.execute("ATTACH ':memory:' AS calibre"))
    db.Base.metadata.create_all(engine)
    for table in (ub.ReadBook, ub.ArchivedBook):
        table.__table__.create(engine)
    calibre = db.CalibreDB(init=True)
    with engine.connect() as connection:
        db._register_sqlite_functions(connection.connection.driver_connection)
        fill(connection)
        session = sessionmaker(bind=connection)()
        monkeypatch.setattr(calibre, "_session", session)
        monkeypatch.setattr(db.CalibreDB, "session_factory", None)
        monkeypatch.setattr(calibre, "ensure_session", lambda: None)
        monkeypatch.setattr(calibre, "create_functions", lambda config=None: None)
        monkeypatch.setattr(calibre, "common_filters", lambda *args, **kwargs: true())
        monkeypatch.setattr(calibre, "order_authors", lambda entries, **kwargs: entries)
        for module in (db, ub):
            monkeypatch.setattr(module, "current_user", USER)
        monkeypatch.setattr(ub, "searched_ids", {})
        yield calibre
        session.close()


def search(calibre, term, *args):
    entries, count, __ = calibre.get_search_results(term, CONFIG, *args)
    return [entry[0].id for entry in entries], count


@pytest.mark.parametrize("term, expected", [
    ("mort", [3]),                          # title
    ("sci-fi", [1]),                        # tag
    ("discworld", [3, 4, 5]),               # series or title, each book once
    ("gaiman", [2]),                        # author
    ("borovy", [1]),                        # publisher, accents don't matter
    ("capek karel", [1]),                   # any order of the parts of a name
    ("pratchett gaiman", [2]),              # each word may belong to another co-author
    ("pratchett capek", []),                # but all of them have to be found
    ("no such book", []),
])
def test_search_finds_books_by_every_name(calibre, term, expected):
    assert search(calibre, term) == (expected, len(expected))


def test_page_keeps_order_and_ids_of_the_whole_result(calibre):
    order = [[db.Books.title.desc()]]
    assert search(calibre, "gollancz", 1, order, 2) == ([4, 3], 4)
    assert ub.searched_ids[USER.id] == [5, 4, 3, 2]


def test_names_are_lowercased_once_not_for_every_book(calibre):
    calls = []
    connection = calibre.session.connection().connection.driver_connection
    connection.create_function("lower", 1, lambda value: calls.append(value) or db.lcase(value))
    search(calibre, "no such book")
    assert calls.count("Terry Pratchett") <= 3   # once per searched word
    assert calls.count("Gollancz") == 1
