# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""An app.db that Calibre-Web NextGen has used opens in CWA, with what NextGen keeps in tables
of its own. The schema is NextGen's, taken from a real install."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from cps import from_nextgen, ub

pytestmark = pytest.mark.unit

SCHEMA = Path(__file__).parents[1] / "fixtures" / "nextgen" / "app-4.1.97.sql"
AT = "2026-12-20 10:00:00.000000"
ADMIN, BROWSER, LIMITED, PLAIN = 1, 2, 3, 4
SPAN = {"chapterFilename": "OEBPS/c1.xhtml", "chapterProgress": 0.1, "chapterTitle": "Chapter I",
        "startPath": "span#kobo\\.4\\.1", "startChar": 0, "endPath": "span#kobo\\.4\\.1", "endChar": 9}
SENT = {"id": "kobo-1", "type": "highlight", "highlightedText": "down the rabbit hole",
        "highlightColor": "#B2E1E8", "clientLastModifiedUtc": "2026-12-20T10:00:00Z", "location": {"span": SPAN}}


def add(con, table, **values):
    """Insert a row; columns that must have a value and got none get 0."""
    for _, name, kind, notnull, default, pk in con.execute(f'PRAGMA table_info("{table}")').fetchall():
        if notnull and default is None and not pk and name not in values:
            values[name] = AT if "DATE" in kind.upper() else 0
    return con.execute(f'INSERT INTO "{table}" ({",".join(chr(34) + k + chr(34) for k in values)}) '
                       f'VALUES ({",".join("?" * len(values))})', list(values.values())).lastrowid


@pytest.fixture
def nextgen(tmp_path, monkeypatch):
    library = tmp_path / "library"
    library.mkdir()
    with closing(sqlite3.connect(library / "metadata.db")) as lib, lib:
        lib.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, uuid TEXT, path TEXT)")
        lib.execute("CREATE TABLE data (book INTEGER, format TEXT, name TEXT)")
        lib.executemany("INSERT INTO books VALUES (?, ?, ?)", [(i, f"uuid-{i}", f"A/B{i}") for i in (1, 2, 3)])
        lib.executemany("INSERT INTO data VALUES (?, 'EPUB', 'b')", [(1,), (2,), (3,)])
    path = tmp_path / "app.db"
    with closing(sqlite3.connect(path)) as con, con:
        con.executescript(SCHEMA.read_text())
        add(con, "settings", config_calibre_dir=str(library), config_calibre_web_title="Calibre-Web NextGen")
        for user_id, name, role, own in ((ADMIN, "admin", 479, 0), (BROWSER, "ann", 258 | 512, 1),
                                         (LIMITED, "ben", 258, 1), (PLAIN, "cat", 258, 0)):
            add(con, "user", id=user_id, name=name, email=f"{name}@example.com", role=role, has_own_library=own,
                sidebar_view=1, theme=1)
        add(con, "user", id=9, name="Guest", email="g", role=32, sidebar_view=1, theme=1)
    monkeypatch.setattr(ub, "session", None)
    monkeypatch.setattr(from_nextgen.constants, "CONFIG_DIR", str(tmp_path), raising=False)
    yield path
    if ub.session is not None:
        ub.session.remove()


def start(path):
    if ub.session is not None:
        ub.session.remove()
    ub.init_db(str(path))


def rows(path, sql, *args):
    with closing(sqlite3.connect(path)) as con:
        return con.execute(sql, args).fetchall()


def fill(path, *entries):
    with closing(sqlite3.connect(path)) as con, con:
        return [add(con, table, **values) for table, values in entries]


def highlight(annotation_id, source, **values):
    return "annotation", {"user_id": PLAIN, "book_id": 1, "annotation_id": annotation_id, "source": source,
                          "created_at": AT, "last_synced": AT, "content_revision": 1, "hidden": 0, **values}


