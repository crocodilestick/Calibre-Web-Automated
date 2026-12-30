#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""
KOReader Sync Server Implementation for Calibre-Web-Automated

This module provides a sync server compatible with KOReader's sync functionality,
allowing users to sync their reading progress across devices.

Protocol Specification:
    - Authentication, either of:
        * x-auth-user / x-auth-key headers, as KOReader's built-in Progress sync sends
          them; the key is the MD5 of the user's sync password (see sync_password.py)
        * HTTP Basic Auth (RFC 7617) with the account password or the sync password
    - Endpoints:
        * POST /kosync/users/create - Refused: accounts are made in CWA
        * GET  /kosync/users/auth - Authenticate user
        * GET  /kosync/syncs/progress/<document> - Get reading progress
        * PUT  /kosync/syncs/progress - Update reading progress
        * GET  /kosync - Plugin download page

Security:
    - All API endpoints except users/create require authentication
    - Document identifiers validated to prevent injection attacks
    - Session management via SQLAlchemy with proper isolation
    - Rate limiting should be applied at reverse proxy level

Integration:
    - Syncs with Calibre library via BookFormatChecksum table
    - Updates ReadBook status based on reading percentage thresholds
    - Maintains KoboReadingState for compatibility with Kobo sync
    - Atomic commits ensure sync data integrity

Based on the reference implementation from koreader-sync-server
Reference: https://github.com/koreader/koreader-sync-server
"""

import base64
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Any

from ...services import SyncToken as SyncToken
from ...kobo import push_reading_state_to_hardcover

from flask import Blueprint, g, request, jsonify
from flask_babel import gettext as _
from sqlalchemy import func, desc
from sqlalchemy.exc import SQLAlchemyError

from ... import logger, ub, csrf, config, constants, passwords, services, usermanagement
from ..models import KOSyncProgress
from ..settings import is_koreader_sync_enabled
from .. import login_pacing, web_reader
from ..positions import xpointer_to_cfi
from ..sync_password import note_use, verify_sync_key, verify_sync_password

log = logger.create()

# Create the blueprint
kosync = Blueprint('kosync', __name__)

# Error codes matching KOReader sync server specification
ERROR_NO_STORAGE = 1000
ERROR_INTERNAL = 2000
ERROR_UNAUTHORIZED_USER = 2001
ERROR_USER_EXISTS = 2002
ERROR_INVALID_FIELDS = 2003
ERROR_DOCUMENT_FIELD_MISSING = 2004
ERROR_REGISTRATION_DISABLED = 2005
ERROR_TOO_MANY_ATTEMPTS = 2006

# Field names (constants for API contract)
PROGRESS_FIELD = "progress"
PERCENTAGE_FIELD = "percentage"
DEVICE_FIELD = "device"
DEVICE_ID_FIELD = "device_id"
TIMESTAMP_FIELD = "timestamp"

# Validation constants
MAX_DOCUMENT_LENGTH = 255  # Maximum document identifier length
MAX_PROGRESS_LENGTH = 255  # Maximum progress string length
MAX_DEVICE_LENGTH = 100    # Maximum device name length
MAX_DEVICE_ID_LENGTH = 100 # Maximum device ID length


def _require_kosync_enabled():
    if not is_koreader_sync_enabled():
        return create_sync_response({
            "error": ERROR_NO_STORAGE,
            "message": "KOReader sync is disabled"
        }, 503)
    return None


class KOSyncError(Exception):
    """Custom exception for KOSync protocol errors"""
    def __init__(self, error_code: int, message: str):
        self.error_code = error_code
        self.message = message
        super().__init__(message)


def is_valid_field(field: Any) -> bool:
    """
    Check if a field is valid (not None, not empty string).

    Args:
        field: Value to validate

    Returns:
        True if field is a non-empty string
    """
    return isinstance(field, str) and len(field) > 0


def is_valid_key_field(field: Any, max_length: int = MAX_DOCUMENT_LENGTH) -> bool:
    """
    Check if a field is valid as a database key.

    Key fields must be non-empty strings without colons (reserved for internal use)
    and within specified length limits.

    Args:
        field: Value to validate
        max_length: Maximum allowed length

    Returns:
        True if field is valid for use as a key
    """
    return is_valid_field(field) and ":" not in field and len(field) <= max_length


def _find_user(username: str) -> Optional[ub.User]:
    try:
        return ub.session.query(ub.User).filter(
            func.lower(ub.User.name) == username.lower()
        ).first()
    except SQLAlchemyError as e:
        log.error(f"Database error during user lookup: {e}")
        return None


def _header_text(value: str) -> str:
    """A header as the client meant it: WSGI decodes bytes as Latin-1, KOReader sends UTF-8."""
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def _authenticate_with_key() -> Optional[ub.User]:
    """The user named by KOReader's own x-auth-user / x-auth-key headers, if the key is right."""
    username = _header_text(request.headers.get("x-auth-user", ""))
    key = request.headers.get("x-auth-key", "")
    if not key or not is_valid_key_field(username, max_length=MAX_DEVICE_LENGTH):
        return None
    if login_pacing.blocked(request.remote_addr, username):
        raise KOSyncError(ERROR_TOO_MANY_ATTEMPTS, "Too many wrong passwords; wait a minute")
    user = _find_user(username)
    row = verify_sync_key(user.id, key) if user else None
    if row:
        g.kosync_password = row
        return user
    login_pacing.failed(request.remote_addr, username, key)
    log.debug(f"Invalid sync key for user: {username}")
    return None


