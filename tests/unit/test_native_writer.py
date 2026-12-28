# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for cps/library/native_writer.py.

The rule tests run anywhere. The oracle test needs calibre (calibredb + calibre-debug):
it adds the same books through calibre (CacheWriter) and through the native writer into
two empty libraries, then checks that calibre reads back identical metadata from both and
that calibredb check_library finds nothing wrong. A calibre release that changes what an
add writes fails this test instead of users' libraries.
"""

import io
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from cps.library import native_writer as nw
from cps.library import writer as w

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
EMPTY_DB = ROOT / "empty_library" / "metadata.db"
HAS_CALIBRE = bool(shutil.which("calibredb") and shutil.which("calibre-debug"))


# ── calibre's text rules ──────────────────────────────────────────────────
@pytest.fixture(scope="module")
def rules():
    return nw.Rules(ui_lang="en")


@pytest.mark.parametrize("author,expected", [
    ("Ursula K. Le Guin", "Guin, Ursula K. Le"),
    ("Plato", "Plato"),
    ("Smith, John", "Smith, John"),                     # already sorted (comma method)
    ("Dr. John Smith Jr.", "Smith, John Jr."),          # prefix dropped, suffix kept
    ("Acme Software Inc.", "Acme Software Inc."),       # copy word
    ("John (Jack) Ronald Smith", "Smith, John Ronald"),
    ("Ludwig van Beethoven", "Beethoven, Ludwig van"),  # surname prefixes off by default
    ("", ""),
])
def test_author_sort(rules, author, expected):
    assert rules.author_sort(author) == expected


def test_author_sort_tweaks():
    r = nw.Rules({"author_use_surname_prefixes": True}, ui_lang="en")
    assert r.author_sort("Ludwig van Beethoven") == "van Beethoven, Ludwig"
    assert nw.Rules({"author_sort_copy_method": "copy"}).author_sort("A B") == "A B"


@pytest.mark.parametrize("automerge", ["ignore", "overwrite"])
def test_volumes_with_one_title_do_not_replace_each_other(tmp_path, automerge):
    lib = _library(tmp_path)
    writer = _writer(lib, tmp_path)
    one, two = (_item(_book(tmp_path, f"{n}.epub", f"volume {n}".encode()), title="Saga", authors=["B. Vaughan"],
                      series="Saga", series_index=n) for n in (1, 2))
    assert writer.add_books([one, two], automerge=automerge) == [{"book_id": 1}, {"book_id": 2}]
    assert writer.add_books([dict(two, series="saga")], automerge=automerge)[0]["book_id"] == 2
    files = sorted(p.read_bytes() for p in lib.rglob("*.epub"))
    assert files == [b"volume 1", b"volume 2"]


def test_split_authors(rules):
    assert rules.split_authors("Terry Pratchett and Neil Gaiman") == ["Terry Pratchett", "Neil Gaiman"]
    assert rules.split_authors("A & B with C") == ["A", "B", "C"]
    assert rules.split_authors("Tom && Jerry") == ["Tom & Jerry"]


@pytest.mark.parametrize("title,lang,expected", [
    ("The Left Hand of Darkness", None, "Left Hand of Darkness, The"),
    ("An Article", None, "Article, An"),
    ("A", None, "A"),
    ("“A Quoted Title”", None, "Quoted Title, A"),
    ("Der Zauberberg", None, "Der Zauberberg"),         # English articles by default
    ("Der Zauberberg", "deu", "Zauberberg, Der"),
    ("L'Étranger", "fra", "Étranger, L'"),
])
def test_title_sort(rules, title, lang, expected):
    assert rules.title_sort(title, lang) == expected


def test_paths(rules):
    assert rules.path_name(7, "Le Petit Prince", "Antoine de Saint-Exupéry") == \
        "Antoine de Saint-Exupery/Le Petit Prince (7)"
    assert rules.path_name(3, "What? A: Title", "Trailing Dots...") == "Trailing Dots__/What_ A_ Title (3)"
    assert rules.path_name(4, "CON", "CON") == "CONw/CON (4)"
    assert rules.path_name(5, "", "") == "Unknown/Unknown (5)"
    long = rules.path_name(9, "T" * 150, "A" * 150)
    author, title = long.split("/")
    assert len(author) == 96 and title == "T" * 96 + " (9)"  # PATH_LIMIT 100 - 2 - 2
    assert nw.Rules.file_name("Title", "Author", 5) == "Title - Author"


def test_languages_and_dates():
    assert nw.canonicalize_lang("en") == "eng"
    assert nw.canonicalize_lang("en-GB") == "eng"
    assert nw.canonicalize_lang("deu") == "deu"
    assert nw.canonicalize_lang("") is None
    assert nw._iso_date("1969-03-01") == "1969-03-01 00:00:00+00:00"
    assert nw._iso_date("1924-03").startswith("1924-03-15")
    assert nw._iso_date("garbage") is None


# ── writer behaviour (no calibre needed) ──────────────────────────────────
def _library(tmp_path, name="lib"):
    lib = tmp_path / name
    lib.mkdir()
    shutil.copy(EMPTY_DB, lib / "metadata.db")
    with sqlite3.connect(lib / "metadata.db") as db:  # shipped db has books seq = 1
        db.execute("DELETE FROM sqlite_sequence")
    return lib


def _book(tmp_path, name, data=b"PK\x03\x04 epub bytes"):
    p = tmp_path / "in" / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(data)
    return p


def _item(path, **kw):
    item = {"path": str(path), "fmt": "EPUB", "title": None, "authors": [], "tags": [],
            "series": None, "series_index": None, "publisher": None, "pubdate": None,
            "languages": [], "identifiers": {}, "comments": None, "cover_path": None}
    item.update(kw)
    return item


def _writer(lib, tmp_path):
    return nw.NativeWriter(lib, lock_dir=tmp_path / "locks", calibredb="/nonexistent/calibredb")


def test_adds_rows_files_and_dirty_marks(tmp_path):
    lib = _library(tmp_path)
    src = _book(tmp_path, "b.epub")
    out = _writer(lib, tmp_path).add_books([_item(
        src, title="The Hobbit", authors=["J. R. R. Tolkien"], tags=["Fantasy"],
        series="Middle-earth", series_index=1, publisher="Allen & Unwin", pubdate="1937-09-21",
        languages=["en"], identifiers={"ISBN": "9780547928227"}, comments="<p>x</p>")])
    assert out == [{"book_id": 1}]
    db = sqlite3.connect(lib / "metadata.db")
    title, sort, asort, path, uuid, flags, pubdate = db.execute(
        "SELECT title, sort, author_sort, path, uuid, flags, pubdate FROM books").fetchone()
    assert (title, sort, asort) == ("The Hobbit", "Hobbit, The", "Tolkien, J. R. R.")
    assert path == "J. R. R. Tolkien/The Hobbit (1)" and len(uuid) == 36 and flags == 1
    assert pubdate.startswith("1937-09-21")
    assert db.execute("SELECT format, name, uncompressed_size FROM data").fetchone() == \
        ("EPUB", "The Hobbit - J. R. R. Tolkien", src.stat().st_size)
    assert (lib / path / "The Hobbit - J. R. R. Tolkien.epub").read_bytes() == src.read_bytes()
    assert src.exists()  # copied, never moved
    assert db.execute("SELECT type, val FROM identifiers").fetchall() == [("isbn", "9780547928227")]
    assert db.execute("SELECT book FROM metadata_dirtied").fetchall() == [(1,)]
    assert db.execute("SELECT name, sort FROM series").fetchone() == ("Middle-earth", "Middle-earth")


def test_duplicates_follow_automerge(tmp_path):
    lib = _library(tmp_path)
    writer = _writer(lib, tmp_path)
    first = _item(_book(tmp_path, "a.epub"), title="Duplicate Me", authors=["Dup Author"])
    again = _item(_book(tmp_path, "b.epub"), title="duplicate-me", authors=["dup author"])
    assert writer.add_books([first]) == [{"book_id": 1}]
    assert writer.add_books([again], automerge="ignore") == [{"book_id": 1, "duplicate": True}]
    assert writer.add_books([dict(again, fmt="KEPUB")], automerge="ignore") == \
        [{"book_id": 1, "merged": True}]  # a format the book lacks is added
    assert writer.add_books([again], automerge="new_record") == [{"book_id": 2}]
    db = sqlite3.connect(lib / "metadata.db")
    assert db.execute("SELECT count(*) FROM authors").fetchone()[0] == 1  # same author reused
    assert db.execute("SELECT path FROM books WHERE id=2").fetchone()[0] == "Dup Author/duplicate-me (2)"


def test_bad_item_fails_alone(tmp_path):
    lib = _library(tmp_path)
    good = _item(_book(tmp_path, "g.epub"), title="Good", authors=["A B"])
    gone = _item(tmp_path / "missing.epub", title="Gone", authors=["A B"])
    out = _writer(lib, tmp_path).add_books([good, gone, dict(good, title="Good Two")])
    assert out[0] == {"book_id": 1} and "error" in out[1] and out[2] == {"book_id": 2}


def test_failed_batch_leaves_nothing(tmp_path, monkeypatch):
    lib = _library(tmp_path)
    writer = _writer(lib, tmp_path)
    calls = {"n": 0}
    real = nw.NativeWriter._put_format

    def put_format(self, *a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise sqlite3.OperationalError("database is locked")
        return real(self, *a, **kw)

    monkeypatch.setattr(nw.NativeWriter, "_put_format", put_format)
    items = [_item(_book(tmp_path, f"{i}.epub"), title=f"T{i}", authors=["A B"]) for i in range(3)]
    with pytest.raises(w.WriterError) as info:
        writer.add_books(items)
    assert info.value.retryable
    assert sqlite3.connect(lib / "metadata.db").execute("SELECT count(*) FROM books").fetchone()[0] == 0
    assert not any(p.is_file() for p in lib.rglob("*.epub"))


def test_files_left_by_a_killed_batch_do_not_block_the_retry(tmp_path, capsys):
    # A worker killed after copying but before COMMIT: the rows rolled back, the
    # files stayed, and the retry gets the same id and the same folder.
    lib = _library(tmp_path)
    src = _book(tmp_path, "v.epub", b"PK\x03\x04 new bytes")
    left = lib / "Bench Author" / "Volume 2 (1)"
    left.mkdir(parents=True)
    (left / "Volume 2 - Bench Author.epub").write_bytes(b"stale")
    (left / "cover.jpg").write_bytes(b"stale cover")
    out = _writer(lib, tmp_path).add_books([_item(src, title="Volume 2", authors=["Bench Author"])])
    assert out == [{"book_id": 1}]
    assert (left / "Volume 2 - Bench Author.epub").read_bytes() == src.read_bytes()
    assert not (left / "cover.jpg").exists()  # not this book's cover
    assert "leftover" in capsys.readouterr().err


def test_a_committed_books_folder_is_never_cleared(tmp_path):
    lib = _library(tmp_path)
    writer = _writer(lib, tmp_path)
    writer.add_books([_item(_book(tmp_path, "a.epub"), title="Kept", authors=["A B"])])
    db = sqlite3.connect(lib / "metadata.db")
    db.create_function("title_sort", 1, lambda t: t)  # calibre's update trigger calls it
    db.execute("UPDATE books SET path='A B/Next (2)' WHERE id=1")  # odd, but someone owns it
    db.commit()
    owned = lib / "A B" / "Next (2)"
    owned.mkdir(parents=True)
    (owned / "keep.txt").write_text("x")
    writer.add_books([_item(_book(tmp_path, "n.epub"), title="Next", authors=["A B"])])
    assert (owned / "keep.txt").exists()


KILL_CHILD = """
import os, sys, json
sys.path.insert(0, sys.argv[1])
from cps.library import native_writer as nw
lib, locks, when, items = sys.argv[2], sys.argv[3], sys.argv[4], json.loads(sys.argv[5])
writer = nw.NativeWriter(lib, lock_dir=locks, calibredb="/nonexistent/calibredb")
if when == "mid":            # die while copying the third book, before COMMIT
    real, n = nw.NativeWriter._put_format, [0]
    def put_format(self, *a, **kw):
        n[0] += 1
        if n[0] == 3:
            os._exit(9)
        return real(self, *a, **kw)
    nw.NativeWriter._put_format = put_format
