# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A book in the library shares its disk space with the original it was imported from."""

import errno
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import kept_originals as ko  # noqa: E402
import shared_originals as so  # noqa: E402
from cps.library import writer as lw  # noqa: E402
from cwa_db import CWA_DB  # noqa: E402

pytestmark = pytest.mark.unit


class Env:
    def __init__(self, tmp):
        self.originals, self.library, self.config, self.ingest = (
            tmp / d for d in ("originals", "library", "config", "ingest"))
        for d in (self.originals, self.library, self.config, self.ingest):
            d.mkdir()
        with sqlite3.connect(self.library / "metadata.db") as con:
            con.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, path TEXT)")
            con.execute("CREATE TABLE data (book INTEGER, format TEXT, uncompressed_size INTEGER, name TEXT)")

    def imported(self, name, data=None, stored=None, hours_ago=0):
        """An original and the book import made of it. Returns (original, file in the library)."""
        data = data or name.encode() * 50
        original = self.originals / name
        original.write_bytes(data)
        st = original.stat()
        self.store.put(name, st.st_size, st.st_mtime_ns, so.original_uploads.sha256_file(str(original)), ko.IMPORTED)
        self.store.con.execute("UPDATE cwa_kept_originals SET seen_at = datetime('now', ?) WHERE path = ?",
                               (f"-{hours_ago} hours", name))
        return original, self.book(original.stem, original.suffix[1:], stored or data)

    def book(self, title, fmt, data):
        folder = self.library / "Ann" / title
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / f"{title} - Ann.{fmt}"
        file.write_bytes(data)
        with sqlite3.connect(self.library / "metadata.db") as con:
            book_id = con.execute("INSERT INTO books (title, path) VALUES (?, ?)", (title, f"Ann/{title}")).lastrowid
            con.execute("INSERT INTO data VALUES (?, ?, ?, ?)", (book_id, fmt.upper(), len(data), f"{title} - Ann"))
        return file

    def share(self, **kw):
        return so.share_imported(self.store.con, str(self.originals), **kw)

    def kinds(self):
        return sorted(r[0] for r in self.store.con.execute("SELECT kind FROM cwa_shared_originals"))


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path)
    for k, v in {"CWA_CONFIG_DIR": e.config, "CWA_LIBRARY_DIR": e.library, "CWA_ORIGINALS_DIR": e.originals,
                 "CWA_INGEST_DIR": e.ingest}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    CWA_DB().close()
    e.store = ko.Store()
    # Whether the test machine's own disk can make clones must not matter.
    monkeypatch.setattr(so, "_clone", _no_clones)
    yield e
    e.store.con.close()


def _no_clones(_source, _target):
    raise OSError(errno.EOPNOTSUPP, "no clones here")


def _linked(a, b):
    return os.path.samefile(a, b)


def test_hard_links_only_when_asked_and_only_for_formats_cwa_never_writes(env):
    pairs = {n: env.imported(n) for n in ("a.pdf", "b.cbz", "c.m4b", "d.epub", "e.azw3")}
    assert env.share() == 0
    assert env.kinds() == ["none"] * 5
    so.set_hard_links(env.store.con, True)          # books imported before are looked at again
    assert env.share() == 3
    assert {n for n, (a, b) in pairs.items() if _linked(a, b)} == {"a.pdf", "b.cbz", "c.m4b"}
    assert all(a.read_bytes() == b.read_bytes() for a, b in pairs.values())
    assert so.totals(env.store.con) == (3, sum(pairs[n][0].stat().st_size for n in ("a.pdf", "b.cbz", "c.m4b")))
    assert env.share() == 0
    assert not list(env.library.rglob("*" + so.TEMP_SUFFIX))


def test_clones_need_no_setting_and_keep_the_librarys_date_and_mode(env, monkeypatch):
    monkeypatch.setattr(so, "_clone", shutil.copyfile)
    original, stored = env.imported("a.epub")
    stored.chmod(0o640)
    os.utime(stored, (1000, 1000))

    def untouched():  # reading it may move the access time on
        st = original.stat()
        return st.st_ino, st.st_mode, st.st_uid, st.st_gid, st.st_nlink, st.st_size, st.st_mtime_ns

    before = untouched()
    assert env.share() == 1
    assert env.kinds() == ["clone"]
    assert not _linked(original, stored)
    assert (stored.stat().st_mode & 0o777, stored.stat().st_mtime) == (0o640, 1000)
    assert untouched() == before


def test_a_book_with_other_bytes_is_left_alone(env):
    so.set_hard_links(env.store.con, True)
    original, stored = env.imported("a.pdf", b"x" * 100, stored=b"y" * 100)
    assert env.share() == 0
    assert stored.read_bytes() == b"y" * 100 and original.read_bytes() == b"x" * 100
    assert env.kinds() == ["none"]


def test_an_original_that_changed_since_is_not_linked(env):
    so.set_hard_links(env.store.con, True)
    original, stored = env.imported("a.pdf")
    original.write_bytes(b"z" * original.stat().st_size)
    os.utime(original, (1, 1))
    assert env.share() == 0
    assert stored.read_bytes() != original.read_bytes()


