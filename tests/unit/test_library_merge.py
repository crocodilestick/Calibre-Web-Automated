# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Copying another Calibre library into this one: scripts/library_merge.py and the worker job.

Most tests use a stand-in for the calibre helper; the ones at the end run the real one and are
skipped when calibre is not installed.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import cwa_jobs  # noqa: E402
import cwa_merge_jobs as jobs  # noqa: E402
import cwa_worker  # noqa: E402
import library_merge as merge  # noqa: E402

pytestmark = pytest.mark.unit

SCHEMA = """
CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, path TEXT, uuid TEXT);
CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE books_authors_link (book INTEGER, author INTEGER);
CREATE TABLE data (book INTEGER, format TEXT, uncompressed_size INTEGER, name TEXT);
CREATE TABLE custom_columns (id INTEGER PRIMARY KEY, label TEXT, name TEXT, datatype TEXT, is_multiple BOOL,
                             mark_for_delete BOOL DEFAULT 0);
"""


def _library(folder, books, columns=()):
    """books: (title, author, uuid)"""
    folder.mkdir()
    with sqlite3.connect(folder / "metadata.db") as con:
        con.executescript(SCHEMA)
        for n, (title, author, uuid) in enumerate(books, 1):
            con.execute("INSERT INTO books VALUES (?, ?, ?, ?)", (n, title, f"{author}/{title}", uuid))
            con.execute("INSERT INTO authors VALUES (?, ?)", (n, author))
            con.execute("INSERT INTO books_authors_link VALUES (?, ?)", (n, n))
            con.execute("INSERT INTO data VALUES (?, 'EPUB', 100, 'book')", (n,))
            (folder / author / title).mkdir(parents=True)
        con.executemany("INSERT INTO custom_columns (label, name, datatype, is_multiple) VALUES (?, ?, ?, ?)", columns)
    return folder


@pytest.fixture
def two(tmp_path, monkeypatch):
    ours = _library(tmp_path / "ours", [("Dune", "Frank Herbert", "u1"), ("Emma", "Jane Austen", "u2")],
                    [("read", "Read", "bool", 0), ("note", "Note", "text", 0)])
    theirs = _library(tmp_path / "theirs", [("DUNE", "frank herbert", "x1"), ("Emma 2", "Jane Austen", "u2"),
                                            ("New", "Ann", "x3")],
                      [("read", "Gelesen", "bool", 0), ("note", "Note", "text", 1), ("mood", "Mood", "text", 0)])
    config = tmp_path / "config"
    config.mkdir()
    for name, value in {"CWA_LIBRARY_DIR": ours, "CWA_CONFIG_DIR": config, "CWA_TMP_DIR": tmp_path / "tmp"}.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("CALIBRE_OVERRIDE_DATABASE_PATH", raising=False)
    return ours, theirs


def _files(folder):
    return sorted((str(p.relative_to(folder)), p.stat().st_mtime_ns) for p in folder.rglob("*"))


def test_look(two):
    _ours, theirs = two
    shutil.rmtree(theirs / "Ann")
    (theirs / "Jane Austen" / "Emma 2" / "cover.jpg").write_bytes(b"x" * 50)
    before = _files(theirs)
    found = merge.look(str(theirs))
    assert (found["books"], found["here"], found["missing_files"], found["bytes"]) == (3, 2, 1, 350)
    assert (found["new_columns"], found["other_columns"]) == (["Mood"], ["Note"])
    assert _files(theirs) == before
    assert os.listdir(os.environ["CWA_TMP_DIR"]) == []


def test_folders_that_are_no_other_library(two, tmp_path):
    ours, theirs = two
    (tmp_path / "link").symlink_to(ours)
    for folder, says in ((str(ours), "already uses"), (str(tmp_path / "link"), "already uses"),
                         (str(tmp_path / "config"), "no metadata.db"), ("/nope", "find this folder"),
                         ("theirs", "find this folder"), ("", "find this folder")):
        with pytest.raises(merge.MergeError, match=says):
            merge.look(folder)
    (theirs / "metadata.db").write_bytes(b"not a database" * 100)
    with pytest.raises(merge.MergeError, match="damaged"):
        merge.look(str(theirs))


