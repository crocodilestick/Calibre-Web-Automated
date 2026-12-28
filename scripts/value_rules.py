# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Rules that tidy tags, series, publishers and languages before a book is saved.

A rule says what an incoming value becomes: "Sci-Fi" becomes "Science Fiction", "Romantasy"
becomes "Romance" and "Fantasy", "Accessible book" becomes nothing. The Metadata manager writes
the rules (cps/api/value_rules.py). Imports (cwa_ingest_batch.py, ingest_processor.py) and
metadata lookups (cps/metadata_helper.py, cps/api/metadata.py) ask them. What a person types on
a book is never touched.

    rules = load()
    rules.clean("tags", ["SF", "Dragons"])   # ["Science Fiction", "Dragons"]

How a value is looked up:

1. The rule with exactly this name, upper and lower case and spaces aside; else the one that
   differs by accents only ("Francais" for "Français").
2. Else the most specific rule with a * in its name ("nyt:*"), the one with most letters. It
   leaves alone what another rule gives: "*fiction*" doesn't take the "Science Fiction" of "SF".
3. Else, with "split shop categories" on, a tag like "Fiction / Fantasy / Epic" is taken apart
   and each part starts at 1.

A value no rule has is spelled as the rules spell it: "science fiction" becomes "Science
Fiction" once a rule gives that. What a rule gives is final. Loading 1,000 rules takes a few milliseconds and a lookup some microseconds, so
the rules are read fresh for each batch and there is nothing to keep in step between processes.

The tables are in cwa.db (cwa_schema.sql). Standard library only: the job worker loads this
without the web app.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import unicodedata
import zlib
from collections import Counter
from contextlib import closing
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from cwa_paths import paths

TAGS, SERIES, PUBLISHERS, LANGUAGES = "tags", "series", "publishers", "languages"
FIELDS = (TAGS, SERIES, PUBLISHERS, LANGUAGES)

SPLIT, KNOWN_ONLY = "split", "known_only"
PAUSED = "paused"       # the rules are kept, but new books and fetched metadata stay as they are
OPTIONS = {TAGS: (SPLIT, KNOWN_ONLY, PAUSED), PUBLISHERS: (PAUSED,), SERIES: (PAUSED,), LANGUAGES: (PAUSED,)}

MAX_TARGETS = 20
KEEP_CHANGES = 100      # library-wide changes that can be undone
KEEP_LEFT_OUT = 500     # names remembered as left out
MIN_PATTERN = 2         # letters a name with a * must have besides it

# The categories shops and libraries use: "Fiction / Fantasy / Epic", "Dragons -- Fiction",
# "Books > Travel". A slash without spaces is part of the name (AC/DC, 24/7).
_CATEGORY = re.compile(r"\s+[/>|]\s+|\s*--+\s*")
_FILLER = {"general"}   # "Fiction / General" says no more than "Fiction"

# metadata.db: value table, link table, link column, name column
TABLES = {
    TAGS: ("tags", "books_tags_link", "tag", "name"),
    SERIES: ("series", "books_series_link", "series", "name"),
    PUBLISHERS: ("publishers", "books_publishers_link", "publisher", "name"),
    LANGUAGES: ("languages", "books_languages_link", "lang_code", "lang_code"),
}


def tidy(name) -> str:
    """A name as it is stored: one space between words, one way of writing accents."""
    return " ".join(unicodedata.normalize("NFC", str(name or "")).split())


def fold(name) -> str:
    """What two spellings of one name have in common. Accents count: "Pokemon" is not "Pokémon"."""
    return unicodedata.normalize("NFC", tidy(name).casefold())


