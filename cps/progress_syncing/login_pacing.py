# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Slow down password guessing on /kosync.

Reading apps send their credentials with every request, so a device holding an old
password repeats the same wrong one all day. That must not lock anyone out. What
guessing looks like is many *different* wrong passwords: so only distinct wrong
secrets are counted, per client address and account, and per client address overall.
Past the limit, that client gets 429 for the account until the window has passed,
right password or not. Other addresses, and so the user's other devices, are unaffected.

Kept in memory: a restart clears it, which is fine for a rate limit.
"""

import hashlib
import threading
import time
from collections import defaultdict, deque

WINDOW = 60.0           # seconds
PER_ACCOUNT = 10        # distinct wrong secrets per address and account per window
PER_ADDRESS = 30        # distinct wrong (account, secret) pairs per address per window
_MAX_KEYS = 20000

_lock = threading.Lock()
_failures = defaultdict(deque)  # key -> deque[(time, fingerprint)]


def _fp(*parts):
    return hashlib.sha256("\0".join(parts).encode("utf-8", "replace")).hexdigest()[:16]


def _distinct(key, now):
    q = _failures.get(key)
    if not q:
        return 0
    while q and now - q[0][0] > WINDOW:
        q.popleft()
    if not q:
        _failures.pop(key, None)
        return 0
    return len({fp for __, fp in q})


def blocked(address, username):
    """Whether this address must wait before trying this account again."""
    now = time.monotonic()
    account = (address or "", (username or "").casefold())
    with _lock:
        return (_distinct(("a",) + account, now) >= PER_ACCOUNT
                or _distinct(("i", address or ""), now) >= PER_ADDRESS)


def failed(address, username, secret):
    """Count a wrong secret for this address and account."""
    now = time.monotonic()
    user = (username or "").casefold()
    with _lock:
        if len(_failures) > _MAX_KEYS:
            _failures.clear()
        _failures[("a", address or "", user)].append((now, _fp(secret or "")))
        _failures[("i", address or "")].append((now, _fp(user, secret or "")))


def reset():
    with _lock:
        _failures.clear()
