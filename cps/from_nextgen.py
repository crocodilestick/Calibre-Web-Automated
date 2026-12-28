# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Take over an app.db that Calibre-Web NextGen (CWNG) has used.

CWNG is a fork of CWA 4.0 and keeps its data in the same files, so people switch by changing
the image. Accounts, shelves, reading state and settings are the same tables in both. This
module does the rest, on the first start of CWA on such a file:

* ``free_table_names()``: CWNG has a table ``book_review`` (what a reader thought of a book)
  and CWA one of the same name for its Review page. CWNG's is renamed to
  ``nextgen_book_review``. Runs before ub creates its tables.
* ``carry_over()``: copies what CWNG keeps in tables of its own to where CWA has it:
  highlights, web reader bookmarks, KOReader app passwords, favourites, hidden books, ratings
  and reviews, what each account may see, and the rules of magic shelves that CWA names differently. Runs once,
  after ub's own migrations.
* ``carry_over_value_rules()``: its tag rules become the Metadata manager's.
  Runs once too, on its own mark: it came a release later than the rest.

CWNG's own tables are only read, never changed or dropped. Every step looks at which tables and
columns there are, as CWNG's older releases lack some.
"""

import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone

from . import constants, logger, paths as cwa_paths

log = logger.create()

DONE = "nextgen_carried_over"
RULES_DONE = "nextgen_value_rules_carried_over"
REVIEWS = "nextgen_book_review"
ROLE_BROWSE_ALL = 1 << 9  # CWNG's ROLE_BROWSE_GLOBAL: may leave their own library
NEXTGEN_TITLE = "Calibre-Web NextGen"

# CWNG stores highlight colours as a Kobo sends them. The names are the web reader's.
_COLORS = {"#f6f3b3": "yellow", "#e8afcf": "red", "#b2e1e8": "blue", "#c6e09e": "green", "#d9534f": "red",
           "#a0a0a0": "gray"}
_OPERATORS = {"in_last_days": "newer_than", "not_in_last_days": "older_than"}


def _columns(con, table):
    return {row[1] for row in con.execute(f'PRAGMA table_info("{table}")')}


def _open(app_db):
    con = sqlite3.connect(f"file:{app_db}?mode=rw", uri=True, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    return con


def _is_nextgen(con):
    """An app.db CWNG has started on: these columns are its own."""
    return "has_own_library" in _columns(con, "user") or "content_id" in _columns(con, "annotation")


def free_table_names(app_db):
    """Move CWNG's book_review out of the way. Raises sqlite3.Error: CWA can't list books
    while the table is there."""
    with closing(_open(app_db)) as con:
        def taken():
            have = _columns(con, "book_review")
            return "book_uuid" not in have and {"user_id", "text"} <= have
        if not taken():
            return
        con.execute("BEGIN IMMEDIATE")
        if taken():  # another web worker may have been first
            if _columns(con, REVIEWS):  # CWA, then CWNG again, then CWA: both sets are kept
                old = REVIEWS + datetime.now(timezone.utc).strftime("_%Y%m%d%H%M%S")
                con.execute(f'ALTER TABLE {REVIEWS} RENAME TO "{old}"')
            con.execute(f"ALTER TABLE book_review RENAME TO {REVIEWS}")
            log.info("Renamed NextGen's book_review table to %s", REVIEWS)
        con.execute("COMMIT")


def carry_over(app_db):
    """Copy CWNG's data to CWA's tables, once. Never raises: without it CWA still starts."""
    try:
        with closing(_open(app_db)) as con:
            if not _is_nextgen(con) or _columns(con, DONE):
                return
            books = _books(con)
            if books is None:
                log.warning("This app.db comes from Calibre-Web NextGen. Its highlights, passwords and "
                            "libraries are carried over once CWA finds the Calibre library.")
                return
            log.info("This app.db comes from Calibre-Web NextGen: carrying over what it keeps elsewhere")
            con.execute("BEGIN IMMEDIATE")
            try:
                if not _columns(con, DONE):
                    _copy(con, books)
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
    except Exception as ex:
        log.error("Could not carry over the data of Calibre-Web NextGen, trying again at the next start: %s", ex,
                  exc_info=True)


def carry_over_value_rules(app_db):
    """Copy CWNG's metadata value rules to the Metadata manager's (cwa.db), once. A rule that is
    there already stays as it is. Never raises."""
    try:
        with closing(_open(app_db)) as con:
            if not _columns(con, "metadata_value_rule") or _columns(con, RULES_DONE):
                return
            con.execute("BEGIN IMMEDIATE")   # other web workers wait here, then find the mark
            if _columns(con, RULES_DONE):
                con.execute("COMMIT")
                return
            copied = _value_rules(con)
            con.execute(f"CREATE TABLE {RULES_DONE} (at TEXT NOT NULL)")
            con.execute(f"INSERT INTO {RULES_DONE} VALUES (?)", (_now(),))
            con.execute("COMMIT")
            if copied:
                log.info("From NextGen: %s metadata value rules, now under Metadata manager > Rules", copied)
    except Exception as ex:
        log.error("Could not carry over the metadata rules of Calibre-Web NextGen, trying again at the next start: %s",
                  ex, exc_info=True)


def _value_rules(con):
    sys.path.insert(1, cwa_paths.scripts_dir())
    import value_rules
    from cwa_db import CWA_DB
    rows = con.execute("SELECT r.field, r.incoming, r.targets, u.name FROM metadata_value_rule r "
                       "LEFT JOIN user u ON u.id = r.updated_by ORDER BY r.id").fetchall()
    if not rows:
        return 0
    CWA_DB().close()     # makes the tables on a cwa.db from before
    copied = 0
    with closing(value_rules.connect()) as cwa, cwa:
        have = {(r.field, r.key) for r in value_rules.load(cwa).rules}
        for field, incoming, targets, by in rows:
            targets = json.loads(targets) if targets else []
            if field not in (value_rules.TAGS, value_rules.PUBLISHERS) or not isinstance(targets, list) \
                    or (field, value_rules.fold(incoming)) in have:
                continue
            if not value_rules.pattern_ok(incoming):     # "*" is a letter there and any text here
                log.warning("From NextGen: the rule for %r can't be a rule here", incoming)
                continue
            copied += value_rules.add_rules(
                cwa, field, [(incoming, [t for t in targets if isinstance(t, str) and t.strip()])], by or "")
    return copied


def _copy(con, books):
    con.execute(f"CREATE TABLE {DONE} (at TEXT NOT NULL)")
    con.execute(f"INSERT INTO {DONE} VALUES (?)", (_now(),))
    for what, step in (("highlights and bookmarks", _highlights), ("KOReader app passwords", _app_passwords),
                       ("favourites", _favourites), ("hidden books", _hidden), ("libraries", _libraries), ("ratings and reviews", _reviews),
                       ("magic shelves", _magic_shelves), ("reading places", _reading_places)):
        log.info("From NextGen: %s %s", step(con, books), what)
    con.execute("UPDATE settings SET config_calibre_web_title = 'Calibre-Web Automated' "
                "WHERE config_calibre_web_title = ?", (NEXTGEN_TITLE,))
    if "oauth_require_group" in _columns(con, "oauthProvider") and con.execute(
            "SELECT 1 FROM oauthProvider WHERE oauth_require_group = 1 AND active = 1").fetchone():
        log.warning("NextGen let only members of certain groups sign in with OAuth. CWA has no such setting: "
                    "limit who may use the application at your identity provider.")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _library_dir(con):
    row = con.execute("SELECT config_calibre_dir FROM settings").fetchone()
    for folder in (row and row[0], cwa_paths.library_dir()):
        if folder and os.path.isfile(os.path.join(folder, "metadata.db")):
            return folder
    return None


def _books(con):
    """{book id: (uuid, path of its EPUB or None, its formats)}, or None without a library."""
    folder = _library_dir(con)
    if folder is None:
        return None
    with closing(sqlite3.connect(f"file:{os.path.join(folder, 'metadata.db')}?mode=ro", uri=True, timeout=30)) as lib:
        files = {}
        for book, fmt, name in lib.execute("SELECT book, format, name FROM data"):
            files.setdefault(book, {})[fmt.upper()] = name
        books = {}
        for book_id, uuid, path in lib.execute("SELECT id, uuid, path FROM books"):
            have = files.get(book_id, {})
            epub = os.path.join(folder, path, have["EPUB"] + ".epub") if "EPUB" in have else None
            books[book_id] = (uuid, epub, frozenset(have))
        return books


def _insert(con, table, **values):
    con.execute(f'INSERT INTO "{table}" ({", ".join(values)}) VALUES ({", ".join("?" * len(values))})',
                list(values.values()))


# --- highlights ------------------------------------------------------------------------

def _highlights(con, books):
    if "content_id" not in _columns(con, "annotation"):
        return 0
    from .progress_syncing.models import ReaderAnnotation
    from sqlalchemy.schema import CreateIndex, CreateTable
    from sqlalchemy.dialects import sqlite
    if not _columns(con, "reader_annotation"):  # CWA makes it when it first needs it
        con.execute(str(CreateTable(ReaderAnnotation.__table__).compile(dialect=sqlite.dialect())))
        for index in ReaderAnnotation.__table__.indexes:
            con.execute(str(CreateIndex(index).compile(dialect=sqlite.dialect())))
    raw = _raw_kobo(con)
    count = 0
    for row in con.execute("SELECT * FROM annotation ORDER BY id").fetchall():
        a = dict(row)
        if a.get("hidden") or a["book_id"] not in books:
            continue
        kobo = a.get("source") in (None, "", "kobo")
        values = _kobo_highlight(a, raw.get(a["id"])) if kobo else _highlight(a, *books[a["book_id"]][1:])
        if con.execute("SELECT 1 FROM reader_annotation WHERE user_id = ? AND book_id = ? AND "
                       + ("source_id = ?" if kobo else "client_id = ?"),
                       (a["user_id"], a["book_id"], a["annotation_id"])).fetchone():
            continue
        created = a.get("created_at") or _now()
        _insert(con, "reader_annotation", user_id=a["user_id"], book_id=a["book_id"],
                **{"cfi": "", "style": "", "chapter": "", "source": "", "format": "", **values},
                text=a.get("highlighted_text") or "", note=a.get("note_text") or "",
                created=created, updated=a.get("server_modified_at") or a.get("last_synced") or created)
        count += 1
    if "target_record_id" in _columns(con, "annotation_sync_target"):
        # What is on Hardcover already, or it would be posted there a second time.
        con.execute(
            "INSERT INTO kobo_annotation_sync (user_id, annotation_id, book_id, synced_to_hardcover, "
            "hardcover_journal_id, created_at, last_synced, highlighted_text, highlight_color, note_text) "
            "SELECT a.user_id, a.annotation_id, a.book_id, 1, CAST(t.target_record_id AS INTEGER), a.created_at, "
            "t.last_synced, a.highlighted_text, a.highlight_color, a.note_text "
            "FROM annotation a JOIN annotation_sync_target t ON t.annotation_id = a.id "
            "WHERE t.target = 'hardcover' AND t.status = 'synced' AND t.target_record_id IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM kobo_annotation_sync k WHERE k.user_id = a.user_id "
            "AND k.annotation_id = a.annotation_id)")
    return count + _page_bookmarks(con, books)


def _raw_kobo(con):
    """{annotation row id: (JSON object, its location, revision)} as the Kobo sent them."""
    if "raw_annotation_json" not in _columns(con, "kobo_annotation_materialization"):
        return {}
    out = {}
    for row in con.execute("SELECT annotation_id, raw_annotation_json, raw_location_json, materialization_revision "
                           "FROM kobo_annotation_materialization"):
        try:
            sent = json.loads(bytes(row[1]).decode("utf-8") if not isinstance(row[1], str) else row[1])
            place = json.loads(bytes(row[2]).decode("utf-8") if not isinstance(row[2], str) else row[2])
        except (TypeError, ValueError):
            continue
        if isinstance(sent, dict) and isinstance(place, dict):
            out[row[0]] = (sent, place, row[3])
    return out


def _kobo_highlight(a, raw):
    """A Kobo deletes the highlights that CWA's answer leaves out (see kobo_highlights), so each
    one keeps the form the Kobo knows: as it was sent, or put together from CWNG's columns."""
    from .progress_syncing.models import KOBO_SOURCE
    data = None
    if raw and raw[2] == a.get("content_revision", raw[2]) and raw[0].get("id") == a["annotation_id"]:
        data = dict(raw[0])
        data.setdefault("location", raw[1])
    if data is None:
        data = _kobo_json(a)
    span = ((data or {}).get("location") or {}).get("span") or {}
    title = span.get("chapterTitle") if isinstance(span, dict) else None
    return {"kind": "highlight" if a.get("highlighted_text") or a.get("note_text") else "bookmark",
            "color": a.get("highlight_color") or "", "chapter": title if isinstance(title, str) else "",
            "device": "Kobo", "source": KOBO_SOURCE, "source_id": a["annotation_id"],
            "device_data": json.dumps(data, ensure_ascii=False, separators=(",", ":")) if data else None}


