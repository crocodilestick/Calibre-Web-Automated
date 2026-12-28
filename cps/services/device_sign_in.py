# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The limit on failed sign-ins of devices (the OPDS catalog and Kobo sync).

A device sends its password or key with every request, and asks for many covers at once. So
only failures count here: counting every request until one of them had finished signing in
answered the fourth cover of a page with 429 "Too Many Requests".
"""

import threading

from flask import abort
from limits import parse

from .. import limiter, logger

log = logger.create()

_LIMIT = parse("3/minute")
_locks = [threading.Lock() for _ in range(64)]


def one_at_a_time(name):
    """Held while a password is checked, so parallel guesses can't all start before the first
    failure counts."""
    return _locks[hash(name) % len(_locks)]


def _enabled():
    return limiter is not None and limiter.enabled


def stop_guessing(kind, name):
    """Answer 429 if this account or address has failed too often in the last minute."""
    if not _enabled():
        return
    try:
        allowed = limiter.limiter.test(_LIMIT, "device-sign-in", kind, name)
    except Exception as e:
        log.error("Connection error to limiter backend: %s", e)
        allowed = False
    if not allowed:
        abort(429)


def failed(kind, name):
    _tell(kind, name, "hit")


def succeeded(kind, name):
    _tell(kind, name, "clear")


def _tell(kind, name, what):
    if not _enabled():
        return
    try:
        getattr(limiter.limiter, what)(_LIMIT, "device-sign-in", kind, name)
    except Exception as e:
        log.error("Connection error to limiter backend: %s", e)
