# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import functools
import os
import re
import json
import time
import threading
from datetime import datetime, timezone
from urllib.parse import quote
import unidecode
from weakref import WeakSet
from uuid import uuid4

from sqlite3 import OperationalError as sqliteOperationalError
import sqlite3
from sqlalchemy import create_engine, event
from sqlalchemy import Table, Column, ForeignKey, CheckConstraint
from sqlalchemy import String, Integer, Boolean, TIMESTAMP, Float
from sqlalchemy.orm import aliased, relationship, sessionmaker, scoped_session, joinedload, selectinload, lazyload, object_session, Session
from sqlalchemy.orm.collections import InstrumentedList
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.ext.declarative import DeclarativeMeta
from sqlalchemy.exc import OperationalError
try:
    # Compatibility with sqlalchemy 2.0
    from sqlalchemy.orm import declarative_base
except ImportError:
    from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.pool import StaticPool, QueuePool
from sqlalchemy.sql.expression import and_, true, false, text, func, or_, literal_column
from sqlalchemy.sql import Select, select
from sqlalchemy.sql.elements import TextClause
from sqlalchemy.ext.associationproxy import association_proxy
from .cw_login import current_user
from flask_babel import gettext as _
from flask_babel import get_locale
from flask import flash, g, has_request_context

from . import book_filter, logger, ub, isoLanguages
from .library import writer
from .pagination import Pagination
from .string_helper import strip_whitespaces

log = logger.create()

cc_exceptions = ['composite', 'series']
cc_classes = {}

Base = declarative_base()

books_authors_link = Table('books_authors_link', Base.metadata,
                           Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                           Column('author', Integer, ForeignKey('authors.id'), primary_key=True)
                           )

books_tags_link = Table('books_tags_link', Base.metadata,
                        Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                        Column('tag', Integer, ForeignKey('tags.id'), primary_key=True)
                        )

books_series_link = Table('books_series_link', Base.metadata,
                          Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                          Column('series', Integer, ForeignKey('series.id'), primary_key=True)
                          )

books_ratings_link = Table('books_ratings_link', Base.metadata,
                           Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                           Column('rating', Integer, ForeignKey('ratings.id'), primary_key=True)
                           )

books_languages_link = Table('books_languages_link', Base.metadata,
                             Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                             Column('lang_code', Integer, ForeignKey('languages.id'), primary_key=True)
                             )

books_publishers_link = Table('books_publishers_link', Base.metadata,
                              Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                              Column('publisher', Integer, ForeignKey('publishers.id'), primary_key=True)
                              )

# calibre 9+ only: page counts from "Count pages" (pages = 0 until counted).
# Check HAS_PAGES_TABLE before querying it; older libraries don't have the table.
books_pages_link = Table('books_pages_link', Base.metadata,
                         Column('book', Integer, ForeignKey('books.id'), primary_key=True),
                         Column('pages', Integer)
                         )
HAS_PAGES_TABLE = False


def pages_column():
    """Correlated subquery for a book's page count (NULL when uncounted). Only when HAS_PAGES_TABLE."""
    from sqlalchemy import select
    # calibre writes 0 while waiting and negative codes when counting failed: only > 0 is a count
    from sqlalchemy import case
    return select(case((books_pages_link.c.pages > 0, books_pages_link.c.pages), else_=None)) \
        .where(books_pages_link.c.book == Books.id).correlate(Books).scalar_subquery()


def ids_in(column, ids):
    """``column IN ids`` for any number of ids. A plain in_() binds one variable per id, and
    SQLite refuses a statement with more than 32766 of them."""
    listed = func.json_each(json.dumps(sorted(ids))).table_valued("value")
    return column.in_(select(listed.c.value))


class Library_Id(Base):
    __tablename__ = 'library_id'
    id = Column(Integer, primary_key=True)
    uuid = Column(String, nullable=False)


class Identifiers(Base):
    __tablename__ = 'identifiers'

    id = Column(Integer, primary_key=True)
    type = Column(String(collation='NOCASE'), nullable=False, default="isbn")
    val = Column(String(collation='NOCASE'), nullable=False)
    book = Column(Integer, ForeignKey('books.id'), nullable=False)

    def __init__(self, val, id_type, book):
        super().__init__()
        self.val = val
        self.type = id_type
        self.book = book

    def format_type(self):
        format_type = self.type.lower()
        if format_type == 'amazon':
            return "Amazon"
        elif format_type.startswith("amazon_"):
            return "Amazon.{0}".format(format_type[7:].lower().replace("uk","co.uk"))
        elif format_type == "isbn":
            return "ISBN"
        elif format_type == "doi":
            return "DOI"
        elif format_type == "douban":
            return "Douban"
        elif format_type == "goodreads":
            return "Goodreads"
        elif format_type == "babelio":
            return "Babelio"
        elif format_type == "google":
            return "Google Books"
        elif format_type == "kobo":
            return "Kobo"
        elif format_type == "itunes":
            return "Apple Books"
        elif format_type == "barnesnoble":
            return "Barnes & Noble"
        elif format_type == "litres":
            return "ЛитРес"
        elif format_type == "issn":
            return "ISSN"
        elif format_type == "isfdb":
            return "ISFDB"
        elif format_type == "lubimyczytac":
            return "Lubimyczytac"
        elif format_type == "databazeknih":
            return "Databáze knih"
        elif format_type == "hardcover-slug":
            return "Hardcover"
        elif format_type == "storygraph":
            return "StoryGraph"
        elif format_type == "smashwords":
            return "Smashwords"
        elif format_type == "ebooks":
            return "Ebooks.com"
        else:
            return self.type

    def __repr__(self):
        format_type = self.type.lower()
        if format_type == "amazon" or format_type == "asin":
            return "https://amazon.com/dp/{0}".format(self.val)
        elif format_type.startswith('amazon_'):
            return "https://amazon.{0}/dp/{1}".format(format_type[7:].lower().replace("uk","co.uk"), self.val)
        elif format_type == "isbn":
            return "https://www.worldcat.org/isbn/{0}".format(self.val)
        elif format_type == "doi":
            return "https://dx.doi.org/{0}".format(self.val)
        elif format_type == "goodreads":
            return "https://www.goodreads.com/book/show/{0}".format(self.val)
        elif format_type == "babelio":
            return "https://www.babelio.com/livres/titre/{0}".format(self.val)
        elif format_type == "douban":
            return "https://book.douban.com/subject/{0}".format(self.val)
        elif format_type == "google":
            return "https://books.google.com/books?id={0}".format(self.val)
        elif format_type == "kobo":
            return "https://www.kobo.com/ebook/{0}".format(self.val)
        elif format_type == "barnesnoble":
            return "https://www.barnesandnoble.com/w/{0}".format(self.val)
        elif format_type == "lubimyczytac":
            return "https://lubimyczytac.pl/ksiazka/{0}/ksiazka".format(self.val)
        elif format_type == "litres":
            return "https://www.litres.ru/{0}".format(self.val)
        elif format_type == "issn":
            return "https://portal.issn.org/resource/ISSN/{0}".format(self.val)
        elif format_type == "isfdb":
            return "https://www.isfdb.org/cgi-bin/pl.cgi?{0}".format(self.val)
        elif format_type == "databazeknih":
            return "https://www.databazeknih.cz/knihy/{0}".format(self.val)
        elif format_type == "hardcover-slug":
            return "https://hardcover.app/books/{0}".format(self.val)
        elif format_type == "ibdb":
            return "https://ibdb.dev/book/{0}".format(self.val)
        elif format_type == "itunes":
            return "https://books.apple.com/book/id{0}".format(self.val)
        elif format_type == "storygraph":
            return "https://app.thestorygraph.com/books/{0}".format(self.val)
        elif format_type == "smashwords":
            return "https://www.smashwords.com/books/view/{0}".format(self.val)
        elif format_type == "ebooks":
            return "https://www.ebooks.com/en-{0}".format(self.val)
        elif self.val.lower().startswith("javascript:"):
            return quote(self.val)
        elif self.val.lower().startswith("data:"):
            link, __, __ = str.partition(self.val, ",")
            return link
        else:
            return "{0}".format(self.val)


class Comments(Base):
    __tablename__ = 'comments'

    id = Column(Integer, primary_key=True)
    book = Column(Integer, ForeignKey('books.id'), nullable=False, unique=True)
    text = Column(String(collation='NOCASE'), nullable=False)

    def __init__(self, comment, book):
        super().__init__()
        self.text = comment
        self.book = book

    def get(self):
        return self.text

    def __repr__(self):
        return "<Comments({0})>".format(self.text)