def test_the_review_table_name_is_freed_and_reviews_are_kept(nextgen):
    fill(nextgen, ("book_review", dict(user_id=PLAIN, book_id=1, text="Loved it", created_at=AT, updated_at=AT)))
    start(nextgen)
    assert ub.session.query(ub.BookReview).filter(ub.BookReview.held == 1).all() == []
    assert rows(nextgen, "SELECT text FROM nextgen_book_review") == [("Loved it",)]


def test_a_start_that_failed_before_this_fix_is_repaired(nextgen):
    with closing(sqlite3.connect(nextgen)) as con, con:
        con.execute("ALTER TABLE book_review ADD COLUMN held INTEGER DEFAULT 0 NOT NULL")
    start(nextgen)
    assert ub.session.query(ub.BookReview.book_uuid).all() == []


def test_kobo_highlights_keep_the_form_the_kobo_knows(nextgen):
    first, _, _, _ = fill(
        nextgen,
        highlight("kobo-1", "kobo", highlighted_text="down the rabbit hole", highlight_color="#B2E1E8"),
        highlight("kobo-2", "kobo", highlighted_text="late", note_text="so late", content_id="uuid-1!!OEBPS/c1.xhtml",
                  start_container_path="span#a", end_container_path="span#b", start_offset=1, end_offset=4),
        highlight("kobo-3", "kobo", highlighted_text="deleted", hidden=1),
        highlight("kobo-4", "kobo", highlighted_text="no place"))
    fill(nextgen,
         ("kobo_annotation_materialization", dict(
             annotation_id=first, raw_annotation_json=json.dumps(SENT).encode(), materialization_revision=1,
             raw_location_json=json.dumps(SENT["location"]).encode(), raw_client_modified_utc="x", payload_sha256="x",
             provenance="kobo_patch", attachments_state="missing")),
         ("annotation_sync_target", dict(annotation_id=first, target="hardcover", target_record_id="4242",
                                         status="synced", created_at=AT, updated_at=AT)))
    start(nextgen)
    found = rows(nextgen, "SELECT source_id, source, chapter, device_data FROM reader_annotation ORDER BY id")
    assert [r[0] for r in found] == ["kobo-1", "kobo-2", "kobo-4"]
    assert found[0][1:3] == ("kobo", "Chapter I") and json.loads(found[0][3]) == SENT
    rebuilt = json.loads(found[1][3])
    assert (rebuilt["type"], rebuilt["noteText"]) == ("note", "so late")
    assert rebuilt["location"]["span"]["chapterFilename"] == "OEBPS/c1.xhtml"
    assert found[2][3] is None
    # Hardcover has the first one already: it must not be posted again.
    assert rows(nextgen, "SELECT annotation_id, hardcover_journal_id, synced_to_hardcover FROM kobo_annotation_sync") \
        == [("kobo-1", 4242, 1)]


def test_an_edit_made_in_nextgen_wins_over_what_the_kobo_sent(nextgen):
    first, = fill(nextgen, highlight(
        "kobo-1", "kobo", highlighted_text="down the rabbit hole", note_text="new note", content_revision=2,
        content_id="uuid-1!!OEBPS/c1.xhtml", start_container_path="span#a", end_container_path="span#b"))
    fill(nextgen, ("kobo_annotation_materialization", dict(
        annotation_id=first, raw_annotation_json=json.dumps(SENT).encode(), materialization_revision=1,
        raw_location_json=b"{}", raw_client_modified_utc="x", payload_sha256="x", provenance="kobo_patch",
        attachments_state="missing")))
    start(nextgen)
    (data,), = rows(nextgen, "SELECT device_data FROM reader_annotation")
    assert json.loads(data)["noteText"] == "new note"


