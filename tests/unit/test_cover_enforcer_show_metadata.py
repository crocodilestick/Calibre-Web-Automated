# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests verifying Book.get_new_metadata_path uses calibredb show_metadata --as-opf."""

import atexit
import importlib
import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

SAMPLE_OPF = """<?xml version='1.0' encoding='utf-8'?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="uuid_id" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Café Résumé</dc:title>
  </metadata>
</package>
"""


def _import_cover_enforcer():
    if "cover_enforcer" in sys.modules:
        return sys.modules["cover_enforcer"]
    isolated_tmp = tempfile.mkdtemp(prefix="cwa-ce-test-")
    orig_gettempdir = tempfile.gettempdir
    tempfile.gettempdir = lambda: isolated_tmp
    try:
        mod = importlib.import_module("cover_enforcer")
    finally:
        tempfile.gettempdir = orig_gettempdir

    def _cleanup_isolated_lock():
        shutil.rmtree(isolated_tmp, ignore_errors=True)

    atexit.unregister(mod.removeLock)
    atexit.register(_cleanup_isolated_lock)
    return mod


def _make_book(ce, library="/calibre-books", book_id="42", extra_env=None):
    b = ce.Book.__new__(ce.Book)
    b.calibre_library = library
    b.book_id = book_id
    b.calibre_env = {"HOME": "/config", **(extra_env or {})}
    return b


def test_show_metadata_as_opf_writes_utf8_opf_and_passes_env(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()
    temp_dir = tmp_path / "metadata_temp"
    monkeypatch.setattr(ce, "metadata_temp_dir", str(temp_dir))
    monkeypatch.setattr(ce.time, "sleep", lambda _s: None)

    recorded = {}

    def fake_run(cmd, **kwargs):
        recorded["cmd"] = cmd
        recorded["kwargs"] = kwargs
        return SimpleNamespace(returncode=0, stdout=SAMPLE_OPF, stderr="", args=cmd)

    monkeypatch.setattr(ce.subprocess, "run", fake_run)

    book = _make_book(ce, extra_env={"CALIBRE_OVERRIDE_DATABASE_PATH": "/local/metadata.db"})
    opf_path = book.get_new_metadata_path()

    assert recorded["cmd"] == [
        "calibredb",
        "show_metadata",
        "--as-opf",
        "--with-library",
        "/calibre-books",
        "42",
    ]
    assert recorded["kwargs"]["env"]["CALIBRE_OVERRIDE_DATABASE_PATH"] == "/local/metadata.db"
    assert Path(opf_path).is_file()
    assert "Café Résumé" in Path(opf_path).read_text(encoding="utf-8")


def test_show_metadata_retries_on_database_locked(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()
    temp_dir = tmp_path / "metadata_temp"
    monkeypatch.setattr(ce, "metadata_temp_dir", str(temp_dir))
    monkeypatch.setattr(ce.time, "sleep", lambda _s: None)

    attempts = {"count": 0}

    def fake_run(cmd, **kwargs):
        attempts["count"] += 1
        if attempts["count"] == 1:
            return SimpleNamespace(returncode=1, stdout="", stderr="sqlite3.OperationalError: database is locked", args=cmd)
        return SimpleNamespace(returncode=0, stdout=SAMPLE_OPF, stderr="", args=cmd)

    monkeypatch.setattr(ce.subprocess, "run", fake_run)

    book = _make_book(ce)
    opf_path = book.get_new_metadata_path()

    assert attempts["count"] == 2
    assert Path(opf_path).is_file()


@pytest.mark.parametrize(
    "bad_stdout",
    [
        "",
        "Warning: something happened\n" + SAMPLE_OPF,
        "<package xmlns='http://www.idpf.org/2007/opf'><metadata><dc:title>Truncated",
        "<package xmlns='http://www.idpf.org/2007/opf'><guide/></package>",
        "<html/>",
    ],
)
def test_show_metadata_rejects_malformed_or_noisy_opf(tmp_path, monkeypatch, bad_stdout):
    ce = _import_cover_enforcer()
    temp_dir = tmp_path / "metadata_temp"
    monkeypatch.setattr(ce, "metadata_temp_dir", str(temp_dir))
    monkeypatch.setattr(ce.time, "sleep", lambda _s: None)

    monkeypatch.setattr(
        ce.subprocess,
        "run",
        lambda cmd, **kwargs: SimpleNamespace(returncode=0, stdout=bad_stdout, stderr="", args=cmd),
    )

    book = _make_book(ce)
    with pytest.raises(FileNotFoundError):
        book.get_new_metadata_path()
    assert not (temp_dir / "metadata-42.opf").exists()
