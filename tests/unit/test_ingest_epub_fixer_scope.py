# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Kindle EPUB fixer runs on EPUBs only: a PDF used to log "File is not a zip file"."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("name, fixer_on, target, runs", [
    ("book.epub", True, "epub", True),
    ("BOOK.EPUB", True, "epub", True),
    ("book.kepub", True, "epub", True),
    ("book.pdf", True, "epub", False),
    ("comic.cbz", True, "epub", False),
    ("book.epub", False, "epub", False),
    ("book.epub", True, "mobi", False),
])
def test_only_epubs_go_to_the_fixer(name, fixer_on, target, runs):
    import ingest_processor

    processor = ingest_processor.NewBookProcessor.__new__(ingest_processor.NewBookProcessor)
    processor.is_kindle_epub_fixer = fixer_on
    processor.target_format = target
    assert processor.wants_epub_fixer(f"/books/{name}") is runs