def _kobo_json(a):
    chapter = (a.get("content_id") or "").partition("!!")[2]
    start, end = a.get("start_container_path"), a.get("end_container_path")
    if not chapter or not start or not end:
        return None  # no place in the book: a Kobo can't use it
    when = (a.get("client_modified_at") or a.get("server_modified_at") or a.get("created_at") or _now())
    text, note, color = a.get("highlighted_text") or "", a.get("note_text") or "", a.get("highlight_color")
    kind = "dogear" if a.get("annotation_type") == "dogear" else "note" if note else "highlight"
    data = {"id": a["annotation_id"], "type": kind, "highlightedText": text,
            "clientLastModifiedUtc": when[:19].replace(" ", "T") + "Z", "context": a.get("context_string") or "",
            "location": {"span": {"chapterFilename": chapter, "chapterProgress": a.get("chapter_progress") or 0,
                                  "chapterTitle": "", "startPath": start, "startChar": a.get("start_offset") or 0,
                                  "endPath": end, "endChar": a.get("end_offset") or 0}}}
    if kind != "dogear":
        data["attachments"] = {}
    if note:
        data["noteText"] = note
    if color:
        data["highlightColor"] = color
    return data


def _highlight(a, epub, formats):
    """One made in CWNG's web reader or KOReader."""
    color = (a.get("highlight_color") or "").lower()
    values = {"kind": "highlight", "color": _COLORS.get(color, color), "client_id": a["annotation_id"],
              "device": "KOReader" if a["source"] == "koreader" else "Web reader" if a["source"] == "webreader" else ""}
    cfi = a.get("cfi_range") or ""
    start, end = a.get("start_xpointer"), a.get("end_xpointer")
    if start and start.startswith("/body/"):
        values["pos0"], values["pos1"] = start, end or start
        if epub and os.path.isfile(epub):
            from .progress_syncing.positions import xpointers_to_cfi_range
            # KOReader sends the same highlight again: CWA knows it by this CFI.
            cfi = xpointers_to_cfi_range(epub, start, end or start) or cfi
    in_kepub = (a.get("start_container_path") or "").startswith("span#")  # its CFI counts the KEPUB's spans
    if cfi.startswith("epubcfi("):
        if in_kepub and "EPUB" in formats:
            values["format"], values["format_cfi"] = "KEPUB", cfi
        else:
            values["cfi"] = cfi
    return values


