# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import sys
import sqlite3
import time
from datetime import datetime, timezone, timedelta
import itertools
import uuid
from flask import session as flask_session
from binascii import hexlify

from .cw_login import AnonymousUserMixin, current_user
from .cw_login import user_logged_in

try:
    from flask_dance.consumer.backend.sqla import OAuthConsumerMixin  # pyright: ignore[reportMissingImports]
    oauth_support = True
except ImportError as e:
    # fails on flask-dance >1.3, due to renaming
    try:
        from flask_dance.consumer.storage.sqla import OAuthConsumerMixin
        oauth_support = True
    except ImportError as e:
        OAuthConsumerMixin = BaseException
        oauth_support = False
from sqlalchemy import create_engine, exc, exists, event, text
from sqlalchemy import Column, ForeignKey, Index, UniqueConstraint
from sqlalchemy import String, Integer, SmallInteger, Boolean, DateTime, Float, JSON
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.expression import func, or_
try:
    # Compatibility with sqlalchemy 2.0
    from sqlalchemy.orm import declarative_base
except ImportError:
    from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import backref, relationship, sessionmaker, Session, scoped_session
from werkzeug.security import generate_password_hash

from . import constants, logger
from .string_helper import strip_whitespaces

log = logger.create()

session: scoped_session | None = None
app_DB_path = None
Base = declarative_base()
searched_ids = {}

logged_in = dict()


def _safe_session_rollback(_session, label=""):
    try:
        _session.rollback()
    except Exception as e:
        if label:
            log.debug("Failed to rollback session after %s migration check: %s", label, e)


def _run_ddl_with_retry(engine, statements, retries=5, base_delay=0.25):
    if isinstance(statements, str):
        statements = [statements]

    last_error = None
    for attempt in range(retries):
        try:
            with engine.begin() as conn:
                conn.execute(text("PRAGMA busy_timeout=5000"))
                for stmt in statements:
                    conn.execute(text(stmt))
            return True
        except exc.OperationalError as e:
            last_error = e
            if "database is locked" in str(e).lower() and attempt < retries - 1:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
    if last_error:
        raise last_error
    return False


def signal_store_user_session(object, user):
    from flask import g
    # A Kobo token request logs in on every call and often keeps no cookie, so storing a
    # session row each time grew user_session without bound (#1602).
    if g.get("cwa_token_login"):
        return
    store_user_session()


def store_user_session():
    _user = flask_session.get('_user_id', "")
    _id = flask_session.get('_id', "")
    _random = flask_session.get('_random', "")
    if flask_session.get('_user_id', ""):
        try:
            if not check_user_session(_user, _id, _random):
                expiry = int((datetime.now()  + timedelta(days=31)).timestamp())
                user_session = User_Sessions(_user, _id, _random, expiry)
                session.add(user_session)
                session.commit()
                log.debug("Login and store session : " + _id)
            else:
                log.debug("Found stored session: " + _id)
        except (exc.OperationalError, exc.InvalidRequestError) as e:
            session.rollback()
            log.exception(e)
    else:
        log.error("No user id in session")


def delete_user_session(user_id, session_key):
    try:
        log.debug("Deleted session_key: " + session_key)
        session.query(User_Sessions).filter(User_Sessions.user_id == user_id,
                                            User_Sessions.session_key == session_key).delete()
        session.commit()
    except (exc.OperationalError, exc.InvalidRequestError) as ex:
        session.rollback()
        log.exception(ex)


def end_other_sessions(user_id):
    """Sign this account out everywhere but in the browser asking, because its password changed.
    The caller commits."""
    rows = session.query(User_Sessions).filter(User_Sessions.user_id == user_id)
    if str(flask_session.get('_user_id', "")) == str(user_id) and flask_session.get('_random'):
        rows = rows.filter(or_(User_Sessions.random != flask_session['_random'], User_Sessions.random.is_(None)))
    rows.delete(synchronize_session=False)


def check_user_session(user_id, session_key, random):
    try:
        found = session.query(User_Sessions).filter(User_Sessions.user_id==user_id,
                                                    User_Sessions.session_key==session_key,
                                                    User_Sessions.random == random,
                                                    ).first()
        if found is not None and found.expiry is not None and found.expiry < int(datetime.now().timestamp()):
            # an expired row is not a valid session (#1602)
            found = None
        if found is not None:
            new_expiry = int((datetime.now()  + timedelta(days=31)).timestamp())
            if new_expiry - found.expiry > 86400:
                found.expiry = new_expiry
                session.merge(found)
                session.commit()
        return bool(found)
    except (exc.OperationalError, exc.InvalidRequestError) as e:
        session.rollback()
        log.exception(e)
        return False


user_logged_in.connect(signal_store_user_session)

def store_ids(result):
    ids = list()
    for element in result:
        ids.append(element.id)
    searched_ids[current_user.id] = ids


class UserBase:

    @property
    def is_authenticated(self):
        return self.is_active

    def _has_role(self, role_flag):
        return constants.has_flag(self.role, role_flag)

    def role_admin(self):
        return self._has_role(constants.ROLE_ADMIN)

    def role_download(self):
        return self._has_role(constants.ROLE_DOWNLOAD)

    def role_upload(self):
        return self._has_role(constants.ROLE_UPLOAD)

    def role_edit(self):
        return self._has_role(constants.ROLE_EDIT) and not self.limited()  # an edit reaches everybody

    def role_passwd(self):
        return self._has_role(constants.ROLE_PASSWD)

    def role_anonymous(self):
        return self._has_role(constants.ROLE_ANONYMOUS)

    def role_edit_shelfs(self):
        return self._has_role(constants.ROLE_EDIT_SHELFS) and not self.limited()  # public shelves are the adults'

    def role_delete_books(self):
        return self._has_role(constants.ROLE_DELETE_BOOKS) and not self.limited()

    def role_viewer(self):
        return self._has_role(constants.ROLE_VIEWER)

    @property
    def is_active(self):
        return True

    @property
    def is_anonymous(self):
        return self.role_anonymous()

    def get_id(self):
        return str(self.id)

    def limited(self):
        """A child's account, or a guest set up like one: it sees the libraries an administrator
        ticked (and its own), and nothing that hints at more. See cps/libraries.py."""
        return bool(self.is_child) and not self.role_admin()

    def filter_language(self):
        return self.default_language

    def check_visibility(self, value):
        if value == constants.SIDEBAR_RECENT:
            return True
        return constants.has_flag(self.sidebar_view, value)

    def show_detail_random(self):
        return self.check_visibility(constants.DETAIL_RANDOM)

    def list_denied_tags(self):
        mct = self.denied_tags or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_allowed_tags(self):
        mct = self.allowed_tags or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_denied_column_values(self):
        mct = self.denied_column_value or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def list_allowed_column_values(self):
        mct = self.allowed_column_value or ""
        return [strip_whitespaces(t) for t in mct.split(",")]

    def get_view_property(self, page, prop):
        if not self.view_settings.get(page):
            return None
        return self.view_settings[page].get(prop)

    def set_view_property(self, page, prop, value):
        if not self.view_settings.get(page):
            self.view_settings[page] = dict()
        self.view_settings[page][prop] = value
        try:
            flag_modified(self, "view_settings")
        except AttributeError:
            pass
        try:
            session.commit()
        except (exc.OperationalError, exc.InvalidRequestError) as e:
            session.rollback()
            log.error_or_exception(e)

    def __repr__(self):
        return '<User %r>' % self.name


