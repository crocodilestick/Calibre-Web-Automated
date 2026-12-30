# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Skip repeat imports of the exact same file ("Prevent exact duplicate imports").

Ingest hashes each incoming file (SHA-256) before it converts it or the metadata
enforcer rewrites it, and remembers which book it became. When the same bytes
arrive again and that book still has that format, the upload is set aside in
processed_books/duplicates/ instead of becoming another book. Metadata matching
misses these when a file has little or no metadata.

A record only counts while its book exists with the same uuid and the format it
was stored as, in the same library, so a deleted book or format, or a different
library at the same path, lets the file import again. Explicit format additions
(add_format) are never checked.

Stdlib only plus cwa_paths and library_books: used by ingest_processor.py and by the batch path in
the job worker.
"""

import hashlib
import os
import shutil
import sqlite3
import uuid
from typing import Iterable, Optional

import library_books
from cwa_paths import paths

SETTING = "prevent_exact_duplicate_imports"


def enabled(settings) -> bool:
    """The setting, and always where there are several libraries: the same file for two of them
    is one book that is in both."""
    try:
        if int(settings.get(SETTING) or 0):
            return True
    except (TypeError, ValueError):
        pass
    return library_books.several(paths.app_db_path())


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _library(metadata_db: str):
    return sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=10)


def _cwa():
    return sqlite3.connect(paths.cwa_db_path(), timeout=10)


def library_uuid(con) -> str:
    try:
        row = con.execute("SELECT uuid FROM library_id LIMIT 1").fetchone()
    except sqlite3.Error:
        row = None
    return row[0] if row and row[0] else ""


def known_book(sha256: str, metadata_db: str) -> Optional[int]:
    """The book this exact file already became, if that book still has the format; else None.

    Any error reading either database means "not known": the file imports as usual.
    """
    try:
        with _cwa() as cwa:
            rows = cwa.execute("SELECT library_uuid, book_id, book_uuid, format FROM cwa_original_uploads "
                               "WHERE original_sha256 = ?", (sha256,)).fetchall()
        if not rows:
            return None
        lib = _library(metadata_db)
        try:
            lib_uuid = library_uuid(lib)
            for row_lib, book_id, book_uuid, fmt in rows:
                if row_lib != lib_uuid:
                    continue
                hit = lib.execute("SELECT 1 FROM books b JOIN data d ON d.book = b.id "
                                  "WHERE b.id = ? AND b.uuid = ? AND d.format = ?",
                                  (book_id, book_uuid, fmt)).fetchone()
                if hit:
                    return int(book_id)
        finally:
            lib.close()
    except (sqlite3.Error, OSError) as e:
        print(f"[original-uploads] could not check for a repeat import: {e}", flush=True)
    return None


def record(sha256: str, size: int, book_ids: Iterable[int], book_format: str, filename: str,
           metadata_db: str) -> int:
    """Remember that this file became book_ids, stored as book_format. Returns rows written."""
    book_ids = [int(b) for b in book_ids]
    if not book_ids:
        return 0
    written = 0
    try:
        lib = _library(metadata_db)
        try:
            lib_uuid = library_uuid(lib)
            targets = []
            for book_id in book_ids:
                row = lib.execute("SELECT uuid FROM books WHERE id = ?", (book_id,)).fetchone()
                if row and row[0]:
                    targets.append((book_id, row[0]))
        finally:
            lib.close()
        with _cwa() as cwa:
            for book_id, book_uuid in targets:
                cwa.execute("INSERT OR REPLACE INTO cwa_original_uploads"
                            "(library_uuid, book_id, book_uuid, format, original_sha256, original_size, filename) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (lib_uuid, book_id, book_uuid, book_format.upper(), sha256, int(size), filename))
                written += 1
    except (sqlite3.Error, OSError) as e:
        print(f"[original-uploads] could not record the file's hash: {e}", flush=True)
    return written


def record_many(entries: Iterable[tuple], metadata_db: str) -> int:
    """record() for a whole batch in one read of metadata.db and one cwa.db
    transaction. entries: (sha256 or "", size, book_id, book_format, filename)."""
    entries = [(sha or "", int(size), int(book_id), fmt, name) for sha, size, book_id, fmt, name in entries]
    if not entries:
        return 0
    try:
        lib = _library(metadata_db)
        try:
            lib_uuid = library_uuid(lib)
            ids = sorted({e[2] for e in entries})
            uuids = {}
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                marks = ",".join("?" * len(chunk))
                uuids.update(lib.execute(f"SELECT id, uuid FROM books WHERE id IN ({marks})", chunk).fetchall())
        finally:
            lib.close()
        rows = [(lib_uuid, book_id, uuids[book_id], fmt.upper(), sha, size, name)
                for sha, size, book_id, fmt, name in entries if uuids.get(book_id)]
        with _cwa() as cwa:
            cwa.executemany("INSERT OR REPLACE INTO cwa_original_uploads"
                            "(library_uuid, book_id, book_uuid, format, original_sha256, original_size, filename) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return len(rows)
    except (sqlite3.Error, OSError) as e:
        print(f"[original-uploads] could not record imported files: {e}", flush=True)
        return 0


def quarantine(path: str) -> Optional[str]:
    """Copy a skipped upload to processed_books/duplicates/<random>/ so it can be recovered."""
    try:
        dest = paths.processed_books_dir("duplicates", uuid.uuid4().hex)
        os.makedirs(dest, exist_ok=True)
        copy = shutil.copy2(path, os.path.join(dest, os.path.basename(path)))
        with open(copy, "rb") as f:
            os.fsync(f.fileno())    # soon the only one
        return copy
    except OSError as e:
        print(f"[original-uploads] could not keep a copy of {path}: {e}", flush=True)
        return None
