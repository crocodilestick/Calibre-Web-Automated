# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for cps.library.writer against a stand-in calibredb.

The stand-in records its arguments and can succeed, report a locked database, hang with a
child process, or take a while, so the tests cover the contract without real calibre.
"""

import json
import multiprocessing
import os
import stat
import sys
import textwrap
import time
from pathlib import Path

import pytest

from cps.library import writer as w

pytestmark = pytest.mark.unit

FAKE = textwrap.dedent(r'''
    #!{python}
    import json, os, subprocess, sys, time
    log = os.environ["FAKE_LOG"]
    mode = os.environ.get("FAKE_MODE", "ok")
    with open(log, "a") as fh:
        fh.write(json.dumps({{"argv": sys.argv[1:], "start": time.time()}}) + "\n")
    if mode == "locked":
        print("apsw.BusyError: database is locked"); sys.exit(1)
    if mode == "locked twice" and sum('"argv"' in line for line in open(log)) < 3:
        print("apsw.BusyError: database is locked"); sys.exit(1)
    if mode == "fail":
        print("No book with id 99"); sys.exit(1)
    if mode == "hang":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        open(os.environ["FAKE_CHILD"], "w").write(str(child.pid))
        time.sleep(60)
    if mode == "slow":
        time.sleep(0.3)
    cmd = sys.argv[1]
    if cmd == "add":
        print("Added book ids: 7, 8")
    elif cmd == "list":
        print(json.dumps([{{"id": 1, "formats": ["/lib/a/b.epub", "/lib/a/b.azw3"]}}, {{"id": 2, "formats": []}}]))
    elif cmd == "show_metadata":
        print("Warning: some plugin noise")
        print('<?xml version="1.0"?><package><metadata/></package>')
    elif cmd == "export":
        to = sys.argv[sys.argv.index("--to-dir") + 1]
        os.makedirs(os.path.join(to, "x"), exist_ok=True)
        open(os.path.join(to, "x", "metadata.opf"), "w").write("<package/>")
    with open(log, "a") as fh:
        fh.write(json.dumps({{"end": time.time()}}) + "\n")
''')


@pytest.fixture
def fake(tmp_path, monkeypatch):
    script = tmp_path / "calibredb"
    script.write_text(FAKE.format(python=sys.executable).lstrip())
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "calls.jsonl"
    env = dict(os.environ, FAKE_LOG=str(log), FAKE_CHILD=str(tmp_path / "child.pid"))
    library = tmp_path / "library"
    library.mkdir()

    def make(mode="ok", **options):
        env["FAKE_MODE"] = mode
        return w.CalibredbWriter(library, calibredb=str(script), env=dict(env),
                                 lock_dir=tmp_path / "locks", **options)

    def calls():
        return [json.loads(line)["argv"] for line in log.read_text().splitlines()
                if "argv" in line]

    make.calls = calls
    make.library = library
    make.tmp = tmp_path
    return make


def test_add_book_returns_ids_and_passes_options(fake):
    result = fake().add_book("/in/book.epub", automerge="overwrite", title="T", authors="A")
    assert result.book_ids == [7, 8]
    argv = fake.calls()[0]
    assert argv[:4] == ["add", "/in/book.epub", "--automerge", "overwrite"]
    assert ["--title", "T"] == argv[4:6] and ["--authors", "A"] == argv[6:8]
    assert argv[-2:] == ["--with-library", str(fake.library)]


def test_add_book_rejects_unknown_automerge(fake):
    with pytest.raises(ValueError):
        fake().add_book("/in/book.epub", automerge="sometimes")


def test_locked_database_is_reported_as_busy_and_retryable(fake):
    with pytest.raises(w.WriterError) as err:
        fake("locked").add_format(3, "/in/b.epub")
    assert err.value.busy and err.value.retryable and err.value.returncode == 1


def test_other_failures_are_not_retryable(fake):
    with pytest.raises(w.WriterError) as err:
        fake("fail").set_metadata(99, {"title": "x"})
    assert not err.value.retryable
    assert "No book with id 99" in err.value.output


def test_timeout_kills_calibredb_and_its_children(fake):
    started = time.monotonic()
    with pytest.raises(w.WriterError) as err:
        fake("hang").add_book("/in/book.epub", timeout=1)
    assert err.value.timed_out
    assert time.monotonic() - started < 15
    child = int((fake.tmp / "child.pid").read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("calibredb's child process outlived the timeout")


def test_set_metadata_builds_field_arguments_and_rejects_bad_names(fake):
    fake().set_metadata(4, {"title": "Dune", "#genre": "SF"})
    assert fake.calls()[0][:6] == ["set_metadata", "4", "--field", "title:Dune", "--field", "#genre:SF"]
    with pytest.raises(ValueError):
        fake().set_metadata(4, {"title; rm -rf": "x"})


def test_remove_and_export_and_list(fake):
    writer = fake()
    writer.remove_books([1, 2], permanent=True)
    assert fake.calls()[0][:3] == ["remove", "1,2", "--permanent"]
    opf = writer.export_opf(5, fake.tmp / "out")
    assert opf.name == "metadata.opf"
    assert writer.list_formats() == {1: ["AZW3", "EPUB"], 2: []}


@pytest.mark.parametrize("read", [
    lambda writer, out: writer.export_opf(5, out),
    lambda writer, out: writer.export_format(5, "EPUB", out, "name"),
    lambda writer, out: writer.show_metadata_opf(5),
    lambda writer, out: writer.list_formats(),
])
def test_reads_try_again_when_the_database_is_locked(fake, monkeypatch, read):
    monkeypatch.setattr(w, "READ_RETRY_WAITS", (0, 0, 0))
    read(fake("locked twice"), fake.tmp / "out")
    assert len([c for c in fake.calls() if "--with-library" in c]) == 3


def test_reads_give_up_in_the_end_and_writes_are_not_repeated(fake, monkeypatch):
    monkeypatch.setattr(w, "READ_RETRY_WAITS", (0, 0, 0))
    with pytest.raises(w.WriterError) as err:
        fake("locked").export_opf(5, fake.tmp / "out")
    assert err.value.busy and len(fake.calls()) == 4
    with pytest.raises(w.WriterError):
        fake("locked").add_format(1, "/in/b.epub")
    assert len(fake.calls()) == 5


def _write_from_other_process(library, script, env, lock_dir):
    writer = w.CalibredbWriter(library, calibredb=script, env=env, lock_dir=lock_dir)
    writer.add_format(1, "/in/b.epub")


def test_writes_are_serialised_across_processes(fake):
    writer = fake("slow")
    env = dict(writer.env)
    ctx = multiprocessing.get_context("spawn")
    others = [ctx.Process(target=_write_from_other_process,
                          args=(fake.library, writer.calibredb, env, fake.tmp / "locks"))
              for _ in range(3)]
    for p in others:
        p.start()
    writer.add_format(1, "/in/b.epub")
    for p in others:
        p.join(30)
        assert p.exitcode == 0
    events = [json.loads(line) for line in (fake.tmp / "calls.jsonl").read_text().splitlines()]
    spans, open_start = [], None
    for event in events:
        if "start" in event:
            assert open_start is None, "two calibredb commands overlapped"
            open_start = event["start"]
        else:
            spans.append((open_start, event["end"]))
            open_start = None
    assert len(spans) == 4


def test_lock_wait_gives_up_as_busy(fake):
    holder = fake()
    waiting = fake(lock_wait=0.2)
    with holder._exclusive():
        with pytest.raises(w.WriterError) as err:
            waiting.add_format(1, "/in/b.epub")
    assert err.value.busy


def test_parse_book_ids_variants():
    assert w.parse_book_ids("Added book ids: 4") == [4]
    assert w.parse_book_ids("Merged book id: 4, 5") == [4, 5]
    assert w.parse_book_ids("nothing here") == []


def test_get_writer_returns_one_instance_per_library(tmp_path):
    assert w.get_writer(tmp_path) is w.get_writer(str(tmp_path))


def test_add_book_passes_series_cover_and_identifiers(fake, tmp_path):
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"jpg")
    writer = fake()
    result = writer.add_book("/in/a.m4b", automerge="overwrite", title="T", authors="A",
                             series="S", series_index="2", languages="eng", cover=str(cover),
                             identifiers=["isbn:123", "bad", ""])
    assert result.book_ids == [7, 8]
    argv = fake.calls()[-1]
    for flag, value in (("--series", "S"), ("--series-index", "2"), ("--languages", "eng"),
                        ("--cover", str(cover)), ("--identifier", "isbn:123")):
        assert argv[argv.index(flag) + 1] == value
    assert argv.count("--identifier") == 1


def test_add_book_skips_a_missing_cover(fake):
    fake().add_book("/in/a.m4b", cover="/nope/cover.jpg")
    assert "--cover" not in fake.calls()[-1]


def test_list_formats_with_paths(fake):
    assert fake().list_formats(paths=True) == {1: ["/lib/a/b.epub", "/lib/a/b.azw3"], 2: []}


def test_show_metadata_opf_drops_surrounding_noise(fake):
    opf = fake().show_metadata_opf(3)
    assert opf == b'<?xml version="1.0"?><package><metadata/></package>'
    assert fake.calls()[-1][:3] == ["show_metadata", "--as-opf", "3"]


def test_exclusive_holds_the_library_lock_for_raw_writes(fake):
    holder = fake()
    waiting = fake(lock_wait=0.2)
    with holder.exclusive():
        with pytest.raises(w.WriterError) as err:
            waiting.add_format(1, "/in/b.epub")
    assert err.value.busy
    waiting.add_format(1, "/in/b.epub")  # free again afterwards


def test_split_library_shares_the_lock_with_its_database_folder(tmp_path):
    books, dbdir = tmp_path / "books", tmp_path / "config-lib"
    books.mkdir(); dbdir.mkdir()
    env = dict(os.environ, CALIBRE_OVERRIDE_DATABASE_PATH=str(dbdir / "metadata.db"))
    by_books = w.CalibredbWriter(books, env=env, lock_dir=tmp_path)
    plain_env = {k: v for k, v in os.environ.items() if k != "CALIBRE_OVERRIDE_DATABASE_PATH"}
    by_db = w.CalibredbWriter(dbdir, env=plain_env, lock_dir=tmp_path)
    assert by_books.lock_path == by_db.lock_path
    other = w.CalibredbWriter(books, env=plain_env, lock_dir=tmp_path)
    assert other.lock_path != by_db.lock_path


def test_cache_writer_add_book_with_extras_uses_calibredb(fake, monkeypatch):
    cache = w.CacheWriter.__new__(w.CacheWriter)
    plain = fake()
    cache.__dict__.update(plain.__dict__)
    monkeypatch.setattr(w.CacheWriter, "add_books",
                        lambda *a, **k: pytest.fail("extras must not go to the helper"))
    result = cache.add_book("/in/a.m4b", series="S")
    assert result.book_ids == [7, 8]
    assert fake.calls()[-1][0] == "add"


def test_calibre_tools_honour_cwa_calibre_dir(tmp_path, monkeypatch):
    """CWA_CALIBRE_DIR wins over PATH, as everywhere else (cps/paths.calibre_bin)."""
    from cps.library import writer as w
    monkeypatch.setenv("CWA_CALIBRE_DIR", str(tmp_path))
    assert w._calibre_tool("calibredb") == str(tmp_path / "calibredb")
    assert w.CalibredbWriter(tmp_path).calibredb == str(tmp_path / "calibredb")
    assert w._find_calibre_debug("calibredb") == str(tmp_path / "calibre-debug")
    monkeypatch.delenv("CWA_CALIBRE_DIR")
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert w._calibre_tool("calibredb") in ("calibredb", "/app/calibre/calibredb", "/opt/calibre/calibredb")