def authenticate_user() -> Optional[ub.User]:
    """
    Authenticate the user by KOReader's x-auth headers, else HTTP Basic Authentication.

    The x-auth key is the MD5 of the user's sync password. Basic takes the account
    password or the sync password: 'Basic <base64(username:password)>'

    Security considerations:
        - Uses constant-time password comparison via passwords.matches
        - Case-insensitive username lookup for consistency with Calibre-Web
        - Validates credential format before database lookup

    Returns:
        User object if authentication succeeds, None otherwise

    The user becomes current_user for the rest of the request: book_filter hides books by it.
    """
    user = _identify_user()
    if user:
        g._login_user = user
    return user


def _identify_user() -> Optional[ub.User]:
    if config.config_allow_reverse_proxy_header_login:
        if user := usermanagement.load_user_from_reverse_proxy_header(request):
            return user

    if user := _authenticate_with_key():
        return user

    auth_header = request.headers.get('Authorization')

    if not auth_header or not auth_header.startswith('Basic '):
        log.debug("Missing or invalid Authorization header")
        return None

    try:
        # Extract and decode the base64 encoded credentials
        encoded_credentials = auth_header[6:]  # Remove 'Basic ' prefix
        decoded_credentials = base64.b64decode(encoded_credentials).decode('utf-8')

        # Split username and password (allow colons in password)
        if ':' not in decoded_credentials:
            log.debug("Invalid credential format (missing colon separator)")
            return None

        username, password = decoded_credentials.split(':', 1)

    except (ValueError, UnicodeDecodeError) as e:
        log.warning(f"Failed to decode credentials: {str(e)}")
        return None

    return check_credentials(username, password)


def check_credentials(username: str, password: str) -> Optional[ub.User]:
    """The user for a username and password, the account's or a sync password; else None.

    Wrong passwords are paced per address and username: raises KOSyncError while blocked.
    Sets ``g.kosync_password`` when a sync password matched.
    """
    # Validate field formats before database lookup
    if not is_valid_field(password) or not is_valid_key_field(username, max_length=MAX_DEVICE_LENGTH):
        log.debug(f"Invalid username or password format")
        return None

    if login_pacing.blocked(request.remote_addr, username):
        raise KOSyncError(ERROR_TOO_MANY_ATTEMPTS, "Too many wrong passwords; wait a minute")

    # Find user by username (case-insensitive for Calibre-Web compatibility)
    user = _find_user(username)
    if not user:
        login_pacing.failed(request.remote_addr, username, password)
        log.debug(f"User not found: {username}")
        return None

    # The sync password also works here, so accounts without a local password (OAuth) can sync
    row = verify_sync_password(user.id, password)
    if row:
        g.kosync_password = row
        return user

    # Check if LDAP authentication is enabled
    if config.config_login_type == constants.LOGIN_LDAP and services.ldap:
        # Try LDAP authentication
        login_result, error = services.ldap.bind_user(user.name, password)
        if login_result:
            log.info(f"authenticate_user: Successfully authenticated user via LDAP: {user.name}")
            return user

        # Log LDAP failure but continue to local check (fallback)
        # We use debug level here because failure is expected if the user is using a local password
        if error:
            log.debug(f"authenticate_user: LDAP authentication failed for {user.name} (attempting local fallback): {error}")

    # Verify password using constant-time comparison
    # Check if user has a local password set before attempting verification
    if user.password and passwords.matches(user, password):
        log.info(f"User authenticated successfully: {username}")
        return user

    login_pacing.failed(request.remote_addr, username, password)
    log.debug(f"Invalid password for user: {username}")
    return None


def create_sync_response(data: Dict[str, Any], status_code: int = 200) -> tuple:
    """
    Create a standardized JSON sync response.

    Args:
        data: Response payload dictionary
        status_code: HTTP status code (default: 200)

    Returns:
        Tuple of (response, status_code) for Flask
    """
    return jsonify(data), status_code


