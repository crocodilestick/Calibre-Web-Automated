# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests verifying CalibreDB.session_factory isolates interleaved greenlets and OS threads."""

import ast
import threading
from pathlib import Path

import pytest
from sqlalchemy import Column, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, scoped_session, sessionmaker
from sqlalchemy.pool import QueuePool

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = REPO_ROOT / "cps" / "db.py"


def _load_scope_ident(greenlet_getcurrent=None):
    source = DB_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(DB_PATH))
    fn = next(
        n for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "_session_scope_ident"
    )
    ns = {"threading": threading, "_greenlet_getcurrent": greenlet_getcurrent}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(DB_PATH), "exec"), ns)
    return ns["_session_scope_ident"]


def test_setup_db_passes_session_scope_ident_to_scoped_session():
    source = DB_PATH.read_text(encoding="utf-8")
    assert "scopefunc=_session_scope_ident if _greenlet_getcurrent is not None else None" in source
    worker_src = (REPO_ROOT / "cps" / "services" / "worker.py").read_text(encoding="utf-8")
    assert "session_factory.remove()" in worker_src


def test_interleaved_greenlets_on_same_thread_get_isolated_sessions():
    """Two interleaved greenlets on the same OS thread must never share a Session,
    and tearing down greenlet A must not close or roll back greenlet B's transaction."""
    Base = declarative_base()

    class Item(Base):
        __tablename__ = "items"
        id = Column(Integer, primary_key=True)
        name = Column(String, nullable=False)

    engine = create_engine("sqlite:///:memory:", poolclass=QueuePool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)

    # Simulate two greenlets multiplexing on one OS thread (works with or without greenlet installed)
    active_greenlet = {"token": "greenlet-A"}
    scope_fn = _load_scope_ident(greenlet_getcurrent=lambda: active_greenlet["token"])
    factory = scoped_session(sessionmaker(autocommit=False, autoflush=True, bind=engine, future=True), scopefunc=scope_fn)

    try:
        # Greenlet A starts a request
        active_greenlet["token"] = "greenlet-A"
        sess_a = factory()
        sess_a.add(Item(id=1, name="from-A"))

        # Yield to Greenlet B on the exact same OS thread
        active_greenlet["token"] = "greenlet-B"
        sess_b = factory()
        assert sess_b is not sess_a
        sess_b.add(Item(id=2, name="from-B"))

        # Yield back to Greenlet A: A commits and runs teardown (factory.remove())
        active_greenlet["token"] = "greenlet-A"
        sess_a.commit()
        factory.remove()

        # Resume Greenlet B: B's session must still be intact and able to commit
        active_greenlet["token"] = "greenlet-B"
        assert factory() is sess_b
        sess_b.commit()
        factory.remove()

        # Verify both rows committed cleanly
        active_greenlet["token"] = "greenlet-check"
        names = [r[0] for r in factory().query(Item.name).order_by(Item.id).all()]
        assert names == ["from-A", "from-B"]
        factory.remove()
    finally:
        engine.dispose()


def test_real_greenlet_isolation_if_installed():
    greenlet = pytest.importorskip("greenlet")
    scope_fn = _load_scope_ident(greenlet_getcurrent=greenlet.getcurrent)

    engine = create_engine("sqlite:///:memory:", poolclass=QueuePool, connect_args={"check_same_thread": False})
    factory = scoped_session(sessionmaker(bind=engine, future=True), scopefunc=scope_fn)
    sessions = {}

    def work(name):
        sessions[name] = factory()
        greenlet.getcurrent().parent.switch()
        assert factory() is sessions[name]
        factory.remove()

    g1 = greenlet.greenlet(lambda: work("g1"))
    g2 = greenlet.greenlet(lambda: work("g2"))
    g1.switch()
    g2.switch()
    assert sessions["g1"] is not sessions["g2"]
    g1.switch()  # removes g1's session
    g2.switch()  # g2's session must still be its own
    assert len(factory.registry.registry) == 0
    engine.dispose()


def test_thread_local_registry_used_when_greenlet_absent():
    from sqlalchemy.util import ThreadLocalRegistry
    engine = create_engine("sqlite:///:memory:", poolclass=QueuePool, connect_args={"check_same_thread": False})
    factory = scoped_session(sessionmaker(bind=engine, future=True), scopefunc=None)
    assert isinstance(factory.registry, ThreadLocalRegistry)
    engine.dispose()


def test_thread_isolation_fallback_without_greenlet():
    scope_fn = _load_scope_ident(greenlet_getcurrent=None)
    main_id = scope_fn()
    other = {}
    t = threading.Thread(target=lambda: other.setdefault("id", scope_fn()))
    t.start()
    t.join()
    assert other["id"] != main_id
