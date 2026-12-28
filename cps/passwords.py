# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Checking an account's password.

Accounts moved in from another book server (cps/migration) bring its bcrypt hash, which
werkzeug can't check: it raises ValueError. The first right password replaces such a hash with
one of CWA's own.
"""

import bcrypt
from werkzeug.security import check_password_hash, generate_password_hash

from . import logger, ub

log = logger.create()


def matches(user, password):
    """Whether this is the account's password."""
    stored = str(user.password or "")
    if not stored.startswith(("$2a$", "$2b$", "$2y$")):
        return check_password_hash(stored, password)
    try:
        # bcrypt only ever looks at 72 bytes, and its library refuses more.
        if not bcrypt.checkpw(password.encode("utf-8")[:72], stored.encode("ascii")):
            return False
    except ValueError as ex:
        log.error("The stored password of '%s' is damaged: %s", user.name, ex)
        return False
    try:
        user.password = generate_password_hash(password)
        ub.session.commit()
    except Exception as ex:     # the password is right all the same
        ub.session.rollback()
        log.warning("Could not store the password of '%s' again: %s", user.name, ex)
    return True