def test_changes_still_in_the_wal_come_along(two):
    _ours, theirs = two
    con = sqlite3.connect(theirs / "metadata.db")
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA wal_autocheckpoint = 0")
    con.execute("INSERT INTO books VALUES (9, 'Late', 'Ann/Late', 'x9')")
    con.commit()
    with merge.open_library(str(theirs)) as library:
        assert merge.book_ids(library) == [1, 2, 3, 9]
        assert os.path.samefile(os.path.join(library, "Ann"), theirs / "Ann")
        assert not os.path.islink(os.path.join(library, "metadata.db"))
    con.close()


# ── the job ───────────────────────────────────────────────────────────────
class FakeWriter:
    def __init__(self, answer):
        self.answer, self.batches, self.columns, self.closed = answer, [], 0, False

    def copy_columns(self, _source, timeout):
        self.columns += 1
        return ["Mood"]

    def copy_books(self, _source, ids, below, keep_both, timeout):
        self.batches.append(list(ids))
        return [self.answer(i) for i in ids]

    def close(self):
        self.closed = True


@pytest.fixture
def run(two, monkeypatch):
    recorded = []
    monkeypatch.setattr(jobs.library_books, "place", lambda *_a, **kw: kw)
    monkeypatch.setattr(jobs.library_books, "record", lambda _app, _lib, entries: recorded.extend(entries))

    def start(answer, **payload):
        writer = FakeWriter(answer)
        monkeypatch.setattr(jobs.writer_module(), "CacheWriter", lambda *_a, **_kw: writer)
        ctx = SimpleNamespace(cancel_event=threading.Event(), progress=lambda *_a: None, check_cancelled=lambda: None)
        ctx.check_cancelled = lambda: (_ for _ in ()).throw(cwa_worker.JobCancelled()) if ctx.cancel_event.is_set() else None
        start.ctx, start.writer = ctx, writer
        return jobs.library_merge_job(ctx, {"folder": str(two[1]), "user_id": 1, "libraries": [4], "below": 2, **payload})
    start.recorded = recorded
    return start


def test_every_book_is_counted_and_put_into_the_libraries(run):
    answers = {1: {"book_id": 1, "existing": True, "formats": []}, 2: {"error": "its files are missing"},
               3: {"book_id": 11, "lost": ["PDF"], "no_cover": True}}
    done = run(answers.get, columns=True)
    assert (done["books"], done["added"], done["formats"], done["here"], done["problems"]) == (3, 1, 0, 1, 2)
    assert done["first_problems"] == [{"title": "Emma 2", "problem": "its files are missing"},
                                      {"title": "New", "problem": "these files are missing: PDF; its cover couldn’t be copied"}]
    assert done["columns"] == ["Mood"] and run.writer.closed
    assert [(e["book_id"], e["existing"]) for e in run.recorded] == [(1, True), (11, False)]
    assert run.recorded[0]["place"] == {"uploaded_by": 1, "libraries": [4]}


def test_one_book_that_breaks_the_helper_does_not_stop_the_rest(run):
    error = jobs.writer_module().WriterError

    def answer(book_id):
        if book_id == 2:
            raise error("ran past its time", timed_out=True)
        return {"book_id": book_id + 10}
    done = run(answer)
    assert (done["added"], done["problems"]) == (2, 1)


def test_a_busy_library_is_waited_for(run, monkeypatch):
    monkeypatch.setattr(jobs, "BUSY_WAIT", 0)
    tries = []

    def answer(book_id):
        tries.append(book_id)
        if len(tries) < 3:
            raise jobs.writer_module().WriterError("locked", busy=True)
        return {"book_id": book_id + 10}
    assert run(answer)["added"] == 3


