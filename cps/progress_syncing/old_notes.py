# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Moves the highlights 5.0 kept in koreader_note to reader_annotation.

5.0 stored what KOReader's exporter sent in a table of its own. The table stays, unread,
through 5.1, so nothing is lost if the move goes wrong; 5.2 drops it, and this file with it.
"""

import json
from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError

from .. import logger

log = logger.create()

# The ``modified`` time a note was moved at. After a while back on 5.0 the notes it changed
# differ, and only those move again.
_WAITING = "moved IS NOT COALESCE(modified, '')"


def move_old_notes(bind) -> None:
    """Safe to run at every start and in several web workers at once."""
    if not inspect(bind).has_table("koreader_note"):
        return
    if "moved" not in {c["name"] for c in inspect(bind).get_columns("koreader_note")}:
        try:
            with bind.begin() as conn:
                conn.execute(text("ALTER TABLE koreader_note ADD COLUMN moved TIMESTAMP"))
        except OperationalError as e:
            if "duplicate column" not in str(e):  # another worker added it
                raise
    with bind.connect() as conn:
        waiting = [i for (i,) in conn.execute(text(f"SELECT id FROM koreader_note WHERE {_WAITING} ORDER BY modified, id"))]
    if not waiting:
        return
    moved = 0
    with bind.begin() as conn:
        for note_id in waiting:
            # Writing first takes the database's write lock: another worker waits here, then
            # finds the note moved.
            claimed = conn.execute(text("UPDATE koreader_note SET moved = COALESCE(modified, '') "
                                        f"WHERE id = :id AND {_WAITING}"), {"id": note_id})
            if claimed.rowcount:
                _move(conn, note_id)
                moved += 1
    if moved:
        log.info("Moved the highlights of %d KOReader notes to the shared store", moved)


def _move(conn, note_id) -> None:
    from .highlights import parse, write_note
    note = conn.execute(text("SELECT user_id, title, category, content, highlights, book_id, modified "
                             "FROM koreader_note WHERE id = :id"), {"id": note_id}).one()
    parsed = parse(note.content)
    try:
        parsed["highlights"] = json.loads(note.highlights or "[]")
    except ValueError:
        log.warning("Unreadable highlights in KOReader note %s: read again from its text", note_id)
    modified = datetime.fromisoformat(note.modified) if note.modified else datetime.now(timezone.utc)
    write_note(conn, note.user_id, note.title, note.category, parsed, note.book_id, modified)
