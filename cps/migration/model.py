# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What a book server's database holds, in one shape for every source.

A reader (bookorbit.py, grimmory.py) turns a database dump into a `Source`; the importer only
knows this shape. Ids are the source's own, as text. A reader changes nothing and raises
`SourceError`, with a message for the admin, when the dump isn't one it can read.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


class SourceError(Exception):
    """The dump can't be read. The message is for the admin; the code names the case, so that
    the web app can translate it."""

    def __init__(self, message, code="unreadable"):
        super().__init__(message)
        self.code = code


@dataclass
class BookFile:
    id: str
    path: str               # as the source app saw it, e.g. /books/Ann/Plain.epub; an audiobook
                            # that is a folder of files names the folder
    fmt: str                # EPUB, PDF, CBZ, M4B... upper case
    checksums: list = field(default_factory=list)   # KOReader partial MD5, newest first


@dataclass
class Book:
    id: str
    title: str
    authors: list
    files: list             # BookFile, the main one first
    series: Optional[str] = None
    series_index: Optional[float] = None
    publisher: Optional[str] = None
    pubdate: Optional[str] = None                   # YYYY, YYYY-MM or YYYY-MM-DD
    languages: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    identifiers: dict = field(default_factory=dict)
    description: Optional[str] = None
    cover: Optional[str] = None                     # path inside the source's data folder; a name
                                                    # that ends in ".*" can have any extension
    added: Optional[datetime] = None
    library: Optional[str] = None                   # Library id
    unread: bool = False    # the other app could not read the file: the title is the file's name


@dataclass
class Library:
    id: str
    name: str


@dataclass
class User:
    id: str
    name: str
    email: Optional[str] = None
    password_hash: Optional[str] = None             # bcrypt, or None (single sign-on)
    admin: bool = False
    download: bool = True
    upload: bool = False
    edit: bool = False
    active: bool = True
    ereader_mail: Optional[str] = None
    denied_tags: list = field(default_factory=list)
    allowed_tags: list = field(default_factory=list)    # sees only books with one of these
    libraries: Optional[list] = None                # Library ids; None = every library
    sso: bool = False                               # signs in through an identity provider
    kosync_md5: Optional[str] = None                # MD5 of the KOReader sync password
    goal: Optional[int] = None                      # books to finish in a year


@dataclass
class Shelf:
    id: str
    user: str
    name: str
    books: list             # Book ids, in shelf order
    public: bool = False
    kobo_sync: bool = False


@dataclass
class MagicShelf:
    user: str
    name: str
    rules: dict             # as cps.magic_shelf keeps them
    public: bool = False
    kobo_sync: bool = False


@dataclass
class ReadStatus:
    user: str
    book: str
    status: str             # finished or in_progress
    finished: Optional[datetime] = None
    changed: Optional[datetime] = None


@dataclass
class Place:
    user: str
    book: str
    file: str               # BookFile id
    fraction: float         # 0 to 1
    cfi: Optional[str] = None       # EPUB
    xpointer: Optional[str] = None  # EPUB, as KOReader names it
    kobo: Optional[tuple] = None    # EPUB, from a Kobo: (chapter file, percent of that chapter)
    page: Optional[int] = None      # PDF and comics, from 1
    seconds: Optional[float] = None  # audio
    changed: Optional[datetime] = None


@dataclass
class Highlight:
    user: str
    book: str
    file: Optional[str]
    cfi: Optional[str]      # None when only KOReader's own positions are known
    text: str
    color: str = "yellow"   # yellow, green, blue, violet or red
    note: Optional[str] = None
    chapter: Optional[str] = None
    created: Optional[datetime] = None
    xpointers: Optional[tuple] = None   # KOReader's (start, end)


@dataclass
class Bookmark:
    """A place somebody marked in the book's EPUB. Those in other files are left out."""
    user: str
    book: str
    cfi: str
    title: Optional[str] = None
    created: Optional[datetime] = None
    file: Optional[str] = None      # BookFile id
    note: Optional[str] = None


@dataclass
class Session:
    """One sitting with a book."""
    user: str
    book: str               # one that isn't moved still counts for the hours
    key: str                # the same in every dump: a second run knows it by this
    source: str             # web, readest, koreader or kobo
    started: datetime
    ended: datetime
    seconds: int            # at most the time between the two
    start_percent: Optional[float] = None   # 0 to 100
    end_percent: Optional[float] = None
    timed: bool = True      # False when only the day is known


@dataclass
class Review:
    """What a person thinks of a book, at most one for each person and book. Nobody else saw it
    there, so in CWA only the writer does until they share it."""
    user: str
    book: str
    rating: Optional[int] = None    # 1 to 10, two for a star
    text: Optional[str] = None
    changed: Optional[datetime] = None


@dataclass
class LeftOut:
    """Something CWA has no place for, for the preview and the report."""
    what: str               # a key such as "reading_sessions", which the web app translates
    count: int
    user: Optional[str] = None      # User id; None = not one person's
    name: Optional[str] = None      # of a magic shelf that stays, which is one LeftOut each
    rule: Optional[str] = None      # the source's name of the field that stopped it


@dataclass
class Source:
    app: str                # "bookorbit" or "grimmory"
    version: Optional[str] = None
    libraries: list = field(default_factory=list)
    books: list = field(default_factory=list)
    users: list = field(default_factory=list)
    shelves: list = field(default_factory=list)
    magic_shelves: list = field(default_factory=list)
    statuses: list = field(default_factory=list)
    places: list = field(default_factory=list)
    highlights: list = field(default_factory=list)
    reviews: list = field(default_factory=list)
    bookmarks: list = field(default_factory=list)
    sessions: list = field(default_factory=list)
    left_out: list = field(default_factory=list)