def test_reader_highlights_and_bookmarks(nextgen):
    cfi = "epubcfi(/6/8!/4/2/2,/1:0,/1:9)"
    fill(nextgen,
         highlight("web-1", "webreader", highlighted_text="curiouser", highlight_color="#C6E09E", cfi_range=cfi),
         highlight("web-2", "webreader", highlighted_text="spans", cfi_range=cfi, start_container_path="span#kobo.1.1"),
         highlight("ko-1", "koreader", highlighted_text="late", start_xpointer="/body/DocFragment[4]/body/p/text().0",
                   end_xpointer="/body/DocFragment[4]/body/p/text().4"),
         ("page_bookmark", dict(user_id=PLAIN, book_id=1, cfi="epubcfi(/6/8!/4)", excerpt="Alice", created_at=AT)))
    start(nextgen)
    found = {r[0]: r[1:] for r in rows(
        nextgen, "SELECT client_id, kind, cfi, color, format, format_cfi, pos0 FROM reader_annotation")}
    assert found["web-1"] == ("highlight", cfi, "green", "", None, None)
    # Its CFI counts the KEPUB's extra spans, so it is no place in the EPUB.
    assert found["web-2"] == ("highlight", "", "", "KEPUB", cfi, None)
    assert found["ko-1"][5].startswith("/body/DocFragment[4]")
    assert found["nextgen-bookmark-1"][:2] == ("bookmark", "epubcfi(/6/8!/4)")


def test_an_app_password_still_signs_in(nextgen):
    from cps.progress_syncing.sync_password import verify_sync_password
    secret = "app-password-from-nextgen"
    digest = hashlib.sha256(hashlib.md5(secret.encode()).hexdigest().encode()).hexdigest()
    fill(nextgen,
         ("user_app_password", dict(user_id=PLAIN, label="Kobo", password_hash="x", kosync_key_digest=digest, revoked=0)),
         ("user_app_password", dict(user_id=PLAIN, label="Lost", password_hash="x", kosync_key_digest="gone", revoked=1)))
    start(nextgen)
    assert verify_sync_password(PLAIN, secret).name == "Kobo"
    assert verify_sync_password(ADMIN, secret) is None
    assert rows(nextgen, "SELECT count(*) FROM kosync_app_password") == [(1,)]


def test_libraries_keep_what_each_account_may_see(nextgen):
    fill(nextgen, *[("user_library_book", dict(user_id=u, book_id=b, added_at=AT))
                    for u, b in ((BROWSER, 1), (LIMITED, 2), (LIMITED, 99))])
    start(nextgen)
    assert dict(rows(nextgen, "SELECT name, is_child FROM user")) == {"admin": 0, "ann": 0, "ben": 1, "cat": 0, "Guest": 0}
    libraries = {r[0]: r[1:] for r in rows(nextgen, "SELECT owner_id, id, starts_until FROM library")}
    assert {owner: starts for owner, (_, starts) in libraries.items()} == {BROWSER: 0, LIMITED: 0, ADMIN: 3, PLAIN: 3}
    assert sorted(rows(nextgen, "SELECT library_id, book_id, book_uuid, state FROM library_book")) == sorted(
        [(libraries[BROWSER][0], 1, "uuid-1", "added"), (libraries[LIMITED][0], 2, "uuid-2", "added")])
    assert rows(nextgen, "SELECT personal FROM library_settings") == [(1,)]


def test_favourites_and_hidden_books(nextgen):
    fill(nextgen,
         ("favorite_book", dict(user_id=PLAIN, book_id=2, favorited_at=AT)),
         ("shelf", dict(name="Favorites", user_id=PLAIN)),
         ("user_hidden_book", dict(user_id=PLAIN, book_id=3)), ("user_hidden_book", dict(user_id=BROWSER, book_id=3)),
         ("remote_auth_token", dict(auth_token="kobo", user_id=BROWSER, token_type=1)))
    start(nextgen)
    assert rows(nextgen, "SELECT s.name, s.is_public, l.book_id FROM shelf s JOIN book_shelf_link l ON l.shelf = s.id") \
        == [("Favorites (NextGen)", 0, 2)]
    # Hiding takes a book off a Kobo in CWA, which it did not in NextGen.
    assert rows(nextgen, "SELECT user_id, book_id, is_archived FROM archived_book") == [(PLAIN, 3, 1)]