def handle_sync_error(error: KOSyncError) -> tuple:
    """
    Handle sync errors and return appropriate response.

    Args:
        error: KOSyncError with error code and message

    Returns:
        JSON error response: 401 for a failed login, 429 while pacing wrong
        passwords, else 400
    """
    log.error(f"KOSync Error {error.error_code}: {error.message}")
    status = {ERROR_UNAUTHORIZED_USER: 401, ERROR_TOO_MANY_ATTEMPTS: 429}.get(error.error_code, 400)
    resp = create_sync_response({
        "error": error.error_code,
        "message": error.message
    }, status)
    if status == 429:
        resp[0].headers["Retry-After"] = str(int(login_pacing.WINDOW))
    return resp


def _as_utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes that hold UTC wall time; make them aware."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _book_by_stored_checksum(document_checksum: str, version: str = None):
    """
    Lookup a book in the Calibre library by its partial MD5 checksum.

    Searches all stored checksums for the given checksum value, regardless of
    whether it came from library files or OPDS exports.

    Args:
        document_checksum: The partial MD5 checksum from KOReader
        version: Optional algorithm version to filter by (None = any version)

    Returns:
        Tuple of (book_id, book_format, book_title, book_path, version) or
        (None, None, None, None, None) if no match found

    Note:
        Uses parameterized queries to prevent SQL injection.
        Orders by created DESC (latest first), then version DESC.
    """
    from ... import calibre_db
    from ...db import BookFormatChecksum, Books

    try:
        query = calibre_db.session.query(
            BookFormatChecksum.book,
            BookFormatChecksum.format,
            BookFormatChecksum.version,
            Books.title,
            Books.path
        ).join(
            Books, BookFormatChecksum.book == Books.id
        ).filter(
            BookFormatChecksum.checksum == document_checksum
        ).filter(calibre_db.not_held())

        # Optionally filter by version
        if version is not None:
            query = query.filter(BookFormatChecksum.version == version)

        # Order by created DESC (latest first), then version DESC
        query = query.order_by(
            BookFormatChecksum.created.desc(),
            BookFormatChecksum.version.desc()
        )

        result = query.first()

        if result:
            book_id, book_format, checksum_version, book_title, book_path = result
            log.debug(f"Found book match: {book_title} (ID {book_id}, format {book_format}, checksum v{checksum_version})")
            return book_id, book_format, book_title, book_path, checksum_version

        # No match found
        log.debug(f"No book found for checksum: {document_checksum}")
        return None, None, None, None, None

    except SQLAlchemyError as e:
        log.error(f"Database error looking up book by checksum {document_checksum}: {e}")
        return None, None, None, None, None
    except Exception as e:
        log.error(f"Unexpected error looking up book by checksum {document_checksum}: {e}")
        return None, None, None, None, None


def get_book_by_checksum(document_checksum: str, version: str = None, by_filename: bool = True):
    """The book behind a fingerprint: a stored checksum, else a file linked earlier by its
    title and author (progress_syncing.document_links). Same tuple as the checksum lookup.

    ``by_filename=False`` skips trying the fingerprint as the hash of a file name, which goes
    through the whole library: for callers with many fingerprints."""
    found = _book_by_stored_checksum(document_checksum, version)
    if found[0] or version is not None:
        return found
    from ..document_links import linked_book
    from ..filename_match import link_from_filename
    # KOReader's "Filename" matching sends md5 of the file name instead of the file's.
    linked = linked_book(document_checksum) or (link_from_filename(document_checksum) if by_filename else None)
    if not linked:
        return found
    from ... import calibre_db
    from ...db import Books
    book_id, book_format = linked
    try:
        book = calibre_db.session.query(Books.title, Books.path).filter(Books.id == book_id).first()
    except SQLAlchemyError as e:
        log.error(f"Database error reading linked book {book_id}: {e}")
        return found
    if not book:
        return found
    log.debug(f"Found linked book: {book.title} (ID {book_id}) for {document_checksum}")
    return book_id, book_format, book.title, book.path, "metadata"


def enrich_response_with_book_info(response_data: Dict[str, Any], document_checksum: str) -> Dict[str, Any]:
    """
    Enrich a sync response with Calibre book information if the book is found.

    This adds Calibre-specific metadata to the response, allowing clients to
    display richer information about the synced document.

    Args:
        response_data: The response dictionary to enrich
        document_checksum: The document checksum to look up

    Returns:
        Tuple of (enriched_response_data, book_id, book_format, book_title, checksum_version)
    """
    book_id, book_format, book_title, book_path, checksum_version = get_book_by_checksum(document_checksum)

    if book_id:
        response_data["calibre_book_id"] = book_id
        response_data["calibre_book_title"] = book_title
        response_data["calibre_book_format"] = book_format
        response_data["calibre_checksum_version"] = checksum_version

    return response_data, book_id, book_format, book_title, checksum_version


