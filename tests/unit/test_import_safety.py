# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""An import cut off by a crash or a power cut loses no book and adds none twice."""

import errno
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import import_safety  # noqa: E402
import original_uploads  # noqa: E402
from cwa_db import CWA_DB  # noqa: E402

pytestmark = pytest.mark.unit


class Env:
    def __init__(self, tmp):
        self.library, self.ingest = tmp / "library", tmp / "ingest"
        self.library.mkdir()
        self.ingest.mkdir()
        self.db = str(self.library / "metadata.db")
        with sqlite3.connect(self.db) as con:
            con.executescript("""
                CREATE TABLE books (id INTEGER PRIMARY KEY, path TEXT, uuid TEXT, has_cover INTEGER, title TEXT);
                CREATE TABLE data (book INTEGER, format TEXT, uncompressed_size INTEGER, name TEXT);
                CREATE TABLE library_id (uuid TEXT);
                INSERT INTO library_id VALUES ('lib');""")

    def drop(self, name, data=b"the book"):
        file = self.ingest / name
        file.write_bytes(data)
        return str(file)

    def book(self, book_id, data=b"the book", size=None, cover=0, title="a"):
        folder = self.library / "Ann" / f"Book ({book_id})"
        folder.mkdir(parents=True)
        (folder / "Book - Ann.pdf").write_bytes(data)
        with sqlite3.connect(self.db) as con:
            con.execute("INSERT INTO books VALUES (?, ?, ?, ?, ?)",
                        (book_id, f"Ann/Book ({book_id})", f"u{book_id}", cover, title))
            con.execute("INSERT INTO data VALUES (?, 'PDF', ?, 'Book - Ann')", (book_id, size or len(data)))
        return folder / "Book - Ann.pdf"

    def note(self, path):
        import_safety.note(path, self.db)

    def unfinished(self, path):
        return import_safety.unfinished(path, path, "pdf", self.db, str(self.library))

    def on_disk(self, *ids):
        return import_safety.on_disk(ids, self.db, str(self.library))

    def set_aside(self, path, *ids):
        return import_safety.set_aside(path, ids, str(self.ingest))

    def settle(self, after=0.0):
        return import_safety.settle(str(self.ingest), self.db, str(self.library), after)

    def recover(self):
        import_safety.recover(str(self.ingest), self.db, str(self.library))

    def notes(self):
        return os.listdir(import_safety._notes_dir())

    def files(self):
        return sorted(str(p.relative_to(self.ingest)) for p in self.ingest.rglob("*") if p.is_file())