def test_magic_shelf_rules_are_translated(nextgen):
    def shelf(name, rule):
        return "magic_shelf", dict(name=name, user_id=PLAIN, kobo_sync=1, is_system=0,
                                   rules=json.dumps({"condition": "AND", "rules": [rule]}))
    fill(nextgen,
         shelf("New", {"id": "timestamp", "field": "timestamp", "type": "datetime", "operator": "in_last_days", "value": "30"}),
         shelf("Column", {"id": "custom_column_5", "field": "custom_column_5", "operator": "equal", "value": "x"}),
         shelf("Unknown", {"id": "no_such_field", "field": "no_such_field", "operator": "equal", "value": 5}))
    start(nextgen)
    found = {name: (json.loads(rules)["rules"][0], kobo) for name, rules, kobo in rows(
        nextgen, "SELECT name, rules, kobo_sync FROM magic_shelf WHERE is_system = 0")}
    assert found["New"][0]["operator"] == "newer_than" and found["New"][1] == 1
    assert found["Column"][0]["id"] == "cc_5" and found["Column"][1] == 1
    # The rule is skipped, so the shelf holds more than before: not onto the Kobo unasked.
    assert found["Unknown"][1] == 0


def test_it_runs_once(nextgen):
    fill(nextgen, highlight("web-1", "webreader", highlighted_text="a", cfi_range="epubcfi(/6/8!/4)"))
    start(nextgen)
    with closing(sqlite3.connect(nextgen)) as con, con:
        con.execute("DELETE FROM reader_annotation")
    start(nextgen)
    assert rows(nextgen, "SELECT count(*) FROM reader_annotation") == [(0,)]
    assert rows(nextgen, "SELECT config_calibre_web_title FROM settings") == [("Calibre-Web Automated",)]


def test_it_waits_for_the_library(nextgen, monkeypatch, tmp_path):
    fill(nextgen, highlight("web-1", "webreader", highlighted_text="a", cfi_range="epubcfi(/6/8!/4)"))
    monkeypatch.setattr(from_nextgen.cwa_paths, "library_dir", lambda: str(tmp_path / "nowhere"))
    metadata = tmp_path / "library" / "metadata.db"
    metadata.rename(tmp_path / "away.db")
    start(nextgen)
    assert rows(nextgen, "SELECT 1 FROM sqlite_master WHERE name = 'nextgen_carried_over'") == []
    (tmp_path / "away.db").rename(metadata)
    start(nextgen)
    assert rows(nextgen, "SELECT count(*) FROM reader_annotation") == [(1,)]


def test_a_failure_leaves_nothing_half_done(nextgen, monkeypatch):
    fill(nextgen, ("favorite_book", dict(user_id=PLAIN, book_id=2, favorited_at=AT)))
    with monkeypatch.context() as broken:
        broken.setattr(from_nextgen, "_libraries", lambda *_: 1 / 0)
        start(nextgen)
    assert rows(nextgen, "SELECT count(*) FROM shelf") == [(0,)]
    start(nextgen)
    assert rows(nextgen, "SELECT count(*) FROM shelf") == [(1,)]


def test_an_ordinary_app_db_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(ub, "session", None)
    path = tmp_path / "app.db"
    start(path)
    start(path)
    assert rows(path, "SELECT name FROM sqlite_master WHERE name LIKE 'nextgen%'") == []
    ub.session.remove()