def _page_bookmarks(con, books):
    if not {"cfi", "excerpt"} <= _columns(con, "page_bookmark"):
        return 0
    count = 0
    for row in con.execute("SELECT * FROM page_bookmark ORDER BY id").fetchall():
        client_id = f"nextgen-bookmark-{row['id']}"
        if row["book_id"] not in books or not (row["cfi"] or "").startswith("epubcfi(") or con.execute(
                "SELECT 1 FROM reader_annotation WHERE user_id = ? AND client_id = ?",
                (row["user_id"], client_id)).fetchone():
            continue
        created = row["created_at"] or _now()
        _insert(con, "reader_annotation", user_id=row["user_id"], book_id=row["book_id"], kind="bookmark",
                cfi=row["cfi"], text=row["excerpt"] or "", note="", color="", style="", chapter=row["chapter"] or "",
                device="Web reader", source="", format="", client_id=client_id, created=created, updated=created)
        count += 1
    return count


# --- accounts --------------------------------------------------------------------------

def _app_passwords(con, _books_):
    """CWNG and CWA keep the same thing of a KOReader password: SHA-256 of its MD5. Only those
    made or used since CWNG kept it can be taken over. They work for KOReader and OPDS."""
    if "kosync_key_digest" not in _columns(con, "user_app_password"):
        return 0
    from .progress_syncing.models import KOSyncAppPassword
    from sqlalchemy.schema import CreateIndex, CreateTable
    from sqlalchemy.dialects import sqlite
    if not _columns(con, "kosync_app_password"):
        con.execute(str(CreateTable(KOSyncAppPassword.__table__).compile(dialect=sqlite.dialect())))
        for index in KOSyncAppPassword.__table__.indexes:
            con.execute(str(CreateIndex(index).compile(dialect=sqlite.dialect())))
    return con.execute(
        "INSERT OR IGNORE INTO kosync_app_password (user_id, name, key_hash, created, last_used) "
        "SELECT user_id, substr(label, 1, 60), kosync_key_digest, created_at, last_used_at FROM user_app_password "
        "WHERE coalesce(revoked, 0) = 0 AND kosync_key_digest IS NOT NULL").rowcount