def test_stopping_keeps_what_is_in(run):
    def answer(book_id):
        run.ctx.cancel_event.set()
        return {"book_id": book_id + 10}
    with pytest.raises(cwa_worker.JobCancelled):
        run(answer)
    assert [e["book_id"] for e in run.recorded] == [11] and run.writer.closed


def test_a_full_disk_stops_it(run, monkeypatch):
    monkeypatch.setattr(jobs.shutil, "disk_usage", lambda _p: SimpleNamespace(free=1000))
    with pytest.raises(cwa_jobs.JobError, match="disk is full") as failed:
        run(lambda i: {"book_id": i})
    assert failed.value.retryable is False


# ── with calibre ──────────────────────────────────────────────────────────
needs_calibre = pytest.mark.skipif(not shutil.which("calibredb") or not shutil.which("calibre-debug"),
                                   reason="calibre is not installed")

MAKE = r"""
import sys, os
from calibre.library import db
from calibre.ebooks.metadata.book.base import Metadata
from calibre.utils.date import parse_date
ours, theirs, work = sys.argv[-3:]

def book(path, text):
    with open(path, "wb") as f:
        f.write(text)
    return path

def add(c, title, author, files, **more):
    mi = Metadata(title, [author])
    for key, value in more.items():
        setattr(mi, key, value)
    return c.add_books([(mi, files)], run_hooks=False)[0][0]

a = db(ours).new_api
add(a, "Dune", "Frank Herbert", {"EPUB": book(work + "/a.epub", b"our dune")}, tags=["Mine"])
a.close()
b = db(theirs)
b.new_api.create_custom_column("mood", "Mood", "text", False)
b.close()
b = db(theirs).new_api
add(b, "Dune", "Frank Herbert", {"EPUB": book(work + "/b.epub", b"their dune"), "PDF": book(work + "/b.pdf", b"pdf")})
x = add(b, "Edited: title", "Ann B", {"EPUB": book(work + "/c.epub", b"edited")}, tags=["T1", "T2"], series="S",
        series_index=2.5, rating=8, comments="<p>Hi</p>", timestamp=parse_date("2011-02-03T04:05:06+00:00"),
        pubdate=parse_date("1999-01-01T00:00:00+00:00"), cover_data=("jpeg", open(work + "/cover.jpg", "rb").read()))
b.set_field("#mood", {x: "calm"})
b.set_field("author_sort", {x: "B, Ann"})
add(b, "Twin", "Ann B", {"EPUB": book(work + "/d.epub", b"one")})
add(b, "Twin", "Ann B", {"EPUB": book(work + "/e.epub", b"two")})
g = add(b, "Gone", "Ann B", {"EPUB": book(work + "/f.epub", b"gone")})
os.remove(b.format_abspath(g, "EPUB"))
b.close()
"""


