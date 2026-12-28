# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A file leaves the ingest folder only once it is a book, a format of one, or has a copy in
processed_books/failed; it is never cut short, and never put on another book."""

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_ingest_batch  # noqa: E402
import cwa_ingest_jobs as ij  # noqa: E402
import ingest_files  # noqa: E402
import ingest_processor as ip  # noqa: E402
from cps import paths as cps_paths  # noqa: E402
from cwa_jobs import JobError  # noqa: E402

pytestmark = pytest.mark.unit

UPLOAD = "new_12_20261224_225458_816234_My Book.pdf"


# ── names and copies ─────────────────────────────────────────────────────────

def test_upload_goes_by_its_own_name(tmp_path):
    assert ingest_files.book_name("/ingest/" + UPLOAD) == "My Book.pdf"
    assert ingest_files.book_name("/ingest/new_1_dawn.epub") == "new_1_dawn.epub"
    assert ingest_files.book_name("/ingest/new_1_20261224_225458_816234_.pdf").startswith("new_1_")   # no name left
    source = tmp_path / UPLOAD
    source.write_bytes(b"pdf")
    named = ingest_files.named_copy(str(source), str(tmp_path / "named"))
    assert os.path.basename(named) == "My Book.pdf" and Path(named).read_bytes() == b"pdf"
    plain = tmp_path / "plain.pdf"
    assert ingest_files.named_copy(str(plain), str(tmp_path / "named")) == str(plain)


def test_backups_of_different_books_with_one_name_are_all_kept(tmp_path):
    source, folder = tmp_path / "book.epub", tmp_path / "imported"
    for text in ("one", "two", "one", "two"):
        source.write_text(text)
        os.utime(source, (1_700_000_000, 1_700_000_000))    # same size and time: only the content differs
        ingest_files.keep_copy(str(source), str(folder))
    assert {p.name: p.read_text() for p in folder.iterdir()} == {"book.epub": "one", "book (2).epub": "two"}


def test_backup_cut_short_leaves_nothing(tmp_path, monkeypatch):
    source, folder = tmp_path / "book.epub", tmp_path / "failed"
    source.write_text("text")

    def full(src, dst):
        Path(dst).write_text("te")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ingest_files.shutil, "copyfile", full)
    with pytest.raises(OSError):
        ingest_files.keep_copy(str(source), str(folder))
    assert list(folder.iterdir()) == []


# ── ingest_processor ─────────────────────────────────────────────────────────

class Processor(ip.NewBookProcessor):
    """The real one, without databases and calibre."""
    import_book = staticmethod(lambda nbp, original_format: None)

    def __init__(self, filepath):
        self.filepath, self.filename = filepath, os.path.basename(filepath)
        self.cwa_settings = {"auto_backup_conversions": False, "auto_backup_imports": False}
        self.ingest_ignored_formats = ["pdf"]
        self.convert_ignored_formats, self.convert_retained_formats = [], ["mobi"]
        self.supported_book_formats, self.supported_audiobook_formats = {"mobi", "epub"}, {"m4b"}
        self.target_format, self.auto_convert_on = "epub", True
        self.tmp_conversion_dir = self.ingest_folder + "_tmp/"
        os.makedirs(self.tmp_conversion_dir, exist_ok=True)
        self.metadata_db, self.library_dir = "/nonexistent/metadata.db", "/nonexistent"
        self.last_added_book_ids, self.format_book_id = [], None
        self.last_added_book_id, self.last_import_was_duplicate, self.duplicate_of = None, False, None
        self.import_busy = self.failed_copy = self.format_added = self.kept_original = False
        self.uploaded_by = None
        self.can_convert, self.input_format = self.can_convert_check()
        self.is_target_format = self.input_format == "epub"
        self.formats = []

    def is_file_in_use(self, timeout=None):
        return True

    def run_import_plugins(self):
        pass

    def refuse_drm_locked(self):
        return False

    def needs_plugin(self):
        return False

    def convert_book(self, end_format=None):
        return True, self.filepath

    def add_book_to_library(self, path, *args, original_format=None):
        type(self).import_book(self, original_format)

    def add_format_to_book(self, book_id, path):
        type(self).attached.append(book_id)
        self.format_added = True


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.delenv("CWA_IMPORTS_SETTLED", raising=False)
    ingest, failed = tmp_path / "ingest", tmp_path / "failed"
    ingest.mkdir()
    failed.mkdir()
    monkeypatch.setattr(ip, "NewBookProcessor", Processor)
    monkeypatch.setattr(ip, "initialize_runtime", lambda: True)
    monkeypatch.setattr(ip.original_uploads, "enabled", lambda settings: False)
    monkeypatch.setattr(ip, "notify_requests_waiting", lambda: None)
    monkeypatch.setattr(ip, "backup_destinations", {"failed": str(failed)})
    monkeypatch.setattr(Processor, "ingest_folder", str(ingest), raising=False)
    monkeypatch.setattr(Processor, "attached", [], raising=False)

    def go(name, import_book=lambda nbp, original_format: None):
        monkeypatch.setattr(Processor, "import_book", staticmethod(import_book))
        book = ingest / name
        book.write_bytes(b"book")
        try:
            code = ip.process(str(book))
        except RuntimeError:
            code = 1
        return code, book.exists(), [p.name for p in failed.iterdir()]
    return go


def _imports(nbp, original_format):
    nbp.last_added_book_id = 5


def _raises(nbp, original_format):
    raise RuntimeError("calibre went missing")


def test_imported_file_leaves_without_a_copy(run):
    assert run("a.epub", _imports) == (0, False, [])


@pytest.mark.parametrize("name", ["a.epub", "a.m4b"])
def test_file_that_became_no_book_is_kept_in_failed(run, name):
    assert run(name) == (0, False, [name])


def test_file_is_kept_in_failed_when_the_import_raises(run):
    assert run("a.epub", _raises) == (1, False, ["a.epub"])


def test_file_stays_when_no_copy_can_be_made(run, monkeypatch):
    def full(*args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ip.ingest_files, "keep_copy", full)
    assert run("a.epub") == (0, True, [])


def test_ignored_format_is_left_alone_in_capitals_too(run):
    assert run("A.PDF", _imports) == (0, True, [])
    assert ip.last_outcome == {"ignored": True}


def test_original_format_goes_onto_the_book_it_became(run):
    assert run("a.mobi", _imports) == (0, False, [])
    assert Processor.attached == [5]


def test_original_format_is_not_put_on_another_book(run):
    def busy(nbp, original_format):
        nbp.import_busy = True
    assert run("a.mobi", busy) == (2, True, [])          # tried again later
    assert run("a.mobi") == (0, False, ["a.mobi"])       # refused by calibre
    assert Processor.attached == []


@pytest.mark.parametrize("lsof,ready", [("p1\nf4\nar\n", True), ("", True), ("p1\nf4\naw\n", False), ("p1\nf4\nau\n", False)])
def test_file_open_for_writing_is_in_use(tmp_path, monkeypatch, lsof, ready):
    book = tmp_path / "a.epub"
    book.write_bytes(b"x")
    calls = []

    def fake(args, **kwargs):
        calls.append(args)
        return type("R", (), {"stdout": lsof})
    monkeypatch.setattr(ip.subprocess, "run", fake)
    monkeypatch.setattr(ip.time, "sleep", lambda s: None)
    nbp = ip.NewBookProcessor.__new__(ip.NewBookProcessor)
    nbp.filepath = str(book)
    assert nbp.is_file_in_use(timeout=0.05) is ready
    assert calls[0][:3] == ["lsof", "-F", "a"]


def test_kepub_epub_is_a_kepub_already(tmp_path, monkeypatch):
    monkeypatch.setattr(ip.subprocess, "run", lambda *a, **k: pytest.fail("nothing to convert"))
    book = tmp_path / "a.kepub.epub"
    book.write_bytes(b"kepub")
    nbp = ip.NewBookProcessor.__new__(ip.NewBookProcessor)
    nbp.filepath, nbp.input_format = str(book), "epub"
    nbp.tmp_conversion_dir = str(tmp_path / "tmp") + "/"
    os.mkdir(nbp.tmp_conversion_dir)
    ok, made = nbp.convert_to_kepub()
    assert ok and os.path.basename(made) == "a.kepub" and Path(made).read_bytes() == b"kepub"


def test_follow_up_calls_only_routes_that_exist(monkeypatch):
    called = []
    monkeypatch.setattr(ip, "_post_internal_endpoint", lambda path, payload=None: called.append(path) or True)
    monkeypatch.setattr(ip, "_invalidate_duplicate_cache", lambda: True)
    assert ip.run_post_batch_follow_up() == 0
    routes = "".join(p.read_text() for p in (ROOT / "cps").glob("*.py"))
    assert called and all(f"'{path}'" in routes or f'"{path}"' in routes for path in called)


# ── the job worker ───────────────────────────────────────────────────────────

def _grow(monkeypatch, book, looks):
    """Each wait between two looks at the file writes to it, for the first ``looks`` waits."""
    waits = []

    def sleep(_seconds):
        waits.append(1)
        if len(waits) <= looks:
            with open(book, "ab") as f:
                f.write(b"more")
    monkeypatch.setattr(ij.time, "sleep", sleep)
    return waits


def test_file_still_being_copied_waits_for_another_try(tmp_path, monkeypatch):
    book = tmp_path / "a.epub"
    book.write_bytes(b"x")
    _grow(monkeypatch, book, 1000)
    with pytest.raises(JobError) as e:
        ij.wait_for_stable_file(str(book))
    assert e.value.retryable


def test_file_found_by_looking_must_hold_still_longer(tmp_path, monkeypatch):
    book = tmp_path / "a.epub"
    book.write_bytes(b"x")
    waits = _grow(monkeypatch, book, 0)
    assert ij.wait_for_stable_file(str(book), source="watch")
    closed = len(waits)
    assert ij.wait_for_stable_file(str(book), source="rescan")
    assert len(waits) - closed > closed


def test_timed_out_file_stays_when_no_copy_can_be_made(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    book = tmp_path / "a.epub"
    book.write_bytes(b"x")

    def full(*args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ij.ingest_files, "keep_copy", full)
    assert ij.move_to_failed(str(book), "safety_timeout") is None and book.exists()


def test_files_that_stay_do_not_hold_up_the_follow_up(tmp_path, monkeypatch):
    monkeypatch.setattr(cwa_ingest_batch, "read_settings", lambda: {"ignored_formats": ["pdf"]})
    (tmp_path / "ignored.PDF").write_bytes(b"x")
    assert not ij.has_pending_files(str(tmp_path))
    (tmp_path / "new.epub").write_bytes(b"x")
    assert ij.has_pending_files(str(tmp_path))
    now = time.time()
    monkeypatch.setattr(ij.time, "time", lambda: now + 3600)
    assert not ij.has_pending_files(str(tmp_path))


# ── comics ───────────────────────────────────────────────────────────────────

def test_comic_pages_are_converted_as_they_are(monkeypatch):
    monkeypatch.setattr(cps_paths, "_app_db_setting", lambda name: "--margin-top 5")
    assert "--no-process" in cps_paths.calibre_convert_args("/tmp/a.epub", "/in/A.CBZ")
    assert "--no-process" not in cps_paths.calibre_convert_args("/tmp/a.epub", "/in/a.mobi")
    monkeypatch.setattr(cps_paths, "_app_db_setting", lambda name: "--dont-grayscale")
    assert "--no-process" not in cps_paths.calibre_convert_args("/tmp/a.epub", "/in/a.cbz")


def test_file_stays_when_the_disk_could_not_store_its_book(run, monkeypatch):
    asked = []
    monkeypatch.setattr(ip.import_safety, "on_disk", lambda ids, *_a: asked.append([i for i in ids if i]) or False)
    assert run("a.epub", _imports) == (0, True, []) and asked == [[5]]
