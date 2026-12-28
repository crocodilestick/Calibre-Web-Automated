# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A book KOReader or a Kobo reports finished must show as read when "Read status"
is linked to a calibre column (#1469): the web UI reads the column, not ub.ReadBook."""

from types import SimpleNamespace

import pytest

from cps import helper

pytestmark = pytest.mark.unit


class FakeColumn:
    book = object()  # stands in for the SQLAlchemy column in filter()

    def __init__(self, value=None, book=None):
        self.value = value
        self.book_id = book


class FakeSession:
    def __init__(self, existing=None):
        self.existing = existing
        self.added = []
        self.commits = 0

    def query(self, _cls):
        session = self

        class Q:
            def filter(self, *_a):
                return self

            def first(self):
                return session.existing
        return Q()

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass


@pytest.fixture
def linked(monkeypatch):
    def setup(column=7, existing=None):
        session = FakeSession(existing)
        monkeypatch.setattr(helper, "config", SimpleNamespace(config_read_column=column))
        monkeypatch.setattr(helper.db, "cc_classes", {7: FakeColumn}, raising=False)
        monkeypatch.setattr(helper, "calibre_db", SimpleNamespace(session=session))
        return session
    return setup


def test_no_linked_column_does_nothing(linked):
    session = linked(column=0)
    assert helper.mirror_read_status_to_column(5, True) is False
    assert session.commits == 0


def test_finished_creates_the_column_value(linked):
    session = linked()
    assert helper.mirror_read_status_to_column(5, True) is True
    assert session.added[0].value is True and session.added[0].book_id == 5
    assert session.commits == 1


def test_reopened_book_clears_the_value(linked):
    row = FakeColumn(value=True, book=5)
    session = linked(existing=row)
    assert helper.mirror_read_status_to_column(5, False) is True
    assert row.value is False


def test_unchanged_value_is_not_rewritten(linked):
    session = linked(existing=FakeColumn(value=True, book=5))
    assert helper.mirror_read_status_to_column(5, True) is False
    assert session.commits == 0


def test_unfinished_without_a_row_adds_nothing(linked):
    session = linked()
    assert helper.mirror_read_status_to_column(5, False) is False
    assert session.added == []


def test_missing_column_is_logged_not_raised(linked, monkeypatch):
    linked(column=99)
    assert helper.mirror_read_status_to_column(5, True) is False