def _favourites(con, books):
    """Each person's starred books become a private shelf."""
    if not _columns(con, "favorite_book"):
        return 0
    starred = {}
    for user_id, book_id in con.execute("SELECT f.user_id, f.book_id FROM favorite_book f JOIN user u ON "
                                        "u.id = f.user_id ORDER BY f.favorited_at, f.id"):
        if book_id in books:
            starred.setdefault(user_id, []).append(book_id)
    for user_id, ids in starred.items():
        names = {row[0] for row in con.execute("SELECT name FROM shelf WHERE user_id = ?", (user_id,))}
        name = next(n for n in ("Favorites", "Favorites (NextGen)", f"Favorites {_now()[:19]}") if n not in names)
        now = _now()
        shelf = con.execute("INSERT INTO shelf (uuid, name, is_public, user_id, kobo_sync, created, last_modified) "
                            "VALUES (lower(hex(randomblob(16))), ?, 0, ?, 0, ?, ?)", (name, user_id, now, now)).lastrowid
        con.executemany('INSERT INTO book_shelf_link (book_id, "order", shelf, date_added) VALUES (?, ?, ?, ?)',
                        [(book_id, at, shelf, now) for at, book_id in enumerate(ids, 1)])
    return sum(len(ids) for ids in starred.values())


