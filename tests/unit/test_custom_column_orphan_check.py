# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Regression tests for custom-column orphan cleanup without full ORM hydration."""

import ast
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import (
    Boolean,
    Column,
    Float,
    ForeignKey,
    Integer,
    String,
    TIMESTAMP,
    Table,
    create_engine,
    event,
    text,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
EDITBOOKS_PATH = REPO_ROOT / "cps" / "editbooks.py"

@contextmanager
def _whole_library():
    """Stands in for cps.book_filter.whole_library."""
    yield


def _load_editbooks_cc_helpers(db_module, calibre_db_stub):
    """Extract and bind only the custom-column helpers from cps/editbooks.py.

    Avoids importing Flask/app globals so tests run anywhere SQLAlchemy is installed.
    """
    source = EDITBOOKS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(EDITBOOKS_PATH))

    wanted_funcs = {
        "_no_other_books_linked",
        "edit_cc_data_value",
        "edit_cc_data_string",
        "edit_cc_data",
    }
    selected = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "_PER_BOOK_CC_DATATYPES":
                    selected.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in wanted_funcs:
            selected.append(node)

    mod_ast = ast.Module(body=selected, type_ignores=[])
    namespace = {
        "db": db_module,
        "whole_library": _whole_library,
        "calibre_db": calibre_db_stub,
        "datetime": datetime,
        "strip_whitespaces": lambda v: v.strip() if isinstance(v, str) else v,
        "Markup": lambda s: SimpleNamespace(unescape=lambda: s),
        "clean_string": lambda s, _book_id: s,
        "modify_database_object": lambda *args, **kwargs: False,
    }
    exec(compile(mod_ast, str(EDITBOOKS_PATH), "exec"), namespace)
    return namespace


def _build_calibre_cc_schema():
    """Build an in-memory SQLite DB with Calibre's custom-column tables & FK triggers."""
    Base = declarative_base()

    class Books(Base):
        __tablename__ = "books"
        DEFAULT_PUBDATE = datetime(101, 1, 1)
        id = Column(Integer, primary_key=True)
        title = Column(String, nullable=False)

    class Tags(Base):
        __tablename__ = "tags"
        id = Column(Integer, primary_key=True)
        name = Column(String, nullable=False)

    books_tags_link = Table(
        "books_tags_link",
        Base.metadata,
        Column("book", Integer, ForeignKey("books.id"), primary_key=True),
        Column("tag", Integer, ForeignKey("tags.id"), primary_key=True),
    )
    Books.tags = relationship(Tags, secondary=books_tags_link, lazy="selectin")

    cc_defs = [
        (1, "text"),
        (2, "enumeration"),
        (3, "rating"),
        (4, "int"),
        (5, "bool"),
        (6, "float"),
        (7, "datetime"),
        (8, "comments"),
    ]
    cc_classes = {}
    cc_meta = []

    for cc_id, dtype in cc_defs:
        attrs = {
            "__tablename__": f"custom_column_{cc_id}",
            "id": Column(Integer, primary_key=True),
        }
        if dtype == "float":
            attrs["value"] = Column(Float)
        elif dtype == "int":
            attrs["value"] = Column(Integer)
        elif dtype == "datetime":
            attrs["value"] = Column(TIMESTAMP)
        elif dtype == "bool":
            attrs["value"] = Column(Boolean)
        else:
            attrs["value"] = Column(String)

        if dtype in ("int", "bool", "float", "datetime", "comments"):
            attrs["book"] = Column(Integer, ForeignKey("books.id"))

        cls = type(f"custom_column_{cc_id}", (Base,), attrs)
        cc_classes[cc_id] = cls
        cc_meta.append(SimpleNamespace(id=cc_id, datatype=dtype, is_multiple=False))

        if dtype in ("int", "bool", "float", "datetime", "comments"):
            setattr(
                Books,
                f"custom_column_{cc_id}",
                relationship(cls, primaryjoin=(Books.id == cls.book), backref="books"),
            )
        else:
            link_tbl = Table(
                f"books_custom_column_{cc_id}_link",
                Base.metadata,
                Column("book", Integer, ForeignKey("books.id"), primary_key=True),
                Column("value", Integer, ForeignKey(f"custom_column_{cc_id}.id"), primary_key=True),
            )
            setattr(
                Books,
                f"custom_column_{cc_id}",
                relationship(cls, secondary=link_tbl, backref="books"),
            )

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)

    # Install Calibre's exact FK triggers on per-book custom-column tables that caused
    # the db41271d revert when autoflush ran before session.delete(del_cc).
    with engine.begin() as conn:
        for cc_id, dtype in cc_defs:
            if dtype in ("int", "bool", "float", "datetime", "comments"):
                conn.execute(
                    text(
                        f"""
                        CREATE TRIGGER fkc_update_custom_column_{cc_id}
                        BEFORE UPDATE ON custom_column_{cc_id}
                        BEGIN
                            SELECT CASE
                                WHEN (SELECT id FROM books WHERE id = NEW.book) IS NULL
                                THEN RAISE(ABORT, 'Foreign key violation: book not in books')
                            END;
                        END;
                        """
                    )
                )

    Session = sessionmaker(bind=engine, autoflush=True, autocommit=False, future=True)
    db_stub = SimpleNamespace(Books=Books, cc_classes=cc_classes)
    return engine, Session, db_stub, Tags, cc_meta


