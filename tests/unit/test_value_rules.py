# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""scripts/value_rules.py: what incoming tags, series, publishers and languages become."""

import os
import shutil
import sqlite3
import sys
import time
import zipfile
from contextlib import closing, nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import value_rules as vr  # noqa: E402

pytestmark = pytest.mark.unit


def rules(*pairs, field="tags", options=(), known=()):
    known = {vr.fold(k) for k in known}
    return vr.Rules([vr.Rule(s, t, field, id=i) for i, (s, t) in enumerate(pairs, 1)],
                    {field: set(options)}, known=lambda f, keys: known & set(keys))


@pytest.fixture
def cwa_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    from cwa_db import CWA_DB
    CWA_DB().close()
    with closing(vr.connect()) as con:
        yield con


@pytest.mark.parametrize("given,expected", [
    (["SF"], ["Science Fiction"]),
    (["  sf "], ["Science Fiction"]),
    (["sF", "Science fiction"], ["Science Fiction"]),       # each once, in the rule's spelling
    (["Romantasy", "Dragons"], ["Romance", "Fantasy", "Dragons"]),
    (["Accessible book"], []),
    (["Dragons"], ["Dragons"]),
    ([""], []),
])
def test_rename_split_and_drop(given, expected):
    r = rules(("SF", ["Science Fiction"]), ("Romantasy", ["Romance", "Fantasy"]), ("Accessible book", []))
    assert r.clean("tags", given) == expected


def test_what_a_rule_gives_is_final():
    # From NextGen or a file: "Fiction" alone goes, the one "SF" brings along stays.
    assert rules(("SF", ["SF", "Fiction"]), ("Fiction", [])).clean("tags", ["SF", "Fiction"]) == ["SF", "Fiction"]
    r = rules(("LitFic", ["Literary Fiction"]), ("*fiction*", ["Fiction"]))
    assert r.clean("tags", ["LitFic", "Crime fiction"]) == ["Literary Fiction", "Fiction"]
    assert r.clean("tags", ["literary fiction"]) == ["Literary Fiction"]     # also when a book comes with it
    # A value may stay and bring another along.
    assert rules(("Dragons", ["Dragons", "Fantasy"])).clean("tags", ["dragons"]) == ["Dragons", "Fantasy"]


def test_accents_and_other_scripts():
    r = rules(("Pokémon", ["Games"]), ("王伟", ["X"]), ("STRASSE", ["Road"]))
    assert r.clean("tags", ["王维", "Poke\u0301mon", "王伟", "Straße"]) == ["王维", "Games", "X", "Road"]
    assert r.clean("tags", ["pokemon"]) == ["Games"]
    both = rules(("Résumé", ["CV"]), ("Resume", ["Continue"]))
    assert [both.clean("tags", [n]) for n in ("résumé", "resume")] == [["CV"], ["Continue"]]


def test_the_rules_spelling():
    r = rules(("SF", ["Science Fiction"]), ("BD", ["Bandes dessinées"]))
    assert r.clean("tags", ["science fiction", "bandes dessinees", "Dragons"]) == ["Science Fiction", "Bandes dessinées", "Dragons"]


def test_paused_rules_change_nothing():
    r = vr.Rules([vr.Rule("SF", ["Science Fiction"]), vr.Rule("Tor Books", ["Tor"], "publishers")], {"tags": {"paused"}})
    item = {"tags": ["SF"], "publisher": "Tor Books"}
    r.clean_item(item)
    assert item == {"tags": ["SF"], "publisher": "Tor"} and r.clean_found({"tags": ["SF"]}) == {}
    assert r.clean("tags", ["SF"]) == ["SF"] and r.explain("tags", "SF")[0] == ["Science Fiction"]


@pytest.mark.parametrize("pattern,yes,no", [
    ("nyt:*", ["nyt:hardcover=2011-08-07", "NYT:"], ["my nyt:"]),
    ("*bestseller*", ["New York Times Bestsellers", "bestseller"], ["best seller"]),
    ("Fiction*General", ["Fiction / General", "fictiongeneral"], ["Fiction", "General Fiction"]),
    ("a*b*c", ["abc", "aXbXc"], ["acb", "ab"]),
    ("ab*ba", ["abba"], ["aba"]),                          # the ends don't overlap
])
def test_stars(pattern, yes, no):
    r = rules((pattern, []))
    assert r.clean("tags", yes) == []
    assert r.clean("tags", no) == no


def test_the_exact_name_wins_then_the_most_specific_star():
    r = rules(("fic*", ["Short"]), ("fiction*", ["Long"]), ("Fiction Classics", ["Fiction Classics"]))
    assert r.clean("tags", ["fiction x", "fic", "fiction classics"]) == ["Long", "Short", "Fiction Classics"]