def _hidden(con, _books_):
    """CWA's Hidden list is the old archive, which also takes a book off a Kobo. So it is only
    for people without one."""
    if not _columns(con, "user_hidden_book"):
        return 0
    return con.execute(
        "INSERT INTO archived_book (user_id, book_id, is_archived, last_modified) "
        "SELECT h.user_id, h.book_id, 1, ? FROM user_hidden_book h WHERE NOT EXISTS (SELECT 1 FROM archived_book a "
        "WHERE a.user_id = h.user_id AND a.book_id = h.book_id) AND NOT EXISTS (SELECT 1 FROM remote_auth_token t "
        "WHERE t.user_id = h.user_id AND t.token_type = 1)", (_now(),)).rowcount


def _libraries(con, books):
    """Who had a library of their own gets one with the same books.

    An account that may not leave it (CWNG: no "browse the whole library") becomes a limited one,
    which in CWA is a child's account: as an adult's it would now see every book. Administrators
    see everything in both."""
    if not {"has_own_library", "is_child"} <= _columns(con, "user") or not _columns(con, "user_library_book"):
        return 0
    people = con.execute("SELECT id, name, role, has_own_library FROM user WHERE coalesce(is_child, 0) = 0").fetchall()
    own = [u for u in people if u["has_own_library"] and not (u["role"] or 0) & constants.ROLE_ANONYMOUS]
    if not own or con.execute("SELECT 1 FROM library").fetchone():
        return 0
    limited = {u["id"] for u in own if not (u["role"] or 0) & (constants.ROLE_ADMIN | ROLE_BROWSE_ALL)}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def give(user_id, starts_until):
        return con.execute("INSERT INTO library (name, icon, owner_id, is_private, starts_until) VALUES ('', '', ?, 0, ?)",
                           (user_id, starts_until)).lastrowid

    for user in own:
        library = give(user["id"], 0)
        con.executemany(
            "INSERT INTO library_book (library_id, book_id, book_uuid, state, by_user_id, via, at) "
            "VALUES (?, ?, ?, 'added', ?, 'web', ?)",
            [(library, book_id, books[book_id][0], user["id"], now) for (book_id,) in con.execute(
                "SELECT DISTINCT book_id FROM user_library_book WHERE user_id = ?", (user["id"],)) if book_id in books])
        if user["id"] in limited:
            con.execute("UPDATE user SET is_child = 1, check_uploads = 0 WHERE id = ?", (user["id"],))
            log.warning("%s could only see their own library in NextGen, so the account is now a child's account "
                        "in CWA. Set it to Adult in Settings > Libraries if they may see every book.", user["name"])
    if len(limited) < len(own):  # libraries are for every adult or for none
        for user in people:
            if not user["has_own_library"] and not (user["role"] or 0) & constants.ROLE_ANONYMOUS:
                give(user["id"], max(books, default=0))
        con.execute("INSERT OR IGNORE INTO library_settings (id, loose_to_all) VALUES (1, 1)")
        con.execute("UPDATE library_settings SET personal = 1")
    return len(own)


