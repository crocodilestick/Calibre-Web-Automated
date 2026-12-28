# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""ub.session must give each thread its own Session.

One Session shared by the web thread and worker threads interleaved their queries under
load: the soak harness hit IndexError inside load_user and signed-in requests got 401.
"""

import threading

import pytest
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy import create_engine

from cps import ub

pytestmark = pytest.mark.unit


def test_ub_session_is_a_scoped_registry_with_one_session_per_thread(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    registry = scoped_session(sessionmaker(bind=engine))
    monkeypatch.setattr(ub, "session", registry)
    ub.Base.metadata.create_all(engine)

    here = ub.session()
    seen, errors = [], []

    def worker():
        try:
            for _ in range(200):
                ub.session.query(ub.User).count()
            seen.append(ub.session())
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for _ in range(200):
        ub.session.query(ub.User).count()
    for t in threads:
        t.join()
    assert errors == []
    assert len({id(s) for s in seen} | {id(here)}) == 5
    registry.remove()


def test_init_db_installs_the_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(ub, "session", None)
    ub.init_db(str(tmp_path / "app.db"))
    try:
        assert isinstance(ub.session, scoped_session)
    finally:
        ub.session.remove()