def _mirror_to_read_column(book_id: int, finished: bool) -> None:
    """Keep a linked calibre read column in step with KOReader (#1469)."""
    from ... import helper
    helper.mirror_read_status_to_column(book_id, finished)


def _give_kobo_koreader_place(user_id: int, book_id: int, xpointer: str) -> None:
    """Put KOReader's place on the Kobo bookmark as a KEPUB span. Commits.

    update_book_read_status drops the Kobo's old span when the percentage moves;
    with only a percentage the Kobo opens the book at its first page and sends
    that page back on close. Read the xpointer against the library EPUB, as the
    web reader does, and hand the Kobo the same place.
    """
    try:
        if web_reader._kobo_mark(user_id, book_id) is None:
            return  # no Kobo reads this book: nothing to place
        path = web_reader.library_epub_path(book_id)
        cfi = xpointer_to_cfi(path, xpointer) if path else None
    except Exception as e:
        log.debug(f"KOSync: no CFI for book {book_id} at {xpointer}: {e}")
        return
    if cfi:
        web_reader._give_kobo_the_place(user_id, book_id, cfi)


# How far (in percent) the place of a finished book must move before it counts as read again.
_REOPEN_STEP = 1.0


def update_book_read_status(user, book_id: int, percentage: float) -> None:
    """
    Update the user's ReadBook status based on reading progress percentage.

    Status thresholds:
        - 0%: STATUS_UNREAD
        - 1-98%: STATUS_IN_PROGRESS
        - 99-100%: STATUS_FINISHED

    Behavior:
        - Creates ReadBook record if it doesn't exist
        - Increments times_started_reading when transitioning to IN_PROGRESS
        - Updates KoboBookmark progress_percent for Kobo sync compatibility
        - Handles status transitions gracefully

    Args:
        user_id: The ID of the user
        book_id: The ID of the book in the Calibre library
        percentage: Reading progress percentage (0.0 to 100.0)

    Raises:
        SQLAlchemyError: If database operation fails

    Note:
        Caller is responsible for committing the session.
    """
    # Determine the new read status based on percentage
    if percentage >= 99.0:
        new_status = ub.ReadBook.STATUS_FINISHED
    elif percentage > 0:
        new_status = ub.ReadBook.STATUS_IN_PROGRESS
    else:
        new_status = ub.ReadBook.STATUS_UNREAD

    user_id = user.id

    log.debug(f"update_book_read_status: user {user_id}, book {book_id}, "
              f"percentage {percentage:.2f}% -> status {new_status}")

    # Query for existing ReadBook record
    book_read = ub.session.query(ub.ReadBook).filter(
        ub.ReadBook.user_id == user_id,
        ub.ReadBook.book_id == book_id
    ).first()

    if book_read:
        # Update existing record
        old_status = book_read.read_status
        log.debug(f"Found existing ReadBook: old_status={old_status}, new_status={new_status}")

        # A finished book is read again only when the place moves: a reader pushing the
        # place it already had (Readest does, right after "Mark as finished") is not a re-read.
        if old_status == ub.ReadBook.STATUS_FINISHED and new_status == ub.ReadBook.STATUS_IN_PROGRESS:
            state = book_read.kobo_reading_state
            known = state.current_bookmark.progress_percent if state and state.current_bookmark else None
            if known is None or abs(known - percentage) < _REOPEN_STEP:
                new_status = old_status

        # Increment times_started_reading when transitioning to IN_PROGRESS
        if new_status == ub.ReadBook.STATUS_IN_PROGRESS and old_status != ub.ReadBook.STATUS_IN_PROGRESS:
            book_read.times_started_reading += 1
            book_read.last_time_started_reading = datetime.now(timezone.utc)
            log.info(f"User {user_id} started reading book {book_id} "
                    f"(times started: {book_read.times_started_reading})")

        # Update status if changed
        if old_status != new_status:
            book_read.read_status = new_status
            if ub.ReadBook.STATUS_FINISHED in (old_status, new_status):
                _mirror_to_read_column(book_id, new_status == ub.ReadBook.STATUS_FINISHED)
            log.info(f"User {user_id} book {book_id} status changed: "
                    f"{old_status} -> {new_status} (progress: {percentage:.1f}%)")
        else:
            log.debug(f"ReadBook status unchanged: {old_status}")

        # For a finished book this is the day it was finished (the year recap goes by it), so
        # opening it again must not move it.
        if ub.ReadBook.STATUS_FINISHED not in (old_status, new_status) or old_status != new_status:
            book_read.last_modified = datetime.now(timezone.utc)

        # Update KoboBookmark progress_percent if it exists
        if book_read.kobo_reading_state and book_read.kobo_reading_state.current_bookmark:
            mark = book_read.kobo_reading_state.current_bookmark
            if mark.progress_percent is None or abs(mark.progress_percent - percentage) >= 0.01:
                # The Kobo's span location named its own old place: drop it, so the
                # Kobo goes by the new percentage and nobody maps the stale span (#1520).
                mark.location_value = mark.location_type = mark.location_source = None
                mark.content_source_progress_percent = None
            mark.progress_percent = percentage
            mark.last_modified = datetime.now(timezone.utc)

    else:
        # Create new ReadBook record
        book_read = ub.ReadBook(
            user_id=user_id,
            book_id=book_id,
            read_status=new_status
        )

        # Set started reading fields for IN_PROGRESS books
        # Note: Following Kobo/CWA convention, times_started_reading only increments
        # when status is IN_PROGRESS. Books that jump straight to FINISHED (e.g.,
        # syncing at 100% without intermediate syncs) will have times_started_reading=0
        if new_status == ub.ReadBook.STATUS_IN_PROGRESS:
            book_read.times_started_reading = 1
            book_read.last_time_started_reading = datetime.now(timezone.utc)
            log.info(f"User {user_id} started reading book {book_id} (new entry)")

        # Create associated KoboReadingState
        book_read.kobo_reading_state = ub.kobo_state_for(user_id, book_id)
        mark = book_read.kobo_reading_state.current_bookmark
        mark.location_value = mark.location_type = mark.location_source = None
        mark.content_source_progress_percent = None
        mark.progress_percent = percentage

        ub.session.add(book_read)
        if new_status == ub.ReadBook.STATUS_FINISHED:
            _mirror_to_read_column(book_id, True)
        log.info(f"User {user_id} book {book_id} created with status {new_status} "
                f"(progress: {percentage:.1f}%)")

    # Merge the record (caller commits)
    ub.session.merge(book_read)


