# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Batched EPUB import on the worker: eligibility, one add_books call per
batch, per-book outcomes, fallbacks to the per-file path."""

import fcntl
import os
import time
import sqlite3
import subprocess
import stat
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_ingest_batch as ib  # noqa: E402
import cwa_ingest_jobs as ij  # noqa: E402
import cwa_worker  # noqa: E402
from cwa_jobs import JobStore  # noqa: E402

pytestmark = pytest.mark.unit

FAKE = ROOT / "tests" / "fixtures" / "fake_ingest_processor.py"
HAVE_OPF_FAST = (ROOT / "cps" / "library" / "opf_fast.py").exists()


def make_epub(path, title="A Book", author="Ann Author", broken=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        opf = ("<not-xml" if broken else
               '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
               'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
               f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>'
               '<dc:language>en</dc:language><dc:identifier id="id">urn:uuid:1</dc:identifier>'
               '</metadata><manifest/><spine/></package>')
        z.writestr("OEBPS/content.opf", opf)
    return str(path)


class FakeWriter:
    """add_books by title: 'dup*' -> duplicate, 'bad*' -> error."""

    def __init__(self, raise_exc=None):
        self.calls = []
        self.raise_exc = raise_exc
        self.next_id = 100

    def add_books(self, items, *, automerge="ignore", timeout=None):
        self.calls.append((list(items), automerge))
        if self.raise_exc:
            raise self.raise_exc
        out = []
        for item in items:
            assert os.path.exists(item["path"]), "writer got a path that is gone"
            assert "staged" not in item
            title = (item.get("title") or "").lower()
            if title.startswith("dup"):
                out.append({"book_id": 7, "duplicate": True})
            elif title.startswith("bad"):
                out.append({"error": "calibre said no"})
            else:
                self.next_id += 1
                out.append({"book_id": self.next_id})
        return out


class WriterError(Exception):
    def __init__(self, msg, retryable):
        super().__init__(msg)
        self.retryable = retryable


def fake_parse(path, cover_dir=None):
    """Stands in for opf_fast.parse_epub: title from the file name."""
    stem = Path(path).stem
    if stem.startswith("opferr"):
        raise FakeOpf.OpfError("bad opf")
    return {"path": path, "fmt": "EPUB", "title": stem, "authors": ["X"], "tags": [], "series": None,
            "series_index": None, "publisher": None, "pubdate": None, "languages": [],
            "identifiers": {}, "comments": None, "cover_path": None}


class FakeOpf:
    class OpfError(Exception):
        pass
    parse_epub = staticmethod(fake_parse)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("CWA_IMPORTS_SETTLED", raising=False)
    cfg, ingest, run, lib = (tmp_path / d for d in ("config", "ingest", "run", "library"))
    for d in (cfg, ingest, run, lib):
        d.mkdir()
    wrapper = tmp_path / "processor.sh"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    values = {
        "CWA_CONFIG_DIR": str(cfg), "CWA_INGEST_DIR": str(ingest), "CWA_RUNTIME_DIR": str(run),
        "CWA_LIBRARY_DIR": str(lib), "CWA_TMP_DIR": str(tmp_path / "tmp"),
        "CWA_INGEST_PROCESSOR_CMD": str(wrapper),
        "CWA_INGEST_BATCH_DIRTY_FILE": str(cfg / "cwa_ingest_batch_dirty"),
        "CWA_INGEST_STABLE_INTERVAL": "0.01", "CWA_INGEST_SAFETY_TIMEOUT": "30",
        "CWA_LIBRARY_WRITER": "cache", "FAKE_INGEST_LOG": str(tmp_path / "calls.log"),
    }
    for k, v in values.items():
        monkeypatch.setenv(k, v)
    for k in ("CWA_INGEST_BATCH", "CWA_INGEST_BATCH_LIMIT", "CWA_DB_PATH"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "calls.log").touch()
    writer = FakeWriter()
    lib_db = lib / "metadata.db"
    monkeypatch.setattr(ib, "writer_module", lambda: type("W", (), {
        "get_writer": staticmethod(lambda lib: writer),
        "library_db_path": staticmethod(lambda lib: lib_db)}))
    monkeypatch.setattr(ib, "opf_fast", lambda: FakeOpf)
    settings = {"auto_convert": True, "target_format": "epub", "ignored_formats": [],
                "kindle_epub_fixer": False, "automerge": "ignore", "backup_imports": True}
    monkeypatch.setattr(ib, "read_settings", lambda: dict(settings))
    monkeypatch.setattr(ib, "post_import_needed", lambda *a: True)
    monkeypatch.setattr(ij, "notify_open_requests", lambda: None)
    return type("Env", (), {"cfg": cfg, "ingest": ingest, "tmp": tmp_path, "db": str(cfg / "cwa.db"),
                            "log": tmp_path / "calls.log", "writer": writer, "settings": settings})


def _calls(env):
    calls = [line.split(" ", 1)[1] for line in env.log.read_text().splitlines()]
    return [c for c in calls if c != "--post-import"]  # the fake logs argv[1] first


def _enqueue(env, names):
    store = JobStore(env.db)
    ids = {}
    for name in names:
        p = env.ingest / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"epub bytes " + name.encode())
        ids[name] = store.enqueue(ij.INGEST_KIND, {"path": str(p)}, lane="writer")
    store.close()
    return ids


def _run(env, lanes=("writer", "light")):
    assert cwa_worker.Worker(db_path=env.db, lanes=list(lanes)).run(once=True) == 0


# ── rules ─────────────────────────────────────────────────────────────────
def test_eligibility_rules(tmp_path):
    s = {"auto_convert": True, "target_format": "epub", "ignored_formats": []}
    book = tmp_path / "a.epub"
    book.write_bytes(b"x")
    assert ib.eligible(str(book), s)
    assert ib.eligible(str(tmp_path / "A.EPUB"), s)
    assert not ib.eligible(str(tmp_path / "a.mobi"), s)
    assert not ib.eligible(str(book), dict(s, target_format="kepub"))
    assert ib.eligible(str(book), dict(s, target_format="kepub", auto_convert=False))
    assert not ib.eligible(str(book), dict(s, ignored_formats=["epub"]))
    assert not ib.eligible(str(book), dict(s, split_library=True))
    (tmp_path / "a.epub.cwa.json").write_text("{}")
    assert not ib.eligible(str(book), s)


def test_a_split_library_is_seen_in_the_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("CWA_LIBRARY_DIR", str(tmp_path / "db"))
    split = {"config_calibre_split": "1", "config_calibre_split_dir": str(tmp_path / "books")}
    monkeypatch.setattr(ib.paths, "_app_db_setting", lambda column: split.get(column))
    assert ib.read_settings()["split_library"]
    split["config_calibre_split"] = None
    assert not ib.read_settings()["split_library"]


def test_enabled_only_with_the_cache_writer(monkeypatch):
    monkeypatch.delenv("CWA_LIBRARY_WRITER", raising=False)
    monkeypatch.delenv("CWA_INGEST_BATCH", raising=False)
    assert not ib.enabled()
    monkeypatch.setenv("CWA_LIBRARY_WRITER", "cache")
    assert ib.enabled()
    monkeypatch.setenv("CWA_INGEST_BATCH", "0")
    assert not ib.enabled()


def test_read_settings_uses_cwa_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    con = sqlite3.connect(tmp_path / "cwa.db")
    con.execute("CREATE TABLE cwa_settings (auto_convert INT, auto_convert_target_format TEXT,"
                " auto_ingest_ignored_formats TEXT, kindle_epub_fixer INT, auto_ingest_automerge TEXT,"
                " auto_backup_imports INT)")
    con.execute("INSERT INTO cwa_settings VALUES (0, '\"KEPUB\"', 'pdf, TXT', 0, 'overwrite', 0)")
    con.commit()
    con.close()
    s = ib.read_settings()
    assert s == {"auto_convert": False, "target_format": "kepub", "ignored_formats": ["pdf", "txt"],
                 "kindle_epub_fixer": False, "automerge": "overwrite", "backup_imports": False,
                 "backup_conversions": True, "prevent_exact_duplicates": False, "split_library": False,
                 "skip_same_hardcover_id": False}


# ── batches ───────────────────────────────────────────────────────────────
def test_exact_repeat_is_set_aside_and_new_files_are_hashed(env, monkeypatch):
    import original_uploads
    env.settings["prevent_exact_duplicates"] = True
    lib_db = env.tmp / "library" / "metadata.db"
    monkeypatch.setattr(ib, "writer_module", lambda: type("W", (), {
        "get_writer": staticmethod(lambda lib: env.writer),
        "library_db_path": staticmethod(lambda lib: lib_db)}))
    repeat_sha = original_uploads.sha256_file
    known = {}
    recorded = []

    def fake_known(sha, metadata_db):
        assert metadata_db == str(lib_db)
        return known.get(sha)
    monkeypatch.setattr(original_uploads, "known_book", fake_known)
    monkeypatch.setattr(original_uploads, "record_many",
                        lambda entries, db: recorded.extend(([b], f, n) for _s, _z, b, f, n in entries) or 1)
    ids = _enqueue(env, ["again.epub", "new.epub"])
    known[repeat_sha(str(env.ingest / "again.epub"))] = 42
    _run(env)
    _run(env)
    store = JobStore(env.db)
    again = store.get(ids["again.epub"])
    store.close()
    assert again.state == "done" and again.result["repeat"] is True and again.result["book_id"] == 42
    items, _ = env.writer.calls[0]
    assert [Path(i["path"]).name for i in items] == ["new.epub"]       # the repeat never reached calibre
    assert recorded == [([101], "EPUB", "new.epub")]
    kept = list((env.cfg / "processed_books" / "duplicates").glob("*/again.epub"))
    assert len(kept) == 1
    assert list(env.ingest.iterdir()) == []


@pytest.mark.parametrize("names,imported,books", [
    (["one.epub", "two.epub", "three.epub"], ["one.epub"], {"one.epub": 101, "two.epub": 101, "three.epub": 101}),
    (["bad.epub", "good.epub"], ["bad.epub", "good.epub"], {"bad.epub": None, "good.epub": 101}),  # the first copy fails
])
def test_exact_copies_in_one_batch_become_one_book(env, monkeypatch, names, imported, books):
    import original_uploads
    env.settings["prevent_exact_duplicates"] = True
    known = {}
    monkeypatch.setattr(original_uploads, "known_book", lambda sha, db: known.get(sha))
    monkeypatch.setattr(original_uploads, "record_many",
                        lambda entries, db: known.update((sha, book) for sha, _z, book, _f, _n in entries) or 1)
    ids = _enqueue(env, names)
    for name in names:
        (env.ingest / name).write_bytes(b"the same bytes")
    _run(env)
    _run(env)
    store = JobStore(env.db)
    jobs = {name: store.get(ids[name]) for name in names}
    store.close()
    assert {name: (job.result or {}).get("book_id") for name, job in jobs.items()} == books
    assert [Path(i["path"]).name for items, _ in env.writer.calls for i in items] == imported
    assert all(job.attempts == 1 for job in jobs.values())     # waiting is no attempt
    assert list(env.ingest.iterdir()) == []


def test_books_are_in_their_libraries_before_their_files_go(env, monkeypatch):
    """A crash in between would leave a book without the library its folder named."""
    import original_uploads
    env.settings["prevent_exact_duplicates"] = True
    _enqueue(env, ["again.epub", "dup.epub", "new.epub"])
    again = original_uploads.sha256_file(str(env.ingest / "again.epub"))
    monkeypatch.setattr(original_uploads, "known_book", lambda sha, db: 42 if sha == again else None)
    monkeypatch.setattr(original_uploads, "record_many", lambda *a: 1)
    placed = {}
    monkeypatch.setattr(ib, "add_to_libraries", lambda entries: placed.update(
        {e["book_id"]: (e["existing"], sorted(p.name for p in env.ingest.iterdir())) for e in entries}))
    _run(env)
    assert placed == {42: (True, ["again.epub", "dup.epub", "new.epub"]),
                      7: (True, ["dup.epub", "new.epub"]), 101: (False, ["dup.epub", "new.epub"])}
    assert list(env.ingest.iterdir()) == []


def test_repeat_check_is_off_by_default(env, monkeypatch):
    import original_uploads
    monkeypatch.setattr(original_uploads, "known_book", lambda *a: pytest.fail("checked while off"))
    _enqueue(env, ["a.epub"])
    _run(env)
    assert len(env.writer.calls) == 1


def test_one_add_books_call_for_the_whole_batch(env):
    ids = _enqueue(env, [f"b{i}.epub" for i in range(5)] + ["dup1.epub", "bad1.epub"])
    _run(env)
    _run(env)   # --once lanes run side by side; the post-import job may arrive after the light lane finished
    assert len(env.writer.calls) == 1
    items, automerge = env.writer.calls[0]
    assert automerge == "ignore" and len(items) == 7
    store = JobStore(env.db)
    jobs = {n: store.get(i) for n, i in ids.items()}
    for i in range(5):
        assert jobs[f"b{i}.epub"].state == "done"
    assert jobs["b0.epub"].result["batch"] == 7
    assert jobs["dup1.epub"].state == "done" and jobs["dup1.epub"].result["duplicate"] is True
    assert jobs["bad1.epub"].state == "failed" and "calibre said no" in jobs["bad1.epub"].error
    store.close()
    assert list(env.ingest.iterdir()) == []                       # every source consumed
    imported = sorted(p.name for p in (env.cfg / "processed_books" / "imported").iterdir())
    assert imported == sorted(f"b{i}.epub" for i in range(5))
    assert [p.name for p in (env.cfg / "processed_books" / "failed").iterdir()] == ["bad1.epub"]
    # post-import once, as its own job, for added books only (not the duplicate)
    assert _calls(env) == ["post-import 101,102,103,104,105"]
    store = JobStore(env.db)
    post = store.list(kind=ij.POST_IMPORT_KIND)
    assert len(post) == 1 and post[0].lane == "light" and post[0].state == "done"
    assert post[0].payload == {"book_ids": [101, 102, 103, 104, 105]}
    store.close()
    assert (env.cfg / "cwa_ingest_batch_dirty").exists()
    progress = (env.cfg / "cwa_ingest_progress.json").read_text()
    assert '"state": "idle"' in progress and '"added": 5' in progress
    assert (env.cfg / "cwa_ingest_status").read_text().strip() == "idle"
    assert not any((env.tmp / "tmp").iterdir())                    # work dir cleaned
    con = sqlite3.connect(env.db)
    assert con.execute("SELECT COUNT(*) FROM cwa_import").fetchone()[0] == 5
    con.close()


def test_batch_limit_splits_the_queue(env, monkeypatch):
    monkeypatch.setenv("CWA_INGEST_BATCH_LIMIT", "3")
    _enqueue(env, [f"b{i}.epub" for i in range(7)])
    _run(env)
    assert [len(c[0]) for c in env.writer.calls] == [3, 3, 1]


def test_ineligible_and_unparsable_files_take_the_per_file_path(env):
    ids = _enqueue(env, ["a.epub", "b.mobi", "opferr.epub", "c.epub"])
    _run(env)
    titles = [i["title"] for i in env.writer.calls[0][0]]
    assert titles == ["a", "c"]
    calls = _calls(env)
    assert str(env.ingest / "opferr.epub") in calls and str(env.ingest / "b.mobi") in calls
    store = JobStore(env.db)
    assert all(store.get(i).state == "done" for i in ids.values())
    # the mobi was handed back, not counted as an attempt
    assert store.get(ids["b.mobi"]).attempts == 1
    store.close()


def test_conversion_target_disables_batching(env):
    env.settings["target_format"] = "kepub"
    _enqueue(env, ["a.epub", "b.epub"])
    _run(env)
    assert env.writer.calls == []
    assert len([c for c in _calls(env) if c.endswith(".epub")]) == 2


def test_busy_writer_retries_every_book(env):
    env.writer.raise_exc = WriterError("library busy", retryable=True)
    ids = _enqueue(env, ["a.epub", "b.epub", "c.epub"])
    _run(env)
    store = JobStore(env.db)
    for i in ids.values():
        j = store.get(i)
        assert j.state == "queued" and "busy" in j.error
    store.close()
    assert len(list(env.ingest.iterdir())) == 3                     # nothing lost
    assert _calls(env) == []


def test_a_disk_that_cannot_store_the_books_keeps_the_ingest_files(env, monkeypatch):
    monkeypatch.setattr(ib.import_safety, "on_disk", lambda *_a: False)
    ids = _enqueue(env, ["a.epub", "b.epub"])
    _run(env)
    store = JobStore(env.db)
    assert all(store.get(i).state == "queued" for i in ids.values())
    store.close()
    assert len(list(env.ingest.iterdir())) == 2


def test_broken_writer_falls_back_to_per_file(env):
    env.writer.raise_exc = RuntimeError("calibre-debug not found")
    ids = _enqueue(env, ["a.epub", "b.epub"])
    _run(env)
    store = JobStore(env.db)
    assert all(store.get(i).state == "done" for i in ids.values())
    store.close()
    assert sorted(_calls(env)) == sorted(str(env.ingest / n) for n in ("a.epub", "b.epub"))


def test_files_still_growing_are_handed_back(env, monkeypatch):
    ids = _enqueue(env, ["a.epub", "b.epub"])
    growing = str(env.ingest / "b.epub")
    real_sleep = ij.time.sleep

    def sleep_and_grow(seconds):
        with open(growing, "ab") as f:
            f.write(b"more")
        real_sleep(seconds)
    monkeypatch.setattr(ij.time, "sleep", sleep_and_grow)
    w = cwa_worker.Worker(db_path=env.db, lanes=["writer"])
    store = JobStore(env.db)
    job = store.claim(w.worker_id, ["writer"], kinds=[ij.INGEST_KIND])
    w.run_job(store, job)
    assert store.get(ids["a.epub"]).state == "done"
    b = store.get(ids["b.epub"])
    assert (b.state, b.attempts) == ("queued", 0)
    store.close()


@pytest.mark.skipif(not HAVE_OPF_FAST, reason="cps/library/opf_fast.py not on this branch yet")
def test_real_parser_feeds_the_writer(env, monkeypatch):
    monkeypatch.undo()
    for k, v in {"CWA_CONFIG_DIR": env.cfg, "CWA_INGEST_DIR": env.ingest, "CWA_RUNTIME_DIR": env.tmp / "run",
                 "CWA_LIBRARY_DIR": env.tmp / "library", "CWA_TMP_DIR": env.tmp / "tmp",
                 "CWA_INGEST_PROCESSOR_CMD": env.tmp / "processor.sh", "CWA_LIBRARY_WRITER": "cache",
                 "CWA_INGEST_BATCH_DIRTY_FILE": env.cfg / "cwa_ingest_batch_dirty",
                 "CWA_INGEST_STABLE_INTERVAL": "0.01", "FAKE_INGEST_LOG": env.log}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setattr(ib, "writer_module", lambda: type("W", (), {
        "get_writer": staticmethod(lambda lib: env.writer), "library_db_path": staticmethod(lambda lib: "m.db")}))
    monkeypatch.setattr(ib, "read_settings", lambda: dict(env.settings))
    store = JobStore(env.db)
    good = make_epub(env.ingest / "good.epub", title="Real Title", author="Real Author")
    broken = make_epub(env.ingest / "broken.epub", broken=True)
    for p in (good, broken):
        store.enqueue(ij.INGEST_KIND, {"path": p}, lane="writer")
    store.close()
    _run(env)
    items = env.writer.calls[0][0]
    assert [(i["title"], i["authors"]) for i in items] == [("Real Title", ["Real Author"])]
    assert str(env.ingest / "broken.epub") in _calls(env)


def test_a_running_fixer_does_not_hold_up_ingest(tmp_path, monkeypatch):
    """A manual fixer run holds its lock; ingest fixes its own staged copies regardless.
    (The fixer used to take that lock at import and exit, so batches came back busy.)"""
    monkeypatch.setenv("TMPDIR", str(tmp_path))      # the fixer's lock lives in the temp dir
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "cfg"))
    holder = _hold_flock(tmp_path / "kindle_epub_fixer.lock")
    try:
        books = [str(tmp_path / f"b{i}.epub") for i in range(2)]
        for b in books:
            Path(b).write_bytes(b"x")
        out = ib.prepare_all(books, str(tmp_path / "work"), run_fixer=True)
        assert not any(o.get("busy") for o in out)
    finally:
        holder.kill()
        holder.wait()


def _hold_flock(path):
    """Start a process that holds an flock on path until killed."""
    code = ("import fcntl,os,sys,time\n"
            "fd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT)\n"
            "fcntl.flock(fd,fcntl.LOCK_EX)\n"
            "print('held',flush=True)\n"
            "time.sleep(600)\n")
    proc = subprocess.Popen([sys.executable, "-c", code, str(path)], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc


def test_stale_fixer_lock_file_does_not_block(tmp_path, monkeypatch):
    """A lock file left by a killed run (no live holder) must not mean busy."""
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "cfg"))
    holder = _hold_flock(tmp_path / "kindle_epub_fixer.lock")
    holder.kill()           # SIGKILL: no atexit, the file stays
    holder.wait()
    assert (tmp_path / "kindle_epub_fixer.lock").exists()
    books = [str(tmp_path / f"b{i}.epub") for i in range(2)]
    for b in books:
        Path(b).write_bytes(b"x")
    out = ib.prepare_all(books, str(tmp_path / "work"), run_fixer=True)
    assert not any(o.get("busy") for o in out)


@pytest.mark.skipif(not HAVE_OPF_FAST, reason="cps/library/opf_fast.py not on this branch yet")
def test_fixer_runs_in_one_child_and_leaves_no_lock(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "cfg"))
    (tmp_path / "cfg").mkdir()
    books = [make_epub(tmp_path / "in" / f"b{i}.epub", title=f"T{i}") for i in range(5)]
    out = ib.prepare_all(books, str(tmp_path / "work"), run_fixer=True)
    assert [o["title"] for o in out] == [f"T{i}" for i in range(5)]
    assert all(Path(o["path"]).parent.name == "fixed" and Path(o["path"]).exists() for o in out)
    lock = tmp_path / "kindle_epub_fixer.lock"
    if lock.exists():  # importing the fixer no longer takes its lock at all
        fd = os.open(lock, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)   # raises if the child still held it
        finally:
            os.close(fd)


def test_preparation_crash_falls_back_to_per_file(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("could not start the fixer process")
    monkeypatch.setattr(ib, "prepare_all", boom)
    ids = _enqueue(env, ["a.epub", "b.epub", "c.epub"])
    _run(env)
    store = JobStore(env.db)
    assert all(store.get(i).state == "done" for i in ids.values())
    store.close()
    assert env.writer.calls == []
    assert sorted(_calls(env)) == sorted(str(env.ingest / n) for n in ("a.epub", "b.epub", "c.epub"))
    assert list(env.ingest.iterdir()) == []


def test_added_books_ask_the_web_app_to_check_open_requests(env, monkeypatch):
    # Download sources without an import manifest are matched by title in the web app.
    calls = []
    monkeypatch.setattr(ij, "notify_open_requests", lambda: calls.append(1))
    _enqueue(env, ["a.epub", "b.epub"])
    _run(env)
    assert calls == [1]  # once per batch, not per book


def test_no_check_when_nothing_was_added(env, monkeypatch):
    calls = []
    monkeypatch.setattr(ij, "notify_open_requests", lambda: calls.append(1))
    _enqueue(env, ["bad1.epub"])
    _run(env)
    assert calls == []


def test_post_import_skipped_when_nothing_needs_it(env, monkeypatch):
    monkeypatch.setattr(ib, "post_import_needed", lambda *a: False)
    _enqueue(env, ["a.epub", "b.epub"])
    _run(env)
    store = JobStore(env.db)
    assert store.list(kind=ij.POST_IMPORT_KIND) == []
    store.close()
    assert _calls(env) == []


def test_post_import_does_not_hold_up_the_writer_lane(env):
    _enqueue(env, ["a.epub"])
    _run(env, lanes=["writer"])            # no light lane: post-import waits
    store = JobStore(env.db)
    post = store.list(kind=ij.POST_IMPORT_KIND)
    assert len(post) == 1 and post[0].state == "queued"
    # the batch is not over until its post-import steps ran
    assert ij._active_ingest_jobs(store) == 1
    store.close()


def _settings_dbs(tmp_path, *, meta=0, kosync=0, auto_send=0, gdrive=0):
    cwa = sqlite3.connect(tmp_path / "cwa.db")
    cwa.execute("CREATE TABLE cwa_settings (auto_metadata_fetch_enabled INT, koreader_sync_enabled INT)")
    cwa.execute("INSERT INTO cwa_settings VALUES (?, ?)", (meta, kosync))
    cwa.commit()
    cwa.close()
    app = sqlite3.connect(tmp_path / "app.db")
    app.execute("CREATE TABLE user (id INT, auto_send_enabled INT)")
    app.execute("INSERT INTO user VALUES (1, ?)", (auto_send,))
    app.execute("CREATE TABLE settings (config_use_google_drive INT)")
    app.execute("INSERT INTO settings VALUES (?)", (gdrive,))
    app.commit()
    app.close()


@pytest.mark.parametrize("flags,needed", [
    ({}, False), ({"meta": 1}, True), ({"kosync": 1}, True), ({"auto_send": 1}, True), ({"gdrive": 1}, True),
])
def test_post_import_needed_reads_the_settings(tmp_path, monkeypatch, flags, needed):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    for k in ("CWA_DB_PATH", "CWA_APP_DB_PATH"):
        monkeypatch.delenv(k, raising=False)
    _settings_dbs(tmp_path, **flags)
    assert ib.post_import_needed() is needed


def test_post_import_needed_when_settings_cannot_be_read(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "missing"))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    monkeypatch.delenv("CWA_APP_DB_PATH", raising=False)
    assert ib.post_import_needed() is True


def _unicode_dbs(tmp_path, monkeypatch, unicode_setting, title, author):
    app = sqlite3.connect(tmp_path / "app.db")
    app.execute("CREATE TABLE settings (config_unicode_filename INT)")
    app.execute("INSERT INTO settings VALUES (?)", (unicode_setting,))
    app.commit()
    app.close()
    meta = sqlite3.connect(tmp_path / "metadata.db")
    meta.executescript("CREATE TABLE books (id INT, title TEXT); CREATE TABLE authors (id INT, name TEXT);"
                       "CREATE TABLE books_authors_link (id INT, book INT, author INT);")
    meta.execute("INSERT INTO books VALUES (7, ?)", (title,))
    meta.execute("INSERT INTO authors VALUES (1, ?)", (author,))
    meta.execute("INSERT INTO books_authors_link VALUES (1, 7, 1)")
    meta.commit()
    meta.close()
    monkeypatch.setattr(ib.paths, "app_db_path", lambda: str(tmp_path / "app.db"))
    monkeypatch.setattr(ib, "writer_module",
                        lambda: type("W", (), {"library_db_path": staticmethod(lambda lib: tmp_path / "metadata.db")}))


@pytest.mark.parametrize("setting,title,author,needed", [
    (0, "十二国記", "小野不由美", True),      # Unicode names allowed, calibre wrote ASCII
    (0, "Plain Title", "Jane Doe", False),     # nothing to rename
    (1, "十二国記", "小野不由美", False),      # the admin wants ASCII names
    (0, "Café", "Jane Doe", True),
])
def test_unicode_paths_needed(tmp_path, monkeypatch, setting, title, author, needed):
    """#1479: batched imports rename calibre's ASCII paths in the post-import step."""
    _unicode_dbs(tmp_path, monkeypatch, setting, title, author)
    assert ib.unicode_paths_needed([7]) is needed
    assert ib.unicode_paths_needed([]) is False


