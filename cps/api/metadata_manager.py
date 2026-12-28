# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Metadata manager: rename, merge and delete tags, series, publishers and languages
across the whole library (issue #1022).

GET  /metadata-manager/<field>            every value with its book count, unused ones too
GET  /metadata-manager/<field>/similar    groups of values that differ only in case, spacing,
                                          punctuation, word order or a plural "s"
POST /metadata-manager/<field>/preview    how many books a merge or delete would change
POST /metadata-manager/<field>/merge      {source_ids, targets}: relink every book holding a
                                          source value to the target value(s), then drop the
                                          sources. A rename is a merge of one value into a new
                                          name. Tags may map to several targets; series,
                                          publishers and languages take exactly one.
POST /metadata-manager/<field>/delete     {ids}: take the values off every book and drop them

A merge or delete can also become a rule for new books ("for_new_books"), and every change can
be undone: see metadata_rules.py, which also has the rules' own routes.

Changes are made in the link tables in one transaction, so a merge of a tag on 5,000 books
costs a few statements, not 5,000 book saves. Each changed book then gets what a normal edit
gives it: a new last_modified, a Kobo resync, a metadata_dirtied row and a CWA metadata
change log (which writes the new metadata into the book files when that is switched on).

These views act on every book, hidden ones included, so they need the edit role and a user
whose library view is not restricted by tags, custom column values or language.
"""

import json
import os
import re
from contextlib import closing
from datetime import datetime, timezone

from flask import jsonify, request
from flask_babel import get_locale
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from . import api_v1, api_error
from .. import calibre_db, config, db, editbooks, isoLanguages, kobo_sync_status, logger, paths, value_refs
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano
import value_rules  # scripts/value_rules.py

log = logger.create()

MAX_IDS = 50000  # "Delete all unused" sends every one of them
MAX_NAME = 255


class _Field:
    def __init__(self, key, table, link, column, name_column, multi, log_key):
        self.key = key
        self.table = table            # value table: tags, series, publishers, languages
        self.link = link              # link table
        self.column = column          # link table column holding the value id
        self.name_column = name_column
        self.multi = multi            # several values per book
        self.log_key = log_key        # key in the CWA metadata change log


FIELDS = {
    "tags": _Field("tags", "tags", "books_tags_link", "tag", "name", True, "tags"),
    "series": _Field("series", "series", "books_series_link", "series", "name", False, "series"),
    "publishers": _Field("publishers", "publishers", "books_publishers_link", "publisher", "name", False,
                         "publisher"),
    "languages": _Field("languages", "languages", "books_languages_link", "lang_code", "lang_code", False,
                        "languages"),
}


class _Bad(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _restricted(user):
    return bool((user.denied_tags or "").strip() or (user.allowed_tags or "").strip()
                or (user.denied_column_value or "").strip() or (user.allowed_column_value or "").strip()
                or user.filter_language() != "all" or user.limited())


def _guard():
    if not (current_user.is_authenticated and not current_user.is_anonymous):
        raise _Bad("unauthorized", "Authentication required", 401)
    if not (current_user.role_edit() or current_user.role_admin()):
        raise _Bad("forbidden", "You are missing permissions to edit books", 403)
    if not current_user.role_admin() and _restricted(current_user):
        raise _Bad("forbidden", "The metadata manager changes every book, so it is not available to "
                                "users whose library view is restricted", 403)


def _field(key):
    field = FIELDS.get(key)
    if field is None:
        raise _Bad("not_found", "Unknown field", 404)
    return field


def _respond(fn):
    try:
        return fn()
    except _Bad as e:
        return api_error(e.code, e.message, e.status)


def _session():
    calibre_db.ensure_session()
    return calibre_db.session


def _language_name(code):
    names = isoLanguages.get_language_names(get_locale()) or {}
    return names.get(code) or code


def _only_on_hidden_books(field):
    """Ids of values that only books in private libraries or waiting for review have: their
    names would tell an editor what is there. Admins see them all."""
    if current_user.role_admin():
        return set()
    link = getattr(db, field.link)
    column = link.c[field.column]
    used = {i for (i,) in _session().query(column).distinct()}
    seen = {i for (i,) in _session().query(column).join(db.Books, db.Books.id == link.c.book)
            .filter(calibre_db.common_filters(allow_show_archived=True)).distinct()}
    return used - seen


def _rows(field):
    sql = ("SELECT v.id, v.{name}, COUNT(l.book) FROM {table} v LEFT JOIN {link} l ON l.{col} = v.id "
           "GROUP BY v.id").format(name=field.name_column, table=field.table, link=field.link, col=field.column)
    hidden = _only_on_hidden_books(field)
    out = []
    for value_id, name, count in _session().execute(text(sql)):
        if value_id in hidden:
            continue
        entry = {"id": value_id, "name": name, "count": count}
        if field.key == "languages":
            entry = {"id": value_id, "code": name, "name": _language_name(name), "count": count}
        out.append(entry)
    out.sort(key=lambda e: (e["name"] or "").lower())
    return out


@api_v1.route("/metadata-manager/<key>")
@login_required_if_no_ano
def metadata_manager_list(key):
    def run():
        _guard()
        field = _field(key)
        values = _rows(field)
        q = (request.args.get("q") or "").strip().lower()
        if q:
            values = [v for v in values if q in v["name"].lower() or q in v.get("code", "").lower()]
        with closing(value_rules.connect()) as con:
            rules = value_rules.count(con, key)
        return jsonify({"field": key, "multi_target": field.multi and key == "tags", "values": values, "rules": rules,
                        "total": len(values), "unused": sum(1 for v in values if not v["count"])})
    return _respond(run)


# --- similar values ---------------------------------------------------------------------

_PUNCT = re.compile(r"[^\w\s]+", re.UNICODE)


def _key(name):
    """Fold case, punctuation, "&"/"and", word order and a trailing plural s."""
    s = name.lower().replace("&", " and ")
    s = _PUNCT.sub(" ", s)
    words = []
    for w in s.split():
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        words.append(w)
    words = [w for w in words if w != "and"] or words
    return " ".join(sorted(words))


def _squash(name):
    return re.sub(r"[\W_]+", "", name.lower(), flags=re.UNICODE)


def similar_groups(values):
    """Groups (lists of value dicts, largest count first) whose names fold to the same key, with
    "sci-fi" and "scifi" joined too. Single values are left out."""
    parent = {v["id"]: v["id"] for v in values}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for keyfn in (_key, _squash):
        seen = {}
        for v in values:
            k = keyfn(v["name"])
            if not k:
                continue
            if k in seen:
                parent[find(v["id"])] = find(seen[k])
            else:
                seen[k] = v["id"]
    groups = {}
    for v in values:
        groups.setdefault(find(v["id"]), []).append(v)
    out = [sorted(g, key=lambda v: (-v["count"], v["name"].lower())) for g in groups.values() if len(g) > 1]
    out.sort(key=lambda g: (-sum(v["count"] for v in g), g[0]["name"].lower()))
    return out


@api_v1.route("/metadata-manager/<key>/similar")
@login_required_if_no_ano
def metadata_manager_similar(key):
    def run():
        _guard()
        field = _field(key)
        if field.key == "languages":
            return jsonify({"field": key, "groups": []})
        return jsonify({"field": key, "groups": similar_groups(_rows(field))})
    return _respond(run)


# --- request parsing --------------------------------------------------------------------

def _ids(value, name):
    if not isinstance(value, list) or not value or len(value) > MAX_IDS:
        raise _Bad("invalid_" + name, "{} must be a non-empty list of at most {} ids".format(name, MAX_IDS))
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in value):
        raise _Bad("invalid_" + name, "{} must hold ids".format(name))
    return list(dict.fromkeys(value))


def _chosen(field, value, name):
    """The ids somebody picked from the list. One the list leaves out is not found."""
    ids = _ids(value, name)
    hidden = _only_on_hidden_books(field).intersection(ids)
    if hidden:
        raise _Bad("not_found", "Value {} not found".format(min(hidden)), 404)
    return ids


def _existing(field, ids):
    """{id: name} for ids, all of which must exist."""
    rows = dict(_session().execute(
        text("SELECT id, {} FROM {} WHERE id IN ({})".format(field.name_column, field.table,
                                                             ",".join(str(int(i)) for i in ids)))).all())
    missing = [i for i in ids if i not in rows]
    if missing:
        raise _Bad("not_found", "Value {} not found".format(missing[0]), 404)
    return rows


def _clean_name(field, raw):
    if not isinstance(raw, str):
        raise _Bad("invalid_targets", "targets must be names")
    name = " ".join(raw.split())
    if not name:
        raise _Bad("invalid_targets", "A name cannot be empty")
    if len(name) > MAX_NAME:
        raise _Bad("invalid_targets", "Names are limited to {} characters".format(MAX_NAME))
    if field.key == "tags" and "," in name:
        raise _Bad("invalid_targets", "Tags may not contain commas")
    if field.key == "languages":
        code = name.lower()
        if len(code) == 2:
            code = isoLanguages.get_lang3(code)
        names = isoLanguages.get_language_names(get_locale()) or {}
        if code not in names:
            by_name = isoLanguages.get_language_code_from_name(get_locale(), [name])
            if not by_name:
                raise _Bad("invalid_targets", "Unknown language: {}".format(name))
            code = by_name[0]
        return code
    if field.key == "tags":
        name = name.replace("|", "")
    return name


def _targets(field, data):
    raw = data.get("targets")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raise _Bad("invalid_targets", "targets must be a non-empty list of names")
    out = []
    for r in raw:
        name = _clean_name(field, r)
        if name.lower() not in {o.lower() for o in out}:
            out.append(name)
    if len(out) > 1 and field.key != "tags":
        raise _Bad("invalid_targets", "A book holds one {}, so merge into one value".format(
            {"series": "series", "publishers": "publisher", "languages": "language"}[field.key]))
    if len(out) > 20:
        raise _Bad("invalid_targets", "At most 20 targets")
    return out


def _affected_books(field, ids):
    if not ids:
        return []
    return [r[0] for r in _session().execute(text(
        "SELECT DISTINCT book FROM {} WHERE {} IN ({}) ORDER BY book".format(
            field.link, field.column, ",".join(str(int(i)) for i in ids))))]


def _find_value(field, name):
    row = _session().execute(text("SELECT id, {0} FROM {1} WHERE {0} = :n COLLATE NOCASE".format(
        field.name_column, field.table)), {"n": name}).first()
    return (row[0], row[1]) if row else (None, None)


def _sample(books):
    """A few of the books, with titles, to show what a change is about."""
    if not books:
        return []
    rows = (_session().query(db.Books.id, db.Books.title).filter(db.Books.id.in_(books[:5]))
            .filter(calibre_db.not_held()).order_by(db.Books.id).all())
    return [{"id": b, "title": title or ""} for b, title in rows]


def _changed_books(book_ids):
    """Put the changed books in a temporary table: a merge can touch more books than SQLite
    takes in one list."""
    s = _session()
    s.execute(text("CREATE TEMP TABLE IF NOT EXISTS cwa_changed (book INTEGER PRIMARY KEY)"))
    s.execute(text("DELETE FROM cwa_changed"))
    if book_ids:
        s.execute(text("INSERT INTO cwa_changed (book) VALUES (:b)"), [{"b": b} for b in book_ids])


# --- preview ------------------------------------------------------------------------------

def _plan(field, source_ids, targets):
    """[(name, existing id or None)] for each target, and the source ids that get dropped."""
    plan = []
    for name in targets:
        value_id, __ = _find_value(field, name)
        plan.append((name, value_id))
    target_ids = {vid for __, vid in plan if vid}
    dropped = [i for i in source_ids if i not in target_ids]
    return plan, dropped


@api_v1.route("/metadata-manager/<key>/preview", methods=["POST"])
@login_required_if_no_ano
def metadata_manager_preview(key):
    def run():
        _guard()
        field = _field(key)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise _Bad("invalid_request", "Expected a JSON object")
        source_ids = _chosen(field, data.get("source_ids"), "source_ids")
        names = _existing(field, source_ids)
        books = _affected_books(field, source_ids)
        body = {"field": key, "sources": [{"id": i, "name": names[i]} for i in source_ids]}
        if data.get("targets") is not None:
            plan, dropped = _plan(field, source_ids, _targets(field, data))
            body["targets"] = [{"name": n, "id": vid, "new": vid is None} for n, vid in plan]
            body["removed"] = len(dropped)
            if any(vid is None for __, vid in plan):
                touched = source_ids  # a new name: every source's books get it
            else:
                respelled = [vid for n, vid in plan if vid in names and names[vid] != n]
                touched = dropped + respelled
            books = _affected_books(field, touched)
        body["books"] = len(books)
        body["sample"] = _sample(books)
        targets = {value_rules.fold(t["name"]) for t in body.get("targets", ())}
        body["used_by"] = value_refs.users_of(key, [n for n in names.values() if value_rules.fold(n) not in targets])
        return jsonify(body)
    return _respond(run)


# --- changes ------------------------------------------------------------------------------

def _insert_value(field, name):
    s = _session()
    if field.key == "tags":
        s.execute(text("INSERT INTO tags (name) VALUES (:n)"), {"n": name})
    elif field.key == "languages":
        s.execute(text("INSERT INTO languages (lang_code) VALUES (:n)"), {"n": name})
    else:
        # series sort is set by calibre's series_insert_trg; publishers keep sort = name.
        s.execute(text("INSERT INTO {} (name, sort) VALUES (:n, :n)".format(field.table)), {"n": name})
    return _find_value(field, name)[0]


def _rename_value(field, value_id, name):
    _session().execute(text("UPDATE {} SET {} = :n WHERE id = :i".format(field.table, field.name_column)),
                       {"n": name, "i": value_id})
    if field.key == "publishers":
        _session().execute(text("UPDATE publishers SET sort = :n WHERE id = :i"), {"n": name, "i": value_id})


def _relink(field, source_ids, target_ids):
    s = _session()
    sources = ",".join(str(int(i)) for i in source_ids)
    if not field.multi:
        # Point every source link at the target. A book may have several languages and hold the
        # target already: that link stays (UNIQUE(book, lang_code)) and the source's goes.
        s.execute(text("UPDATE OR IGNORE {} SET {} = :t WHERE {} IN ({})".format(
            field.link, field.column, field.column, sources)), {"t": target_ids[0]})
        s.execute(text("DELETE FROM {link} WHERE {col} IN ({src}) AND {col} != :t".format(
            link=field.link, col=field.column, src=sources)), {"t": target_ids[0]})
        return
    for target in target_ids:
        s.execute(text("INSERT OR IGNORE INTO {link} (book, {col}) SELECT DISTINCT book, :t FROM {link} "
                       "WHERE {col} IN ({src})".format(link=field.link, col=field.column, src=sources)),
                  {"t": target})
    kept = [i for i in source_ids if i not in target_ids]
    if kept:
        s.execute(text("DELETE FROM {} WHERE {} IN ({})".format(field.link, field.column,
                                                                ",".join(str(int(i)) for i in kept))))


def _drop_values(field, ids):
    if ids:
        _session().execute(text("DELETE FROM {} WHERE id IN ({}) AND id NOT IN (SELECT {} FROM {})".format(
            field.table, ",".join(str(int(i)) for i in ids), field.column, field.link)))


def _write_change_logs(field, book_ids):
    """One CWA metadata change log per book, as commit_book_edit writes after an edit."""
    if not book_ids or config.config_use_google_drive:  # no files here for the worker to rewrite
        return
    folder = paths.metadata_change_logs_dir()
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as e:
        log.warning("Metadata manager: cannot create %s: %s", folder, e)
        return
    s = _session()
    _changed_books(book_ids)
    # Plain rows, not Books objects: those bring every author, tag and format along, which
    # takes a minute for a big merge.
    values, authors = {}, {}
    order = "l.item_order, l.id" if field.key == "languages" else "l.id"
    for book, name in s.execute(text(
            "SELECT l.book, v.{} FROM {} l JOIN cwa_changed c ON c.book = l.book JOIN {} v ON v.id = l.{} ORDER BY l.book, {}"
            .format(field.name_column, field.link, field.table, field.column, order))):
        values.setdefault(book, []).append(name)
    for book, name in s.execute(text("SELECT l.book, a.name FROM books_authors_link l JOIN cwa_changed c ON c.book = l.book"
                                     " JOIN authors a ON a.id = l.author ORDER BY l.book, l.id")):
        authors.setdefault(book, []).append(name)
    titles = s.execute(text("SELECT b.id, b.title FROM books b JOIN cwa_changed c ON c.book = b.id")).all()
    s.rollback()    # only read
    now = datetime.now()
    for book_id, title in titles:
        value = ", ".join(values.get(book_id, []))
        payload = {
            field.log_key: value,
            "title": title,
            "authors": " & ".join(authors.get(book_id, [])),
            "_cwa_meta": {"modify_date": True, "change_count": 1, "has_content": bool(value),
                          "source": "metadata_manager", "timestamp": now.isoformat()},
        }
        try:
            with open(os.path.join(folder, "{}-{}.json".format(now.strftime("%Y%m%d%H%M%S"), book_id)), "w",
                      encoding="utf-8") as f:
                json.dump(payload, f, indent=4, ensure_ascii=False)
        except OSError as e:
            log.error("Metadata manager: failed to write change log for book %s: %s", book_id, e)


def _mark_changed(book_ids):
    """What commit_book_edit does for an edited book, for every changed book at once."""
    if not book_ids:
        return
    s = _session()
    _changed_books(book_ids)
    s.query(db.Books).filter(db.Books.id.in_(text("SELECT book FROM cwa_changed"))).update(
        {db.Books.last_modified: datetime.now(timezone.utc)}, synchronize_session=False)
    s.execute(text("INSERT INTO metadata_dirtied (book) SELECT book FROM cwa_changed"
                   " WHERE book NOT IN (SELECT book FROM metadata_dirtied)"))


def _after_commit(field, book_ids):
    if not book_ids:
        return
    try:
        kobo_sync_status.resend_books(book_ids)
        value_refs.shelves_changed()
    except Exception as e:  # a failed resync flag must not undo the change
        log.error("Metadata manager: Kobo resync flag failed: %s", e)
    _write_change_logs(field, book_ids)
    if config.config_use_google_drive:
        from .. import gdriveutils
        gdriveutils.updateGdriveCalibreFromLocal()
    editbooks._queue_duplicate_scan_after_change(book_ids)


def library_change(field, book_ids, change):
    """Run ``change()``, SQL on the link tables that changes ``book_ids``, and save it with all that
    goes with it. Returns what it returned."""
    s = _session()
    calibre_db.create_functions(config)  # series_update_trg calls title_sort()
    try:
        result = change()
        _mark_changed(book_ids)
        s.commit()
    except (OperationalError, IntegrityError) as e:
        s.rollback()
        log.error_or_exception("Metadata manager: database error: {}".format(e))
        raise _Bad("database_error", "Database error while saving the change", 500)
    except Exception:
        s.rollback()
        raise
    # Drop cached ORM objects that still hold the old links.
    s.expire_all()
    _after_commit(field, book_ids)
    return result


# --- undo ---------------------------------------------------------------------------------

def _library_uuid():
    return _session().execute(text("SELECT uuid FROM library_id LIMIT 1")).scalar() or ""


def _holders(field, value_ids):
    """{name: {book, ...}} for these values, ones no book has included."""
    if not value_ids:
        return {}
    out = {}
    for name, book in _session().execute(text(
            "SELECT v.{}, l.book FROM {} v LEFT JOIN {} l ON l.{} = v.id WHERE v.id IN ({})".format(
                field.name_column, field.table, field.link, field.column, ",".join(str(int(i)) for i in value_ids)))):
        out.setdefault(name, set())
        if book is not None:
            out[name].add(book)
    return out


def _difference(before, after):
    """What a change did: the books each name was taken off and put on."""
    return {"removed": {n: sorted(books - after.get(n, set())) for n, books in before.items()
                        if n not in after or books - after[n]},
            "added": {n: sorted(books - before.get(n, set())) for n, books in after.items()
                      if n not in before or books - before[n]}}


def remember(field, kind, summary, books, difference, moved, sources=(), targets=(), for_new_books=False, refs=(),
             rule_changes=()):
    """After a change is saved: keep what undo needs, and keep the rules in step with it. Returns
    the change's id, or None when it couldn't be kept; the change itself stands either way."""
    try:
        with closing(value_rules.connect()) as con, con:
            rules = list(rule_changes)
            rules += value_rules.follow_names(con, field.key, {o: n for o, n in moved.items() if n})
            if for_new_books:
                same = {value_rules.fold(targets[0])} if len(targets) == 1 else set()
                rules += value_rules.set_rules(con, field.key, [n for n in sources if value_rules.fold(n) not in same],
                                               targets, current_user.name)
            return value_rules.add_change(con, field.key, kind, dict(summary, rules=len(rules)),
                                          dict(difference, rules=rules, refs=list(refs)), books, _library_uuid(),
                                          current_user.name)
    except Exception as e:
        log.error_or_exception("Metadata manager: change saved, but not its undo or rules: {}".format(e))
        return None


# --- merge and delete -----------------------------------------------------------------------

def _merge(field, source_ids, targets):
    """Relink books from source values to target names, unsaved. Returns the response body
    without the books."""
    names = _existing(field, source_ids)
    target_ids, created, renamed = [], [], None
    for name in targets:
        value_id, current = _find_value(field, name)
        if value_id is None and renamed is None and len(targets) == 1:
            # A new name for one target: rename the busiest source in place (keeps its id),
            # then merge the others into it.
            counts = {i: 0 for i in source_ids}
            for row in _session().execute(text("SELECT {0}, COUNT(*) FROM {1} WHERE {0} IN ({2}) GROUP BY {0}".format(
                    field.column, field.link, ",".join(str(int(i)) for i in source_ids)))):
                counts[row[0]] = row[1]
            value_id = max(source_ids, key=lambda i: (counts[i], -source_ids.index(i)))
            _rename_value(field, value_id, name)
            renamed = {"id": value_id, "from": names[value_id], "to": name}
        elif value_id is None:
            value_id = _insert_value(field, name)
            created.append({"id": value_id, "name": name})
        elif current != name and value_id in source_ids and len(targets) == 1:
            # Same value, new spelling ("scifi" -> "SciFi").
            _rename_value(field, value_id, name)
            renamed = {"id": value_id, "from": current, "to": name}
        target_ids.append(value_id)
    dropped = [i for i in source_ids if i not in target_ids]
    _relink(field, source_ids, target_ids)
    _drop_values(field, dropped)
    return {"field": field.key, "removed": [{"id": i, "name": names[i]} for i in dropped],
            "targets": [{"id": i, "name": n} for i, n in zip(target_ids, targets)],
            "renamed": renamed, "created": created}


def _delete(field, ids):
    names = _existing(field, ids)
    _session().execute(text("DELETE FROM {} WHERE {} IN ({})".format(
        field.link, field.column, ",".join(str(int(i)) for i in ids))))
    _drop_values(field, ids)
    return {"field": field.key, "removed": [{"id": i, "name": names[i]} for i in ids]}


def change_values(field, steps, kind, for_new_books=False, rule_changes=()):
    """Merge and delete: ``steps`` is [(source ids, target names)], no targets to delete.
    ``rule_changes``: rules saved for this change, which its undo takes back too.
    Returns ([what each step did], how many books changed, the id to undo it with)."""
    names, moved, before_ids, touched = {}, {}, set(), set()
    for source_ids, targets in steps:
        step = _existing(field, source_ids)
        names.update(step)
        moved.update({name: list(targets) for name in step.values()})
        before_ids.update(source_ids)
        plan, dropped = _plan(field, source_ids, targets)
        # Books that only hold a kept, unrenamed target do not change.
        renamed = [vid for n, vid in plan if vid in step and step[vid] != n and len(targets) == 1]
        touched.update(source_ids if targets and any(vid is None for __, vid in plan) else dropped + renamed)
        before_ids.update(vid for __, vid in plan if vid)
    books = _affected_books(field, touched)
    before = _holders(field, before_ids)
    refs = value_refs.follow(field.key, moved)   # first: if this fails, nothing has changed yet
    done = []

    def change():
        done.extend(_merge(field, ids, targets) if targets else _delete(field, ids) for ids, targets in steps)
        after = _holders(field, before_ids | {t["id"] for step in done for t in step.get("targets", ())})
        return _difference(before, after)
    try:
        difference = library_change(field, books, change)
    except Exception:
        value_refs.put_back(refs)
        raise
    # The names that went, and what they became, for the list of changes.
    gone = [r["name"] for step in done for r in step["removed"]] + [
        step["renamed"]["from"] for step in done if step.get("renamed")]
    summary = {"from": gone[:12], "from_count": len(gone),
               "to": list(dict.fromkeys(t for __, targets in steps for t in targets))[:12],
               "for_new_books": bool(for_new_books)}
    if not gone and not books and not for_new_books:      # that is the name already
        return done, 0, None
    sources = [names[i] for ids, __ in steps for i in ids]
    change_id = remember(field, kind, summary, len(books), difference, moved, sources,
                         steps[0][1] if for_new_books else (), for_new_books, refs, rule_changes)
    return done, len(books), change_id


def merge_values(field, source_ids, targets, for_new_books=False):
    """Relink books from source values to target names. Returns the response body."""
    [body], books, change_id = change_values(field, [(source_ids, targets)], "merge", for_new_books)
    return dict(body, books_changed=books, change=change_id)


def _flag(data, name):
    if not isinstance(data.get(name, False), bool):
        raise _Bad("invalid_" + name, name + " must be true or false")
    return data.get(name, False)


@api_v1.route("/metadata-manager/<key>/merge", methods=["POST"])
@login_required_if_no_ano
def metadata_manager_merge(key):
    def run():
        _guard()
        field = _field(key)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise _Bad("invalid_request", "Expected a JSON object")
        source_ids = _chosen(field, data.get("source_ids"), "source_ids")
        targets = _targets(field, data)
        body = merge_values(field, source_ids, targets, _flag(data, "for_new_books"))
        log.info("Metadata manager: %s merged %s into %s (%d books)", current_user.name,
                 [r["name"] for r in body["removed"]] or source_ids, targets, body["books_changed"])
        return jsonify(body)
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/delete", methods=["POST"])
@login_required_if_no_ano
def metadata_manager_delete(key):
    def run():
        _guard()
        field = _field(key)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise _Bad("invalid_request", "Expected a JSON object")
        ids = _chosen(field, data.get("ids"), "ids")
        [body], books, change_id = change_values(field, [(ids, [])], "delete", _flag(data, "for_new_books"))
        log.info("Metadata manager: %s deleted %s %s (%d books)", current_user.name, key,
                 [r["name"] for r in body["removed"]][:50], books)
        return jsonify(dict(body, books_changed=books, change=change_id))
    return _respond(run)