KOBO_DEVICE_ID = "cwa-kobo-sync"  # device_id KOSync answers with for a Kobo's place

# A Kobo bookmark written within this long of a KOSync save came from that save
# (update_book_read_status stamps it too), not from the Kobo.
_SAME_SAVE = timedelta(seconds=5)


def _stale_push_over_newer_kobo(user_id, book_id, record, progress, device_id) -> bool:
    """True when an app re-sends the exact position it last saved while the Kobo
    has saved a different place since (#1520).

    An unchanged position means the app has not moved; a real move backwards
    (a different position) is always accepted.
    """
    if not book_id or record is None or record.progress != progress:
        return False
    if (record.device_id or "") != (device_id or ""):
        return False
    state = (ub.session.query(ub.KoboReadingState)
             .filter(ub.KoboReadingState.user_id == user_id, ub.KoboReadingState.book_id == book_id)
             .first())
    mark = state.current_bookmark if state else None
    if mark is None or mark.progress_percent is None or mark.last_modified is None:
        return False
    if abs((mark.progress_percent or 0) - (record.percentage or 0)) < 0.01:
        return False
    return _as_utc(mark.last_modified) > _as_utc(record.timestamp) + _SAME_SAVE


def get_progress_record(user_id, document_checksum, book_id) -> KOSyncProgress:
    """
    Look up and return the KOSyncProgress record associated with a user and document identifier(s).

    Behavior:
        Returns only the most recently updated record for the given criteria.
        Should still work with a document_checksum when no book_id is provided, and vice versa.

    Args:
        user_id: The ID of the user
        book_id: The ID of the book in the Calibre library
        document_checksum: The checksum of the document sought
    """
    progress_record = ub.session.query(KOSyncProgress).filter(
        KOSyncProgress.user_id == user_id,
        KOSyncProgress.document.in_((book_id, document_checksum))
    ).order_by(
        desc(KOSyncProgress.timestamp)
    ).first()

    if not progress_record:
        log.debug(f"No progress record found for user: {user_id}, document_checksum: {document_checksum}, book_id: {book_id}")
    log.debug(f"Progress found: {progress_record}")
    return progress_record


################################################################################
# API Endpoints
################################################################################


@csrf.exempt
@kosync.route("/kosync/users/create", methods=["POST"])
def create_user():
    """
    Refuse registration (KOSync protocol). KOReader's login dialog has a Register button
    beside Login and shows this message; accounts are made in CWA.
    """
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    return create_sync_response({
        "error": ERROR_REGISTRATION_DISABLED,
        "message": _("Use Login, not Register. Your username and sync password are on the "
                     "KOReader sync page in CWA.")
    }, 402)