# Baseclass for Users in Calibre-Web, settings which are depending on certain users are stored here. It is derived from
# User Base (all access methods are declared there)
class User(UserBase, Base):
    __tablename__ = 'user'
    __table_args__ = {'sqlite_autoincrement': True}

    id = Column(Integer, primary_key=True)
    name = Column(String(64), unique=True)
    email = Column(String(120), unique=True, default="")
    role = Column(SmallInteger, default=constants.ROLE_USER)
    password = Column(String)
    kindle_mail = Column(String(120), default="")
    kindle_mail_subject = Column(String(256), default="", doc="Subject line for eReader email sending, empty=default")
    shelf = relationship('Shelf', backref='user', lazy='dynamic', order_by='Shelf.name')
    magic_shelf = relationship('MagicShelf', backref='user', lazy='dynamic', order_by='MagicShelf.name')
    downloads = relationship('Downloads', backref='user', lazy='dynamic')
    locale = Column(String(2), default="en")
    sidebar_view = Column(Integer, default=1)
    default_language = Column(String(3), default="all")
    denied_tags = Column(String, default="")
    allowed_tags = Column(String, default="")
    denied_column_value = Column(String, default="")
    allowed_column_value = Column(String, default="")
    remote_auth_token = relationship('RemoteAuthToken', backref='user', lazy='dynamic')
    view_settings = Column(JSON, default={})
    kobo_only_shelves_sync = Column(Integer, default=0)
    opds_only_shelves_sync = Column(Integer, default=0)
    kobo_sync_public_shelves = Column(Integer, default=0)
    hardcover_token = Column(String, unique=True, default=None)
    # New per-user theme (0=default/light, 1=caliBlur) replacing global-only behavior
    theme = Column(Integer, default=1)
    # Auto-send settings for new books
    auto_send_enabled = Column(Boolean, default=False)
    # Allow entering additional email addresses on send-to-eReader
    allow_additional_ereader_emails = Column(Boolean, default=True)
    # How to reach this person: ntfy topic, Telegram chat (cps/services/notifications.py)
    notifications = Column(JSON, default=None)
    # Sees only its own library and the ones in library_access; see limited()
    is_child = Column(Boolean, default=False, server_default='0', nullable=False)
    # A child's uploads wait until an adult puts them into its library; see libraries.child_uploads()
    check_uploads = Column(Boolean, default=True, server_default='1', nullable=False)


if oauth_support:
    class OAuth(OAuthConsumerMixin, Base):
        provider_user_id = Column(String(256))
        user_id = Column(Integer, ForeignKey(User.id))
        user = relationship(User)


class GenericOAuthAttempt(Base):
    """Short-lived server-side state for one generic OAuth authorization."""
    __tablename__ = 'generic_oauth_attempt'
    state = Column(String(43), primary_key=True)
    browser = Column(String(64), nullable=False)
    redirect_uri = Column(String, nullable=False)
    expires = Column(Integer, nullable=False, index=True)
    frontend_next = Column(String)
    linking_user_id = Column(Integer)
    issuer = Column(String)


class OAuthProvider(Base):
    __tablename__ = 'oauthProvider'

    id = Column(Integer, primary_key=True)
    provider_name = Column(String)
    oauth_client_id = Column(String)
    oauth_client_secret = Column(String)
    oauth_base_url = Column(String, default=None)
    oauth_authorize_url = Column(String, default=None)
    oauth_token_url = Column(String, default=None)
    oauth_userinfo_url = Column(String, default=None)
    oauth_admin_group = Column(String, default=None)
    metadata_url = Column(String, default=None)  # For OIDC auto-discovery
    scope = Column(String, default="openid profile email")  # Customizable OAuth scopes
    username_mapper = Column(String, default="preferred_username")  # JWT field for username
    email_mapper = Column(String, default="email")  # JWT field for email
    login_button = Column(String, default="OpenID Connect")  # Custom button text
    active = Column(Boolean)


# Class for anonymous user is derived from User base and completely overrides methods and properties for the
# anonymous user
class Anonymous(AnonymousUserMixin, UserBase):
    def __init__(self):
        self.hardcover_token = None
        self.kobo_only_shelves_sync = None
        self.opds_only_shelves_sync = None
        self.kobo_sync_public_shelves = None
        self.view_settings = None
        self.allowed_column_value = None
        self.allowed_tags = None
        self.denied_tags = None
        self.kindle_mail = None
        self.kindle_mail_subject = None
        self.locale = None
        self.default_language = None
        self.sidebar_view = None
        self.id = None
        self.role = None
        self.name = None
        self.auto_send_enabled = False
        self.is_child = False
        self.loadSettings()

    def loadSettings(self):
        data = session.query(User).filter(User.role.op('&')(constants.ROLE_ANONYMOUS) == constants.ROLE_ANONYMOUS)\
            .first()  # type: User
        self.name = data.name
        self.role = data.role
        self.id=data.id
        self.sidebar_view = data.sidebar_view
        self.default_language = data.default_language
        self.locale = data.locale
        self.kindle_mail = data.kindle_mail
        self.kindle_mail_subject = data.kindle_mail_subject
        self.denied_tags = data.denied_tags
        self.allowed_tags = data.allowed_tags
        self.denied_column_value = data.denied_column_value
        self.allowed_column_value = data.allowed_column_value
        self.view_settings = data.view_settings
        self.kobo_only_shelves_sync = data.kobo_only_shelves_sync
        self.opds_only_shelves_sync = data.opds_only_shelves_sync
        self.kobo_sync_public_shelves = data.kobo_sync_public_shelves
        self.hardcover_token = data.hardcover_token
        self.auto_send_enabled = data.auto_send_enabled
        self.is_child = data.is_child

    def role_admin(self):
        return False

    @property
    def is_active(self):
        return False

    @property
    def is_anonymous(self):
        return True

    @property
    def is_authenticated(self):
        return False

    def get_view_property(self, page, prop):
        if 'view' in flask_session:
            if not flask_session['view'].get(page):
                return None
            return flask_session['view'][page].get(prop)
        return None

    def set_view_property(self, page, prop, value):
        if not 'view' in flask_session:
            flask_session['view'] = dict()
        if not flask_session['view'].get(page):
            flask_session['view'][page] = dict()
        flask_session['view'][page][prop] = value

class User_Sessions(Base):
    __tablename__ = 'user_session'
    # load_user looks rows up by (random, session_key) on every request; without an index
    # each request scanned the whole table, which token clients can grow to 100k+ rows (#1602)
    __table_args__ = (
        Index('ix_user_session_lookup', 'random', 'session_key'),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    session_key = Column(String, default="")
    random = Column(String, default="")
    expiry = Column(Integer)


    def __init__(self, user_id, session_key, random, expiry):
        super().__init__()
        self.user_id = user_id
        self.session_key = session_key
        self.random = random
        self.expiry = expiry


# Baseclass representing Shelfs in calibre-web in app.db
class Shelf(Base):
    __tablename__ = 'shelf'

    id = Column(Integer, primary_key=True)
    uuid = Column(String, default=lambda: str(uuid.uuid4()))
    name = Column(String)
    is_public = Column(Integer, default=0)
    user_id = Column(Integer, ForeignKey('user.id'))
    kobo_sync = Column(Boolean, default=False)
    books = relationship("BookShelf", backref="ub_shelf", cascade="all, delete-orphan", lazy="dynamic")
    created = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return '<Shelf %d:%r>' % (self.id, self.name)


# Baseclass representing Magic Shelfs in calibre-web in app.db
class MagicShelf(Base):
    __tablename__ = 'magic_shelf'

    id = Column(Integer, primary_key=True)
    uuid = Column(String, default=lambda: str(uuid.uuid4()))
    name = Column(String)
    is_public = Column(Integer, default=0)
    is_system = Column(Boolean, default=False)  # System-created template shelves
    user_id = Column(Integer, ForeignKey('user.id'))
    icon = Column(String, default="glyphicon-star")
    rules = Column(JSON, default={})
    kobo_sync = Column(Boolean, default=False)  # Sync to Kobo devices
    created = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint('user_id', 'name', 'is_system', name='unique_user_system_shelf_name'),
    )

    def __repr__(self):
        return '<MagicShelf %d:%r>' % (self.id, self.name)


class MagicShelfCache(Base):
    __tablename__ = 'magic_shelf_cache'

    id = Column(Integer, primary_key=True)
    shelf_id = Column(Integer, ForeignKey('magic_shelf.id'), index=True)
    user_id = Column(Integer, ForeignKey('user.id'), index=True)
    sort_param = Column(String, default='stored')
    book_ids = Column(JSON)  # Stores [1, 45, 2, ...]
    total_count = Column(Integer)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Composite index for fast lookups
    __table_args__ = (
        Index('ix_magic_shelf_cache_lookup', 'shelf_id', 'user_id', 'sort_param'),
    )


class OpdsShelfExposure(Base):
    __tablename__ = 'opds_shelf_exposure'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False, index=True)
    shelf_id = Column(Integer, ForeignKey('shelf.id'), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint('user_id', 'shelf_id', name='unique_user_opds_shelf_exposure'),
    )


