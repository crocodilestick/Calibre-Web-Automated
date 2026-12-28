# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The convert task's command line: the cover it passes, and no stock cover."""

import io
from types import SimpleNamespace

import pytest

from cps import helper  # noqa: F401 - first: helper and convert import each other
from cps.tasks import convert

pytestmark = pytest.mark.unit


@pytest.fixture
def command(tmp_path, monkeypatch):
    seen = []
    process = SimpleNamespace(poll=lambda: 0, returncode=0, stderr=io.BytesIO())
    monkeypatch.setattr(convert, "process_open", lambda cmd, *a, **k: seen.append(cmd) or process)
    monkeypatch.setattr(convert, "get_temp_dir", lambda: str(tmp_path))
    monkeypatch.setattr(convert, "get_writer", lambda *a, **k: SimpleNamespace(show_metadata_opf=lambda i: b"<opf/>"))
    monkeypatch.setattr(convert, "config", SimpleNamespace(
        config_embed_metadata=True, config_binariesdir="", config_calibre_split=False, config_calibre_dir="",
        config_converterpath="ebook-convert", config_calibre="--margin-top 5", config_use_google_drive=False))

    def run(new_format):
        task = convert.TaskConvert.__new__(convert.TaskConvert)
        task.book_id = 1
        assert task._convert_calibre(str(tmp_path / "book"), str(tmp_path / "out") + new_format, ".pdf", new_format,
                                     True)[0] == 0
        return seen[-1]
    return run


def test_a_cover_file_that_is_gone_is_left_out(command, tmp_path):
    assert "--cover" not in command(".epub")
    (tmp_path / "cover.jpg").write_bytes(b"x")
    cmd = command(".epub")
    assert cmd[cmd.index("--cover") + 1] == str(tmp_path / "cover.jpg")
    assert cmd[-2:] == ["--margin-top", "5"]


def test_only_epub_output_is_told_to_skip_the_stock_cover(command):
    assert "--no-default-epub-cover" in command(".epub")
    assert "--no-default-epub-cover" not in command(".mobi")


def test_comic_pages_are_left_as_they_are(command, monkeypatch):
    assert "--no-process" not in command(".epub")
    monkeypatch.setattr(convert, "comic_args", lambda source, extra=(): [source, *extra])
    assert ".pdf" in command(".epub")


@pytest.mark.parametrize("on_disk", [True, False])
def test_a_format_the_book_has_is_not_replaced(tmp_path, monkeypatch, on_disk):
    if on_disk:
        (tmp_path / "book.epub").write_bytes(b"someone's own file")
    row = SimpleNamespace(name="book")
    query = SimpleNamespace(filter=lambda *a: query, one_or_none=lambda: row, first=lambda: None)
    library = SimpleNamespace(
        get_book_format=lambda *a: row, session=SimpleNamespace(query=lambda *a: query, close=lambda: None),
        get_book=lambda i: SimpleNamespace(title="T", path="A/T (1)", has_cover=False))
    ran = []
    monkeypatch.setattr(convert.db, "CalibreDB", lambda **k: library)
    monkeypatch.setattr(convert, "config", SimpleNamespace(config_kepubifypath=None, config_converterpath=__file__,
                                                           config_use_google_drive=False))
    task = convert.TaskConvert(str(tmp_path / "book"), 1, "", {"old_book_format": "PDF", "new_book_format": "EPUB"}, None)
    monkeypatch.setattr(task, "_convert_calibre", lambda *a: ran.append(a) or (1, "failed"))
    assert task._convert_ebook_format() == ("book.epub" if on_disk else None)
    assert bool(ran) is not on_disk
