# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Pair a reading device by QR code instead of typing a password on it.

1. The device asks for a pairing (``start``) and shows the code, with a QR code of the
   page that approves it.
2. The user, signed in to CWA on a phone or computer, opens that page and approves.
   CWA makes a sync password for the device, named after it (``approve``).
3. The device, polling with the token only it holds, receives the username and that
   password once (``poll``); the pairing is then gone.

Pairings live in app.db because the web workers share no memory. Only hashes of the
code and token are kept, and an unclaimed pairing expires after ``LIFETIME``.
"""

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from .. import logger, ub
from .models import SyncPairing, create_table
from .sync_password import add_sync_password, clean_name

log = logger.create()

LIFETIME = timedelta(minutes=10)
POLL_INTERVAL = 3  # seconds the device waits between polls
# No 0/O, 1/I/L: the code may be read off an e-ink screen and typed.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8  # 40 bits, shown as XXXX-XXXX
MAX_PENDING = 200  # all users together; a flood of starts cannot fill app.db
STARTS_PER_ADDRESS = 10  # per WINDOW
WRONG_CODES_PER_USER = 10  # per WINDOW
WINDOW = 600.0

_table_ready = False
_lock = threading.Lock()
_events = defaultdict(deque)


class PairingError(Exception):
    def __init__(self, code, message, status):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _ensure_table():
    global _table_ready
    if not _table_ready:
        create_table(SyncPairing.__table__, ub.session.get_bind())
        _table_ready = True


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)  # app.db keeps naive UTC


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalise_code(code):
    """'k7q4-mx2p', 'K7Q4 MX2P' and 'K7Q4MX2P' are the same code."""
    return "".join(ch for ch in str(code or "").upper() if ch in CODE_ALPHABET)


def format_code(code):
    return f"{code[:4]}-{code[4:]}"


def _count(key, limit):
    """Whether ``key`` has reached ``limit`` events in WINDOW; records one if not."""
    now = time.monotonic()
    with _lock:
        if len(_events) > 20000:
            _events.clear()
        q = _events[key]
        while q and now - q[0] > WINDOW:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(now)
        return False


def reset_pacing():
    with _lock:
        _events.clear()


def _purge():
    ub.session.query(SyncPairing).filter(SyncPairing.expires < _now()).delete()


def _commit():
    try:
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise


def start(device, device_id=None, address=None):
    """A new pairing: returns ``(code, poll_token, seconds until it expires)``."""
    _ensure_table()
    if _count(("start", address or ""), STARTS_PER_ADDRESS):
        raise PairingError("too_many_attempts", "Too many pairing requests; wait a few minutes", 429)
    _purge()
    if ub.session.query(SyncPairing).count() >= MAX_PENDING:
        _commit()
        raise PairingError("busy", "Too many devices are pairing right now; try again in a few minutes", 503)
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    token = secrets.token_urlsafe(32)
    ub.session.add(SyncPairing(code_hash=_hash(code), poll_hash=_hash(token),
                               device=clean_name(device) or "KOReader",
                               device_id=str(device_id)[:100] if device_id else None,
                               address=(address or "")[:64] or None,
                               created=_now(), expires=_now() + LIFETIME))
    _commit()
    return code, token, int(LIFETIME.total_seconds())


def _pending(user_id, code):
    _ensure_table()
    code = normalise_code(code)
    row = None
    if len(code) == CODE_LENGTH:
        row = (ub.session.query(SyncPairing)
               .filter(SyncPairing.code_hash == _hash(code), SyncPairing.status == "pending",
                       SyncPairing.expires >= _now()).first())
    if row is None:
        if _count(("code", user_id), WRONG_CODES_PER_USER):
            raise PairingError("too_many_attempts", "Too many wrong codes; wait a few minutes", 429)
        raise PairingError("not_found", "No device is waiting with that code. Codes last 10 minutes.", 404)
    return row


def describe(user_id, code):
    """What the approval page shows about the waiting device."""
    row = _pending(user_id, code)
    return {"code": format_code(normalise_code(code)), "device": row.device,
            "expires_in": max(0, int((row.expires - _now()).total_seconds()))}


def approve(user_id, code, name=None):
    """Make the device's sync password. Returns the new password row."""
    row = _pending(user_id, code)
    password_row, password = add_sync_password(user_id, clean_name(name) or row.device)
    row.user_id, row.password, row.status = user_id, password, "approved"
    row.expires = _now() + LIFETIME  # the device has the full time to fetch it
    _commit()
    return password_row


def refuse(user_id, code):
    row = _pending(user_id, code)
    row.status, row.user_id = "refused", user_id
    _commit()


def poll(token):
    """``("pending", None)``, ``("approved", {username, sync_password, device})`` once,
    or ``("gone", None)`` when refused, expired, already fetched or unknown."""
    _ensure_table()
    if not token or not isinstance(token, str) or len(token) > 200:
        return "gone", None
    row = ub.session.query(SyncPairing).filter(SyncPairing.poll_hash == _hash(token)).first()
    if row is None or row.expires < _now():
        return "gone", None
    if row.status == "pending":
        return "pending", None
    if row.status != "approved" or not row.password:
        ub.session.delete(row)
        _commit()
        return "gone", None
    user = ub.session.query(ub.User).filter(ub.User.id == row.user_id).first()
    result = {"username": user.name if user else None, "sync_password": row.password, "device": row.device}
    ub.session.delete(row)
    _commit()
    if user is None:
        return "gone", None
    return "approved", result
