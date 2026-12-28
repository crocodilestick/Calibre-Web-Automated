# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Long-lived helper that writes to a calibre library through calibre's own Cache API.

Runs under calibre's Python (``calibre-debug -e calibre_helper.py <library>``), so it must
not import cps. cps.library.writer.CacheWriter starts it and talks to it with one JSON
object per line on stdin/stdout:

    {"id": 1, "op": "ping"}
    {"id": 2, "op": "add_books", "items": [...], "automerge": "ignore"}
    {"id": 3, "op": "copy_books", "source": "<another library>", "ids": [...], "below": 120}
    {"id": 4, "op": "quit"}

Every request gets one reply line: {"id": .., "ok": true, ...} or
{"id": .., "ok": false, "error": "..."}. Anything else the helper prints goes to stderr.

Why a helper: calibredb starts calibre for every call (about 2.5 s a book) and commits
about 26 times per book. Here the library is opened once and each batch is one
transaction. The caller (CacheWriter) holds the library lock around every request, so
calibredb and this helper never write at the same time.

The Cache keeps the whole library in memory. Other processes (the web app, calibredb)
also write metadata.db, so before each request the helper compares SQLite's
data_version and reloads the Cache when someone else committed; otherwise duplicate
detection and author/tag ids would be stale.
"""

import json
import os
import sys
import time
import traceback


def _log(msg):
    sys.stderr.write(f"[calibre-helper] {msg}\n")
    sys.stderr.flush()


class _NoPageCounts:
    """Stands in for calibre 9's MaintainPageCounts, which Cache starts on every open."""
    failure_log_path = ""

    def __init__(self, db):
        pass

    def start(self):
        pass

    def queue_scan(self, book_id=0):
        pass

    def shutdown(self):
        pass

    def wait_for_worker_shutdown(self, timeout=None):
        pass


def _no_page_count_thread():
    """calibre 9 counts pages of every added format in a background thread that writes
    through the same connection. During a batch import it collided with our transaction
    (apsw ThreadingViolationError) and slowed batches. Rows stay needs_scan=1, so the
    calibre desktop app counts them later if anyone opens the library there."""
    try:
        import calibre.db.cache as cache_module
    except ImportError:
        return
    if hasattr(cache_module, "MaintainPageCounts"):
        cache_module.MaintainPageCounts = _NoPageCounts


