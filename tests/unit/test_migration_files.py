# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Finding the other app's files below the folder that holds them here: cps/migration/files.py."""

import unicodedata

import pytest

from cps.migration.files import Files
from cps.migration.model import BookFile
from cps.progress_syncing.checksums import calculate_koreader_partial_md5

pytestmark = pytest.mark.unit


def _put(folder, path, text):
    file = folder / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text * 500)
    return str(file), [calculate_koreader_partial_md5(str(file))]


def _find(files, path, checksums=()):
    return files.find(BookFile(id="1", path=path, fmt="EPUB", checksums=list(checksums)))


@pytest.mark.parametrize("first", ["books", "comics"])
def test_the_same_path_in_two_libraries(tmp_path, first):
    """/books is mounted as "ebooks" here, /comics under its own name."""
    book, book_sum = _put(tmp_path, "ebooks/Ann/Emma.epub", "book")
    comic, comic_sum = _put(tmp_path, "comics/Ann/Emma.epub", "comic")
    asked = [("/books/Ann/Emma.epub", book_sum, book), ("/comics/Ann/Emma.epub", comic_sum, comic)]
    files = Files(tmp_path)
    for path, checksums, here in asked if first == "books" else reversed(asked):
        assert _find(files, path, checksums) == here


def test_the_longest_match_wins_whatever_was_found_before(tmp_path):
    other, _ = _put(tmp_path, "a/Ann/Plain.epub", "plain")
    _put(tmp_path, "a/Ann/Emma.epub", "one")
    right, _ = _put(tmp_path, "comics/Ann/Emma.epub", "two")
    files = Files(tmp_path)
    assert _find(files, "/books/Ann/Plain.epub") == other
    assert _find(files, "/comics/Ann/Emma.epub") == right


def test_a_file_that_changed_since_is_still_found_by_its_path_but_not_by_its_name(tmp_path):
    here, _ = _put(tmp_path, "ebooks/Ann/Emma.epub", "edited since")
    loose, checksums = _put(tmp_path, "ebooks/Loose.epub", "loose")
    files = Files(tmp_path)
    assert _find(files, "/books/Ann/Emma.epub", ["0" * 32]) == here
    assert _find(files, "/books/Loose.epub", checksums) == loose
    assert _find(files, "/books/Loose.epub", ["0" * 32]) is None
    assert _find(files, "/books/Ann/Gone.epub") is None
    assert _find(files, "/books/../Ann/Emma.epub") is None


@pytest.mark.parametrize("here,there", [("NFC", "NFD"), ("NFD", "NFC")])
def test_accents_written_the_other_way(tmp_path, here, there):
    path, _ = _put(tmp_path, "ebooks/" + unicodedata.normalize(here, "Zoë/Café.epub"), "text")
    assert _find(Files(tmp_path), "/books/" + unicodedata.normalize(there, "Zoë/Café.epub")) == path