def test_a_book_replaced_meanwhile_is_not_overwritten(env, monkeypatch):
    so.set_hard_links(env.store.con, True)
    _original, stored = env.imported("a.pdf")
    real = so.original_uploads.sha256_file

    def replaced_after_reading(path):
        digest = real(path)
        stored.write_bytes(b"a new edition")
        return digest
    monkeypatch.setattr(so.original_uploads, "sha256_file", replaced_after_reading)
    assert env.share() == 0
    assert stored.read_bytes() == b"a new edition"


def test_a_book_that_has_not_arrived_is_waited_for(env):
    so.set_hard_links(env.store.con, True)
    original, stored = env.imported("a.pdf")
    data = stored.read_bytes()
    with sqlite3.connect(env.library / "metadata.db") as con:
        con.execute("DELETE FROM data")
    assert env.share() == 0 and env.kinds() == []
    late = env.book("late", "pdf", data)
    assert env.share() == 1 and _linked(original, late)
    env.imported("b.pdf", hours_ago=30)              # converted, or its book is gone: given up on after a day
    with sqlite3.connect(env.library / "metadata.db") as con:
        con.execute("DELETE FROM data")
    env.share()
    assert env.kinds() == ["hard", "none"]


def test_another_mount_is_explained_and_changes_nothing(env, monkeypatch):
    so.set_hard_links(env.store.con, True)
    _original, stored = env.imported("a.pdf")
    assert so.hard_link_problem() is None

    def other_mount(*_a):
        raise OSError(errno.EXDEV, "Invalid cross-device link")
    monkeypatch.setattr(so.os, "link", other_mount)
    assert so.hard_link_problem() == "other_mount"
    assert env.share() == 0 and stored.exists()
    assert sorted(p.name for p in env.library.iterdir()) == ["Ann", "metadata.db"]


def test_the_check_leaves_an_empty_folder_empty(env):
    assert so.hard_link_problem() is None
    assert list(env.originals.iterdir()) == []


def test_a_split_library(env, tmp_path):
    books = tmp_path / "books"
    original, stored = env.imported("a.pdf")
    shutil.move(str(env.library / "Ann"), str(books / "Ann"))
    with sqlite3.connect(env.config / "app.db") as con:
        con.execute("CREATE TABLE settings (config_calibre_split INTEGER, config_calibre_split_dir TEXT)")
        con.execute("INSERT INTO settings VALUES (1, ?)", (str(books),))
    so.set_hard_links(env.store.con, True)
    assert env.share() == 1
    assert _linked(original, books / stored.relative_to(env.library))


# ── calibre replacing a linked book ───────────────────────────────────────
@pytest.fixture
def writer(env, tmp_path):
    """The real writer with a calibredb that writes into the file in place, as calibre does."""
    script = tmp_path / "calibredb"
    script.write_text(f"""#!{sys.executable}
import shutil, sqlite3, sys
args = sys.argv[1:]
con = sqlite3.connect({str(env.library / 'metadata.db')!r})
file = lambda i: {str(env.library)!r} + "/%s/%s.pdf" % con.execute("SELECT path, name FROM books JOIN data ON book = id WHERE id = ?", (i,)).fetchone()
if args[0] == "add_format":
    if "--dont-replace" not in args:
        shutil.copyfile(args[2], file(args[1]))
elif args[args.index("--automerge") + 1] == "ignore":
    print("The following books were not added as they already exist in the database:\\n  The Book\\n    " + args[1])
else:
    shutil.copyfile(args[1], file(1))
    print("Merged book ids: 1")
""")
    script.chmod(0o755)
    so.set_hard_links(env.store.con, True)
    env.pairs = [env.imported("Book.pdf"), env.imported("Other.pdf")]
    assert env.share() == 2
    new = tmp_path / "new.pdf"
    new.write_bytes(b"new edition")
    return lw.CalibredbWriter(env.library, calibredb=str(script), lock_dir=tmp_path), new


@pytest.mark.parametrize("replace", ["add_format", "import"])
def test_replacing_a_linked_book_leaves_the_original_alone(env, writer, replace):
    w, new = writer
    (original, stored), (other, other_stored) = env.pairs
    before = original.read_bytes()
    if replace == "add_format":
        w.add_format(1, new)
    else:
        assert w.add_book(new, automerge="overwrite").book_ids == [1]
    assert stored.read_bytes() == b"new edition"
    assert original.read_bytes() == before
    assert _linked(other, other_stored)              # only the replaced one is separated


def test_many_books_of_one_size_are_not_read_for_every_original(env, monkeypatch):
    for n in range(6):
        env.imported(f"book{n}.pdf", data=b"%d" % n * 500)
    so.set_hard_links(env.store.con, True)
    read, real = [], so.original_uploads.sha256_file
    monkeypatch.setattr(so.original_uploads, "sha256_file", lambda path: read.append(path) or real(path))
    assert env.share() == 6
    assert max(read.count(path) for path in read) == 2      # to compare it, and again before it is replaced