def test_many_stars_stay_quick():
    r = rules(("*" .join("a" * 60) + "*b", []))
    started = time.perf_counter()
    for _ in range(100):
        assert r.clean("tags", ["a" * 250]) == ["a" * 250]
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize("name,ok", [("*", False), ("* *", False), ("a*", False), ("ab*", True), ("a", True)])
def test_a_star_needs_letters(name, ok):
    assert vr.pattern_ok(name) is ok


def test_shop_categories_are_taken_apart():
    r = rules(("Epic", ["Epic Fantasy"]), ("Fiction / Romance / General", ["Love"]), options=["split"])
    assert r.clean("tags", ["Fiction / Fantasy / Epic"]) == ["Fiction", "Fantasy", "Epic Fantasy"]
    assert r.clean("tags", ["Dragons -- Juvenile fiction", "Books > Travel"]) == ["Dragons", "Juvenile fiction", "Books", "Travel"]
    assert r.clean("tags", ["Fiction / General"]) == ["Fiction"]
    assert r.clean("tags", ["General / General", "AC/DC", "Sci-Fi"]) == ["General", "AC/DC", "Sci-Fi"]
    assert r.clean("tags", ["fiction / romance / general"]) == ["Love"]     # a rule for the whole name first
    assert rules().clean("tags", ["Fiction / Fantasy"]) == ["Fiction / Fantasy"]


def test_only_tags_the_library_has():
    r = rules(("SF", ["Science Fiction"]), ("Zombies", ["Zombies"]), options=["known_only"], known=["Horror"])
    # What a rule gives counts as wanted, in the library or not.
    assert r.clean("tags", ["SF", "zombies", "horror", "BookTok"]) == ["Science Fiction", "Zombies", "horror"]
    assert dict(r.left_out) == {("tags", "BookTok"): 1}


def test_a_book_about_to_be_added():
    r = vr.Rules([vr.Rule("SF", ["Science Fiction"]), vr.Rule("Tor Books", ["Tor"], "publishers"),
                  vr.Rule("Misc", [], "series"), vr.Rule("enm", ["eng"], "languages")])
    item = {"title": "T", "tags": ["SF", "Space"], "publisher": "tor books", "series": "Misc", "series_index": 2.0,
            "languages": ["ENM"]}
    r.clean_item(item, str.lower)
    assert item == {"title": "T", "tags": ["Science Fiction", "Space"], "publisher": "Tor", "series": None,
                    "series_index": 2.0, "languages": ["eng"]}
    empty = {"tags": [], "publisher": None, "series": None, "languages": None}
    r.clean_item(empty)
    assert empty == {"tags": [], "publisher": None, "series": None, "languages": None}


def test_found_metadata_splits_at_commas():
    found = {"tags": ["Fiction, SF", "Fiction"], "publisher": None, "series": "Dune"}
    assert rules(("SF", ["Science Fiction"])).clean_found(found) == {"tags": ["Fiction", "Science Fiction"]}


# ── stored rules ──────────────────────────────────────────────────────────
def stored(con, field="tags"):
    return {r.source: r.targets for r in vr.load(con).rules if r.field == field}


def test_set_replace_and_undo(cwa_db):
    first = vr.set_rules(cwa_db, "tags", ["SF", "sf ", "SciFi"], ["Science Fiction"], "jo")
    assert stored(cwa_db) == {"SF": ["Science Fiction"], "SciFi": ["Science Fiction"]}
    # Science Fiction becomes something else: what led to it follows by itself.
    moved = vr.set_rules(cwa_db, "tags", ["Science Fiction"], ["Speculative"])
    assert vr.load(cwa_db).clean("tags", ["SF"]) == ["Speculative"]
    # Now something becomes Science Fiction, so that can't become something else.
    second = vr.set_rules(cwa_db, "tags", ["Space opera"], ["Science Fiction"])
    assert "Science Fiction" not in stored(cwa_db)
    assert vr.restore_rules(cwa_db, second) == 2
    assert stored(cwa_db)["Science Fiction"] == ["Speculative"] and "Space opera" not in stored(cwa_db)
    assert vr.restore_rules(cwa_db, moved) == 3
    assert stored(cwa_db) == {"SF": ["Science Fiction"], "SciFi": ["Science Fiction"]}
    # One of the first ones changed since: that one stays.
    vr.set_rules(cwa_db, "tags", ["SF"], ["San Francisco"])
    assert vr.restore_rules(cwa_db, first) == 1
    assert stored(cwa_db)["SF"] == ["San Francisco"] and "SciFi" not in stored(cwa_db)


