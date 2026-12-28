# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A case-only rename on a case-insensitive share keeps the book file (#1694)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from cps import helper

pytestmark = pytest.mark.unit


def test_case_only_file_rename_keeps_the_file(tmp_path):
    old = tmp_path / "Dune - frank herbert.epub"
    old.write_bytes(b"book")
    fmt = SimpleNamespace(name="Dune - frank herbert", format="EPUB")
    book = SimpleNamespace(data=[fmt])
    real_exists = helper.os.path.exists
    # Simulate SMB: both spellings name the one file.
    with patch.object(helper, "_same_file", return_value=True), \
         patch.object(helper.os.path, "exists", side_effect=lambda p: real_exists(p) or p.lower() == str(old).lower()):
        helper.rename_all_files_on_change(book, str(tmp_path), str(tmp_path), "Dune - Frank Herbert")
    assert (tmp_path / "Dune - Frank Herbert.epub").read_bytes() == b"book"
    assert fmt.name == "Dune - Frank Herbert"