class OpdsMagicShelfExposure(Base):
    __tablename__ = 'opds_magic_shelf_exposure'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False, index=True)
    shelf_id = Column(Integer, ForeignKey('magic_shelf.id'), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint('user_id', 'shelf_id', name='unique_user_opds_magic_shelf_exposure'),
    )


class HiddenMagicShelfTemplate(Base):
    __tablename__ = 'hidden_magic_shelf_templates'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    template_key = Column(String, nullable=True)  # For system templates: 'recently_added', 'highly_rated', etc.
    shelf_id = Column(Integer, ForeignKey('magic_shelf.id'), nullable=True)  # For custom public shelves
    hidden_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        # Either template_key OR shelf_id must be set, but not both
        # User can only hide the same template/shelf once
        UniqueConstraint('user_id', 'template_key', name='unique_user_template_hidden'),
        UniqueConstraint('user_id', 'shelf_id', name='unique_user_shelf_hidden'),
    )

    def __repr__(self):
        if self.template_key:
            return '<HiddenMagicShelfTemplate %d: user=%d template=%s>' % (self.id, self.user_id, self.template_key)
        else:
            return '<HiddenMagicShelfTemplate %d: user=%d shelf_id=%d>' % (self.id, self.user_id, self.shelf_id)


class DismissedDuplicateGroup(Base):
    __tablename__ = 'dismissed_duplicate_groups'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    group_hash = Column(String(32), nullable=False)  # MD5 hash of title+author combo
    dismissed_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        # User can only dismiss the same duplicate group once
        UniqueConstraint('user_id', 'group_hash', name='unique_user_duplicate_dismissed'),
    )

    def __repr__(self):
        return '<DismissedDuplicateGroup %d: user=%d hash=%s>' % (self.id, self.user_id, self.group_hash)


# Baseclass representing Relationship between books and Shelfs in Calibre-Web in app.db (N:M)
class BookShelf(Base):
    __tablename__ = 'book_shelf_link'
    __table_args__ = (
        Index('ix_book_shelf_link_book', 'book_id'),
        Index('ix_book_shelf_link_shelf', 'shelf'),
    )

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer)
    order = Column(Integer)
    shelf = Column(Integer, ForeignKey('shelf.id'))
    date_added = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return '<Book %r>' % self.id


# This table keeps track of deleted Shelves so that deletes can be propagated to any paired Kobo device.
class ShelfArchive(Base):
    __tablename__ = 'shelf_archive'

    id = Column(Integer, primary_key=True)
    uuid = Column(String)
    user_id = Column(Integer, ForeignKey('user.id'))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class ReadBook(Base):
    __tablename__ = 'book_read_link'
    __table_args__ = (
        Index('ix_book_read_link_user_book', 'user_id', 'book_id'),
    )

    STATUS_UNREAD = 0
    STATUS_FINISHED = 1
    STATUS_IN_PROGRESS = 2

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer, unique=False)
    user_id = Column(Integer, ForeignKey('user.id'), unique=False)
    read_status = Column(Integer, unique=False, default=STATUS_UNREAD, nullable=False)
    kobo_reading_state = relationship("KoboReadingState", uselist=False,
                                      primaryjoin="and_(ReadBook.user_id == foreign(KoboReadingState.user_id), "
                                                  "ReadBook.book_id == foreign(KoboReadingState.book_id))",
                                      cascade="all",
                                      backref=backref("book_read_link",
                                                      uselist=False))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    last_time_started_reading = Column(DateTime, nullable=True)
    times_started_reading = Column(Integer, default=0, nullable=False)


class Bookmark(Base):
    __tablename__ = 'bookmark'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    book_id = Column(Integer)
    format = Column(String(collation='NOCASE'))
    bookmark_key = Column(String)
    last_modified = Column(DateTime)
    device = Column(String)  # the app that saved this place (Readest...); None for the web reader