@csrf.exempt
@kosync.route("/kosync/users/auth", methods=["GET"])
@kosync.route("/users/auth", methods=["GET"], strict_slashes=False)
def auth_user():
    """
    Authenticate user endpoint (KOSync protocol).

    This endpoint verifies user credentials and is typically called once
    during KOReader sync setup to validate the connection.

    Returns:
        200: {"authorized": "OK"} if authentication succeeds
        401: {"error": 2001, "message": "Unauthorized"} if authentication fails

    Note:
        Rate limiting should be applied at reverse proxy level to prevent
        brute force attacks (suggested: 10 requests per minute per IP).
    """
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked

    try:
        user = authenticate_user()
    except KOSyncError as e:
        return handle_sync_error(e)
    if user:
        note_use(g.get("kosync_password"))
        return create_sync_response({"authorized": "OK"})
    else:
        return create_sync_response({
            "error": ERROR_UNAUTHORIZED_USER,
            "message": "Unauthorized"
        }, 401)

@csrf.exempt
@kosync.route("/kosync/syncs/progress/<document>", methods=["GET"])
@kosync.route("/syncs/progress/<document>", methods=["GET"], strict_slashes=False)
def get_progress(document: str):
    """
    Get reading progress for a document (KOSync protocol).

    Returns the latest progress for the specified document identifier,
    enriched with Calibre library metadata if the book is matched.

    Args:
        document: Document identifier (KOReader partial MD5 hash)

    Returns:
        200: Progress data with optional Calibre metadata
        400: Error response if validation fails
        401: Unauthorized if authentication fails

    Response format:
        {
            "document": "abc123...",
            "progress": "location string",
            "percentage": 0.4567,  # Decimal fraction (0.4567 = 45.67%)
            "device": "KOReader",
            "device_id": "device123",
            "timestamp": 1699564800,
            "calibre_book_id": 42,  # Optional: if matched
            "calibre_book_title": "Book Title",  # Optional
            "calibre_book_format": "EPUB",  # Optional
            "calibre_checksum_version": "koreader"  # Optional
        }

    Note:
        Percentage is returned as decimal (0.4567 = 45.67%) as expected by KOReader.
        Internally stored as percentage (0-100) in database.
    """
    endpoint = f"GET /kosync/syncs/progress/{document}"
    log.debug(endpoint)
    try:
        blocked = _require_kosync_enabled()
        if blocked:
            return blocked

        user = authenticate_user()
        if not user:
            raise KOSyncError(ERROR_UNAUTHORIZED_USER, "Unauthorized")

        if not is_valid_key_field(document):
            raise KOSyncError(ERROR_DOCUMENT_FIELD_MISSING, "Invalid document field")
        note_use(g.get("kosync_password"))

        # Create initial response with Calibre book information if available
        response_data, book_id, book_format, book_title, _ = enrich_response_with_book_info(
            {}, document
        )

        progress_record = get_progress_record(user.id, document, book_id)

        from ..web_reader import kosync_place_from_kobo, usable_by
        if book_id and (book_format or "").upper() == "EPUB":
            # The Kobo read on since this app's last save: hand over its place (#1520).
            # XPointers are computed against the library EPUB, so only an EPUB copy gets one.
            try:
                kobo = kosync_place_from_kobo(user.id, book_id, progress_record)
            except Exception as e:
                log.debug(endpoint + f" Kobo position not mapped: {e}")
                kobo = None
            if kobo:
                log.info(f"KOSync: offering the Kobo's {'exact ' if kobo['exact'] else ''}place in book "
                         f"{book_id} to user {user.id}")
                return create_sync_response({**response_data,
                    "document": document,
                    "progress": kobo["progress"],
                    "percentage": kobo["percentage"] / 100.0,
                    "device": "Kobo",
                    "device_id": KOBO_DEVICE_ID,
                    "timestamp": int(kobo["at"].timestamp()),
                })

        if not progress_record:
            return create_sync_response({})

        if not usable_by(progress_record, book_format):
            log.debug(endpoint + f" Web reader position withheld from a {book_format or 'unknown'} file")
            return create_sync_response({})

        # KOReader expects percentage as a decimal fraction (0.9411 = 94.11%)
        # We store it as percentage (0-100), so convert back to decimal (0-1)
        percentage_decimal = progress_record.percentage / 100.0

        response_updates = {
            "document": document,
            "progress": progress_record.progress,
            "percentage": percentage_decimal,
            "device": progress_record.device,
            "timestamp": int(_as_utc(progress_record.timestamp).timestamp())
        }
        # An app that never sent a device_id gets no device_id key back, not null
        if progress_record.device_id is not None:
            response_updates["device_id"] = progress_record.device_id

        response_data = {**response_data, **response_updates}

        log.debug(endpoint + f" Response: {response_data}")

        return create_sync_response(response_data)

    except KOSyncError as e:
        return handle_sync_error(e)
    except SQLAlchemyError as e:
        log.error(f"get_progress: Database error: {str(e)}")
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Database error"))
    except Exception as e:
        log.error(f"get_progress: Unexpected error: {str(e)}")
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Internal server error"))