def _reviews(con, books):
    """Reviews were private in CWNG and stay so until their writer shares them. Stars alone are
    shared if they counted for CWNG's household average."""
    found = {}
    if "rating" in _columns(con, "book_rating"):
        for user_id, book_id, rating, at in con.execute("SELECT user_id, book_id, rating, updated_at FROM book_rating "
                                                        "WHERE rating > 0"):
            found[user_id, book_id] = [rating, "", at]
    if "text" in _columns(con, REVIEWS):
        for user_id, book_id, text, at in con.execute(f"SELECT user_id, book_id, text, updated_at FROM {REVIEWS}"):
            rating, _text, rated = found.get((user_id, book_id), (None, "", ""))
            found[user_id, book_id] = [rating, text, max(at or "", rated or "")]
    sharing = {}
    for user_id, settings in con.execute("SELECT id, view_settings FROM user"):
        try:
            sharing[user_id] = json.loads(settings or "{}")["preferences"]["share_book_ratings"] is True
        except (KeyError, TypeError, ValueError):
            sharing[user_id] = False
    count = 0
    for (user_id, book_id), (rating, text, at) in found.items():
        if book_id in books and user_id in sharing:
            count += con.execute(
                "INSERT OR IGNORE INTO reader_review (user_id, book_id, book_uuid, rating, text, shared, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", (user_id, book_id, books[book_id][0], rating, text,
                                                 int(sharing[user_id] and not text.strip()), at or _now())).rowcount
    return count


# --- shelves and places ----------------------------------------------------------------

def _translated(rules):
    """CWNG's rules in CWA's words."""
    if not isinstance(rules, dict):
        return rules
    out = dict(rules)
    if isinstance(rules.get("rules"), list):
        out["rules"] = [_translated(rule) for rule in rules["rules"]]
        return out
    if rules.get("operator") in _OPERATORS:
        out["operator"], out["type"] = _OPERATORS[rules["operator"]], "date"
    for key in ("id", "field"):
        if isinstance(rules.get(key), str):
            out[key] = re.sub(r"^custom_column_(\d+)$", r"cc_\1", rules[key])
    return out


def _magic_shelves(con, _books_):
    from .magic_shelf import well_formed
    count = 0
    for shelf_id, name, stored, kobo in con.execute("SELECT id, name, rules, kobo_sync FROM magic_shelf").fetchall():
        try:
            rules = json.loads(stored) if stored else None
        except ValueError:
            continue
        if not isinstance(rules, dict) or not rules.get("rules"):
            continue
        new = _translated(rules)
        if new != rules:
            con.execute("UPDATE magic_shelf SET rules = ? WHERE id = ?", (json.dumps(new), shelf_id))
            con.execute("DELETE FROM magic_shelf_cache WHERE shelf_id = ?", (shelf_id,))
            count += 1
        if not well_formed(new):
            # A rule CWA doesn't know is skipped, and the shelf then holds more books than it did.
            log.warning("The magic shelf “%s” has a rule that CWA doesn't have. Edit the shelf to check it.%s", name,
                        " It no longer syncs to Kobo until you turn that on again." if kobo else "")
            con.execute("UPDATE magic_shelf SET kobo_sync = 0 WHERE id = ?", (shelf_id,))
    return count


def _reading_places(con, _books_):
    """When the web reader's place was saved, which decides between it and a device's."""
    if "updated_at" not in _columns(con, "bookmark"):
        return 0
    return con.execute("UPDATE bookmark SET last_modified = updated_at "
                       "WHERE last_modified IS NULL AND updated_at IS NOT NULL").rowcount
