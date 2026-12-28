# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""kepubify skips chapters whose file name is percent-encoded in the manifest; CWA gives it
plain names. The stand-in here looks files up the way kepubify 4.0.4 does."""

import re
import shutil
import zipfile

import pytest

from cps.library import kepub_names

pytestmark = pytest.mark.unit

HREFS = {"Text/part one.xhtml": "Text/part%20one.xhtml", "Text/a%20b &amp; c.xhtml": "Text/a%2520b%20&amp;%20c.xhtml",
         "Text/plain.xhtml": "Text/plain.xhtml", "Text/raw%20name.xhtml": "Text/raw%20name.xhtml"}


def _epub(path, hrefs=HREFS):
    items = "".join(f'<item id="c{i}" href="{h}" media-type="application/xhtml+xml"/>'
                    for i, h in enumerate(hrefs.values()))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OEBPS/content.opf"/>'
                                             '</rootfiles></container>')
        z.writestr("OEBPS/content.opf", f"<package><manifest>{items}</manifest><spine/></package>")
        for name in hrefs:
            z.writestr("OEBPS/" + name.replace("&amp;", "&"), "<p>Hello</p>")
    return path


def _kepubify(source, target):
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w") as new:
        opf = old.read("OEBPS/content.opf").decode()
        found = {"OEBPS/" + h.replace("&amp;", "&") for h in re.findall(r'href="([^"]*)"', opf)}
        for info in old.infolist():
            data = old.read(info)
            new.writestr(info, b'<span class="koboSpan">' + data if info.filename in found else data)


def _chapters(path):
    with zipfile.ZipFile(path) as z:
        return {n: b"koboSpan" in z.read(n) for n in z.namelist() if n.endswith(".xhtml")}


def _manifest(path):
    with zipfile.ZipFile(path) as z:
        return z.read("OEBPS/content.opf")


def test_every_chapter_is_converted_and_keeps_its_name(tmp_path):
    epub, kepub = _epub(tmp_path / "Book.epub"), tmp_path / "Book.kepub"
    _kepubify(epub, kepub)
    assert sorted(_chapters(kepub).values()) == [False, False, True, True]  # as it was
    assert kepub_names.left_out(kepub, epub)

    source = kepub_names.plain_names(epub, tmp_path)
    assert source != str(epub) and source.endswith("/Book.epub")  # kepubify names its output after it
    _kepubify(source, kepub)
    kepub_names.encoded_names(kepub, epub)
    assert all(_chapters(kepub).values()) and _chapters(kepub).keys() == _chapters(epub).keys()
    assert _manifest(kepub) == _manifest(epub)
    assert not kepub_names.left_out(kepub, epub)
    with zipfile.ZipFile(kepub) as z:
        assert z.namelist()[0] == "mimetype" and z.infolist()[0].compress_type == zipfile.ZIP_STORED


def test_a_chapter_without_words_does_not_make_a_kepub_stale(tmp_path):
    """kepubify puts no spans in a cover that is an SVG: the KEPUB was made again for every download."""
    epub, kepub = _epub(tmp_path / "Book.epub"), tmp_path / "Book.kepub"
    with zipfile.ZipFile(epub) as old, zipfile.ZipFile(kepub, "w") as new:
        for info in old.infolist():
            data = old.read(info)
            new.writestr(info, b'<div id="book-columns"><svg/></div>' if info.filename.endswith(".xhtml") else data)
    assert not kepub_names.left_out(kepub, epub)


def test_other_books_are_left_alone(tmp_path):
    epub = _epub(tmp_path / "Book.epub", {"Text/plain.xhtml": "Text/plain.xhtml"})
    assert kepub_names.plain_names(epub, tmp_path) == str(epub)
    kepub = tmp_path / "Book.kepub"
    shutil.copyfile(epub, kepub)
    before = kepub.read_bytes()
    kepub_names.encoded_names(kepub, epub)
    assert kepub.read_bytes() == before and not kepub_names.left_out(kepub, epub)
    broken = tmp_path / "broken.epub"
    broken.write_bytes(b"not a zip")
    assert kepub_names.plain_names(broken, tmp_path) == str(broken)
