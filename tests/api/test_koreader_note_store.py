# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""KOReader's exported highlights live in reader_annotation: moving 5.0's koreader_note
there, and living next to the highlights the cwasync plugin syncs."""

import json
import threading
from datetime import datetime

import pytest
from sqlalchemy import create_engine, text

from conftest import login

pytestmark = pytest.mark.unit

BOOK = 1  # Dune
DUNE = "\n".join([
    "# Dune", "##### Frank Herbert\n", "## Book One",
    "### Page 12 @ 18 December 2026 03:04:05 PM", "I must not fear.", "\n---\nThe litany",
    "### Page 40 @ 18 December 2026 03:10:00 PM", "Fear is the mind-killer.",
    "## Book Two",
    "### Page 300 @ 19 December 2026 09:00:00 AM", "The spice must flow.",
])
WORDS = ["I must not fear.", "Fear is the mind-killer.", "The spice must flow."]

# As 5.0 made it
OLD_TABLE = """CREATE TABLE koreader_note (
    id INTEGER NOT NULL PRIMARY KEY, user_id INTEGER NOT NULL, title VARCHAR NOT NULL, category VARCHAR NOT NULL,
    content TEXT NOT NULL, highlights TEXT NOT NULL, book_id INTEGER, created TIMESTAMP, modified TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES user (id) ON DELETE CASCADE)"""


# --- the move from 5.0 ---------------------------------------------------------------------

def add_old(engine, title, content, book_id, modified="2026-12-20 10:00:00.000000", highlights=None, user=7):
    from cps.progress_syncing.highlights import parse
    if highlights is None:
        highlights = json.dumps(parse(content)["highlights"], ensure_ascii=False)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO koreader_note (user_id, title, category, content, highlights, book_id, created, "
                          "modified) VALUES (:u, :t, 'KOReader', :c, :h, :b, :m, :m)"),
                     {"u": user, "t": title, "c": content, "h": highlights, "b": book_id, "m": modified})


def start(engine):
    """What a start of CWA does with this database."""
    from cps.progress_syncing import models
    ready, models._reader_annotation_ready = models._reader_annotation_ready, False
    try:
        models.ensure_reader_annotation_table(engine)
    finally:
        models._reader_annotation_ready = ready


def rows(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT * FROM reader_annotation ORDER BY id")).mappings().all()


@pytest.fixture
def old_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}", connect_args={"timeout": 30})
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE user (id INTEGER PRIMARY KEY)"))
        conn.execute(text(OLD_TABLE))
    yield engine
    engine.dispose()


def test_old_notes_move_once(old_db):
    add_old(old_db, "Frank Herbert - Dune", DUNE, BOOK)
    add_old(old_db, "Nobody - Lost Book", "# Lost Book\n##### Nobody\n\n### Page 1 @ x\nhi", None)
    start(old_db)
    moved = rows(old_db)
    assert [r["text"] for r in moved] == WORDS + ["hi"]
    first, lost = moved[0], moved[3]
    assert (first["user_id"], first["book_id"], first["source"], first["note"], first["chapter"], first["cfi"]) == \
        (7, BOOK, "koreader_export", "The litany", "Book One", "")
    head = json.loads(first["device_data"])
    assert (head["title"], head["page"], head["time"]) == ("Frank Herbert - Dune", "12", "2026-12-18T15:04:05")
    assert lost["book_id"] == 0 and json.loads(lost["device_data"])["book_title"] == "Lost Book"
    assert first["updated"].startswith("2026-12-20 10:00:00")

    start(old_db)
    assert rows(old_db) == moved
    with old_db.connect() as conn:  # kept for a return to 5.0
        assert conn.execute(text("SELECT count(*) FROM koreader_note")).scalar() == 2


def test_notes_changed_back_on_5_0_move_again(old_db):
    add_old(old_db, "Frank Herbert - Dune", DUNE, BOOK)
    add_old(old_db, "Jane Austen - Emma", "# Emma\n\n### Page 1 @ x\nhandsome, clever, and rich", 3)
    start(old_db)
    with old_db.begin() as conn:
        conn.execute(text("UPDATE koreader_note SET highlights = :h, modified = '2026-12-21 10:00:00.000000' "
                          "WHERE book_id = 1"), {"h": json.dumps([{"chapter": None, "page": "1", "time": None,
                                                                   "text": "only this", "note": None}])})
    start(old_db)
    assert sorted(r["text"] for r in rows(old_db)) == ["handsome, clever, and rich", "only this"]


def test_unreadable_highlights_are_read_from_the_note(old_db):
    add_old(old_db, "Frank Herbert - Dune", DUNE, BOOK, highlights="[{")
    start(old_db)
    assert [r["text"] for r in rows(old_db)] == WORDS


def test_a_failed_move_starts_over(old_db, monkeypatch):
    from cps.progress_syncing import highlights
    add_old(old_db, "Frank Herbert - Dune", DUNE, BOOK)
    add_old(old_db, "Jane Austen - Emma", "# Emma\n\n### Page 1 @ x\nrich", 3)
    write, calls = highlights.write_note, []

    def full_disk(*args):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("disk full")
        write(*args)
    monkeypatch.setattr(highlights, "write_note", full_disk)
    with pytest.raises(OSError):
        start(old_db)
    assert rows(old_db) == []
    monkeypatch.setattr(highlights, "write_note", write)
    start(old_db)
    assert len(rows(old_db)) == 4


def test_several_workers_move_them_once(old_db):
    from cps.progress_syncing.old_notes import move_old_notes
    from cps.progress_syncing.models import ReaderAnnotation
    ReaderAnnotation.__table__.create(old_db)
    for i in range(20):
        add_old(old_db, f"A - Book {i}", DUNE, i + 1)
    errors, gate = [], threading.Barrier(6)

    def worker():
        gate.wait()
        try:
            move_old_notes(old_db)
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and len(rows(old_db)) == 60


def test_a_new_install_gets_no_old_table(tmp_path):
    from sqlalchemy import inspect
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE user (id INTEGER PRIMARY KEY)"))
    start(engine)
    assert not inspect(engine).has_table("koreader_note")
    engine.dispose()


# --- next to synced highlights ---------------------------------------------------------------

@pytest.fixture
def reader(api_app):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
    ensure_reader_annotation_table(ub.session.get_bind())
    yield ub.session.query(ub.User).filter(ub.User.name == "reader").one().id
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).delete()
    ub.session.commit()


def synced(user_id, words, chapter, **values):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    row = ReaderAnnotation(user_id=user_id, book_id=BOOK, cfi="epubcfi(/6/2!/4/2)", text=words, chapter=chapter,
                           device="Kobo Libra", created=datetime(2026, 12, 18, 14, 4), **values)
    ub.session.add(row)
    ub.session.commit()
    return row


def shown(user_id):
    from cps.progress_syncing.highlights import book_highlights
    return [h["text"] for h in book_highlights(user_id, BOOK)]


def test_a_highlight_the_plugin_also_syncs_shows_once(reader):
    from cps.progress_syncing.highlights import list_notes, save_note
    save_note(reader, "Frank Herbert - Dune", DUNE, "KOReader")
    synced(reader, "I must  not fear.", "Book One", pos0="/body/a.0", pos1="/body/a.5")
    assert shown(reader) == WORDS[1:] + ["I must  not fear."]
    save_note(reader, "Frank Herbert - Dune", DUNE, "KOReader")  # sent again after the sync
    assert len(shown(reader)) == 3
    assert list_notes(reader)[0].highlights == 3  # what KOReader sent


def test_the_same_words_in_another_chapter_stay(reader):
    from cps.progress_syncing.highlights import save_note
    save_note(reader, "Frank Herbert - Dune", DUNE, "KOReader")
    synced(reader, WORDS[0], "Book Three", pos0="/body/a.0", pos1="/body/a.5")
    assert len(shown(reader)) == 4


def test_deleted_highlights(reader):
    """Deleted on the device through the plugin: gone. A web highlight taken back: KOReader's stays."""
    from cps.progress_syncing.highlights import save_note
    save_note(reader, "Frank Herbert - Dune", DUNE, "KOReader")
    now = datetime(2026, 12, 20)
    synced(reader, WORDS[0], "Book One", pos0="/body/a.0", pos1="/body/a.5", deleted=now)
    synced(reader, WORDS[1], "Book One", deleted=now)
    assert shown(reader) == WORDS[1:]