class Helper:
    def __init__(self, library_dir):
        _no_page_count_thread()
        from calibre.library import db

        self.library_dir = library_dir
        self.cache = db(library_dir).new_api
        self.conn = self.cache.backend.conn
        self.data_version = self._data_version()
        self._dup_data = None  # calibre's duplicate index, built on first use
        self.source = self.source_dir = None  # the other library copy_books reads

    def _data_version(self):
        return next(self.conn.cursor().execute("PRAGMA data_version"))[0]

    def _sync(self):
        # data_version changes when another connection commits; our own commits don't.
        current = self._data_version()
        if current != self.data_version:
            self._reload()
            return True
        return False

    def _reload(self):
        self.cache.reload_from_db()
        self._dup_data = None
        self.data_version = self._data_version()

    def _find_duplicates(self, mi):
        # Same rule as calibre's adder (authors superset, fuzzy title, language), but from an
        # index built once per load instead of a library search per book (20 ms+ each).
        from calibre.db.utils import find_identical_books
        if self._dup_data is None:
            self._dup_data = self.cache.data_for_find_identical_books()
        return sorted(find_identical_books(mi, self._dup_data))

    def _other_volume(self, book_id, mi):
        """Whether the book has another number in the same series, which calibre doesn't look at."""
        return ((self.cache.field_for("series", book_id) or "").lower() == mi.series.strip().lower()
                and self.cache.field_for("series_index", book_id) != mi.series_index)

    def _metadata(self, item):
        from calibre.ebooks.metadata.book.base import Metadata
        from calibre.utils.date import parse_date
        from calibre.utils.localization import canonicalize_lang

        from calibre.ebooks.metadata import string_to_authors
        # Split "A and B" here, as calibre's OPF reader does: create_book_entry computes
        # author_sort from these before set_metadata splits them.
        authors = [x for a in (item.get("authors") or []) if isinstance(a, str)
                   for x in string_to_authors(a)]
        # No title in the OPF: the file name, as calibre's own adder does.
        title = (item.get("title") or "").strip() or os.path.splitext(os.path.basename(item["path"]))[0]
        mi = Metadata(title or "Unknown", authors or ["Unknown"])
        mi.tags = [t for t in (item.get("tags") or []) if isinstance(t, str) and t.strip()]
        if item.get("series"):
            mi.series = item["series"]
            if item.get("series_index") is not None:
                mi.series_index = float(item["series_index"])
        if item.get("publisher"):
            mi.publisher = item["publisher"]
        if item.get("pubdate"):
            mi.pubdate = parse_date(item["pubdate"], assume_utc=True)
        langs = []
        for lang in item.get("languages") or []:
            code = canonicalize_lang(lang) if isinstance(lang, str) else None
            if code and code not in langs:
                langs.append(code)
        mi.languages = langs
        identifiers = {str(k): str(v) for k, v in (item.get("identifiers") or {}).items() if v}
        if identifiers:
            mi.set_identifiers(identifiers)
        if item.get("comments"):
            mi.comments = item["comments"]
        cover_path = item.get("cover_path")
        if cover_path:
            with open(cover_path, "rb") as f:
                data = f.read()
            ext = os.path.splitext(cover_path)[1].lstrip(".").lower() or "jpeg"
            mi.cover_data = (ext, data)
        return mi

    def _add_one(self, item, automerge, stamp_now=True):
        fmt = (item.get("fmt") or os.path.splitext(item["path"])[1].lstrip(".")).upper()
        path = item["path"]
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        mi = self._metadata(item)
        if automerge != "new_record":
            matches = self._find_duplicates(mi)
            if mi.series and item.get("series_index") is not None:
                matches = [b for b in matches if not self._other_volume(b, mi)]
            if matches:
                target = matches[0]
                if automerge == "overwrite" or fmt not in (self.cache.formats(target) or ()):
                    self.cache.add_format(target, fmt, path, replace=True, run_hooks=False)
                    if stamp_now:
                        # A re-imported book counts as just added ("Recently Added").
                        from calibre.utils.date import utcnow
                        self.cache.set_field("timestamp", {target: utcnow()})
                    return {"book_id": target, "merged": True}
                return {"book_id": target, "duplicate": True}
        # mi.timestamp stays unset, so calibre stamps the new record with now (UTC), never
        # the file's own dates.
        book_id = self.cache.create_book_entry(mi, apply_import_tags=False)
        self.cache.add_format(book_id, fmt, path, run_hooks=False)
        if self._dup_data is not None:
            self.cache.update_data_for_find_identical_books(book_id, self._dup_data)
        return {"book_id": book_id}

    def add_books(self, items, automerge="ignore", stamp_now=True):
        if automerge not in ("ignore", "overwrite", "new_record"):
            raise ValueError(f"automerge must be ignore, overwrite or new_record, not {automerge!r}")
        return self._together(lambda item: self._add_one(item, automerge, stamp_now), items)

    def _together(self, call, items):
        """call(item) for each item in one transaction. An item that fails is undone alone."""
        reloaded = self._sync()
        # Hold calibre's own write lock across the whole transaction: Cache's API methods
        # take it per call, and anything else in this process that writes through the Cache
        # between our calls would otherwise run on this connection mid-transaction (apsw
        # ThreadingViolationError). The lock is re-entrant for its owner.
        with self.cache.write_lock:
            return self._together_locked(call, items, reloaded)

    def _together_locked(self, call, items, reloaded):
        results = []
        dirty = False
        self.conn.cursor().execute("BEGIN IMMEDIATE")
        try:
            for n, item in enumerate(items):
                sp = f"item{n}"
                changes, began = self.conn.totalchanges(), time.time() - 0.1   # file times lag the clock a little
                last_id = self._one("SELECT COALESCE(MAX(id), 0) FROM books")
                self.conn.cursor().execute(f"SAVEPOINT {sp}")
                try:
                    results.append(call(item))
                    self.conn.cursor().execute(f"RELEASE {sp}")
                except Exception as exc:
                    folder = self._one("SELECT path FROM books WHERE id > ?", last_id)
                    self.conn.cursor().execute(f"ROLLBACK TO {sp}")
                    self.conn.cursor().execute(f"RELEASE {sp}")
                    self._remove_new_files(folder, began)
                    dirty = True  # the Cache may hold half of this item in memory
                    if self.conn.totalchanges() != changes:
                        # It remembers an author the rollback removed: the next book by them would fail too.
                        self._reload()
                    results.append({"error": f"{type(exc).__name__}: {exc}"})
            self.conn.cursor().execute("COMMIT")
        except BaseException:
            try:
                self.conn.cursor().execute("ROLLBACK")
            finally:
                self._reload()
            raise
        if dirty:
            self._reload()
        self.data_version = self._data_version()
        return {"results": results, "reloaded": reloaded}

    def _one(self, sql, *args):
        row = next(self.conn.cursor().execute(sql, args), None)
        return row[0] if row else None

    def _remove_new_files(self, folder, began):
        """Remove what a book that failed left in its folder, never a file that was there before."""
        if not folder:
            return
        folder = os.path.join(self.library_dir, *folder.split("/"))
        try:
            for entry in list(os.scandir(folder)):
                if entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_ctime >= began:
                    os.remove(entry.path)
            os.rmdir(folder)
            os.rmdir(os.path.dirname(folder))
        except OSError:
            pass  # not there, or something else is in it

    # -- copying books from another library ------------------------------------------------
    def _open_source(self, folder):
        """folder is scripts/library_merge.py's stand-in: calibre writes into a library it opens."""
        if self.source_dir == folder:
            return
        from calibre.library import db
        if self.source is not None:
            self.source.close()
        # The override names CWA's own metadata.db in a split library.
        override = os.environ.pop("CALIBRE_OVERRIDE_DATABASE_PATH", None)
        try:
            self.source, self.source_dir = db(folder).new_api, folder
        finally:
            if override is not None:
                os.environ["CALIBRE_OVERRIDE_DATABASE_PATH"] = override

    def copy_columns(self, source):
        """Create the custom columns this library doesn't have. Returns their names."""
        from calibre.library import db
        self._open_source(source)
        self._sync()
        ours, made = self.cache.field_metadata.custom_field_metadata(), []
        for key, meta in self.source.field_metadata.custom_field_metadata().items():
            if key not in ours and meta["datatype"]:
                self.cache.create_custom_column(meta["label"], meta["name"], meta["datatype"], bool(meta["is_multiple"]),
                                                editable=meta.get("is_editable", True), display=meta["display"])
                made.append(meta["name"])
        if made:  # calibre reads the columns when it opens a library
            self.cache.close()
            self.cache = db(self.library_dir).new_api
            self.conn = self.cache.backend.conn
            self.data_version = self._data_version()
            self._dup_data = None
        return {"columns": made}

    def copy_books(self, source, ids, below, keep_both=False):
        """Copy books with everything calibre knows about them. One that is here already gets the
        formats it lacks: the same uuid, or with keep_both off the same author and title among the
        books with an id up to ``below`` that aren't themselves from the other library (so two alike
        there stay two, also when a stopped merge had copied only the first)."""
        self._open_source(source)
        return self._together(lambda book_id: self._copy_one(book_id, below, keep_both), ids)

    def _copy_one(self, book_id, below, keep_both):
        from calibre.db.copy_to_library import copy_one_book

        theirs = self.source
        if not theirs.has_id(book_id):
            raise LookupError("the book is gone")
        listed = theirs.formats(book_id, verify_formats=False)
        files = {fmt.upper(): path for fmt in listed for path in [theirs.format_abspath(book_id, fmt)] if path}
        if listed and not files:
            raise FileNotFoundError("its files are missing")
        lost = {"lost": sorted(set(listed) - set(files))} if len(files) < len(listed) else {}
        here = self.cache.lookup_by_uuid(theirs.field_for("uuid", book_id))
        if not here and not keep_both:
            mi = theirs.get_metadata(book_id)
            here = next((b for b in self._find_duplicates(mi) if b <= below
                         and not theirs.lookup_by_uuid(self.cache.field_for("uuid", b))
                         and not (mi.series and self._other_volume(b, mi))), None)
        if here:
            new = sorted(set(files) - {fmt.upper() for fmt in self.cache.formats(here)})
            for fmt in new:  # replace: calibre still lists a format whose file is lost, and would leave it lost
                self.cache.add_format(here, fmt, files[fmt], replace=True, run_hooks=False)
            return {"book_id": here, "existing": True, "formats": new, **lost, **self._cover(book_id, here)}
        copied = copy_one_book(book_id, theirs, self.cache, preserve_uuid=True)
        if self._dup_data is not None:
            self.cache.update_data_for_find_identical_books(copied["new_book_id"], self._dup_data)
        return {"book_id": copied["new_book_id"], **lost, **self._cover(book_id, copied["new_book_id"])}

    def _cover(self, book_id, here):
        """Give the book the other library's cover when it has none. calibre only prints why a cover
        can't be stored, so look whether it is there: {"no_cover": True} when it isn't."""
        if self.cache.field_for("cover", here) or not self.source.field_for("cover", book_id):
            return {}
        data = self.source.cover(book_id)
        if data:
            try:
                self.cache.set_cover({here: data})
            except Exception as e:  # not an image: the book is worth more than its cover
                _log(f"cover of book {book_id}: {type(e).__name__}: {e}")
        return {} if data and self._cover_stored(here) else {"no_cover": True}

    def _cover_stored(self, book_id):
        return bool(self.cache.field_for("cover", book_id) and self.cache.cover(book_id))

    def close(self):
        for cache in (self.source, self.cache):
            try:
                if cache is not None:
                    cache.close()
            except Exception:
                pass


