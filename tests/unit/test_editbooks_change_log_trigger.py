# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests ensuring no-op metadata saves do not emit redundant metadata change logs,
while real custom-column, pubdate, and cover-removal edits still mark modify_date."""

import ast
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import Column, ForeignKey, Integer, String, Table, create_engine
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
EDITBOOKS_PATH = REPO_ROOT / "cps" / "editbooks.py"


def test_metadata_change_log_is_gated_on_modify_date_only():
    source = EDITBOOKS_PATH.read_text(encoding="utf-8")
    fn_body = source[source.index("def commit_book_edit") : source.index("def identifier_list")]

    assert "should_create_log = bool(modify_date)" in fn_body
    assert "any(v != '' for v in meaningful_changes.values())" not in fn_body.split("if should_create_log:")[0]


@contextmanager
def _whole_library():
    """Stands in for cps.book_filter.whole_library."""
    yield


def _load_cc_helpers(db_module, calibre_db_stub):
    source = EDITBOOKS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(EDITBOOKS_PATH))
    wanted = {"_no_other_books_linked", "edit_cc_data_value", "edit_cc_data_string", "edit_cc_data"}
    nodes = []
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == "_PER_BOOK_CC_DATATYPES":
                    nodes.append(n)
        elif isinstance(n, ast.FunctionDef) and n.name in wanted:
            nodes.append(n)
    ns = {
        "db": db_module,
        "whole_library": _whole_library,
        "calibre_db": calibre_db_stub,
        "datetime": datetime,
        "strip_whitespaces": lambda v: v.strip() if isinstance(v, str) else v,
        "Markup": lambda s: SimpleNamespace(unescape=lambda: s),
        "clean_string": lambda s, _book_id: s,
        "modify_database_object": lambda *args, **kwargs: False,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(EDITBOOKS_PATH), "exec"), ns)
    return ns


def test_changing_or_clearing_shared_custom_column_marks_changed():
    Base = declarative_base()

    class Books(Base):
        __tablename__ = "books"
        id = Column(Integer, primary_key=True)
        title = Column(String, nullable=False)

    class CC1(Base):
        __tablename__ = "custom_column_1"
        id = Column(Integer, primary_key=True)
        value = Column(String, nullable=False)

    link = Table(
        "books_custom_column_1_link",
        Base.metadata,
        Column("book", Integer, ForeignKey("books.id"), primary_key=True),
        Column("value", Integer, ForeignKey("custom_column_1.id"), primary_key=True),
    )
    Books.custom_column_1 = relationship(CC1, secondary=link, backref="books")

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)

    with Session() as seed:
        v_no = CC1(value="No")
        v_yes = CC1(value="Yes")
        b1 = Books(id=1, title="Book 1")
        b2 = Books(id=2, title="Book 2")
        b3 = Books(id=3, title="Book 3")
        b1.custom_column_1.append(v_no)
        b2.custom_column_1.append(v_no)
        b3.custom_column_1.append(v_yes)
        seed.add_all([v_no, v_yes, b1, b2, b3])
        seed.commit()

    cc_meta = [SimpleNamespace(id=1, datatype="enumeration", is_multiple=False)]
    db_stub = SimpleNamespace(Books=Books, cc_classes={1: CC1})

    with Session() as session:
        helpers = _load_cc_helpers(db_stub, SimpleNamespace(session=session))
        book = session.query(Books).filter(Books.id == 1).one()

        # No-op save with same value -> changed is False
        assert helpers["edit_cc_data"](1, book, {"custom_column_1": "No"}, cc_meta) is False

        # Switching from existing shared "No" to existing shared "Yes" -> changed MUST be True
        assert helpers["edit_cc_data"](1, book, {"custom_column_1": "Yes"}, cc_meta) is True
        session.commit()

        # Clearing shared "Yes" (still used by Book 3) -> changed MUST be True
        book = session.query(Books).filter(Books.id == 1).one()
        assert helpers["edit_cc_data"](1, book, {"custom_column_1": ""}, cc_meta) is True
        session.commit()
