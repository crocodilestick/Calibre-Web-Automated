# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Regression tests for issue #1697.

A file in the ingest folder with an unrecognised extension (e.g. one that
lost the dot before its extension, ``A. Author - Titlepdf``) used to be
reported as processed and then deleted, with no copy kept anywhere — not
even in ``processed_books/failed``. The unsupported-format branch must back
the file up to "failed" before the cleanup in ``main()`` deletes it.
"""

import importlib
import os
import shutil
from pathlib import Path

import pytest


pytestmark = pytest.mark.unit


class _StubProcessor:
    """Minimal stand-in for NewBookProcessor, for main()'s branching only.

    Mirrors the attributes main() touches around the unsupported-format
    branch. backup()/delete_current_file() behave like the real ones for
    this path: backup copies into the failed dir, delete removes the
    ingest original.
    """

    def __init__(self, filepath, failed_dir, tmp_conversion_dir):
        self.filepath = filepath
        self.filename = os.path.basename(filepath)
        self.last_import_was_duplicate, self.duplicate_of = False, None
        self.ingest_ignored_formats = {"tmp", "part", "crdownload", "uploading"}
        self.is_target_format = False
        self.can_convert = False
        self.input_format = Path(filepath).suffix[1:].lower()
        self.auto_convert_on = True
        self.target_format = "epub"
        self.convert_ignored_formats = set()
        self.convert_retained_formats = set()
        self.tmp_conversion_dir = tmp_conversion_dir
        self._failed_dir = failed_dir
        self.backup_calls = []
        self.cwa_settings = {}
        self.import_busy = False
        self.last_added_book_id = None

    def is_file_in_use(self, timeout=None):
        return True

    @property
    def book_file(self):
        return self.filepath

    def is_ignored(self):
        return Path(self.filename).suffix[1:].lower() in self.ingest_ignored_formats

    def use_book_name(self):
        pass

    def may_leave_ingest(self):
        return True

    def run_import_plugins(self):
        pass

    def refuse_drm_locked(self):
        return False

    def needs_plugin(self):
        return False

    def is_supported_audiobook(self):
        return False

    def backup(self, input_file, backup_type):
        self.backup_calls.append((input_file, backup_type))
        shutil.copy(input_file, Path(self._failed_dir) / os.path.basename(input_file))

    def set_library_permissions(self):
        return None

    def delete_current_file(self):
        if os.path.exists(self.filepath):
            os.remove(self.filepath)


def _run_main(monkeypatch, tmp_path, filename):
    """Run ingest_processor.main() on a file with a stubbed processor.

    Returns (exit_code, stub, failed_dir, ingest_file).
    """
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts_dir))
    ingest_processor = importlib.import_module("ingest_processor")

    ingest_dir = tmp_path / "ingest"
    failed_dir = tmp_path / "failed"
    tmp_conversion_dir = tmp_path / "tmp_conv"
    ingest_dir.mkdir()
    failed_dir.mkdir()
    tmp_conversion_dir.mkdir()

    ingest_file = ingest_dir / filename
    ingest_file.write_bytes(b"not a real ebook, just bytes to keep")

    created = {}

    def _factory(filepath):
        stub = _StubProcessor(filepath, str(failed_dir), str(tmp_conversion_dir))
        created["stub"] = stub
        return stub

    monkeypatch.setattr(ingest_processor, "initialize_runtime", lambda: True)
    monkeypatch.setattr(ingest_processor, "NewBookProcessor", _factory)

    exit_code = ingest_processor.main(str(ingest_file))
    return exit_code, created["stub"], failed_dir, ingest_file


def test_unsupported_extension_is_backed_up_to_failed(monkeypatch, tmp_path):
    exit_code, stub, failed_dir, ingest_file = _run_main(
        monkeypatch, tmp_path, "A. Author - Titlepdf"
    )

    assert exit_code == 0
    # The file must be kept in processed_books/failed before cleanup deletes it.
    assert (str(ingest_file), "failed") in [
        (path, kind) for path, kind in stub.backup_calls
    ]
    kept = failed_dir / "A. Author - Titlepdf"
    assert kept.exists()
    assert kept.read_bytes() == b"not a real ebook, just bytes to keep"
    # The ingest original is still removed, as for every other failure path.
    assert not ingest_file.exists()


def test_unsupported_extension_no_dot_at_all(monkeypatch, tmp_path):
    exit_code, stub, failed_dir, ingest_file = _run_main(
        monkeypatch, tmp_path, "TitleWithNoExtension"
    )

    assert exit_code == 0
    assert (str(ingest_file), "failed") in [
        (path, kind) for path, kind in stub.backup_calls
    ]
    assert (failed_dir / "TitleWithNoExtension").exists()
    assert not ingest_file.exists()