def test_no_len_del_cc_books_left_in_editbooks():
    source = EDITBOOKS_PATH.read_text(encoding="utf-8")
    assert "len(del_cc.books)" not in source
    assert "not del_cc.books" not in source


def test_shared_cc_update_uses_limit_1_and_does_not_hydrate_other_books():
    engine, Session, db_stub, Tags, cc_meta = _build_calibre_cc_schema()
    Books = db_stub.Books
    CC_Text = db_stub.cc_classes[1]

    with Session() as seed:
        shared_tag = Tags(name="Sci-Fi")
        shared_val = CC_Text(value="Unsorted")
        seed.add_all([shared_tag, shared_val])
        for i in range(1, 31):
            b = Books(id=i, title=f"Book {i}")
            b.tags.append(shared_tag)
            b.custom_column_1.append(shared_val)
            seed.add(b)
        seed.commit()

    with Session() as session:
        calibre_db_stub = SimpleNamespace(session=session)
        helpers = _load_editbooks_cc_helpers(db_stub, calibre_db_stub)
        book = session.query(Books).filter(Books.id == 1).one()

        executed_sql = []

        @event.listens_for(engine, "before_cursor_execute")
        def _record(_conn, _cursor, statement, _params, _ctx, _many):
            executed_sql.append(statement)

        try:
            helpers["edit_cc_data"](1, book, {"custom_column_1": "Sorted"}, [cc_meta[0]])
            session.commit()
        finally:
            event.remove(engine, "before_cursor_execute", _record)

        # Old shared value must remain (books 2..30 still use it)
        assert session.query(CC_Text).filter(CC_Text.value == "Unsorted").count() == 1
        assert session.query(CC_Text).filter(CC_Text.value == "Sorted").count() == 1
        # Must NOT have selectin-loaded tags for books 2..30 (would happen if del_cc.books hydrated)
        assert not any("books_tags_link" in stmt for stmt in executed_sql)
        assert any("LIMIT" in stmt.upper() for stmt in executed_sql)


def test_shared_cc_orphan_deleted_when_last_book_unlinked():
    engine, Session, db_stub, _Tags, cc_meta = _build_calibre_cc_schema()
    Books = db_stub.Books
    CC_Enum = db_stub.cc_classes[2]

    with Session() as seed:
        only_val = CC_Enum(value="RareShelf")
        b = Books(id=1, title="Solo")
        b.custom_column_2.append(only_val)
        seed.add_all([only_val, b])
        seed.commit()

    with Session() as session:
        calibre_db_stub = SimpleNamespace(session=session)
        helpers = _load_editbooks_cc_helpers(db_stub, calibre_db_stub)
        book = session.query(Books).filter(Books.id == 1).one()

        helpers["edit_cc_data"](1, book, {"custom_column_2": ""}, [cc_meta[1]])
        session.commit()

        assert session.query(CC_Enum).count() == 0


def test_clearing_all_custom_column_types_in_one_save_passes_calibre_fk_triggers():
    """Regression test for db41271d: clearing every custom column type in one save
    must not autoflush a NULL book FK before session.delete(del_cc) runs."""
    engine, Session, db_stub, _Tags, cc_meta = _build_calibre_cc_schema()
    Books = db_stub.Books
    cc_classes = db_stub.cc_classes

    with Session() as seed:
        shared_text = cc_classes[1](value="SharedText")
        unique_enum = cc_classes[2](value="UniqueEnum")
        shared_rating = cc_classes[3](value="8")
        seed.add_all([shared_text, unique_enum, shared_rating])

        b1 = Books(id=1, title="Target")
        b2 = Books(id=2, title="Other")
        b1.custom_column_1.append(shared_text)
        b2.custom_column_1.append(shared_text)
        b1.custom_column_2.append(unique_enum)
        b1.custom_column_3.append(shared_rating)
        b2.custom_column_3.append(shared_rating)
        seed.add_all([b1, b2])
        seed.flush()

        seed.add_all([
            cc_classes[4](value=42, book=1),
            cc_classes[5](value=True, book=1),
            cc_classes[6](value=3.5, book=1),
            cc_classes[7](value=datetime(2025, 1, 2), book=1),
            cc_classes[8](value="Some notes", book=1),
        ])
        seed.commit()

    with Session() as session:
        calibre_db_stub = SimpleNamespace(session=session)
        helpers = _load_editbooks_cc_helpers(db_stub, calibre_db_stub)
        book = session.query(Books).filter(Books.id == 1).one()

        # Clear every single custom column in one save (int/bool/float/datetime/comments
        # interleaved with shared text/enum/rating)
        to_save = {f"custom_column_{c.id}": "" for c in cc_meta}
        helpers["edit_cc_data"](1, book, to_save, cc_meta)
        session.commit()

        # Per-book rows for book 1 must be deleted cleanly
        for cc_id in (4, 5, 6, 7, 8):
            assert session.query(cc_classes[cc_id]).count() == 0
        # Unique enum orphaned -> deleted; shared text & rating still linked to book 2 -> kept
        assert session.query(cc_classes[2]).count() == 0
        assert session.query(cc_classes[1]).count() == 1
        assert session.query(cc_classes[3]).count() == 1
