# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Regression tests ensuring GET /book/<id> tag filtering never mutates the ORM relationship."""

from pathlib import Path

import pytest
from sqlalchemy import Column, ForeignKey, Integer, String, Table, create_engine, event
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
WEB_PATH = REPO_ROOT / "cps" / "web.py"
DETAIL_TEMPLATE = REPO_ROOT / "cps" / "templates" / "detail.html"


def test_show_book_does_not_reassign_mapped_entry_tags():
    source = WEB_PATH.read_text(encoding="utf-8")
    body = source[source.index("def show_book(") :]
    assert "entry.tags =" not in body
    assert "entry.ordered_tags = ordered_tags" in body

    tpl = DETAIL_TEMPLATE.read_text(encoding="utf-8")
    assert "entry.ordered_tags" in tpl
    assert "{% for tag in visible_tags %}" in tpl


def test_display_tag_filtering_emits_zero_sql_writes_under_autoflush():
    """Demonstrates that storing filtered tags on a non-mapped attribute (ordered_tags)
    leaves the SQLAlchemy session completely clean and emits zero DELETE/UPDATE SQL
    when a subsequent query runs with autoflush=True."""
    Base = declarative_base()

    books_tags_link = Table(
        "books_tags_link",
        Base.metadata,
        Column("book", Integer, ForeignKey("books.id"), primary_key=True),
        Column("tag", Integer, ForeignKey("tags.id"), primary_key=True),
    )

    class Books(Base):
        __tablename__ = "books"
        id = Column(Integer, primary_key=True)
        title = Column(String, nullable=False)
        tags = relationship("Tags", secondary=books_tags_link)

    class Tags(Base):
        __tablename__ = "tags"
        id = Column(Integer, primary_key=True)
        name = Column(String, nullable=False)

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=True, autocommit=False, future=True)

    with Session() as seed:
        t1, t2, t3 = Tags(name="Sci-Fi"), Tags(name="NSFW"), Tags(name="Classic")
        b = Books(id=1, title="Dune", tags=[t1, t2, t3])
        seed.add_all([t1, t2, t3, b])
        seed.commit()

    writes = []

    @event.listens_for(engine, "before_cursor_execute")
    def _track(_conn, _cursor, statement, _params, _ctx, _many):
        upper = statement.lstrip().upper()
        if upper.startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append(statement)

    try:
        with Session() as session:
            entry = session.query(Books).filter(Books.id == 1).one()
            ordered_tags = sorted(list(entry.tags), key=lambda t: t.name)
            denied_tags = ["NSFW"]
            ordered_tags = [t for t in ordered_tags if t.name not in denied_tags]
            entry.ordered_tags = ordered_tags

            # Trigger subsequent query (like order_authors) under autoflush=True
            assert session.query(Books).count() == 1
            assert [t.name for t in entry.ordered_tags] == ["Classic", "Sci-Fi"]
            assert len(entry.tags) == 3
            assert not session.dirty
            assert not session.deleted
            assert writes == []
    finally:
        event.remove(engine, "before_cursor_execute", _track)
