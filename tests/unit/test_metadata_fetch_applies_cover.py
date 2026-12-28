# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Auto metadata fetch applies the provider's cover when enabled (#1117)."""

import os
from types import SimpleNamespace

import pytest

from cps import helper, metadata_helper

pytestmark = pytest.mark.unit


def _settings(smart):
    values = {"auto_metadata_update_cover": True, "auto_metadata_smart_application": smart}

    class _Settings(dict):
        def get(self, key, default=None):
            return values.get(key, False)
    return _Settings()


class _Session:
    def __init__(self):
        self.events = []

    def add(self, item):
        pass

    def flush(self):
        self.events.append("flush")

    def commit(self):
        self.events.append("commit")

    def rollback(self):
        self.events.append("rollback")


def _apply(monkeypatch, book, smart=False, result=(True, None)):
    monkeypatch.setattr(metadata_helper, "CWA_DB",
                        lambda: SimpleNamespace(get_cwa_settings=lambda: _settings(smart)))
    monkeypatch.setattr(metadata_helper.cwa_paths, "library_dir", lambda: "/calibre-library")
    calls = []
    monkeypatch.setattr(helper, "save_cover_from_url",
                        lambda url, path: calls.append((url, path)) or result)
    session = _Session()
    metadata = SimpleNamespace(cover="https://covers.example/1.jpg")
    applied = metadata_helper._apply_metadata_to_book(
        book, metadata, SimpleNamespace(session=session))
    return applied, calls, session


def _book(has_cover):
    return SimpleNamespace(id=7, path="Jane Doe/Example (7)", has_cover=has_cover,
                           authors=[], last_modified=None)


def test_cover_is_downloaded_into_the_book_folder(monkeypatch):
    book = _book(has_cover=1)
    applied, calls, session = _apply(monkeypatch, book)
    assert applied
    assert len(calls) == 1
    url, path = calls[0]
    assert url == "https://covers.example/1.jpg"
    assert os.path.isabs(path) and path.endswith("Jane Doe/Example (7)")
    assert book.has_cover == 1 and book.last_modified is not None
    assert session.events == ["commit"]


def test_smart_mode_keeps_an_existing_cover(monkeypatch):
    applied, calls, _ = _apply(monkeypatch, _book(has_cover=1), smart=True)
    assert not applied and calls == []


def test_smart_mode_fills_a_missing_cover(monkeypatch):
    book = _book(has_cover=0)
    applied, calls, _ = _apply(monkeypatch, book, smart=True)
    assert applied and len(calls) == 1 and book.has_cover == 1


def test_failed_download_changes_nothing(monkeypatch):
    book = _book(has_cover=0)
    applied, calls, session = _apply(monkeypatch, book, result=(False, "HTTP 404"))
    assert not applied and len(calls) == 1
    assert book.has_cover == 0 and "commit" not in session.events
