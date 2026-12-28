# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A cached thumbnail older than its book is not served (#1339)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from cps import helper

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 19, 12, 0, 0)


def test_thumbnail_made_after_the_book_changed_is_current():
    thumb = SimpleNamespace(generated_at=NOW)
    book = SimpleNamespace(last_modified=(NOW - timedelta(hours=1)).replace(tzinfo=timezone.utc))
    assert helper._thumbnail_current(thumb, book)


def test_thumbnail_from_an_earlier_book_with_the_same_id_is_stale():
    thumb = SimpleNamespace(generated_at=NOW - timedelta(days=30))
    book = SimpleNamespace(last_modified=NOW.replace(tzinfo=timezone.utc))
    assert not helper._thumbnail_current(thumb, book)


def test_missing_timestamps_count_as_current():
    assert helper._thumbnail_current(SimpleNamespace(generated_at=None), SimpleNamespace(last_modified=NOW))
    assert helper._thumbnail_current(SimpleNamespace(generated_at=NOW), SimpleNamespace(last_modified=None))
