# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""One XML declaration, at the very start of each file of an EPUB or KEPUB.

Older Kindle fixes put a second ``<?xml ...?>`` in front of the first, and kepubify copied both
into the KEPUB. A Kobo then says "This document couldn't be opened". calibre and many readers
forgive it, so such books sit in libraries unnoticed.

Standard library only.
"""

import os
import re
import tempfile
import zipfile

_DECLARATION = rb"<\?xml\s[^>]*\?>"
_START = re.compile(rb"\A(?:\xef\xbb\xbf|\s)*(" + _DECLARATION + rb")(?:\s*" + _DECLARATION + rb")*")
_XML = (".xml", ".opf", ".ncx", ".xhtml", ".html", ".htm")
_LOOK = 1024    # bytes at the start of a file: enough for the declarations


def one_declaration(data: bytes) -> bytes:
    """Without a blank line before ``<?xml ...?>`` and without the second and later ones."""
    return _START.sub(rb"\1", data, count=1)


def _doubled(archive, info) -> bool:
    if not info.filename.lower().endswith(_XML):
        return False
    with archive.open(info) as f:
        start = f.read(_LOOK)
    # A byte order mark before the only declaration is allowed.
    start = start.removeprefix(b"\xef\xbb\xbf")
    return one_declaration(start) != start


def tidy(path: str) -> bool:
    """Repair the book file where it is. True when it was changed; it stays as it was on an error."""
    tmp = None
    try:
        with zipfile.ZipFile(path) as src:
            bad = {info.filename for info in src.infolist() if _doubled(src, info)}
            if not bad:
                return False
            fd, tmp = tempfile.mkstemp(prefix=".tidy_", dir=os.path.dirname(os.path.abspath(path)))
            with os.fdopen(fd, "wb") as out, zipfile.ZipFile(out, "w") as dst:
                for info in src.infolist():
                    data = src.read(info)
                    dst.writestr(info, one_declaration(data) if info.filename in bad else data,
                                 compress_type=info.compress_type)
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        os.replace(tmp, path)
        return True
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
        return False