def test_exported_highlights_are_not_offered_to_apps_or_editable(client, reader):
    from cps import ub
    from cps.progress_syncing.highlights import save_note
    from cps.progress_syncing.models import ReaderAnnotation
    save_note(reader, "Frank Herbert - Dune", DUNE, "KOReader")
    first = ub.session.query(ReaderAnnotation.id).order_by(ReaderAnnotation.id).first()[0]
    login(client, "reader", "secret123")
    assert client.patch(f"/api/v1/highlights/{first}", json={"note": "x"}).status_code == 404
    assert client.delete(f"/api/v1/highlights/{first}").status_code == 404
    assert [h["cfi"] for h in client.get(f"/api/v1/books/{BOOK}/highlights").get_json()["items"]] == [None] * 3
    from test_reader_sync_koreader import basic
    for query in ("", "?positions=xpointer", "?positions=xpointer&since=2020-01-01T00:00:00Z"):
        got = client.get(f"/api/sync/v1/books/{BOOK}/annotations{query}", headers=basic())
        assert got.status_code == 200 and got.get_json()["annotations"] == []


def test_the_recap_counts_exported_highlights_once(client, reader):
    from cps.progress_syncing.highlights import save_note
    login(client, "reader", "secret123")

    def count():
        return client.get("/api/v1/recap?year=2026").get_json()["highlights"]
    save_note(reader, "Frank Herbert - Dune", DUNE, "KOReader")
    assert count() == 3
    synced(reader, WORDS[0], "Book One", pos0="/body/a.0", pos1="/body/a.5")
    assert count() == 3


def test_koreader_can_write_every_note_id():
    """Its Lua prints numbers with %.14g: a longer id reached CWA as notes/2.4476118682582e+14."""
    from cps.progress_syncing.highlights import note_key
    for i in range(2000):
        key = note_key(f"Author - Book {i}", "KOReader")
        assert "%.14g" % float(key) == key


def test_a_renamed_note_leaves_nothing_behind(reader):
    from cps.progress_syncing.highlights import list_notes, save_note
    made = save_note(reader, "Frank Herbert - Dune", DUNE, "KOReader")
    save_note(reader, "F. Herbert - Dune", DUNE, "KOReader", note_id=made.id)
    assert [(n.title, n.highlights) for n in list_notes(reader)] == [("F. Herbert - Dune", 3)]
