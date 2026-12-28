# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Lets kepubify convert chapters whose file name is percent-encoded in the manifest.

A chapter file ``part one.xhtml`` is ``part%20one.xhtml`` in the manifest. kepubify (4.0.4)
looks for the encoded name in the EPUB, doesn't find it, and copies the chapter as it is:
no Kobo spans, so no exact place, statistics or highlights there. It gets a copy with the
plain names in the manifest, and the KEPUB it makes gets the encoded ones back.

    source = plain_names(epub, folder)   # the EPUB itself when it has no such names
    ... run kepubify on source ...
    encoded_names(kepub, epub)

Standard library only: scripts/convert_library.py loads this file without the cps package.
"""

import html
import os
import posixpath
import re
import zipfile
from urllib.parse import unquote
from xml.sax.saxutils import escape

_ROOTFILE = re.compile(r"""<(?:\w+:)?rootfile\b[^>]*?\sfull-path\s*=\s*(["'])(.*?)\1""")
_ITEM_HREF = re.compile(r"""(<(?:\w+:)?item\b[^>]*?\shref\s*=\s*)(["'])(.*?)\2""")


def _package(archive):
    """(name, text) of the OPF."""
    container = archive.read("META-INF/container.xml").decode("utf-8-sig")
    name = html.unescape(_ROOTFILE.search(container).group(2))
    return name, archive.read(name).decode("utf-8-sig")


def _encoded(epub) -> dict:
    """{plain href: href in the manifest} of the files kepubify wouldn't find."""
    try:
        with zipfile.ZipFile(epub) as archive:
            opf, text = _package(archive)
            files = set(archive.namelist())
    except (OSError, zipfile.BadZipFile, KeyError, AttributeError, UnicodeDecodeError):
        return {}  # kepubify says what is wrong with it
    folder, found = posixpath.dirname(opf), {}
    for match in _ITEM_HREF.finditer(text):
        href = html.unescape(match.group(3))
        plain = unquote(href)
        here, there = (posixpath.normpath(posixpath.join(folder, h)) for h in (plain, href))
        if plain != href and here in files and there not in files:
            found[plain] = href
    return found


def _rename(source, target, names: dict) -> None:
    """Copy an EPUB, giving the hrefs in its manifest other names."""
    def other(match):
        href = names.get(html.unescape(match.group(3)))
        if href is None:
            return match.group(0)
        return match.group(1) + '"' + escape(href, {'"': "&quot;"}) + '"'

    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w") as new:
        opf, text = _package(old)
        for info in old.infolist():
            data = _ITEM_HREF.sub(other, text).encode("utf-8") if info.filename == opf else old.read(info)
            new.writestr(info, data)


def plain_names(epub, folder) -> str:
    """The file to give kepubify: ``epub``, or a copy under the same name in ``folder``."""
    epub = os.fspath(epub)
    encoded = _encoded(epub)
    if not encoded:
        return epub
    copies = os.path.join(folder, "plain_names")
    os.makedirs(copies, exist_ok=True)
    copy = os.path.join(copies, os.path.basename(epub))
    _rename(epub, copy, {href: plain for plain, href in encoded.items()})
    return copy


def encoded_names(kepub, epub) -> None:
    """Put the EPUB's own names back into the manifest of the KEPUB made from it."""
    encoded = _encoded(epub)
    if not encoded:
        return
    unfinished = os.fspath(kepub) + ".names"
    _rename(kepub, unfinished, encoded)
    os.replace(unfinished, kepub)


def left_out(kepub, epub) -> bool:
    """Whether a KEPUB made before CWA did this has a chapter that kepubify left as it was."""
    encoded = _encoded(epub)
    if not encoded:
        return False
    try:
        with zipfile.ZipFile(kepub) as archive:
            folder = posixpath.dirname(_package(archive)[0])
            chapters = (archive.read(posixpath.normpath(posixpath.join(folder, plain)))
                        for plain in encoded if plain.lower().endswith((".html", ".xhtml", ".htm")))
            # A chapter without words, such as a cover, gets no spans, but always these columns.
            return any(b"koboSpan" not in chapter and b"book-columns" not in chapter for chapter in chapters)
    except (OSError, zipfile.BadZipFile, KeyError, AttributeError, UnicodeDecodeError):
        return False
