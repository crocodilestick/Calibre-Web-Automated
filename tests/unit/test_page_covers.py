# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Books without a cover of their own: no stock cover, no page of text in its place."""

import importlib.util
import io
import sqlite3
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import page_covers  # noqa: E402

CONTAINER = ('<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
             '<rootfile full-path="OEBPS/c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
PICTURE_PAGE = '<html><head><title>Cover</title></head><body><div><img src="../img/front.jpg" alt=""/></div></body></html>'
SVG_PAGE = ('<html><body><svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<image width="600" height="800" xlink:href="../img/front.jpg"/></svg></body></html>')
TITLE_PAGE = '<html><body><h1>Alice in Wonderland</h1><p>by Lewis Carroll</p><img src="../img/front.jpg"/></body></html>'


def _jpeg(colour="red"):
    out = io.BytesIO()
    Image.new("RGB", (60, 90), colour).save(out, "JPEG")
    return out.getvalue()


def _epub(path, first, metas="", guide="", other="<html><body><p>Text.</p></body></html>", image=True):
    opf = (f'<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><metadata '
           f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title>{metas}</metadata><manifest>'
           '<item id="a" href="text/a.xhtml" media-type="application/xhtml+xml"/>'
           '<item id="b" href="text/b.xhtml" media-type="application/xhtml+xml"/>'
           '<item id="i" href="img/front.jpg" media-type="image/jpeg"/></manifest>'
           f'<spine><itemref idref="a"/><itemref idref="b"/></spine>{guide}</package>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/c.opf", opf)
        z.writestr("OEBPS/text/a.xhtml", first)
        z.writestr("OEBPS/text/b.xhtml", other)
        if image:
            z.writestr("OEBPS/img/front.jpg", _jpeg())
    return str(path)


def _reader():
    return page_covers._epub_reader()


@pytest.mark.parametrize("page", [PICTURE_PAGE, SVG_PAGE])
def test_a_picture_as_first_page_is_the_cover(tmp_path, page):
    book = _epub(tmp_path / "a.epub", page)
    assert _reader().names_cover(book)
    cover = _reader().parse_epub(book, cover_dir=str(tmp_path / "c"))["cover_path"]
    assert Path(cover).read_bytes() == _jpeg()


def test_the_guides_cover_page_counts_wherever_it_is(tmp_path):
    book = _epub(tmp_path / "a.epub", TITLE_PAGE, other=PICTURE_PAGE,
                 guide='<guide><reference type="cover" href="text/b.xhtml"/></guide>')
    assert _reader().parse_epub(book, cover_dir=str(tmp_path / "c"))["cover_path"]


def test_a_title_page_is_not_a_cover(tmp_path):
    book = _epub(tmp_path / "a.epub", TITLE_PAGE)
    assert not _reader().names_cover(book)
    assert _reader().parse_epub(book, cover_dir=str(tmp_path / "c"))["cover_path"] is None


def test_a_declared_cover_counts_only_when_it_is_in_the_file(tmp_path):
    meta = '<meta name="cover" content="i"/>'
    assert _reader().names_cover(_epub(tmp_path / "a.epub", TITLE_PAGE, metas=meta))
    assert not _reader().names_cover(_epub(tmp_path / "b.epub", TITLE_PAGE, metas=meta, image=False))


def _library(tmp_path, cover):
    folder = tmp_path / "lib" / "A" / "T (1)"
    folder.mkdir(parents=True)
    (folder / "cover.jpg").write_bytes(cover)
    con = sqlite3.connect(tmp_path / "lib" / "metadata.db")
    con.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, path TEXT, has_cover BOOL)")
    con.execute("INSERT INTO books VALUES (1, 'A/T (1)', 1)")
    con.commit()
    return con, folder / "cover.jpg"


def test_the_text_page_of_an_epub_is_dropped_and_a_real_cover_stays(tmp_path):
    con, cover = _library(tmp_path, _jpeg("white"))
    assert not page_covers.drop(con, str(tmp_path / "lib"), 1, _epub(tmp_path / "a.epub", PICTURE_PAGE))
    assert cover.exists()
    assert page_covers.drop(con, str(tmp_path / "lib"), 1, _epub(tmp_path / "b.epub", TITLE_PAGE))
    assert not cover.exists()
    assert con.execute("SELECT has_cover FROM books").fetchone() == (0,)


def _page(text, colour="white"):
    img = Image.new("RGB", (600, 800), colour)
    if text:
        draw = ImageDraw.Draw(img)
        for y in range(40, 700, 24):
            draw.text((40, y), "the quick brown fox jumps over the lazy dog " * 2, fill="black")
    out = io.BytesIO()
    img.save(out, "JPEG")
    return out.getvalue()


@pytest.mark.parametrize("chars, cover, dropped, drawing", [
    (900, _page(True), True, 9000),                   # a page of text
    (60, _page(True), False, 900),                   # a title page: a few words
    (900, _page(True, "firebrick"), False, 9000),     # a designed cover with a lot of words on it
    (900, _page(True), False, 24_000_000),       # a map, which takes pypdf half a minute to read
])
def test_the_first_page_of_a_pdf(tmp_path, monkeypatch, chars, cover, dropped, drawing):
    import pypdf

    class Contents:
        def get_data(self):
            return b" " * drawing

    class Page:
        def get_contents(self):
            return Contents()

        def extract_text(self):
            assert drawing < 1_000_000
            return "x" * chars

    class Reader:
        def __init__(self, path):
            self.pages = [Page()]

    monkeypatch.setattr(pypdf, "PdfReader", Reader)
    con, _ = _library(tmp_path, cover)
    assert page_covers.drop(con, str(tmp_path / "lib"), 1, "book.pdf") is dropped


def test_no_stock_cover_goes_to_epub_output_only():
    spec = importlib.util.spec_from_file_location("paths_under_test", ROOT / "cps" / "paths.py")
    paths = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(paths)
    assert paths.no_stock_cover_args("/tmp/A. Book.epub") == ["--no-default-epub-cover"]
    assert paths.no_stock_cover_args(".epub") == ["--no-default-epub-cover"]
    # calibre exits with "no such option" for any other output format
    for name in ("a.kepub", "a.mobi", "a.azw3", ""):
        assert paths.no_stock_cover_args(name) == []
