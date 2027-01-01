# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Foldered CBZ pages keep chapter order when repacked for conversion."""

import importlib.util
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("cbz_order", ROOT / "scripts" / "cbz_order.py")
cbz_order = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cbz_order)


def _cbz(path, entries):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries:
            archive.writestr(name, data)


def test_foldered_pages_repack_in_chapter_order(tmp_path):
    source = tmp_path / "book.cbz"
    _cbz(source, [
        ("Chapter 2/Page01.png", b"ch2p1"),
        ("Chapter 1/Page02.png", b"ch1p2"),
        ("ComicInfo.xml", b"<ComicInfo/>"),
        ("Chapter 1/Page01.png", b"ch1p1"),
        ("Chapter 2/Page02.png", b"ch2p2"),
        ("Chapter 10/Page01.png", b"ch10p1"),
    ])
    target = tmp_path / "ordered.cbz"
    assert cbz_order.repack_cbz(source, target) is True
    with zipfile.ZipFile(target) as archive:
        pages = [archive.read(name) for name in sorted(archive.namelist())
                 if name.endswith(".png")]
        assert pages == [b"ch1p1", b"ch1p2", b"ch2p1", b"ch2p2", b"ch10p1"]
        assert archive.read("ComicInfo.xml") == b"<ComicInfo/>"


def test_flat_cbz_is_left_alone(tmp_path):
    source = tmp_path / "flat.cbz"
    _cbz(source, [("Page01.png", b"p1"), ("Page02.png", b"p2")])
    assert cbz_order.repack_cbz(source, tmp_path / "ordered.cbz") is False
