# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The EPUB fixer replaces a book in one step: stopping it halfway leaves the old book."""

import sys
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))


def _fixer(files):
    from kindle_epub_fixer import EPUBFixer
    fixer = EPUBFixer.__new__(EPUBFixer)
    fixer.files, fixer.binary_files, fixer.file_target_encodings = files, {}, {}
    return fixer


def test_a_write_that_stops_halfway_keeps_the_old_book(tmp_path):
    book = tmp_path / "b.epub"
    book.write_bytes(b"old book")
    with pytest.raises(AttributeError):
        _fixer({"a.xhtml": "fine", "b.xhtml": None}).write_epub(str(book))
    assert book.read_bytes() == b"old book"
    assert [p.name for p in tmp_path.iterdir()] == ["b.epub"]


def test_a_complete_write_replaces_it(tmp_path):
    book = tmp_path / "b.epub"
    book.write_bytes(b"old book")
    book.chmod(0o640)
    _fixer({"mimetype": "application/epub+zip", "a.xhtml": "new"}).write_epub(book)
    assert zipfile.ZipFile(book).read("a.xhtml") == b"new"
    assert book.stat().st_mode & 0o777 == 0o640
