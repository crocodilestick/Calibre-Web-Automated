# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Hardcover matching ignores a generic "A Novel" tail (#991)."""

from types import SimpleNamespace

import pytest

from cps.string_helper import strip_generic_title_tail

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("title, expected", [
    ("The Sparrow - A Novel", "The Sparrow"),
    ("The Sparrow: A Novel", "The Sparrow"),
    ("The Sparrow (A Novel)", "The Sparrow"),
    ("Circe: a novel", "Circe"),
    ("Educated: A Memoir", "Educated"),
    ("Dune: Messiah", "Dune: Messiah"),
    ("A Novel", "A Novel"),
    ("Novel Ideas", "Novel Ideas"),
    ("", ""),
    (None, None),
])
def test_only_generic_tails_are_removed(title, expected):
    assert strip_generic_title_tail(title) == expected


def test_confidence_treats_a_novel_suffix_as_the_same_title():
    from cps.metadata_provider.hardcover import Hardcover
    result = SimpleNamespace(title="The Sparrow", authors=["Mary Doria Russell"], identifiers={},
                             series=None, series_index=None, publisher=None, publishedDate=None)
    with_tail, _ = Hardcover.calculate_confidence_score(result, "The Sparrow - A Novel",
                                                        ["Mary Doria Russell"])
    plain, _ = Hardcover.calculate_confidence_score(result, "The Sparrow", ["Mary Doria Russell"])
    assert with_tail == plain
