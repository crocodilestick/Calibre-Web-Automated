# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Clearing the temp folder leaves a conversion that is running alone."""

import os
import time

import pytest

from cps import file_helper

pytestmark = pytest.mark.unit


def test_only_old_leftovers_go(tmp_path, monkeypatch):
    monkeypatch.setattr(file_helper, "gettempdir", lambda: str(tmp_path))
    temp = tmp_path / "calibre_web"
    for name in ("old", "running"):
        (temp / name).mkdir(parents=True)
        (temp / name / "book.epub").write_bytes(b"x")
    (temp / "old.opf").write_text("x")
    yesterday = time.time() - 86400
    for name in ("old", "old.opf"):
        os.utime(temp / name, (yesterday, yesterday))
    file_helper.del_temp_dir()
    assert [p.name for p in temp.iterdir()] == ["running"]