def loose(name) -> str:
    """fold() without accents: "Pokemon" for both. Rules match by it when no rule has the exact name."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", fold(name)) if not unicodedata.combining(ch))


def distinct(names: Iterable[str]) -> List[str]:
    """Each name once, as it was first spelled."""
    out: Dict[str, str] = {}
    for name in names:
        out.setdefault(fold(name), name)
    return list(out.values())


def is_pattern(name) -> bool:
    return "*" in (name or "")


def pattern_ok(name) -> bool:
    """Whether a name with a * says enough to be a rule. A lone * would take every value."""
    return not is_pattern(name) or sum(ch.isalnum() for ch in name) >= MIN_PATTERN


class _Pattern:
    """A folded name with *, matched without a regular expression: many stars stay quick."""

    def __init__(self, key: str):
        first, *middle, last = re.sub(r"\*+", "*", key).split("*")
        self.first, self.middle, self.last = first, [m for m in middle if m], last
        self.weight = len(first) + len(last) + sum(map(len, self.middle))

    def matches(self, key: str) -> bool:
        if len(key) < self.weight or not key.startswith(self.first) or not key.endswith(self.last):
            return False
        at, end = len(self.first), len(key) - len(self.last)
        for part in self.middle:
            at = key.find(part, at, end)
            if at < 0:
                return False
            at += len(part)
        return True


class Rule:
    __slots__ = ("id", "field", "source", "key", "targets", "hits", "last_hit", "created_at", "created_by", "pattern")

    def __init__(self, source, targets, field=TAGS, id=None, hits=0, last_hit=None, created_at=None, created_by=""):
        self.id, self.field, self.source, self.key = id, field, source, fold(source)
        self.targets = list(targets)
        self.hits, self.last_hit, self.created_at, self.created_by = hits, last_hit, created_at, created_by
        self.pattern = _Pattern(self.key) if is_pattern(self.key) else None


class Rules:
    """Every rule and option, ready to use. ``known(field, names)`` gives the ones of ``names``
    (folded) that a book has already; only "leave out tags I don't use" asks it."""

    def __init__(self, rules: Iterable[Rule] = (), options: Optional[Dict[str, Set[str]]] = None,
                 known: Optional[Callable[[str, Sequence[str]], Set[str]]] = None):
        """known: see known_in()."""
        self.rules = list(rules)
        self.options = options or {}
        self.known = known or known_in()
        self.hits: Counter = Counter()       # rule id -> values changed since the last save_use()
        self.left_out: Counter = Counter()   # (field, name) -> times left out as unknown
        self._exact: Dict[Tuple[str, str], Rule] = {}
        self._patterns: Dict[str, List[Rule]] = {}
        self._loose: Dict[Tuple[str, str], Rule] = {}
        self._given = {(rule.field, fold(target)) for rule in self.rules for target in rule.targets}
        self._spelled: Dict[Tuple[str, str], str] = {}   # how the rules spell what they give
        for rule in self.rules:
            for target in rule.targets:
                self._spelled.setdefault((rule.field, fold(target)), target)
        for (field, _key), target in list(self._spelled.items()):
            self._spelled.setdefault((field, loose(target)), target)
        for rule in self.rules:
            if rule.pattern:
                self._patterns.setdefault(rule.field, []).append(rule)
            else:
                self._exact[(rule.field, rule.key)] = rule
                self._loose.setdefault((rule.field, loose(rule.key)), rule)
        self._active = {rule.field for rule in self.rules} | {f for f, on in self.options.items() if on}
        for found in self._patterns.values():
            found.sort(key=lambda r: (-r.pattern.weight, r.key))

    def on(self, field: str, option: str) -> bool:
        return option in self.options.get(field, ())

    def active(self, field: Optional[str] = None) -> bool:
        """Whether there is anything to do for new books, for this field or for any."""
        if field is None:
            return any(self.active(f) for f in FIELDS)
        return field in self._active and not self.on(field, PAUSED)

    def match(self, field: str, name: str) -> Optional[Rule]:
        key = fold(name)
        rule = self._exact.get((field, key))
        if rule is None and (field, key) not in self._given:   # "Café" stays when a rule gives it
            rule = self._loose.get((field, loose(key)))
        if rule is None:
            if (field, key) in self._given:
                return None
            rule = next((r for r in self._patterns.get(field, ()) if r.pattern.matches(key)), None)
        return rule

    def _look_up(self, field, name, used) -> List[str]:
        rule = self.match(field, name)
        if rule is None:
            return [self._spelled.get((field, fold(name))) or self._spelled.get((field, loose(name)), name)]
        if rule.id is not None and rule.targets != [name]:
            used.append(rule.id)
        return rule.targets

    def explain(self, field: str, name: str) -> Tuple[List[str], List[int]]:
        """(what this value becomes, the rules used)."""
        name, used = tidy(name), []
        if not name:
            return [], used
        if self.match(field, name) is None and self.on(field, SPLIT):
            parts = [p for p in map(str.strip, _CATEGORY.split(name)) if p]
            if len(parts) > 1:
                parts = [p for p in parts if fold(p) not in _FILLER] or parts[:1]
                return [v for p in parts for v in self._look_up(field, p, used)], used
        return list(self._look_up(field, name, used)), used

    def clean(self, field: str, names: Iterable[str], count: bool = True) -> List[str]:
        """The values a book gets for the ones it came with, each once, in their order."""
        if self.on(field, PAUSED):
            return list(names)
        out: Dict[str, str] = {}
        for name in names:
            values, used = self.explain(field, name)
            if count:
                self.hits.update(set(used))
            for value in values:
                out.setdefault(fold(value), value)
        if self.on(field, KNOWN_ONLY):
            open_question = [key for key in out if (field, key) not in self._given]   # a rule wants those
            known = self.known(field, open_question) if open_question else set()
            for key in open_question:
                if key not in known:
                    if count:
                        self.left_out[(field, out[key])] += 1
                    del out[key]
        return list(out.values())

    # -- whole books -------------------------------------------------------------------
    def clean_item(self, item: dict, language_code: Callable[[str], Optional[str]] = lambda code: code) -> None:
        """Tidy a book about to be added (the dict library writers take), in place."""
        if self.active(TAGS) and item.get("tags"):
            item["tags"] = self.clean(TAGS, [t for t in item["tags"] if isinstance(t, str)])
        for key, field in (("series", SERIES), ("publisher", PUBLISHERS)):
            if self.active(field) and isinstance(item.get(key), str) and item[key].strip():
                item[key] = next(iter(self.clean(field, [item[key]])), None)
        if self.active(LANGUAGES) and item.get("languages"):
            codes = [(isinstance(c, str) and language_code(c)) or c for c in item["languages"]]
            item["languages"] = self.clean(LANGUAGES, [c for c in codes if isinstance(c, str)])

    def clean_found(self, found: dict, count: bool = False) -> dict:
        """The tags, series and publisher (languages, when they are codes) a metadata provider
        gave, tidied: only the keys that ``found`` has a value for."""
        out = {}
        if found.get("tags") and self.active(TAGS):
            # Calibre has no commas in tags: "Fiction, General" is two.
            out["tags"] = self.clean(TAGS, [p for t in found["tags"] if isinstance(t, str) for p in t.split(",")], count)
        if found.get("languages") and self.active(LANGUAGES):
            out["languages"] = self.clean(LANGUAGES, found["languages"], count)
        for key, field in (("series", SERIES), ("publisher", PUBLISHERS)):
            if isinstance(found.get(key), str) and found[key].strip() and self.active(field):
                out[key] = next(iter(self.clean(field, [found[key]], count)), None)
        return out


# ── cwa.db ────────────────────────────────────────────────────────────────
def connect(path: Optional[str] = None) -> sqlite3.Connection:
    con = sqlite3.connect(path or paths.cwa_db_path(), timeout=30)
    con.row_factory = sqlite3.Row
    return con


def _rule(row) -> Rule:
    return Rule(row["source"], json.loads(row["targets"]), row["field"], row["id"], row["hits"], row["last_hit"],
                row["created_at"], row["created_by"])


def load(con: Optional[sqlite3.Connection] = None, known=None) -> Rules:
    """The rules as they are now. An unreadable cwa.db means no rules, never a failed import."""
    if con is None:
        try:
            with closing(connect()) as con:
                return load(con, known)
        except sqlite3.Error as e:
            print(f"[value-rules] WARN: rules not read, values stay as they are: {e}", flush=True)
            return Rules()
    try:
        rules = [_rule(r) for r in con.execute("SELECT * FROM cwa_value_rules ORDER BY id")]
        options: Dict[str, Set[str]] = {}
        for field, name in con.execute("SELECT field, name FROM cwa_value_options WHERE value = 1"):
            options.setdefault(field, set()).add(name)
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):    # cwa.db from before the rules
            return Rules()
        raise
    return Rules(rules, options, known)


def count(con, field: str) -> int:
    """How many rules, as the Metadata manager lists them: names with the same outcome are one,
    and so are all that stay as they are."""
    lines = set()
    for key, targets in con.execute("SELECT source_key, targets FROM cwa_value_rules WHERE field = ?", (field,)):
        outcome = tuple(fold(t) for t in json.loads(targets))
        lines.add("kept" if outcome == (key,) else outcome)
    return len(lines)


def save_use(rules: Rules) -> None:
    """Add up how often each rule changed something, and what was left out as unknown."""
    if not rules.hits and not rules.left_out:
        return
    now = time.time()
    try:
        with closing(connect()) as con, con:
            con.executemany("UPDATE cwa_value_rules SET hits = hits + ?, last_hit = ? WHERE id = ?",
                            [(n, now, i) for i, n in rules.hits.items()])
            con.executemany(
                "INSERT INTO cwa_value_left_out (field, name_key, name, times, last_at) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(field, name_key) DO UPDATE SET times = times + excluded.times, last_at = excluded.last_at",
                [(field, fold(name), name, n, now) for (field, name), n in rules.left_out.items()])
            if rules.left_out:
                con.execute("DELETE FROM cwa_value_left_out WHERE rowid NOT IN"
                            " (SELECT rowid FROM cwa_value_left_out ORDER BY last_at DESC, rowid DESC LIMIT ?)", (KEEP_LEFT_OUT,))
    except sqlite3.Error as e:       # only a count
        print(f"[value-rules] WARN: could not count the rules used: {e}", flush=True)
    rules.hits.clear()
    rules.left_out.clear()


def known_in(path: Optional[str] = None) -> Callable[[str, Sequence[str]], Set[str]]:
    """Asks the library at ``path`` (metadata.db) which of some folded names its books have. When
    it can't be read, all of them: a value too many beats a book without tags."""
    def known(field: str, keys: Sequence[str]) -> Set[str]:
        name = str(path or paths.metadata_db_path()).replace("?", "%3f").replace("#", "%23")
        try:
            with closing(sqlite3.connect(f"file:{name}?mode=ro", uri=True, timeout=30)) as con:
                return knows(con, field, keys)
        except sqlite3.Error as e:
            print(f"[value-rules] WARN: library not read, new values are kept: {e}", flush=True)
            return set(keys)
    return known


