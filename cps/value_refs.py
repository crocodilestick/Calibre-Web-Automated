# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Where the app itself refers to a tag, series, publisher or language by name.

A magic shelf or shared library says "tag is Sci-Fi" and an account may hide books tagged "Erotica". When the
Metadata manager merges or renames such a value, these follow it: the shelf would be empty
otherwise, and the hidden books would appear.

A content filter only ever gets stricter or stays as it was for what it hides: a hidden tag
that becomes two hides both. A deleted tag stays in the filter, for the next book that has it.
"""

from sqlalchemy.orm.attributes import flag_modified

from . import config, logger, ub
from value_rules import distinct, fold  # scripts/value_rules.py

log = logger.create()

_SHELF_FIELD = {"tags": "tag", "series": "series", "publishers": "publisher", "languages": "language"}
_MODELS = {"shelf": ub.MagicShelf, "library": ub.Library}
_EXACT = ("equal", "not_equal")
_LISTS = ("in", "not_in")


def _shelf_rules(node, field):
    """The rules of a magic shelf that name whole values of ``field``, groups in groups included."""
    for rule in (node or {}).get("rules") or []:
        if not isinstance(rule, dict):
            continue
        if "rules" in rule:
            yield from _shelf_rules(rule, field)
        elif rule.get("field") == field and rule.get("operator") in _EXACT + _LISTS:
            yield rule


def _names(rule):
    value = rule.get("value")
    return [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)]


def _moved(names, moved):
    return distinct(new for name in names for new in moved.get(fold(name), [name]))


def _shelves():
    """(kind, row) of everything with magic shelf rules: the shelves and the shared libraries."""
    for kind, model in _MODELS.items():
        for row in ub.session.query(model).filter(model.rules.isnot(None)):
            yield kind, row


def _split(text):
    return [t.strip() for t in (text or "").split(",") if t.strip()]


def _filters():
    """(owner, attribute) of every tag filter: each account's and the one new accounts get."""
    for user in ub.session.query(ub.User):
        yield user, "denied_tags"
        yield user, "allowed_tags"
    yield config, "config_denied_tags"
    yield config, "config_allowed_tags"


def users_of(field, names):
    """{"shelves", "hidden_from", "limited_to"}: how many magic shelves (and shared
    libraries) look for one of these values, and how many accounts hide books with it or see only books with it."""
    keys = {fold(n) for n in names}
    found = {"shelves": 0, "hidden_from": 0, "limited_to": 0}
    for _kind, shelf in _shelves():
        if any(keys & {fold(n) for n in _names(r)} for r in _shelf_rules(shelf.rules, _SHELF_FIELD[field])):
            found["shelves"] += 1
    if field == "tags":
        for owner, attribute in _filters():
            if owner is not config and keys & {fold(t) for t in _split(getattr(owner, attribute))}:
                found["hidden_from" if attribute == "denied_tags" else "limited_to"] += 1
    return found


def follow(field, moved):
    """Values got new names, {old: [new, ...]}. Returns what changed, for put_back()."""
    moved = {fold(old): list(new) for old, new in moved.items() if new}
    if not moved:
        return []
    changes, shelves = [], False
    for kind, shelf in _shelves():
        rules, touched = _copy(shelf.rules), False
        for rule in _shelf_rules(rules, _SHELF_FIELD[field]):
            names = _names(rule)
            new = _moved(names, moved)
            if new == names or not names:
                continue
            # "is" takes one name; a book that had the old value has all of the new ones.
            rule["value"] = new if rule["operator"] in _LISTS else new[0]
            touched = True
        if touched:
            changes.append({"in": kind, "id": shelf.id, "before": _copy(shelf.rules), "after": _copy(rules)})
            _set_rules(shelf, rules)
            shelves = True
    if field == "tags":
        for owner, attribute in _filters():
            before = getattr(owner, attribute) or ""
            after = ",".join(_moved(_split(before), moved))
            if not before or after == ",".join(_split(before)):
                continue
            changes.append({"filter": attribute, "user": None if owner is config else owner.id,
                            "before": before, "after": after})
            setattr(owner, attribute, after)
    if changes:
        _save(changes, shelves)
    return changes


def put_back(changes):
    """Undo follow(), except where someone changed the shelf or filter again since."""
    done, shelves = [], False
    for change in changes:
        if "in" in change:
            shelf = ub.session.get(_MODELS[change["in"]], change["id"])
            if shelf is not None and shelf.rules == change["after"]:
                _set_rules(shelf, change["before"])
                shelves = True
                done.append(change)
        else:
            owner = config if change["user"] is None else ub.session.get(ub.User, change["user"])
            if owner is not None and (getattr(owner, change["filter"]) or "") == change["after"]:
                setattr(owner, change["filter"], change["before"])
                done.append(change)
    if done:
        _save(done, shelves)


def shelves_changed():
    """Books changed hands between values: magic shelves count again."""
    ub.session.query(ub.MagicShelfCache).delete()
    ub.session_commit()


def _copy(rules):
    if isinstance(rules, dict):
        return {k: _copy(v) for k, v in rules.items()}
    return [_copy(v) for v in rules] if isinstance(rules, list) else rules


def _set_rules(shelf, rules):
    shelf.rules = rules
    flag_modified(shelf, "rules")


def _save(changes, shelves):
    if shelves:
        ub.session.query(ub.MagicShelfCache).delete()
    ub.session.commit()
    if any("filter" in c and c["user"] is None for c in changes):
        config.save()