# Baseclass representing books that are archived on the user's Kobo device.
class ReaderReview(Base):
    """What one person thinks of a book: stars, words or both. Everybody who may open the book
    sees it, unless it isn't shared."""
    __tablename__ = 'reader_review'
    __table_args__ = (UniqueConstraint('user_id', 'book_id', name='unique_reader_review'),
                      Index('ix_reader_review_book', 'book_id'))

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    book_id = Column(Integer, nullable=False)
    book_uuid = Column(String, nullable=False)  # another calibre library can have a different book with this id
    rating = Column(Integer, default=None)  # 1-10, two for a star, like calibre's
    text = Column(String, default="", server_default='', nullable=False)
    shared = Column(Boolean, default=True, server_default='1', nullable=False)
    updated = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class ArchivedBook(Base):
    __tablename__ = 'archived_book'
    __table_args__ = (
        Index('ix_archived_book_user_book', 'user_id', 'book_id'),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    book_id = Column(Integer)
    is_archived = Column(Boolean, unique=False)
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class KoboSyncedBooks(Base):
    __tablename__ = 'kobo_synced_books'
    __table_args__ = (
        Index('ix_kobo_synced_books_user_book', 'user_id', 'book_id'),
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    book_id = Column(Integer)
    # The device has the book, but not as it is now: the next sync sends it again.
    resend = Column(Boolean, nullable=False, default=False, server_default="0")


class KoboSentBook(Base):
    """A book in a reply to a Kobo's sync, until the Kobo shows that it dealt with that reply
    (cps/kobo_delivery.py)."""
    __tablename__ = 'kobo_sent_book'
    __table_args__ = (
        Index('ix_kobo_sent_book_user', 'user_id', 'book_uuid'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False)
    book_id = Column(Integer, nullable=False)
    book_uuid = Column(String, nullable=False)
    kind = Column(String, nullable=False)     # new, returned, changed or removed
    reply = Column(String, nullable=False)    # the reply's id, which its sync token carries
    base = Column(String, nullable=False)     # the id in the token this reply answered
    run = Column(String, nullable=False)      # the first reply of a sync that takes several pages
    more = Column(Boolean, nullable=False, default=False)    # another page follows
    resync = Column(Boolean, nullable=False, default=False)  # a full resync: the device may have the books
    sent_at = Column(DateTime, nullable=False)
    tries = Column(Integer, nullable=False, default=1)
    lost = Column(Boolean, nullable=False, default=False)  # to be sent again


class KoboWithheldBook(Base):
    """A book an account's Kobo would hold if it were in the account's library. The device's
    sync token has moved past it, so it needs sending once it is in the library again."""
    __tablename__ = 'kobo_withheld_book'

    user_id = Column(Integer, primary_key=True, autoincrement=False)
    book_id = Column(Integer, primary_key=True, autoincrement=False)


class KoboHadBook(Base):
    """A book that was taken off an account's Kobo. The device keeps its cover, so it asks for
    nothing when the book comes back."""
    __tablename__ = 'kobo_had_book'

    user_id = Column(Integer, primary_key=True, autoincrement=False)
    book_id = Column(Integer, primary_key=True, autoincrement=False)


def shelves_shown(model, user):
    """The SQL condition for the shelves (Shelf or MagicShelf) this user sees: their own and the
    public ones. A limited account (User.limited()) sees only its own: a public shelf is an
    adult's, and its name alone can say too much."""
    if user.limited():
        return model.user_id == user.id
    return or_(model.is_public == 1, model.user_id == user.id)


def shows_shelf(shelf, user):
    """The same for one Shelf or MagicShelf."""
    return shelf.user_id == user.id or (shelf.is_public == 1 and not user.limited())


def is_opds_shelf_exposed_for_user(user_id, shelf_id, _session=None):
    s = _session if _session else session
    return s.query(OpdsShelfExposure).filter_by(user_id=user_id, shelf_id=shelf_id).first() is not None


def set_opds_shelf_exposed_for_user(user_id, shelf_id, exposed, _session=None):
    s = _session if _session else session
    existing = s.query(OpdsShelfExposure).filter_by(user_id=user_id, shelf_id=shelf_id).first()
    if exposed:
        if existing is None:
            s.add(OpdsShelfExposure(user_id=user_id, shelf_id=shelf_id))
    elif existing is not None:
        s.delete(existing)


def is_opds_magic_shelf_exposed_for_user(user_id, shelf_id, _session=None):
    s = _session if _session else session
    return s.query(OpdsMagicShelfExposure).filter_by(user_id=user_id, shelf_id=shelf_id).first() is not None


def set_opds_magic_shelf_exposed_for_user(user_id, shelf_id, exposed, _session=None):
    s = _session if _session else session
    existing = s.query(OpdsMagicShelfExposure).filter_by(user_id=user_id, shelf_id=shelf_id).first()
    if exposed:
        if existing is None:
            s.add(OpdsMagicShelfExposure(user_id=user_id, shelf_id=shelf_id))
    elif existing is not None:
        s.delete(existing)

# The Kobo ReadingState API keeps track of 4 timestamped entities:
#   ReadingState, StatusInfo, Statistics, CurrentBookmark
# Which we map to the following 4 tables:
#   KoboReadingState, ReadBook, KoboStatistics and KoboBookmark
class KoboReadingState(Base):
    __tablename__ = 'kobo_reading_state'
    __table_args__ = (
        Index('ix_kobo_reading_state_user_book', 'user_id', 'book_id'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    book_id = Column(Integer)
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    priority_timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    current_bookmark = relationship("KoboBookmark", uselist=False, backref="kobo_reading_state", cascade="all, delete")
    statistics = relationship("KoboStatistics", uselist=False, backref="kobo_reading_state", cascade="all, delete")


def kobo_state_for(user_id, book_id):
    """The reading state for a new ReadBook: the one left from before the book was deleted, which keeps
    the minutes read for the stats, or a new one. Two would send the book to a Kobo twice."""
    state = session.query(KoboReadingState).filter(KoboReadingState.user_id == user_id,
                                                   KoboReadingState.book_id == book_id).first()
    if state is None:
        state = KoboReadingState(user_id=user_id, book_id=book_id)
    if state.current_bookmark is None:
        state.current_bookmark = KoboBookmark()
    if state.statistics is None:
        state.statistics = KoboStatistics()
    return state


class KoboBookmark(Base):
    __tablename__ = 'kobo_bookmark'
    __table_args__ = (
        Index('ix_kobo_bookmark_state', 'kobo_reading_state_id'),
    )

    id = Column(Integer, primary_key=True)
    kobo_reading_state_id = Column(Integer, ForeignKey('kobo_reading_state.id'))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    location_source = Column(String)
    location_type = Column(String)
    location_value = Column(String)
    progress_percent = Column(Float)
    content_source_progress_percent = Column(Float)


class KoboStatistics(Base):
    __tablename__ = 'kobo_statistics'
    __table_args__ = (
        Index('ix_kobo_statistics_state', 'kobo_reading_state_id'),
    )

    id = Column(Integer, primary_key=True)
    kobo_reading_state_id = Column(Integer, ForeignKey('kobo_reading_state.id'))
    last_modified = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    remaining_time_minutes = Column(Integer)
    spent_reading_minutes = Column(Integer)


class KoboAnnotationSync(Base):
    """Track which Kobo annotations have been synced to external services (e.g., Hardcover)."""
    __tablename__ = 'kobo_annotation_sync'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('user.id'), nullable=False)
    annotation_id = Column(String, nullable=False)  # Kobo annotation UUID
    book_id = Column(Integer, nullable=False)  # Calibre book ID
    synced_to_hardcover = Column(Boolean, default=False)
    hardcover_journal_id = Column(Integer)  # Hardcover journal entry ID
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_synced = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    highlighted_text = Column(String, nullable=True)
    highlight_color = Column(String, nullable=True)
    note_text = Column(String, nullable=True)
    
    __table_args__ = (
        Index('ix_kobo_annotation_sync_user_annotation', 'user_id', 'annotation_id'),
        Index('ix_kobo_annotation_sync_user_book', 'user_id', 'book_id'),
    )

    def __repr__(self):
        return f'<KoboAnnotationSync annotation_id={self.annotation_id} book_id={self.book_id}>'


class HardcoverBookBlacklist(Base):
    """Track book-level blacklisting for hardcover sync features."""
    __tablename__ = 'hardcover_book_blacklist'

    id = Column(Integer, primary_key=True, autoincrement=True)
    book_id = Column(Integer, nullable=False, unique=True)  # Calibre book ID
    blacklist_annotations = Column(Boolean, default=False)  # Block annotation syncing
    blacklist_reading_progress = Column(Boolean, default=False)  # Block reading progress syncing

    def __repr__(self):
        return f'<HardcoverBookBlacklist book_id={self.book_id} annotations={self.blacklist_annotations} progress={self.blacklist_reading_progress}>'


class HardcoverMatchQueue(Base):
    """Queue for ambiguous Hardcover metadata matches requiring manual review."""
    __tablename__ = 'hardcover_match_queue'

    id = Column(Integer, primary_key=True, autoincrement=True)
    book_id = Column(Integer, nullable=False)
    book_title = Column(String, nullable=False)
    book_authors = Column(String, nullable=False)
    search_query = Column(String, nullable=False)
    hardcover_results = Column(String, nullable=False)  # JSON array of MetaRecord candidates
    confidence_scores = Column(String, nullable=False)  # JSON array of [score, reason] tuples
    created_at = Column(String, nullable=False)
    reviewed = Column(Integer, default=0, nullable=False)  # 0=pending, 1=reviewed
    selected_result_id = Column(String, default=None)  # Hardcover ID if manually selected
    review_action = Column(String, default=None)  # 'accept', 'reject', 'skip'; by the lookup: 'auto', 'not_found'
    reviewed_at = Column(String, default=None)
    reviewed_by = Column(String, default=None)

    def __repr__(self):
        return f'<HardcoverMatchQueue book_id={self.book_id} title="{self.book_title}" reviewed={bool(self.reviewed)}>'


class BookReview(Base):
    """A book ingest added, waiting for an admin to look at its metadata (Review page).

    Written by scripts/book_review.py from the ingest processes, one row per book."""
    __tablename__ = 'book_review'

    id = Column(Integer, primary_key=True, autoincrement=True)
    book_id = Column(Integer, nullable=False, unique=True)
    book_uuid = Column(String, nullable=False)  # tells a book from another library's with the same id
    added_at = Column(String, nullable=False)  # UTC, 2026-12-22T21:15:00Z
    source = Column(String, nullable=False)  # folder, upload or request
    uploaded_by = Column(Integer, default=None)  # user id of a web upload
    uploader = Column(String, default=None)  # name of the ingest subfolder
    client_ref = Column(String, default=None)  # download request
    filename = Column(String, default=None)
    merged = Column(Integer, default=0, server_default='0', nullable=False)  # the file joined an existing book
    redo = Column(String, default=None)  # JSON: fetched values an admin took off, that the change log can't give back whole
    reviewed_at = Column(String, default=None, index=True)
    reviewed_by = Column(String, default=None)
    held = Column(Integer, default=0, server_default='0', nullable=False)  # hidden until approved

    # The library filter asks for the held books on every page (CalibreDB.not_held).
    __table_args__ = (Index('ix_book_review_held', 'book_id', 'book_uuid', sqlite_where=text('held = 1')),)

    def __repr__(self):
        return f'<BookReview book_id={self.book_id} reviewed={bool(self.reviewed_at)}>'


class BookReviewFloor(Base):
    """One row while ingest adds books that are held for review: every book above ``book_id``
    is hidden until it has its own BookReview row. See scripts/book_review.py."""
    __tablename__ = 'book_review_floor'

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer, nullable=False)
    library = Column(String, nullable=False)  # uuid of the library the id belongs to


class Library(Base):
    """A library: one person's own (``owner_id``) or a shared one. See cps/libraries.py.

    It holds the books up to id ``starts_until`` and the ones its rules match, plus the ones
    added by hand (LibraryBook), minus the ones taken out."""
    __tablename__ = 'library'
    __table_args__ = {'sqlite_autoincrement': True}  # an id is never used for a second library

    id = Column(Integer, primary_key=True)
    name = Column(String, default="", nullable=False)  # a person's own library shows their name instead
    icon = Column(String, default="")
    owner_id = Column(Integer, default=None, unique=True)
    is_private = Column(Boolean, default=False, server_default='0', nullable=False)
    starts_until = Column(Integer, default=0, server_default='0', nullable=False)
    rules = Column(JSON, default=None)  # like a magic shelf's, for a shared library
    rules_user_id = Column(Integer, default=None)  # whose shelves the rules may use


class LibraryBook(Base):
    """What people said about a book in a library. Written by the web app and by
    scripts/library_books.py, which has the states."""
    __tablename__ = 'library_book'

    id = Column(Integer, primary_key=True)
    library_id = Column(Integer, nullable=False)
    book_id = Column(Integer, nullable=False)
    book_uuid = Column(String, nullable=False)  # another calibre library can have a different book with this id
    state = Column(String, nullable=False)  # added, removed, offered or declined
    by_user_id = Column(Integer, default=None)
    via = Column(String, default="", server_default='', nullable=False)  # loose, folder or web
    at = Column(String, nullable=False)  # UTC, 2026-12-24T21:15:00Z

    __table_args__ = (UniqueConstraint('library_id', 'book_id', name='unique_library_book'),
                      Index('ix_library_book_book', 'book_id'))


class LibraryAccess(Base):
    """A shared library that a child's account (or the guest) may see."""
    __tablename__ = 'library_access'

    user_id = Column(Integer, primary_key=True, autoincrement=False)
    library_id = Column(Integer, primary_key=True, autoincrement=False)


class LibraryTrust(Base):
    """``user_id`` always accepts books from ``from_user_id``."""
    __tablename__ = 'library_trust'

    user_id = Column(Integer, primary_key=True, autoincrement=False)
    from_user_id = Column(Integer, primary_key=True, autoincrement=False)


class ChildApprover(Base):
    """An adult who, besides the administrators, answers what this child asks for."""
    __tablename__ = 'child_approver'

    child_id = Column(Integer, primary_key=True, autoincrement=False)
    user_id = Column(Integer, primary_key=True, autoincrement=False)


class BookAdded(Base):
    """Who added a book. Books from before CWA kept this have no row."""
    __tablename__ = 'book_added'

    book_id = Column(Integer, primary_key=True, autoincrement=False)
    book_uuid = Column(String, nullable=False)
    user_id = Column(Integer, default=None)
    via = Column(String, default="", server_default='', nullable=False)
    at = Column(String, nullable=False)


class LibrarySettings(Base):
    """One row (id 1)."""
    __tablename__ = 'library_settings'

    id = Column(Integer, primary_key=True)
    personal = Column(Boolean, default=None)  # a library for each adult; None until there are two, or an admin decides
    loose_to_all = Column(Boolean, default=True, server_default='1', nullable=False)
    adopt_after = Column(Integer, default=None)  # books above this id that nobody recorded are loose ones


# Updates the last_modified timestamp in the KoboReadingState table if any of its children tables are modified.
@event.listens_for(Session, 'before_flush')
def receive_before_flush(session, flush_context, instances):
    for change in itertools.chain(session.new, session.dirty):
        if isinstance(change, (ReadBook, KoboStatistics, KoboBookmark)):
            if change.kobo_reading_state:
                change.kobo_reading_state.last_modified = datetime.now(timezone.utc)
    # Maintain the last_modified_bit for the Shelf table.
    for change in itertools.chain(session.new, session.deleted):
        if isinstance(change, BookShelf):
            change.ub_shelf.last_modified = datetime.now(timezone.utc)


# Baseclass representing Downloads from calibre-web in app.db
class Downloads(Base):
    __tablename__ = 'downloads'

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer)
    user_id = Column(Integer, ForeignKey('user.id'))

    def __repr__(self):
        return '<Download %r' % self.book_id


# Baseclass representing allowed domains for registration
class Registration(Base):
    __tablename__ = 'registration'

    id = Column(Integer, primary_key=True)
    domain = Column(String)
    allow = Column(Integer)

    def __repr__(self):
        return "<Registration('{0}')>".format(self.domain)


class RemoteAuthToken(Base):
    __tablename__ = 'remote_auth_token'

    id = Column(Integer, primary_key=True)
    auth_token = Column(String, unique=True)
    user_id = Column(Integer, ForeignKey('user.id'))
    verified = Column(Boolean, default=False)
    expiration = Column(DateTime)
    token_type = Column(Integer, default=0)

    def __init__(self):
        super().__init__()
        self.auth_token = (hexlify(os.urandom(4))).decode('utf-8')
        self.expiration = datetime.now() + timedelta(minutes=10)  # 10 min from now

    def __repr__(self):
        return '<Token %r>' % self.id


def filename(context):
    """Generate deterministic filename for thumbnails.

    Prefer the pattern:
        cover thumbnails:  book_<entity_id>_r<resolution>.<ext>
        series thumbnails: series_<entity_id>_r<resolution>.<ext>

    Fallback to legacy uuid-based naming if required fields are missing.
    This keeps previously generated files valid while making new ones easier
    to reason about and purge selectively.
    """
    params = context.get_current_parameters()
    file_format = params.get('format', 'jpeg')
    entity_id = params.get('entity_id')
    resolution = params.get('resolution')
    thumb_type = params.get('type')  # cover or series
    uuid_val = params.get('uuid')

    # map format 'jpeg' -> extension jpg
    if file_format == 'jpeg':
        ext = 'jpg'
    else:
        ext = file_format

    try:
        if entity_id is not None and resolution is not None and thumb_type is not None:
            if thumb_type == constants.THUMBNAIL_TYPE_COVER:
                return f"book_{entity_id}_r{resolution}.{ext}"
            elif thumb_type == constants.THUMBNAIL_TYPE_SERIES:
                return f"series_{entity_id}_r{resolution}.{ext}"
    except Exception:
        # fall back to uuid naming if anything unexpected occurs
        pass

    # legacy fallback
    return f"{uuid_val}.{ext}" if uuid_val else f"legacy_unknown.{ext}"


class Thumbnail(Base):
    __tablename__ = 'thumbnail'

    id = Column(Integer, primary_key=True)
    entity_id = Column(Integer)
    uuid = Column(String, default=lambda: str(uuid.uuid4()), unique=True)
    format = Column(String, default='jpeg')
    type = Column(SmallInteger, default=constants.THUMBNAIL_TYPE_COVER)
    resolution = Column(SmallInteger, default=constants.COVER_THUMBNAIL_SMALL)
    filename = Column(String, default=filename)
    generated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    expiration = Column(DateTime, nullable=True)


# Add missing tables during migration of database
def add_missing_tables(engine, _session):
    if not engine.dialect.has_table(engine.connect(), "archived_book"):
        ArchivedBook.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "kobo_sent_book"):
        KoboSentBook.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "kobo_withheld_book"):
        KoboWithheldBook.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "kobo_had_book"):
        KoboHadBook.__table__.create(bind=engine, checkfirst=True)
    for table in (Library, LibraryBook, LibraryAccess, LibraryTrust, ChildApprover, BookAdded, LibrarySettings):
        table.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "thumbnail"):
        Thumbnail.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "kosync_progress"):
        KOSyncProgress.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "magic_shelf"):
        MagicShelf.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "magic_shelf_cache"):
        MagicShelfCache.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "opds_shelf_exposure"):
        OpdsShelfExposure.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "opds_magic_shelf_exposure"):
        OpdsMagicShelfExposure.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "hidden_magic_shelf_templates"):
        HiddenMagicShelfTemplate.__table__.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "book_review"):
        BookReview.__table__.create(bind=engine, checkfirst=True)
    elif 'held' not in {row[1] for row in _session.execute(text("PRAGMA table_info(book_review)"))}:
        _run_ddl_with_retry(engine, "ALTER TABLE book_review ADD column 'held' Integer DEFAULT 0 NOT NULL")
        for index in BookReview.__table__.indexes:
            index.create(bind=engine, checkfirst=True)
    if not engine.dialect.has_table(engine.connect(), "book_review_floor"):
        BookReviewFloor.__table__.create(bind=engine, checkfirst=True)