def knows(con: sqlite3.Connection, field: str, keys: Sequence[str], besides: Iterable[int] = ()) -> Set[str]:
    """As known_in, on an open library. ``besides``: books that don't count."""
    table, link, column, name = TABLES[field]
    skip = ",".join(str(int(b)) for b in besides)
    used = f"EXISTS (SELECT 1 FROM {link} l WHERE l.{column} = v.id" + (f" AND l.book NOT IN ({skip})" if skip else "") + ")"
    found, wide = set(), []
    for key in keys:
        # The name column ignores case for a to z only; other letters are compared here.
        if not key.isascii():
            wide.append(key)
        elif con.execute(f"SELECT 1 FROM {table} v WHERE v.{name} = ? COLLATE NOCASE AND {used} LIMIT 1", (key,)).fetchone():
            found.add(key)
    if wide:
        names = {fold(n) for (n,) in con.execute(f"SELECT v.{name} FROM {table} v WHERE {used}")}
        found.update(k for k in wide if k in names)
    return found


# ── changing the rules ────────────────────────────────────────────────────
# Each of these gives back what it changed, [{"before": rule or None, "after": rule or None}],
# for undo. The caller commits.

def _plain(rule: Rule) -> dict:
    return {"field": rule.field, "source": rule.source, "targets": rule.targets, "hits": rule.hits,
            "last_hit": rule.last_hit, "created_at": rule.created_at, "created_by": rule.created_by}


