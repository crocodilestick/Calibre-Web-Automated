# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The OPDS shelf feed follows the shelf's sort (#1209). KOReader's incremental catalog
sync stops at the first entry it already has, so a new book appended to the end of a
"newest first" shelf was never fetched."""

from types import SimpleNamespace
from urllib.parse import parse_qs

import pytest

from cps import opds
from cps.api.sorting import SHELF_SORT_ORDERS

pytestmark = pytest.mark.unit


class User:
    is_authenticated = True
    is_anonymous = False

    def __init__(self, stored=None, manual=None):
        self.props = {"stored": stored, "man": manual}

    def get_view_property(self, page, prop):
        assert page == "shelf"
        return self.props.get(prop)


@pytest.fixture
def sort_for(monkeypatch):
    def run(user, query=""):
        args = {k: v[0] for k, v in parse_qs(query.lstrip("?")).items()}
        monkeypatch.setattr(opds, "request", SimpleNamespace(args=args))
        return opds._opds_shelf_sort(user, SHELF_SORT_ORDERS)
    return run


def test_query_parameter_wins(sort_for):
    assert sort_for(User(stored="abc"), "?sort=shelfnew") == "shelfnew"


def test_unknown_query_falls_back_to_the_stored_sort(sort_for):
    assert sort_for(User(stored="shelfnew"), "?sort=nope") == "shelfnew"


def test_classic_stored_sort_is_used(sort_for):
    assert sort_for(User(stored="shelfnew")) == "shelfnew"


def test_manual_order_keeps_the_stored_positions(sort_for):
    assert sort_for(User(stored="shelfnew", manual="on")) == "stored"


def test_anonymous_and_unset_use_shelf_order(sort_for):
    anon = User(stored="abc")
    anon.is_anonymous = True
    assert sort_for(anon) == "stored"
    assert sort_for(User()) == "stored"
