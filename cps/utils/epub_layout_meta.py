# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep an EPUB's layout metadata across calibre metadata writes (#1537).

Fixed-layout books (comics, picture books) carry ``<meta property="rendition:*">``
and, for Kindle and Kobo, a few ``<meta name="...">`` entries that tell the reader
to show whole pages. Writing metadata into the file (ebook-polish, calibredb
export) can drop them, and the book then reflows on the device. These helpers
read those entries before a write and put back any that went missing, leaving
the rest of the OPF byte for byte as calibre wrote it.

The same goes the other way for a rating or an identifier that was cleared in the
library: ebook-polish keeps the old one, and drop_cleared_metadata takes it out.

Standard library only: the ingest scripts import this without the web app.
"""

import os
import re
import tempfile
import zipfile
from typing import List, Optional, Tuple

# <meta name="..."> entries readers use for fixed layout
_LAYOUT_NAMES = frozenset((
    "fixed-layout", "original-resolution", "book-type", "orientation-lock",
    "primary-writing-mode", "regionmagnification", "zero-gutter", "zero-margin",
))

_META_RE = re.compile(r"<(?:[\w-]+:)?meta\b[^>]*?(?:/>|>.*?</(?:[\w-]+:)?meta\s*>)", re.S | re.I)
_ATTR_RE = r"""\b{0}\s*=\s*(["'])(.*?)\1"""
_METADATA_CLOSE_RE = re.compile(r"</(?:[\w-]+:)?metadata\s*>", re.I)
_IDENTIFIER_RE = re.compile(r"<(?:[\w-]+:)?identifier\b([^>]*)>(.*?)</(?:[\w-]+:)?identifier\s*>", re.S | re.I)
_PACKAGE_RE = re.compile(r"<(?:[\w-]+:)?package\b[^>]*>", re.S | re.I)
# Not the user's identifiers, or the start of an address
_KEPT_SCHEMES = frozenset(("calibre", "uuid", "uri", "url", "http", "https"))
_ROOTFILE_RE = re.compile(r"""<(?:[\w-]+:)?rootfile\b[^>]*\bfull-path\s*=\s*(["'])(.*?)\1""", re.I | re.S)


def _attr(tag: str, name: str) -> Optional[str]:
    m = re.search(_ATTR_RE.format(name), tag, re.S | re.I)
    return m.group(2) if m else None


def _key(meta: str) -> Optional[str]:
    """'property:rendition:layout' or 'name:fixed-layout' for a layout meta, else None."""
    prop = _attr(meta, "property")
    if prop and prop.strip().lower().startswith("rendition:") and not _attr(meta, "refines"):
        return "property:" + prop.strip().lower()
    name = _attr(meta, "name")
    if name and name.strip().lower() in _LAYOUT_NAMES:
        return "name:" + name.strip().lower()
    return None


def _opf_name(zf: zipfile.ZipFile) -> Optional[str]:
    try:
        container = zf.read("META-INF/container.xml").decode("utf-8", "replace")
    except KeyError:
        return None
    m = _ROOTFILE_RE.search(container)
    return m.group(2) if m else None


def _read_opf(path: str) -> Tuple[Optional[str], Optional[str]]:
    try:
        with zipfile.ZipFile(path) as zf:
            name = _opf_name(zf)
            if not name:
                return None, None
            return name, zf.read(name).decode("utf-8")
    except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError):
        return None, None


def layout_metas(opf: str) -> List[Tuple[str, str]]:
    """(key, raw element) for each layout meta in the OPF text, in order."""
    found, seen = [], set()
    for m in _META_RE.finditer(opf or ""):
        key = _key(m.group(0))
        if key and key not in seen:
            seen.add(key)
            found.append((key, m.group(0)))
    return found


def read_layout_metas(epub_path: str) -> List[Tuple[str, str]]:
    """Layout metas of an EPUB file; empty when it has none or can't be read."""
    if not str(epub_path).lower().endswith((".epub", ".kepub")):
        return []
    _name, opf = _read_opf(epub_path)
    return layout_metas(opf) if opf else []


def merge_layout_metas(opf: str, metas: List[Tuple[str, str]]) -> str:
    """The OPF text with any of ``metas`` it lacks added at the end of <metadata>."""
    present = {key for key, _raw in layout_metas(opf)}
    missing = [raw for key, raw in metas if key not in present]
    close = _METADATA_CLOSE_RE.search(opf)
    if not missing or not close:
        return opf
    insert = "".join("  " + raw.strip() + "\n" for raw in missing)
    return opf[:close.start()] + insert + "  " + opf[close.start():]


def restore_layout_metas(epub_path: str, metas: List[Tuple[str, str]]) -> bool:
    """Put back layout metas the file lost. Returns True when the file changed."""
    if not metas:
        return False
    name, opf = _read_opf(epub_path)
    if not opf:
        return False
    merged = merge_layout_metas(opf, metas)
    if merged == opf:
        return False
    return _write_opf(epub_path, name, merged)


def _write_opf(epub_path: str, name: str, opf: str) -> bool:
    """Replace the OPF inside the EPUB; the file stays as it was when that fails."""
    directory = os.path.dirname(os.path.abspath(epub_path))
    fd, tmp = tempfile.mkstemp(prefix=".layout_", suffix=".epub", dir=directory)
    os.close(fd)
    try:
        with zipfile.ZipFile(epub_path) as src, zipfile.ZipFile(tmp, "w") as dst:
            for info in src.infolist():
                data = opf.encode("utf-8") if info.filename == name else src.read(info)
                # mimetype stays first and stored, as the EPUB spec requires
                dst.writestr(info, data, compress_type=info.compress_type)
        try:
            os.chmod(tmp, os.stat(epub_path).st_mode & 0o7777)
        except OSError:
            pass
        os.replace(tmp, epub_path)
        return True
    except (OSError, zipfile.BadZipFile):
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _scheme(attributes: str, value: str) -> Optional[str]:
    """"isbn" for opf:scheme="ISBN", isbn:978... and urn:isbn:978..., as calibre reads them."""
    scheme = _attr(attributes, "scheme")
    if not scheme:
        value = value.strip()
        if value.lower().startswith("urn:"):
            value = value[4:]
        scheme, colon, _rest = value.partition(":")
        if not colon:
            return None
    return scheme.strip().lower()


def without_cleared(opf: str, library_opf: str) -> str:
    """The OPF text without the rating and identifiers that ``library_opf`` no longer has."""
    if not _METADATA_CLOSE_RE.search(library_opf or ""):
        return opf
    known = {_scheme(m.group(1), m.group(2)) for m in _IDENTIFIER_RE.finditer(library_opf)}
    package = _PACKAGE_RE.search(opf)
    book_id = _attr(package.group(0), "unique-identifier") if package else None
    gone = []

    def identifier(match):
        own_id, scheme = _attr(match.group(1), "id"), _scheme(match.group(1), match.group(2))
        if not scheme or scheme in known or scheme in _KEPT_SCHEMES or (own_id and own_id == book_id):
            return match.group(0)
        gone.append(own_id)
        return ""

    def is_rating(meta):
        return "calibre:rating" in (_attr(meta, "name"), _attr(meta, "property"))

    opf = _IDENTIFIER_RE.sub(identifier, opf)
    rated = any(is_rating(m.group(0)) for m in _META_RE.finditer(library_opf))
    refining = {"#" + own_id for own_id in gone if own_id}
    return _META_RE.sub(lambda m: "" if (not rated and is_rating(m.group(0)))
                        or _attr(m.group(0), "refines") in refining else m.group(0), opf)


def drop_cleared_metadata(epub_path: str, library_opf: str) -> bool:
    """Take a rating or identifiers cleared in the library out of the EPUB. True when it changed."""
    if not str(epub_path).lower().endswith((".epub", ".kepub")):
        return False
    name, opf = _read_opf(epub_path)
    if not opf:
        return False
    cleared = without_cleared(opf, library_opf)
    return cleared != opf and _write_opf(epub_path, name, cleared)
