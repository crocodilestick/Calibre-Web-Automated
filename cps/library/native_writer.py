# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# The sort, path and duplicate rules below follow calibre's own (calibre is GPL-3.0 too):
# calibre/ebooks/metadata/__init__.py, calibre/db/backend.py, calibre/db/utils.py.

"""Add books to metadata.db with plain SQL, in one transaction per batch.

calibre's add path costs about 26 small commits and a few milliseconds of Python
bookkeeping per book. This writer does the same rows in one transaction, so a batch of
500 books takes milliseconds instead of seconds. It only adds books (``add_books``);
every other operation still goes through calibredb (inherited from CalibredbWriter).

It writes what calibre's ``create_book_entry`` + ``add_format`` write for a new book:
books (title, sort, author_sort, timestamp, pubdate, series_index, path, uuid,
has_cover, last_modified), authors, tags, series, publisher, languages, identifiers,
comments, data, the book folder with the format file and cover.jpg, and a
metadata_dirtied row so calibre writes metadata.opf the next time it opens the library
(the calibre helper leaves the same row).

Safety rails:

* Only for library schema versions it was checked against (SUPPORTED_SCHEMA). Any
  other version, or a library without calibre's tables, falls back to the calibre path
  (CacheWriter) and says so once in the log.
* Same per-library lock as every other writer, held for one transaction.
* tests/unit/test_native_writer.py adds the same books through calibre and through
  this writer and compares what calibre reads back.

The job worker default (cwa-ingest-service sets CWA_LIBRARY_WRITER=native;
cache and calibredb stay as overrides). Standard library only (unidecode and pycountry
are used when installed, as in the web app).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import time
import unicodedata
import uuid as uuid_module
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

try:
    from . import writer as _writer
except ImportError:
    # Loaded by file path (the job worker never imports the cps package); writer.py
    # registers itself under this name before loading us.
    import sys
    _writer = sys.modules["cwa_library_writer_base"]

AUTOMERGE_MODES = _writer.AUTOMERGE_MODES
DEFAULT_TIMEOUT = _writer.DEFAULT_TIMEOUT
CacheWriter = _writer.CacheWriter
WriterError = _writer.WriterError
_warn = _writer._warn
library_db_path = _writer.library_db_path

# metadata.db user_version values this writer knows (calibre's schema_upgrades.py):
# 25 base, 26 adds link columns, 27 adds books_pages_link (with an insert trigger)
# and drops books.flags/isbn/lccn, 28 adds book_storage (viewer data, untouched here).
# A newer calibre that changes the schema gets the calibre path until checked.
SUPPORTED_SCHEMA = frozenset({25, 26, 27, 28})

UNDEFINED_DATE = "0101-01-01 00:00:00+00:00"
PATH_LIMIT = 100                      # calibre's limit on Linux/macOS
BOOK_ID_PATH_TEMPLATE = " ({})"
WINDOWS_RESERVED_NAMES = frozenset(
    "CON PRN AUX NUL COM1 COM2 COM3 COM4 COM5 COM6 COM7 COM8 COM9 "
    "LPT1 LPT2 LPT3 LPT4 LPT5 LPT6 LPT7 LPT8 LPT9".split())
_FILENAME_BAD = frozenset('\\|?*<":>+/') | frozenset(chr(i) for i in range(32))

# calibre's default tweaks (default_tweaks.py). A tweaks.json in calibre's config folder
# overrides them, as it does for calibre.
DEFAULT_TWEAKS = {
    "author_sort_copy_method": "comma",
    "author_name_suffixes": ("Jr", "Sr", "Inc", "Ph.D", "Phd", "MD", "M.D", "I", "II",
                             "III", "IV", "Junior", "Senior"),
    "author_name_prefixes": ("Mr", "Mrs", "Ms", "Dr", "Prof"),
    "author_name_copywords": ("Agency", "Corporation", "Company", "Co.", "Council",
                              "Committee", "Inc.", "Institute", "National", "Society",
                              "Club", "Team", "Software", "Games", "Entertainment",
                              "Media", "Studios"),
    "author_use_surname_prefixes": False,
    "author_surname_prefixes": ("da", "de", "di", "la", "le", "van", "von"),
    "authors_split_regex": r"(?i),?\s+(and|with)\s+",
    "title_series_sorting": "library_order",
    "default_language_for_title_sort": None,
    "per_language_title_sort_articles": {
        "eng": (r"A\s+", r"The\s+", r"An\s+"),
        "epo": (r"La\s+", r"L'", "L´"),
        "spa": (r"El\s+", r"La\s+", r"Lo\s+", r"Los\s+", r"Las\s+", r"Un\s+", r"Una\s+",
                r"Unos\s+", r"Unas\s+"),
        "fra": (r"Le\s+", r"La\s+", r"L'", "L´", "L’", r"Les\s+", r"Un\s+", r"Une\s+",
                r"Des\s+", r"De\s+La\s+", r"De\s+", r"D'", r"D´", r"D’"),
        "pol": (),
        "ita": ("Lo\\s+", "Il\\s+", "L'", "L´", "La\\s+", "Gli\\s+", "I\\s+", "Le\\s+",
                "Uno\\s+", "Un\\s+", "Una\\s+", "Un'", "Un´", "Dei\\s+", "Degli\\s+",
                "Delle\\s+", "Del\\s+", "Della\\s+", "Dello\\s+", "Dell'", "Dell´"),
        "por": (r"A\s+", r"O\s+", r"Os\s+", r"As\s+", r"Um\s+", r"Uns\s+", r"Uma\s+",
                r"Umas\s+"),
        "ron": (r"Un\s+", r"O\s+", r"Nişte\s+"),
        "deu": (r"Der\s+", r"Die\s+", r"Das\s+", r"Den\s+", r"Ein\s+", r"Eine\s+",
                r"Einen\s+", r"Dem\s+", r"Des\s+", r"Einem\s+", r"Eines\s+"),
        "nld": (r"De\s+", r"Het\s+", r"Een\s+", r"'n\s+", r"'s\s+", r"Ene\s+", r"Ener\s+",
                r"Enes\s+", r"Den\s+", r"Der\s+", r"Des\s+", r"'t\s+"),
        "swe": (r"En\s+", r"Ett\s+", r"Det\s+", r"Den\s+", r"De\s+"),
        "tur": (r"Bir\s+",),
        "afr": (r"'n\s+", r"Die\s+"),
        "ell": (r"O\s+", r"I\s+", r"To\s+", r"Ta\s+", r"Tus\s+", r"Tis\s+", r"'Enas\s+",
                r"'Mia\s+", r"'Ena\s+", r"'Enan\s+"),
        "hun": (r"A\s+", r"Az\s+", r"Egy\s+"),
    },
}

QUOTE_PAIRS = {
    '"': ('"',), "'": ("'",), "“": ("”", "“"), "”": ("”", "”"), "„": ("”", "“"),
    "‚": ("’", "‘"), "’": ("’", "‘"), "‘": ("’", "‘"), "‹": ("›",), "›": ("‹",),
    "《": ("》",), "〈": ("〉",), "»": ("«", "»"), "«": ("«", "»"), "「": ("」",),
    "『": ("』",),
}


# ── calibre's text rules ───────────────────────────────────────────────────
class Rules:
    """calibre's author sort, title sort, path and fuzzy-title rules with one set of
    tweaks."""

    def __init__(self, tweaks: Optional[dict] = None, ui_lang: Optional[str] = None):
        self.tweaks = dict(DEFAULT_TWEAKS)
        self.tweaks.update(tweaks or {})
        self._title_pats: Dict[Optional[str], re.Pattern] = {}
        self.ui_lang = ui_lang or _ui_language()
        try:
            self._author_pat = re.compile(self.tweaks["authors_split_regex"])
        except re.error:
            self._author_pat = re.compile(DEFAULT_TWEAKS["authors_split_regex"])
        self._fuzzy = None

    # authors
    def split_authors(self, raw: str) -> List[str]:
        if not raw:
            return []
        raw = raw.replace("&&", "\uffff")
        raw = self._author_pat.sub("&", raw)
        return [a for a in (x.strip().replace("\uffff", "&") for x in raw.split("&")) if a]

    def author_sort(self, author: str) -> str:
        t = self.tweaks
        if not author:
            return ""
        method = t["author_sort_copy_method"]
        if method == "copy":
            return author
        sauthor = remove_bracketed_text(author).strip()
        if method == "comma" and "," in sauthor:
            return author
        tokens = sauthor.split()
        if len(tokens) < 2:
            return author
        ltoks = frozenset(x.lower() for x in tokens)
        if ltoks & frozenset(x.lower() for x in t["author_name_copywords"]):
            return author
        use_prefixes = t["author_use_surname_prefixes"]
        surname_prefixes = frozenset(x.lower() for x in t["author_surname_prefixes"])
        if use_prefixes and len(tokens) == 2 and tokens[0].lower() in surname_prefixes:
            return author
        prefixes = {y.lower() for y in t["author_name_prefixes"]}
        prefixes |= {y + "." for y in prefixes}
        for first in range(len(tokens)):
            if tokens[first].lower() not in prefixes:
                break
        else:
            return author
        suffixes = {y.lower() for y in t["author_name_suffixes"]}
        suffixes |= {y + "." for y in suffixes}
        for last in range(len(tokens) - 1, first - 1, -1):
            if tokens[last].lower() not in suffixes:
                break
        else:
            return author
        suffix = " ".join(tokens[last + 1:])
        if use_prefixes and last > first and tokens[last - 1].lower() in surname_prefixes:
            tokens[last - 1] += " " + tokens[last]
            last -= 1
        atokens = tokens[last:last + 1] + tokens[first:last]
        num_toks = len(atokens)
        if suffix:
            atokens.append(suffix)
        if method != "nocomma" and num_toks > 1:
            atokens[0] += ","
        return " ".join(atokens)

    # titles
    def _title_pat(self, lang: Optional[str] = None) -> re.Pattern:
        pat = self._title_pats.get(lang)
        if pat is not None:
            return pat
        q = lang
        if lang is None:
            q = self.tweaks["default_language_for_title_sort"] or self.ui_lang
        q = canonicalize_lang(q) if q else q
        data = self.tweaks["per_language_title_sort_articles"]
        try:
            arts = data.get(q)
        except AttributeError:
            arts = None
        try:
            arts = frozenset(arts) if arts is not None else frozenset(data["eng"])
        except Exception:
            arts = frozenset((r"A\s+", r"The\s+", r"An\s+"))
        if arts:
            # calibre joins a frozenset; alternation order then depends on hashing, so
            # longest first here gives the same match calibre's regex engine picks for
            # these article lists (none is a prefix that ends a longer one early).
            body = "|".join(sorted(arts, key=len, reverse=True))
            try:
                pat = re.compile(f"^({body})", re.IGNORECASE)
            except re.error:
                pat = re.compile(r"^(A|The|An)\s+", re.IGNORECASE)
        else:
            pat = re.compile("^$")
        self._title_pats[lang] = pat
        return pat

    def title_sort(self, title: str, lang: Optional[str] = None) -> str:
        title = (title or "").strip()
        if self.tweaks["title_series_sorting"] == "strictly_alphabetic":
            return title
        if title and title[0] in QUOTE_PAIRS:
            q = title[0]
            title = title[1:]
            if title and title[-1] in QUOTE_PAIRS[q]:
                title = title[:-1]
        match = self._title_pat(lang).search(title)
        if match:
            prep = match.group(1)
            if prep:
                title = title[len(prep):] + ", " + prep
                if title[0] in QUOTE_PAIRS:
                    q = title[0]
                    title = title[1:]
                    if title and title[-1] in QUOTE_PAIRS[q]:
                        title = title[:-1]
        return title.strip()

    def fuzzy_title(self, title: str) -> str:
        if self._fuzzy is None:
            self._fuzzy = (
                (re.compile(r"[\[\](){}<>'\";,:#]", re.IGNORECASE), ""),
                (self._title_pat(), ""),
                (re.compile(r"[-._]", re.IGNORECASE), " "),
                (re.compile(r"\s+", re.IGNORECASE), " "),
            )
        title = (title or "").strip().lower()
        for pat, repl in self._fuzzy:
            title = pat.sub(repl, title)
        return title

    # paths (calibre/db/backend.py)
    def path_name(self, book_id: int, title: str, author: str) -> str:
        bid = BOOK_ID_PATH_TEMPLATE.format(book_id)
        limit = PATH_LIMIT - (len(bid) // 2) - 2
        author = ascii_filename(author)[:limit]
        title = ascii_filename(title.lstrip())[:limit].rstrip() or "Unknown"[:limit]
        author = author.rstrip(" .")
        if not author:
            author = ascii_filename("Unknown")
        if author.upper() in WINDOWS_RESERVED_NAMES:
            author += "w"
        return f"{author}/{title}{bid}"

    @staticmethod
    def file_name(title: str, author: str, extlen: int) -> str:
        extlen = max(extlen, 14)
        limit = (PATH_LIMIT - extlen - 2) // 2
        author = ascii_filename(author)[:limit]
        title = ascii_filename(title.lstrip())[:limit].rstrip() or "Unknown"[:limit]
        name = (title + " - " + author).rstrip(".")
        return name or ascii_filename("Unknown")


def remove_bracketed_text(src: str) -> str:
    brackets = {"(": ")", "[": "]", "{": "}"}
    rmap = {v: k for k, v in brackets.items()}
    counts: Dict[str, int] = defaultdict(int)
    total = 0
    buf = []
    for char in src:
        if char in brackets:
            counts[char] += 1
            total += 1
        elif char in rmap:
            idx = rmap[char]
            if counts[idx] > 0:
                counts[idx] -= 1
                total -= 1
        elif total < 1:
            buf.append(char)
    return "".join(buf)


def _ascii_text(text: str) -> str:
    try:
        from unidecode import unidecode
        return unidecode(text)
    except ImportError:
        norm = unicodedata.normalize("NFKD", text)
        return norm.encode("ascii", "replace").decode("ascii")


def ascii_filename(orig: str, substitute: str = "_") -> str:
    text = _ascii_text(orig).replace("?", "_")
    text = "".join(c if ord(c) >= 32 else substitute for c in text)
    # calibre's sanitize_file_name
    one = "".join(substitute if c in _FILENAME_BAD else c for c in text)
    one = re.sub(r"\s", " ", one).strip()
    bname, ext = os.path.splitext(one)
    one = re.sub(r"^\.+$", "_", bname).replace("..", substitute) + ext
    if one and one[-1] in (".", " "):
        one = one[:-1] + "_"
    if one.startswith("."):
        one = "_" + one[1:]
    return one


_LANG3: Optional[Dict[str, str]] = None


def canonicalize_lang(code: Optional[str]) -> Optional[str]:
    """'en', 'en-US', 'eng' or 'English' -> 'eng' (ISO 639-3/2T, what calibre stores)."""
    global _LANG3
    if not code or not isinstance(code, str):
        return None
    code = code.strip().replace("_", "-").split("-")[0].lower()
    if not code:
        return None
    if _LANG3 is None:
        _LANG3 = {}
        try:
            import pycountry
            for lang in pycountry.languages:
                a3 = getattr(lang, "alpha_3", None)
                if not a3:
                    continue
                _LANG3[a3] = a3
                if getattr(lang, "alpha_2", None):
                    _LANG3[lang.alpha_2] = a3
                if getattr(lang, "bibliographic", None):
                    _LANG3[lang.bibliographic] = a3
                _LANG3.setdefault(lang.name.lower(), a3)
        except Exception:
            pass
    if code in _LANG3:
        return _LANG3[code]
    if len(code) == 3 and code.isalpha():
        return code
    return None


def _ui_language() -> str:
    for var in ("CALIBRE_OVERRIDE_LANG", "LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(var)
        if val and val not in ("C", "POSIX") and not val.startswith("C."):
            return val.split(":")[0].split(".")[0]
    return "en"


def load_tweaks(config_dir: Optional[str]) -> dict:
    """User overrides from calibre's tweaks.json, if any."""
    if not config_dir:
        return {}
    path = Path(config_dir) / "tweaks.json"
    try:
        import json
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if k in DEFAULT_TWEAKS}
    except (OSError, ValueError):
        return {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(sep=" ")


def _iso_date(value) -> Optional[str]:
    if not value:
        return None
    text = str(value).strip()
    m = re.match(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", text)
    if not m:
        return None
    # calibre's parse_date fills what is missing from its default: the 15th of the
    # current month ("1924" -> 1924-<this month>-15, "1924-03" -> 1924-03-15).
    today = datetime.now(timezone.utc)
    year = int(m.group(1))
    month = int(m.group(2)) if m.group(2) else today.month
    day = int(m.group(3)) if m.group(3) else 15
    try:
        return datetime(year, month, day, tzinfo=timezone.utc).isoformat(sep=" ")
    except ValueError:
        return None


# ── the writer ─────────────────────────────────────────────────────────────
class _Journal(list):
    """A list of paths a batch created, each also written to a journal file
    before it is created. A worker killed mid-batch leaves the journal behind; the
    next batch removes what the dead one wrote unless it committed (see recover)."""

    def __init__(self, fh, kind):
        super().__init__()
        self._fh, self._kind = fh, kind

    def append(self, path):
        if self._fh is not None:
            self._fh.write(json.dumps({self._kind: str(path)}) + "\n")
            self._fh.flush()
        super().append(path)

    def extend(self, paths):
        for p in paths:
            self.append(p)


class NativeWriter(CacheWriter):
    """LibraryWriter whose add_books writes SQL directly. Falls back to CacheWriter
    (the calibre helper) when the library's schema is not one it knows."""

    def __init__(self, library_dir, **options):
        super().__init__(library_dir, **options)
        self.db_path = library_db_path(self.library_dir, self.env)
        config = self.env.get("CALIBRE_CONFIG_DIRECTORY") or (
            os.path.join(self.env["HOME"], ".config", "calibre") if self.env.get("HOME") else None)
        self.rules = Rules(load_tweaks(config))
        self._native_ok: Optional[bool] = None
        self.journal_path = self.lock_path.with_name(self.lock_path.stem + ".native-journal")

    # -- gate -------------------------------------------------------------------------
    def _check_schema(self, conn: sqlite3.Connection) -> bool:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        needed = {"books", "authors", "books_authors_link", "data", "tags", "books_tags_link",
                  "series", "books_series_link", "publishers", "books_publishers_link",
                  "languages", "books_languages_link", "identifiers", "comments",
                  "metadata_dirtied"}
        if version not in SUPPORTED_SCHEMA or not needed <= tables:
            _warn(f"native writer: library schema {version} not supported "
                  f"(known: {sorted(SUPPORTED_SCHEMA)}); using calibre for adds")
            return False
        self._has_pages = "books_pages_link" in tables
        return True

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        rules = self.rules
        conn.create_function("title_sort", 1, lambda t: rules.title_sort(t or ""),
                             deterministic=True)
        conn.create_function("uuid4", 0, lambda: str(uuid_module.uuid4()))
        return conn

    # -- LibraryWriter ----------------------------------------------------------------
    def add_books(self, items, *, automerge="ignore", timeout=DEFAULT_TIMEOUT,
                  stamp_now=True) -> List[dict]:
        if automerge not in AUTOMERGE_MODES:
            raise ValueError(f"automerge must be one of {AUTOMERGE_MODES}")
        items = [dict(item, path=str(item["path"])) for item in items]
        if not items:
            return []
        with self._exclusive():
            conn = self._connect()
            try:
                if self._native_ok is None:
                    self._native_ok = self._check_schema(conn)
                if not self._native_ok:
                    conn.close()
                    conn = None
                else:
                    return self._add_all(conn, items, automerge, stamp_now)
            finally:
                if conn is not None:
                    conn.close()
        items = [{k: v for k, v in item.items() if k != "uuid"} for item in items]
        return super().add_books(items, automerge=automerge, timeout=timeout,
                                 stamp_now=stamp_now)

    def add_formats(self, items) -> List[dict]:
        """Give books files of formats they lack: ``[{"book_id", "path", "fmt"}]``. A format the
        book has is left alone (``{"duplicate": True}``)."""
        with self._exclusive():
            conn = self._connect()
            try:
                if self._native_ok is None:
                    self._native_ok = self._check_schema(conn)
                if self._native_ok:
                    return self._add_all(conn, items, None, True, add=self._add_one_format)
            finally:
                conn.close()
        results = []
        for item in items:
            try:
                self.add_format(item["book_id"], item["path"], replace=False)
                results.append({"book_id": item["book_id"]})
            except WriterError as ex:
                if ex.retryable:
                    raise
                results.append({"error": str(ex)})
        return results

    def find_books(self, items) -> List[Optional[int]]:
        """For each item (as for add_books) the book ``automerge="ignore"`` would take it for."""
        conn = self._connect()
        try:
            state = _State(conn, self.rules)
            return [next(iter(self._same_books(state, *self._identity(item), item)), None) for item in items]
        finally:
            conn.close()

    # -- implementation ---------------------------------------------------------------
    def _recover_journal(self, conn) -> None:
        """Remove files and folders a killed batch created, unless their book row
        committed. Runs under the library lock, before the next batch starts."""
        try:
            lines = self.journal_path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return
        except OSError as ex:
            _warn(f"native writer: cannot read {self.journal_path}: {ex}")
            return
        files, dirs = [], []
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # the last line of a killed write
            if "f" in entry:
                files.append(Path(entry["f"]))
            elif "d" in entry:
                dirs.append(Path(entry["d"]))
        owned = set()
        root = self.library_dir.resolve()

        def book_folder(p: Path) -> Optional[str]:
            try:
                rel = p.resolve().relative_to(root)
            except (OSError, ValueError):
                return None
            return rel.as_posix() if len(rel.parts) == 2 else None

        for folder in {book_folder(f.parent) for f in files} | {book_folder(d) for d in dirs}:
            if folder and conn.execute("SELECT 1 FROM books WHERE path=?", (folder,)).fetchone():
                owned.add(folder)
        removed = 0
        for f in files:
            folder = book_folder(f.parent)
            if folder is None or folder in owned:
                continue
            try:
                f.unlink()
                removed += 1
            except OSError:
                pass
        for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
            if book_folder(d) in owned:
                continue
            try:
                d.rmdir()  # only if empty
            except OSError:
                pass
        if removed:
            _warn(f"native writer: removed {removed} file(s) left by an interrupted batch")
        try:
            self.journal_path.unlink()
        except OSError:
            pass

    def _add_all(self, conn, items, automerge, stamp_now, add=None) -> List[dict]:
        self._recover_journal(conn)
        try:
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(self.journal_path, "w", encoding="utf-8")
        except OSError as ex:
            _warn(f"native writer: no journal ({ex}); a killed batch may leave files behind")
            fh = None
        try:
            return self._add_all_journaled(conn, items, automerge, stamp_now, fh, add or self._add_one)
        finally:
            if fh is not None:
                fh.close()
                try:
                    self.journal_path.unlink()
                except OSError:
                    pass

    def _add_all_journaled(self, conn, items, automerge, stamp_now, fh, add) -> List[dict]:
        created_files: List[Path] = _Journal(fh, "f")
        created_dirs: List[Path] = _Journal(fh, "d")
        results: List[dict] = []
        try:
            conn.execute("BEGIN IMMEDIATE")
            uuids = [item["uuid"] for item in items if item.get("uuid")]
            state = _State(conn, self.rules, uuids)
            for item in items:
                files, dirs = len(created_files), len(created_dirs)
                try:
                    conn.execute("SAVEPOINT item")
                    results.append(add(conn, state, item, automerge, stamp_now, created_files, created_dirs))
                    conn.execute("RELEASE item")
                except (OSError, ValueError, sqlite3.IntegrityError) as ex:
                    conn.execute("ROLLBACK TO item")
                    conn.execute("RELEASE item")
                    results.append({"error": f"{type(ex).__name__}: {ex}"})
                    # The authors, tags and series it added are gone, and the next book gets their ids.
                    state = _State(conn, self.rules, uuids)
                    self._remove(created_files[files:], created_dirs[dirs:])
            conn.execute("COMMIT")
        except sqlite3.OperationalError as ex:
            self._rollback(conn, created_files, created_dirs)
            busy = "locked" in str(ex).lower() or "busy" in str(ex).lower()
            raise WriterError(f"native writer: {ex}", busy=busy) from ex
        except BaseException:
            self._rollback(conn, created_files, created_dirs)
            raise
        return results

    @staticmethod
    def _rollback(conn, files, dirs):
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        NativeWriter._remove(files, dirs)

    @staticmethod
    def _remove(files, dirs):
        for f in files:
            try:
                f.unlink()
            except OSError:
                pass
        for d in reversed(dirs):
            try:
                d.rmdir()
            except OSError:
                pass

    def _identity(self, item):
        """(title, authors, languages) of an item, as calibre would store them."""
        title = (item.get("title") or "").strip() or Path(item["path"]).stem or "Unknown"
        authors = []
        for a in item.get("authors") or []:
            if isinstance(a, str):
                authors += self.rules.split_authors(a)
        langs = []
        for code in item.get("languages") or []:
            c = canonicalize_lang(code)
            if c and c != "und" and c not in langs:
                langs.append(c)
        return title, authors or ["Unknown"], langs

    @staticmethod
    def _same_books(state, title, authors, langs, item) -> List[int]:
        matches = state.find_duplicates(title, authors, langs)
        if item.get("series") and item.get("series_index") is not None:
            matches = [b for b in matches if not state.other_volume(b, item["series"], item["series_index"])]
        return matches

    def _add_one_format(self, conn, state, item, _automerge, _stamp_now, created_files, created_dirs):
        book_id, fmt, src = int(item["book_id"]), item["fmt"].upper(), Path(item["path"])
        if not src.is_file():
            raise FileNotFoundError(str(src))
        if not conn.execute("SELECT 1 FROM books WHERE id=?", (book_id,)).fetchone():
            raise ValueError(f"no book {book_id}")
        if fmt in state.formats(book_id):
            return {"book_id": book_id, "duplicate": True}
        # A file without its row is what an interrupted batch left: replace it.
        self._put_format(conn, state, book_id, fmt, src, created_files, created_dirs, replace=True)
        conn.execute("UPDATE books SET last_modified=? WHERE id=?", (_now(), book_id))
        state.mark_dirty(book_id)
        return {"book_id": book_id}

    def _add_one(self, conn, state, item, automerge, stamp_now, created_files, created_dirs):
        rules = self.rules
        src = Path(item["path"])
        if not src.is_file():
            raise FileNotFoundError(str(src))
        fmt = (item.get("fmt") or src.suffix.lstrip(".")).upper()
        marker = item.get("uuid")
        if marker:
            # The ingest job's own uuid: a row with it means this item committed in a
            # batch whose worker died before it could record the result. Not again.
            known = state.by_uuid.get(marker)
            if known:
                if self._cut_short(conn, known, fmt):
                    self._put_format(conn, state, known, fmt, src, created_files, created_dirs, replace=True)
                return {"book_id": known, "recovered": True}
        title, authors, langs = self._identity(item)
        now = _now()

        if automerge != "new_record":
            matches = self._same_books(state, title, authors, langs, item)
            if matches:
                target = matches[0]
                if automerge == "overwrite" or fmt not in state.formats(target):
                    self._put_format(conn, state, target, fmt, src, created_files, created_dirs,
                                     replace=True)
                    if stamp_now:
                        conn.execute("UPDATE books SET timestamp=?, last_modified=? WHERE id=?",
                                     (now, now, target))
                    state.mark_dirty(target)
                    return {"book_id": target, "merged": True}
                return {"book_id": target, "duplicate": True}

        # authors: existing names match case-insensitively; their stored sort wins
        author_ids, sorts, names = [], [], []
        for name in authors:
            aid, asort, stored = state.author(name)
            if aid not in author_ids:
                author_ids.append(aid)
                sorts.append(asort)
                names.append(stored)
        author_sort = " & ".join(s for s in sorts if s)
        series_index = item.get("series_index")
        try:
            series_index = float(series_index) if series_index is not None else None
        except (TypeError, ValueError):
            series_index = None
        if series_index is None:
            series_index = state.next_series_index(item.get("series")) if item.get("series") else 1.0

        cur = conn.execute("INSERT INTO books(title, series_index, author_sort) VALUES (?, ?, ?)",
                           (title, series_index, author_sort))
        book_id = cur.lastrowid
        pubdate = _iso_date(item.get("pubdate")) or UNDEFINED_DATE
        # sort: the insert trigger doesn't know the book's language, whose articles calibre moves
        conn.execute("UPDATE books SET timestamp=?, pubdate=?, last_modified=?, sort=? WHERE id=?",
                     (item.get("timestamp") or now, pubdate, now,
                      rules.title_sort(title, langs[0] if langs else None), book_id))
        if marker:
            conn.execute("UPDATE books SET uuid=? WHERE id=?", (marker, book_id))
            state.by_uuid[marker] = book_id
        for aid in author_ids:
            conn.execute("INSERT INTO books_authors_link(book, author) VALUES (?, ?)", (book_id, aid))
        tags = []
        for t in item.get("tags") or []:
            if isinstance(t, str) and t.strip() and t.strip().lower() not in {x.lower() for x in tags}:
                tags.append(t.strip())
        for t in tags:
            conn.execute("INSERT INTO books_tags_link(book, tag) VALUES (?, ?)",
                         (book_id, state.item("tags", "name", t)))
        if item.get("series"):
            conn.execute("INSERT INTO books_series_link(book, series) VALUES (?, ?)",
                         (book_id, state.item("series", "name", item["series"].strip())))
        if item.get("publisher"):
            conn.execute("INSERT INTO books_publishers_link(book, publisher) VALUES (?, ?)",
                         (book_id, state.item("publishers", "name", item["publisher"].strip())))
        for order, code in enumerate(langs):
            conn.execute("INSERT INTO books_languages_link(book, lang_code, item_order) "
                         "VALUES (?, ?, ?)", (book_id, state.item("languages", "lang_code", code), order))
        idents = {}
        for k, v in (item.get("identifiers") or {}).items():
            if v and str(v).strip():
                idents[str(k).strip().lower()] = str(v).strip()
        for k, v in idents.items():
            conn.execute("INSERT INTO identifiers(book, type, val) VALUES (?, ?, ?)", (book_id, k, v))
        if item.get("comments"):
            conn.execute("INSERT INTO comments(book, text) VALUES (?, ?)", (book_id, item["comments"]))
        path = rules.path_name(book_id, title, names[0])
        conn.execute("UPDATE books SET path=? WHERE id=?", (path, book_id))
        state.paths[book_id] = (path, title, names[0])
        self._clear_leftover(conn, book_id, path)
        if item.get("cover_path"):
            if self._put_cover(Path(item["cover_path"]), self.library_dir / path,
                               created_files, created_dirs):
                conn.execute("UPDATE books SET has_cover=1 WHERE id=?", (book_id,))
        self._put_format(conn, state, book_id, fmt, src, created_files, created_dirs)
        if self._has_pages:
            try:
                # Flag the book for calibre's page counter, as calibre's own add_format does.
                # calibre's insert trigger may already have made the row with needs_scan=0.
                conn.execute("INSERT INTO books_pages_link(book, needs_scan) VALUES (?, 1) "
                             "ON CONFLICT(book) DO UPDATE SET needs_scan = 1", (book_id,))
            except sqlite3.Error:
                pass
        state.mark_dirty(book_id)
        state.remember(book_id, title, author_ids, langs)
        return {"book_id": book_id}

    def _cut_short(self, conn, book_id, fmt) -> bool:
        """Whether the book's file is empty, cut short or missing, as a power cut can leave it."""
        row = conn.execute("SELECT b.path, d.name, d.uncompressed_size FROM books b LEFT JOIN data d "
                           "ON d.book = b.id AND d.format = ? WHERE b.id = ?", (fmt, book_id)).fetchone()
        if not row or not row[1]:
            return True
        try:
            return (self.library_dir / row[0] / f"{row[1]}.{fmt.lower()}").stat().st_size < (row[2] or 1)
        except OSError:
            return True

    def _put_format(self, conn, state, book_id, fmt, src: Path, created_files, created_dirs,
                    replace=False):
        path, title, author = state.book_path(book_id)
        folder = self.library_dir / path
        self._makedirs(folder, created_dirs)
        ext = "." + fmt.lower()
        name = Rules.file_name(title, author, len(ext))
        dest = folder / (name + ext)
        if dest.exists() and not replace:
            raise FileExistsError(str(dest))
        tmp = dest.with_name(dest.name + ".cwa-part")
        created_files.append(tmp)
        if not dest.exists():  # a file that is replaced belongs to its book, whatever becomes of the batch
            created_files.append(dest)  # journaled before it exists
        shutil.copyfile(src, tmp)
        os.replace(tmp, dest)
        size = dest.stat().st_size
        conn.execute("DELETE FROM data WHERE book=? AND format=?", (book_id, fmt))
        conn.execute("INSERT INTO data(book, format, uncompressed_size, name) VALUES (?, ?, ?, ?)",
                     (book_id, fmt, size, name))
        state.add_format(book_id, fmt)

    def _clear_leftover(self, conn, book_id, path):
        """Empty a folder left by a batch that never committed.

        Files are copied before COMMIT, so a worker killed mid-batch leaves them on
        disk while the rows roll back, and the next book to get the same id (often
        the same book, retried) lands in the same "Title (id)" folder. No committed
        book can own it: the id is part of the folder name and is new in this
        transaction. Only plain files go; anything else stays and fails the add."""
        folder = self.library_dir / path
        if not folder.is_dir():
            return
        if conn.execute("SELECT 1 FROM books WHERE path=? AND id<>?", (path, book_id)).fetchone():
            return
        removed = 0
        for entry in folder.iterdir():
            if entry.is_file() and not entry.is_symlink():
                try:
                    entry.unlink()
                    removed += 1
                except OSError:
                    pass
        if removed:
            _warn(f"native writer: removed {removed} leftover file(s) from {path} "
                  "(an earlier batch was interrupted before it committed)")

    @staticmethod
    def _makedirs(folder: Path, created_dirs):
        missing = []
        p = folder
        while not p.exists():
            missing.append(p)
            p = p.parent
        created_dirs.extend(reversed(missing))  # journaled before they exist
        folder.mkdir(parents=True, exist_ok=True)

    def _put_cover(self, cover: Path, folder: Path, created_files, created_dirs) -> bool:
        try:
            data = cover.read_bytes()
        except OSError:
            return False
        if not data.startswith(b"\xff\xd8"):
            # calibre stores covers as JPEG
            data = _to_jpeg(data)
            if data is None:
                return False
        self._makedirs(folder, created_dirs)
        dest = folder / "cover.jpg"
        created_files.append(dest)
        dest.write_bytes(data)
        return True


def _to_jpeg(data: bytes) -> Optional[bytes]:
    """PNG/GIF/WebP cover -> JPEG with Pillow (installed with comicapi), else Wand."""
    from io import BytesIO
    try:
        from PIL import Image
        img = Image.open(BytesIO(data))
        if img.mode.startswith("I"):    # 16 bits of grey: convert() makes nearly all of it white
            img = img.convert("I").point(lambda value: value * (1 / 257)).convert("L")
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            background = Image.new("RGB", img.size, (255, 255, 255))
            background.paste(img, mask=img.split()[-1])
            img = background
        elif img.mode != "RGB":
            img = img.convert("RGB")
        out = BytesIO()
        img.save(out, "JPEG", quality=90)
        return out.getvalue()
    except ImportError:
        pass
    except Exception:
        return None
    try:
        from wand.image import Image as WandImage
        with WandImage(blob=data) as img:
            img.background_color = "white"
            img.alpha_channel = "remove"
            img.format = "jpeg"
            img.compression_quality = 90
            return img.make_blob()
    except Exception:
        return None


class _State:
    """Per-batch caches: name -> id maps and the duplicate index, loaded once."""

    def __init__(self, conn: sqlite3.Connection, rules: Rules, uuids: Sequence[str] = ()):
        self.conn = conn
        self.rules = rules
        # The books that these uuids have. One query for the batch, as books.uuid has no index: each
        # query reads the whole library.
        self.by_uuid: Dict[str, int] = {} if not uuids else {u: i for i, u in conn.execute(
            "SELECT id, uuid FROM books WHERE uuid IN (SELECT value FROM json_each(?))", (json.dumps(list(uuids)),))}
        self._items: Dict[Tuple[str, str], Dict[str, int]] = {}
        self._authors: Optional[Dict[str, Tuple[int, str]]] = None
        self._dup: Optional[tuple] = None
        self._formats: Dict[int, Set[str]] = {}
        self.paths: Dict[int, Tuple[str, str, str]] = {}
        self._dirty: Set[int] = set()

    def item(self, table: str, col: str, value: str) -> int:
        key = (table, col)
        cache = self._items.get(key)
        if cache is None:
            cache = {str(v).lower(): i for i, v in self.conn.execute(f"SELECT id, {col} FROM {table}")}
            self._items[key] = cache
        found = cache.get(value.lower())
        if found is not None:
            return found
        cur = self.conn.execute(f"INSERT INTO {table}({col}) VALUES (?)", (value,))
        cache[value.lower()] = cur.lastrowid
        return cur.lastrowid

    def author(self, name: str) -> Tuple[int, str, str]:
        """(id, sort, stored name) for an author; an existing one matches case-insensitively
        and keeps its own spelling and sort, as in calibre."""
        if self._authors is None:
            self._authors = {n.replace("|", ",").lower(): (i, s or "", n.replace("|", ","))
                             for i, n, s in self.conn.execute("SELECT id, name, sort FROM authors")}
        found = self._authors.get(name.lower())
        if found:
            return found
        asort = self.rules.author_sort(name)
        cur = self.conn.execute("INSERT INTO authors(name, sort) VALUES (?, ?)",
                                (name.replace(",", "|"), asort))
        self._authors[name.lower()] = (cur.lastrowid, asort, name)
        if self._dup is not None:
            self._dup[0][name.lower()].add(cur.lastrowid)
        return cur.lastrowid, asort, name

    def next_series_index(self, series: str) -> float:
        row = self.conn.execute(
            "SELECT MAX(b.series_index) FROM books b JOIN books_series_link l ON l.book=b.id "
            "JOIN series s ON s.id=l.series WHERE lower(s.name)=lower(?)", (series,)).fetchone()
        return float(int(row[0]) + 1) if row and row[0] is not None else 1.0

    # duplicates (calibre/db/utils.py find_identical_books)
    def _load_dup(self):
        author_map = defaultdict(set)
        for aid, name in self.conn.execute("SELECT id, name FROM authors"):
            author_map[name.replace("|", ",").lower()].add(aid)
        aid_map = defaultdict(set)
        for book, aid in self.conn.execute("SELECT book, author FROM books_authors_link"):
            aid_map[aid].add(book)
        title_map = dict(self.conn.execute("SELECT id, title FROM books"))
        lang_map = defaultdict(list)
        for book, code in self.conn.execute(
                "SELECT l.book, g.lang_code FROM books_languages_link l "
                "JOIN languages g ON g.id=l.lang_code ORDER BY l.book, l.item_order"):
            lang_map[book].append(code)
        self._dup = (author_map, aid_map, title_map, lang_map)

    def find_duplicates(self, title, authors, langs) -> List[int]:
        if self._dup is None:
            self._load_dup()
        author_map, aid_map, title_map, lang_map = self._dup
        found = None
        for a in authors:
            ids = author_map.get(a.lower())
            if not ids:
                return []
            books = {b for aid in ids for b in aid_map.get(aid, ())}
            found = books if found is None else found & books
            if not found:
                return []
        titleq = self.rules.fuzzy_title(title)
        ans = {b for b in (found or ()) if self.rules.fuzzy_title(title_map.get(b, "")) == titleq}
        langq = tuple(x for x in langs if x and x != "und")
        if langq:
            ans = {b for b in ans if not lang_map.get(b) or tuple(lang_map[b]) == langq}
        return sorted(ans)

    def other_volume(self, book_id, series, index) -> bool:
        """Whether the book has another number in the same series. calibre doesn't look at that, so
        with "overwrite" the volumes of a series that share one title replaced each other."""
        row = self.conn.execute(
            "SELECT s.name, b.series_index FROM books b JOIN books_series_link l ON l.book=b.id "
            "JOIN series s ON s.id=l.series WHERE b.id=?", (book_id,)).fetchone()
        try:
            return bool(row) and row[0].lower() == series.strip().lower() and float(row[1]) != float(index)
        except (TypeError, ValueError):
            return False

    def remember(self, book_id, title, author_ids, langs):
        if self._dup is None:
            return
        author_map, aid_map, title_map, lang_map = self._dup
        title_map[book_id] = title
        lang_map[book_id] = list(langs)
        for aid in author_ids:
            aid_map[aid].add(book_id)

    def formats(self, book_id) -> Set[str]:
        if book_id not in self._formats:
            self._formats[book_id] = {r[0].upper() for r in self.conn.execute(
                "SELECT format FROM data WHERE book=?", (book_id,))}
        return self._formats[book_id]

    def add_format(self, book_id, fmt):
        self.formats(book_id).add(fmt)

    def book_path(self, book_id) -> Tuple[str, str, str]:
        if book_id in self.paths:
            return self.paths[book_id]
        path, title = self.conn.execute("SELECT path, title FROM books WHERE id=?", (book_id,)).fetchone()
        row = self.conn.execute(
            "SELECT a.name FROM books_authors_link l JOIN authors a ON a.id=l.author "
            "WHERE l.book=? ORDER BY l.id LIMIT 1", (book_id,)).fetchone()
        author = (row[0] if row else "Unknown").replace("|", ",")
        self.paths[book_id] = (path, title, author)
        return self.paths[book_id]

    def mark_dirty(self, book_id):
        if book_id not in self._dirty:
            self._dirty.add(book_id)
            self.conn.execute("INSERT OR IGNORE INTO metadata_dirtied(book) VALUES (?)", (book_id,))
