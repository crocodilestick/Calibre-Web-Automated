#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""
Database Models and Setup for Progress Syncing

Handles database tables for progress syncing functionality:
- book_format_checksums: Stores checksums for book formats (KOReader sync)
- kosync_progress: Stores reading progress from KOSync protocol
"""

from datetime import datetime, timezone
import time
from sqlalchemy import (Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, TIMESTAMP,
                        UniqueConstraint, text)

from .. import logger
from ..db import Base as CalibreBase  # For metadata.db tables (books)
from ..ub import Base as AppBase  # For app.db tables (users)

log = logger.create()


def _execute_sql_with_retry(conn, sql, is_sqlalchemy, retries=5, base_delay=0.25):
    last_error = None
    for attempt in range(retries):
        try:
            if is_sqlalchemy:
                conn.execute(text("PRAGMA busy_timeout=5000"))
                return conn.execute(text(sql))
            conn.execute("PRAGMA busy_timeout=5000")
            return conn.execute(sql)
        except Exception as e:
            last_error = e
            if "database is locked" in str(e).lower() and attempt < retries - 1:
                if attempt == 0:
                    log.warning(
                        "Database is locked while initializing KOReader sync tables. "
                        "Retrying with busy_timeout; this can happen during startup/backfill or other writers. "
                        "To stop KOReader checksum backfill, disable it in CWA Settings and restart the container."
                    )
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
    if last_error:
        raise last_error
    return None


def check_cascade_delete_on_fk(conn, table_name, expected_cascades, db_name=None):
    """
    Check if foreign keys on a table have ON DELETE CASCADE.

    Args:
        conn: SQLAlchemy connection object or sqlite3 connection
        table_name: Name of the table to check
        expected_cascades: Dict mapping column name to expected foreign key table
                          e.g., {'book': 'books', 'user_id': 'user'}

    Returns:
        bool: True if all foreign keys have CASCADE, False otherwise
    """
    try:
        # Detect connection type
        is_sqlalchemy = hasattr(conn, 'execute') and hasattr(conn.execute.__self__, 'dialect')

        def execute_sql(sql):
            if is_sqlalchemy:
                return conn.execute(text(sql))
            else:
                return conn.execute(sql)

        db_prefix = f"{db_name}." if db_name else ""

        # Check if table exists
        result = execute_sql(
            f"SELECT name FROM {db_prefix}sqlite_master WHERE type='table' AND name='{table_name}'"
        )
        if not result.fetchone():
            return True  # Table doesn't exist, no migration needed

        # Get foreign key info
        pragma_prefix = f"{db_name}." if db_name else ""
        fk_info = execute_sql(f"PRAGMA {pragma_prefix}foreign_key_list({table_name})").fetchall()

        if not fk_info:
            return True  # No foreign keys defined

        # Check each foreign key for CASCADE
        for fk in fk_info:
            # PRAGMA foreign_key_list returns: (id, seq, table, from, to, on_update, on_delete, match)
            from_column = fk[3]  # Column in this table
            to_table = fk[2]     # Referenced table
            on_delete = fk[6]    # ON DELETE action

            # Check if this is an expected foreign key
            if from_column in expected_cascades:
                expected_table = expected_cascades[from_column]
                if to_table == expected_table and on_delete != 'CASCADE':
                    log.debug(f"Table {table_name}.{from_column} FK to {to_table} missing CASCADE (has: {on_delete})")
                    return False

        return True

    except Exception as e:
        log.error(f"Error checking CASCADE on {table_name}: {e}")
        return True  # Assume OK to avoid breaking startup


def ensure_calibre_db_tables(conn):
    """
    Ensure progress syncing tables for metadata.db (Calibre library) exist.

    Creates or validates tables that reference books in the Calibre library:
    - book_format_checksums: Stores checksums for book formats

    Args:
        conn: SQLAlchemy connection object or sqlite3 connection for metadata.db

    Note:
        This function is designed to be safe for production - it will log warnings
        for schema mismatches rather than automatically modifying tables to prevent
        data loss. Manual migration is required for schema changes.
    """
    ensure_checksum_table(conn)


def ensure_app_db_tables(conn):
    """
    Ensure progress syncing tables for app.db (Flask/user database) exist.

    Creates or validates tables that reference users:
    - kosync_progress: Stores reading progress from KOSync protocol

    Args:
        conn: SQLAlchemy connection object or sqlite3 connection for app.db

    Note:
        This function is designed to be safe for production - it will log warnings
        for schema mismatches rather than automatically modifying tables to prevent
        data loss. Manual migration is required for schema changes.
    """
    ensure_kosync_progress_table(conn)


def ensure_checksum_table(conn):
    """
    Ensure the book_format_checksums table exists with the correct schema.

    This function is called during database initialization to create the checksum
    table if it doesn't exist. If the table exists with a different schema, a
    warning is logged and the table is left as-is to allow for proper migration.
    If the schema matches but the foreign key is missing ON DELETE CASCADE,
    the table is rebuilt in-place to add CASCADE and orphan rows are dropped.

    Args:
        conn: SQLAlchemy connection object or sqlite3 connection
    """
    try:
        # Detect connection type - SQLAlchemy uses text() wrapper, sqlite3 uses raw strings
        is_sqlalchemy = hasattr(conn, 'execute') and hasattr(conn.execute.__self__, 'dialect')

        def execute_sql(sql):
            """Execute SQL with retries on database locks."""
            return _execute_sql_with_retry(conn, sql, is_sqlalchemy)

        # Check if 'calibre' database is attached (Calibre-Web architecture)
        is_calibre_attached = False
        try:
            db_list = execute_sql("PRAGMA database_list").fetchall()
            # Row format: (seq, name, file)
            is_calibre_attached = any(str(row[1]) == 'calibre' for row in db_list)
        except Exception:
            is_calibre_attached = False

        table_prefix = "calibre." if is_calibre_attached else ""
        table_name = f"{table_prefix}book_format_checksums"
        master_table = f"{table_prefix}sqlite_master"

        # Check if table exists
        result = execute_sql(f"SELECT name FROM {master_table} WHERE type='table' AND name='book_format_checksums'")
        table_exists = result.fetchone() is not None

        if table_exists:
            # Check if table has the expected schema
            pragma_result = execute_sql(f"PRAGMA {table_prefix}table_info(book_format_checksums)")
            columns = [row[1] for row in pragma_result.fetchall()]

            expected_columns = {'id', 'book', 'format', 'checksum', 'version', 'created'}
            actual_columns = set(columns)

            # If schema doesn't match, log warning and skip (requires migration)
            if actual_columns != expected_columns:
                missing = expected_columns - actual_columns
                extra = actual_columns - expected_columns
                log.warning(
                    f"book_format_checksums table schema mismatch. "
                    f"Expected columns: {expected_columns}. "
                    f"Missing: {missing}. Extra: {extra}. "
                    f"Migration required."
                )
                return  # Skip creation, table exists but needs migration

            # Check if foreign keys have CASCADE DELETE
            cascade_db_name = "calibre" if is_calibre_attached else None
            has_cascade = check_cascade_delete_on_fk(
                conn,
                "book_format_checksums",
                {'book': 'books'},
                db_name=cascade_db_name,
            )
            if not has_cascade:
                log.warning(
                    "book_format_checksums table missing ON DELETE CASCADE. "
                    "Attempting in-place migration to add CASCADE..."
                )
                try:
                    temp_table = f"{table_prefix}book_format_checksums_new"
                    books_table = f"{table_prefix}books"

                    execute_sql(f"DROP TABLE IF EXISTS {temp_table}")
                    execute_sql(f"""
                        CREATE TABLE {temp_table} (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            book INTEGER NOT NULL,
                            format TEXT NOT NULL COLLATE NOCASE,
                            checksum TEXT NOT NULL,
                            version TEXT NOT NULL DEFAULT 'koreader',
                            created TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            FOREIGN KEY (book) REFERENCES books(id) ON DELETE CASCADE
                        )
                    """)
                    execute_sql(f"""
                        INSERT INTO {temp_table} (id, book, format, checksum, version, created)
                        SELECT bfc.id, bfc.book, bfc.format, bfc.checksum, bfc.version, bfc.created
                        FROM {table_name} AS bfc
                        WHERE EXISTS (
                            SELECT 1 FROM {books_table} AS b WHERE b.id = bfc.book
                        )
                    """)
                    execute_sql(f"DROP TABLE {table_name}")
                    execute_sql(f"ALTER TABLE {temp_table} RENAME TO book_format_checksums")
                    execute_sql(f"CREATE INDEX {table_prefix}idx_checksum ON book_format_checksums(checksum)")
                    execute_sql(f"CREATE INDEX {table_prefix}idx_checksum_version ON book_format_checksums(checksum, version)")
                    execute_sql(f"CREATE INDEX {table_prefix}idx_book_format ON book_format_checksums(book, format)")
                    execute_sql(f"CREATE INDEX {table_prefix}idx_created ON book_format_checksums(created)")
                    conn.commit()
                    log.info("Migrated book_format_checksums to add ON DELETE CASCADE")
                except Exception as migration_error:
                    log.error(f"Failed to migrate book_format_checksums for CASCADE: {migration_error}")
                    table_exists = True

        if not table_exists:
            # Create table for book format checksums
            execute_sql(f"""
                CREATE TABLE {table_name} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book INTEGER NOT NULL,
                    format TEXT NOT NULL COLLATE NOCASE,
                    checksum TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT 'koreader',
                    created TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (book) REFERENCES books(id) ON DELETE CASCADE
                )
            """)
            execute_sql(f"CREATE INDEX {table_prefix}idx_checksum ON book_format_checksums(checksum)")
            execute_sql(f"CREATE INDEX {table_prefix}idx_checksum_version ON book_format_checksums(checksum, version)")
            execute_sql(f"CREATE INDEX {table_prefix}idx_book_format ON book_format_checksums(book, format)")
            execute_sql(f"CREATE INDEX {table_prefix}idx_created ON book_format_checksums(created)")
            conn.commit()
            log.info(f"Created {table_name} table with indexes")

    except Exception as e:
        log.error(f"Could not create book_format_checksums table: {e}")
        if "database is locked" in str(e).lower():
            log.warning(
                "metadata.db is locked while creating KOReader checksum tables. "
                "If KOReader sync is enabled, startup checksum backfill may be running (or another writer holds the lock). "
                "To stop KOReader checksum backfill, disable it in CWA Settings and restart the container."
            )
        import traceback
        log.error(traceback.format_exc())


def ensure_kosync_progress_table(conn):
    """
    Ensure the kosync_progress table exists with the correct schema.

    This function is called during database initialization to create the KOSync
    progress table if it doesn't exist. If the table exists with a different schema,
    a warning is logged and the table is left as-is to allow for proper migration.
    If the schema matches but the foreign key is missing ON DELETE CASCADE,
    the table is rebuilt in-place to add CASCADE and orphan rows are dropped.

    Args:
        conn: SQLAlchemy connection object or sqlite3 connection
    """
    try:
        # Detect connection type - SQLAlchemy uses text() wrapper, sqlite3 uses raw strings
        is_sqlalchemy = hasattr(conn, 'execute') and hasattr(conn.execute.__self__, 'dialect')

        def execute_sql(sql):
            """Execute SQL with retries on database locks."""
            return _execute_sql_with_retry(conn, sql, is_sqlalchemy)

        # Check if table exists
        result = execute_sql("SELECT name FROM sqlite_master WHERE type='table' AND name='kosync_progress'")
        table_exists = result.fetchone() is not None

        if table_exists:
            # Check if table has the expected schema
            pragma_result = execute_sql("PRAGMA table_info(kosync_progress)")
            columns = [row[1] for row in pragma_result.fetchall()]

            expected_columns = {'id', 'user_id', 'document', 'progress', 'percentage', 'device', 'device_id', 'timestamp'}
            actual_columns = set(columns)

            # If schema doesn't match, log warning and skip (requires migration)
            if actual_columns != expected_columns:
                missing = expected_columns - actual_columns
                extra = actual_columns - expected_columns
                log.warning(
                    f"kosync_progress table schema mismatch. "
                    f"Expected columns: {expected_columns}. "
                    f"Missing: {missing}. Extra: {extra}. "
                    f"Migration required."
                )
                return  # Skip creation, table exists but needs migration

            # Check if foreign keys have CASCADE DELETE
            has_cascade = check_cascade_delete_on_fk(conn, "kosync_progress", {'user_id': 'user'})
            if not has_cascade:
                log.warning(
                    "kosync_progress table missing ON DELETE CASCADE. "
                    "Attempting in-place migration to add CASCADE..."
                )
                try:
                    execute_sql("DROP TABLE IF EXISTS kosync_progress_new")
                    execute_sql("""
                        CREATE TABLE kosync_progress_new (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            user_id INTEGER NOT NULL,
                            document TEXT NOT NULL,
                            progress TEXT NOT NULL,
                            percentage REAL NOT NULL,
                            device TEXT NOT NULL,
                            device_id TEXT,
                            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            FOREIGN KEY (user_id) REFERENCES user(id) ON DELETE CASCADE
                        )
                    """)
                    execute_sql("""
                        INSERT INTO kosync_progress_new (id, user_id, document, progress, percentage, device, device_id, timestamp)
                        SELECT kp.id, kp.user_id, kp.document, kp.progress, kp.percentage, kp.device, kp.device_id, kp.timestamp
                        FROM kosync_progress AS kp
                        WHERE EXISTS (
                            SELECT 1 FROM user AS u WHERE u.id = kp.user_id
                        )
                    """)
                    execute_sql("DROP TABLE kosync_progress")
                    execute_sql("ALTER TABLE kosync_progress_new RENAME TO kosync_progress")
                    execute_sql("CREATE INDEX idx_kosync_user_document ON kosync_progress(user_id, document)")
                    execute_sql("CREATE INDEX idx_kosync_document ON kosync_progress(document)")
                    conn.commit()
                    log.info("Migrated kosync_progress to add ON DELETE CASCADE")
                except Exception as migration_error:
                    log.error(f"Failed to migrate kosync_progress for CASCADE: {migration_error}")
                    table_exists = True

        if not table_exists:
            # Create table for KOSync reading progress
            execute_sql("""
                CREATE TABLE kosync_progress (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    document TEXT NOT NULL,
                    progress TEXT NOT NULL,
                    percentage REAL NOT NULL,
                    device TEXT NOT NULL,
                    device_id TEXT,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES user(id) ON DELETE CASCADE
                )
            """)
            execute_sql("CREATE INDEX idx_kosync_user_document ON kosync_progress(user_id, document)")
            execute_sql("CREATE INDEX idx_kosync_document ON kosync_progress(document)")
            conn.commit()
            log.info("Created kosync_progress table with indexes")

    except Exception as e:
        log.error(f"Could not create kosync_progress table: {e}")
        if "database is locked" in str(e).lower():
            log.warning(
                "app.db is locked while creating KOReader progress tables. "
                "A restart may be required if another writer is holding a lock."
            )
        import traceback
        log.error(traceback.format_exc())


class BookFormatChecksum(CalibreBase):
    """
    Stores partial MD5 checksums for book formats to support KOReader sync.

    This table maps book formats to their partial MD5 checksums, which are used
    by KOReader devices to identify documents for reading progress synchronization.
    Each book format (EPUB, PDF, etc.) gets its own checksum since different formats
    are distinct files.

    Checksum History:
    - Maintains a complete history of checksums as files are modified through
      metadata enforcement, EPUB fixing, format conversion, OPDS embedding, etc.
    - All checksums are kept in the database to support sync with any file version
      that may exist on user devices
    - The 'created' timestamp indicates when each checksum was generated
    - Use ORDER BY created DESC to get the most recent checksum
    - No distinction between 'library' and 'opds' checksums - all are stored together

    Version field allows for algorithm updates and checksum regeneration if bugs
    are found or improvements are made. Current version: 'koreader' (KOReader partialMD5).
    """
    __tablename__ = 'book_format_checksums'

    id = Column(Integer, primary_key=True, autoincrement=True)
    book = Column(Integer, ForeignKey('books.id', ondelete='CASCADE'), nullable=False)
    format = Column(String(collation='NOCASE'), nullable=False)
    checksum = Column(String(32), nullable=False)  # MD5 hex digest is always 32 chars
    version = Column(String, nullable=False, default='koreader')  # Algorithm version identifier
    created = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))

    def __init__(self, book, format, checksum, version='koreader'):
        super().__init__()
        self.book = book
        self.format = format
        self.checksum = checksum
        self.version = version
        # Set created timestamp if not already set (for standalone instantiation in tests)
        if not hasattr(self, 'created') or self.created is None:
            self.created = datetime.now(timezone.utc)

    def __repr__(self):
        return f"<BookFormatChecksum(book={self.book}, format={self.format}, checksum={self.checksum}, version={self.version})>"


class KOSyncProgress(AppBase):
    """
    Stores KOReader sync progress data for reading position synchronization.

    This table maintains reading progress for documents synced via the KOSync protocol,
    which is used by KOReader e-reader devices. Each record represents a user's
    reading position for a specific document.

    Fields:
        user_id: Foreign key to the user who owns this progress record
        document: Document identifier (typically a checksum or file path)
        progress: Raw progress value (string representation, format varies)
        percentage: Normalized percentage (0-100) of reading progress
        device: Device name that last synced this progress
        device_id: Unique identifier for the device
        timestamp: Last update time for this progress record
    """
    __tablename__ = 'kosync_progress'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    document = Column(String, nullable=False)
    progress = Column(String, nullable=False)
    percentage = Column(Float, nullable=False)
    device = Column(String, nullable=False)
    device_id = Column(String)
    timestamp = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc),
                       onupdate=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f'<KOSyncProgress user={self.user_id} doc={self.document}>'


class KOSyncDocumentLink(AppBase):
    """A file fingerprint CWA has no checksum for, tied to a library book by its title and author.

    KOSync apps (KOReader 2026.05+, Readest) can send the book's title, authors and
    filename with a progress update. When the fingerprint matches no stored checksum,
    the book found from that metadata is remembered here, so later GETs and PUTs for
    the same file need no metadata. Kept in app.db so a read-only library still works.
    """
    __tablename__ = 'kosync_document_link'

    id = Column(Integer, primary_key=True)
    document = Column(String, nullable=False, unique=True)
    book_id = Column(Integer, nullable=False, index=True)
    book_format = Column(String)
    created = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f'<KOSyncDocumentLink doc={self.document} book={self.book_id}>'


class KOSyncAppPassword(AppBase):
    """One sync password per reading device, named by the user and revocable on its own.

    ``key_hash`` is sha256 of the MD5 KOReader sends as x-auth-key, so a copy of app.db
    holds no usable key. ``last_device`` is the name the app sent with its last sync.
    """
    __tablename__ = 'kosync_app_password'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    name = Column(String, nullable=False)
    key_hash = Column(String, nullable=False, unique=True)
    created = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))
    last_used = Column(TIMESTAMP)
    last_device = Column(String)
    last_device_id = Column(String)

    def __repr__(self):
        return f'<KOSyncAppPassword user={self.user_id} name={self.name!r}>'


class SyncPairing(AppBase):
    """A reading device waiting to be paired by QR code (progress_syncing.pairing).

    The device holds the poll token; the user types or scans the code while signed in.
    Only hashes of both are kept. On approval the new sync password is kept here until
    the device fetches it once, then the row is deleted. Rows expire after 10 minutes.
    """
    __tablename__ = 'sync_pairing'

    id = Column(Integer, primary_key=True)
    code_hash = Column(String, nullable=False, unique=True)
    poll_hash = Column(String, nullable=False, unique=True)
    device = Column(String, nullable=False, default='')
    device_id = Column(String)
    address = Column(String)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'))
    password = Column(String)  # set on approval, cleared when the device fetches it
    status = Column(String, nullable=False, default='pending')  # pending | approved | refused
    created = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))
    expires = Column(TIMESTAMP, nullable=False, index=True)

    def __repr__(self):
        return f'<SyncPairing {self.status} device={self.device!r}>'


class ReadingSession(AppBase):
    """One sitting with a book: who, which book, when and for how long.

    ``source`` is web, readest, koreader or kobo. ``key`` is the source's own id for the
    sitting, so a report sent twice, or a longer one for the same sitting, changes the row
    it made before. A Kobo only says how many minutes its total grew since the last sync, so
    its rows know the day and not the hour (``timed`` is False).
    """
    __tablename__ = 'reading_session'
    __table_args__ = (UniqueConstraint('user_id', 'source', 'key', name='uq_reading_session_key'),
                      Index('ix_reading_session_user_started', 'user_id', 'started'))

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    # None for a book the device has and the library doesn't: its hours still count.
    book_id = Column(Integer, index=True)
    source = Column(String, nullable=False)
    key = Column(String, nullable=False)
    started = Column(DateTime, nullable=False)  # naive UTC, like the rest of app.db
    ended = Column(DateTime, nullable=False)
    seconds = Column(Integer, nullable=False, default=0)
    timed = Column(Boolean, nullable=False, default=True)
    start_percent = Column(Float)
    end_percent = Column(Float)

    def __repr__(self):
        return f'<ReadingSession user={self.user_id} book={self.book_id} {self.source} {self.seconds}s>'


class ReaderAnnotation(AppBase):
    """A highlight, note or bookmark made in a reading app, kept for two-way sync.

    Positions are EPUB CFIs, the scheme foliate-js uses in the web reader and in apps
    built on it (Readest), so the same selection gives the same CFI everywhere.
    A delete keeps the row with ``deleted`` set, so other devices learn of it.
    """
    __tablename__ = 'reader_annotation'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    book_id = Column(Integer, nullable=False, index=True)
    kind = Column(String, nullable=False, default='highlight')  # highlight | bookmark
    cfi = Column(String, nullable=False)
    text = Column(Text, nullable=False, default='')
    note = Column(Text, nullable=False, default='')
    color = Column(String, nullable=False, default='')
    style = Column(String, nullable=False, default='')
    chapter = Column(String, nullable=False, default='')
    device = Column(String, nullable=False, default='')
    # Highlights from a Kobo carry no CFI: source 'kobo', the Kobo's own id, and where in
    # the book they are (0-100) for ordering. The sync APIs list only those with a CFI.
    # Highlights from KOReader's exporter have no place at all: source 'koreader_export', and
    # the note they came in as source_id (progress_syncing.highlights). Their book_id is
    # NO_BOOK while no library book matches. On any other row source_id is the id a Kobo was
    # given for it.
    source = Column(String, nullable=False, default='')
    source_id = Column(String, index=True)
    position = Column(Float)
    # A Kobo highlight as the Kobo sent it (JSON), handed back when the Kobo asks for the
    # book's annotations: firmware deletes uploaded highlights the answer leaves out.
    # For KOReader's exporter: the note's title and category, and the page and time it gave.
    # On any other row: its place in the KEPUB, and which file that is for (kobo_highlights).
    device_data = Column(Text)
    # KOReader's start and end XPointers, kept so KOReader devices can place a highlight
    # without the EPUB being parsed on every sync, and so highlights in chapters the CFI
    # conversion cannot map exactly still sync between KOReader devices (cfi stays '').
    pos0 = Column(String)
    pos1 = Column(String)
    # A highlight made in the web reader on another file of the book than the one CFIs refer
    # to (its AZW3 when the library also has an EPUB, or no EPUB at all): that file's format
    # and the CFI there. cfi stays '', since other apps would place it wrongly.
    format = Column(String, nullable=False, default='')
    format_cfi = Column(String)
    # The app's own id for the annotation: a retried create (offline queue) finds it.
    client_id = Column(String, index=True)
    created = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc))
    updated = Column(TIMESTAMP, default=lambda: datetime.now(timezone.utc), index=True)
    deleted = Column(TIMESTAMP)

    def __repr__(self):
        return f'<ReaderAnnotation user={self.user_id} book={self.book_id} kind={self.kind}>'


class KoboUnknownAnnotation(AppBase):
    """A Kobo's highlight in a book CWA doesn't have: one from another server, or one deleted
    here. The Kobo deletes every highlight CWA doesn't hand back, so CWA keeps it as it came
    (kobo_highlights.keep_unknown). It moves to reader_annotation once the book is here."""
    __tablename__ = 'kobo_unknown_annotation'

    user_id = Column(Integer, ForeignKey('user.id', ondelete='CASCADE'), primary_key=True)
    content_id = Column(String, primary_key=True)  # the book's uuid, as the Kobo gives it
    annotation_id = Column(String, primary_key=True)
    device_data = Column(Text, nullable=False)

    def __repr__(self):
        return f'<KoboUnknownAnnotation user={self.user_id} content={self.content_id}>'


KOBO_SOURCE = 'kobo'
EXPORT_SOURCE = 'koreader_export'
# Highlights another device owns and sends again: reading apps and the web reader leave them alone.
READ_ONLY_SOURCES = (KOBO_SOURCE, EXPORT_SOURCE)
NO_BOOK = 0
_reader_annotation_ready = False


def create_table(table, bind) -> None:
    """Create the table unless it is there. Several requests, in several web workers, can need
    a new table first at the same moment; the ones that lose that race find it made."""
    from sqlalchemy.exc import OperationalError
    try:
        table.create(bind=bind, checkfirst=True)
    except OperationalError as e:
        if "already exists" not in str(e):
            raise


def ensure_reader_annotation_table(bind) -> None:
    """Create reader_annotation, or add the columns later versions gave it."""
    global _reader_annotation_ready
    if _reader_annotation_ready:
        return
    from sqlalchemy import inspect
    from sqlalchemy.exc import OperationalError
    create_table(ReaderAnnotation.__table__, bind)
    create_table(KoboUnknownAnnotation.__table__, bind)
    have = {c['name'] for c in inspect(bind).get_columns('reader_annotation')}
    added = (("source", "VARCHAR NOT NULL DEFAULT ''"), ("source_id", "VARCHAR"), ("position", "FLOAT"),
             ("device_data", "TEXT"), ("pos0", "VARCHAR"), ("pos1", "VARCHAR"), ("client_id", "VARCHAR"),
             ("format", "VARCHAR NOT NULL DEFAULT ''"), ("format_cfi", "VARCHAR"))
    try:
        with bind.begin() as conn:
            for name, ddl in added:
                if name not in have:
                    conn.execute(text(f"ALTER TABLE reader_annotation ADD COLUMN {name} {ddl}"))
            if "source_id" not in have:
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_reader_annotation_source_id "
                                  "ON reader_annotation (source_id)"))
            if "client_id" not in have:
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_reader_annotation_client_id "
                                  "ON reader_annotation (client_id)"))
    except OperationalError as e:
        # Another web worker added them all while this one waited for the database.
        if "duplicate column" not in str(e):
            raise
    from .old_notes import move_old_notes
    move_old_notes(bind)
    _reader_annotation_ready = True