def test_rules_follow_a_rename(cwa_db):
    vr.set_rules(cwa_db, "tags", ["SF"], ["Sci-Fi", "Space"])
    vr.set_rules(cwa_db, "series", ["SF"], ["Sci-Fi"])
    changes = vr.follow_names(cwa_db, "tags", {"sci-fi": ["Science Fiction"], "Space": ["Science Fiction"]})
    assert stored(cwa_db) == {"SF": ["Science Fiction"]} and stored(cwa_db, "series") == {"SF": ["Sci-Fi"]}
    vr.restore_rules(cwa_db, changes)
    assert stored(cwa_db) == {"SF": ["Sci-Fi", "Space"]}


def test_use_is_counted(cwa_db):
    vr.set_rules(cwa_db, "tags", ["SF"], ["Science Fiction"])
    vr.set_option(cwa_db, "tags", "known_only", True)
    cwa_db.commit()
    loaded = vr.load(known=lambda field, keys: set())
    for _ in range(2):
        loaded.clean("tags", ["SF", "BookTok"])
        vr.save_use(loaded)
    vr.save_use(loaded)
    assert [(r.hits, r.last_hit is not None) for r in vr.load(cwa_db).rules] == [(2, True)]
    assert [(r["name"], r["times"]) for r in vr.left_out(cwa_db, "tags")] == [("BookTok", 2)]


def test_no_table_or_no_file_means_no_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    sqlite3.connect(tmp_path / "cwa.db").close()
    assert not vr.load().active()
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path / "missing"))
    assert vr.load().clean("tags", ["SF"]) == ["SF"]


def test_an_unreadable_library_leaves_nothing_out(tmp_path):
    assert vr.known_in(str(tmp_path / "none.db"))("tags", ["a", "b"]) == {"a", "b"}


# ── books calibredb added ─────────────────────────────────────────────────
@pytest.fixture
def library(tmp_path):
    path = tmp_path / "metadata.db"
    shutil.copy(REPO / "empty_library" / "metadata.db", path)
    con = sqlite3.connect(path)
    con.create_function("title_sort", 1, lambda t: t)
    con.create_function("uuid4", 0, lambda: os.urandom(8).hex())
    yield con
    con.close()


def add_book(con, title, tags=(), series=None, languages=()):
    book = con.execute("INSERT INTO books (title) VALUES (?)", (title,)).lastrowid
    for t in tags:
        con.execute("INSERT INTO books_tags_link (book, tag) VALUES (?, ?)", (book, vr.value_id(con, "tags", t)))
    if series:
        con.execute("INSERT INTO books_series_link (book, series) VALUES (?, ?)", (book, vr.value_id(con, "series", series)))
    for n, code in enumerate(languages):
        con.execute("INSERT INTO books_languages_link (book, lang_code, item_order) VALUES (?, ?, ?)",
                    (book, vr.value_id(con, "languages", code), n))
    con.execute("DELETE FROM metadata_dirtied")
    return book


def tags_of(con, book):
    return [r[0] for r in con.execute("SELECT t.name FROM books_tags_link l JOIN tags t ON t.id = l.tag WHERE l.book = ?"
                                      " ORDER BY l.id", (book,))]


def test_settle_changes_only_the_new_books(library):
    old = add_book(library, "Old", ["SF", "Known"])
    new = add_book(library, "New", ["SF", "Junk", "Known", "Unknown"], "Dune saga", ["enm", "deu"])
    other = add_book(library, "Clean", ["Known"])
    r = vr.Rules([vr.Rule("SF", ["Science Fiction", "Space"], id=1), vr.Rule("Junk", [], id=2),
                  vr.Rule("Dune saga", ["Dune"], "series", id=3), vr.Rule("enm", ["eng"], "languages", id=4)],
                 {"tags": {"known_only"}})
    assert vr.settle(library, [new, other], r) == 1
    assert tags_of(library, new) == ["Science Fiction", "Space", "Known"]
    assert tags_of(library, old) == ["SF", "Known"] and tags_of(library, other) == ["Known"]
    names = {n for (n,) in library.execute("SELECT name FROM tags")}
    assert "SF" in names and not names & {"Junk", "Unknown"}      # gone with their last book
    assert library.execute("SELECT s.name, s.sort FROM series s JOIN books_series_link l ON l.series = s.id").fetchall() == [("Dune", "Dune")]
    assert [r[0] for r in library.execute("SELECT g.lang_code FROM books_languages_link l JOIN languages g ON g.id = l.lang_code"
                                          " ORDER BY item_order")] == ["eng", "deu"]
    assert library.execute("SELECT book FROM metadata_dirtied").fetchall() == [(new,)]
    assert dict(r.hits) == {1: 1, 2: 1, 3: 1, 4: 1} and dict(r.left_out) == {("tags", "Unknown"): 1}