def _get(con, field, key) -> Optional[Rule]:
    row = con.execute("SELECT * FROM cwa_value_rules WHERE field = ? AND source_key = ?", (field, key)).fetchone()
    return _rule(row) if row else None


def _put(con, rule: dict) -> None:
    con.execute(
        "INSERT INTO cwa_value_rules (field, source, source_key, targets, hits, last_hit, created_at, created_by)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(field, source_key) DO UPDATE SET source = excluded.source,"
        " targets = excluded.targets, created_at = excluded.created_at, created_by = excluded.created_by",
        (rule["field"], rule["source"], fold(rule["source"]), json.dumps(rule["targets"], ensure_ascii=False),
         rule.get("hits") or 0, rule.get("last_hit"), rule.get("created_at") or time.time(), rule.get("created_by") or ""))


def set_rules(con, field: str, sources: Iterable[str], targets: Sequence[str], by: str = "") -> List[dict]:
    """From now on ``sources`` become ``targets`` (nothing when it is empty). A source that
    becomes itself is kept, whatever a * rule or an option says."""
    changes, targets = [], [tidy(t) for t in targets]
    wanted = {fold(t) for t in targets}
    sources = distinct(tidy(s) for s in sources if tidy(s))
    # A name something becomes now can't itself become something else.
    changes += remove_rules(con, field, [k for k in wanted if k not in {fold(s) for s in sources}], unless_kept=True)
    for source in sources:
        before = _get(con, field, fold(source))
        after = {"field": field, "source": source, "targets": targets, "created_at": time.time(), "created_by": by}
        _put(con, after)
        changes.append({"before": _plain(before) if before else None, "after": _plain(_get(con, field, fold(source)))})
    # What led to one of these names leads to what it becomes now.
    return changes + follow_names(con, field, {s: targets for s in sources if not is_pattern(s) and targets != [s]})


