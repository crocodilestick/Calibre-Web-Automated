# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A new install imports PDFs as they are; an existing one keeps its own "Never convert" list."""

import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPTS = str(Path(__file__).resolve().parents[2] / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

pytestmark = pytest.mark.unit


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    return tmp_path


def _never_convert(folder):
    from cwa_db import CWA_DB
    return CWA_DB(verbose=False).cwa_settings["auto_convert_ignored_formats"]


def test_a_new_install_keeps_pdfs(folder):
    assert _never_convert(folder) == "pdf"


def test_an_update_leaves_the_list_alone(folder):
    schema = (Path(SCRIPTS) / "cwa_schema.sql").read_text()
    old = schema.replace('auto_convert_ignored_formats TEXT DEFAULT "pdf"', 'auto_convert_ignored_formats TEXT DEFAULT ""')
    assert old != schema
    with sqlite3.connect(folder / "cwa.db") as con:
        con.executescript(old)
        con.execute("INSERT INTO cwa_settings DEFAULT VALUES")
    assert _never_convert(folder) == ""
