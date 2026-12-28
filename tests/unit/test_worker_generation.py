# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Change counters shared by web worker processes (cps/services/generation.py): a
reconnect or settings save in one worker is seen by the others at their next request."""

import multiprocessing
import os

import pytest

from cps.services import generation as gen

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(gen, "_seen", {})
    monkeypatch.setattr(gen, "_cache", {})
    return tmp_path


def _bump_in_other_process(name, state, times, out):
    os.environ["CWA_STATE_DIR"] = state
    gen._seen.clear()
    gen._cache.clear()
    for _ in range(times):
        gen.bump(name)
    out.put(gen.current(name))


def _other_process_bumps(name, state, times=1):
    ctx = multiprocessing.get_context("spawn")
    out = ctx.Queue()
    p = ctx.Process(target=_bump_in_other_process, args=(name, str(state), times, out))
    p.start()
    p.join(30)
    assert p.exitcode == 0
    return out.get(timeout=5)


def test_nothing_to_catch_up_on_a_fresh_start():
    gen.mark_seen(gen.LIBRARY)
    assert gen.behind(gen.LIBRARY) is None


def test_another_workers_change_is_seen_once(state_dir):
    gen.mark_seen(gen.LIBRARY)
    value = _other_process_bumps(gen.LIBRARY, state_dir)
    assert gen.behind(gen.LIBRARY) == value
    gen.mark_seen(gen.LIBRARY, value)
    assert gen.behind(gen.LIBRARY) is None


def test_own_change_does_not_trigger_a_catch_up():
    gen.mark_seen(gen.CONFIG)
    gen.bump(gen.CONFIG)
    assert gen.behind(gen.CONFIG) is None


def test_counters_are_independent(state_dir):
    gen.mark_seen(gen.LIBRARY)
    gen.mark_seen(gen.CONFIG)
    _other_process_bumps(gen.CONFIG, state_dir)
    assert gen.behind(gen.LIBRARY) is None
    assert gen.behind(gen.CONFIG) is not None


def test_concurrent_bumps_are_all_counted(state_dir):
    ctx = multiprocessing.get_context("spawn")
    out = ctx.Queue()
    procs = [ctx.Process(target=_bump_in_other_process, args=(gen.LIBRARY, str(state_dir), 25, out))
             for _ in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    assert gen.current(gen.LIBRARY) == 100


def test_reconnect_broadcasts_unless_told_not_to(monkeypatch):
    from cps import db
    monkeypatch.setattr(db.CalibreDB, "_reconnect_db_locked", lambda self, c, p: None)
    calibre_db = db.CalibreDB.__new__(db.CalibreDB)
    before = gen.current(gen.LIBRARY)
    calibre_db.reconnect_db(object(), "app.db")
    assert gen.current(gen.LIBRARY) == before + 1
    calibre_db.reconnect_db(object(), "app.db", broadcast=False)
    assert gen.current(gen.LIBRARY) == before + 1
