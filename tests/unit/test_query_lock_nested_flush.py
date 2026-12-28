# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A SELECT nested inside another (eager loads run a second query while the first still
holds the calibre query lock) must not autoflush: the flush would wait for SQLite's write
lock while holding the query lock, and the writer may itself be waiting for that lock."""

import threading

import pytest
from sqlalchemy import Column, Integer, String, create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

from cps import db

pytestmark = pytest.mark.unit

Base = declarative_base()


class Thing(Base):
    __tablename__ = "things"
    id = Column(Integer, primary_key=True)
    name = Column(String)


@pytest.fixture
def make_session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'metadata.db'}",
                           connect_args={"check_same_thread": False, "timeout": 2})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, class_=db.CalibreSession, future=True)


def test_a_select_nested_in_another_does_not_flush(make_session, monkeypatch):
    monkeypatch.setattr(db, "_in_query", threading.local(), raising=False)
    writer = make_session()
    writer.add(Thing(name="a"))
    writer.flush()  # holds SQLite's write lock, as a web edit mid-transaction
    result = {}

    def reader():
        session = make_session()
        session.add(Thing(name="b"))  # pending: a flush would need the write lock
        try:
            with db._query_lock:
                db._in_query.depth = 1  # as inside an outer CalibreSession.execute
                try:
                    result["count"] = session.execute(text("SELECT count(*) FROM things")).scalar()
                finally:
                    db._in_query.depth = 0
        except Exception as ex:  # "database is locked" if it flushed
            result["error"] = ex
        session.rollback()

    t = threading.Thread(target=reader)
    t.start()
    t.join(10)
    writer.commit()
    assert "error" not in result, result.get("error")
    assert result["count"] == 0  # the other thread's write is not visible yet


def test_an_outer_select_still_flushes_pending_changes(make_session):
    session = make_session()
    session.add(Thing(name="a"))
    assert session.execute(text("SELECT count(*) FROM things")).scalar() == 1
    session.rollback()
