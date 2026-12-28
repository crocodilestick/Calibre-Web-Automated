# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""PDFs download byte for byte even with "Embed metadata" on (#1705, #1162): calibre
rewrites the whole PDF, growing it and timing out large downloads."""

from types import SimpleNamespace

import pytest

from cps import helper

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("fmt, embed", [("pdf", False), ("PDF", False), ("epub", True),
                                        ("kepub", True), ("azw3", True)])
def test_embed_on_download_by_format(monkeypatch, fmt, embed):
    monkeypatch.setattr(helper, "config", SimpleNamespace(config_embed_metadata=True))
    assert helper._embed_on_download(fmt) is embed


def test_setting_off_embeds_nothing(monkeypatch):
    monkeypatch.setattr(helper, "config", SimpleNamespace(config_embed_metadata=False))
    assert helper._embed_on_download("epub") is False


def test_pdf_download_skips_calibre_export(monkeypatch, tmp_path):
    book_dir = tmp_path / "Author" / "Book (1)"
    book_dir.mkdir(parents=True)
    (book_dir / "Book.pdf").write_bytes(b"%PDF-1.4 original")
    cfg = SimpleNamespace(config_embed_metadata=True, config_use_google_drive=False,
                          config_binariesdir="/usr/bin", config_kepubifypath="",
                          get_book_path=lambda: str(tmp_path))
    monkeypatch.setattr(helper, "config", cfg)
    called = []
    monkeypatch.setattr(helper, "do_calibre_export", lambda *a: called.append(a) or (None, None))
    sent = []
    monkeypatch.setattr(helper, "send_from_directory",
                        lambda folder, name, **k: sent.append((folder, name)) or "resp", raising=False)
    monkeypatch.setattr(helper, "make_response", lambda r: SimpleNamespace(headers={}), raising=False)
    book = SimpleNamespace(id=1, path="Author/Book (1)")
    data = SimpleNamespace(name="Book")
    try:
        helper.do_download_file(book, "pdf", None, data, {"Content-Disposition": "attachment"})
    except Exception:
        pass  # response plumbing past the export decision is not under test
    assert called == []
