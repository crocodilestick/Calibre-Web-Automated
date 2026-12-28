# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""CacheWriter: batched adds through a long-lived calibre helper.

The protocol tests use a stand-in helper (plain Python) so they run without calibre; the
end-to-end tests run the real helper under calibre-debug and are skipped when calibre is
not installed.
"""

import os
import shutil
import sqlite3
import sys
import textwrap
import time

import pytest

from cps.library import writer as w

pytestmark = pytest.mark.unit


def _fake_calibre_debug(tmp_path, body):
    """An executable that stands in for `calibre-debug -e helper.py <lib>`."""
    script = tmp_path / "calibre-debug"
    script.write_text("#!" + sys.executable + "\n" + textwrap.dedent(body))
    script.chmod(0o755)
    return str(script)


ECHO_HELPER = """
import json, sys, time, os
print(json.dumps({"id": 0, "ok": True, "ready": True}), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req["op"] == "quit":
        print(json.dumps({"id": req["id"], "ok": True}), flush=True); break
    items = req.get("items") or []
    if any(i.get("title") == "hang" for i in items):
        time.sleep(60)
    if any(i.get("title") == "crash" for i in items):
        os._exit(3)
    print(json.dumps({"id": req["id"], "ok": True, "pid": os.getpid(),
                      "results": [{"book_id": n + 1} for n, _ in enumerate(items)]}), flush=True)
"""


@pytest.fixture
def fake(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    cw = w.CacheWriter(lib, calibre_debug=_fake_calibre_debug(tmp_path, ECHO_HELPER),
                       lock_dir=tmp_path)
    yield cw
    cw.close()


def test_results_line_up_with_items_across_batches(fake, monkeypatch):
    monkeypatch.setattr(w, "BATCH_MAX", 7)
    items = [{"path": f"/x/{n}.epub", "title": str(n)} for n in range(20)]
    results = fake.add_books(items)
    assert len(results) == 20 and all("book_id" in r for r in results)


def test_one_helper_serves_many_requests(fake):
    fake.add_books([{"path": "/x/a.epub", "title": "a"}])
    pid = fake._proc.pid
    fake.add_books([{"path": "/x/b.epub", "title": "b"}])
    assert fake._proc.pid == pid


def test_deadline_kills_the_helper_and_the_next_call_recovers(fake):
    with pytest.raises(w.WriterError) as err:
        fake.add_books([{"path": "/x/h.epub", "title": "hang"}], timeout=1)
    assert err.value.timed_out and err.value.retryable
    assert fake._proc is None
    assert fake.add_books([{"path": "/x/ok.epub", "title": "ok"}])[0]["book_id"] == 1


def test_a_crashed_helper_is_retryable_and_replaced(fake):
    with pytest.raises(w.WriterError) as err:
        fake.add_books([{"path": "/x/c.epub", "title": "crash"}], timeout=10)
    assert err.value.busy and err.value.retryable
    assert fake.add_books([{"path": "/x/ok.epub", "title": "ok"}])[0]["book_id"] == 1


def test_helper_is_recycled_after_max_requests(fake, monkeypatch):
    monkeypatch.setattr(w, "HELPER_MAX_REQUESTS", 2)
    pids = set()
    for n in range(5):
        fake.add_books([{"path": f"/x/{n}.epub", "title": str(n)}])
        pids.add(fake._proc.pid)
    assert len(pids) >= 2


def test_get_writer_picks_cache_by_env(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "_writers", {})
    monkeypatch.setenv("CWA_LIBRARY_WRITER", "cache")
    assert isinstance(w.get_writer(tmp_path / "a"), w.CacheWriter)
    monkeypatch.delenv("CWA_LIBRARY_WRITER")
    got = w.get_writer(tmp_path / "b")
    assert type(got) is w.CalibredbWriter


# -- real calibre ---------------------------------------------------------------------------
calibre = pytest.mark.skipif(not shutil.which("calibre-debug"), reason="calibre not installed")


@pytest.fixture
def real(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    books = tmp_path / "books"
    books.mkdir()
    for name in ("a", "b", "c"):
        (books / f"{name}.epub").write_bytes(b"PK not really an epub " + name.encode())
    cw = w.CacheWriter(lib, lock_dir=tmp_path)
    yield cw, lib, books
    cw.close()


def _rows(lib, sql):
    con = sqlite3.connect(lib / "metadata.db")
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


@calibre
def test_real_batch_add_with_a_bad_item(real):
    cw, lib, books = real
    results = cw.add_books([
        {"path": str(books / "a.epub"), "fmt": "EPUB", "title": "Alpha", "authors": ["Ann Author"],
         "tags": ["x"], "languages": ["en"], "identifiers": {"isbn": "9780000000001"},
         "series": "S", "series_index": 2, "pubdate": "2001-02-03"},
        {"path": str(books / "missing.epub"), "title": "Missing"},
        {"path": str(books / "b.epub"), "title": None, "authors": []},
    ])
    assert "book_id" in results[0] and "error" in results[1] and "book_id" in results[2]
    assert _rows(lib, "select title, author_sort, series_index from books order by id") == [
        ("Alpha", "Author, Ann", 2.0), ("b", "Unknown", 1.0)]
    assert _rows(lib, "select lang_code from languages") == [("eng",)]
    assert _rows(lib, "select format from data order by book") == [("EPUB",), ("EPUB",)]


@calibre
def test_real_automerge_modes(real):
    cw, lib, books = real
    first = cw.add_books([{"path": str(books / "a.epub"), "title": "Alpha", "authors": ["Ann"]}])[0]
    dup = cw.add_books([{"path": str(books / "b.epub"), "title": "Alpha", "authors": ["Ann"]}],
                       automerge="ignore")[0]
    assert dup == {"book_id": first["book_id"], "duplicate": True}
    new = cw.add_books([{"path": str(books / "c.epub"), "title": "Alpha", "authors": ["Ann"]}],
                       automerge="new_record")[0]
    assert new["book_id"] != first["book_id"]


@calibre
def test_real_helper_sees_writes_made_by_others(real):
    # The web app writes metadata.db too; the helper must reload instead of trusting its
    # in-memory copy (stale duplicate checks, author ids that no longer match).
    cw, lib, books = real
    first = cw.add_books([{"path": str(books / "a.epub"), "title": "Alpha", "authors": ["Ann"]}])[0]
    con = sqlite3.connect(lib / "metadata.db")
    con.create_function("title_sort", 1, lambda t: t)  # calibre's trigger needs it
    con.execute("update books set title='Renamed' where id=?", (first["book_id"],))
    con.commit()
    con.close()
    again = cw.add_books([{"path": str(books / "b.epub"), "title": "Alpha", "authors": ["Ann"]}])[0]
    assert "duplicate" not in again  # Alpha no longer exists after the rename


@calibre
def test_real_duplicates_inside_one_batch(real):
    cw, lib, books = real
    a, b = cw.add_books([{"path": str(books / "a.epub"), "title": "The Alpha", "authors": ["Ann"]},
                         {"path": str(books / "b.epub"), "title": "Alpha", "authors": ["Ann"]}])
    assert b == {"book_id": a["book_id"], "duplicate": True}  # fuzzy title: leading "The"


@calibre
def test_real_timestamps_mark_new_and_merged_books_as_just_added(real):
    # "Recently Added" sorts on books.timestamp: new records and re-imported books get now,
    # never the file's pubdate.
    cw, lib, books = real
    old = cw.add_books([{"path": str(books / "a.epub"), "title": "Alpha", "authors": ["Ann"],
                         "pubdate": "1990-05-05"}])[0]["book_id"]
    (ts,), = _rows(lib, f"select timestamp from books where id={old}")
    assert ts.startswith(time.strftime("%Y-", time.gmtime()))
    con = sqlite3.connect(lib / "metadata.db")
    con.create_function("title_sort", 1, lambda t: t)
    con.execute("update books set timestamp='2001-01-01 00:00:00+00:00'")
    con.commit()
    con.close()
    merged = cw.add_books([{"path": str(books / "b.epub"), "title": "Alpha", "authors": ["Ann"]}],
                          automerge="overwrite")[0]
    assert merged == {"book_id": old, "merged": True}
    (ts,), = _rows(lib, f"select timestamp from books where id={old}")
    assert not ts.startswith("2001")


HANG_ON_START = """
import time
time.sleep(60)
"""


def test_helper_that_never_starts_falls_back_to_calibredb(tmp_path, monkeypatch):
    # Container benchmark: calibre-debug hung opening the library, and every batch waited
    # 120 s for "ready" and failed, so nothing was imported.
    monkeypatch.setattr(w, "HELPER_START_TIMEOUT", 1.0)
    lib = tmp_path / "lib"
    lib.mkdir()
    cw = w.CacheWriter(lib, calibre_debug=_fake_calibre_debug(tmp_path, HANG_ON_START),
                       lock_dir=tmp_path)
    calls = []

    def fake_add_book(self, path, **kw):
        calls.append(str(path))
        return w.AddResult(book_ids=[len(calls)])

    monkeypatch.setattr(w.CalibredbWriter, "add_book", fake_add_book)
    first = cw.add_books([{"path": "/x/a.epub", "title": "a"}, {"path": "/x/b.epub", "title": "b"}])
    assert first == [{"book_id": 1}, {"book_id": 2}]
    started = time.monotonic()
    second = cw.add_books([{"path": "/x/c.epub", "title": "c"}])
    assert second == [{"book_id": 3}]
    assert time.monotonic() - started < 0.5  # no second wait for the helper
    cw.close()


DIES_ON_FIRST_START = """
import os, sys
marker = os.path.join(os.path.dirname(sys.argv[0]), "started-once")
if not os.path.exists(marker):
    open(marker, "w").close()
    os._exit(9)  # killed while opening the library
""" + ECHO_HELPER


def test_helper_killed_while_starting_is_started_again(tmp_path, monkeypatch):
    # Container test: kill -9 of calibre-debug during start sent the writer to calibredb
    # for 10 minutes (a 500-book batch took 669 s instead of ~9 s).
    lib = tmp_path / "lib"
    lib.mkdir()
    cw = w.CacheWriter(lib, calibre_debug=_fake_calibre_debug(tmp_path, DIES_ON_FIRST_START),
                       lock_dir=tmp_path)
    monkeypatch.setattr(w.CalibredbWriter, "add_book",
                        lambda *a, **k: pytest.fail("must not fall back to calibredb"))
    try:
        assert cw.add_books([{"path": "/x/a.epub", "title": "a"}]) == [{"book_id": 1}]
        assert cw._helper_broken_until == 0.0
    finally:
        cw.close()


ALWAYS_DIES = """
import os
os._exit(9)
"""


def test_helper_that_keeps_dying_falls_back_after_a_few_tries(tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    lib.mkdir()
    cw = w.CacheWriter(lib, calibre_debug=_fake_calibre_debug(tmp_path, ALWAYS_DIES),
                       lock_dir=tmp_path)
    calls = []

    def fake_add_book(self, path, **kw):
        calls.append(str(path))
        return w.AddResult(book_ids=[len(calls)])

    monkeypatch.setattr(w.CalibredbWriter, "add_book", fake_add_book)
    try:
        assert cw.add_books([{"path": "/x/a.epub", "title": "a"}]) == [{"book_id": 1}]
        assert cw._helper_broken_until > time.monotonic()
    finally:
        cw.close()


def test_calibre_env_moves_an_unwritable_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    env = w._calibre_env({"HOME": "/nonexistent-home"})
    assert env["HOME"] == str(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    env = w._calibre_env({"HOME": str(home), "CWA_CONFIG_DIR": str(tmp_path)})
    assert env["HOME"] == str(home)  # a writable HOME is left alone


def test_page_count_thread_is_replaced_before_the_library_opens(monkeypatch):
    # calibre 9 starts MaintainPageCounts in every Cache; in the container it wrote through
    # the helper's connection mid-batch and crashed (apsw ThreadingViolationError).
    import importlib.util
    import types
    spec = importlib.util.spec_from_file_location("calibre_helper_under_test", w.HELPER_SCRIPT)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    fake_cache = types.ModuleType("calibre.db.cache")
    fake_cache.MaintainPageCounts = object
    monkeypatch.setitem(sys.modules, "calibre", types.ModuleType("calibre"))
    monkeypatch.setitem(sys.modules, "calibre.db", types.ModuleType("calibre.db"))
    monkeypatch.setitem(sys.modules, "calibre.db.cache", fake_cache)
    helper._no_page_count_thread()
    stub = fake_cache.MaintainPageCounts(None)
    stub.start()
    stub.queue_scan(5)
    stub.shutdown()
    stub.wait_for_worker_shutdown(1)
    assert stub.failure_log_path == ""


CHATTY_HELPER = """
import json, sys
# calibre prints to stdout before the helper's own output, e.g. when HOME isn't writable
sys.stdout.write("No write access to /root/.config/calibre using a temporary dir instead\\n")
sys.stdout.write(json.dumps({"id": 0, "ok": True, "ready": True}) + "\\n")
sys.stdout.flush()
for line in sys.stdin:
    req = json.loads(line)
    if req["op"] == "quit":
        break
    sys.stdout.write("chatter\\n" + json.dumps({"id": req["id"], "ok": True,
                     "results": [{"book_id": 1} for _ in req.get("items") or []]}) + "\\n")
    sys.stdout.flush()
"""


def test_lines_before_a_reply_in_the_same_write_are_not_lost(tmp_path, monkeypatch):
    # Container: the ready line arrived in the same pipe read as calibre's warning, sat in
    # Python's buffer, and select() waited 120 s for it.
    monkeypatch.setattr(w, "HELPER_START_TIMEOUT", 5.0)
    lib = tmp_path / "lib"
    lib.mkdir()
    cw = w.CacheWriter(lib, calibre_debug=_fake_calibre_debug(tmp_path, CHATTY_HELPER),
                       lock_dir=tmp_path)
    started = time.monotonic()
    assert cw.add_books([{"path": "/x/a.epub", "title": "a"}], timeout=5) == [{"book_id": 1}]
    assert cw.add_books([{"path": "/x/b.epub", "title": "b"}], timeout=5) == [{"book_id": 1}]
    assert time.monotonic() - started < 3
    cw.close()


def test_reply_reader_works_with_fd_numbers_above_1023(fake):
    """select() fails on fds >= 1024; the reader must not care how many fds are open."""
    import resource
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard < 1200:
        pytest.skip("fd limit too low to test")
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, 1200), hard))
    held = []
    try:
        while True:
            fd = os.open(os.devnull, os.O_RDONLY)
            held.append(fd)
            if fd >= 1030:
                break
        assert fake.add_books([{"path": "/x/a.epub", "title": "a"}]) == [{"book_id": 1}]
    finally:
        for fd in held:
            os.close(fd)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