@needs_calibre
def test_with_calibre(tmp_path, monkeypatch):
    ours, theirs, work, config = (tmp_path / n for n in ("ours", "theirs", "work", "config"))
    for folder in (ours, theirs, work, config):
        folder.mkdir()
    for name, value in {"CWA_LIBRARY_DIR": ours, "CWA_CONFIG_DIR": config, "CWA_TMP_DIR": tmp_path / "tmp",
                        "CALIBRE_CONFIG_DIRECTORY": config / "calibre", "QT_QPA_PLATFORM": "offscreen"}.items():
        monkeypatch.setenv(name, str(value))
    shutil.copy(ROOT / "cps/static/js/libs/djvu_html5/img/blank.jpg", work / "cover.jpg")
    (work / "make.py").write_text(MAKE)
    subprocess.run(["calibre-debug", "-e", str(work / "make.py"), "--", str(ours), str(theirs), str(work)], check=True)
    before = _files(theirs)
    recorded = []
    monkeypatch.setattr(jobs.library_books, "place", lambda *_a, **_kw: None)
    monkeypatch.setattr(jobs.library_books, "record", lambda _app, _lib, entries: recorded.extend(entries))
    ctx = SimpleNamespace(cancel_event=threading.Event(), progress=lambda *_a: None, check_cancelled=lambda: None)
    payload = {"folder": str(theirs), "user_id": 1, "below": 1, "columns": True}

    done = jobs.library_merge_job(ctx, payload)
    assert (done["added"], done["formats"], done["here"], done["problems"]) == (3, 1, 0, 1), done
    assert done["first_problems"][0]["title"] == "Gone" and done["columns"] == ["Mood"]
    assert _files(theirs) == before

    def rows(library, sql):
        with sqlite3.connect(f"file:{library}/metadata.db?mode=ro", uri=True) as con:
            return con.execute(sql).fetchall()
    assert rows(ours, "SELECT b.title, d.format FROM data d JOIN books b ON b.id = d.book ORDER BY b.id, d.format") == [
        ("Dune", "EPUB"), ("Dune", "PDF"), ("Edited: title", "EPUB"), ("Twin", "EPUB"), ("Twin", "EPUB")]
    assert next(ours.glob("Frank Herbert/*/*.epub")).read_bytes() == b"our dune"
    same = ("SELECT b.title, b.uuid, b.timestamp, b.pubdate, b.series_index, b.author_sort, b.has_cover, s.name, r.rating, "
            "c.text, (SELECT group_concat(name) FROM (SELECT t.name FROM tags t JOIN books_tags_link l ON l.tag = t.id "
            "WHERE l.book = b.id ORDER BY t.name)), m.value FROM books b "
            "JOIN books_series_link sl ON sl.book = b.id JOIN series s ON s.id = sl.series "
            "JOIN books_ratings_link rl ON rl.book = b.id JOIN ratings r ON r.id = rl.rating "
            "JOIN comments c ON c.book = b.id JOIN books_custom_column_1_link ml ON ml.book = b.id "
            "JOIN custom_column_1 m ON m.id = ml.value WHERE b.title LIKE 'Edited%'")
    assert rows(ours, same) == rows(theirs, same) and len(rows(ours, same)) == 1
    cover = next(ours.glob("Ann B/Edited*/cover.jpg"))
    assert cover.stat().st_size > 0
    # a cover that got lost, or could not be stored the first time, comes along next time
    cover.unlink()
    with sqlite3.connect(ours / "metadata.db") as con:
        con.create_function("title_sort", 1, lambda t: t)
        con.execute("UPDATE books SET has_cover = 0")

    again = jobs.library_merge_job(ctx, payload)      # as after a restart in the middle
    assert (again["added"], again["formats"], again["here"], again["columns"]) == (0, 0, 4, [])
    assert cover.stat().st_size > 0
    both = jobs.library_merge_job(ctx, {**payload, "keep_both": True})
    assert (both["added"], both["here"]) == (1, 3)


FAILS = r"""
import os, sys
sys.path.insert(0, sys.argv[-4])
from calibre_helper import Helper
from calibre.library import db
from calibre.ebooks.metadata.book.base import Metadata
ours, theirs, work = sys.argv[-3:]

def check(right, got):          # calibre's Python leaves assert out
    if not right:
        raise SystemExit(f"wrong: {got}")

c = db(theirs).new_api
ids = []
for n in range(5):
    path = f"{work}/{n}.epub"
    with open(path, "wb") as f:
        f.write(b"book %d" % n)
    ids.append(c.add_books([(Metadata(f"Book {n}", ["One Author"]), {"EPUB": path})], run_hooks=False)[0][0])
with open(os.path.join(os.path.dirname(c.format_abspath(ids[4], "EPUB")), "cover.jpg"), "wb") as f:
    f.write(b"not an image")
c.set_field("cover", {ids[4]: 1})
c.close()
helper = Helper(ours)
real = helper._cover
def cover(book_id, here):
    if book_id == ids[0]:
        raise ValueError("this one breaks")
    return real(book_id, here)
helper._cover = cover
got = helper.copy_books(theirs, ids, 0)["results"]
check(["error" in one for one in got] == [True, False, False, False, False], got)
check(got[4].get("no_cover"), got)
items = [{"path": f"{work}/{n}.epub", "title": f"Import {n}", "authors": ["Another"]} for n in range(3)]
real_format = helper.cache.add_format
def add_format(book_id, fmt, path, **more):
    done = real_format(book_id, fmt, path, **more)
    if path.endswith("0.epub"):
        raise ValueError("this one breaks")
    return done
helper.cache.add_format = add_format
got = helper.add_books(items)["results"]
check(["error" in one for one in got] == [True, False, False], got)
helper.close()
"""