writer.add_books(items, automerge="new_record")
if when == "after":          # committed, but the caller never got to record it
    os._exit(9)
"""


def _killed_batch(tmp_path, lib, when, items):
    proc = subprocess.run([sys.executable, "-c",
                           KILL_CHILD, str(ROOT), str(lib), str(tmp_path / "locks"), when,
                           json.dumps(items)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 9, proc.stderr


def _book_files(lib):
    return sorted(p.relative_to(lib).as_posix() for p in lib.rglob("*.epub"))


def test_killed_batch_leaves_no_files_behind(tmp_path):
    lib = _library(tmp_path)
    items = [_item(_book(tmp_path, f"k{i}.epub"), title=f"Killed {i}", authors=["K Author"])
             for i in range(4)]
    _killed_batch(tmp_path, lib, "mid", items)
    assert _book_files(lib)                          # the dead batch left copies
    db = sqlite3.connect(lib / "metadata.db")
    assert db.execute("SELECT count(*) FROM books").fetchone()[0] == 0
    # another book first, so the retry gets different ids and folders
    other = _item(_book(tmp_path, "o.epub"), title="Other", authors=["O Author"])
    writer = _writer(lib, tmp_path)
    assert writer.add_books([other]) == [{"book_id": 1}]
    assert _book_files(lib) == ["O Author/Other (1)/Other - O Author.epub"]
    assert not (lib / "K Author").exists()
    out = writer.add_books(items, automerge="new_record")
    assert [r["book_id"] for r in out] == [2, 3, 4, 5]
    assert len(_book_files(lib)) == 5


def test_retry_after_a_kill_past_commit_adds_nothing_twice(tmp_path):
    lib = _library(tmp_path)
    items = [_item(_book(tmp_path, f"c{i}.epub"), title=f"Committed {i}", authors=["C Author"],
                   uuid=f"00000000-0000-5000-8000-00000000000{i}") for i in range(3)]
    _killed_batch(tmp_path, lib, "after", items)
    writer = _writer(lib, tmp_path)
    out = writer.add_books(items, automerge="new_record")
    assert out == [{"book_id": i + 1, "recovered": True} for i in range(3)]
    db = sqlite3.connect(lib / "metadata.db")
    assert db.execute("SELECT count(*) FROM books").fetchone()[0] == 3
    assert db.execute("SELECT uuid FROM books WHERE id=1").fetchone()[0] == items[0]["uuid"]
    assert len(_book_files(lib)) == 3


def test_a_retried_book_a_power_cut_emptied_gets_its_file_back(tmp_path):
    lib = _library(tmp_path)
    item = _item(_book(tmp_path, "b.epub"), title="Cut", authors=["A B"], uuid="00000000-0000-5000-8000-000000000001")
    writer = _writer(lib, tmp_path)
    assert writer.add_books([item]) == [{"book_id": 1}]
    stored = next(lib.glob("A B/*/*.epub"))
    whole = stored.read_bytes()
    for damage in (lambda: stored.write_bytes(b""), stored.unlink, lambda: stored.write_bytes(whole + b"polished")):
        damage()
        assert writer.add_books([item]) == [{"book_id": 1, "recovered": True}]
    assert stored.read_bytes() == whole + b"polished"      # a book that isn't short is left alone
    stored.unlink()
    writer.add_books([item])
    assert stored.read_bytes() == whole
    assert sqlite3.connect(lib / "metadata.db").execute("SELECT COUNT(*) FROM data").fetchone()[0] == 1


def test_uuids_are_looked_up_once_for_a_batch(tmp_path, monkeypatch):
    """books.uuid has no index: a query for each book read the whole library each time."""
    lib = _library(tmp_path)
    items = [_item(_book(tmp_path, f"u{i}.epub"), title=f"Once {i}", authors=["U Author"],
                   uuid=f"00000000-0000-5000-8000-00000000000{i}") for i in range(4)]
    writer, asked, connect = _writer(lib, tmp_path), [], nw.NativeWriter._connect

    def traced(self, *args, **kwargs):
        conn = connect(self, *args, **kwargs)
        conn.set_trace_callback(asked.append)
        return conn
    monkeypatch.setattr(nw.NativeWriter, "_connect", traced)
    writer.add_books(items[:1], automerge="new_record")
    asked.clear()
    # a book that is in, a new one, the same new one again
    out = writer.add_books([items[0], items[1], items[1], items[2]], automerge="new_record")
    assert [(r["book_id"], r.get("recovered", False)) for r in out] == [(1, True), (2, False), (2, True), (3, False)]
    assert len([sql for sql in asked if "WHERE uuid" in sql]) == 1
    # a file that can't be added starts the lists anew: what the batch added so far is still known
    missing = dict(items[3], path=str(tmp_path / "gone.epub"))
    out = writer.add_books([missing, items[2], items[3]], automerge="new_record")
    assert "error" in out[0] and out[1] == {"book_id": 3, "recovered": True} and out[2] == {"book_id": 4}


def test_items_without_uuid_get_calibres_random_one(tmp_path):
    lib = _library(tmp_path)
    writer = _writer(lib, tmp_path)
    item = _item(_book(tmp_path, "r.epub"), title="Random", authors=["R A"])
    writer.add_books([item])
    writer.add_books([item], automerge="new_record")
    uuids = [r[0] for r in sqlite3.connect(lib / "metadata.db").execute("SELECT uuid FROM books")]
    assert len(set(uuids)) == 2 and all(len(u) == 36 for u in uuids)


def test_unknown_schema_uses_calibre(tmp_path, monkeypatch):
    lib = _library(tmp_path)
    db = sqlite3.connect(lib / "metadata.db")
    db.execute("PRAGMA user_version=99")
    db.close()
    seen = []
    monkeypatch.setattr(w.CacheWriter, "add_books",
                        lambda self, items, **kw: seen.append(items) or [{"book_id": 42}])
    out = _writer(lib, tmp_path).add_books([_item(_book(tmp_path, "x.epub"), title="X")])
    assert out == [{"book_id": 42}] and len(seen) == 1


def test_get_writer_native_kind(tmp_path):
    assert type(w.get_writer(tmp_path, kind="native", lock_dir=tmp_path)).__name__ == "NativeWriter"


# ── oracle: calibre reads back the same library ───────────────────────────
def _png(path, mode="RGB"):
    from PIL import Image
    buf = io.BytesIO()
    Image.new(mode, (40, 60), (200, 30, 30) if mode == "RGB" else (200, 30, 30, 128)).save(buf, "PNG")
    path.write_bytes(buf.getvalue())
    return path


def _jpeg(path):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 60), (30, 30, 200)).save(buf, "JPEG")
    path.write_bytes(buf.getvalue())
    return path


ORACLE_BOOKS = [
    dict(title="The Left Hand of Darkness", authors=["Ursula K. Le Guin"], tags=["Science Fiction", "Classic"],
         series="Hainish Cycle", series_index=4.0, publisher="Ace Books", pubdate="1969-03-01",
         languages=["en"], identifiers={"isbn": "9780306406157", "Goodreads": "42"}, comments="<p>Genly Ai.</p>",
         cover="jpeg"),
    dict(title="The Dispossessed", authors=["Ursula K. Le Guin"], series="Hainish Cycle", languages=["eng"], cover="png"),
    dict(title="Rocannon's World", authors=["Ursula K. Le Guin"], series="Hainish Cycle"),
    dict(title="Der Zauberberg", authors=["Thomas Mann"], languages=["de"], pubdate="1924"),
    dict(title="Le Petit Prince", authors=["Antoine de Saint-Exupéry"], languages=["fr"]),
    dict(title="“A Quoted Title”", authors=["Dr. John Smith Jr."]),
    dict(title="Good Omens", authors=["Terry Pratchett and Neil Gaiman"]),
    dict(title="The Talisman", authors=["Stephen King", "Peter Straub"]),
    dict(title="Collected Works", authors=["Acme Software Inc."]),
    dict(title="Smith, Comma Author", authors=["Smith, John"]),
    dict(title="ノルウェイの森", authors=["村上 春樹"], languages=["ja"]),
    dict(title="A" * 150, authors=["B" * 120]),
    dict(title='What? A Title: With * Bad / Chars | "quotes"', authors=["Odd <Name>"]),
    dict(title="CON", authors=["CON"]),
    dict(title="", authors=[]),
    dict(title="Series Next 1", authors=["Seri Es"], series="Auto Series"),
    dict(title="Series Next 2", authors=["Seri Es"], series="Auto Series"),
    dict(title="Tags Case", authors=["T Ag"], tags=["science fiction", "Fantasy", "fantasy"]),
    dict(title="Many Langs", authors=["L Ang"], languages=["en", "de", "und"]),
    dict(title="Pub Only", authors=["P Ub"], publisher="ace books"),
    dict(title="Duplicate Me", authors=["Dup Author"], languages=["en"]),
    dict(title="duplicate me", authors=["dup author"], languages=["en"]),
    dict(title="Duplicate Me", authors=["Dup Author"], languages=["de"]),
    dict(title="RGBA cover", authors=["C Over"], cover="rgba"),
]
FIELDS = ("title,authors,author_sort,tags,series,series_index,publisher,pubdate,languages,"
          "identifiers,comments,formats,cover")


def _oracle_items(folder: Path):
    folder.mkdir(parents=True)
    items = []
    for n, spec in enumerate(ORACLE_BOOKS):
        spec = dict(spec)
        cover = spec.pop("cover", None)
        path = folder / f"book{n:03d}.epub"
        path.write_bytes(b"PK\x03\x04 not really an epub " + str(n).encode())
        if cover == "jpeg":
            spec["cover_path"] = str(_jpeg(folder / f"c{n}.jpg"))
        elif cover:
            spec["cover_path"] = str(_png(folder / f"c{n}.png", "RGBA" if cover == "rgba" else "RGB"))
        items.append(_item(path, **spec))
    return items


def _calibre_view(lib: Path):
    out = subprocess.run(["calibredb", "list", "--for-machine", "-f", FIELDS, "--library-path", str(lib)],
                         capture_output=True, text=True, check=True).stdout
    # calibre 9.21 prints "Upgrading database..." behind the list of a new library
    books, _ = json.JSONDecoder().raw_decode(out[out.index("["):])
    for b in books:
        b["formats"] = sorted(Path(p).name for p in b.get("formats") or [])
        b["cover"] = bool(b.get("cover"))
    db = sqlite3.connect(lib / "metadata.db")
    cols = {i: (s, p) for i, s, p in db.execute("SELECT id, sort, path FROM books")}
    return {b["id"]: dict(b, sort=cols[b["id"]][0], path=cols[b["id"]][1]) for b in books}


@pytest.mark.skipif(not HAS_CALIBRE, reason="needs calibre (calibredb, calibre-debug)")
@pytest.mark.parametrize("automerge", ["ignore", "overwrite", "new_record"])
def test_oracle_same_as_calibre(tmp_path, automerge):
    views = {}
    for kind in ("cache", "native"):
        lib = _library(tmp_path, kind)
        writer = w.get_writer(lib, kind=kind, lock_dir=tmp_path / f"locks-{kind}")
        try:
            result = writer.add_books(_oracle_items(tmp_path / f"in-{kind}"), automerge=automerge)
        finally:
            if hasattr(writer, "close"):
                writer.close()
            w._writers.pop(str(lib.resolve()), None)
        assert not [r for r in result if "error" in r], result
        views[kind] = (result, _calibre_view(lib))
        check = subprocess.run(["calibredb", "check_library", "--csv", "--library-path", str(lib)],
                               capture_output=True, text=True, check=True)
        assert [line for line in check.stdout.splitlines() if "," in line] == [], check.stdout

    (cache_result, cache_view), (native_result, native_view) = views["cache"], views["native"]
    assert native_result == cache_result
    assert native_view.keys() == cache_view.keys()
    for book_id, expected in cache_view.items():
        got = native_view[book_id]
        if not expected["path"].isascii() or any(ord(c) > 127 for a in expected["authors"] for c in a):
            # calibre transliterates with its own tables, we with unidecode: folder and
            # file names of non-Latin authors may differ (calibre renames them on the next
            # edit). Everything stored in the database must still match.
            for key in ("path", "formats"):
                expected.pop(key), got.pop(key)
        assert got == expected, book_id


def _upgrade_to_28(db_path):
    """Apply calibre's schema upgrades 25 -> 28 (schema_upgrades.py) that touch tables
    this writer uses, as calibre 9.x does the first time it opens a library."""
    with sqlite3.connect(db_path) as db:
        for t in ("publishers", "series", "tags", "languages", "ratings"):
            db.execute(f"ALTER TABLE {t} ADD COLUMN link TEXT NOT NULL DEFAULT ''")
        db.executescript("""
            CREATE TABLE books_pages_link (
                book INTEGER PRIMARY KEY,
                pages INTEGER DEFAULT 0 NOT NULL,
                algorithm INTEGER DEFAULT 0 NOT NULL,
                format TEXT DEFAULT '' NOT NULL COLLATE NOCASE,
                format_size INTEGER DEFAULT 0 NOT NULL,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                needs_scan INTEGER NOT NULL DEFAULT 0 CHECK(needs_scan IN (0, 1)),
                FOREIGN KEY (book) REFERENCES books(id) ON DELETE CASCADE);
            CREATE TRIGGER books_pages_link_create_trigger AFTER INSERT ON books FOR EACH ROW
            BEGIN INSERT INTO books_pages_link(book) VALUES(NEW.id); END;
            DROP VIEW IF EXISTS meta;
            CREATE TABLE book_storage (id INTEGER PRIMARY KEY, book INTEGER NOT NULL,
                format TEXT NOT NULL COLLATE NOCASE, user_type TEXT NOT NULL, user TEXT NOT NULL,
                timestamp REAL NOT NULL, data TEXT NOT NULL DEFAULT '{}',
                UNIQUE(book, format, user_type, user),
                FOREIGN KEY (book) REFERENCES books(id) ON DELETE CASCADE);
        """)
        cols = {r[1] for r in db.execute("PRAGMA table_info(books)")}
        for c in ("flags", "isbn", "lccn"):
            if c in cols:
                db.execute(f"ALTER TABLE books DROP COLUMN {c}")
        db.execute("PRAGMA user_version = 28")


def test_calibre_9_schema_28(tmp_path):
    lib = _library(tmp_path)
    _upgrade_to_28(lib / "metadata.db")
    writer = _writer(lib, tmp_path)
    out = writer.add_books([
        _item(_book(tmp_path, "a.epub"), title="New Schema", authors=["Some One"],
              series="S", tags=["T"], publisher="P", languages=["en"]),
        _item(_book(tmp_path, "b.epub"), title="Second", authors=["Some One"])])
    assert out == [{"book_id": 1}, {"book_id": 2}]  # native path, not the calibre fallback
    db = sqlite3.connect(lib / "metadata.db")
    # one pages row per book (trigger + writer), queued for counting like calibre's add
    assert db.execute("SELECT book, needs_scan FROM books_pages_link ORDER BY book").fetchall() == \
        [(1, 1), (2, 1)]
    assert db.execute("SELECT name FROM series").fetchall() == [("S",)]
    assert db.execute("PRAGMA user_version").fetchone()[0] == 28


def test_new_books_are_flagged_for_page_counting(tmp_path):
    """calibre 9 counts pages only for books with needs_scan=1; its insert trigger makes 0."""
    lib = _library(tmp_path)
    with sqlite3.connect(lib / "metadata.db") as db:
        db.executescript("""
            CREATE TABLE books_pages_link (book INTEGER PRIMARY KEY, pages INTEGER DEFAULT 0 NOT NULL,
                needs_scan INTEGER NOT NULL DEFAULT 0 CHECK(needs_scan IN (0, 1)));
            CREATE TRIGGER books_pages_link_create_trigger AFTER INSERT ON books FOR EACH ROW
            BEGIN INSERT INTO books_pages_link(book) VALUES(NEW.id); END;
        """)
    out = _writer(lib, tmp_path).add_books([_item(_book(tmp_path, "p.epub"), title="Pages", authors=["A B"])])
    assert out == [{"book_id": 1}]
    db = sqlite3.connect(lib / "metadata.db")
    assert db.execute("SELECT book, pages, needs_scan FROM books_pages_link").fetchall() == [(1, 0, 1)]


# ── a book that fails in the middle of a batch ────────────────────────────
def _names(lib):
    """title: (authors, tags, series)"""
    with sqlite3.connect(lib / "metadata.db") as db:
        return {title: row for title, *row in db.execute(
            "SELECT title, (SELECT group_concat(name) FROM authors a JOIN books_authors_link l ON l.author = a.id "
            "WHERE l.book = b.id), (SELECT group_concat(name) FROM tags t JOIN books_tags_link l ON l.tag = t.id "
            "WHERE l.book = b.id), (SELECT name FROM series s JOIN books_series_link l ON l.series = s.id "
            "WHERE l.book = b.id) FROM books b")}


@pytest.mark.parametrize("order", [("Other", "New"), ("New", "Other")])
def test_a_book_that_fails_leaves_the_next_ones_their_own_names(tmp_path, monkeypatch, order):
    lib = _library(tmp_path)
    items = [_item(_book(tmp_path, f"{n}.epub"), title=f"{n} {who}", authors=[f"{who} Person"], tags=[f"{who} tag"],
                   series=f"{who} series") for n, who in enumerate(("New", *order))]
    copy = shutil.copyfile

    def broken(src, dst, **more):
        copy(src, dst, **more)
        if str(src).endswith("0.epub"):
            raise OSError(5, "Input/output error")
    monkeypatch.setattr(nw.shutil, "copyfile", broken)
    out = _writer(lib, tmp_path).add_books(items)
    assert ["error" in one for one in out] == [True, False, False]
    assert _names(lib) == {f"{n} {who}": [f"{who} Person", f"{who} tag", f"{who} series"]
                           for n, who in enumerate(order, 1)}
    with sqlite3.connect(lib / "metadata.db") as db:
        paths = sorted(path for (path,) in db.execute("SELECT path FROM books"))
    # nothing of the one that failed is left in the library
    assert sorted(str(p.relative_to(lib)) for p in lib.glob("*/*") if p.is_dir()) == paths
    assert sorted(str(p.parent.relative_to(lib)) for p in lib.glob("*/*/*")) == paths


def test_a_batch_that_is_not_stored_keeps_the_files_it_replaced(tmp_path, monkeypatch):
    lib = _library(tmp_path)
    writer = _writer(lib, tmp_path)
    book = dict(title="Here", authors=["A B"])
    writer.add_books([_item(_book(tmp_path, "a.epub", b"old"), **book)])
    monkeypatch.setattr(nw._State, "mark_dirty", lambda *_a: (_ for _ in ()).throw(RuntimeError("stopped")))
    with pytest.raises(RuntimeError):
        writer.add_books([_item(_book(tmp_path, "b.epub", b"new"), **book)], automerge="overwrite")
    assert [p.read_bytes() for p in lib.rglob("*.epub")] == [b"new"]