class Tags(Base):
    __tablename__ = 'tags'

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(collation='NOCASE'), unique=True, nullable=False)

    def __init__(self, name):
        super().__init__()
        self.name = name

    def get(self):
        return self.name

    def __eq__(self, other):
        return self.name == other

    def __repr__(self):
        return "<Tags('{0})>".format(self.name)


class Authors(Base):
    __tablename__ = 'authors'

    id = Column(Integer, primary_key=True)
    name = Column(String(collation='NOCASE'), unique=True, nullable=False)
    sort = Column(String(collation='NOCASE'))
    link = Column(String, nullable=False, default="")

    def __init__(self, name, sort, link=""):
        super().__init__()
        self.name = name
        self.sort = sort
        self.link = link

    def get(self):
        return self.name

    def __eq__(self, other):
        return self.name == other

    def __repr__(self):
        return "<Authors('{0},{1}{2}')>".format(self.name, self.sort, self.link)


class Series(Base):
    __tablename__ = 'series'

    id = Column(Integer, primary_key=True)
    name = Column(String(collation='NOCASE'), unique=True, nullable=False)
    sort = Column(String(collation='NOCASE'))

    def __init__(self, name, sort):
        super().__init__()
        self.name = name
        self.sort = sort

    def get(self):
        return self.name

    def __eq__(self, other):
        return self.name == other

    def __repr__(self):
        return "<Series('{0},{1}')>".format(self.name, self.sort)


class Ratings(Base):
    __tablename__ = 'ratings'

    id = Column(Integer, primary_key=True)
    rating = Column(Integer, CheckConstraint('rating>-1 AND rating<11'), unique=True)

    def __init__(self, rating):
        super().__init__()
        self.rating = rating

    def get(self):
        return self.rating

    def __eq__(self, other):
        return self.rating == other

    def __repr__(self):
        return "<Ratings('{0}')>".format(self.rating)


class Languages(Base):
    __tablename__ = 'languages'

    id = Column(Integer, primary_key=True)
    lang_code = Column(String(collation='NOCASE'), nullable=False, unique=True)

    def __init__(self, lang_code):
        super().__init__()
        self.lang_code = lang_code

    def get(self):
        if hasattr(self, "language_name"):
            return self.language_name
        else:
            return self.lang_code

    def __eq__(self, other):
        return self.lang_code == other

    def __repr__(self):
        return "<Languages('{0}')>".format(self.lang_code)


class Publishers(Base):
    __tablename__ = 'publishers'

    id = Column(Integer, primary_key=True)
    name = Column(String(collation='NOCASE'), nullable=False, unique=True)
    sort = Column(String(collation='NOCASE'))

    def __init__(self, name, sort):
        super().__init__()
        self.name = name
        self.sort = sort

    def get(self):
        return self.name

    def __eq__(self, other):
        return self.name == other

    def __repr__(self):
        return "<Publishers('{0},{1}')>".format(self.name, self.sort)


class Data(Base):
    __tablename__ = 'data'
    __table_args__ = {'schema': 'calibre'}

    id = Column(Integer, primary_key=True)
    book = Column(Integer, ForeignKey('books.id'), nullable=False)
    format = Column(String(collation='NOCASE'), nullable=False)
    uncompressed_size = Column(Integer, nullable=False)
    name = Column(String, nullable=False)

    def __init__(self, book, book_format, uncompressed_size, name):
        super().__init__()
        self.book = book
        self.format = book_format
        self.uncompressed_size = uncompressed_size
        self.name = name

    # ToDo: Check
    def get(self):
        return self.name

    def __repr__(self):
        return "<Data('{0},{1}{2}{3}')>".format(self.book, self.format, self.uncompressed_size, self.name)


class Metadata_Dirtied(Base):
    __tablename__ = 'metadata_dirtied'
    id = Column(Integer, primary_key=True, autoincrement=True)
    book = Column(Integer, ForeignKey('books.id'), nullable=False, unique=True)

    def __init__(self, book):
        super().__init__()
        self.book = book


# Import BookFormatChecksum from progress_syncing.models to keep model definition centralized
# Import directly from models module to avoid triggering progress_syncing/__init__.py chain
# which would cause circular import (models needs Base from db, but progress_syncing imports kosync)
from .progress_syncing import models as _progress_models  # noqa: E402
BookFormatChecksum = _progress_models.BookFormatChecksum


class Books(Base):
    __tablename__ = 'books'

    DEFAULT_PUBDATE = datetime(101, 1, 1, 0, 0, 0, 0)  # ("0101-01-01 00:00:00+00:00")
    _has_isbn_column = None

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(collation='NOCASE'), nullable=False, default='Unknown')
    sort = Column(String(collation='NOCASE'))
    author_sort = Column(String(collation='NOCASE'))
    timestamp = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))
    pubdate = Column(TIMESTAMP, default=DEFAULT_PUBDATE)
    series_index = Column(String, nullable=False, default="1.0")
    last_modified = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))
    path = Column(String, default="", nullable=False)
    has_cover = Column(Integer, default=0)
    uuid = Column(String)

    authors = relationship(Authors, secondary=books_authors_link, backref='books', lazy='selectin')
    tags = relationship(Tags, secondary=books_tags_link, backref='books', order_by="Tags.name", lazy='selectin')
    comments = relationship(Comments, backref='books', lazy='selectin')
    data = relationship(Data, backref='books', lazy='selectin')
    series = relationship(Series, secondary=books_series_link, backref='books', lazy='selectin')
    ratings = relationship(Ratings, secondary=books_ratings_link, backref='books', lazy='selectin')
    languages = relationship(Languages, secondary=books_languages_link, backref='books', lazy='selectin')
    publishers = relationship(Publishers, secondary=books_publishers_link, backref='books', lazy='selectin')
    identifiers = relationship(Identifiers, backref='books', lazy='selectin')

    def __init__(self, title, sort, author_sort, timestamp, pubdate, series_index, last_modified, path, has_cover,
                 authors, tags, languages=None):
        super().__init__()
        self.title = title
        self.sort = sort
        self.author_sort = author_sort
        self.timestamp = timestamp
        self.pubdate = pubdate
        self.series_index = series_index
        self.last_modified = last_modified
        self.path = path
        self.has_cover = (has_cover is not None)

    def __repr__(self):
        return "<Books('{0},{1}{2}{3}{4}{5}{6}{7}{8}')>".format(self.title, self.sort, self.author_sort,
                                                                self.timestamp, self.pubdate, self.series_index,
                                                                self.last_modified, self.path, self.has_cover)

    @property
    def atom_timestamp(self):
        # OPDS <updated> and link mtime mean "last changed", so clients notice edits
        # (#1146); the added date is only the fallback.
        stamp = self.last_modified or self.timestamp
        return stamp.strftime('%Y-%m-%dT%H:%M:%S+00:00') if stamp else ''

    @property
    def custom_extra_fill(self):
        out = []
        for col_id in cc_classes:
            val = getattr(self, 'custom_column_' + str(col_id), None)
            if val:
                col_def = object_session(self).query(CustomColumns).filter(CustomColumns.id == col_id).first()
                name = col_def.name if col_def else "Column {}".format(col_id)
                values = val if isinstance(val, list) else [val]
                for item in values:
                    if hasattr(item, 'value'):
                        out.append({
                            'name': name,
                            'value': item.value
                        })
        return out


    @property
    def isbn(self):
        for identifier in self.identifiers:
            if identifier.type and identifier.type.lower() == "isbn":
                return identifier.val or ""
        if self._has_isbn_column:
            session = object_session(self)
            if session is not None:
                try:
                    value = session.execute(text("SELECT isbn FROM books WHERE id = :id"),
                                            {"id": self.id}).scalar()
                    return value or ""
                except Exception:
                    Books._has_isbn_column = False
                    return ""
        return ""


