# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Page counting for calibre 9 libraries: cps/library/page_counter.py and the worker
job scripts/cwa_page_count_jobs.py. A fake calibre-debug speaks the helper protocol, so
no calibre is needed."""

import contextlib
import importlib.util
import shutil
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
EMPTY_DB = ROOT / "empty_library" / "metadata.db"

spec = importlib.util.spec_from_file_location("page_counter_t", ROOT / "cps" / "library" / "page_counter.py")
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)

# Pages = file size in bytes / 100; a file whose name has "drm" is locked, "bad" fails.
FAKE_HELPER = r'''#!{python}
import json, os, sys
print(json.dumps({{"ready": True, "algorithm": 4, "formats": ["PDF", "EPUB", "AZW3", "MOBI"]}}), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req.get("op") == "quit":
        break
    p = req["path"]
    if "drm" in p:
        print(json.dumps({{"id": req["id"], "error": "locked", "drm": True}}), flush=True)
    elif "bad" in p or not os.path.exists(p):
        print(json.dumps({{"id": req["id"], "error": "boom", "drm": False}}), flush=True)
    else:
        print(json.dumps({{"id": req["id"], "pages": os.path.getsize(p) // 100}}), flush=True)
'''


@pytest.fixture
def fake_debug(tmp_path):
    exe = tmp_path / "calibre-debug"
    exe.write_text(FAKE_HELPER.format(python=sys.executable))
    exe.chmod(0o755)
    return str(exe)


def _library(tmp_path, books):
    """books: {id: (pages, algorithm, needs_scan, {FMT: (name, size)})}"""
    lib = tmp_path / "lib"
    lib.mkdir()
    db = lib / "metadata.db"
    shutil.copy(EMPTY_DB, db)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE books_pages_link (book INTEGER PRIMARY KEY, pages INTEGER DEFAULT 0 NOT NULL, "
                "algorithm INTEGER DEFAULT 0 NOT NULL, format TEXT DEFAULT '' NOT NULL, "
                "format_size INTEGER DEFAULT 0 NOT NULL, timestamp TIMESTAMP, needs_scan INTEGER NOT NULL DEFAULT 0)")
    con.create_function("title_sort", 1, lambda t: t)
    con.create_function("uuid4", 0, lambda: "u")
    for book_id, (pages, algo, scan, files) in books.items():
        path = f"A/B{book_id} ({book_id})"
        con.execute("INSERT INTO books (id, title, path) VALUES (?, ?, ?)", (book_id, f"B{book_id}", path))
        con.execute("INSERT INTO books_pages_link (book, pages, algorithm, needs_scan) VALUES (?, ?, ?, ?)",
                    (book_id, pages, algo, scan))
        (lib / path).mkdir(parents=True)
        for fmt, (name, size) in files.items():
            con.execute("INSERT INTO data (book, format, uncompressed_size, name) VALUES (?, ?, ?, ?)",
                        (book_id, fmt, size, name))
            (lib / path / f"{name}.{fmt.lower()}").write_bytes(b"x" * size)
    con.commit()
    con.close()
    return lib, db


def _rows(db):
    con = sqlite3.connect(db)
    try:
        return {r[0]: r[1:] for r in con.execute(
            "SELECT book, pages, algorithm, format, format_size, needs_scan FROM books_pages_link")}
    finally:
        con.close()


def test_counts_waiting_and_interrupted_books_once(tmp_path, fake_debug):
    lib, db = _library(tmp_path, {
        1: (0, 0, 1, {"EPUB": ("one", 31_200)}),                       # waiting
        2: (-2, 0, 0, {"EPUB": ("two", 5_000), "PDF": ("two", 8_800)}),  # interrupted count: retried, PDF first
        3: (412, 4, 0, {"EPUB": ("three", 100)}),                      # counted: left alone
        4: (-2, 4, 0, {"EPUB": ("four", 100)}),                        # our own failure: not retried
        5: (0, 0, 0, {}),                                              # never scanned, no formats
        6: (0, 0, 1, {"EPUB": ("drm", 900)}),                          # DRM
        7: (0, 0, 1, {"AZW3": ("bad", 900), "MOBI": ("seven", 2_000)}),  # first format fails, next counts
        8: (0, 0, 1, {"EPUB": ("bad", 900)}),                          # fails everywhere
    })
    assert pc.pending_count(db) == 6
    stats = pc.count_pending(lib, db, calibre_debug=fake_debug, lock=contextlib.nullcontext, batch=2)
    assert stats["counted"] == 3 and stats["failed"] == 2 and stats["no_format"] == 1 and stats["saved"] == 6
    rows = _rows(db)
    assert rows[1] == (312, 4, "EPUB", 31_200, 0)
    assert rows[2] == (88, 4, "PDF", 8_800, 0)
    assert rows[3] == (412, 4, "", 0, 0)
    assert rows[4] == (-2, 4, "", 0, 0)
    assert rows[5][:2] == (-1, 4)
    assert rows[6][:3] == (-3, 4, "EPUB")
    assert rows[7] == (20, 4, "MOBI", 2_000, 0)
    assert rows[8][:3] == (-2, 4, "EPUB")
    assert pc.pending_count(db) == 0


def test_stops_at_deadline_and_keeps_what_it_counted(tmp_path, fake_debug):
    lib, db = _library(tmp_path, {i: (0, 0, 1, {"EPUB": (f"b{i}", 1000)}) for i in range(1, 6)})
    calls = []
    stats = pc.count_pending(lib, db, calibre_debug=fake_debug, lock=contextlib.nullcontext,
                             should_stop=lambda: len(calls) >= 2,
                             progress=lambda done, total: calls.append(done))
    assert stats.get("stopped") and stats["saved"] == 2
    assert pc.pending_count(db) == 3
    # Newest first, as calibre does.
    assert _rows(db)[5][0] == 10 and _rows(db)[4][0] == 10


def test_writes_hold_the_library_lock(tmp_path, fake_debug):
    lib, db = _library(tmp_path, {1: (0, 0, 1, {"EPUB": ("a", 500)})})
    held = []

    @contextlib.contextmanager
    def lock():
        held.append("in")
        yield
        held.append("out")

    pc.count_pending(lib, db, calibre_debug=fake_debug, lock=lock)
    assert held == ["in", "out"]


def test_deleted_book_is_skipped(tmp_path):
    lib, db = _library(tmp_path, {1: (0, 0, 1, {})})
    con = sqlite3.connect(db)
    con.execute("DELETE FROM books WHERE id = 1")
    con.commit()
    con.close()
    assert pc.save_results(db, [(1, 10, 4, "EPUB", 1)]) == 0


def test_older_library_has_nothing_to_do(tmp_path):
    lib = tmp_path / "old"
    lib.mkdir()
    shutil.copy(EMPTY_DB, lib / "metadata.db")
    assert pc.pending_count(lib / "metadata.db") == 0
    assert pc.count_pending(lib, lib / "metadata.db", calibre_debug="/nonexistent",
                            lock=contextlib.nullcontext)["pending"] == 0


def test_helper_that_will_not_start(tmp_path):
    lib, db = _library(tmp_path, {1: (0, 0, 1, {"EPUB": ("a", 500)})})
    exe = tmp_path / "dead-debug"
    exe.write_text("#!/bin/sh\nexit 3\n")
    exe.chmod(0o755)
    with pytest.raises(pc.HelperError):
        pc.count_pending(lib, db, calibre_debug=str(exe), lock=contextlib.nullcontext)
    assert pc.pending_count(db) == 1


def test_worker_job(tmp_path, fake_debug, monkeypatch):
    for p in (ROOT / "scripts",):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    import cwa_page_count_jobs as jobs
    lib, db = _library(tmp_path, {1: (0, 0, 1, {"EPUB": ("a", 700)})})
    writer = SimpleNamespace(env={}, calibredb=str(Path(fake_debug).with_name("calibredb")),
                             exclusive=contextlib.nullcontext)
    monkeypatch.setattr(jobs, "_library", lambda: (str(lib), db, writer))
    ctx = SimpleNamespace(progress=lambda *a, **k: None, check_cancelled=lambda: None)
    stats = jobs.page_count(ctx, {})
    assert stats["counted"] == 1 and _rows(db)[1][0] == 7


def test_helper_runs_at_lowest_priority(monkeypatch):
    monkeypatch.setattr(pc.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert pc.low_priority(["calibre-debug", "-e", "x"]) == [
        "nice", "-n", "19", "ionice", "-c", "3", "calibre-debug", "-e", "x"]
    monkeypatch.setattr(pc.shutil, "which", lambda name: None)
    assert pc.low_priority(["calibre-debug"]) == ["calibre-debug"]