def main(argv):
    if len(argv) < 2:
        _log("usage: calibre-debug -e calibre_helper.py <library_dir>")
        return 2
    out = sys.stdout
    sys.stdout = sys.stderr  # calibre prints; keep the protocol channel clean
    _log(f"opening {argv[1]} (pid {os.getpid()}, HOME={os.environ.get('HOME')})")
    import faulthandler
    # If opening the library hangs, the caller's start deadline kills us; leave a stack
    # trace in the log first so the hang can be diagnosed.
    faulthandler.dump_traceback_later(30, repeat=True, file=sys.stderr)
    try:
        helper = Helper(argv[1])
    finally:
        faulthandler.cancel_dump_traceback_later()
    out.write(json.dumps({"id": 0, "ok": True, "ready": True, "pid": os.getpid()}) + "\n")
    out.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            op = req.get("op")
            if op == "ping":
                reply = {"pong": True}
            elif op == "add_books":
                reply = helper.add_books(req.get("items") or [], req.get("automerge") or "ignore",
                                         bool(req.get("stamp_now", True)))
            elif op == "copy_columns":
                reply = helper.copy_columns(req["source"])
            elif op == "copy_books":
                reply = helper.copy_books(req["source"], req["ids"], req["below"], bool(req.get("keep_both")))
            elif op == "quit":
                out.write(json.dumps({"id": req_id, "ok": True}) + "\n")
                out.flush()
                break
            else:
                raise ValueError(f"unknown op {op!r}")
            reply.update({"id": req_id, "ok": True})
        except Exception as exc:
            _log(traceback.format_exc())
            reply = {"id": req_id, "ok": False, "error": f"{type(exc).__name__}: {exc}",
                     "busy": "locked" in str(exc).lower() or "busy" in str(exc).lower()}
        out.write(json.dumps(reply) + "\n")
        out.flush()
    helper.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
