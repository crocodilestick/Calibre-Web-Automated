# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Page counts from calibre 9's books_pages_link table, for book list rows.

calibre writes 0 while a book waits to be counted and a negative code when counting
failed (-1 no countable format, -2 error, -3 DRM), so only positive values are counts.
Libraries made before calibre 9 have no such table: every book then has no count.
"""

from flask import has_request_context
from sqlalchemy import text

from .. import calibre_db, db, logger
from ..cw_login import current_user
from .reading_progress import reading_progress
from .serializers import serialize_rows

log = logger.create()

# SQLite's default limit on bound parameters is 999 on old builds.
_CHUNK = 900


def page_counts(book_ids):
    """{book_id: pages} for the books calibre has counted; others are left out."""
    ids = sorted({int(i) for i in book_ids if i is not None})
    if not ids:
        return {}
    counts = {}
    try:
        session = calibre_db.session
        if not session.execute(text(
                "SELECT 1 FROM calibre.sqlite_master WHERE type = 'table' AND name = 'books_pages_link'")).first():
            return {}
        for start in range(0, len(ids), _CHUNK):
            chunk = ids[start:start + _CHUNK]
            names = ", ".join(f":b{i}" for i in range(len(chunk)))
            rows = session.execute(
                text(f"SELECT book, pages FROM calibre.books_pages_link WHERE pages > 0 AND book IN ({names})"),
                {f"b{i}": book_id for i, book_id in enumerate(chunk)})
            counts.update({row[0]: row[1] for row in rows})
    except Exception as e:
        log.debug("Could not read page counts: %s", e)
        return {}
    return counts


def _book_id(entry):
    book = getattr(entry, "Books", None)
    return getattr(book if book is not None else entry, "id", None)


def serialize_rows_with_pages(entries):
    """serialize_rows() plus each book's page count and the user's reading progress."""
    entries = list(entries)
    ids = [_book_id(e) for e in entries]
    user_id = getattr(current_user, "id", None) if getattr(current_user, "is_authenticated", False) else None
    items = serialize_rows(entries, pages=page_counts(ids), progress=reading_progress(user_id, ids))
    _mark_mine(items)
    return items


def _mark_mine(items):
    """``mine`` on the books of a list that shows more than the reader's own library."""
    from .. import libraries
    if not has_request_context():
        return
    own = libraries.default(current_user)
    if own is None or not items or (libraries.chosen() is not None and libraries.chosen().id == own.id):
        return
    inside = {i for (i,) in calibre_db.session.query(db.Books.id).filter(
        db.Books.id.in_([item["id"] for item in items]), libraries.holds(own))}
    for item in items:
        item["mine"] = item["id"] in inside