def add_rules(con, field: str, pairs: Iterable[Tuple[str, Sequence[str]]], by: str = "") -> int:
    """Many rules at once, [(name, what it becomes)], from a file or another app. Unlike set_rules
    it takes no other rule away, so a name may be what one rule gives and what another looks for."""
    n = 0
    for source, targets in pairs:
        _put(con, {"field": field, "source": tidy(source), "targets": distinct(tidy(t) for t in targets),
                   "created_at": time.time(), "created_by": by})
        n += 1
    return n


def remove_rules(con, field: str, keys: Iterable[str], unless_kept: bool = False) -> List[dict]:
    """Drop the rules for these folded names. ``unless_kept``: not one that keeps its own name."""
    changes = []
    for key in keys:
        rule = _get(con, field, key)
        if rule is None or (unless_kept and key in {fold(t) for t in rule.targets}):
            continue
        con.execute("DELETE FROM cwa_value_rules WHERE id = ?", (rule.id,))
        changes.append({"before": _plain(rule), "after": None})
    return changes


def follow_names(con, field: str, moved: Dict[str, Sequence[str]]) -> List[dict]:
    """Values were renamed or merged in the library: rules that gave the old name give the new
    ones, or the next import would bring the old name back."""
    moved, changes = {fold(old): list(new) for old, new in moved.items()}, []
    for row in con.execute("SELECT * FROM cwa_value_rules WHERE field = ? ORDER BY id", (field,)).fetchall():
        rule = _rule(row)
        targets = distinct(name for target in rule.targets for name in moved.get(fold(target), [target]))
        if targets == rule.targets:
            continue
        con.execute("UPDATE cwa_value_rules SET targets = ? WHERE id = ?",
                    (json.dumps(targets, ensure_ascii=False), rule.id))
        changes.append({"before": _plain(rule), "after": _plain(_get(con, field, rule.key))})
    return changes


def restore_rules(con, changes: Sequence[dict]) -> int:
    """Take rule changes back, except where the rule was changed again since."""
    done = 0
    for change in reversed(changes):
        before, after = change["before"], change["after"]
        now = _get(con, (after or before)["field"], fold((after or before)["source"]))
        if (now.targets if now else None) != (after["targets"] if after else None):
            continue
        if before is None:
            con.execute("DELETE FROM cwa_value_rules WHERE id = ?", (now.id,))
        else:
            _put(con, before)
        done += 1
    return done


def set_option(con, field: str, name: str, on: bool) -> None:
    con.execute("INSERT INTO cwa_value_options (field, name, value) VALUES (?, ?, ?)"
                " ON CONFLICT(field, name) DO UPDATE SET value = excluded.value", (field, name, int(on)))


def left_out(con, field: str) -> List[dict]:
    return [dict(r) for r in con.execute(
        "SELECT name, times, last_at FROM cwa_value_left_out WHERE field = ? ORDER BY times DESC, last_at DESC", (field,))]


def forget_left_out(con, field: str, names: Optional[Iterable[str]] = None) -> None:
    if names is None:
        con.execute("DELETE FROM cwa_value_left_out WHERE field = ?", (field,))
    else:
        con.executemany("DELETE FROM cwa_value_left_out WHERE field = ? AND name_key = ?",
                        [(field, fold(n)) for n in names])