# migrate all settings missing in registration table
def migrate_registration_table(engine, _session):
    try:
        # Handle table exists, but no content
        cnt = _session.query(Registration).count()
        if not cnt:
            with engine.connect() as conn:
                trans = conn.begin()
                conn.execute(text("insert into registration (domain, allow) values('%.%',1)"))
                trans.commit()
    except exc.OperationalError:  # Database is not writeable
        print('Settings database is not writeable. Exiting...')
        sys.exit(2)


def migrate_user_session_table(engine, _session):
    try:
        _session.query(exists().where(User_Sessions.random)).scalar()
        _session.commit()
    except exc.OperationalError:  # Database is not compatible, some columns are missing
        _safe_session_rollback(_session, "user_session")
        _run_ddl_with_retry(
            engine,
            [
                "ALTER TABLE user_session ADD column 'random' String",
                "ALTER TABLE user_session ADD column 'expiry' Integer",
            ],
        )
    # create_all() adds indexes only to new tables, so existing app.db files get it here (#1602)
    try:
        _run_ddl_with_retry(
            engine,
            "CREATE INDEX IF NOT EXISTS ix_user_session_lookup ON user_session (random, session_key)",
        )
    except exc.OperationalError as e:
        log.warning("Could not create the user_session index: %s", e)
    # Kobo sync joins these per book of the library; without indexes each book scanned
    # the whole table, about 1 s per sync page at 13k books (#1112)
    for index_ddl in (
        "CREATE INDEX IF NOT EXISTS ix_archived_book_user_book ON archived_book (user_id, book_id)",
        "CREATE INDEX IF NOT EXISTS ix_kobo_synced_books_user_book ON kobo_synced_books (user_id, book_id)",
        "CREATE INDEX IF NOT EXISTS ix_kobo_reading_state_user_book ON kobo_reading_state (user_id, book_id)",
        "CREATE INDEX IF NOT EXISTS ix_kobo_bookmark_state ON kobo_bookmark (kobo_reading_state_id)",
        "CREATE INDEX IF NOT EXISTS ix_kobo_statistics_state ON kobo_statistics (kobo_reading_state_id)",
        "CREATE INDEX IF NOT EXISTS ix_book_shelf_link_book ON book_shelf_link (book_id)",
        "CREATE INDEX IF NOT EXISTS ix_book_shelf_link_shelf ON book_shelf_link (shelf)",
        "CREATE INDEX IF NOT EXISTS ix_book_read_link_user_book ON book_read_link (user_id, book_id)",
    ):
        try:
            _run_ddl_with_retry(engine, index_ddl)
        except exc.OperationalError as e:
            log.warning("Could not create an index (%s): %s", index_ddl.split()[5], e)

