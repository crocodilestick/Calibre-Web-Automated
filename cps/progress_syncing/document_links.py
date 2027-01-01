# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Find the library book behind a fingerprint CWA has never seen, from its title and author.

A file only matches by fingerprint when CWA recorded that exact file: a library copy,
or a download it fingerprinted. A book added to a reader any other way (a copy from
elsewhere, a converted file) has an unknown fingerprint. KOSync apps can send the
book's title, authors and filename with a progress update (KOReader's "Send document
metadata", Readest's option of the same name), and that is enough to find the book.

Only a single, unambiguous match is linked: the normalised title must be equal and,
when authors are sent, one author must be the same person. The link is stored in
app.db (``kosync_document_link``) and used for every later request with that
fingerprint, metadata or not.
"""

import re
import threading
import time
import unicodedata
from typing import Iterable, Optional, Tuple

from .. import logger, ub
from ..book_filter import whole_library
from .models import KOSyncDocumentLink, create_table

log = logger.create()

_MAX_FIELD = 1024
_MISS_TTL = 600  # seconds before an unmatched fingerprint is looked up again
_misses = {}
_misses_lock = threading.Lock()
_table_ready = False


def _ensure_table() -> None:
    global _table_ready
    if _table_ready:
        return
    create_table(KOSyncDocumentLink.__table__, ub.session.get_bind())
    _table_ready = True


def normalise(text: str) -> str:
    """Casefolded, accent-free words: "Brontë, Charlotte!" -> "bronte charlotte"."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())


def _title_keys(title: str) -> set:
    """The whole title, and the title without a subtitle."""
    keys = {normalise(title)}
    for sep in (":", " - ", " – ", " — "):
        if sep in (title or ""):
            keys.add(normalise(title.split(sep, 1)[0]))
    return {k for k in keys if k}


def _person(name: str) -> frozenset:
    """An author as a set of name words, so "Herbert, Frank" == "Frank Herbert"."""
    return frozenset(w for w in normalise(name).split() if len(w) > 1 or w.isdigit())


def _authors(value) -> list:
    if isinstance(value, str):
        parts = value.split("\n")
    elif isinstance(value, (list, tuple)):
        parts = [p for p in value if isinstance(p, str)]
    else:
        parts = []
    return [p for p in (_person(p) for p in parts) if p]


def _format_from(metadata: dict) -> Optional[str]:
    name = metadata.get("filename")
    if isinstance(name, str) and "." in name:
        ext = name.rsplit(".", 1)[1].strip().upper()
        if ext and len(ext) <= 8 and ext.isalnum():
            return ext
    return None


def _same_person(sent: Iterable[frozenset], book_authors: Iterable[str]) -> bool:
    have = [_person(a) for a in book_authors]
    return any(s and (s == h or s <= h or h <= s) for s in sent for h in have if h)


@whole_library()  # links are shared by all users: "exactly one match" must count hidden books
def find_book(metadata: dict) -> Optional[Tuple[int, Optional[str]]]:
    """(book_id, format) for the one library book this metadata names, else None."""
    from .. import calibre_db
    from ..db import Books, Data

    title = metadata.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > _MAX_FIELD:
        return None
    keys = _title_keys(title)
    if not keys:
        return None
    sent_authors = _authors(metadata.get("authors"))
    fmt = _format_from(metadata)

    rows = calibre_db.session.query(Books.id, Books.title).filter(calibre_db.not_held()).all()
    candidates = [book_id for book_id, t in rows if _title_keys(t) & keys]
    if not candidates:
        return None
    books = calibre_db.session.query(Books).filter(Books.id.in_(candidates)).all()
    if sent_authors:
        books = [b for b in books if _same_person(sent_authors, (a.name for a in b.authors))]
    if fmt:
        with_format = {d.book for d in calibre_db.session.query(Data.book)
                       .filter(Data.book.in_([b.id for b in books]), Data.format == fmt)}
        books = [b for b in books if b.id in with_format]
    if len(books) > 1:
        # The whole title is the one that was sent: a book whose whole title is
        # that exact title is *the* book, even when its siblings only matched on
        # the subtitle-stripped key. Titles built from file names share a prefix
        # across a whole series ("Brown, Pierce - Red Rising 01 - Red Rising 01"),
        # so that key names the author, not one volume.
        whole = normalise(title)
        exact = [b for b in books if normalise(b.title) == whole]
        if exact:
            books = exact
    if len(books) != 1:
        if len(books) > 1:
            log.info("KOSync: %d books match %r; not linking an unknown file to any", len(books), title)
        return None
    return books[0].id, fmt


def linked_book(document: str) -> Optional[Tuple[int, Optional[str]]]:
    """(book_id, format) a fingerprint was linked to earlier, else None."""
    try:
        _ensure_table()
        link = ub.session.query(KOSyncDocumentLink).filter(KOSyncDocumentLink.document == document).first()
    except Exception as e:
        log.debug("KOSync: document link lookup failed: %s", e)
        return None
    return (link.book_id, link.book_format) if link else None


def linked_documents(book_id: int) -> list:
    """Every fingerprint linked to a book by metadata."""
    try:
        _ensure_table()
        return [d for (d,) in ub.session.query(KOSyncDocumentLink.document)
                .filter(KOSyncDocumentLink.book_id == book_id)]
    except Exception as e:
        log.debug("KOSync: document link lookup failed: %s", e)
        return []


def link_from_metadata(document: str, metadata) -> Optional[Tuple[int, Optional[str]]]:
    """Link an unknown fingerprint to the book its metadata names. Commits on success."""
    if not isinstance(metadata, dict):
        return None
    now = time.monotonic()
    with _misses_lock:
        if _misses.get(document, 0) > now:
            return None
    try:
        found = find_book(metadata)
    except Exception as e:
        log.warning("KOSync: matching a file by title and author failed: %s", e)
        return None
    if not found:
        with _misses_lock:
            if len(_misses) > 10000:
                _misses.clear()
            _misses[document] = now + _MISS_TTL
        return None
    linked = remember_link(document, *found)
    if linked:
        log.info("KOSync: linked an unknown file to book %s by its title and author", linked[0])
    return linked


def remember_link(document: str, book_id: int, fmt: Optional[str]) -> Optional[Tuple[int, Optional[str]]]:
    """Store document -> book. Commits. Another request storing it first is fine."""
    try:
        _ensure_table()
        ub.session.add(KOSyncDocumentLink(document=document, book_id=book_id, book_format=fmt))
        ub.session.commit()
    except Exception as e:
        ub.session.rollback()
        log.warning("KOSync: could not remember the link for book %s: %s", book_id, e)
        return linked_book(document)
    return book_id, fmt
