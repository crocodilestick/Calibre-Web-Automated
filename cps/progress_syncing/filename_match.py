# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Find the book behind KOReader's "Filename" document id.

With Progress sync's document matching set to Filename, KOReader sends md5 of the
file's name, extension included (kosync.koplugin getFileNameDigest). The name depends
on how the file reached the device, so each book's likely names are hashed:

* the name the file has in the library (``data.name`` + extension, as Calibre and
  Kobo/USB copies keep it),
* CWA's download name, "Title - First Author.ext" (helper.get_valid_filename),
* KOReader's OPDS name, "Author, Author - Title.ext", with the characters FAT
  storage can't hold replaced by "_" or, on other storage, only "/" replaced.

A match is remembered as a document link (document_links), so it is looked up once.
Unmatched ids are not looked up again for ten minutes.
"""

import hashlib
import re
import threading
import time
from typing import Iterable, Optional, Set, Tuple

from sqlalchemy import literal_column

from .. import logger
from ..book_filter import whole_library

log = logger.create()

_MISS_TTL = 600
_misses = {}
_lock = threading.Lock()
_DIGEST = re.compile(r"^[0-9a-f]{32}$")


def _md5(name: str) -> str:
    return hashlib.md5(name.encode("utf-8")).hexdigest()


def _koreader_safe(name: str, fat: bool) -> str:
    """util.getSafeFilename on the name part, as KOReader's OPDS browser stores a download."""
    name = re.sub(r"\r?\n|\t", " ", name)[:240]
    if fat:
        name = re.sub(r'[\\/:*?"<>|]', "_", name)
        name = re.sub(r"[.\s]+$", "", name)
    else:
        name = name.replace("/", "_")
    return name


def _extensions(fmt: str) -> Iterable[str]:
    ext = fmt.lower()
    yield ext
    if ext == "kepub":
        yield "kepub.epub"


def candidate_names(title: str, authors: list, stored_name: str, fmt: str) -> Set[str]:
    """Every file name this format of a book is likely to have on a device."""
    from ..helper import get_valid_filename
    names = set()
    opds_author = ", ".join(authors) if authors else "Unknown Author"
    download = title + (" - " + authors[0] if authors else "")
    try:
        download = get_valid_filename(download, replace_whitespace=False)
    except Exception:  # the sanitizer depends on config; the other names still count
        download = None
    for ext in _extensions(fmt):
        if stored_name:
            names.add(f"{stored_name}.{ext}")
        if download:
            names.add(f"{download}.{ext}")
        for fat in (True, False):
            names.add(f"{_koreader_safe(opds_author + ' - ' + title, fat)}.{ext}")
    return names


@whole_library()  # links are shared by all users: "exactly one match" must count hidden books
def find_by_digest(digest: str) -> Optional[Tuple[int, str]]:
    """(book_id, format) whose likely file name hashes to ``digest``, if exactly one book does."""
    from .. import calibre_db
    from ..db import Authors, Books, Data, books_authors_link

    authors = {}
    for book_id, name in (calibre_db.session.query(books_authors_link.c.book, Authors.name)
                          .join(Authors, Authors.id == books_authors_link.c.author)
                          .order_by(books_authors_link.c.book, literal_column("books_authors_link.id"))):
        authors.setdefault(book_id, []).append(name)
    found = set()
    for book_id, title, stored_name, fmt in (calibre_db.session.query(Books.id, Books.title, Data.name, Data.format)
                                             .join(Data, Data.book == Books.id)
                                             .filter(calibre_db.not_held())):
        if any(_md5(n) == digest for n in candidate_names(title or "", authors.get(book_id, []),
                                                         stored_name or "", fmt or "")):
            found.add((book_id, (fmt or "").upper()))
    books = {b for b, _ in found}
    if len(books) != 1:
        return None
    return sorted(found)[0]


def link_from_filename(document: str) -> Optional[Tuple[int, str]]:
    """Link an unknown document id to the book whose file name it hashes. Commits on success."""
    if not isinstance(document, str) or not _DIGEST.match(document):
        return None
    now = time.monotonic()
    with _lock:
        if _misses.get(document, 0) > now:
            return None
    try:
        found = find_by_digest(document)
    except Exception as e:
        log.warning("KOSync: matching a file by its name failed: %s", e)
        return None
    if not found:
        with _lock:
            if len(_misses) > 10000:
                _misses.clear()
            _misses[document] = now + _MISS_TTL
        return None
    from .document_links import remember_link
    log.info("KOSync: linked an unknown file to book %s by its file name", found[0])
    return remember_link(document, *found)
