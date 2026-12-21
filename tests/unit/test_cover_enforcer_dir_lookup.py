# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests ensuring Enforcer.get_book_dir_from_log avoids full-library os.walk."""

import importlib
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def _import_cover_enforcer():
    if "cover_enforcer" in sys.modules:
        return sys.modules["cover_enforcer"]
    lock_file = os.path.join(tempfile.gettempdir(), "cover_enforcer.lock")
    if os.path.exists(lock_file):
        os.remove(lock_file)
    return importlib.import_module("cover_enforcer")


def _make_metadata_db(db_dir: Path, rows: list[tuple[int, str]]) -> None:
    db_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_dir / "metadata.db")
    try:
        con.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, path TEXT)")
        con.executemany("INSERT INTO books (id, path) VALUES (?, ?)", rows)
        con.commit()
    finally:
        con.close()


def _make_enforcer(ce, library_dir: Path, split_library=None, unicode_filename=False):
    enf = ce.Enforcer.__new__(ce.Enforcer)
    enf.args = SimpleNamespace(verbose=False)
    enf.calibre_library = str(library_dir)
    enf.split_library = split_library
    enf.unicode_filename = unicode_filename
    enf.supported_formats = ["epub", "azw3"]
    return enf


def test_db_path_hit_with_epub_skips_library_walk(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()
    lib = tmp_path / "library"
    book_dir = lib / "Jane Doe" / "Test Book (42)"
    book_dir.mkdir(parents=True)
    (book_dir / "Test Book - Jane Doe.epub").write_bytes(b"epub")
    _make_metadata_db(lib, [(42, "Jane Doe/Test Book (42)")])

    enf = _make_enforcer(ce, lib)
    real_walk = os.walk

    def guarded_walk(top, *args, **kwargs):
        if os.path.normpath(str(top)) == os.path.normpath(str(lib)):
            raise AssertionError("get_book_dir_from_log must not walk the entire calibre_library on DB hit")
        return real_walk(top, *args, **kwargs)

    monkeypatch.setattr(os, "walk", guarded_walk)

    resolved = enf.get_book_dir_from_log({"book_id": "42", "title": "Test Book", "authors": "Jane Doe"})
    assert os.path.normpath(resolved) == os.path.normpath(str(book_dir))


def test_db_path_hit_for_pdf_only_book_skips_library_walk(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()
    lib = tmp_path / "library"
    book_dir = lib / "Jane Doe" / "Manual (99)"
    book_dir.mkdir(parents=True)
    (book_dir / "Manual - Jane Doe.pdf").write_bytes(b"%PDF-1.4")
    _make_metadata_db(lib, [(99, "Jane Doe/Manual (99)")])

    enf = _make_enforcer(ce, lib)
    real_walk = os.walk

    def guarded_walk(top, *args, **kwargs):
        if os.path.normpath(str(top)) == os.path.normpath(str(lib)):
            raise AssertionError("PDF-only book with valid DB path must not trigger full-library walk")
        return real_walk(top, *args, **kwargs)

    monkeypatch.setattr(os, "walk", guarded_walk)

    resolved = enf.get_book_dir_from_log({"book_id": "99", "title": "Manual", "authors": "Jane Doe"})
    assert os.path.normpath(resolved) == os.path.normpath(str(book_dir))


def test_split_library_resolves_without_walking_books_dir(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()
    db_dir = tmp_path / "local_db"
    books_dir = tmp_path / "nas_books"
    book_dir = books_dir / "Author One" / "Split Book (7)"
    book_dir.mkdir(parents=True)
    (book_dir / "Split Book - Author One.epub").write_bytes(b"epub")
    _make_metadata_db(db_dir, [(7, "Author One/Split Book (7)")])

    enf = _make_enforcer(
        ce,
        books_dir,
        split_library={"db_path": str(db_dir), "split_path": str(books_dir)},
    )
    real_walk = os.walk

    def guarded_walk(top, *args, **kwargs):
        if os.path.normpath(str(top)) == os.path.normpath(str(books_dir)):
            raise AssertionError("Split-library DB hit must not walk the remote books root")
        return real_walk(top, *args, **kwargs)

    monkeypatch.setattr(os, "walk", guarded_walk)

    resolved = enf.get_book_dir_from_log({"book_id": "7", "title": "Split Book", "authors": "Author One"})
    assert os.path.normpath(resolved) == os.path.normpath(str(book_dir))


def test_missing_db_and_reconstructed_paths_falls_back_to_walk(tmp_path):
    ce = _import_cover_enforcer()
    lib = tmp_path / "library"
    actual_dir = lib / "Renamed Author" / "Moved Title (123)"
    actual_dir.mkdir(parents=True)
    (actual_dir / "Moved Title - Renamed Author.epub").write_bytes(b"epub")
    _make_metadata_db(lib, [(123, "Old Author/Old Title (123)")])

    enf = _make_enforcer(ce, lib)
    resolved = enf.get_book_dir_from_log({"book_id": "123", "title": "Old Title", "authors": "Old Author"})
    assert os.path.normpath(resolved) == os.path.normpath(str(actual_dir))
