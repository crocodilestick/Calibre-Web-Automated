# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""scripts/library_books.py: which libraries an imported book goes into.

ann (1) and bob (2) are adults, kid (3) a child, José (4) an adult; each has a library with the
same id. 10 is the shared library "Comics".
"""

import sqlite3
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import library_books as lb  # noqa: E402
from cps import ub  # noqa: E402

pytestmark = pytest.mark.unit

INGEST = "/cwa-book-ingest"


@pytest.fixture
def dbs(tmp_path):
    """(app.db, metadata.db) with the books 1 to 3."""
    app, meta = str(tmp_path / "app.db"), str(tmp_path / "metadata.db")
    engine = create_engine(f"sqlite:///{app}")
    ub.Base.metadata.create_all(engine)
    _run(app, *[f"INSERT INTO user (id, name, is_child) VALUES ({i}, '{name}', {child})"
                for i, name, child in ((1, "ann", 0), (2, "bob", 0), (3, "kid", 1), (4, "José", 0))],
         *[f"INSERT INTO library (id, name, owner_id, starts_until) VALUES ({i}, '', {i}, {0 if i == 3 else 3})"
           for i in range(1, 5)],
         "INSERT INTO library (id, name) VALUES (10, 'Comics'), (11, 'Young readers')",
         "INSERT INTO library_settings (id, adopt_after) VALUES (1, 3)")
    _run(meta, "CREATE TABLE books (id INTEGER PRIMARY KEY, uuid TEXT, last_modified TEXT)")
    for i in range(1, 4):
        _book(meta, i)
    return app, meta


def _run(path, *statements):
    con = sqlite3.connect(path)
    rows = [con.execute(s).fetchall() for s in statements][-1]
    con.commit()
    con.close()
    return rows


def _book(meta, book_id, when="2020-01-01 00:00:00+00:00"):
    _run(meta, f"INSERT INTO books VALUES ({book_id}, 'u{book_id}', '{when}')")


def _rows(app, book_id=None):
    where = f" WHERE book_id = {book_id}" if book_id else ""
    return {(r[0], r[1]): r[2] for r in _run(app, "SELECT library_id, book_id, state FROM library_book" + where)}


@pytest.mark.parametrize("path, expected", [
    ("Dune.epub", lb.Place((1, 2, 4))),                                  # loose: every adult's own
    ("Comics/Saga.cbz", lb.Place((10,), (), None, "folder")),
    ("comics/Saga/1/a.cbz", lb.Place((10,), (), None, "folder")),        # only the first folder counts
    ("Young readers/A b/a.epub", lb.Place((11,), (), None, "folder")),
    ("Bob/Dune.epub", lb.Place((2,), (), 2, "folder")),
    ("kid/Matilda.epub", lb.Place((3,), (), 3, "folder")),
    ("Jose\u0301/a.epub", lb.Place((4,), (), 4, "folder")),              # as macOS writes it
    ("Some download/Comics/a.epub", lb.Place((1, 2, 4))),
])
def test_the_folder_decides(dbs, path, expected):
    assert lb.place(dbs[0], f"{INGEST}/{path}", INGEST) == expected


@pytest.mark.parametrize("folder", ["Young_Readers", "young-readers", "YoungReaders", "Young  Readers", "Young\u00a0Readers"])
def test_a_folder_with_other_separators(dbs, folder):
    assert lb.place(dbs[0], f"{INGEST}/{folder}/a.epub", INGEST).libraries == (11,)
    assert lb.is_library_folder(dbs[0], f"{INGEST}/{folder}", INGEST)


def test_a_near_miss_never_beats_an_exact_name_or_picks_one_of_two(dbs):
    _run(dbs[0], "INSERT INTO library (id, name) VALUES (12, 'Young-Readers')")
    assert lb.place(dbs[0], f"{INGEST}/young-readers/a.epub", INGEST).libraries == (12,)
    assert lb.place(dbs[0], f"{INGEST}/Young readers/a.epub", INGEST).libraries == (11,)
    assert lb.place(dbs[0], f"{INGEST}/Young_Readers/a.epub", INGEST) == lb.Place((1, 2, 4))  # either: loose
    # An account whose own library is off keeps its folder.
    _run(dbs[0], "INSERT INTO user (id, name) VALUES (5, 'com_ics')")
    assert lb.place(dbs[0], f"{INGEST}/com_ics/a.epub", INGEST) == lb.Place((), (), 5, "folder")
    assert lb.place(dbs[0], f"{INGEST}/___/a.epub", INGEST) == lb.Place((1, 2, 4))


def test_loose_books_can_go_nowhere(dbs):
    _run(dbs[0], "UPDATE library_settings SET loose_to_all = 0")
    assert lb.place(dbs[0], f"{INGEST}/Dune.epub", INGEST) == lb.Place()
    assert lb.place(dbs[0], f"{INGEST}/Comics/a.cbz", INGEST).libraries == (10,)


def test_without_personal_libraries_a_folder_still_says_who(dbs):
    _run(dbs[0], "DELETE FROM library WHERE owner_id IS NOT NULL")
    assert lb.place(dbs[0], f"{INGEST}/bob/a.epub", INGEST) == lb.Place((), (), 2, "folder")
    assert lb.place(dbs[0], f"{INGEST}/a.epub", INGEST) == lb.Place()


@pytest.mark.parametrize("chosen, adds, offers", [
    (None, (1,), ()), ([], (), ()), ([1, 10], (1, 10), ()), ([2, 3], (3,), (2,)), ([4, 99], (), (4,))])
def test_an_upload_names_its_libraries(dbs, chosen, adds, offers):
    # The path of an upload is no folder of anybody.
    assert lb.place(dbs[0], f"{INGEST}/bob/x.epub", INGEST, uploaded_by=1, libraries=chosen) == \
        lb.Place(adds, offers, 1, "web")


def test_somebody_who_always_accepts(dbs):
    _run(dbs[0], "INSERT INTO library_trust VALUES (2, 1)")
    assert lb.place(dbs[0], "x", INGEST, uploaded_by=1, libraries=[2]).libraries == (2,)
    assert lb.place(dbs[0], "x", INGEST, uploaded_by=4, libraries=[2]).offers == (2,)


def test_an_app_db_from_before_libraries(tmp_path):
    app = str(tmp_path / "old.db")
    _run(app, "CREATE TABLE user (id INTEGER PRIMARY KEY, name TEXT)")
    assert lb.place(app, f"{INGEST}/bob/a.epub", INGEST) == lb.Place()
    assert lb.place(app, "x", INGEST, uploaded_by=5) == lb.Place((), (), 5, "web")
    assert lb.is_library_folder(app, f"{INGEST}/bob", INGEST) is False


def _record(dbs, book_id, place, existing=False):
    lb.record(*dbs, [{"book_id": book_id, "place": place, "existing": existing}])


def test_recording(dbs):
    app, meta = dbs
    _book(meta, 4)
    _record(dbs, 4, lb.Place((1, 10), (2,), 1, "web"))
    assert _rows(app) == {(1, 4): "added", (10, 4): "added", (2, 4): "offered"}
    assert _run(app, "SELECT book_id, book_uuid, user_id, via FROM book_added") == [(4, "u4", 1, "web")]
    _record(dbs, 4, lb.Place((2,), (), 2, "folder"), existing=True)  # a second copy, in bob's folder
    assert _rows(app, 4)[(2, 4)] == "added"
    assert _run(app, "SELECT user_id FROM book_added") == [(1,)]  # who added it first
    _record(dbs, 99, lb.Place((1,)))  # not in the library after all
    _record(dbs, None, lb.Place((1,)))
    assert len(_rows(app)) == 3


@pytest.mark.parametrize("said, place, after", [
    ("removed", lb.Place((1,)), "removed"),                          # the same loose file again
    ("declined", lb.Place((1,)), "declined"),
    ("removed", lb.Place((1,), (), None, "folder"), "added"),        # put into their folder on purpose
    ("removed", lb.Place((), (1,), 2, "web"), "offered"),
    ("declined", lb.Place((), (1,), 2, "web"), "declined"),
    ("added", lb.Place((), (1,), 2, "web"), "added"),
    ("offered", lb.Place((1,), (), 1, "web"), "added"),
])
def test_a_no_is_kept(dbs, said, place, after):
    app, meta = dbs
    _book(meta, 4)
    _run(app, f"INSERT INTO library_book (library_id, book_id, book_uuid, state, at) VALUES (1, 4, 'u4', '{said}', 'x')")
    _record(dbs, 4, place, existing=True)
    assert _rows(app) == {(1, 4): after}


def test_a_book_the_library_started_with_is_not_offered(dbs):
    _record(dbs, 2, lb.Place((), (2,), 1, "web"), existing=True)
    assert _rows(dbs[0]) == {}


def test_an_id_used_again_forgets_the_old_book(dbs):
    app, meta = dbs
    _run(app, "INSERT INTO library_book (library_id, book_id, book_uuid, state, at) VALUES (1, 4, 'gone', 'removed', 'x')")
    _book(meta, 4)
    _record(dbs, 4, lb.Place((1,)))
    assert _rows(app) == {(1, 4): "added"}


def test_an_adult_checks_a_childs_upload(dbs):
    for wanted in (None, [3], [3, 10]):
        assert lb.place(dbs[0], "x", INGEST, uploaded_by=3, libraries=wanted) == lb.Place((), (3,), 3, "web")
    place = lb.place(dbs[0], "x", INGEST, uploaded_by=3)
    _book(dbs[1], 4)
    _record(dbs, 4, place)
    _record(dbs, 2, place, existing=True)  # a book that is here already: the same question
    assert _rows(dbs[0]) == {(3, 4): "offered", (3, 2): "offered"}
    _record(dbs, 4, lb.place(dbs[0], f"{INGEST}/kid/a.epub", INGEST), existing=True)  # an adult drops it in the folder
    assert _rows(dbs[0], 4) == {(3, 4): "added"}


def test_a_child_who_uploads_a_declined_book_again_asks_again(dbs):
    place = lb.place(dbs[0], "x", INGEST, uploaded_by=3)
    _record(dbs, 2, place)
    _run(dbs[0], "UPDATE library_book SET state = 'declined', by_user_id = 1 WHERE book_id = 2")
    _record(dbs, 2, place, existing=True)
    assert _rows(dbs[0], 2) == {(3, 2): "offered"}
    _run(dbs[0], "UPDATE library_book SET state = 'added' WHERE book_id = 2")
    _record(dbs, 2, place, existing=True)
    assert _rows(dbs[0], 2) == {(3, 2): "added"}


def test_a_child_cannot_upload_its_way_to_a_book(dbs):
    _run(dbs[0], "UPDATE user SET check_uploads = 0")
    place = lb.place(dbs[0], "x", INGEST, uploaded_by=3)
    assert place.libraries == (3,)
    _record(dbs, 2, place, existing=True)
    assert _rows(dbs[0]) == {}
    _book(dbs[1], 4)
    _record(dbs, 4, place)
    assert _rows(dbs[0]) == {(3, 4): "added"}


def test_adopting_what_nobody_recorded(dbs):
    app, meta = dbs
    _book(meta, 4)
    _book(meta, 5, "2999-01-01 00:00:00+00:00")  # perhaps in the middle of an import
    _book(meta, 6)
    _record(dbs, 6, lb.Place((10,), (), None, "folder"))
    assert lb.adopt(app, meta) == 1
    assert set(_rows(app)) == {(1, 4), (2, 4), (4, 4), (10, 6)}
    assert lb.adopt(app, meta) == 0
    _run(app, "UPDATE library_settings SET adopt_after = NULL")
    assert lb.adopt(app, meta) == 0


def test_a_librarys_folder_stays(dbs):
    for name, stays in (("comics", True), ("bob", True), ("Young readers", True), ("Other", False),
                        ("Comics/Saga", False)):
        assert lb.is_library_folder(dbs[0], f"{INGEST}/{name}", INGEST) is stays, name


def test_a_lookup_answers_like_reading_each_time(dbs, tmp_path):
    app, _meta = dbs
    lookup = lb.Lookup(app)
    files = [("a.epub", None), ("comics/a.epub", None), ("Young_Readers/a.epub", None), ("bob/x/a.epub", None),
             ("nobody/a.epub", None), ("a.epub", 1), ("a.epub", 3)]
    for name, user in files:
        path = f"{INGEST}/{name}"
        assert lb.place(app, path, INGEST, user, lookup=lookup) == lb.place(app, path, INGEST, user)
    for name in ("comics", "nobody", "bob"):
        folder = f"{INGEST}/{name}"
        assert lb.is_library_folder(app, folder, INGEST, lookup) == lb.is_library_folder(app, folder, INGEST)
    lookup.close()
    assert lb.is_library_folder(app, f"{INGEST}/comics", INGEST, lookup)  # reads it itself again
    none = lb.Lookup(str(tmp_path / "missing.db"))
    assert none.con is None and lb.place(str(tmp_path / "missing.db"), "x", INGEST, lookup=none) == lb.Place()
