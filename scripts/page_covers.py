# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Covers that are only a picture of a page of text.

calibre gives an EPUB or PDF without a cover a picture of its first page. That is the real
cover of most PDFs. When it is a page of text (a licence, a title page, the start of an
article) it says less than the cover the web app draws, and it keeps the automatic metadata
lookup from fetching a real one.
"""
from __future__ import annotations

import importlib.util
import os

MIN_TEXT = 300          # characters on a PDF's first page
MIN_PAPER = 0.6         # share of the picture that is plain light background
MAX_DRAWING = 1_000_000 # bytes of drawing commands on a PDF's first page; text needs far less
MAX_COLOUR = 0.02       # share of the picture that is clearly coloured

_opf_fast = None


def _epub_reader():
    # By path: importing the cps package would start the web app.
    global _opf_fast
    if _opf_fast is None:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "cps", "library", "opf_fast.py")
        spec = importlib.util.spec_from_file_location("cwa_opf_fast", path)
        _opf_fast = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_opf_fast)
    return _opf_fast


def may_be_page(book_file) -> bool:
    """calibre pictures the first page of these formats only."""
    return os.path.splitext(str(book_file))[1].lower() in (".epub", ".kepub", ".pdf")


def _looks_like_paper(cover_file) -> bool:
    """Mostly light background, and next to no colour."""
    from PIL import Image
    with Image.open(cover_file) as img:
        img = img.convert("RGB")
        img.thumbnail((200, 200))
        pixels = list(zip(*[iter(img.tobytes())] * 3))
    light = sum(1 for p in pixels if min(p) >= 225)
    coloured = sum(1 for p in pixels if max(p) - min(p) > 60)
    return light >= MIN_PAPER * len(pixels) and coloured <= MAX_COLOUR * len(pixels)


def is_page_of_text(book_file, cover_file) -> bool:
    """Whether the cover calibre made for this book is only a page of text."""
    if os.path.splitext(str(book_file))[1].lower() != ".pdf":
        reader = _epub_reader()
        try:
            return not reader.names_cover(book_file)
        except reader.OpfError:
            return False
    from pypdf import PdfReader
    if not _looks_like_paper(cover_file):
        return False
    page = PdfReader(str(book_file)).pages[0]
    contents = page.get_contents()
    # A map or a building plan: reading 24 MB of lines takes pypdf 19 seconds, with the library locked
    if contents is None or len(contents.get_data()) > MAX_DRAWING:
        return False
    text = page.extract_text() or ""
    return len("".join(text.split())) >= MIN_TEXT


def drop(con, library_dir, book_id, book_file) -> bool:
    """Take such a cover off a book that was just added. con: metadata.db, with calibre's
    title_sort function (a trigger on books calls it). True when a cover was dropped."""
    row = con.execute("SELECT path, has_cover FROM books WHERE id = ?", (book_id,)).fetchone()
    if not row or not row[1]:
        return False
    cover_file = os.path.join(library_dir, row[0], "cover.jpg")
    if not os.path.isfile(cover_file) or not is_page_of_text(book_file, cover_file):
        return False
    con.execute("UPDATE books SET has_cover = 0 WHERE id = ?", (book_id,))
    con.commit()
    os.remove(cover_file)
    return True
