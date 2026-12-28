# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Automatic converters use the admin's ebook-convert settings too (#1098)."""

import sqlite3

import pytest

from cps import paths

pytestmark = pytest.mark.unit


def test_flags_and_values_are_split_like_manual_conversion():
    assert paths.parse_convert_args("--output-profile tablet --dont-grayscale --no-process") == [
        "--output-profile", "tablet", "--dont-grayscale", "--no-process"]
    assert paths.parse_convert_args('--title "A Long Title" --keep-ligatures') == [
        "--title", "A Long Title", "--keep-ligatures"]
    assert paths.parse_convert_args("") == []
    assert paths.parse_convert_args(None) == []


def test_args_are_read_from_app_db(tmp_path, monkeypatch):
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE settings (config_calibre TEXT)")
    con.execute("INSERT INTO settings VALUES ('--output-profile tablet --dont-grayscale')")
    con.commit()
    con.close()
    monkeypatch.setattr(paths, "app_db_path", lambda: str(db))
    assert paths.calibre_convert_args() == ["--output-profile", "tablet", "--dont-grayscale"]


def test_no_app_db_means_no_extra_args(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "app_db_path", lambda: str(tmp_path / "missing.db"))
    assert paths.calibre_convert_args() == []