@needs_calibre
def test_a_book_that_fails_takes_no_other_with_it(tmp_path, monkeypatch):
    """Neither the next books by its author, nor a folder; and a broken cover costs only the cover."""
    ours, theirs, work = (tmp_path / n for n in ("ours", "theirs", "work"))
    for folder in (ours, theirs, work):
        folder.mkdir()
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(tmp_path / "calibre"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    (work / "fails.py").write_text(FAILS)
    run = subprocess.run(["calibre-debug", "-e", str(work / "fails.py"), "--", str(ROOT / "cps/library"), str(ours),
                          str(theirs), str(work)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    with sqlite3.connect(ours / "metadata.db") as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        books = sorted(path for (path,) in con.execute("SELECT path FROM books"))
    assert len(books) == 6
    assert sorted(str(p.parent.relative_to(ours)) for p in ours.rglob("*.epub")) == books
    assert sorted(str(p.relative_to(ours)) for p in ours.glob("[!.]*/*") if p.is_dir()) == books


STOPPED = r"""
import os, sys
sys.path.insert(0, sys.argv[-4])
from calibre_helper import Helper
from calibre.library import db
from calibre.ebooks.metadata.book.base import Metadata
ours, theirs, work = sys.argv[-3:]

def check(right, got):
    if not right:
        raise SystemExit(f"wrong: {got}")

def add(c, name):
    path = f"{work}/{name}.epub"
    with open(path, "wb") as f:
        f.write(name.encode())
    return c.add_books([(Metadata("Twin", ["Ann B"]), {"EPUB": path})], run_hooks=False)[0][0]

c = db(theirs).new_api
one, two = add(c, "one"), add(c, "two")
c.close()
helper = Helper(ours)
first = helper.copy_books(theirs, [one], 0)["results"][0]["book_id"]
# stopped here; the next merge starts with this book in the library
got = helper.copy_books(theirs, [one, two], first)["results"]
check(got[0].get("existing") and not got[0]["formats"], got)
check(not got[1].get("existing"), got)
got = helper.copy_books(theirs, [one, two], got[1]["book_id"])["results"]
check(all(book.get("existing") for book in got), got)
# a book whose file was lost gets it back, and only then says so
path = helper.cache.format_abspath(first, "EPUB")
os.remove(path)
got = helper.copy_books(theirs, [one], 99)["results"][0]
check(got["formats"] == ["EPUB"] and open(path, "rb").read() == b"one", got)
helper.close()
"""


@needs_calibre
def test_a_merge_that_was_stopped_goes_on_where_it_was(tmp_path, monkeypatch):
    ours, theirs, work = (tmp_path / n for n in ("ours", "theirs", "work"))
    for folder in (ours, theirs, work):
        folder.mkdir()
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(tmp_path / "calibre"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    (work / "stopped.py").write_text(STOPPED)
    run = subprocess.run(["calibre-debug", "-e", str(work / "stopped.py"), "--", str(ROOT / "cps/library"), str(ours),
                          str(theirs), str(work)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
