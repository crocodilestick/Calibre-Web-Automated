# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Metadata manager's rules for new books, and undo for changes to the whole library.

GET   /metadata-manager/<field>/rules            the rules, the options, what was left out, and
                                                 what in the library the rules would still change
POST  /metadata-manager/<field>/rules            {sources, targets, instead_of, apply}: sources become
                                                 targets from now on (nothing when targets is empty)
POST  /metadata-manager/<field>/rules/preview    the same body: what that would do to the library
POST  /metadata-manager/<field>/rules/delete     {sources}
POST  /metadata-manager/<field>/rules/apply      change the library's own books by the rules
POST  /metadata-manager/<field>/rules/try        {values}: what a new book with these would get
PATCH /metadata-manager/<field>/rules/options    {split, known_only, paused}
POST  /metadata-manager/<field>/rules/left-out   {names}: forget these, or all without names
GET   /metadata-manager/<field>/rules/export     the rules as CSV
POST  /metadata-manager/<field>/rules/import     {text, dry_run}: CSV, or JSON from Calibre-Web NextGen
GET   /metadata-manager/<field>/changes          library-wide changes, newest first
POST  /metadata-manager/<field>/changes/<id>/undo  {dry_run}: take one back

scripts/value_rules.py has the rules themselves; metadata_manager.py the changes to books.
Undo gives a book its old value back when it still has what the change gave it. A book
someone edited since keeps that edit.
"""

import csv
import io
import json
from contextlib import closing

from flask import Response, jsonify, request
from sqlalchemy import text

from . import api_v1, metadata_manager as manager
from .metadata_manager import _Bad, _field, _flag, _guard, _respond, _session
from .. import logger, value_refs
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano
import value_rules  # scripts/value_rules.py
from value_rules import distinct, fold

log = logger.create()

MAX_SOURCES = 1000
MAX_IMPORT = 20000
MAX_IMPORT_BYTES = 4 * 1024 * 1024
OPTIONS = value_rules.OPTIONS


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise _Bad("invalid_request", "Expected a JSON object")
    return data


def _source(field, raw):
    """A name a rule looks for. Languages may be given by name and are kept as their code."""
    if not isinstance(raw, str) or not value_rules.tidy(raw):
        raise _Bad("invalid_sources", "A name cannot be empty")
    if field.key == "languages":
        return manager._clean_name(field, raw)
    name = value_rules.tidy(raw)
    if len(name) > manager.MAX_NAME:
        raise _Bad("invalid_sources", "Names are limited to {} characters".format(manager.MAX_NAME))
    if field.key == "tags" and "," in name:
        raise _Bad("invalid_sources", "Tags may not contain commas")
    if not value_rules.pattern_ok(name):
        raise _Bad("invalid_sources", "Put at least {} letters beside the *".format(value_rules.MIN_PATTERN))
    return name


def _rule_body(field, data):
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources or len(sources) > MAX_SOURCES:
        raise _Bad("invalid_sources", "sources must be a non-empty list of at most {} names".format(MAX_SOURCES))
    sources = distinct(_source(field, raw) for raw in sources)
    if not isinstance(data.get("targets"), list):
        raise _Bad("invalid_targets", "targets must be a list of names, empty to leave the value out")
    targets = manager._targets(field, data) if data["targets"] else []
    if any("*" in t for t in targets) and not any(fold(t) in {fold(s) for s in sources} for t in targets):
        raise _Bad("invalid_targets", "A * only works in the names to look for")
    if len(targets) == 1:
        # What the others become stays as it is anyway: "American" needs no place in the rule for it.
        sources = [s for s in sources if fold(s) != fold(targets[0])] or sources
    return sources, targets


def _names(data, key):
    names = data.get(key)
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise _Bad("invalid_" + key, key + " must be a list of names")
    return names


def _load(con=None):
    return value_rules.load(con, known=_known)


def _known(field, keys):
    """The names among ``keys`` (folded) that a book in this library has."""
    return {fold(v["code" if field == "languages" else "name"])
            for v in manager._rows(manager.FIELDS[field]) if v["count"]} & set(keys)


def _steps(field, rules, values=None):
    """What the rules would change in the library: [([value, ...], [new name, ...], {rule id, ...})],
    one entry for each different outcome."""
    groups = {}
    for value in manager._rows(field) if values is None else values:
        name = value.get("code") or value["name"]
        targets, used = rules.explain(field.key, name)
        targets = distinct(targets)
        if targets == [name]:
            continue
        if len(targets) == 1 and fold(targets[0]) == fold(name) and not used:
            continue     # only spaces or the way accents are written
        group = groups.setdefault(tuple(sorted(fold(t) for t in targets)), ([], targets, set()))
        group[0].append(value)
        group[2].update(used)
    return list(groups.values())


def _touched(field, steps):
    """The books these steps would change."""
    ids = [v["id"] for values, __, __ in steps for v in values if v["count"]]
    return manager._affected_books(field, ids)


def _apply(field, steps, rule_changes=()):
    if not steps:
        return 0, None
    __, books, change = manager.change_values(field, [([v["id"] for v in values], targets) for values, targets, __ in steps],
                                              "rules", rule_changes=rule_changes)
    return books, change


def _shown(field, names):
    """Languages by name; everything else as it is."""
    return [manager._language_name(n) for n in names] if field.key == "languages" else list(names)


def _rules_json(field):
    with closing(value_rules.connect()) as con:
        rules = _load(con)
        # For admins only: a private book, or one waiting for review, may have brought the name.
        left_out = value_rules.left_out(con, field.key) if current_user.role_admin() else []
    waiting = {}
    steps = _steps(field, rules)
    for values, __, used in steps:
        for rule_id in used:
            waiting[rule_id] = waiting.get(rule_id, 0) + sum(v["count"] for v in values)
    # One line for each different outcome, however many names lead to it.
    lines = {}
    for rule in rules.rules:
        if rule.field != field.key:
            continue
        key = tuple(fold(t) for t in rule.targets)
        if len(rule.targets) == 1 and fold(rule.targets[0]) == rule.key:
            key = ("", rule.key)      # kept as it is: a line of its own
        line = lines.setdefault(key, {"targets": _shown(field, rule.targets), "target_names": rule.targets,
                                      "sources": [], "hits": 0, "last_hit": None, "kept": key[:1] == ("",)})
        line["sources"].append({"name": _shown(field, [rule.source])[0], "source": rule.source, "hits": rule.hits,
                                "by": rule.created_by, "at": rule.created_at, "library": waiting.get(rule.id, 0)})
        line["hits"] += rule.hits
        line["last_hit"] = max(filter(None, (line["last_hit"], rule.last_hit)), default=None)
    for line in lines.values():
        line["sources"].sort(key=lambda s: s["name"].casefold())
    ordered = sorted(lines.values(), key=lambda li: (not li["targets"], [t.casefold() for t in li["targets"]]))
    return {
        "field": field.key, "lines": ordered, "total": sum(len(li["sources"]) for li in ordered),
        "options": {name: rules.on(field.key, name) for name in OPTIONS[field.key]},
        "left_out": left_out,
        "library": {"values": sum(len(values) for values, __, __ in steps), "books": len(_touched(field, steps)),
                    "changes": [{"from": [v["name"] for v in values], "to": _shown(field, targets)}
                                for values, targets, __ in steps[:200]]},
    }


@api_v1.route("/metadata-manager/<key>/rules")
@login_required_if_no_ano
def value_rules_list(key):
    def run():
        _guard()
        return jsonify(_rules_json(_field(key)))
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/rules", methods=["POST"])
@login_required_if_no_ano
def value_rules_save(key):
    def run():
        _guard()
        field = _field(key)
        data = _body()
        sources, targets = _rule_body(field, data)
        instead_of = {fold(n) for n in _names(data, "instead_of")} if data.get("instead_of") is not None else set()
        apply = _flag(data, "apply")
        with closing(value_rules.connect()) as con, con:
            changes = value_rules.remove_rules(con, field.key, instead_of - {fold(s) for s in sources})
            changes += value_rules.set_rules(con, field.key, sources, targets, current_user.name)
            value_rules.forget_left_out(con, field.key, sources)
        log.info("Metadata manager: %s set a rule for %s: %s becomes %s", current_user.name, key, sources[:20],
                 targets or "nothing")
        books, change = 0, None
        if apply:
            only = value_rules.Rules([value_rules.Rule(s, targets, field.key) for s in sources])
            books, change = _apply(field, _steps(field, only), changes)
        return jsonify(dict(_rules_json(field), books_changed=books, change=change))
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/rules/preview", methods=["POST"])
@login_required_if_no_ano
def value_rules_preview(key):
    def run():
        _guard()
        field = _field(key)
        data = _body()
        sources, targets = _rule_body(field, data)
        keys = {fold(s) for s in sources}
        editing = {fold(n) for n in _names(data, "instead_of")} if data.get("instead_of") is not None else set()
        only = value_rules.Rules([value_rules.Rule(s, targets, field.key) for s in sources])
        steps = _steps(field, only)
        values = [v for found, __, __ in steps for v in found]
        books = _touched(field, steps)
        mine = [r for r in _load().rules if r.field == field.key and r.key not in editing]
        wanted = {fold(t) for t in targets}
        replaces = [r for r in mine if (r.key in keys and [fold(t) for t in r.targets] != [fold(t) for t in targets])
                    or (r.key in wanted - keys and r.key not in {fold(t) for t in r.targets})
                    # What led to one of these names will lead to what it becomes (follow_names).
                    or (r.key not in keys and {fold(t) for t in r.targets} & (keys - wanted))]
        values.sort(key=lambda v: -v["count"])
        return jsonify({
            "field": key, "sources": _shown(field, sources), "targets": _shown(field, targets),
            "library": [{"name": v["name"], "count": v["count"]} for v in values[:60]], "library_total": len(values),
            "books": len(books), "sample": manager._sample(books),
            "replaces": [{"source": _shown(field, [r.source])[0], "targets": _shown(field, r.targets)} for r in replaces],
            "used_by": value_refs.users_of(key, [v.get("code") or v["name"] for v in values] + sources)})
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/rules/delete", methods=["POST"])
@login_required_if_no_ano
def value_rules_delete(key):
    def run():
        _guard()
        field = _field(key)
        names = _names(_body(), "sources")
        with closing(value_rules.connect()) as con, con:
            removed = value_rules.remove_rules(con, field.key, {fold(n) for n in names})
        log.info("Metadata manager: %s removed %d rules for %s", current_user.name, len(removed), key)
        return jsonify(dict(_rules_json(field), removed=len(removed)))
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/rules/apply", methods=["POST"])
@login_required_if_no_ano
def value_rules_apply(key):
    def run():
        _guard()
        field = _field(key)
        books, change = _apply(field, _steps(field, _load()))
        log.info("Metadata manager: %s applied the %s rules to the library (%d books)", current_user.name, key, books)
        return jsonify(dict(_rules_json(field), books_changed=books, change=change))
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/rules/try", methods=["POST"])
@login_required_if_no_ano
def value_rules_try(key):
    def run():
        _guard()
        field = _field(key)
        values = _names(_body(), "values")[:100]
        rules = _load()
        out = []
        for raw in values:
            name = value_rules.tidy(raw)
            if not name:
                continue
            if field.key == "languages":
                name = manager._clean_name(field, name)
            given, used = rules.explain(field.key, name)
            kept = rules.clean(field.key, [name], count=False)
            by = {r.id: r.source for r in rules.rules}
            out.append({"value": _shown(field, [name])[0], "becomes": _shown(field, kept),
                        "unknown": _shown(field, [g for g in given if fold(g) not in {fold(k) for k in kept}]),
                        "rules": [by[i] for i in dict.fromkeys(used)]})
        return jsonify({"field": key, "results": out,
                        "book": _shown(field, rules.clean(field.key, [v for v in values if value_rules.tidy(v)], count=False))})
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/rules/options", methods=["PATCH"])
@login_required_if_no_ano
def value_rules_options(key):
    def run():
        _guard()
        field = _field(key)
        data = _body()
        if not data or set(data) - set(OPTIONS[field.key]):
            raise _Bad("invalid_request", "Unknown option")
        for name in data:
            _flag(data, name)
        with closing(value_rules.connect()) as con, con:
            for name, on in data.items():
                value_rules.set_option(con, field.key, name, on)
        return jsonify(_rules_json(field))
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/rules/left-out", methods=["POST"])
@login_required_if_no_ano
def value_rules_forget_left_out(key):
    def run():
        _guard()
        if not current_user.role_admin():
            raise _Bad("forbidden", "Only administrators see what was left out", 403)
        field = _field(key)
        data = _body()
        names = _names(data, "names") if data.get("names") is not None else None
        with closing(value_rules.connect()) as con, con:
            value_rules.forget_left_out(con, field.key, names)
        return jsonify(_rules_json(field))
    return _respond(run)


# --- to and from a file --------------------------------------------------------------------

@api_v1.route("/metadata-manager/<key>/rules/export")
@login_required_if_no_ano
def value_rules_export(key):
    def run():
        _guard()
        field = _field(key)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["from", "to"])
        for rule in sorted((r for r in _load().rules if r.field == field.key), key=lambda r: r.key):
            writer.writerow([rule.source, *rule.targets])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": 'attachment; filename="cwa-{}-rules.csv"'.format(field.key)})
    return _respond(run)


def _pairs(content):
    """[(line, source, [target, ...])] of a file: our own CSV, any CSV or TSV with the old name
    first, or the JSON Calibre-Web NextGen exports."""
    content = content.lstrip("\ufeff").strip()
    if content[:1] in ("{", "["):
        try:
            data = json.loads(content)
        except ValueError:
            raise _Bad("invalid_file", "This file is not valid JSON")
        if isinstance(data, dict) and isinstance(data.get("map"), dict):
            data = [{"incoming": k, "targets": v} for k, v in data["map"].items()]
        elif isinstance(data, dict):
            data = data.get("rules", [])
        rows = []
        for number, row in enumerate(data if isinstance(data, list) else [], 1):
            if isinstance(row, dict):
                targets = row.get("targets", [])
                rows.append((number, row.get("incoming") or row.get("source"),
                             [targets] if isinstance(targets, str) else targets))
        return rows
    first = content.split("\n", 1)[0]
    delimiter = max((",", "\t", ";"), key=first.count)
    rows = [(n, row[0], [c for c in row[1:] if c.strip()])
            for n, row in enumerate(csv.reader(io.StringIO(content), delimiter=delimiter), 1) if row and any(row)]
    if rows and [c.strip().lower() for c in [rows[0][1]] + rows[0][2]][:2] == ["from", "to"]:
        rows = rows[1:]
    return rows


@api_v1.route("/metadata-manager/<key>/rules/import", methods=["POST"])
@login_required_if_no_ano
def value_rules_import(key):
    def run():
        _guard()
        field = _field(key)
        data = _body()
        content = data.get("text")
        if not isinstance(content, str) or not content.strip():
            raise _Bad("invalid_file", "The file is empty")
        if len(content) > MAX_IMPORT_BYTES:
            raise _Bad("invalid_file", "The file is too big")
        dry_run = _flag(data, "dry_run")
        rows = _pairs(content)
        if not rows:
            raise _Bad("invalid_file", "No rules found in this file")
        if len(rows) > MAX_IMPORT:
            raise _Bad("invalid_file", "A file may hold {} rules at most".format(MAX_IMPORT))
        have = {r.key: [fold(t) for t in r.targets] for r in _load().rules if r.field == field.key}
        new, skipped, replaced, same = {}, [], 0, 0
        for number, source, targets in rows:
            try:
                sources, targets = _rule_body(field, {"sources": [source], "targets": targets})
            except _Bad as e:
                skipped.append({"line": number, "name": str(source or "")[:80], "why": e.message})
                continue
            name = sources[0]
            if have.get(fold(name)) == [fold(t) for t in targets]:
                same += 1
                continue
            replaced += fold(name) in have
            new[fold(name)] = (name, targets)
        if new and not dry_run:
            with closing(value_rules.connect()) as con, con:
                value_rules.add_rules(con, field.key, new.values(), current_user.name)
            log.info("Metadata manager: %s imported %d rules for %s", current_user.name, len(new), key)
        result = {"added": len(new) - replaced, "replaced": replaced, "same": same, "skipped": skipped[:50],
                  "skipped_total": len(skipped)}
        return jsonify(result if dry_run else dict(_rules_json(field), imported=result))
    return _respond(run)


# --- undo -------------------------------------------------------------------------------------

def _undo_plan(field, data):
    """(respelled, put on, taken off, books, skipped): what undoing would do now. put on and taken
    off are {name: {book, ...}}, respelled [(value id, old spelling)]."""
    s = _session()
    removed = {n: set(b) for n, b in data["removed"].items()}
    added = {n: set(b) for n, b in data["added"].items()}
    respelled, books = [], set()
    for new in list(added):
        old = next((n for n in removed if fold(n) == fold(new)), None)
        if old is None:
            continue
        # The value kept its place and only changed its spelling.
        value_id, current = manager._find_value(field, new)
        books_old, books_new = removed.pop(old), added.pop(new)
        if value_id is None or current != new:
            continue
        respelled.append((value_id, old))
        books |= books_old
        if books_new - books_old:
            added[old] = books_new - books_old
    wanted = set().union(*removed.values(), *added.values())
    now = {}
    for name in added:
        value_id, __ = manager._find_value(field, name)
        if value_id is None and respelled:
            value_id = next((i for i, old in respelled if old == name), None)
        now[name] = set().union(*manager._holders(field, [value_id]).values()) if value_id else set()
    there = {r[0] for r in s.execute(text("SELECT id FROM books"))}
    ok = wanted & there
    for name, had in added.items():
        ok -= had - now[name]
    if field.key in ("series", "publishers"):
        # One per book: a book that got none must still have none.
        filled = {r[0] for r in s.execute(text("SELECT book FROM {}".format(field.link)))}
        ok -= filled - set().union(*added.values())
    return (respelled, {n: b & ok for n, b in removed.items() if b & ok or not b},
            {n: b & ok for n, b in added.items()}, sorted(ok | (books - wanted) & there), len((wanted & there) - ok))


def _undo(field, plan):
    respelled, put_on, taken_off, __, __ = plan
    s = _session()
    for value_id, old in respelled:
        manager._rename_value(field, value_id, old)
    for name, books in taken_off.items():
        value_id, __ = manager._find_value(field, name)
        if value_id is None:
            continue
        if books:
            s.execute(text("DELETE FROM {} WHERE book = :b AND {} = :v".format(field.link, field.column)),
                      [{"b": b, "v": value_id} for b in books])
        if not any(old == name for __, old in respelled):
            manager._drop_values(field, [value_id])
    for name, books in put_on.items():
        value_id, __ = manager._find_value(field, name)
        if value_id is None:
            value_id = manager._insert_value(field, name)
        if books:
            s.execute(text("INSERT OR IGNORE INTO {} (book, {}) VALUES (:b, :v)".format(field.link, field.column)),
                      [{"b": b, "v": value_id} for b in books])


@api_v1.route("/metadata-manager/<key>/changes")
@login_required_if_no_ano
def value_changes_list(key):
    def run():
        _guard()
        field = _field(key)
        library = manager._library_uuid()
        with closing(value_rules.connect()) as con:
            changes = value_rules.changes(con, field.key, library)
        # Editors see their own: another one's could name tags that only private books have.
        changes = [c for c in changes if current_user.role_admin() or c["made_by"] == current_user.name]
        for change in changes:
            for side in ("from", "to"):
                change["summary"][side] = _shown(field, change["summary"].get(side, []))
        return jsonify({"field": key, "changes": changes})
    return _respond(run)


@api_v1.route("/metadata-manager/<key>/changes/<int:change_id>/undo", methods=["POST"])
@login_required_if_no_ano
def value_changes_undo(key, change_id):
    def run():
        _guard()
        field = _field(key)
        dry_run = _flag(request.get_json(silent=True) or {}, "dry_run")
        with closing(value_rules.connect()) as con:
            found = value_rules.change_data(con, change_id, field.key, manager._library_uuid())
        if found is None or not (current_user.role_admin() or found[0]["made_by"] == current_user.name):
            raise _Bad("not_found", "This change is no longer kept", 404)
        change, data = found
        if change["undone_at"]:
            raise _Bad("already_undone", "This change was undone already", 409)
        plan = _undo_plan(field, data)
        books, skipped = plan[3], plan[4]
        if dry_run:
            return jsonify({"books": len(books), "skipped": skipped, "rules": len(data["rules"])})
        manager.library_change(field, books, lambda: _undo(field, plan))
        value_refs.put_back(data["refs"])
        with closing(value_rules.connect()) as con, con:
            rules = value_rules.restore_rules(con, data["rules"])
            value_rules.mark_undone(con, change_id, len(books))
        log.info("Metadata manager: %s undid change %d to %s (%d books, %d left alone)", current_user.name, change_id,
                 key, len(books), skipped)
        return jsonify({"books_changed": len(books), "skipped": skipped, "rules": rules})
    return _respond(run)