def test_known_values(library):
    book = add_book(library, "A", ["Horror", "Épique"])
    vr.value_id(library, "tags", "Unused")
    assert vr.knows(library, "tags", ["horror", "épique", "unused", "x"]) == {"horror", "épique"}
    assert vr.knows(library, "tags", ["horror", "épique"], besides=[book]) == set()
    assert vr.value_id(library, "tags", "ÉPIQUE") == vr.value_id(library, "tags", "épique")   # no second spelling


# ── imports ───────────────────────────────────────────────────────────────
def make_epub(path, tags):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("c.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title><dc:creator>A</dc:creator>'
                   + "".join("<dc:subject>{}</dc:subject>".format(t) for t in tags) + "</metadata><manifest/><spine/></package>")
    return path


def test_a_book_only_calibre_can_read_is_tidied_right_after(cwa_db, library, tmp_path, capsys):
    import ingest_processor
    vr.set_rules(cwa_db, "tags", ["SF"], ["Science Fiction"])
    cwa_db.commit()
    book = add_book(library, "New", ["SF"])
    library.commit()
    p = ingest_processor.NewBookProcessor.__new__(ingest_processor.NewBookProcessor)
    p.metadata_db, p.last_added_book_ids = str(tmp_path / "metadata.db"), [book]
    p._title_sort_regex = p._get_title_sort_regex()
    p.library_writer = lambda: SimpleNamespace(exclusive=nullcontext)
    p._apply_value_rules()
    assert tags_of(library, book) == ["Science Fiction"]
    assert vr.load(cwa_db).rules[0].hits == 1
    p.metadata_db = str(tmp_path / "gone" / "metadata.db")       # never stops an import
    p._apply_value_rules()
    assert "Could not apply the tag rules" in capsys.readouterr().out


def test_a_batch_is_tidied_before_the_books_are_added(cwa_db, tmp_path, monkeypatch):
    import cwa_ingest_batch as ib
    monkeypatch.setenv("CWA_LIBRARY_DIR", str(tmp_path / "library"))
    vr.set_rules(cwa_db, "tags", ["SF"], ["Science Fiction"])
    vr.set_rules(cwa_db, "languages", ["enm"], ["eng"])
    cwa_db.commit()
    seen = []

    class Writer:
        def add_books(self, items, **kwargs):
            seen.extend(items)
            return [{"book_id": 1}, {"book_id": 2, "merged": True}, {"error": "no"}]

    items = [{"path": "a", "staged": "s", "tags": ["SF"], "languages": ["en-US"]}, {"path": "b", "tags": ["sf"]},
             {"path": "c", "tags": ["sf"], "languages": ["enm"]}]
    ib.import_batch(Writer(), items, "ignore", 5)
    assert [(i["tags"], i.get("languages")) for i in seen] == [
        (["Science Fiction"], ["eng"]), (["Science Fiction"], None), (["Science Fiction"], ["eng"])]
    assert items[0]["tags"] == ["SF"]        # the caller's own items stay as read
    # Only the book that came in as a new one counts.
    assert {r.source: r.hits for r in vr.load(cwa_db).rules} == {"SF": 1, "enm": 0}


def test_a_real_book_gets_its_tags_by_the_rules(cwa_db, library, tmp_path, monkeypatch):
    """From an EPUB's own metadata to the rows in the library, with the writer imports use."""
    import cwa_ingest_batch as ib
    root = tmp_path / "library"
    root.mkdir()
    shutil.move(tmp_path / "metadata.db", root / "metadata.db")
    monkeypatch.setenv("CWA_LIBRARY_DIR", str(root))
    monkeypatch.setenv("CWA_LIBRARY_WRITER", "native")
    vr.set_rules(cwa_db, "tags", ["SF"], ["Science Fiction"])
    vr.set_rules(cwa_db, "tags", ["nyt:*"], [])
    vr.set_option(cwa_db, "tags", "split", True)
    cwa_db.commit()
    epub = make_epub(tmp_path / "b.epub", ["SF", "nyt:fiction=2020", "Fiction / Space Opera"])
    item = ib.prepare(str(epub), str(tmp_path / "work"), False)
    writer = ib.writer_module().get_writer(root, kind="native", lock_dir=tmp_path)
    [result] = ib.import_batch(writer, [item], "new_record", 30)
    con = sqlite3.connect(root / "metadata.db")
    assert tags_of(con, result["book_id"]) == ["Science Fiction", "Fiction", "Space Opera"]
    assert [n for (n,) in con.execute("SELECT name FROM tags ORDER BY name")] == ["Fiction", "Science Fiction", "Space Opera"]
    con.close()