class CustomColumns(Base):
    __tablename__ = 'custom_columns'

    id = Column(Integer, primary_key=True)
    label = Column(String)
    name = Column(String)
    datatype = Column(String)
    mark_for_delete = Column(Boolean)
    editable = Column(Boolean)
    display = Column(String)
    is_multiple = Column(Boolean)
    normalized = Column(Boolean)

    def get_display_dict(self):
        display_dict = json.loads(self.display)
        return display_dict

    def to_json(self, value, extra, sequence):
        content = dict()
        content['table'] = "custom_column_" + str(self.id)
        content['column'] = "value"
        content['datatype'] = self.datatype
        content['is_multiple'] = None if not self.is_multiple else "|"
        content['kind'] = "field"
        content['name'] = self.name
        content['search_terms'] = ['#' + self.label]
        content['label'] = self.label
        content['colnum'] = self.id
        content['display'] = self.get_display_dict()
        content['is_custom'] = True
        content['is_category'] = self.datatype in ['text', 'rating', 'enumeration', 'series']
        content['link_column'] = "value"
        content['category_sort'] = "value"
        content['is_csp'] = False
        content['is_editable'] = self.editable
        content['rec_index'] = sequence + 22     # toDo why ??
        if isinstance(value, datetime):
            content['#value#'] = {"__class__": "datetime.datetime",
                                  "__value__": value.strftime("%Y-%m-%dT%H:%M:%S+00:00")}
        else:
            content['#value#'] = value
        content['#extra#'] = extra
        content['is_multiple2'] = {} if not self.is_multiple else {"cache_to_list": "|", "ui_to_list": ",",
                                                                   "list_to_ui": ", "}
        return json.dumps(content, ensure_ascii=False)


class AlchemyEncoder(json.JSONEncoder):

    def default(self, o):
        if isinstance(o.__class__, DeclarativeMeta):
            # an SQLAlchemy class
            fields = {}
            for field in [x for x in dir(o) if not x.startswith('_') and x != 'metadata' and x != "password"]:
                if field == 'books':
                    continue
                data = o.__getattribute__(field)
                try:
                    if isinstance(data, str):
                        data = data.replace("'", "\'")
                    elif isinstance(data, InstrumentedList):
                        el = list()
                        # ele = None
                        for ele in data:
                            if hasattr(ele, 'value'):       # converter for custom_column values
                                if isinstance(ele.value, datetime):
                                    el.append(ele.value.date().isoformat())
                                else:
                                    el.append(str(ele.value))
                            elif ele.get:
                                el.append(ele.get())
                            else:
                                el.append(json.dumps(ele, cls=AlchemyEncoder))
                        if field == 'authors':
                            data = " & ".join(el)
                        else:
                            data = ",".join(el)
                        if data == '[]':
                            data = ""
                    else:
                        json.dumps(data)
                    fields[field] = data
                except Exception:
                    fields[field] = ""
            # a json-encodable dict
            return fields

        return json.JSONEncoder.default(self, o)


_PIN_KEY = "_calibre_db_session"
# How long a thread without a session waits for a running reconnect to finish.
RECONNECT_WAIT_SECONDS = 30


def _pinned_request_session():
    if not has_request_context():
        return None
    return g.get(_PIN_KEY)


def _pin_request_session(session):
    if has_request_context():
        setattr(g, _PIN_KEY, session)


def release_request_session():
    """Drop and close the session pinned to the current request, if any."""
    if not has_request_context():
        return
    session = g.pop(_PIN_KEY, None)
    if session is not None:
        try:
            session.close()
        except Exception:
            pass


# Calibre queries call Python functions (lower, title_sort) once per row from inside
# SQLite, and every call has to take the GIL back. Several threads doing that at once hand
# the GIL back and forth per row: 4 concurrent searches on 20k books took 16.6 s, against
# 1.1 s run one after another. So calibre queries run one at a time, with all rows fetched
# inside the lock (prebuffer_rows), which is what the single-threaded gevent server did
# implicitly. Everything else about a request still runs in parallel.
_query_lock = threading.RLock()
_in_query = threading.local()  # depth of _query_lock held by this thread


class CalibreSession(Session):
    def execute(self, statement, params=None, *, execution_options=None, **kw):
        if not _is_read(statement):
            return super().execute(statement, params, execution_options=execution_options, **kw)
        # Flush pending changes first, outside the lock: a write can wait up to the SQLite
        # busy timeout for another thread's transaction, and that thread may itself be
        # waiting for this lock.
        nested = getattr(_in_query, "depth", 0) > 0
        if self.autoflush and not self._flushing and not nested:
            self._autoflush()
        if not nested:
            # Same reason: building the user's restrictions may read app.db.
            CalibreDB.book_restriction()
        options = {"prebuffer_rows": True}
        if execution_options:
            options.update(execution_options)
        with _query_lock:
            _in_query.depth = getattr(_in_query, "depth", 0) + 1
            try:
                if not nested:
                    return super().execute(statement, params, execution_options=options, **kw)
                # A SELECT inside another one (an eager load) must never flush: the flush
                # would wait for SQLite's write lock while this thread holds the query
                # lock, and the thread holding the write lock may be waiting for the query
                # lock (stalls until the 30 s busy timeout). The outer query already flushed.
                with self.no_autoflush:
                    return super().execute(statement, params, execution_options=options, **kw)
            finally:
                _in_query.depth -= 1


def undo_on_rollback(session, undo):
    """Call undo() if the session's transaction is rolled back; forget it once it commits.
    For changes outside the database, such as moved files."""
    session.info.setdefault("undo_on_rollback", []).append(undo)


@event.listens_for(CalibreSession, "after_commit")
def _forget_undo(session):
    session.info.pop("undo_on_rollback", None)


@event.listens_for(CalibreSession, "after_rollback")
def _run_undo(session):
    for undo in reversed(session.info.pop("undo_on_rollback", [])):
        undo()


def _is_read(statement):
    """Only plain SELECTs take the query lock; writes and anything unknown do not."""
    if isinstance(statement, Select):
        return True
    if isinstance(statement, TextClause):
        return statement.text.lstrip().lower().startswith("select")
    return False


def _name_words(name):
    return sorted(re.findall(r"\w+", (name or "").casefold()))


def _ordered_authors(book):
    """book.authors in the order of book.author_sort ("Sort A & Sort B"); authors the
    sort string doesn't name follow in their stored order."""
    # An author can vanish mid-ingest; skip the None instead of a 500 (#1358).
    remaining = [a for a in (book.authors or []) if a is not None]
    ordered = []
    for name in (book.author_sort or "").split("&"):
        name = strip_whitespaces(name)
        if not name:
            continue
        matches = [a for a in remaining if a.sort == name]
        if not matches:
            # author_sort out of step with the authors' own sort (written in display
            # order, or with stray commas by another tool): try the display name (#1079).
            matches = [a for a in remaining if a.name == name]
        if not matches:
            # Older CWA versions stored "Jane Austen" as the author's sort name, while
            # author_sort has "Austen, Jane".
            matches = [a for a in remaining if _name_words(a.name) == _name_words(name)]
        for author in matches:
            ordered.append(author)
            remaining.remove(author)
    return ordered + remaining


# Relationships the classic book-list templates (index.html, author.html) never show.
# Every Books relationship is lazy="selectin", so each list page ran a query per relationship
# for the page and again for the random books; on those pages they now load only if touched.
_UNSHOWN_ON_LISTS = ("comments", "identifiers", "publishers", "languages", "tags")


def _book_list_options(light):
    options = [selectinload(Books.authors), selectinload(Books.data),
               selectinload(Books.series), selectinload(Books.ratings)]
    if light:
        options += [lazyload(getattr(Books, name)) for name in _UNSHOWN_ON_LISTS]
    return options


