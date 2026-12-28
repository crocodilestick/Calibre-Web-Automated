# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Default web worker count: CWA_WEB_WORKERS, else min(4, usable cores)
(cps/services/web_workers.py)."""

import pytest

from cps.services import web_workers

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def no_env(monkeypatch):
    monkeypatch.delenv("CWA_WEB_WORKERS", raising=False)
    monkeypatch.setattr(web_workers, "_cgroup_cpu_limit", lambda: None)


@pytest.mark.parametrize("cores, expected", [(1, 1), (2, 2), (4, 4), (16, 4)])
def test_default_is_min_of_4_and_cores(monkeypatch, cores, expected):
    monkeypatch.setattr(web_workers.os, "sched_getaffinity", lambda pid: set(range(cores)))
    assert web_workers.count() == expected


def test_container_cpu_limit_caps_it(monkeypatch):
    monkeypatch.setattr(web_workers.os, "sched_getaffinity", lambda pid: set(range(16)))
    monkeypatch.setattr(web_workers, "_cgroup_cpu_limit", lambda: 1.5)
    assert web_workers.count() == 2


def test_the_setting_wins(monkeypatch):
    monkeypatch.setattr(web_workers.os, "sched_getaffinity", lambda pid: set(range(16)))
    monkeypatch.setenv("CWA_WEB_WORKERS", "1")
    assert web_workers.count() == 1
    monkeypatch.setenv("CWA_WEB_WORKERS", "6")
    assert web_workers.count() == 6
    monkeypatch.setenv("CWA_WEB_WORKERS", "nonsense")
    assert web_workers.count() == 4


def test_several_only_under_gunicorn(monkeypatch):
    monkeypatch.setenv("CWA_WEB_WORKERS", "3")
    monkeypatch.delenv("CWA_SERVER_MANAGED", raising=False)
    assert not web_workers.several()
    monkeypatch.setenv("CWA_SERVER_MANAGED", "gunicorn")
    assert web_workers.several()


def test_gunicorn_options_use_the_default(monkeypatch):
    from cps import serve
    monkeypatch.setattr(web_workers, "usable_cores", lambda: 8)
    options = serve.gunicorn_options(["cps.py"])
    assert options["workers"] == 4
    assert options["reuse_port"] is True
