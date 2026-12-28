# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Title template for books sent by e-mail (main-repo issues #285 and #1556).

calibre's metadata plugboards let a library rewrite the title of a book on its way to a
device, so a Kindle shows "Fitz & The Fool - 03 - Assassin's Fate" instead of the bare
title. Here one admin-wide template (config_send_title_template) does the same for
Send to eReader: the title is written into the temporary copy that gets mailed, with
calibre's ebook-meta, and used for the attachment's file name. The library file is never
touched.

Template fields: {title}, {series}, {series_index}, {author}, {authors}. series_index
takes a zero-pad width, Python style ({series_index:02}) or calibre style
({series_index:0>2s}). A template that uses a series field falls back to the plain title
for a book without a series, so "{series} - {series_index:02} - {title}" never sends
" -  - Title".
"""

import os
import re
import shutil
import string
import subprocess
from uuid import uuid4

from . import logger
from .utils.epub_layout_meta import read_layout_metas, restore_layout_metas

log = logger.create()

FIELDS = ("title", "series", "series_index", "author", "authors")
SERIES_FIELDS = {"series", "series_index"}
MAX_LENGTH = 300
EBOOK_META_TIMEOUT = 120

_WIDTH = re.compile(r"^0?>?(\d{1,2})s?$")


class TemplateError(ValueError):
    pass


def _fields(template):
    """[(field, spec)] used by the template; TemplateError for anything else."""
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as ex:
        raise TemplateError("Unbalanced braces: {}".format(ex))
    used = []
    for _literal, field, spec, conversion in parsed:
        if field is None:
            continue
        if field not in FIELDS:
            raise TemplateError("Unknown field {{{}}}. Use {}".format(
                field, ", ".join("{" + f + "}" for f in FIELDS)))
        if conversion:
            raise TemplateError("Conversions like !{} are not supported".format(conversion))
        if spec and (field != "series_index" or not _WIDTH.match(spec)):
            raise TemplateError("Unsupported format {{{}:{}}}; only {{series_index:02}} style padding is supported"
                                .format(field, spec))
        used.append((field, spec))
    return used


def validate(template):
    """Normalised template, or TemplateError. Empty means 'send the plain title'."""
    template = (template or "").strip()
    if not template:
        return ""
    if len(template) > MAX_LENGTH:
        raise TemplateError("Keep the template under {} characters".format(MAX_LENGTH))
    used = _fields(template)
    if not any(field == "title" for field, _ in used):
        raise TemplateError("The template must contain {title}")
    return template


def format_series_index(value, spec=""):
    """calibre-style series number: 3.0 -> "3", 3.5 -> "3.5"; a width pads the whole part."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value or "")
    whole = int(number)
    fraction = number - whole
    match = _WIDTH.match(spec or "")
    width = int(match.group(1)) if match else 0
    text = str(whole).zfill(width)
    if fraction:
        text += ("%g" % fraction)[1:]  # ".5"
    return text


def render(template, title, series=None, series_index=None, authors=()):
    """The title to send. Returns the plain title when no template is set."""
    title = title or ""
    try:
        template = validate(template)
    except TemplateError as ex:
        log.warning("Ignoring invalid sent-book title template %r: %s", template, ex)
        return title
    if not template:
        return title
    used = _fields(template)
    if not series and any(field in SERIES_FIELDS for field, _ in used):
        return title
    authors = [a for a in (authors or ()) if a]
    values = {
        "title": title,
        "series": series or "",
        "author": authors[0] if authors else "",
        "authors": " & ".join(authors),
    }
    out = []
    for literal, field, spec, _conversion in string.Formatter().parse(template):
        out.append(literal)
        if field is None:
            continue
        if field == "series_index":
            out.append(format_series_index(series_index, spec))
        else:
            out.append(values[field])
    result = re.sub(r"\s+", " ", "".join(out)).strip()
    return result or title


def render_for_book(template, book):
    """render() for a db.Books row."""
    series = book.series[0].name if getattr(book, "series", None) else None
    authors = [a.name.replace("|", ",") for a in (getattr(book, "authors", None) or [])]
    return render(template, book.title, series, book.series_index, authors)


