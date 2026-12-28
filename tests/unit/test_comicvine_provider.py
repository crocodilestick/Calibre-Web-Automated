# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import pytest

from cps.metadata_provider.comicvine import ComicVine

pytestmark = pytest.mark.unit


def _issue(**extra):
    return {"id": 7, "volume": {"name": "Saga"}, "issue_number": "3", "site_detail_url": "u", **extra}


@pytest.mark.parametrize("extra, title, cover, date", [
    ({"name": None, "image": None, "store_date": None, "cover_date": "2012-05-01"}, "Saga#3", "plain.svg", "2012-05-01"),
    ({"name": "Lying Cat", "image": {"original_url": "c.jpg"}, "store_date": "2012-04-18"},
     "Saga#3 - Lying Cat", "c.jpg", "2012-04-18"),
])
def test_an_issue_with_gaps(extra, title, cover, date):
    match = ComicVine()._parse_search_result(result=_issue(**extra), generic_cover="plain.svg", locale="en")
    assert (match.title, match.cover, match.publishedDate) == (title, cover, date)