def migrate_user_table(engine, _session):
    try:
        _session.query(exists().where(User.hardcover_token)).scalar()
        _session.commit()
    except exc.OperationalError:  # Database is not compatible, some columns are missing
        _safe_session_rollback(_session, "user.hardcover_token")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'hardcover_token' String")

    try:
        _session.query(exists().where(User.opds_only_shelves_sync)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.opds_only_shelves_sync")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'opds_only_shelves_sync' Integer DEFAULT 0")
    # Migration for per-user theme column
    try:
        _session.query(exists().where(User.theme)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.theme")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'theme' Integer DEFAULT 0")

    # Force migration: All users to caliBlur theme (theme=1) for v5.0.0 frontend development
    try:
        users_migrated = _session.query(User).filter(User.theme == 0).update({User.theme: 1})
        if users_migrated > 0:
            _session.commit()
            print(f"[theme-migration] Migrated {users_migrated} user(s) from light theme (0) to caliBlur theme (1). The light/legacy theme has been temporarily disabled from v3.2.0 and won't be re-enabled until the release of a new CWA frontend in v5.0.0.", flush=True)
    except Exception as e:
        print(f"[theme-migration] Error migrating users to caliBlur theme: {e}", flush=True)
        _session.rollback()

    # Migration for auto-send feature columns
    try:
        _session.query(exists().where(User.auto_send_enabled)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.auto_send_enabled")
        try:
            _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'auto_send_enabled' Boolean DEFAULT 0")
        except Exception as e:
            db_hint = app_DB_path or str(engine.url)
            log.error(
                "Failed to add auto_send_enabled column to user table in app.db (%s). "
                "Check file permissions, locks, and CALIBRE_DBPATH mapping. Error: %s",
                db_hint,
                e,
            )

    # Migration for per-user additional eReader email address permission
    try:
        _session.query(exists().where(User.allow_additional_ereader_emails)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.allow_additional_ereader_emails")
        try:
            _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'allow_additional_ereader_emails' Boolean DEFAULT 1")
        except Exception as e:
            db_hint = app_DB_path or str(engine.url)
            log.error(
                "Failed to add allow_additional_ereader_emails column to user table in app.db (%s). "
                "Check file permissions, locks, and CALIBRE_DBPATH mapping. Error: %s",
                db_hint,
                e,
            )

    # Migration to add per-user email subject for Kindle sending
    try:
        _session.query(exists().where(User.kindle_mail_subject)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.kindle_mail_subject")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'kindle_mail_subject' String DEFAULT ''")

    # Migration for children's accounts
    try:
        _session.query(exists().where(User.is_child)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.is_child")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'is_child' Boolean NOT NULL DEFAULT 0")

    # Migration: an adult checks a child's uploads first
    try:
        _session.query(exists().where(User.check_uploads)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.check_uploads")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'check_uploads' Boolean NOT NULL DEFAULT 1")

    # Migration for notifications
    try:
        _session.query(exists().where(User.notifications)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.notifications")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'notifications' JSON DEFAULT NULL")

    # Migration for per-user public Kobo shelf sync setting
    try:
        _session.query(exists().where(User.kobo_sync_public_shelves)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "user.kobo_sync_public_shelves")
        _run_ddl_with_retry(engine, "ALTER TABLE user ADD column 'kobo_sync_public_shelves' INTEGER DEFAULT 0")

    # Migration to enable duplicates sidebar for existing admin users (one-time)
    try:
        from . import constants
        SIDEBAR_DUPLICATES = constants.SIDEBAR_DUPLICATES

        migration_dir = os.path.join(constants.CONFIG_DIR, ".cwa_migrations")
        migration_marker = os.path.join(migration_dir, "duplicates_sidebar_v1")

        if not os.path.isfile(migration_marker):
            # Check if any admin users don't have duplicates enabled
            admin_users = _session.query(User).filter(
                User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN
            ).all()
            for user in admin_users:
                if not (user.sidebar_view & SIDEBAR_DUPLICATES):
                    user.sidebar_view |= SIDEBAR_DUPLICATES
                    print(f"[Migration] Enabled duplicates sidebar for admin user: {user.name}")

            _session.commit()
            try:
                os.makedirs(migration_dir, exist_ok=True)
                with open(migration_marker, "w", encoding="utf-8") as marker:
                    marker.write(datetime.now(timezone.utc).isoformat())
            except Exception as marker_error:
                print(
                    f"[Migration] Warning: Could not persist duplicates sidebar migration marker: {marker_error}",
                    flush=True,
                )
    except Exception as e:
        print(f"[Migration] Warning: Could not update duplicates sidebar setting: {e}")
        _session.rollback()

def migrate_oauth_provider_table(engine, _session):
    try:
        _session.query(exists().where(OAuthProvider.oauth_base_url)).scalar()
        _session.commit()
    except exc.OperationalError:  # Database is not compatible, some columns are missing
        _safe_session_rollback(_session, "oauthProvider.base_urls")
        _run_ddl_with_retry(
            engine,
            [
                "ALTER TABLE oauthProvider ADD column 'oauth_base_url' String DEFAULT NULL",
                "ALTER TABLE oauthProvider ADD column 'oauth_authorize_url' String DEFAULT NULL",
                "ALTER TABLE oauthProvider ADD column 'oauth_token_url' String DEFAULT NULL",
                "ALTER TABLE oauthProvider ADD column 'oauth_userinfo_url' String DEFAULT NULL",
                "ALTER TABLE oauthProvider ADD column 'oauth_admin_group' String DEFAULT NULL",
            ],
        )

    # Add new OAuth enhancement fields
    try:
        _session.query(exists().where(OAuthProvider.metadata_url)).scalar()
        _session.commit()
    except exc.OperationalError:  # New columns are missing
        _safe_session_rollback(_session, "oauthProvider.metadata_url")
        _run_ddl_with_retry(
            engine,
            [
                "ALTER TABLE oauthProvider ADD column 'metadata_url' String DEFAULT NULL",
                "ALTER TABLE oauthProvider ADD column 'scope' String DEFAULT 'openid profile email'",
                "ALTER TABLE oauthProvider ADD column 'username_mapper' String DEFAULT 'preferred_username'",
                "ALTER TABLE oauthProvider ADD column 'email_mapper' String DEFAULT 'email'",
                "ALTER TABLE oauthProvider ADD column 'login_button' String DEFAULT 'OpenID Connect'",
            ],
        )


def migrate_config_table(engine, _session):
    """Migrate configuration table to add new authentication columns"""
    if not engine or not _session:
            _safe_session_rollback(_session, "settings.config_reverse_proxy_auto_create_users")
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE settings ADD column 'config_reverse_proxy_auto_create_users' Boolean DEFAULT 0",
            )
    try:
        # Test if the new column exists
        _session.execute(text("SELECT config_oauth_redirect_host FROM settings LIMIT 1"))
        _session.commit()
    except exc.OperationalError:  # Column doesn't exist
        try:
            with engine.connect() as conn:
                trans = conn.begin()
                conn.execute(text("ALTER TABLE settings ADD column 'config_oauth_redirect_host' String DEFAULT ''"))
                trans.commit()
        except Exception as e:
            log.error("Failed to add config_oauth_redirect_host column: %s", e)
            # Don't raise - let CWA continue without this feature
            pass

    # Add reverse proxy auto-create users configuration
    try:
        # Test if the new column exists
        _session.execute(text("SELECT config_reverse_proxy_auto_create_users FROM settings LIMIT 1"))
        _session.commit()
    except exc.OperationalError:  # Column doesn't exist
        try:
            with engine.connect() as conn:
                trans = conn.begin()
                conn.execute(text("ALTER TABLE settings ADD column 'config_reverse_proxy_auto_create_users' Boolean DEFAULT 0"))
                trans.commit()
        except Exception as e:
            log.error("Failed to add config_reverse_proxy_auto_create_users column: %s", e)
            # Don't raise - let CWA continue without this feature
            pass

    # Add LDAP auto-create users configuration
    try:
        # Test if the new column exists
        _session.execute(text("SELECT config_ldap_auto_create_users FROM settings LIMIT 1"))
        _session.commit()
    except exc.OperationalError:  # Column doesn't exist
        try:
            _safe_session_rollback(_session, "settings.config_ldap_auto_create_users")
            _run_ddl_with_retry(
                engine,
                "ALTER TABLE settings ADD column 'config_ldap_auto_create_users' Boolean DEFAULT 1",
            )
        except Exception as e:
            log.error("Failed to add config_ldap_auto_create_users column: %s", e)
            # Don't raise - let CWA continue without this feature
            pass


def migrate_bookmark_table(engine, _session):
    try:
        _session.query(exists().where(Bookmark.last_modified)).scalar()
        _session.commit()
    except exc.OperationalError:  # bookmark.last_modified is missing
        _safe_session_rollback(_session, "bookmark.last_modified")
        _run_ddl_with_retry(engine, "ALTER TABLE bookmark ADD column 'last_modified' DATETIME")
    try:
        _session.query(exists().where(Bookmark.device)).scalar()
        _session.commit()
    except exc.OperationalError:  # bookmark.device is missing (the app that saved a place)
        _safe_session_rollback(_session, "bookmark.device")
        _run_ddl_with_retry(engine, "ALTER TABLE bookmark ADD column 'device' String DEFAULT NULL")


def migrate_magic_shelf_table(engine, _session):
    """Migrate magic_shelf table to add new columns."""
    # Check and add is_system column
    try:
        _session.query(exists().where(MagicShelf.is_system)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "magic_shelf.is_system")
        _run_ddl_with_retry(engine, "ALTER TABLE magic_shelf ADD column 'is_system' Boolean DEFAULT 0")
    
    # Check and add kobo_sync column
    try:
        _session.query(exists().where(MagicShelf.kobo_sync)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "magic_shelf.kobo_sync")
        _run_ddl_with_retry(engine, "ALTER TABLE magic_shelf ADD column 'kobo_sync' Boolean DEFAULT 0")


def migrate_kobo_synced_books_table(engine, _session):
    try:
        _session.query(exists().where(KoboSyncedBooks.resend)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "kobo_synced_books.resend")
        _run_ddl_with_retry(engine, "ALTER TABLE kobo_synced_books ADD column 'resend' Boolean NOT NULL DEFAULT 0")


def migrate_shelf_table(engine, _session):
    try:
        _session.query(exists().where(Shelf.kobo_sync)).scalar()
        _session.commit()
    except exc.OperationalError:
        _safe_session_rollback(_session, "shelf.kobo_sync")
        _run_ddl_with_retry(engine, "ALTER TABLE shelf ADD column 'kobo_sync' Boolean DEFAULT 0")


# Migrate database to current version, has to be updated after every database change. Currently migration from
# maybe 4/5 versions back to current should work.
# Migration is done by checking if relevant columns are existing, and then adding rows with SQL commands
def migrate_Database(_session):
    engine = _session.bind
    add_missing_tables(engine, _session)
    migrate_registration_table(engine, _session)
    migrate_user_session_table(engine, _session)
    migrate_user_table(engine, _session)
    migrate_shelf_table(engine, _session)
    migrate_kobo_synced_books_table(engine, _session)
    migrate_oauth_provider_table(engine, _session)
    migrate_config_table(engine, _session)
    migrate_magic_shelf_table(engine, _session)
    migrate_bookmark_table(engine, _session)

    # Ensure progress syncing tables in app.db (user-related tables)
    from .progress_syncing.models import ensure_app_db_tables, ensure_reader_annotation_table
    from .progress_syncing.settings import is_koreader_sync_enabled
    if is_koreader_sync_enabled():
        ensure_app_db_tables(engine.raw_connection())
    # Here rather than at the first request that needs it: an update may have highlights to move.
    try:
        ensure_reader_annotation_table(engine)
    except Exception as e:
        log.error("Could not prepare the highlights table, trying again when it is needed: %s", e)
    
    # Migrate system magic shelves for existing users
    try:
        from . import magic_shelf
        
        # Get all valid current template names
        current_template_names = {template['name'] for template in magic_shelf.SYSTEM_SHELF_TEMPLATES.values()}
        
        log.info("Migrating system magic shelves...")
        users = _session.query(User).filter(User.role != constants.ROLE_ANONYMOUS).all()
        total_deleted = 0
        total_created = 0
        
        for user in users:
            # Get all system shelves for this user
            user_system_shelves = _session.query(MagicShelf).filter(
                MagicShelf.user_id == user.id,
                MagicShelf.is_system == True
            ).all()
            
            # Delete system shelves that don't match current templates
            for shelf in user_system_shelves:
                if shelf.name not in current_template_names:
                    # This is an old/deprecated system shelf - delete it
                    _session.query(MagicShelfCache).filter_by(shelf_id=shelf.id).delete()
                    _session.query(HiddenMagicShelfTemplate).filter_by(shelf_id=shelf.id).delete()
                    _session.delete(shelf)
                    total_deleted += 1
                    log.debug(f"Deleted deprecated system shelf '{shelf.name}' (ID: {shelf.id}) for user {user.id}")
            
            # Get user's template-based hide preferences (not shelf-specific)
            hidden_templates = _session.query(HiddenMagicShelfTemplate.template_key).filter(
                HiddenMagicShelfTemplate.user_id == user.id,
                HiddenMagicShelfTemplate.template_key.isnot(None)
            ).all()
            hidden_keys = {ht.template_key for ht in hidden_templates}
            
            # Create missing current templates
            templates_to_create = []
            for template_key, template_data in magic_shelf.SYSTEM_SHELF_TEMPLATES.items():
                # Skip if user has hidden this template type
                if template_key in hidden_keys:
                    continue
                
                # Check if user already has this current template
                has_template = _session.query(MagicShelf).filter(
                    MagicShelf.user_id == user.id,
                    MagicShelf.name == template_data['name'],
                    MagicShelf.is_system == True
                ).first()
                
                if not has_template:
                    templates_to_create.append(template_key)
            
            # Create missing templates
            if templates_to_create:
                created = magic_shelf.create_system_magic_shelves(user.id, templates_to_create)
                total_created += created
        
        if total_deleted > 0 or total_created > 0:
            _session.commit()
            log.info(f"System shelf migration complete: {total_deleted} old shelves removed, {total_created} new shelves created")
    except Exception as e:
        log.error(f"Error during system shelf migration: {e}")
        _session.rollback()


def clean_database(_session):
    # Remove expired remote login tokens
    now = datetime.now()
    try:
        _session.query(RemoteAuthToken).filter(now > RemoteAuthToken.expiration).\
            filter(RemoteAuthToken.token_type != 1).delete()
        # Expired login sessions were never removed, so the table only grew (#1602)
        _session.query(User_Sessions).filter(User_Sessions.expiry < int(now.timestamp())).delete()
        _session.commit()
    except exc.OperationalError:  # Database is not writeable
        print('Settings database is not writeable. Exiting...')
        sys.exit(2)


# Save downloaded books per user in calibre-web's own database
def update_download(book_id, user_id):
    check = session.query(Downloads).filter(Downloads.user_id == user_id).filter(Downloads.book_id == book_id).first()

    if not check:
        new_download = Downloads(user_id=user_id, book_id=book_id)
        session.add(new_download)
        try:
            session.commit()
        except exc.OperationalError:
            session.rollback()


# Delete non existing downloaded books in calibre-web's own database
def delete_download(book_id):
    session.query(Downloads).filter(book_id == Downloads.book_id).delete()
    try:
        session.commit()
    except exc.OperationalError:
        session.rollback()

# Generate user Guest (translated text), as anonymous user, no rights
def create_anonymous_user(_session):
    user = User()
    user.name = "Guest"
    user.email = 'no@email'
    user.role = constants.ROLE_ANONYMOUS
    user.password = ''

    _session.add(user)
    try:
        _session.commit()
        # Note: Anonymous users don't get system shelves
        # They will be created if/when the user registers
    except Exception:
        _session.rollback()


# Generate User admin with admin123 password, and access to everything
def create_admin_user(_session):
    user = User()
    user.name = "admin"
    user.email = "admin@example.org"
    user.role = constants.ADMIN_USER_ROLES
    user.sidebar_view = constants.ADMIN_USER_SIDEBAR

    user.password = generate_password_hash(constants.DEFAULT_PASSWORD)

    _session.add(user)
    try:
        _session.commit()
        # Create system magic shelves for admin user
        try:
            from . import magic_shelf
            magic_shelf.create_system_magic_shelves(user.id)
        except Exception as e:
            log.error(f"Failed to create system magic shelves for admin: {e}")
    except Exception:
        _session.rollback()


def create_system_magic_shelves_for_user(user_id):
    """
    Create system magic shelves for a user if they don't already exist.
    Should be called after user creation.
    """
    try:
        from . import magic_shelf
        return magic_shelf.create_system_magic_shelves(user_id)
    except Exception as e:
        log.error(f"Failed to create system magic shelves for user {user_id}: {e}")
        return 0


def init_db_thread():
    global app_DB_path
    engine = create_engine('sqlite:///{0}'.format(app_DB_path), echo=False,
                           connect_args={'timeout': 30})

    Session = scoped_session(sessionmaker())
    Session.configure(bind=engine)
    return Session()


def init_db(app_db_path):
    # Open session for database connection
    global session
    global app_DB_path

    app_DB_path = app_db_path
    # One connection per thread that touches app.db: web threads (cps/asgi.py,
    # CWA_WEB_THREADS), task workers and the scheduler. The default pool (5 + 10) ran out
    # under load and made requests wait 30 s.
    engine = create_engine('sqlite:///{0}'.format(app_db_path), echo=False,
                           connect_args={'timeout': 30},
                           pool_size=10, max_overflow=64, pool_timeout=60)

    Session = scoped_session(sessionmaker())
    Session.configure(bind=engine)
    # ub.session is the scoped registry, not one Session: each thread (web thread, task
    # workers, scheduler) gets its own Session and connection. One Session shared between
    # threads interleaves their cursors (IndexError in load_user, spurious 401s under load).
    session = Session

    _healthcheck_app_db(app_db_path)

    if os.path.exists(app_db_path):
        from . import from_nextgen
        from_nextgen.free_table_names(app_db_path)
        Base.metadata.create_all(engine)
        migrate_Database(session)
        clean_database(session)
        session.remove()  # its open transaction would keep carry_over() waiting
        from_nextgen.carry_over(app_db_path)
        from_nextgen.carry_over_value_rules(app_db_path)
    else:
        Base.metadata.create_all(engine)
        create_admin_user(session)
        create_anonymous_user(session)


def _app_db_unreadable_reason(app_db_path: str):
    """Why app.db exists but this process cannot see it, or None.

    On an NFS /config with mismatched ID mapping the init script (root) finds
    app.db while the app user gets EACCES, so "not found, will be created" hid the
    real cause and SQLite then failed with "unable to open database file" (#1504).
    """
    folder = os.path.dirname(app_db_path) or "."
    uid, gid = os.getuid(), os.getgid()
    try:
        os.stat(app_db_path)
        return None
    except FileNotFoundError:
        pass
    except PermissionError:
        return ("app.db at {0} exists but user {1}:{2} may not open it, so CWA cannot start. "
                "Check that {3} is owned by PUID/PGID and readable inside the container; on NFS, "
                "check ID mapping (files showing as nobody) or keep /config on local disk.").format(
                    app_db_path, uid, gid, folder)
    except OSError:
        return None
    if not os.access(folder, os.W_OK | os.X_OK):
        return ("{0} is not writable by user {1}:{2}, so app.db cannot be created there. "
                "Check that it is owned by PUID/PGID; on NFS, check ID mapping or keep /config "
                "on local disk.").format(folder, uid, gid)
    return None


def _healthcheck_app_db(app_db_path: str) -> None:
    """Basic startup checks for app.db path, permissions, and integrity."""
    try:
        if not app_db_path:
            log.error("app.db path is empty; cannot validate settings database")
            return
        if os.path.isdir(app_db_path):
            log.error("app.db path points to a directory: %s", app_db_path)
            return
        if not os.path.exists(app_db_path):
            unreadable = _app_db_unreadable_reason(app_db_path)
            if unreadable:
                log.error(unreadable)
            else:
                log.warning("app.db not found at %s; it will be created on first run", app_db_path)
            return
        if not os.access(app_db_path, os.W_OK):
            log.error("app.db is not writable: %s", app_db_path)
        network_share_mode = os.environ.get("NETWORK_SHARE_MODE", "false").lower() in ("1", "true", "yes")
        if network_share_mode:
            log.info("Skipping PRAGMA quick_check for app.db due to NETWORK_SHARE_MODE=true")
            return
        try:
            with sqlite3.connect(app_db_path, timeout=5) as con:
                con.execute("PRAGMA quick_check;")
        except sqlite3.OperationalError as e:
            log.error("app.db integrity/lock check failed for %s: %s", app_db_path, e)
    except Exception as e:
        log.error("app.db healthcheck failed for %s: %s", app_db_path, e)

def password_change(user_credentials=None):
    if user_credentials:
        username, password = user_credentials.split(':', 1)
        user = session.query(User).filter(func.lower(User.name) == username.lower()).first()
        if user:
            if not password:
                print("Empty password is not allowed")
                sys.exit(4)
            try:
                from .helper import valid_password
                user.password = generate_password_hash(valid_password(password))
            except Exception:
                print("Password doesn't comply with password validation rules")
                sys.exit(4)
            if session_commit() == "":
                print("Password for user '{}' changed".format(username))
                sys.exit(0)
            else:
                print("Failed changing password")
                sys.exit(3)
        else:
            print("Username '{}' not valid, can't change password".format(username))
            sys.exit(3)


def get_new_session_instance():
    # One per background task. NullPool closes the connection with the session: a pooled one
    # stayed open for as long as the process ran, one more for every cover made.
    new_engine = create_engine('sqlite:///{0}'.format(app_DB_path), echo=False,
                               connect_args={'timeout': 30}, poolclass=NullPool)
    new_session = scoped_session(sessionmaker())
    new_session.configure(bind=new_engine)
    return new_session


def dispose():
    global session

    old_session = session
    session = None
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

def session_commit(success=None, _session=None):
    s = _session if _session else session
    try:
        s.commit()
        if success:
            log.info(success)
    except (exc.OperationalError, exc.InvalidRequestError) as e:
        s.rollback()
        log.error_or_exception(e)
    return ""