@csrf.exempt
@kosync.route("/kosync/syncs/progress", methods=["PUT"])
@kosync.route("/syncs/progress", methods=["PUT"], strict_slashes=False)
def update_progress():
    """
    Update reading progress for a document (KOSync protocol).

    This endpoint receives progress updates from KOReader devices and:
        1. Validates and stores the sync data in kosync_progress table
        2. Attempts to match the document to a Calibre library book
        3. Updates ReadBook status if a match is found

    The commit strategy ensures sync data is always persisted, even if
    ReadBook updates fail (preventing sync data loss).

    Request body:
        {
            "document": "abc123...",  # Required: Document identifier
            "progress": "location",   # Required: Current reading position
            "percentage": 0.4567,     # Required: Progress as decimal (0-1)
            "device": "KOReader",     # Required: Device name
            "device_id": "device123"  # Optional: Device identifier
        }

    Returns:
        200: Success with document and timestamp
        400: Validation error
        401: Unauthorized
        500: Internal error

    Response format:
        {
            "document": "abc123...",
            "timestamp": 1699564800,
            "calibre_book_id": 42,  # Optional: if matched
            "calibre_book_title": "Book Title",  # Optional
            "calibre_book_format": "EPUB",  # Optional
            "calibre_checksum_version": "koreader"  # Optional
        }

    Note:
        Percentage is converted from decimal (0.9411 = 94.11%) to percentage (94.11).
    """
    endpoint = f"PUT /kosync/syncs/progress/<document> with: {request.get_json()}"
    log.debug(endpoint)
    try:
        blocked = _require_kosync_enabled()
        if blocked:
            return blocked

        user = authenticate_user()
        if not user:
            raise KOSyncError(ERROR_UNAUTHORIZED_USER, "Unauthorized")

        data = request.get_json()
        if not data:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid request data")

        # Extract and validate required fields
        document = data.get("document")
        if not is_valid_key_field(document):
            raise KOSyncError(ERROR_DOCUMENT_FIELD_MISSING, "Invalid document field")

        progress = data.get("progress")
        percentage = data.get("percentage")
        device = data.get("device")
        device_id = data.get("device_id")

        # Validate required fields
        if not progress or percentage is None or not device:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Missing required fields")

        # Validate field lengths
        if not is_valid_field(progress) or len(progress) > MAX_PROGRESS_LENGTH:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid progress field")
        if not is_valid_field(device) or len(device) > MAX_DEVICE_LENGTH:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid device field")
        if device_id and len(device_id) > MAX_DEVICE_ID_LENGTH:
            raise KOSyncError(ERROR_INVALID_FIELDS, "Invalid device_id field")

        # KOReader sends percentage as a decimal fraction (0.9411 = 94.11%)
        # Convert to actual percentage (0-100 range)
        try:
            percentage_float = float(percentage)
            if percentage_float <= 1.0:
                percentage_float *= 100.0
            if not 0 <= percentage_float <= 100:  # NaN too
                raise ValueError("Percentage out of range")
        except (ValueError, TypeError) as e:
            raise KOSyncError(ERROR_INVALID_FIELDS, f"Invalid percentage value: {e}")

        timestamp = datetime.now(timezone.utc)
        note_use(g.get("kosync_password"), device, device_id)

        response_data = {
            "document": document,
            "timestamp": int(timestamp.timestamp())
        }

        # Enrich response with Calibre book information if available
        response_data, book_id, book_format, book_title, _ = enrich_response_with_book_info(
            response_data, document
        )

        # An unknown file: find the book from the title and author the app sent, if it did
        if not book_id and data.get("metadata"):
            from ..document_links import link_from_metadata
            if link_from_metadata(document, data.get("metadata")):
                response_data, book_id, book_format, book_title, _ = enrich_response_with_book_info(
                    response_data, document
                )

        # Check if progress record exists
        progress_record = get_progress_record(user.id, document, book_id)

        if _stale_push_over_newer_kobo(user.id, book_id, progress_record, progress, device_id):
            # The app is re-sending the place it already had (KOReader pushes on close
            # and on suspend) while the Kobo has read on since. Saving it would move the
            # Kobo, the read status and Hardcover back (#1520). Acknowledge, change nothing.
            log.info(f"Kept newer Kobo progress for user {user.id}, book {book_id}: "
                     f"{device} re-sent an unchanged position")
            response_data["timestamp"] = int(_as_utc(progress_record.timestamp).timestamp())
            return create_sync_response(response_data)

        # Prefer the book_id as the identifier (if we have it) to ensure that all documents associated with the same
        # Calibre book share the same progress record even if they have different checksums.
        document = str(book_id) if book_id else document

        if progress_record:
            # Update existing record. A record kept under a fingerprint moves to the
            # book once the book is known, so every reader finds it.
            if book_id:
                progress_record.document = str(book_id)
            progress_record.progress = progress
            progress_record.percentage = percentage_float
            progress_record.device = device
            progress_record.device_id = device_id
            progress_record.timestamp = timestamp
            log.debug(f"Updated kosync progress for user {user.id}, document {document}")
        else:
            # Create new record
            progress_record = KOSyncProgress(
                user_id=user.id,
                document=document,
                progress=progress,
                percentage=percentage_float,
                device=device,
                device_id=device_id,
                timestamp=timestamp
            )
            ub.session.add(progress_record)
            log.debug(f"Created kosync progress for user {user.id}, document {document}")

        # CRITICAL: Always commit kosync_progress first before attempting ReadBook updates
        # This ensures sync location is persisted even if ReadBook update fails
        try:
            ub.session.commit()
            log.info(f"Saved kosync progress: user={user.id}, document={document}, "
                    f"progress={percentage_float:.2f}%")
        except SQLAlchemyError as e:
            log.error(f"Failed to commit kosync_progress: {e}")
            ub.session.rollback()
            raise KOSyncError(ERROR_INTERNAL, "Failed to save sync progress")

        # Update user's ReadBook status if we matched a book
        # This is done AFTER kosync_progress is committed, so sync location is always safe
        if book_id:
            try:
                update_book_read_status(user, book_id, percentage_float)
                ub.session.commit()
                log.info(f"Updated ReadBook status: user={user.id}, book={book_id} "
                        f"({book_title}), status based on {percentage_float:.1f}%")
                if (book_format or "").upper() == "EPUB":
                    _give_kobo_koreader_place(user.id, book_id, progress)

                # Push to Hardcover
                from ... import calibre_db
                book = calibre_db.get_book(book_id)

                if user is not None:
                    log.debug(f"Going to sync book {book_id} to Hardcover.")
                    push_reading_state_to_hardcover(user, book, int(percentage_float))
                else:
                    log.debug(f"Book {book_id} not syncing to Hardcover, no matched user.")

            except SQLAlchemyError as e:
                log.error(f"Failed to update ReadBook status for book {book_id}: {e}")
                # Rollback only affects the failed ReadBook update
                # kosync_progress was already committed and is safe
                ub.session.rollback()
            except Exception as e:
                log.error(f"Unexpected error updating ReadBook status for book {book_id}: {e}")
                ub.session.rollback()

        log.debug(endpoint + f" Response: {response_data}")

        return create_sync_response(response_data)

    except KOSyncError as e:
        return handle_sync_error(e)
    except SQLAlchemyError as e:
        log.error(f"update_progress: Database error: {str(e)}")
        ub.session.rollback()
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Database error"))
    except Exception as e:
        log.error(f"update_progress: Unexpected error: {str(e)}")
        ub.session.rollback()
        return handle_sync_error(KOSyncError(ERROR_INTERNAL, "Internal server error"))


################################################################################
# Error Handlers
################################################################################

@kosync.errorhandler(400)
def handle_bad_request(error):
    """Handle HTTP 400 Bad Request errors"""
    return create_sync_response({
        "error": ERROR_INVALID_FIELDS,
        "message": "Bad request"
    }, 400)


@kosync.errorhandler(401)
def handle_unauthorized(error):
    """Handle HTTP 401 Unauthorized errors"""
    return create_sync_response({
        "error": ERROR_UNAUTHORIZED_USER,
        "message": "Unauthorized"
    }, 401)


@kosync.errorhandler(500)
def handle_internal_error(error):
    """Handle HTTP 500 Internal Server errors"""
    log.error(f"Internal server error: {error}")
    return create_sync_response({
        "error": ERROR_INTERNAL,
        "message": "Internal server error"
    }, 500)

# KOReader's exporter (Nextcloud Notes target) posts highlights here; its routes live on this blueprint.
from . import notes, statistics_dav  # noqa: E402,F401