# ── library-wide changes, for undo ────────────────────────────────────────
def add_change(con, field: str, kind: str, summary: dict, data: dict, books: int, library: str, by: str = "") -> int:
    """Remember a change to the whole library. ``data`` is what undo needs."""
    packed = zlib.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)
    change_id = con.execute(
        "INSERT INTO cwa_value_changes (field, kind, summary, data, books, library_uuid, made_at, made_by)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (field, kind, json.dumps(summary, ensure_ascii=False), packed, books, library, time.time(), by)).lastrowid
    con.execute("DELETE FROM cwa_value_changes WHERE id NOT IN (SELECT id FROM cwa_value_changes ORDER BY id DESC LIMIT ?)",
                (KEEP_CHANGES,))
    return change_id


def changes(con, field: str, library: str) -> List[dict]:
    """The remembered changes to this library, newest first, without what undo needs."""
    rows = con.execute("SELECT id, field, kind, summary, books, made_at, made_by, undone_at, undone_books"
                       " FROM cwa_value_changes WHERE field = ? AND library_uuid = ? ORDER BY id DESC", (field, library))
    return [dict(r, summary=json.loads(r["summary"])) for r in rows]


def change_data(con, change_id: int, field: str, library: str) -> Optional[Tuple[dict, dict]]:
    row = con.execute("SELECT * FROM cwa_value_changes WHERE id = ? AND field = ? AND library_uuid = ?",
                      (change_id, field, library)).fetchone()
    if row is None:
        return None
    return dict(row, summary=json.loads(row["summary"]), data=None), json.loads(zlib.decompress(row["data"]))


def mark_undone(con, change_id: int, books: int) -> None:
    con.execute("UPDATE cwa_value_changes SET undone_at = ?, undone_books = ? WHERE id = ?", (time.time(), books, change_id))


# ── books Calibre added ───────────────────────────────────────────────────
def settle(con: sqlite3.Connection, book_ids: Sequence[int], rules: Rules) -> int:
    """Tidy books that calibredb has just added from a file only Calibre can read, before
    anything else looks at them. ``con`` is the library, with title_sort() registered; the
    caller commits. Returns how many books changed."""
    ids = [int(b) for b in book_ids]
    changed: Set[int] = set()
    rules.known = lambda field, keys: knows(con, field, keys, besides=ids)
    for field in FIELDS:
        if not rules.active(field):
            continue
        table, link, column, name = TABLES[field]
        order = "item_order, l.id" if field == LANGUAGES else "l.id"
        for book in ids:
            had = con.execute(f"SELECT v.id, v.{name} FROM {link} l JOIN {table} v ON v.id = l.{column}"
                              f" WHERE l.book = ? ORDER BY {order}", (book,)).fetchall()
            old = {fold(n): i for i, n in had}
            want = rules.clean(field, [n for _, n in had])
            if [fold(w) for w in want] == list(old):
                continue
            changed.add(book)
            con.execute(f"DELETE FROM {link} WHERE book = ?", (book,))
            for position, value in enumerate(want):
                extra = (", item_order", ", ?", (position,)) if field == LANGUAGES else ("", "", ())
                con.execute(f"INSERT OR IGNORE INTO {link} (book, {column}{extra[0]}) VALUES (?, ?{extra[1]})",
                            (book, value_id(con, field, value), *extra[2]))
            con.executemany(f"DELETE FROM {table} WHERE id = ? AND id NOT IN (SELECT {column} FROM {link})",
                            [(i,) for i in old.values()])
    con.executemany("INSERT OR IGNORE INTO metadata_dirtied (book) VALUES (?)", [(b,) for b in changed])
    return len(changed)


def value_id(con: sqlite3.Connection, field: str, value: str) -> int:
    """The id of a value in the library, added when it has none."""
    table, _link, _column, name = TABLES[field]
    row = con.execute(f"SELECT id FROM {table} WHERE {name} = ? COLLATE NOCASE", (value,)).fetchone()
    if row is None and not value.isascii():
        key = fold(value)
        row = next((r for r in con.execute(f"SELECT id, {name} FROM {table}") if fold(r[1]) == key), None)
    if row:
        return row[0]
    columns, marks, args = ((f"{name}, sort", "?, ?", (value, value)) if field in (SERIES, PUBLISHERS)
                            else (name, "?", (value,)))
    return con.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", args).lastrowid
