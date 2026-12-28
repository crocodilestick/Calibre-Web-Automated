# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Authors in author_sort order without extra queries (cps/db.py _ordered_authors), and
the combined rows keep the session clean so read pages don't flush."""

from types import SimpleNamespace as NS

import pytest

from cps import db

pytestmark = pytest.mark.unit


def _a(i, sort):
    return NS(id=i, sort=sort, name=sort)


def test_follows_author_sort():
    smith, jones, lee = _a(1, "Smith, Ann"), _a(2, "Jones, Bob"), _a(3, "Lee, Cy")
    book = NS(authors=[smith, jones, lee], author_sort="Lee, Cy & Smith, Ann & Jones, Bob")
    assert [a.id for a in db._ordered_authors(book)] == [3, 1, 2]


def test_unnamed_authors_follow_in_stored_order():
    smith, jones, lee = _a(1, "Smith, Ann"), _a(2, "Jones, Bob"), _a(3, "Lee, Cy")
    book = NS(authors=[smith, jones, lee], author_sort="Jones, Bob & Nobody, X")
    assert [a.id for a in db._ordered_authors(book)] == [2, 1, 3]


def test_empty_and_blank_sort():
    assert db._ordered_authors(NS(authors=[], author_sort="")) == []
    one = _a(1, "A")
    assert db._ordered_authors(NS(authors=[one], author_sort=None)) == [one]
    assert db._ordered_authors(NS(authors=[one], author_sort=" & ")) == [one]


def test_same_sort_twice_keeps_both():
    a, b = _a(1, "Doe, J"), _a(2, "Doe, J")
    assert [x.id for x in db._ordered_authors(NS(authors=[b, a], author_sort="Doe, J"))] == [2, 1]


def test_combined_rows_are_not_marked_dirty():
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    engine = create_engine("sqlite://", poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _attach(dbapi_con, _record):
        dbapi_con.execute("ATTACH DATABASE ':memory:' AS calibre")
    db.Base.metadata.create_all(engine)
    with Session(engine) as session:
        b = db.Books(title="T", sort="T", author_sort="Lee, Cy & Smith, Ann", timestamp=None,
                     pubdate=None, series_index="1.0", last_modified=None, path="p", has_cover=0,
                     authors=None, tags=None)
        b.authors = [db.Authors("Ann Smith", "Smith, Ann"), db.Authors("Cy Lee", "Lee, Cy")]
        session.add(b)
        session.commit()
        book = session.query(db.Books).first()
        calibre = db.CalibreDB.__new__(db.CalibreDB)
        calibre.ensure_session = lambda: None
        rows = calibre.order_authors([NS(Books=book)], list_return=True, combined=True)
        assert [a.name for a in rows[0].Books.authors] == ["Cy Lee", "Ann Smith"]
        assert not session.dirty


def test_author_sort_in_display_order_falls_back_to_names():
    # #1079: another tool wrote author_sort as display names.
    smith, jones = NS(id=1, sort="Smith, Ann", name="Ann Smith"), NS(id=2, sort="Jones, Bob", name="Bob Jones")
    book = NS(authors=[smith, jones], author_sort="Bob Jones & Ann Smith")
    assert [a.id for a in db._ordered_authors(book)] == [2, 1]