@pytest.fixture
def env(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    monkeypatch.setenv("CWA_IMPORTS_SETTLED", "1")
    monkeypatch.setattr(import_safety, "_boot", lambda: "before")
    CWA_DB().close()
    return Env(tmp_path)


# ── the same file again after a crash ─────────────────────────────────────

def test_a_book_added_right_before_the_crash_is_found(env):
    env.book(1)                       # the same bytes, but from before
    path = env.drop("a.pdf")
    assert env.unfinished(path) is None
    env.note(path)
    assert env.unfinished(path) is None
    env.book(2)
    env.note(path)                    # the second try keeps the first one's note
    assert env.unfinished(path) == (2, False, False)
    os.remove(path)
    import_safety.forget(path)
    assert env.unfinished(env.drop("a.pdf")) is None


def test_a_whole_book_with_an_empty_cover_is_marked_too(env):
    path = env.drop("a.pdf")
    env.note(path)
    (env.book(1, cover=1).parent / "cover.jpg").write_bytes(b"")
    assert env.unfinished(path) == (1, True, False)


def test_a_book_converted_again_after_the_crash_is_found(env):
    """Each conversion writes another random id into the book, so its bytes and size change."""
    path = env.drop("a.txt", b"the text")

    def convert(data):
        file = env.library.parent / "a.pdf"
        file.write_bytes(data)
        return str(file)

    def try_to_add(data):
        file = convert(data)
        found = import_safety.unfinished(path, file, "pdf", env.db, str(env.library))
        import_safety.note(path, env.db, made=file)
        return found

    env.book(1, b"first try")                                        # somebody's, from before
    assert try_to_add(b"first try") is None                          # cut off before it was added
    assert try_to_add(b"second try!") is None
    env.book(2, b"another!!!!")                                      # as long as the second, not its bytes
    assert try_to_add(b"third") is None
    env.book(3, b"second try!")                                      # cut off right after
    assert try_to_add(b"a fourth try") == (3, False, False)
    assert try_to_add(b"5") == (3, False, False)                     # and once more

    os.truncate(env.library / "Ann" / "Book (3)" / "Book - Ann.pdf", 0)
    assert try_to_add(b"sixth") == (3, True, False)                  # a power cut left it empty
    import_safety.forget(path)
    assert try_to_add(b"second try!") is None


def _processor(env, name, monkeypatch, **settings):
    import ingest_processor
    monkeypatch.setattr(ingest_processor.book_review, "begin_import", lambda _db: None)
    monkeypatch.setattr(ingest_processor.book_review, "settle_import", lambda _db: None)
    nbp = object.__new__(ingest_processor.NewBookProcessor)
    nbp.filepath, nbp.filename, nbp.metadata_db = env.drop(name, b"the text"), name, env.db
    nbp.library_dir, nbp.calibre_env, nbp.import_busy = str(env.library), {}, False
    nbp.staging_dir = nbp.tmp_conversion_dir = str(env.library.parent / "tmp") + "/"
    os.makedirs(nbp.staging_dir)
    nbp.input_format, nbp.target_format, nbp.is_kindle_epub_fixer = "txt", "epub", False
    nbp.cwa_settings = {"auto_ingest_automerge": "new_record", **settings}
    nbp.failed = []
    nbp.backup = lambda path, backup_type: nbp.failed.append((path, backup_type))
    return ingest_processor, nbp


def _tries(nbp, attempt):
    """What each of four tries of the same file leads to: another try, or the failed imports."""
    outcomes = []
    for _ in range(4):
        nbp.import_busy, nbp.failed = False, []
        attempt()
        assert nbp.import_busy != bool(nbp.failed)
        outcomes.append("again" if nbp.import_busy else "failed")
    return outcomes


@pytest.mark.parametrize("code,outcomes", [(-9, ["again", "again", "failed", "failed"]), (1, ["failed"] * 4)])
@pytest.mark.parametrize("step", ["add", "add_format"])
def test_a_file_is_tried_again_when_the_system_ends_calibredb(env, monkeypatch, step, code, outcomes):
    ip, nbp = _processor(env, "a.pdf", monkeypatch)
    env.book(1, b"another book")

    def ended(*_args, **_kwargs):
        raise ip.WriterError(f"calibredb failed (exit {code})", returncode=code)
    nbp.library_writer = lambda: type("Writer", (), {"add_book": ended, "add_format": ended})
    assert _tries(nbp, lambda: nbp.add_book_to_library(nbp.filepath) if step == "add"
                  else nbp.add_format_to_book(1, nbp.filepath)) == outcomes
    if code == -9 and step == "add":
        env.book(2, b"the text")      # one of them had got that far
        assert env.unfinished(nbp.filepath) == (2, False, False)


@pytest.mark.parametrize("code,outcomes", [(-9, ["again", "again", "failed", "failed"]), (1, ["failed"] * 4)])
def test_a_file_is_tried_again_when_the_system_ends_its_conversion(env, monkeypatch, code, outcomes):
    ip, nbp = _processor(env, "a.txt", monkeypatch)

    def ended(cmd, **_kwargs):
        raise subprocess.CalledProcessError(code, cmd)
    monkeypatch.setattr(ip.subprocess, "run", ended)
    monkeypatch.setattr(ip.paths, "calibre_convert_args", lambda *_a: [])
    assert _tries(nbp, nbp.convert_book) == outcomes


def test_a_wanted_second_copy_is_never_taken_for_the_first(env):
    path = env.drop("b.pdf")
    env.note(path)
    env.book(1)
    original_uploads.record("", 8, [1], "pdf", "a.pdf", env.db)      # a.pdf's import made it, and finished
    assert env.unfinished(path) is None
    env.book(2, data=b"other..!")                                    # same size, other bytes
    assert env.unfinished(path) is None
    env.book(3)
    original_uploads.record("", 8, [3], "pdf", "b.pdf", env.db)      # crashed after that was recorded
    assert env.unfinished(path) == (3, False, False)


def test_another_file_of_the_same_name_is_not_the_noted_one(env):
    path = env.drop("a.pdf")
    env.note(path)
    env.book(1)
    os.utime(path, (1_700_000_000, 1_700_000_000))
    assert env.unfinished(path) is None


def test_a_book_cut_short_by_a_power_cut_is_found_and_marked(env):
    path = env.drop("a.pdf")
    env.note(path)
    env.book(1, data=b"", size=8)
    assert env.unfinished(path) == (1, True, False)
    env.book(2, data=b"", size=8)     # a second copy's: each file takes one
    assert env.unfinished(path) == (1, True, False)


def test_a_book_that_calibredb_only_began_is_told_apart(env):
    path = env.drop("a.pdf")
    env.note(path)
    with sqlite3.connect(env.db) as con:
        con.execute("INSERT INTO books VALUES (1, '', 'u1', 0, 'a')")
    assert env.unfinished(path) == (1, True, True)                    # only a title: removed, added again
    with sqlite3.connect(env.db) as con:                              # the next file's: removed in turn
        con.execute("INSERT INTO books VALUES (2, '', 'u2', 0, 'b')")
    assert env.unfinished(path) == (1, True, True)
    with sqlite3.connect(env.db) as con:
        con.execute("DELETE FROM books WHERE id = 2")
        con.execute("UPDATE books SET path = 'Ann/Book (1)'")
    assert env.unfinished(path) == (1, True, False)                   # only the file is missing


def test_a_book_added_by_hand_after_the_crash_never_gets_the_file(env):
    path = env.drop("a.pdf")
    env.note(path)
    with sqlite3.connect(env.db) as con:
        con.execute("INSERT INTO books VALUES (1, 'Ann/Other (1)', 'u1', 0, 'Other')")
    env.book(2, b"", size=8, title="Another file's")
    assert env.unfinished(path) is None
    env.book(3, b"the b", size=8, title="Own title")                  # holds the start of it
    assert env.unfinished(path) == (3, True, False)


def test_the_title_that_calibre_reads_tells_a_damaged_book(env):
    path = env.drop("a.pdf")
    env.note(path)
    env.book(1, b"", size=8, title="Own title")
    assert env.unfinished(path) is None
    assert import_safety.unfinished(path, path, "pdf", env.db, str(env.library), lambda: "Own title") == (1, True, False)


def test_a_library_that_calibredb_was_killed_in_is_read_again(env):
    path = env.drop("a.pdf")
    env.note(path)
    env.book(1)
    subprocess.run([sys.executable, "-c", """
import os, sqlite3, sys
con = sqlite3.connect(sys.argv[1], isolation_level=None)
con.execute("PRAGMA cache_size=2")
con.execute("BEGIN")
con.execute("DELETE FROM books")
con.executemany("INSERT INTO books (title) VALUES (?)", (("x" * 200,) for _ in range(5000)))
os.kill(os.getpid(), 9)""", env.db], check=False)
    assert os.path.getsize(env.db + "-journal")
    assert env.unfinished(path) == (1, False, False) and not os.path.exists(env.db + "-journal")


def test_notes_of_files_that_are_gone_are_cleared(env, tmp_path):
    path, other = env.drop("a.pdf"), env.drop("b.pdf")
    env.note(path)
    env.note(other)
    import_safety.note_batch({path: "u1"})
    os.remove(path)
    env.settle()
    assert os.listdir(tmp_path / "config" / ".cwa_unfinished_imports") == [os.path.basename(import_safety._note_file(other))]


def test_trouble_with_the_notes_never_stops_an_import(env, tmp_path):
    (tmp_path / "config" / ".cwa_unfinished_imports").write_text("in the way")
    path = env.drop("a.pdf")
    env.note(path)
    assert env.unfinished(path) is None
    import_safety.forget(path)
    import_safety.note(path, "/nonexistent/metadata.db")


# ── on the disk ───────────────────────────────────────────────────────────

def _fsync(monkeypatch, error=None):
    done, real = [], os.fsync

    def fsync(fd):
        done.append(os.readlink(f"/proc/self/fd/{fd}"))
        if error:
            raise OSError(error, os.strerror(error))
        real(fd)
    monkeypatch.setattr(import_safety.os, "fsync", fsync)
    return done


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc")
@pytest.mark.parametrize("count", [1, 12])
def test_the_books_files_folders_and_rows_are_waited_for(env, monkeypatch, count):
    files = [str(env.book(n)) for n in range(1, count + 1)]
    Path(env.db + "-wal").write_bytes(b"")
    done = _fsync(monkeypatch)
    monkeypatch.setattr(import_safety, "_sync_file_system", lambda folder: None)
    assert env.on_disk(*range(1, count + 1), None)
    folders = {os.path.dirname(f) for f in files}
    assert set(done) == {*files, *folders, str(env.library / "Ann"), env.db + "-wal"}
    assert env.db not in done         # closing it would drop SQLite's locks


@pytest.mark.parametrize("error, ok", [(errno.EINVAL, True), (errno.ENOTSUP, True), (errno.EIO, False), (errno.ENOSPC, False)])
def test_only_a_disk_error_keeps_the_ingest_file(env, monkeypatch, error, ok):
    env.book(1)
    _fsync(monkeypatch, error)
    assert env.on_disk(1) is ok


@pytest.mark.parametrize("answer", [True, False])
def test_a_batch_waits_for_its_file_system_once(env, monkeypatch, answer):
    for n in range(1, 13):
        env.book(n)
    done, asked = _fsync(monkeypatch), []
    monkeypatch.setattr(import_safety, "_sync_file_system", lambda folder: asked.append(folder) or answer)
    assert env.on_disk(*range(1, 13)) is answer
    assert asked == [str(env.library)] and done == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_a_fuse_file_system_is_not_trusted_with_a_sync(tmp_path, monkeypatch):
    assert import_safety._sync_file_system(str(tmp_path)) in (True, None)
    assert import_safety._sync_file_system(str(tmp_path / "gone")) is None
    device = os.stat(tmp_path).st_dev
    mounts = tmp_path / "mountinfo"
    mounts.write_text(f"36 35 {os.major(device)}:{os.minor(device)} / /mnt rw - fuse.mergerfs a:b rw\n")
    real = open
    monkeypatch.setattr("builtins.open", lambda file, *a, **kw: real(mounts if file == "/proc/self/mountinfo" else file, *a, **kw))
    assert import_safety._sync_file_system(str(tmp_path)) is None


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc")
def test_deleted_ingest_files_stay_deleted(env, monkeypatch):
    done = _fsync(monkeypatch)
    import_safety.gone([str(env.ingest / "a.pdf"), str(env.ingest / "Kids" / "New" / "b.pdf")])
    assert done == [str(env.ingest)]


def test_no_book_or_no_library_is_nothing_to_wait_for(env):
    assert env.on_disk() and env.on_disk(None) and env.on_disk(99)
    assert import_safety.on_disk([1], "/nonexistent/metadata.db", "/nonexistent")


# ── set aside until the book is on the disk ──────────────────────────────
def test_an_imported_file_is_deleted_once_its_book_is_stored(env, monkeypatch):
    os.mkdir(env.ingest / "Kids")
    path = env.drop("Kids/a.pdf")
    env.note(path)
    env.book(1)
    assert env.set_aside(path, 1, None)
    assert not os.path.exists(path) and len(env.files()) == 1 and not env.files()[0].endswith(".pdf")
    assert env.settle(after=40) and len(env.files()) == 1 and env.notes()          # too early
    with monkeypatch.context() as broken:
        broken.setattr(import_safety, "on_disk", lambda *_a: False)
        assert not env.settle() and len(env.files()) == 1                          # a disk error keeps it
    assert env.settle() and os.listdir(env.ingest) == ["Kids"] and not env.notes()


def test_files_are_deleted_when_the_import_is_over_or_after_ten_minutes(env, monkeypatch):
    now = import_safety.time.time()
    monkeypatch.setattr(import_safety.time, "time", lambda: now)
    env.book(1)
    env.set_aside(env.drop("a.pdf"), 1)
    now += 60
    env.set_aside(env.drop("b.pdf"), 1)
    assert env.settle(after=40) and len(env.files()) == 2      # b.pdf just came in
    now += 550
    env.set_aside(env.drop("c.pdf"), 1)
    assert env.settle(after=40) and not env.files()


def test_without_a_worker_to_delete_it_the_file_stays_where_it_is(env, monkeypatch):
    path = env.drop("a.pdf")
    assert not env.set_aside(path)                                                 # no book
    with monkeypatch.context() as mounted:
        mounted.setattr(import_safety.os, "rename", lambda *_a: (_ for _ in ()).throw(OSError(errno.EXDEV, "no")))
        assert not env.set_aside(path, 1)
    monkeypatch.delenv("CWA_IMPORTS_SETTLED", raising=False)
    assert not env.set_aside(path, 1) and env.files() == ["a.pdf"]


@pytest.mark.parametrize("damage", ["none", "empty", "no row"])
def test_after_a_power_cut_only_files_of_damaged_books_come_back(env, monkeypatch, damage):
    path = env.drop("a.pdf")
    manifest = env.drop("a.pdf.cwa.json", b'{"action": "import", "uploaded_by": 3}')
    env.note(path)
    if damage != "no row":
        env.book(1, b"" if damage == "empty" else b"the book", size=8)
    env.set_aside(path, 1)
    os.remove(manifest)
    env.recover()
    assert not os.path.exists(path)                    # only the container restarted
    monkeypatch.setattr(import_safety, "_boot", lambda: "after")
    env.recover()
    if damage == "none":
        assert not os.path.exists(path) and env.settle() and not env.files()
        return
    assert env.files() == ["a.pdf", "a.pdf.cwa.json"]
    assert env.unfinished(path) == ((1, True, False) if damage == "empty" else None)


def test_a_batched_file_that_comes_back_is_linked_to_its_book(env, monkeypatch):
    whole, short, new = (env.drop(n) for n in ("a.epub", "b.epub", "c.epub"))
    import_safety.note_batch({whole: "u1", short: "u2", new: "u3"})
    env.book(1)
    env.book(2, b"", size=8)
    env.recover()
    assert not import_safety.noted(whole)              # the job itself tries again
    monkeypatch.setattr(import_safety, "_boot", lambda: "after")
    env.recover()
    assert env.unfinished(whole) == (1, False, False) and env.unfinished(short) == (2, True, False)
    assert not import_safety.noted(new)


def test_a_file_never_replaces_a_newer_one_when_it_comes_back(env, monkeypatch):
    env.set_aside(env.drop("a.pdf"), 1)
    env.drop("a.pdf", b"another")
    monkeypatch.setattr(import_safety, "_boot", lambda: "after")
    env.recover()
    assert env.files() == ["a (2).pdf", "a.pdf"] and (env.ingest / "a.pdf").read_bytes() == b"another"


@pytest.mark.parametrize("empty", [True, False])
@pytest.mark.parametrize("found, expected", [(b"a picture", b"a picture"), (b"", None)])
def test_a_lost_cover_is_made_again(env, monkeypatch, found, expected, empty):
    cover = env.book(1, cover=1).parent / "cover.jpg"
    if empty:
        cover.write_bytes(b"")
    path = env.drop("a.pdf")
    env.set_aside(path, 1)
    monkeypatch.setattr(import_safety, "_boot", lambda: "after")
    env.recover()
    assert env.unfinished(path) == (1, True, False)
    monkeypatch.setattr(import_safety.subprocess, "run", lambda cmd, **_kw: Path(cmd[-1]).write_bytes(found))
    import_safety.restore_cover(1, path, env.db, str(env.library))
    left = sorted(p.name for p in cover.parent.iterdir())
    assert left == (["Book - Ann.pdf", "cover.jpg"] if expected else ["Book - Ann.pdf"])
    assert (cover.read_bytes() if cover.exists() else None) == expected


def test_a_book_that_a_nas_lost_is_repaired_without_a_restart(env, monkeypatch):
    monkeypatch.setattr(import_safety, "_LOOK_AGAIN", 0)
    paths = [env.drop(f"{n}.pdf") for n in "abcd"]
    env.book(1).write_bytes(b"")                       # lost
    env.book(2).unlink()                               # lost
    env.book(3).write_bytes(b"smalle")                 # edited since
    for i, path in enumerate(paths, 1):                # 4: deleted since
        os.utime(path, (1000, 1000))
        env.set_aside(path, i)
    assert env.settle() and env.files() == ["a.pdf", "b.pdf"]
    assert all(os.stat(path).st_mtime > 1000 for path in paths[:2])      # new to the watcher
    assert env.unfinished(paths[0]) == (1, True, False) and env.unfinished(paths[1]) == (2, True, False)


def test_a_file_whose_book_is_lost_again_goes_to_the_failed_imports(env, monkeypatch, tmp_path):
    monkeypatch.setattr(import_safety, "_LOOK_AGAIN", 0)
    path = env.drop("a.pdf")
    env.book(1).unlink()
    for expected in (["a.pdf"], []):
        env.set_aside(path, 1)
        assert env.settle() and env.files() == expected
    failed = import_safety.paths.processed_books_dir("failed", "a.pdf")
    assert open(failed, "rb").read() == b"the book" and env.notes() == []


def test_a_library_folder_that_is_not_there_right_now_loses_no_book(env, monkeypatch, tmp_path):
    monkeypatch.setattr(import_safety, "_LOOK_AGAIN", 0)
    env.set_aside(env.drop("a.pdf"), 1)
    file = env.book(1)
    empty = tmp_path / "elsewhere"
    empty.mkdir()
    assert not import_safety.settle(str(env.ingest), env.db, str(empty), 0.0)
    assert len(env.files()) == 1 and "a.pdf" not in env.files()
    assert file.exists() and env.settle() and env.files() == []


def test_a_stub_that_another_import_finished_stays(env):
    with sqlite3.connect(env.db) as con:
        con.execute("INSERT INTO books VALUES (1, '', 'u1', 0, 'a')")
    import_safety.check_stub(1, env.db)
    env.book(2)
    for book_id in (2, 3):
        with pytest.raises(import_safety.NotAStub):
            import_safety.check_stub(book_id, env.db)