class CalibreDB:
    _init = False
    engine = None
    config = None
    session_factory = None
    # This is a WeakSet so that references here don't keep other CalibreDB
    # instances alive once they reach the end of their respective scopes
    instances = WeakSet()
    _reconnect_lock = threading.RLock()  # Reentrant lock to prevent concurrent reconnect operations
    _db_file_id = None  # (path, st_dev, st_ino) of the metadata.db the engine opened

    # The session is per thread: one Session (and so one SQLite connection) shared between the
    # web thread and worker threads deadlocks when either runs a Python UDF (GIL vs the
    # connection mutex). Setting it to None still marks this instance as disconnected.
    #
    # Within a request the session is also pinned: a reconnect (ingest calls
    # /cwa-internal/reconnect-db after every batch) swaps session_factory, and a request that
    # picked up the new registry halfway through mixed objects from two sessions
    # ("Object '<Authors>' is already attached to session ..."). The pinned session keeps
    # serving the request on the old engine until teardown closes it.
    @property
    def session(self):
        # The pin wins even while a reconnect has this instance marked disconnected
        # (_session None): that request already holds a working session.
        session = _pinned_request_session()
        if session is None:
            if self._session is None or CalibreDB.session_factory is None:
                # Mid-reconnect: dispose() marked every instance disconnected and setup_db()
                # is rebuilding under _reconnect_lock. Worker threads (duplicate scan,
                # thumbnails) have no pinned session, so wait for the reconnect to finish
                # instead of handing them None. The reconnecting thread holds the lock
                # (RLock) and so never waits here.
                if CalibreDB._reconnect_lock.acquire(timeout=RECONNECT_WAIT_SECONDS):
                    CalibreDB._reconnect_lock.release()
                if self._session is None or CalibreDB.session_factory is None:
                    return self._session
            session = CalibreDB.session_factory()
            _pin_request_session(session)
        if session.expire_on_commit != self._expire_on_commit:
            session.expire_on_commit = self._expire_on_commit
        return session

    @session.setter
    def session(self, value):
        self._session = value

    _session = None
    _expire_on_commit = True

    def __init__(self, expire_on_commit=True, init=False):
        """ Initialize a new CalibreDB session
        """
        self.session = None
        if init:
            self.init_db(expire_on_commit)

    def init_db(self, expire_on_commit=True):
        if self._init:
            self.init_session(expire_on_commit)

        # dispose() and setup_db() walk this set under _reconnect_lock; adding to it from
        # another thread mid-walk failed background tasks with "Set changed size during
        # iteration" (seen in the soak during reconnects).
        with CalibreDB._reconnect_lock:
            self.instances.add(self)

    def init_session(self, expire_on_commit=True):
        if self.session_factory is None:
            log.error("Cannot init session: session_factory is None")
            return
        self._expire_on_commit = expire_on_commit
        self.session = self.session_factory()
        self.create_functions(self.config)

    def ensure_session(self, expire_on_commit=True):
        """Ensure a valid SQLAlchemy session exists.
        This protects against brief windows where dispose() nulled the session during a reconnect.
        Holds lock during entire recreation to prevent race conditions.
        """
        if self.session is not None:
            return  # Fast path - session already exists
        
        # Session is None - need to recreate it
        # Acquire lock to ensure atomic recreation (no interruption by dispose)
        with self._reconnect_lock:
            # Double-check after acquiring lock (another thread may have recreated it)
            if self.session is not None:
                return
            
            # Try to recreate session from factory
            if self.session_factory is not None:
                try:
                    self.init_session(expire_on_commit)
                    return  # Success
                except Exception as ex:
                    log.error(f"Failed to init session from factory: {ex}")
            
            # Factory is None or init failed - try to rebuild entire database setup
            if self.config and getattr(self.config, 'config_calibre_dir', None):
                try:
                    log.warning("Session factory unavailable, attempting to rebuild database setup")
                    # Note: setup_db will call dispose() which is safe because we hold _reconnect_lock (RLock is reentrant)
                    self.setup_db(self.config.config_calibre_dir, ub.app_DB_path)
                    # After setup_db, session_factory should exist, try to init session
                    if self.session is None and self.session_factory is not None:
                        self.init_session(expire_on_commit)
                        if self.session is not None:
                            return
                except Exception as ex:
                    log.error(f"Failed to rebuild database setup in ensure_session: {ex}")

            # Fallback: attempt to initialize from app.db if config is missing or setup failed
            if self.session is None and ub.app_DB_path:
                try:
                    log.warning("Session still unavailable; attempting init from app.db")
                    from .calibre_init import init_calibre_db_from_app_db
                    if init_calibre_db_from_app_db(ub.app_DB_path):
                        self.init_session(expire_on_commit)
                        if self.session is not None:
                            return
                except Exception as ex:
                    log.error(f"Failed to init session from app.db in ensure_session: {ex}")
            
            # If we still don't have a session, log warning
            # Don't raise exception - let caller handle AttributeError if they try to use None session
            if self.session is None:
                log.error("ensure_session: Unable to create session - session factory and config unavailable")

    @classmethod
    def setup_db_cc_classes(cls, cc):
        cc_ids = []
        books_custom_column_links = {}
        for row in cc:
            if row.datatype not in cc_exceptions:
                if row.datatype == 'series':
                    dicttable = {'__tablename__': 'books_custom_column_' + str(row.id) + '_link',
                                 'id': Column(Integer, primary_key=True),
                                 'book': Column(Integer, ForeignKey('books.id'),
                                                primary_key=True),
                                 'map_value': Column('value', Integer,
                                                     ForeignKey('custom_column_' +
                                                                str(row.id) + '.id'),
                                                     primary_key=True),
                                 'extra': Column(Float),
                                 'asoc': relationship('custom_column_' + str(row.id), uselist=False),
                                 'value': association_proxy('asoc', 'value')
                                 }
                    books_custom_column_links[row.id] = type(str('books_custom_column_' + str(row.id) + '_link'),
                                                             (Base,), dicttable)
                if row.datatype in ['rating', 'text', 'enumeration']:
                    books_custom_column_links[row.id] = Table('books_custom_column_' + str(row.id) + '_link',
                                                              Base.metadata,
                                                              Column('book', Integer, ForeignKey('books.id'),
                                                                     primary_key=True),
                                                              Column('value', Integer,
                                                                     ForeignKey('custom_column_' +
                                                                                str(row.id) + '.id'),
                                                                     primary_key=True)
                                                              )
                cc_ids.append([row.id, row.datatype])

                ccdict = {'__tablename__': 'custom_column_' + str(row.id),
                          'id': Column(Integer, primary_key=True)}
                if row.datatype == 'float':
                    ccdict['value'] = Column(Float)
                elif row.datatype == 'int':
                    ccdict['value'] = Column(Integer)
                elif row.datatype == 'datetime':
                    ccdict['value'] = Column(TIMESTAMP)
                elif row.datatype == 'bool':
                    ccdict['value'] = Column(Boolean)
                else:
                    ccdict['value'] = Column(String)
                if row.datatype in ['float', 'int', 'bool', 'datetime', 'comments']:
                    ccdict['book'] = Column(Integer, ForeignKey('books.id'))
                cc_classes[row.id] = type(str('custom_column_' + str(row.id)), (Base,), ccdict)

        for cc_id in cc_ids:
            if cc_id[1] in ['bool', 'int', 'float', 'datetime', 'comments']:
                setattr(Books,
                        'custom_column_' + str(cc_id[0]),
                        relationship(cc_classes[cc_id[0]],
                                     primaryjoin=(
                                         Books.id == cc_classes[cc_id[0]].book),
                                     backref='books'))
            elif cc_id[1] == 'series':
                setattr(Books,
                        'custom_column_' + str(cc_id[0]),
                        relationship(books_custom_column_links[cc_id[0]],
                                     backref='books'))
            else:
                setattr(Books,
                        'custom_column_' + str(cc_id[0]),
                        relationship(cc_classes[cc_id[0]],
                                     secondary=books_custom_column_links[cc_id[0]],
                                     backref='books'))

        return cc_classes

    @classmethod
    def check_valid_db(cls, config_calibre_dir, app_db_path, config_calibre_uuid):
        if not config_calibre_dir:
            return False, False
        dbpath = os.path.join(config_calibre_dir, "metadata.db")
        if not os.path.exists(dbpath):
            return False, False
        db_writable = os.access(dbpath, os.W_OK)
        try:
            check_engine = create_engine('sqlite://',
                                         echo=False,
                                         isolation_level="SERIALIZABLE",
                                         connect_args={'check_same_thread': False, 'timeout': 30},
                                         poolclass=StaticPool)
            with check_engine.begin() as connection:
                connection.execute(text("attach database '{}' as calibre;".format(dbpath)))
                connection.execute(text("attach database '{}' as app_settings;".format(app_db_path)))
                # Try enabling WAL to improve concurrency unless running on a network share
                # Controlled by env var NETWORK_SHARE_MODE (default False)
                try:
                    nsm = os.getenv('NETWORK_SHARE_MODE', 'False').lower() in ('1', 'true', 'yes', 'on')
                    if not nsm and db_writable:
                        connection.execute(text("PRAGMA calibre.journal_mode=WAL"))
                        connection.execute(text("PRAGMA app_settings.journal_mode=WAL"))
                    else:
                        reason = "NETWORK_SHARE_MODE=true" if nsm else "metadata.db not writable"
                        log.warning("WAL mode disabled for calibre/app_settings (%s)", reason)
                except Exception:
                    pass
                local_session = scoped_session(sessionmaker())
                local_session.configure(bind=connection)
                database_uuid = local_session().query(Library_Id).one_or_none()
                # local_session.dispose()

            check_engine.connect()
            db_change = config_calibre_uuid != database_uuid.uuid
        except Exception:
            return False, False
        return True, db_change

    @classmethod
    def update_config(cls, config):
        cls.config = config

    @classmethod
    def setup_db(cls, config_calibre_dir, app_db_path):
        # Wrap entire method in lock to ensure atomic setup operation
        # RLock is reentrant, so nested calls (e.g., from reconnect_db) are safe
        with cls._reconnect_lock:
            # Always call dispose to clean up old sessions/connections
            cls.dispose()

            if not config_calibre_dir:
                log.error("setup_db failed: config_calibre_dir is None or empty")
                if cls.config:
                    cls.config.invalidate()
                return None

            dbpath = os.path.join(config_calibre_dir, "metadata.db")
            if not os.path.exists(dbpath):
                log.error(f"setup_db failed: metadata.db not found at {dbpath}")
                if cls.config:
                    if hasattr(cls.config, "invalidate"):
                        cls.config.invalidate()
                return None

            db_writable = os.access(dbpath, os.W_OK)

            writer.drop_wal_of_replaced_db(dbpath)
            try:
                cls.engine = create_engine('sqlite://',
                                           echo=False,
                                           isolation_level="SERIALIZABLE",
                                           connect_args={'check_same_thread': False, 'timeout': 30},
                                           poolclass=QueuePool, pool_size=10, max_overflow=64,
                                           pool_timeout=60)
                # Each thread gets its own connection: SQLite's per-connection mutex and the GIL
                # deadlock when two threads share one connection and either runs a Python UDF.
                def _attach(dbapi_connection, connection_record, _db=dbpath, _app=app_db_path):
                    _on_sqlite_connect(dbapi_connection, connection_record)
                    writer.drop_wal_of_replaced_db(_db)
                    cur = dbapi_connection.cursor()
                    # As calibre itself runs: without it the ON DELETE CASCADE of
                    # books_pages_link and book_format_checksums never fires and their
                    # orphans later abort writes with "Foreign key violation" (#1523).
                    # Must run outside a transaction, so here at connect time.
                    cur.execute("PRAGMA foreign_keys=ON")
                    cur.execute("attach database ? as calibre", (_db,))
                    cur.execute("attach database ? as app_settings", (_app,))
                    cur.close()
                event.listen(cls.engine, "connect", _attach)
                with cls.engine.begin() as connection:
                    # Try enabling WAL to improve concurrency unless running on a network share
                    # Controlled by env var NETWORK_SHARE_MODE (default False)
                    try:
                        nsm = os.getenv('NETWORK_SHARE_MODE', 'False').lower() in ('1', 'true', 'yes', 'on')
                        if not nsm and db_writable:
                            connection.execute(text("PRAGMA calibre.journal_mode=WAL"))
                            connection.execute(text("PRAGMA app_settings.journal_mode=WAL"))
                        else:
                            reason = "NETWORK_SHARE_MODE=true" if nsm else "metadata.db not writable"
                            log.warning("WAL mode disabled for calibre/app_settings (%s)", reason)
                    except Exception:
                        pass

                conn = cls.engine.connect()
                # conn.text_factory = lambda b: b.decode(errors = 'ignore') possible fix for #1302
            except Exception as ex:
                log.error(f"setup_db failed during engine creation: {ex}")
                if cls.config:
                    if hasattr(cls.config, "invalidate"):
                        cls.config.invalidate(ex)
                return None

            if cls.config:
                cls.config.db_configured = True

            if not cc_classes:
                try:
                    cc = conn.execute(text("SELECT id, datatype FROM custom_columns"))
                    cls.setup_db_cc_classes(cc)
                except OperationalError as e:
                    log.error_or_exception(e)
                    if cls.config:
                        if hasattr(cls.config, "invalidate"):
                            cls.config.invalidate(e)
                    return None

            try:
                cols = conn.execute(text("PRAGMA calibre.table_info(books)")).fetchall()
                Books._has_isbn_column = any(row[1] == "isbn" for row in cols)
            except Exception:
                Books._has_isbn_column = False
            global HAS_PAGES_TABLE
            try:
                HAS_PAGES_TABLE = conn.execute(text(
                    "SELECT 1 FROM calibre.sqlite_master WHERE type = 'table' AND name = 'books_pages_link'"
                )).first() is not None
            except Exception:
                HAS_PAGES_TABLE = False

            cls.session_factory = scoped_session(sessionmaker(autocommit=False,
                                                              autoflush=True,
                                                              bind=cls.engine, future=True,
                                                              class_=CalibreSession))
            for inst in list(cls.instances):
                inst.init_session()

            # Ensure progress syncing tables exist in metadata.db (book checksums)
            from .progress_syncing.models import ensure_calibre_db_tables
            from .progress_syncing.settings import is_koreader_sync_enabled
            if (
                db_writable
                and not os.getenv('NETWORK_SHARE_MODE', 'False').lower() in ('1', 'true', 'yes', 'on')
                and is_koreader_sync_enabled()
            ):
                ensure_calibre_db_tables(conn)

            try:
                st = os.stat(dbpath)
                cls._db_file_id = (dbpath, st.st_dev, st.st_ino)
                writer.remember_db_files(dbpath)
            except OSError:
                cls._db_file_id = None
            cls._init = True
        # End of with cls._reconnect_lock

    @classmethod
    def library_file_replaced(cls):
        """True when metadata.db at the opened path is now a different file: a sync
        tool wrote a new copy and renamed it over the old one, which open connections
        keep reading (#1701)."""
        file_id = cls._db_file_id
        if not file_id:
            return False
        try:
            st = os.stat(file_id[0])
        except OSError:
            return False
        if (st.st_dev, st.st_ino) != file_id[1:]:
            return True
        writer.remember_db_files(file_id[0])
        return False

    def get_book(self, book_id):
        self.ensure_session()
        return self.session.query(Books).filter(Books.id == book_id).first()

    @staticmethod
    def _book_load_options():
        rels = [Books.authors, Books.tags, Books.comments, Books.data, Books.series,
                Books.ratings, Books.languages, Books.publishers, Books.identifiers]
        rels += [rel for rel in (getattr(Books, 'custom_column_' + str(cc_id), None) for cc_id in cc_classes)
                 if rel is not None]
        return [selectinload(rel) for rel in rels]

    def get_filtered_book(self, book_id, allow_show_archived=False, load_relations=True):
        self.ensure_session()
        # Eagerly load every relationship, custom columns included, so editing still works
        # if a db reconnect detaches the book mid-request (#1536). selectinload runs one
        # small query per relationship; joinedload on all of them multiplied the rows
        # (authors x tags x formats x identifiers ...) into one large join.
        # Callers that only read the book's own columns (covers) skip that: a page of
        # covers ran a dozen queries per cover (#1509).
        query = self.session.query(Books)
        if load_relations:
            query = query.options(*self._book_load_options())
        else:
            # Books' relationships default to selectin, so switch them off explicitly.
            query = query.options(lazyload('*'))
        return (query
                .filter(Books.id == book_id)
                .filter(self.common_filters(allow_show_archived, include_held=self._may_open_held()))
                .first())

    def get_book_read_archived(self, book_id, read_column, allow_show_archived=False):
        self.ensure_session()
        if not read_column:
            bd = (self.session.query(Books, ub.ReadBook.read_status, ub.ArchivedBook.is_archived).select_from(Books)
                  .join(ub.ReadBook, and_(ub.ReadBook.user_id == int(current_user.id), ub.ReadBook.book_id == book_id),
                  isouter=True))
        else:
            try:
                read_column = cc_classes[read_column]
                bd = (self.session.query(Books, read_column.value, ub.ArchivedBook.is_archived).select_from(Books)
                      .join(read_column, read_column.book == book_id,
                      isouter=True))
            except (KeyError, AttributeError, IndexError):
                log.error("Custom Column No.{} does not exist in calibre database".format(read_column))
                # Skip linking read column and return None instead of read status
                bd = self.session.query(Books, None, ub.ArchivedBook.is_archived)
        # Eagerly load the data relationship to prevent session errors
        bd = bd.options(joinedload(Books.data))
        return (bd.filter(Books.id == book_id)
                .join(ub.ArchivedBook, and_(Books.id == ub.ArchivedBook.book_id,
                                            int(current_user.id) == ub.ArchivedBook.user_id), isouter=True)
                .filter(self.common_filters(allow_show_archived, include_held=self._may_open_held())).first())

    def get_book_by_uuid(self, book_uuid):
        """For devices, which know books by uuid. A held book is on none of them yet."""
        self.ensure_session()
        return self.session.query(Books).filter(Books.uuid == book_uuid).filter(self.not_held()).first()

    def get_book_format(self, book_id, file_format):
        self.ensure_session()
        return self.session.query(Data).filter(Data.book == book_id).filter(Data.format == file_format).first()

    def get_author_by_name(self, name):
        self.ensure_session()
        return self.session.query(Authors).filter(Authors.name == name).first()

    def get_tag_by_name(self, name):
        self.ensure_session()
        return self.session.query(Tags).filter(Tags.name == name).first()

    def get_series_by_name(self, name):
        self.ensure_session()
        return self.session.query(Series).filter(Series.name == name).first()

    def get_publisher_by_name(self, name):
        self.ensure_session()
        return self.session.query(Publishers).filter(Publishers.name == name).first()

    def set_metadata_dirty(self, book_id):
        self.ensure_session()
        if not self.session.query(Metadata_Dirtied).filter(Metadata_Dirtied.book == book_id).one_or_none():
            self.session.add(Metadata_Dirtied(book_id))

    def delete_dirty_metadata(self, book_id):
        self.ensure_session()
        try:
            self.session.query(Metadata_Dirtied).filter(Metadata_Dirtied.book == book_id).delete()
            self.session.commit()
        except (OperationalError) as e:
            self.session.rollback()
            log.error("Database error: {}".format(e))

    # Language and content filters for displaying in the UI
    @staticmethod
    def not_held():
        """Condition on Books that leaves out the ones waiting for review ("Hold new books for
        review"): books marked held, and everything an import is adding right now.

        common_filters() has it. A query that skips common_filters() and shows, sends or
        matches books must add it. See scripts/book_review.py."""
        review, floor = ub.BookReview, ub.BookReviewFloor
        same_book = aliased(Books)  # another library can have a different book with this id
        held = (select(review.book_id)
                .join(same_book, and_(same_book.id == review.book_id, same_book.uuid == review.book_uuid))
                .where(review.held == literal_column("1")).correlate(None))  # spelled out for the partial index
        highest = select(floor.book_id).where(floor.id == 1).correlate(None).scalar_subquery()
        # "+ 0" keeps SQLite from walking the ids for this instead of using the sort order's index
        return and_(Books.id.notin_(held), Books.id + 0 <= func.coalesce(highest, 2 ** 62))

    @staticmethod
    def _may_open_held():
        """Admins open held books one at a time (from the Review page); no list shows them."""
        return bool(getattr(current_user, 'role_admin', lambda: False)())

    def common_filters(self, allow_show_archived=False, return_all_languages=False, viewing_tag_id=None,
                       include_held=False):
        if not allow_show_archived:
            archived_books = (ub.session.query(ub.ArchivedBook)
                              .filter(ub.ArchivedBook.user_id==int(current_user.id))
                              .filter(ub.ArchivedBook.is_archived==True)
                              .all())
            archived_book_ids = [archived_book.book_id for archived_book in archived_books]
            archived_filter = Books.id.notin_(archived_book_ids)
        else:
            archived_filter = true()

        # Issue #906: When viewing a specific tag category, include that tag in allowed tags.
        # Only admins see more books this way: book_filter keeps everyone else to their own.
        viewing_tag = None
        if viewing_tag_id is not None and current_user.list_allowed_tags() != ['']:
            viewing_tag = self.session.query(Tags.name).filter(Tags.id == viewing_tag_id).scalar()
        from . import libraries  # it needs this module
        return and_(self._restrictions(current_user, return_all_languages, viewing_tag), archived_filter,
                    libraries.chosen_restriction(), true() if include_held else self.not_held())

    @classmethod
    def book_restriction(cls):
        """The restrictions book_filter adds to this request's queries, or None."""
        return book_filter.current_restriction(cls._build_restriction, lambda: cls.config)

    @classmethod
    def _build_restriction(cls, user):
        return cls._restrictions(user, notify=False)

    @classmethod
    def _restrictions(cls, user, return_all_languages=False, viewing_tag=None, notify=True):
        """What the user may see: library, language, denied and allowed tags, denied and allowed column values.

        Tags and languages are matched with IN on the link tables. SQLite reads such a subquery
        once per query, while the EXISTS that Books.tags.any() makes runs once per book.
        """
        from . import libraries  # it needs this module

        def tagged(names):
            return Books.id.in_(select(books_tags_link.c.book)
                                .join(Tags, Tags.id == books_tags_link.c.tag)
                                .where(Tags.name.in_(names)))

        if user.filter_language() == "all" or return_all_languages:
            lang_filter = true()
        else:
            lang_filter = Books.id.in_(select(books_languages_link.c.book)
                                       .join(Languages, Languages.id == books_languages_link.c.lang_code)
                                       .where(Languages.lang_code == user.filter_language()))
        negtags_list = user.list_denied_tags()
        postags_list = user.list_allowed_tags()
        neg_content_tags_filter = false() if negtags_list == [''] else tagged(negtags_list)

        if viewing_tag and postags_list != ['']:
            postags_list = postags_list + [viewing_tag]
        pos_content_tags_filter = true() if postags_list == [''] else tagged(postags_list)
        restricted_column = cls.config.config_restricted_column
        if restricted_column:
            try:
                pos_cc_list = (user.allowed_column_value or "").split(',')
                pos_content_cc_filter = true() if pos_cc_list == [''] else \
                    getattr(Books, 'custom_column_' + str(restricted_column)). \
                    any(cc_classes[restricted_column].value.in_(pos_cc_list))
                neg_cc_list = (user.denied_column_value or "").split(',')
                neg_content_cc_filter = false() if neg_cc_list == [''] else \
                    getattr(Books, 'custom_column_' + str(restricted_column)). \
                    any(cc_classes[restricted_column].value.in_(neg_cc_list))
            except (KeyError, AttributeError, IndexError):
                pos_content_cc_filter = false()
                neg_content_cc_filter = true()
                log.error("Custom Column No.{} does not exist in calibre database".format(restricted_column))
                if notify:
                    flash(_("Custom Column No.%(column)d does not exist in calibre database",
                            column=restricted_column),
                          category="error")

        else:
            pos_content_cc_filter = true()
            neg_content_cc_filter = false()
        return and_(libraries.restriction(user), lang_filter, pos_content_tags_filter, ~neg_content_tags_filter,
                    pos_content_cc_filter, ~neg_content_cc_filter)

    def generate_linked_query(self, config_read_column, database):
        # Safety: session can be briefly None during DB reconnects
        self.ensure_session()
        if not config_read_column:
            query = (self.session.query(database, ub.ArchivedBook.is_archived, ub.ReadBook.read_status)
                     .select_from(Books)
                     .outerjoin(ub.ReadBook,
                                and_(ub.ReadBook.user_id == int(current_user.id), ub.ReadBook.book_id == Books.id)))
        else:
            try:
                read_column = cc_classes[config_read_column]
                query = (self.session.query(database, ub.ArchivedBook.is_archived, read_column.value)
                         .select_from(Books)
                         .outerjoin(read_column, read_column.book == Books.id))
            except (KeyError, AttributeError, IndexError):
                log.error("Custom Column No.{} does not exist in calibre database".format(config_read_column))
                # Skip linking read column and return None instead of read status
                query = self.session.query(database, None, ub.ArchivedBook.is_archived)
        return query.outerjoin(ub.ArchivedBook, and_(Books.id == ub.ArchivedBook.book_id,
                                                     int(current_user.id) == ub.ArchivedBook.user_id))

    @staticmethod
    def get_checkbox_sorted(inputlist, state, offset, limit, order, combo=False):
        outcome = list()
        if combo:
            elementlist = {ele[0].id: ele for ele in inputlist}
        else:
            elementlist = {ele.id: ele for ele in inputlist}
        for entry in state:
            try:
                outcome.append(elementlist[entry])
            except KeyError:
                pass
            del elementlist[entry]
        for entry in elementlist:
            outcome.append(elementlist[entry])
        if order == "asc":
            outcome.reverse()
        return outcome[offset:offset + limit]

    # Fill indexpage with all requested data from database
    def fill_indexpage(self, page, pagesize, database, db_filter, order,
                       join_archive_read=False, config_read_column=0, *join, **kwargs):
        self.ensure_session()
        return self.fill_indexpage_with_archived_books(page, database, pagesize, db_filter, order, False,
                                                       join_archive_read, config_read_column, *join, **kwargs)

    def fill_indexpage_with_archived_books(self, page, database, pagesize, db_filter, order, allow_show_archived,
                                           join_archive_read, config_read_column, *join, **kwargs):
        self.ensure_session()
        viewing_tag_id = kwargs.get('viewing_tag_id')
        pagesize = pagesize or self.config.config_books_per_page
        if kwargs.get('random', True) and current_user.show_detail_random():
            common = self.common_filters(allow_show_archived, viewing_tag_id=viewing_tag_id)
            # Pick the random ids on the plain books rows first, then load those few books.
            # ORDER BY random() over the eager-load joins sorted every author, file and
            # series row of the library on each page view.
            random_ids = [row[0] for row in self.generate_linked_query(config_read_column, database)
                          .with_entities(database.id).filter(common)
                          .order_by(func.random()).limit(self.config.config_random_books).all()]
            randm = []
            if random_ids:
                random_query = self.generate_linked_query(config_read_column, database)
                # Eagerly load template relationships to prevent detached lazy-load
                # failures if another request tears down the shared scoped session.
                if database == Books:
                    random_query = random_query.options(*_book_list_options(kwargs.get("book_list")))
                by_id = {}
                for row in random_query.filter(database.id.in_(random_ids)).all():
                    by_id.setdefault(row[0].id, row)
                randm = [by_id[i] for i in random_ids if i in by_id]
        else:
            randm = false()
        if join_archive_read:
            query = self.generate_linked_query(config_read_column, database)
        else:
            query = self.session.query(database)
        
        # Eagerly load template relationships to prevent DetachedInstanceError
        # during rendering under concurrent status/notification requests.
        if database == Books:
            query = query.options(*_book_list_options(kwargs.get("book_list")))
        
        off = int(int(pagesize) * (page - 1))

        indx = len(join)
        element = 0
        while indx:
            if indx >= 3:
                query = query.outerjoin(join[element], join[element+1]).outerjoin(join[element+2])
                indx -= 3
                element += 3
            elif indx == 2:
                query = query.outerjoin(join[element], join[element+1])
                indx -= 2
                element += 2
            elif indx == 1:
                query = query.outerjoin(join[element])
                indx -= 1
                element += 1
        query = query.filter(db_filter)\
            .filter(self.common_filters(allow_show_archived, viewing_tag_id=viewing_tag_id))
        entries = list()
        pagination = list()
        try:
            if database == Books:
                total_count = query.with_entities(Books.id).distinct().count()
            else:
                total_count = query.count()
            pagination = Pagination(page, pagesize, total_count)
            entries = query.order_by(*order).offset(off).limit(pagesize).all()
        except Exception as ex:
            log.error_or_exception(ex)
        # display authors in right order
        entries = self.order_authors(entries, True, join_archive_read)
        return entries, randm, pagination

    # Orders all Authors in the list according to authors sort
    def order_authors(self, entries, list_return=False, combined=False):
        """Put each book's authors in the order of its author_sort.

        Works on the authors already loaded with the book (the list queries eager-load
        them), so a page of 60 books costs no extra queries; it used to run one query per
        author name. For the combined (Books, read column) rows the order is stored with
        set_committed_value: assigning the relationship marked every book dirty, and the
        next query on the page flushed them all, on a read-only GET.
        """
        self.ensure_session()
        for entry in entries:
            book = entry.Books if combined else entry
            authors_ordered = _ordered_authors(book)
            if list_return:
                if combined:
                    set_committed_value(book, "authors", authors_ordered)
                else:
                    entry.ordered_authors = authors_ordered
            else:
                return authors_ordered
        return entries

    def get_typeahead(self, database, query, replace=('', ''), tag_filter=true()):
        self.ensure_session()
        query = query or ''
        self.create_functions()
        # self.session.connection().connection.connection.create_function("lower", 1, lcase)
        entries = self.session.query(database).filter(tag_filter). \
            filter(text_matches(database.name, query) if query else true())
        # A name that only hidden books use says what is hidden.
        restriction = self.book_restriction()
        if restriction is not None:
            entries = entries.filter(database.books.any(restriction))
        if not self._may_open_held():  # names that only books waiting for review have
            entries = entries.filter(database.books.any(self.not_held()))
        # json_dumps = json.dumps([dict(name=escape(r.name.replace(*replace))) for r in entries])
        json_dumps = json.dumps([dict(name=r.name.replace(*replace)) for r in entries.all()])
        return json_dumps

    def search_filter(self, term, config):
        """The books a search for these words finds."""
        self.ensure_session()
        self.create_functions()
        # self.session.connection().connection.connection.create_function("lower", 1, lcase)

        def linked(link, column, target, condition):
            # books.id IN (books linked to a matching tag/author/series/publisher): lower()
            # is a Python function in SQLite, and this calls it once per tag, author, series
            # or publisher. The correlated EXISTS that .any() writes called it once per book
            # and link row, which made a search on 20k books cost ~100 ms inside the query lock.
            return Books.id.in_(select(link.c.book).where(column.in_(select(target.id).where(condition))))

        # every word of the term has to match one of the book's authors
        author_terms = [t for t in re.split("[, ]+", term) if t] or [term]
        q = [linked(books_authors_link, books_authors_link.c.author, Authors,
                    text_matches(Authors.name, author_term)) for author_term in author_terms]
        cc = self.get_cc_columns(config, filter_config_custom_read=True)
        filter_expression = [linked(books_tags_link, books_tags_link.c.tag, Tags, text_matches(Tags.name, term)),
                             linked(books_series_link, books_series_link.c.series, Series, text_matches(Series.name, term)),
                             and_(*q),
                             linked(books_publishers_link, books_publishers_link.c.publisher, Publishers,
                                    text_matches(Publishers.name, term)),
                             text_matches(Books.title, term)]
        # An exact ISBN, ASIN or other identifier finds its book (#261); ISBN hyphens are ignored.
        bare = re.sub(r"[\s-]", "", term).lower()
        if bare:
            filter_expression.append(Books.identifiers.any(
                func.lower(func.replace(Identifiers.val, "-", "")) == bare))
        for c in cc:
            if c.datatype not in ["datetime", "rating", "bool", "int", "float"]:
                filter_expression.append(
                    getattr(Books,
                            'custom_column_' + str(c.id)).any(
                        text_matches(cc_classes[c.id].value, term)))
        return or_(*filter_expression)

    def search_query(self, term, config, *join, eager=True):
        matches = self.search_filter(term, config)
        query = self.generate_linked_query(config.config_read_column, Books)
        if len(join) == 6:
            query = query.outerjoin(join[0], join[1]).outerjoin(join[2]).outerjoin(join[3], join[4]).outerjoin(join[5])
        if len(join) == 3:
            query = query.outerjoin(join[0], join[1]).outerjoin(join[2])
        elif len(join) == 2:
            query = query.outerjoin(join[0], join[1])
        elif len(join) == 1:
            query = query.outerjoin(join[0])
        # Eagerly load the data relationship to prevent session errors
        if eager:
            query = query.options(joinedload(Books.data))
        return query.filter(self.common_filters(True)).filter(matches)

    def get_cc_columns(self, config, filter_config_custom_read=False):
        self.ensure_session()
        tmp_cc = self.session.query(CustomColumns).filter(CustomColumns.datatype.notin_(cc_exceptions)).all()
        cc = []
        r = None
        if config.config_columns_to_ignore:
            r = re.compile(config.config_columns_to_ignore)

        for col in tmp_cc:
            if filter_config_custom_read and config.config_read_column and config.config_read_column == col.id:
                continue
            if r and r.match(col.name):
                continue
            cc.append(col)

        return cc

    # read search results from calibre-database and return it (function is used for feed and simple search
    def get_search_results(self, term, config, offset=None, order=None, limit=None, *join, db_filter=None):
        self.ensure_session()
        order = order[0] if order else [Books.sort]
        pagination = None
        # Every match is needed only as an id (the count, and "add search results to
        # shelf"); full rows with their eager loads are built for the page alone. Loading
        # every matching book made a broad search cost a quarter second at 20K books.
        ids = list(dict.fromkeys(
            row[0] for row in self.search_query(term, config, *join, eager=False)
            .filter(true() if db_filter is None else db_filter).order_by(*order).with_entities(Books.id).all()))
        result_count = len(ids)
        if offset is not None and limit is not None:
            offset = int(offset)
            limit_all = offset + int(limit)
            pagination = Pagination((offset / (int(limit)) + 1), limit, result_count)
        else:
            offset = 0
            limit_all = result_count

        ub.searched_ids[current_user.id] = ids
        page_ids = ids[offset:limit_all]
        rows = []
        if page_ids:
            by_id = {}
            # The ids already passed the search and permission filters; running the
            # search again for the page rows doubled the cost of a broad search.
            page_query = (self.generate_linked_query(config.config_read_column, Books)
                          .options(joinedload(Books.data))
                          .filter(ids_in(Books.id, page_ids)))
            for row in page_query.all():
                by_id.setdefault(row[0].id, row)
            rows = [by_id[i] for i in page_ids if i in by_id]
        entries = self.order_authors(rows, list_return=True, combined=True)

        return entries, result_count, pagination

    # Creates for all stored languages a translated speaking name in the array for the UI
    def speaking_language(self, languages=None, return_all_languages=False, with_count=False, reverse_order=False):
        self.ensure_session()

        if with_count:
            if not languages:
                languages = self.session.query(Languages, func.count('books_languages_link.book'))\
                    .join(books_languages_link).join(Books)\
                    .filter(self.common_filters(return_all_languages=return_all_languages)) \
                    .group_by(text('books_languages_link.lang_code')).all()
            tags = list()
            for lang in languages:
                tag = Category(isoLanguages.get_language_name(get_locale(), lang[0].lang_code), lang[0].lang_code)
                tags.append([tag, lang[1]])
            # Append all books without language to list
            if not return_all_languages:
                no_lang_count = (self.session.query(Books)
                                 .outerjoin(books_languages_link).outerjoin(Languages)
                                 .filter(Languages.lang_code==None)
                                 .filter(self.common_filters())
                                 .count())
                if no_lang_count:
                    tags.append([Category(_("None"), "none"), no_lang_count])
            return sorted(tags, key=lambda x: x[0].name.lower(), reverse=reverse_order)
        else:
            if not languages:
                languages = self.session.query(Languages) \
                    .join(books_languages_link) \
                    .join(Books) \
                    .filter(self.common_filters(return_all_languages=return_all_languages)) \
                    .group_by(text('books_languages_link.lang_code')).all()
            for lang in languages:
                lang.name = isoLanguages.get_language_name(get_locale(), lang.lang_code)
            return sorted(languages, key=lambda x: x.name, reverse=reverse_order)

    def create_functions(self, config=None):
        """Make sure the Python SQL functions exist on the current connection.

        They are registered once per connection by _on_sqlite_connect. Registering them
        again on a connection that another thread is querying deadlocks the process
        (sqlite3's create_function holds the GIL while it waits for the connection mutex;
        the querying thread holds the mutex while it waits for the GIL to run lower()).
        So this only registers on a connection that somehow missed the hook, and is a
        no-op otherwise. ``config`` is unused: title_sort reads CalibreDB.config when called.
        """
        self.ensure_session()
        if self.session is None:
            log.error("create_functions: Cannot create functions because session is None")
            return
        pooled = self.session.connection().connection
        if pooled.info.get(_UDF_REGISTERED):
            return
        try:
            dbapi_connection = pooled.driver_connection
        except AttributeError:
            # sqlalchemy <1.4.24
            dbapi_connection = pooled.connection
        try:
            _register_sqlite_functions(dbapi_connection)
            pooled.info[_UDF_REGISTERED] = True
        except sqliteOperationalError:
            pass

    @classmethod
    def dispose(cls):
        # global session
        # Use lock to prevent concurrent dispose/reconnect operations
        with cls._reconnect_lock:
            # The request that reconnects moves to the new factory; other requests finish on
            # the session they pinned.
            release_request_session()
            for inst in list(cls.instances):
                old_session = inst.session
                inst.session = None
                if old_session:
                    try:
                        old_session.close()
                    except Exception:
                        pass
                    if old_session.bind:
                        try:
                            old_session.bind.dispose()
                        except Exception:
                            pass
            release_request_session()  # reading inst.session above pinned it again

            for attr in list(Books.__dict__.keys()):
                if attr.startswith("custom_column_"):
                    setattr(Books, attr, None)

            for db_class in cc_classes.values():
                Base.metadata.remove(db_class.__table__)
            cc_classes.clear()

        for table in reversed(Base.metadata.sorted_tables):
            name = table.key
            if name.startswith("custom_column_") or name.startswith("books_custom_column_"):
                if table is not None:
                    Base.metadata.remove(table)

    def reconnect_db(self, config, app_db_path, broadcast=True):
        """Rebuild the engine and sessions. With broadcast, also bump the shared library
        counter so the other web workers reconnect too (cps/services/generation.py);
        a worker catching up on someone else's reconnect passes broadcast=False."""
        with self._reconnect_lock:
            self._reconnect_db_locked(config, app_db_path)
        if broadcast:
            try:
                from .services import generation
                generation.bump(generation.LIBRARY)
            except Exception as ex:
                log.warning("Could not tell other workers about the reconnect: %s", ex)

    def _reconnect_db_locked(self, config, app_db_path):
        # Be resilient if database wasn't initialized yet
        try:
            self.dispose()
        except Exception:
            # Ignore dispose errors during reconnect
            pass

        # engine is a class-level attribute that may be None before first setup
        try:
            if getattr(self, 'engine', None) is not None:
                self.engine.dispose()
        except Exception:
            # Ignore engine dispose errors; we'll rebuild below
            pass

        # Rebuild engine/session factory and update config
        self.setup_db(config.config_calibre_dir, app_db_path)
        self.update_config(config)


