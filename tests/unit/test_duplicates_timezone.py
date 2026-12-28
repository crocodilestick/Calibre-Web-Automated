# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from datetime import datetime, timezone
from types import SimpleNamespace

from cps import duplicates


def _book(book_id, ts):
    return SimpleNamespace(id=book_id, timestamp=ts, data=[], tags=[], series=None, ratings=[], comments=[], publishers=[], pubdate=None, identifiers=[])


def test_select_book_to_keep_handles_naive_and_aware():
    naive = datetime(2024, 1, 1, 12, 0, 0)
    aware = datetime(2024, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    books = [_book(1, naive), _book(2, aware)]

    keep = duplicates.select_book_to_keep(books, "newest")
    assert keep.timestamp == aware


def test_timestamp_or_default_returns_aware_default():
    assert duplicates._timestamp_or_default(None, duplicates._AWARE_MIN) == duplicates._AWARE_MIN
