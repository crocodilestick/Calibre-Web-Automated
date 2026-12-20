# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
The hybrid SQL prefilter must group a multi-author record with the
single-author record of the same primary author (#1457).

The prefilter takes the primary author from ``author_sort`` as the text before
the first ``&``. Without a trim that text keeps the space before the ``&``
("hugo, victor "), so it never equals the single-author key ("hugo, victor")
and the pair never reaches the Python stage, which would have grouped it.
"""

import pytest
from sqlalchemy import create_engine, true
from sqlalchemy.orm import sessionmaker

from cps import db, duplicates

pytestmark = pytest.mark.unit

SINGLE = "Hugo, Victor"


@pytest.fixture
def library(monkeypatch):
    engine = create_engine("sqlite://")
    db.Books.__table__.create(engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr(duplicates.calibre_db, "session", session)
    monkeypatch.setattr(duplicates, "get_common_filters", lambda **kwargs: true())

    def add(rows):
        session.execute(db.Books.__table__.insert(),
                        [{"id": i, "title": title, "author_sort": author_sort}
                         for i, (title, author_sort) in enumerate(rows, start=1)])
        session.commit()

    yield add
    session.close()


def candidates(**kwargs):
    kwargs.setdefault("use_title", True)
    kwargs.setdefault("use_author", True)
    return duplicates.find_duplicate_candidate_ids_sql(**kwargs)


@pytest.mark.parametrize("multi_author_sort", [
    "Hugo, Victor & Hapgood, Isabel F.",
    "Hugo, Victor&Hapgood, Isabel F.",
    "Hugo, Victor   &   Hapgood, Isabel F.",
    "Hugo, Victor & Hapgood, Isabel F. & Editor, John",
])
def test_multi_author_record_groups_with_single_author_record(library, multi_author_sort):
    library([
        ("The Hunchback of Notre Dame", SINGLE),
        ("The Hunchback of Notre Dame", multi_author_sort),
    ])
    assert candidates() == {1, 2}


def test_multi_author_record_groups_on_author_only(library):
    library([
        ("Notre-Dame de Paris", SINGLE),
        ("The Hunchback of Notre Dame", "Hugo, Victor & Hapgood, Isabel F."),
    ])
    assert candidates(use_title=False) == {1, 2}


def test_author_prefixed_title_is_stripped_for_multi_author_record(library):
    # The title normaliser strips a leading "<primary author>, " using the same key.
    library([
        ("The Hunchback of Notre Dame", SINGLE),
        ("Hugo, Victor, The Hunchback of Notre Dame", "Hugo, Victor & Hapgood, Isabel F."),
    ])
    assert candidates() == {1, 2}


def test_different_primary_authors_are_not_grouped(library):
    # Control: the prefilter must still be able to say "not a candidate".
    library([
        ("The Hunchback of Notre Dame", SINGLE),
        ("The Hunchback of Notre Dame", "Hapgood, Isabel F. & Hugo, Victor"),
    ])
    assert candidates() == set()
