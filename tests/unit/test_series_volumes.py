# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Volumes with one title keep apart on the calibredb import path (scripts/series_volumes.py)."""

import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import series_volumes as sv  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture
def library(tmp_path):
    db = tmp_path / "metadata.db"
    with sqlite3.connect(db) as con:
        con.executescript("""
            CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, series_index REAL);
            CREATE TABLE series (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE books_series_link (book INTEGER, series INTEGER);
            INSERT INTO books VALUES (1, 'The Saga', 1.0); INSERT INTO series VALUES (1, 'Saga');
            INSERT INTO books_series_link VALUES (1, 1);""")
    return db


@pytest.mark.parametrize("volume, expected", [
    (("Saga", "saga", "2"), "new_record"),
    (("Saga", "Saga", "1"), "overwrite"),            # the same volume again: replace it
    (("Another Title", "Saga", "2"), "overwrite"),
    (("Saga", "Other Series", "2"), "overwrite"),
    (("Saga", None, None), "overwrite"),
    (("Saga", "Saga", "two"), "overwrite"),
])
def test_only_another_volume_is_added_on_its_own(library, volume, expected):
    assert sv.automerge_for("overwrite", library, "x.kepub", volume=volume) == expected


def test_nothing_is_read_when_every_import_is_a_new_book(library, monkeypatch):
    monkeypatch.setattr(sv, "read_volume", lambda *a: pytest.fail("not needed"))
    assert sv.automerge_for("new_record", library, "x.epub") == "new_record"


def test_an_unreadable_file_is_left_to_calibre(library, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_DIR", "/nonexistent")
    assert sv.automerge_for("overwrite", library, "x.epub") == "overwrite"


@pytest.mark.skipif(not shutil.which("ebook-meta"), reason="needs calibre")
def test_reads_the_volume_from_a_file(tmp_path):
    path = tmp_path / "b.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("c.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><metadata '
                   'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Saga</dc:title><meta name="calibre:series" '
                   'content="Saga"/><meta name="calibre:series_index" content="2"/></metadata><manifest/><spine/></package>')
    title, series, number = sv.read_volume(path)
    assert (title, series, float(number)) == ("Saga", "Saga", 2.0)
