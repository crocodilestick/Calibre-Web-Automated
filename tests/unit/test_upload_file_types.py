# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The upload check offers exactly the formats ingest imports."""

import re
from pathlib import Path

import pytest

from cps import constants, editbooks

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


def test_upload_formats_are_what_ingest_imports():
    src = (ROOT / "scripts" / "ingest_processor.py").read_text()
    ingest = set()
    for name in ("supported_book_formats", "supported_audiobook_formats"):
        ingest |= set(re.findall(r"'([\w-]+)'", re.search(r"self\.%s = \{(.*?)\}" % name, src, re.S).group(1)))
    assert constants.EXTENSIONS_UPLOAD == ingest
    page = (ROOT / "frontend/src/routes/(app)/upload/+page.svelte").read_text()
    assert set(re.findall(r"'([\w-]+)'", re.search(r"const ACCEPT = \[(.*?)\]", page, re.S).group(1))) == ingest


def test_format_from_an_old_saved_list_is_refused_up_front(monkeypatch):
    class Upload:
        filename = "song.mp3"

        def __bool__(self):
            return False   # skips the type check, which is not the point here

    monkeypatch.setattr(editbooks, "config", type("C", (), {"config_upload_formats": "epub,mp3",
                                                            "config_check_extensions": True}))
    monkeypatch.setattr(editbooks, "_", lambda text, **kw: text % kw)
    assert "mp3" in editbooks.uploaded_file_error(Upload())
    Upload.filename = "book.epub"
    assert editbooks.uploaded_file_error(Upload()) is None
