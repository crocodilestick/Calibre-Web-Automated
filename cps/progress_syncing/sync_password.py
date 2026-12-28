# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Sync passwords: generated passwords for KOReader-compatible reading apps, one per device.

KOReader's built-in Progress sync logs in with ``x-auth-user`` and ``x-auth-key``, the
MD5 of the typed password. Account passwords are stored as salted hashes, so CWA cannot
check that MD5 against them. A sync password is random and made by CWA, so its MD5 can be
kept (hashed once more, so a copy of app.db does not hold a usable key) and compared. It
is accepted on /kosync only.

Each password is a ``KOSyncAppPassword`` row with a name the user chose ("Kobo Clara",
"Phone"), so one device can be revoked without signing the others out. The row also
remembers when it was last used and which app used it.

Before per-device passwords, a user had one, stored as a RemoteAuthToken of type
``TOKEN_TYPE``. It is moved to a row named "Sync password" the first time it is needed.
"""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from .. import logger, ub
from .koreader_statistics import forget_device
from .models import KOSyncAppPassword, create_table

log = logger.create()

TOKEN_TYPE = 2  # the old single password: 0 = remote login, 1 = Kobo
# Lowercase letters that are hard to mix up: the password is typed on e-reader keyboards,
# where digits and symbols are on a second page.
ALPHABET = "abcdefghjkmnpqrstuvwxyz"
LENGTH = 16  # 72 bits
MAX_NAME = 60
LEGACY_NAME = "Sync password"
_TOUCH_EVERY = timedelta(minutes=1)

_MD5 = re.compile(r"[0-9a-f]{32}")
_table_ready = False


def _ensure_table():
    global _table_ready
    if not _table_ready:
        create_table(KOSyncAppPassword.__table__, ub.session.get_bind())
        _table_ready = True


def _stored_form(key_md5):
    return hashlib.sha256(key_md5.encode("ascii")).hexdigest()


def _legacy(user_id):
    return ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.user_id == user_id,
                                                       ub.RemoteAuthToken.token_type == TOKEN_TYPE)


def _rows(user_id):
    """The user's passwords, moving an old single password over first."""
    _ensure_table()
    legacy = _legacy(user_id).all()
    if legacy:
        try:
            for token in legacy:
                ub.session.add(KOSyncAppPassword(user_id=user_id, name=LEGACY_NAME, key_hash=token.auth_token,
                                                 created=datetime.now(timezone.utc)))
                ub.session.delete(token)
            ub.session.commit()
        except Exception as e:
            ub.session.rollback()
            log.warning("Could not move the old sync password of user %s: %s", user_id, e)
    return ub.session.query(KOSyncAppPassword).filter(KOSyncAppPassword.user_id == user_id)


def clean_name(name):
    name = " ".join(str(name or "").split())[:MAX_NAME]
    return name


def list_sync_passwords(user_id):
    return _rows(user_id).order_by(KOSyncAppPassword.created).all()


def has_sync_password(user_id):
    return _rows(user_id).first() is not None


def add_sync_password(user_id, name):
    """Make a new named password; returns (row, password). The password is not kept. Commits."""
    password = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
    _ensure_table()
    row = KOSyncAppPassword(user_id=user_id, name=clean_name(name) or "Reading device",
                            key_hash=_stored_form(hashlib.md5(password.encode("ascii")).hexdigest()),  # nosec - protocol
                            created=datetime.now(timezone.utc))
    try:
        ub.session.add(row)
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise
    return row, password


def rename_sync_password(user_id, password_id, name):
    """Commits. Returns the row, or None when it isn't the user's."""
    row = _rows(user_id).filter(KOSyncAppPassword.id == password_id).first()
    if row is None:
        return None
    row.name = clean_name(name) or row.name
    try:
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise
    return row


def revoke_sync_password(user_id, password_id):
    """Commits. Returns whether a password was removed."""
    removed = _rows(user_id).filter(KOSyncAppPassword.id == password_id).delete()
    try:
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise
    if removed:
        # The id can be given to the user's next device, which must not get this one's file.
        forget_device(user_id, password_id)
    return bool(removed)


def create_sync_password(user_id):
    """The one-password flow: replace all of the user's passwords with one. Commits."""
    delete_sync_password(user_id)
    return add_sync_password(user_id, LEGACY_NAME)[1]


def delete_sync_password(user_id):
    """Remove every sync password of the user. Commits."""
    try:
        ids = [row.id for row in _rows(user_id)]
        _rows(user_id).delete()
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise
    for password_id in ids:
        forget_device(user_id, password_id)


def verify_sync_key(user_id, key_md5):
    """The password row whose MD5 is ``key_md5`` (KOReader's x-auth-key), else None."""
    key_md5 = (key_md5 or "").strip().lower()
    if not _MD5.fullmatch(key_md5):
        return None
    want = _stored_form(key_md5)
    match = None
    for row in _rows(user_id).all():
        if hmac.compare_digest(row.key_hash, want):
            match = row
    return match


def verify_sync_password(user_id, password):
    return verify_sync_key(user_id, hashlib.md5(password.encode("utf-8")).hexdigest())  # nosec - protocol


def note_use(row, device=None, device_id=None):
    """Remember that a password was just used, and by which app. Commits; never raises."""
    if row is None:
        return
    now = datetime.now(timezone.utc)
    last = row.last_used.replace(tzinfo=timezone.utc) if row.last_used and row.last_used.tzinfo is None \
        else row.last_used
    device = clean_name(device)[:100] or None
    device_id = (str(device_id)[:100] if device_id else None)
    if last and now - last < _TOUCH_EVERY and (device is None or device == row.last_device):
        return
    try:
        row.last_used = now
        if device:
            row.last_device = device
            row.last_device_id = device_id
        ub.session.commit()
    except Exception as e:
        ub.session.rollback()
        log.debug("Could not note use of a sync password: %s", e)
