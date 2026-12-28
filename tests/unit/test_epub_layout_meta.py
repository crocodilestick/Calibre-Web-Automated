# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Fixed-layout metadata survives a metadata write (#1537)."""

import zipfile

import pytest

from cps.utils import epub_layout_meta as elm

pytestmark = pytest.mark.unit

ORIGINAL_META = '''
    <meta property="rendition:layout">pre-paginated</meta>
    <meta property="rendition:orientation">auto</meta>
    <meta property="rendition:spread">none</meta>
    <meta name="original-resolution" content="1072x1448"/>'''


def _opf(extra=""):
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">\n'
            '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
            '    <dc:title>Comic</dc:title>\n'
            '    <meta property="dcterms:modified">2026-01-01T00:00:00Z</meta>' + extra + '\n'
            '  </metadata>\n  <manifest/>\n  <spine/>\n</package>\n')


def _epub(path, opf):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>', compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/p1.xhtml", "<html/>", compress_type=zipfile.ZIP_DEFLATED)
    return str(path)


def test_lost_layout_metas_are_put_back(tmp_path):
    original = _epub(tmp_path / "orig.epub", _opf(ORIGINAL_META))
    written = _epub(tmp_path / "written.epub", _opf())     # what the metadata write produced
    metas = elm.read_layout_metas(original)
    assert [k for k, _ in metas] == ["property:rendition:layout", "property:rendition:orientation",
                                     "property:rendition:spread", "name:original-resolution"]
    assert elm.restore_layout_metas(written, metas) is True
    with zipfile.ZipFile(written) as z:
        opf = z.read("OEBPS/content.opf").decode()
        assert z.infolist()[0].filename == "mimetype"
        assert z.infolist()[0].compress_type == zipfile.ZIP_STORED
        assert z.read("OEBPS/p1.xhtml") == b"<html/>"
    assert '<meta property="rendition:layout">pre-paginated</meta>' in opf
    assert '<meta name="original-resolution" content="1072x1448"/>' in opf
    assert opf.index("rendition:spread") < opf.index("</metadata>")
    assert "<dc:title>Comic</dc:title>" in opf


def test_metas_already_there_leave_the_file_alone(tmp_path):
    original = _epub(tmp_path / "orig.epub", _opf(ORIGINAL_META))
    written = _epub(tmp_path / "written.epub", _opf(ORIGINAL_META))
    before = (tmp_path / "written.epub").read_bytes()
    assert elm.restore_layout_metas(written, elm.read_layout_metas(original)) is False
    assert (tmp_path / "written.epub").read_bytes() == before


def test_reflowable_books_have_nothing_to_keep(tmp_path):
    assert elm.read_layout_metas(_epub(tmp_path / "plain.epub", _opf())) == []
    assert elm.read_layout_metas(str(tmp_path / "missing.epub")) == []
    assert elm.read_layout_metas(str(tmp_path / "book.pdf")) == []


def test_refines_and_other_metas_are_not_layout_metas():
    opf = _opf('\n    <meta refines="#c1" property="rendition:layout">reflowable</meta>'
               '\n    <meta name="calibre:series" content="X"/>')
    assert elm.layout_metas(opf) == []


_LIBRARY = ('<package><metadata><dc:identifier opf:scheme="calibre" id="calibre_id">1</dc:identifier>'
            '<dc:identifier opf:scheme="uuid" id="uuid_id">u</dc:identifier>{}</metadata></package>')
_EPUB2 = ('<package unique-identifier="pub"><metadata><dc:identifier id="pub" opf:scheme="ISBN">1</dc:identifier>'
          '<dc:identifier opf:scheme="AMAZON">B0</dc:identifier><dc:identifier opf:scheme="calibre">1</dc:identifier>'
          '<dc:identifier>http://example.test/1</dc:identifier><meta name="calibre:rating" content="8"/>'
          '<meta name="cover" content="c"/></metadata></package>')
_EPUB3 = ('<package unique-identifier="pub"><metadata><dc:identifier id="pub">urn:uuid:1</dc:identifier>'
          '<dc:identifier id="i2">isbn:978</dc:identifier><meta refines="#i2" property="identifier-type">15</meta>'
          '<dc:identifier>foo:bar</dc:identifier><meta property="calibre:rating">8</meta></metadata></package>')


def test_what_the_library_cleared_goes_and_the_rest_stays():
    from cps.utils.epub_layout_meta import without_cleared
    epub2 = without_cleared(_EPUB2, _LIBRARY.format(""))
    assert "AMAZON" not in epub2 and "calibre:rating" not in epub2
    for kept in ('id="pub"', 'scheme="calibre"', "http://example.test/1", 'name="cover"'):
        assert kept in epub2
    epub3 = without_cleared(_EPUB3, _LIBRARY.format('<dc:identifier opf:scheme="FOO">bar</dc:identifier>'))
    assert "978" not in epub3 and "refines" not in epub3 and "calibre:rating" not in epub3
    assert "urn:uuid:1" in epub3 and "foo:bar" in epub3


def test_nothing_goes_while_the_library_has_it_or_cannot_be_read():
    from cps.utils.epub_layout_meta import without_cleared
    has_all = _LIBRARY.format('<dc:identifier opf:scheme="ISBN">2</dc:identifier><dc:identifier opf:scheme="FOO">b'
                              '</dc:identifier><meta name="calibre:rating" content="2"/>')
    assert without_cleared(_EPUB3, has_all) == _EPUB3
    assert without_cleared(_EPUB3, "") == _EPUB3


def test_drop_cleared_metadata_in_a_file(tmp_path):
    import zipfile
    from cps.utils.epub_layout_meta import drop_cleared_metadata
    path = tmp_path / "a.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<rootfile full-path="c.opf"/>')
        z.writestr("c.opf", _EPUB3)
        z.writestr("text.html", "words")
    assert drop_cleared_metadata(str(path), _LIBRARY.format("")) is True
    assert drop_cleared_metadata(str(path), _LIBRARY.format("")) is False
    with zipfile.ZipFile(path) as z:
        assert z.namelist()[0] == "mimetype" and z.read("text.html") == b"words"
        assert b"isbn" not in z.read("c.opf")
