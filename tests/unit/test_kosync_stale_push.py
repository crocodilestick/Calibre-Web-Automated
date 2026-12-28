# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""KOReader re-sending the place it already had must not move newer Kobo progress back
(#1520). A real move, even backwards, is always saved."""

import importlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

# The package exports the blueprint under the same name, so load the module itself.
kosync = importlib.import_module("cps.progress_syncing.protocols.kosync")

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
XP = "/body/DocFragment[5]/body/p[3]/text().10"


def _record(progress=XP, pct=20.0, at=T0, device_id="kr-1"):
    return SimpleNamespace(progress=progress, percentage=pct, timestamp=at, device_id=device_id)


@pytest.fixture
def kobo_mark(monkeypatch):
    def setup(pct, at):
        mark = None if pct is None else SimpleNamespace(progress_percent=pct, last_modified=at)
        state = SimpleNamespace(current_bookmark=mark)

        class Q:
            def filter(self, *_a):
                return self

            def first(self):
                return state
        monkeypatch.setattr(kosync.ub, "session", SimpleNamespace(query=lambda *_a: Q()))
    return setup


def test_unchanged_push_after_kobo_read_on_is_held(kobo_mark):
    kobo_mark(55.0, T0 + timedelta(hours=2))
    assert kosync._stale_push_over_newer_kobo(1, 7, _record(), XP, "kr-1") is True


def test_a_real_move_is_saved_even_backwards(kobo_mark):
    kobo_mark(55.0, T0 + timedelta(hours=2))
    other = "/body/DocFragment[4]/body/p[1]/text().0"
    assert kosync._stale_push_over_newer_kobo(1, 7, _record(), other, "kr-1") is False


def test_kobo_mark_written_by_the_same_save_is_not_newer(kobo_mark):
    kobo_mark(30.0, T0 + timedelta(seconds=2))
    assert kosync._stale_push_over_newer_kobo(1, 7, _record(), XP, "kr-1") is False


def test_kobo_older_than_the_record_is_ignored(kobo_mark):
    kobo_mark(55.0, T0 - timedelta(hours=1))
    assert kosync._stale_push_over_newer_kobo(1, 7, _record(), XP, "kr-1") is False


def test_same_percentage_is_not_a_conflict(kobo_mark):
    kobo_mark(20.0, T0 + timedelta(hours=2))
    assert kosync._stale_push_over_newer_kobo(1, 7, _record(), XP, "kr-1") is False


def test_another_device_is_not_held(kobo_mark):
    kobo_mark(55.0, T0 + timedelta(hours=2))
    assert kosync._stale_push_over_newer_kobo(1, 7, _record(), XP, "kr-2") is False


def test_no_book_no_record_no_mark(kobo_mark):
    kobo_mark(None, None)
    assert kosync._stale_push_over_newer_kobo(1, None, _record(), XP, "kr-1") is False
    assert kosync._stale_push_over_newer_kobo(1, 7, None, XP, "kr-1") is False
    assert kosync._stale_push_over_newer_kobo(1, 7, _record(), XP, "kr-1") is False
