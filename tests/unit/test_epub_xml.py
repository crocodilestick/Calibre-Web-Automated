# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cps.utils.epub_xml: a book with a second XML declaration doesn't open on a Kobo."""

import zipfile

import pytest

from cps.utils.epub_xml import one_declaration, tidy

pytestmark = pytest.mark.unit

ONE = b'<?xml version="1.0"?>\n<container/>'
TWO = b'<?xml version="1.0" encoding="utf-8"?>\n<?xml version="1.0"?>\n<container/>'
BOM = b"\xef\xbb\xbf"


def _book(path, container):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container)
        z.writestr("a.xhtml", b"<html>&lt;?xml ?> <pre>" + TWO + b"</pre></html>")
        z.writestr("cover.jpg", TWO)
    return str(path)


@pytest.mark.parametrize("raw, clean", [
    (TWO, b'<?xml version="1.0" encoding="utf-8"?>\n<container/>'), (b"\n " + ONE, ONE), (ONE, ONE),
    (BOM + b"\n" + ONE, ONE), (b"<container/>", b"<container/>"),
])
def test_one_declaration(raw, clean):
    assert one_declaration(raw) == clean


def test_only_the_doubled_file_changes(tmp_path):
    path = _book(tmp_path / "b.kepub", TWO)
    before = {i.filename: zipfile.ZipFile(path).read(i) for i in zipfile.ZipFile(path).infolist()}
    assert tidy(path) is True
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None and z.namelist() == list(before)
        assert z.infolist()[0].compress_type == zipfile.ZIP_STORED
        assert z.read("META-INF/container.xml").count(b"<?xml") == 1
        assert {n: z.read(n) for n in before if "container" not in n} == \
            {n: data for n, data in before.items() if "container" not in n}
    assert [p.name for p in tmp_path.iterdir()] == ["b.kepub"]
    assert tidy(path) is False


@pytest.mark.parametrize("container", [ONE, BOM + ONE])
def test_a_good_book_is_not_written(tmp_path, container):
    path = _book(tmp_path / "b.kepub", container)
    before = (tmp_path / "b.kepub").read_bytes()
    assert tidy(path) is False and (tmp_path / "b.kepub").read_bytes() == before


def test_what_is_no_book_is_left_alone(tmp_path):
    path = tmp_path / "b.kepub"
    path.write_bytes(b"not a zip")
    assert tidy(str(path)) is False and tidy(str(tmp_path / "gone")) is False
    assert path.read_bytes() == b"not a zip"
