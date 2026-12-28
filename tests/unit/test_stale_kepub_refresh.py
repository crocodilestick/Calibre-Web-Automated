# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A stored KEPUB older than its EPUB, cover or metadata is rebuilt before sending (#1452)."""

import os
import sys
import time
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from cps import helper

pytestmark = pytest.mark.unit

FAKE_KEPUBIFY = '''#!{python}
import os, sys, zipfile
src, out = sys.argv[1], sys.argv[3]
name = os.path.splitext(os.path.basename(src))[0] + "_converted.kepub.epub"
with zipfile.ZipFile(os.path.join(out, name), "w") as z:
    z.writestr("p1.xhtml", "<style id='kobostylehacks'/>NEW")
'''


def _kepub(path, marker=True, text="OLD"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("p1.xhtml", ("<style id='kobostylehacks'/>" if marker else "") + text)


@pytest.fixture
def lib(tmp_path, monkeypatch):
    book_dir = tmp_path / "Author" / "Title (1)"
    book_dir.mkdir(parents=True)
    (book_dir / "Title.epub").write_bytes(b"epub")
    _kepub(book_dir / "Title.kepub")
    tool = tmp_path / "kepubify"
    tool.write_text(FAKE_KEPUBIFY.format(python=sys.executable))
    tool.chmod(0o755)
    epub = SimpleNamespace(name="Title", format="EPUB")
    kepub = SimpleNamespace(name="Title", format="KEPUB", uncompressed_size=0)
    formats = {"EPUB": epub, "KEPUB": kepub}
    commits = []
    monkeypatch.setattr(helper, "calibre_db", SimpleNamespace(
        get_book_format=lambda book_id, fmt: formats.get(fmt),
        session=SimpleNamespace(commit=lambda: commits.append(1), rollback=lambda: None)))
    monkeypatch.setenv("CWA_KEPUBIFY_PATH", str(tool))
    monkeypatch.setattr(helper.config, "get_book_path", lambda: str(tmp_path))
    monkeypatch.setattr(helper, "get_temp_dir", lambda: str(tmp_path))
    origins = {}
    monkeypatch.setattr(helper, "CWA_DB", lambda: SimpleNamespace(
        format_origins_for_books=lambda ids: {1: origins}))
    book = SimpleNamespace(id=1, path="Author/Title (1)", last_modified=None)
    return SimpleNamespace(dir=book_dir, book=book, kepub=kepub, origins=origins, commits=commits)


def _age(path, seconds):
    t = time.time() - seconds
    os.utime(path, (t, t))


def _content(path):
    with zipfile.ZipFile(path) as z:
        return z.read("p1.xhtml").decode()


def test_kepub_older_than_a_metadata_change_is_rebuilt(lib):
    _age(lib.dir / "Title.kepub", 3600)
    _age(lib.dir / "Title.epub", 7200)
    lib.book.last_modified = datetime.now(timezone.utc)
    assert helper.refresh_stale_kepub(lib.book, lib.kepub) is True
    assert _content(lib.dir / "Title.kepub").endswith("NEW")
    assert lib.kepub.uncompressed_size == os.path.getsize(lib.dir / "Title.kepub")
    assert lib.commits


def test_kepub_older_than_a_new_cover_is_rebuilt(lib):
    _age(lib.dir / "Title.kepub", 3600)
    _age(lib.dir / "Title.epub", 7200)
    (lib.dir / "cover.jpg").write_bytes(b"jpg")
    assert helper.refresh_stale_kepub(lib.book, lib.kepub) is True


def test_current_kepub_is_left_alone(lib):
    _age(lib.dir / "Title.epub", 7200)
    lib.book.last_modified = datetime.fromtimestamp(time.time() - 7200, timezone.utc)
    assert helper.refresh_stale_kepub(lib.book, lib.kepub) is False
    assert _content(lib.dir / "Title.kepub").endswith("OLD")


def test_bought_or_handmade_kepub_is_never_replaced(lib):
    _kepub(lib.dir / "Title.kepub", marker=False)
    _age(lib.dir / "Title.kepub", 3600)
    lib.book.last_modified = datetime.now(timezone.utc)
    assert helper.refresh_stale_kepub(lib.book, lib.kepub) is False


def test_recorded_epub_origin_counts_even_without_the_marker(lib):
    _kepub(lib.dir / "Title.kepub", marker=False)
    _age(lib.dir / "Title.kepub", 3600)
    lib.origins["KEPUB"] = "EPUB"
    lib.book.last_modified = datetime.now(timezone.utc)
    assert helper.refresh_stale_kepub(lib.book, lib.kepub) is True


def test_failed_conversion_keeps_the_old_kepub(lib, tmp_path, monkeypatch):
    bad = tmp_path / "broken"
    bad.write_text("#!/bin/sh\nexit 1\n")
    bad.chmod(0o755)
    monkeypatch.setenv("CWA_KEPUBIFY_PATH", str(bad))
    _age(lib.dir / "Title.kepub", 3600)
    lib.book.last_modified = datetime.now(timezone.utc)
    assert helper.refresh_stale_kepub(lib.book, lib.kepub) is False
    assert _content(lib.dir / "Title.kepub").endswith("OLD")