def title_for_book_id(template, book_id):
    """The rendered title for a book, read through a worker-safe database session.

    None when no template is set, the template leaves the title as it is, or the book
    can't be read, so callers send the book unchanged.
    """
    if not (template or "").strip() or not book_id:
        return None
    from . import db
    local_db = None
    try:
        local_db = db.CalibreDB(expire_on_commit=False, init=True)
        book = local_db.get_book(book_id)
        if not book:
            return None
        rendered = render_for_book(template, book)
        # Unchanged (e.g. a book without a series): send it exactly as before.
        return rendered if rendered != book.title else None
    except Exception as ex:  # never let the title fail a send
        log.warning("Could not render the sent-book title for book %s: %s", book_id, ex)
        return None
    finally:
        if local_db is not None:
            try:
                local_db.session.close()
            except Exception:
                pass


def cover_for_book_id(book_id, path):
    """The drawn cover (cps/drawn_cover.py) for an EPUB that has none: a Kindle shows only
    what is in the file. None when the book or the file has a cover, or on any problem."""
    if not book_id or not path.lower().endswith((".epub", ".kepub")):
        return None
    from . import db, drawn_cover
    from .library import opf_fast
    local_db = None
    try:
        local_db = db.CalibreDB(expire_on_commit=False, init=True)
        book = local_db.get_book(book_id)
        if not book or book.has_cover or opf_fast.names_cover(path):
            return None
        return drawn_cover.for_book(book)
    except Exception as ex:  # never let the cover fail a send
        log.warning("Could not make a cover for the sent copy of book %s: %s", book_id, ex)
        return None
    finally:
        if local_db is not None:
            try:
                local_db.session.close()
            except Exception:
                pass


def ebook_meta_path(binaries_dir):
    """calibre's ebook-meta: from binaries_dir, else from PATH; "" when it is nowhere."""
    from .constants import SUPPORTED_CALIBRE_BINARIES
    name = SUPPORTED_CALIBRE_BINARIES["ebook-meta"]
    if binaries_dir:
        configured = os.path.join(binaries_dir, name)
        if os.path.isfile(configured) and os.access(configured, os.X_OK):
            return configured
    return shutil.which(name) or ""


def apply_title(binaries_dir, source, title, tmp_dir, cover=None):
    """Copy `source` into tmp_dir and write `title` and `cover` (JPEG bytes), each where
    given, into the copy with ebook-meta.

    Returns the copy's path, or None when ebook-meta is missing or fails (the caller then
    sends the file as it is). `source` itself is never changed.
    """
    binary = ebook_meta_path(binaries_dir)
    if not binary:
        log.error("Calibre's ebook-meta was not found in %r or on PATH; the book is sent with its own "
                  "title and cover. Check the conversion tools in Settings > Import > Conversion.", binaries_dir)
        return None
    # Keep the extension (ebook-meta picks the format from it); .kepub is an EPUB.
    ext = os.path.splitext(source)[1].lower()
    if ext == ".kepub":
        ext = ".epub"
    target = os.path.join(tmp_dir, "sent_title_{}{}".format(uuid4(), ext))
    cover_file = target + ".jpg"
    args = ["--title", title] if title else []
    try:
        shutil.copyfile(source, target)
        if cover:
            with open(cover_file, "wb") as file_:
                file_.write(cover)
            args += ["--cover", cover_file]
        result = subprocess.run([binary, target] + args, capture_output=True,
                                timeout=EBOOK_META_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError) as ex:
        log.warning("ebook-meta could not change the sent copy: %s", ex)
        _remove(target)
        return None
    finally:
        if cover:
            _remove(cover_file)
    if result.returncode != 0:
        log.warning("ebook-meta could not change the sent copy (exit %s): %s", result.returncode,
                    (result.stderr or b"").decode("utf-8", "replace").strip()[-500:])
        _remove(target)
        return None
    if ext == ".epub":
        # ebook-meta drops some fixed-layout entries (#1537)
        restore_layout_metas(target, read_layout_metas(source))
    return target


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass
