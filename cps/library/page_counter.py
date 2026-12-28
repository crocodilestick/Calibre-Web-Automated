# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Fills calibre 9's page counts (books_pages_link) for books CWA added.

calibre counts pages in a background thread of whichever process has the library open.
CWA only ever opens it in short-lived calibredb runs or in an import helper that turns
the thread off, so books are left waiting (needs_scan=1) or, when calibredb exits in the
middle of a count, stored as failed (-2) and never retried. This counts them in a
calibre helper that lives for the whole run (page_count_helper.py) and writes each
result the way calibre's Cache.set_pages does, so calibre desktop keeps the counts.

Books it picks: waiting (needs_scan=1), never counted (pages=0), and failures calibre
stored without a format (algorithm 0), which is what an interrupted count leaves. Its
own failures carry the format it tried and calibre's algorithm number, so each book
is retried at most once.

Standalone: imported by the worker (scripts/) by file path, so it must not import cps.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, ContextManager, Dict, Iterator, List, Optional, Sequence, Tuple

HELPER_SCRIPT = Path(__file__).with_name("page_count_helper.py")
HELPER_START_TIMEOUT = 120.0

# calibre's codes in books_pages_link.pages
NO_COUNTABLE_FORMATS, COUNT_FAILED, DRMED_FORMATS = -1, -2, -3

PENDING_WHERE = "(p.needs_scan = 1 OR p.pages = 0 OR (p.pages = -2 AND p.algorithm = 0))"


def has_pages_table(con: sqlite3.Connection) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'books_pages_link'").fetchone() is not None


def _connect(db_path: os.PathLike | str, readonly: bool = True) -> sqlite3.Connection:
    uri = f"file:{Path(db_path).as_posix()}{'?mode=ro' if readonly else ''}"
    return sqlite3.connect(uri, uri=True, timeout=30)


def pending_count(db_path: os.PathLike | str) -> int:
    """Books waiting for a count; 0 on a library that predates calibre 9."""
    try:
        with contextlib.closing(_connect(db_path)) as con:
            if not has_pages_table(con):
                return 0
            return con.execute(f"SELECT COUNT(*) FROM books_pages_link p JOIN books b ON b.id = p.book "
                               f"WHERE {PENDING_WHERE}").fetchone()[0]
    except sqlite3.Error:
        return 0


def pending_books(db_path: os.PathLike | str, library_dir: os.PathLike | str, limit: int,
                  after: Optional[int] = None) -> List[Tuple[int, Dict[str, Path]]]:
    """Newest first: (book_id, {FORMAT: file path}). `after` continues below that id."""
    library_dir = Path(library_dir)
    with contextlib.closing(_connect(db_path)) as con:
        if not has_pages_table(con):
            return []
        where = PENDING_WHERE + (" AND b.id < ?" if after is not None else "")
        args: list = [after] if after is not None else []
        rows = con.execute(f"SELECT b.id, b.path FROM books_pages_link p JOIN books b ON b.id = p.book "
                           f"WHERE {where} ORDER BY b.id DESC LIMIT ?", (*args, int(limit))).fetchall()
        out = []
        for book_id, book_path in rows:
            files = {}
            for fmt, name in con.execute("SELECT format, name FROM data WHERE book = ?", (book_id,)):
                fmt = (fmt or "").upper()
                if fmt and name:
                    files[fmt] = library_dir / book_path / f"{name}.{fmt.lower()}"
            out.append((book_id, files))
        return out


def _now() -> str:
    # The text calibre's sqlite_datetime() writes.
    return datetime.now(timezone.utc).isoformat(sep=" ")


def save_results(db_path: os.PathLike | str, results: Sequence[Tuple[int, int, int, str, int]]) -> int:
    """Write (book, pages, algorithm, format, format_size) rows; deleted books are skipped."""
    if not results:
        return 0
    now = _now()
    with contextlib.closing(_connect(db_path, readonly=False)) as con:
        with con:
            cur = con.executemany(
                "UPDATE books_pages_link SET pages = ?, algorithm = ?, format = ?, format_size = ?, "
                "timestamp = ?, needs_scan = 0 WHERE book = ? AND EXISTS (SELECT 1 FROM books WHERE id = ?)",
                [(pages, algo, fmt, size, now, book, book) for book, pages, algo, fmt, size in results])
            return cur.rowcount


class HelperError(RuntimeError):
    pass


