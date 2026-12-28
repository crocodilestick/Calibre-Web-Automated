# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Auto metadata fetch moves the book to its new folder and file names (#1692)."""

from types import SimpleNamespace

import pytest

from cps import helper, metadata_helper

pytestmark = pytest.mark.unit


class _Settings(dict):
    def get(self, key, default=None):
        return key in ("auto_metadata_update_title", "auto_metadata_update_authors")


class _CwaDb:
    def get_cwa_settings(self):
        return _Settings()


class _Session:
    def __init__(self):
        self.added = []
        self.events = []

    def add(self, item):
        self.added.append(item)

    def flush(self):
        self.events.append("flush")

    def commit(self):
        self.events.append("commit")

    def rollback(self):
        self.events.append("rollback")


def _apply(monkeypatch, book, metadata):
    monkeypatch.setattr(metadata_helper, "CWA_DB", _CwaDb)
    moves = []
    monkeypatch.setattr(helper, "update_dir_structure",
                        lambda book_id, path, author: moves.append((book_id, author)) or False)
    session = _Session()
    instance = SimpleNamespace(session=session, get_author_by_name=lambda name: None)
    assert metadata_helper._apply_metadata_to_book(book, metadata, instance)
    return moves, session


def test_new_title_and_author_move_the_files(monkeypatch):
    anon = SimpleNamespace(name="Anonymous", sort="Anonymous")
    book = SimpleNamespace(id=16, title="Series 2 - Example Title - Jane Doe", authors=[anon],
                           author_sort="Anonymous")
    metadata = SimpleNamespace(title="Example Title", authors=["Jane Doe"])
    moves, session = _apply(monkeypatch, book, metadata)
    assert moves == [(16, "Jane Doe")]
    assert session.events == ["flush", "commit"]
    assert book.authors[0].sort == "Doe, Jane"
    assert book.author_sort == "Doe, Jane"


def test_unchanged_title_and_author_leave_the_files(monkeypatch):
    jane = SimpleNamespace(name="Jane Doe", sort="Doe, Jane")
    book = SimpleNamespace(id=3, title="Example Title", authors=[jane], author_sort="Doe, Jane")
    metadata = SimpleNamespace(title="Example Title", authors=["Jane Doe"])
    monkeypatch.setattr(metadata_helper, "CWA_DB", _CwaDb)
    moves = []
    monkeypatch.setattr(helper, "update_dir_structure", lambda *a: moves.append(a) or False)
    instance = SimpleNamespace(session=_Session(), get_author_by_name=lambda name: jane)
    metadata_helper._apply_metadata_to_book(book, metadata, instance)
    assert moves == []