def test_nfc_file_names():
    import unicodedata
    from cps.utils.filename_sanitizer import get_valid_filename_shared
    decomposed = unicodedata.normalize("NFD", "Café")
    assert get_valid_filename_shared(decomposed) == "Café"
    assert unicodedata.is_normalized("NFC", get_valid_filename_shared(decomposed))


_FAKE_FIXER = '''
import sys, time
import cwa_lock
if not cwa_lock.acquire("kindle_epub_fixer"):
    sys.exit(2)
class EPUBFixer:
    def __init__(self, **kw):
        pass
    def process(self, input_path, output_path):
        time.sleep(600)
'''

_DRIVER = '''
import sys
sys.path.insert(0, sys.argv[1])      # the fake fixer first
sys.path.insert(1, sys.argv[2])      # then scripts/
import cwa_ingest_batch as ib
if __name__ == "__main__":
    print("start", flush=True)
    ib.prepare_all([sys.argv[3]], sys.argv[4], run_fixer=True)
'''


def _lock_free(path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def test_fixer_child_dies_with_a_killed_worker(tmp_path):
    """kill -9 of the worker mid-batch must not leave the fixer child alive
    holding the fixer lock (seen in the container: every later batch 'busy')."""
    import time
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "kindle_epub_fixer.py").write_text(_FAKE_FIXER)
    driver = tmp_path / "driver.py"
    driver.write_text(_DRIVER)
    book = tmp_path / "b.epub"
    book.write_bytes(b"x")
    env = dict(os.environ, TMPDIR=str(tmp_path), CWA_CONFIG_DIR=str(tmp_path / "cfg"))
    lock = tmp_path / "kindle_epub_fixer.lock"
    proc = subprocess.Popen([sys.executable, str(driver), str(fake), str(ROOT / "scripts"),
                             str(book), str(tmp_path / "work")],
                            env=env, stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "start"
        deadline = time.monotonic() + 30
        while _lock_free(lock):                      # wait until the child holds it
            assert time.monotonic() < deadline, "fixer child never took the lock"
            time.sleep(0.1)
        proc.kill()
        proc.wait()
        deadline = time.monotonic() + 10
        while not _lock_free(lock):
            assert time.monotonic() < deadline, "orphaned fixer child still holds the lock"
            time.sleep(0.1)
    finally:
        if proc.poll() is None:
            proc.kill()


@pytest.mark.skipif(not HAVE_OPF_FAST, reason="cps/library/opf_fast.py not on this branch yet")
def test_fixer_spreads_over_children_and_keeps_order(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("CWA_INGEST_PREPARE_WORKERS", "3")
    monkeypatch.setattr(ib, "MIN_JOBS_PER_CHILD", 2)
    (tmp_path / "cfg").mkdir()
    books = [make_epub(tmp_path / "in" / f"b{i}.epub", title=f"T{i}") for i in range(7)]
    out = ib.prepare_all(books, str(tmp_path / "work"), run_fixer=True)
    assert [o["title"] for o in out] == [f"T{i}" for i in range(7)]
    assert all(Path(o["path"]).parent.name == "fixed" for o in out)


def test_prepare_workers_setting(monkeypatch):
    monkeypatch.setenv("CWA_INGEST_PREPARE_WORKERS", "2")
    assert ib.prepare_workers() == 2
    monkeypatch.setenv("CWA_INGEST_PREPARE_WORKERS", "junk")
    assert 1 <= ib.prepare_workers() <= 4


def test_fixer_db_is_opened_once_per_process(monkeypatch):
    import types
    opened = []
    fake = types.ModuleType("cwa_db")
    fake.CWA_DB = lambda: opened.append(1) or object()
    monkeypatch.setitem(sys.modules, "cwa_db", fake)
    monkeypatch.setattr(ib, "_FIXER_DB", None)
    first = ib._fixer_db()
    assert ib._fixer_db() is first and len(opened) == 1


@pytest.mark.parametrize("age,waits", [(0, True), (60, False)])
def test_shared_size_check_waits_only_for_recent_files(env, monkeypatch, age, waits):
    """Files untouched for a while (a backlog) skip the batch's second size check."""
    monkeypatch.setenv("CWA_INGEST_STABLE_INTERVAL", "0.3")
    ids = _enqueue(env, ["a.epub", "b.epub", "c.epub"])
    if age:
        t = time.time() - age
        for name in ids:
            os.utime(env.ingest / name, (t, t))
    slept = []
    real_sleep = ij.time.sleep
    monkeypatch.setattr(ij.time, "sleep", lambda s: slept.append(s) or real_sleep(s))
    w = cwa_worker.Worker(db_path=env.db, lanes=["writer"])
    store = JobStore(env.db)
    job = store.claim(w.worker_id, ["writer"], kinds=[ij.INGEST_KIND])
    w.run_job(store, job)
    assert (0.3 in slept) is waits
    assert [store.get(i).state for i in ids.values()] == ["done"] * 3
    store.close()


# ── crash safety: one uuid per ingest job ─────────────────────────────────
def test_ingest_uuid_is_stable_per_job_and_file(tmp_path):
    f = tmp_path / "a.epub"
    f.write_bytes(b"x")
    first = ib.ingest_uuid(5, str(f))
    assert first == ib.ingest_uuid(5, str(f))       # the same job, retried
    assert first != ib.ingest_uuid(6, str(f))       # dropped again later = a new job
    f.write_bytes(b"xy")
    assert first != ib.ingest_uuid(5, str(f))       # a reset job table meets other bytes
    assert ib.ingest_uuid(None, str(f)) is None
    assert ib.ingest_uuid(5, str(tmp_path / "gone.epub")) is None


class NativeWriter(FakeWriter):
    """Named like the real one: import_batch hands it the items' uuids."""


def test_batch_gives_the_native_writer_one_uuid_per_job(env, monkeypatch):
    writer = NativeWriter()
    monkeypatch.setattr(ib, "writer_module", lambda: type("W", (), {
        "get_writer": staticmethod(lambda lib: writer), "library_db_path": staticmethod(lambda lib: "m.db")}))
    _enqueue(env, [f"u{i}.epub" for i in range(3)])
    _run(env)
    items, _ = writer.calls[0]
    marks = [item.get("uuid") for item in items]
    assert all(marks) and len(set(marks)) == 3


def test_other_writers_get_no_uuid(env):
    _enqueue(env, ["n0.epub", "n1.epub"])
    _run(env)
    items, _ = env.writer.calls[0]
    assert not any("uuid" in item for item in items)


def test_new_workdir_clears_folders_of_killed_batches(env):
    first = ib.new_workdir()
    open(os.path.join(first, "staged.epub"), "w").close()
    second = ib.new_workdir()
    assert not os.path.exists(first) and os.path.isdir(second)


def test_recovered_books_are_not_logged_as_added(env, monkeypatch, caplog):
    class Recovering(NativeWriter):
        def add_books(self, items, **kw):
            out = super().add_books(items, **kw)
            out[0]["recovered"] = True
            return out
    writer = Recovering()
    monkeypatch.setattr(ib, "writer_module", lambda: type("W", (), {
        "get_writer": staticmethod(lambda lib: writer), "library_db_path": staticmethod(lambda lib: "m.db")}))
    _enqueue(env, ["r0.epub", "r1.epub", "r2.epub"])
    with caplog.at_level("INFO"):
        _run(env)
    assert any("batch: 2 added (1 already in from an interrupted batch)" in r.getMessage() for r in caplog.records)


# ── import manifests (<file>.cwa.json) in the batch path ──────────────────
def test_import_manifests_are_batched_other_actions_are_not(tmp_path):
    s = {"auto_convert": True, "target_format": "epub", "ignored_formats": []}
    book = tmp_path / "a.epub"
    book.write_bytes(b"x")
    manifest = tmp_path / "a.epub.cwa.json"
    manifest.write_text('{"action": "import", "client_ref": "r1", "uploaded_by": 3, "source": "x"}')
    assert ib.eligible(str(book), s)
    rest = {"libraries": None, "kept_original": False}
    assert ib.import_manifest(str(book)) == {"client_ref": "r1", "uploaded_by": 3, **rest}
    manifest.write_text('{"action": "import", "uploaded_by": true}')
    assert ib.import_manifest(str(book)) == {"client_ref": None, "uploaded_by": None, **rest}
    manifest.write_text('{"action": "add_format", "book_id": 4}')
    assert not ib.eligible(str(book), s)
    manifest.write_text("{not json")
    assert not ib.eligible(str(book), s)


@pytest.fixture
def requests_log(monkeypatch):
    """Stands in for cwa_external_downloads and the web app notification."""
    import types
    log = {"recorded": [], "notified": []}
    ext = types.ModuleType("cwa_external_downloads")

    def record_import(ref, book_id=None, error=None):
        log["recorded"].append((ref, book_id, error))
        return ref != "unknown"
    ext.record_import = record_import
    proc = types.ModuleType("ingest_processor")
    proc.NOT_IMPORTED = "not imported"
    proc.notify_request_imported = lambda ref: log["notified"].append(ref)
    proc.notify_requests_waiting = lambda: None
    monkeypatch.setitem(sys.modules, "cwa_external_downloads", ext)
    monkeypatch.setitem(sys.modules, "ingest_processor", proc)
    return log


def _manifest(env, name, body):
    (env.ingest / (name + ".cwa.json")).write_text(body)


def _wait(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


def test_download_requests_settle_in_the_batch(env, monkeypatch, requests_log):
    opened = []
    monkeypatch.setattr(ij, "notify_open_requests", lambda: opened.append(1))
    ids = _enqueue(env, ["req.epub", "dup-req.epub", "bad-req.epub", "plain.epub"])
    _manifest(env, "req.epub", '{"action": "import", "client_ref": "r-ok"}')
    _manifest(env, "dup-req.epub", '{"action": "import", "client_ref": "r-dup"}')
    _manifest(env, "bad-req.epub", '{"action": "import", "client_ref": "r-bad"}')
    _run(env)
    assert len(env.writer.calls) == 1 and len(env.writer.calls[0][0]) == 4   # one batch, no per-file
    assert _calls(env) == [] or all("post-import" in c for c in _calls(env))
    rec = {ref: (book_id, error) for ref, book_id, error in requests_log["recorded"]}
    assert rec["r-ok"][0] is not None and rec["r-ok"][1] is None
    assert rec["r-dup"] == (7, None)                          # maps to the book already there
    assert rec["r-bad"][0] is None and "calibre said no" in rec["r-bad"][1]
    assert _wait(lambda: sorted(requests_log["notified"]) == ["r-dup", "r-ok"])
    left = sorted(p.name for p in env.ingest.iterdir())
    assert left == ["bad-req.epub.cwa.failed.json"]           # kept for the failed request only
    assert opened == [1]                                      # plain.epub had no manifest
    store = JobStore(env.db)
    assert store.get(ids["req.epub"]).state == "done"
    assert store.get(ids["bad-req.epub"]).state == "failed"
    store.close()


def test_only_request_books_do_not_ask_for_title_matching(env, monkeypatch, requests_log):
    opened = []
    monkeypatch.setattr(ij, "notify_open_requests", lambda: opened.append(1))
    _enqueue(env, ["one.epub"])
    _manifest(env, "one.epub", '{"action": "import", "client_ref": "r1"}')
    _run(env)
    assert opened == []
    assert list(env.ingest.iterdir()) == []


def test_add_format_manifest_still_goes_per_file(env, requests_log):
    _enqueue(env, ["fmt.epub"])
    _manifest(env, "fmt.epub", '{"action": "add_format", "book_id": 3}')
    _run(env)
    assert env.writer.calls == []
    assert _calls(env) == [str(env.ingest / "fmt.epub")]


def test_every_import_is_remembered_by_file_name(env, monkeypatch):
    # Download sources find their book by the delivered file name, so the batch
    # records it even with "Prevent exact duplicate imports" off (no hash then).
    seen = []
    monkeypatch.setattr(ib, "record_hashes", lambda imported: seen.extend(imported))
    _enqueue(env, ["named.epub", "dup-named.epub"])
    _run(env)
    assert [(sha, book_id, name) for sha, _size, book_id, name in seen] == [("", 101, "named.epub")]
    assert seen[0][1] > 0


def test_a_kept_original_gets_no_backup_and_no_leftover_manifest(env):
    """A copy from the originals folder (kept_originals.py): the file itself is the backup."""
    ids = _enqueue(env, ["sub/kept.epub", "dropped.epub"])
    manifest = env.ingest / "sub" / "kept.epub.cwa.json"
    manifest.write_text('{"action": "import", "kept_original": true}')
    _run(env, lanes=("writer",))
    store = JobStore(env.db)
    assert [store.get(i).state for i in ids.values()] == ["done", "done"]
    store.close()
    backups = [p.name for p in (env.cfg / "processed_books" / "imported").iterdir()]
    assert backups == ["dropped.epub"]
    assert not manifest.parent.exists()


def test_books_go_into_their_libraries(env, monkeypatch, requests_log):
    """The whole batch in one call: a file's folder, its upload's choice, and copies of a book
    that is already here."""
    import library_books
    con = sqlite3.connect(env.cfg / "app.db")
    con.execute("CREATE TABLE user (id INTEGER PRIMARY KEY, name TEXT, is_child BOOLEAN, check_uploads BOOLEAN)")
    con.execute("CREATE TABLE library (id INTEGER PRIMARY KEY, name TEXT, owner_id INTEGER)")
    con.execute("CREATE TABLE library_settings (id INTEGER PRIMARY KEY, loose_to_all BOOLEAN)")
    con.execute("CREATE TABLE library_trust (user_id INTEGER, from_user_id INTEGER)")
    con.executemany("INSERT INTO user VALUES (?, ?, 0, 1)", [(5, "anna"), (6, "bob")])
    con.executemany("INSERT INTO library VALUES (?, ?, ?)", [(1, "", 5), (2, "Kids", None), (3, "", 6)])
    con.commit()
    con.close()
    monkeypatch.setattr(ij.paths, "app_db_path", lambda: str(env.cfg / "app.db"))
    module = type("W", (), {"get_writer": staticmethod(lambda lib: env.writer),
                            "library_db_path": staticmethod(lambda lib: "m.db")})
    monkeypatch.setattr(ib, "writer_module", lambda: module)
    calls = []
    monkeypatch.setattr(library_books, "record", lambda app_db, metadata_db, entries: calls.append(entries))
    _enqueue(env, ["Kids/a.epub", "up.epub", "Kids/dup1.epub", "top.epub", "bad.epub"])
    _manifest(env, "up.epub", '{"action": "import", "uploaded_by": 5, "libraries": [2, 3]}')
    _run(env)
    (entries,), place = calls, library_books.Place
    assert sorted((e["existing"], tuple(e["place"])) for e in entries) == [
        (False, tuple(place((1, 3)))),
        (False, tuple(place((2,), (), None, "folder"))),
        (False, tuple(place((2,), (3,), 5, "web"))),
        (True, tuple(place((2,), (), None, "folder")))]
    assert (env.ingest / "Kids").is_dir()  # a library's own folder stays


def test_a_batch_goes_on_the_review_list_once(env, monkeypatch, requests_log):
    import book_review
    calls = []
    monkeypatch.setattr(ib, "writer_module", lambda: type("W", (), {
        "get_writer": staticmethod(lambda lib: env.writer), "library_db_path": staticmethod(lambda lib: "m.db")}))
    monkeypatch.setattr(book_review, "record_imports", lambda entries, db: calls.append((entries, db)))
    _enqueue(env, ["one.epub", "asked.epub", "dup.epub", "bad.epub"])
    _manifest(env, "asked.epub", '{"action": "import", "client_ref": "r1"}')
    _run(env)
    (entries, db), = calls                       # one call for the whole batch
    assert db == "m.db"
    assert {(e["filename"], e["source"], e["merged"]) for e in entries} == {
        ("one.epub", "folder", False), ("asked.epub", "request", False)}   # no duplicate, no failure
    assert all(isinstance(e["book_id"], int) for e in entries)


def test_the_review_list_neither_stops_ingest_nor_wakes_the_post_import_step(env, monkeypatch):
    import book_review

    def broken(*_a):
        raise RuntimeError("app.db is on fire")
    monkeypatch.setattr(book_review, "record_imports", broken)
    monkeypatch.setattr(ib, "post_import_needed", lambda *a: False)
    ids = _enqueue(env, ["one.epub"])
    _run(env)
    store = JobStore(env.db)
    assert store.get(ids["one.epub"]).state == "done"
    assert store.list(kind=ij.POST_IMPORT_KIND) == []
    store.close()


def test_a_batch_that_cannot_be_held_is_not_imported(env, monkeypatch):
    import book_review

    def refuse(_db):
        raise book_review.HoldError("app.db is locked")
    monkeypatch.setattr(book_review, "begin_import", refuse)
    ids = _enqueue(env, ["one.epub", "two.epub"])
    _run(env)
    assert env.writer.calls == []
    store = JobStore(env.db)
    assert {store.get(i).state for i in ids.values()} == {"queued"}    # both try again
    store.close()
    assert len(list(env.ingest.iterdir())) == 2


def test_a_batch_is_hidden_before_it_is_imported_and_settled_after_its_rows(env, monkeypatch):
    import book_review
    order = []
    monkeypatch.setattr(book_review, "begin_import", lambda db: order.append("begin"))
    monkeypatch.setattr(book_review, "record_imports", lambda entries, db: order.append("rows"))
    monkeypatch.setattr(book_review, "settle_import", lambda db: order.append("settle"))
    add = env.writer.add_books
    monkeypatch.setattr(env.writer, "add_books", lambda *a, **k: order.append("import") or add(*a, **k))
    _enqueue(env, ["one.epub"])
    _run(env)
    assert order[-4:] == ["begin", "import", "rows", "settle"]