def low_priority(cmd: List[str]) -> List[str]:
    """Run cmd at the lowest CPU and disk priority, so counting never competes with the web
    app or an import; calibre's counting worker inherits it."""
    prefix: List[str] = []
    if shutil.which("nice"):
        prefix += ["nice", "-n", "19"]
    if shutil.which("ionice"):
        prefix += ["ionice", "-c", "3"]
    return prefix + cmd


class _Helper:
    """The calibre-debug process running page_count_helper.py."""

    def __init__(self, calibre_debug: str, env: Optional[dict] = None):
        self.proc = subprocess.Popen(
            low_priority([calibre_debug, "-e", str(HELPER_SCRIPT)]), env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace", bufsize=1, start_new_session=True)
        self._next = 0
        ready = self._read(HELPER_START_TIMEOUT)
        if not ready.get("ready"):
            self.close()
            raise HelperError(f"page count helper did not start: {ready}")
        self.algorithm = int(ready.get("algorithm") or 0)
        self.order = [str(f).upper() for f in ready.get("formats") or []]

    def _read(self, timeout: float) -> dict:
        result: dict = {}

        def read():
            line = self.proc.stdout.readline()
            if line:
                with contextlib.suppress(ValueError):
                    result.update(json.loads(line))

        t = threading.Thread(target=read, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            self.close()
            raise HelperError(f"page count helper gave no answer in {timeout:g}s")
        if not result:
            code = self.proc.poll()
            self.close()
            raise HelperError(f"page count helper stopped (exit {code})")
        return result

    def count(self, path: Path) -> dict:
        self._next += 1
        self.proc.stdin.write(json.dumps({"id": self._next, "path": str(path)}) + "\n")
        self.proc.stdin.flush()
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        # The helper enforces calibre's own per-file limit; this only catches a hung helper.
        return self._read(180 + 20 * size / 1_048_576)

    def close(self) -> None:
        proc = self.proc
        if proc.poll() is None:
            with contextlib.suppress(OSError, ValueError):
                proc.stdin.write('{"op": "quit"}\n')
                proc.stdin.flush()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, 9)
                proc.wait()
        for stream in (proc.stdin, proc.stdout):
            with contextlib.suppress(OSError, ValueError):
                stream.close()


def count_one(helper: _Helper, files: Dict[str, Path]) -> Tuple[int, int, str, int]:
    """(pages, algorithm, format, format_size) for one book, trying formats in calibre's order."""
    rank = {f: i for i, f in enumerate(helper.order)}
    fmts = sorted((f for f in files if f in rank), key=rank.__getitem__)
    if not fmts:
        return NO_COUNTABLE_FORMATS, helper.algorithm, "", 0
    drm = False
    for fmt in fmts:
        path = files[fmt]
        try:
            size = path.stat().st_size
        except OSError:
            continue
        reply = helper.count(path)
        pages = reply.get("pages")
        if isinstance(pages, int) and pages > 0:
            return pages, helper.algorithm, fmt, size
        drm = drm or bool(reply.get("drm"))
    return (DRMED_FORMATS if drm else COUNT_FAILED), helper.algorithm, fmts[0], 0


def count_pending(library_dir: os.PathLike | str, db_path: os.PathLike | str, *, calibre_debug: str,
                  lock: Callable[[], ContextManager], env: Optional[dict] = None,
                  max_books: int = 500, deadline: Optional[float] = None,
                  should_stop: Callable[[], bool] = lambda: False,
                  progress: Callable[[int, int], None] = lambda done, total: None,
                  batch: int = 25) -> dict:
    """Count up to max_books waiting books, newest first; results are written every `batch`
    books under `lock` (the library write lock). Returns a summary."""
    total = min(pending_count(db_path), max_books)
    stats = {"counted": 0, "failed": 0, "no_format": 0, "saved": 0, "pending": total}
    if not total:
        return stats
    helper = _Helper(calibre_debug, env)
    done, after, buffer = 0, None, []

    def flush():
        if buffer:
            with lock():
                stats["saved"] += save_results(db_path, buffer)
            buffer.clear()

    try:
        while done < total:
            books = pending_books(db_path, library_dir, min(batch, total - done), after)
            if not books:
                break
            for book_id, files in books:
                if should_stop() or (deadline is not None and time.monotonic() >= deadline):
                    flush()
                    stats["stopped"] = True
                    return stats
                pages, algo, fmt, size = count_one(helper, files)
                buffer.append((book_id, pages, algo, fmt, size))
                key = "counted" if pages > 0 else "no_format" if pages == NO_COUNTABLE_FORMATS else "failed"
                stats[key] += 1
                done += 1
                after = book_id
                progress(done, total)
            flush()
    finally:
        helper.close()
    return stats