def lcase(s):
    try:
        return _lcase_cached(s)
    except Exception as ex:
        _log = logger.create()
        _log.error_or_exception(ex)
        return s.lower()


@functools.lru_cache(maxsize=1 << 17)
def _lcase_cached(s):
    # SQLite calls lower() once per row of a search, and unidecode is most of that cost;
    # titles, authors and tags repeat from one search to the next.
    return unidecode.unidecode(s.lower())


def escape_like(text):
    """For LIKE ... ESCAPE '\\': % and _ in what somebody typed are ordinary characters."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def text_matches(column, typed, start="%", end="%"):
    """column holds the typed text, ignoring case and accents (start="" for "begins with").

    The connection needs create_functions(): its lower() is lcase(), so the text is folded the
    same way here. Text that folds to nothing, such as a lone emoji, matches nothing.
    """
    folded = lcase(typed)
    if typed.strip() and not folded.strip():
        return false()
    return func.lower(column).like(start + escape_like(folded) + end, escape="\\")


_UDF_REGISTERED = "cwa_udfs_registered"


def _title_sort_udf(title):
    """calibre's title_sort(): move a leading article (per the configured regex) to the end."""
    if title is None:
        return title
    config = CalibreDB.config
    regex = getattr(config, "config_title_regex", None) if config is not None else None
    if regex:
        match = re.search(regex, title, re.IGNORECASE)
        if match:
            prep = match.group(1)
            title = title[len(prep):] + ', ' + prep
    return strip_whitespaces(title)


def _uuid4_udf():
    return str(uuid4())


def _register_sqlite_functions(dbapi_connection):
    dbapi_connection.create_function("title_sort", 1, _title_sort_udf)
    dbapi_connection.create_function("uuid4", 0, _uuid4_udf)
    dbapi_connection.create_function("lower", 1, lcase)


def _on_sqlite_connect(dbapi_connection, connection_record):
    """SQLAlchemy 'connect' hook: runs once per new DBAPI connection, before it is shared."""
    try:
        _register_sqlite_functions(dbapi_connection)
        connection_record.info[_UDF_REGISTERED] = True
    except sqliteOperationalError as ex:
        log.error("Could not register SQL functions on new calibre connection: %s", ex)


book_filter.attach(CalibreSession, Books, CalibreDB._build_restriction, lambda: CalibreDB.config)


class Category:
    name = None
    id = None
    count = None
    rating = None

    def __init__(self, name, cat_id, rating=None):
        self.name = name
        self.id = cat_id
        self.rating = rating
        self.count = 1