def test_reviews_stay_private_and_stars_follow_the_household_setting(nextgen):
    with closing(sqlite3.connect(nextgen)) as con, con:
        con.execute("UPDATE user SET view_settings = ? WHERE id = ?",
                    (json.dumps({"preferences": {"share_book_ratings": True}}), PLAIN))
    later = "2026-12-21 10:00:00.000000"
    fill(nextgen,
         ("book_review", dict(user_id=PLAIN, book_id=1, text="Loved it", created_at=AT, updated_at=AT)),
         ("book_review", dict(user_id=PLAIN, book_id=99, text="gone", created_at=AT, updated_at=AT)),
         ("book_rating", dict(user_id=PLAIN, book_id=1, rating=9, updated_at=later)),
         ("book_rating", dict(user_id=PLAIN, book_id=2, rating=6, updated_at=AT)),
         ("book_rating", dict(user_id=PLAIN, book_id=3, rating=0, updated_at=AT)),
         ("book_rating", dict(user_id=BROWSER, book_id=2, rating=4, updated_at=AT)))
    start(nextgen)
    start(nextgen)
    assert rows(nextgen, "SELECT user_id, book_id, book_uuid, rating, text, shared, updated FROM reader_review "
                         "ORDER BY user_id, book_id") == [
        (BROWSER, 2, "uuid-2", 4, "", 0, AT),
        (PLAIN, 1, "uuid-1", 9, "Loved it", 0, later),
        (PLAIN, 2, "uuid-2", 6, "", 1, AT)]


def test_metadata_value_rules_become_the_metadata_managers(nextgen, tmp_path, monkeypatch):
    import sys
    sys.path.insert(1, str(Path(__file__).parents[2] / "scripts"))
    import value_rules
    from cwa_db import CWA_DB
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    CWA_DB().close()
    with closing(value_rules.connect()) as con, con:
        value_rules.set_rules(con, "tags", ["Mine"], ["My way"])
    with closing(sqlite3.connect(nextgen)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS metadata_value_rule (id INTEGER PRIMARY KEY, field VARCHAR(32), incoming VARCHAR,"
                    " incoming_key VARCHAR, targets JSON, updated_by INTEGER, updated_at DATETIME)")
        con.executemany("INSERT INTO metadata_value_rule (field, incoming, incoming_key, targets) VALUES (?, ?, lower(?), ?)", [
            ("tags", "SF", "SF", '["Science Fiction", "Space"]'), ("tags", "Junk", "Junk", "[]"),
            ("tags", "Science Fiction", "science fiction", "[]"), ("tags", "*", "*", "[]"),
            ("tags", "mine", "mine", '["Theirs"]'), ("publishers", "Tor Books", "Tor Books", '["Tor"]')])
    start(nextgen)

    def have():
        return {(r.field, r.source): r.targets for r in value_rules.load().rules}
    assert have() == {("tags", "Mine"): ["My way"], ("tags", "SF"): ["Science Fiction", "Space"], ("tags", "Junk"): [], ("tags", "Science Fiction"): [],
                      ("publishers", "Tor Books"): ["Tor"]}
    with closing(value_rules.connect()) as con, con:
        value_rules.remove_rules(con, "tags", ["sf"])
    start(nextgen)
    assert ("tags", "SF") not in have()       # once: a rule deleted here stays deleted


@pytest.mark.parametrize("mode,option", [("rules", set()), ("known", {"known_only"}), ("off", {"paused"})])
def test_the_switch_for_metadata_rules_comes_along(tmp_path, monkeypatch, mode, option):
    import sys
    sys.path.insert(1, str(Path(__file__).parents[2] / "scripts"))
    import value_rules
    from cwa_db import CWA_DB
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    CWA_DB().close()
    with closing(value_rules.connect()) as con, con:
        con.execute("ALTER TABLE cwa_settings ADD COLUMN value_rules_on_new_values TEXT DEFAULT 'rules' NOT NULL")
        con.execute("UPDATE cwa_settings SET value_rules_on_new_values = ?", (mode,))
    CWA_DB(force_init=True).close()
    assert value_rules.load().options.get("tags", set()) == option
