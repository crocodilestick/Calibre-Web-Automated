# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Classic list pages skip loading the book fields their templates never show."""

import os
import re

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LIST_TEMPLATES = ("index.html", "author.html")


@pytest.mark.unit
def test_book_list_options():
    from cps.db import _book_list_options, _UNSHOWN_ON_LISTS
    assert len(_book_list_options(False)) == 4
    assert len(_book_list_options(True)) == 4 + len(_UNSHOWN_ON_LISTS)
