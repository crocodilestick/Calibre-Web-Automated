# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Keeps the books a user may not see out of every query a request runs.

A user's restrictions (library, denied and allowed tags, denied and allowed column values, language)
used to apply only where a query added ``calibre_db.common_filters()``; a route that forgot
it showed the hidden books. ``attach()`` hooks the calibre session instead, so each ORM
SELECT that reads Books, lazy loads and subqueries included, gets the restrictions added.

Not filtered:

* admins, who may open every book by its id (lists still apply their own common_filters());
* code outside a request: ingest, tasks, scheduled jobs;
* the loopback-only /cwa-internal routes, which work for the server and not for a user;
* anything inside ``with whole_library():``. Needed where the question is about the library
  itself: "does any book still use this tag?", "was this book deleted?", "is this name taken?".
  An answer that leaves out hidden books there deletes data that is still in use.

Also not covered: queries that never touch Books (Data, link tables, raw SQL) and UPDATE or
DELETE statements. Archived books are not hidden here either: archiving is a view setting,
which stays in common_filters().
"""

from contextlib import contextmanager
from contextvars import ContextVar

from flask import current_app, g, has_request_context, request
from sqlalchemy import event, false
from sqlalchemy.orm import with_loader_criteria

from . import logger
from .cw_login import current_user

log = logger.create()

_whole = ContextVar("cwa_whole_library", default=False)
_CACHE = "_book_filter"  # on flask.g: (key, criterion) of the user last seen in this request
_BUILDING = "_book_filter_building"
_INTERNAL_BLUEPRINT = "cwa_internal"


@contextmanager
def whole_library():
    """Let the queries run inside the block see every book, whoever is asking.

    The query has to run inside the block; building it there is not enough. Never hand what
    was read to the user without checking it against common_filters(). Works as a decorator too.
    """
    token = _whole.set(True)
    try:
        yield
    finally:
        _whole.reset(token)


def _key(user, config):
    return (user.id, user.denied_tags, user.allowed_tags, user.denied_column_value,
            user.allowed_column_value, user.filter_language(), user.limited(),
            getattr(config, "config_restricted_column", None))


def hides_books(key):
    """Whether a key from _key() restricts anything at all, apart from other people's private libraries."""
    _id, denied, allowed, denied_values, allowed_values, language, limited, column = key
    return bool(limited or denied or allowed or language != "all" or (column and (denied_values or allowed_values)))


def current_restriction(build, get_config):
    """The criterion for the signed-in user, or None when nothing has to be filtered.

    Built once per request and rebuilt when the user or their restrictions change, since a
    device route can run a query before it knows who is asking. If it cannot be built, every
    book is hidden: a broken filter must not turn into an open library.
    """
    if _whole.get() or not has_request_context() or g.get(_BUILDING):
        return None
    if request.blueprint == _INTERNAL_BLUEPRINT or not hasattr(current_app, "login_manager"):
        return None
    setattr(g, _BUILDING, True)  # reading the user or building the filter may itself query
    try:
        user = current_user
        if user.role_admin():
            return None
        key = _key(user, get_config())
        cached = g.get(_CACHE)
        if cached is None or cached[0] != key:
            cached = (key, build(user) if hides_books(key) or private_libraries() else None)
            setattr(g, _CACHE, cached)
        return cached[1]
    except Exception as ex:
        log.error("Could not build the book restrictions, hiding all books: %s", ex)
        return false()
    finally:
        g.pop(_BUILDING, None)


def private_libraries():
    """Whether anybody keeps books to themselves (cps/libraries.py)."""
    from . import ub
    with ub.session.no_autoflush:
        return ub.session.query(ub.Library.id).filter(ub.Library.is_private == True).first() is not None  # noqa: E712


def attach(session_class, books, build, get_config):
    """Filter every ORM SELECT of ``session_class``; ``build(user)`` returns the criterion."""

    @event.listens_for(session_class, "do_orm_execute")
    def _restrict(state):
        # A refresh re-reads a row the session already holds: an editor whose change just hid
        # the book from them would get ObjectDeletedError. A flush has to see every linked
        # book, or deleting a tag leaves the links of hidden books behind.
        if not state.is_select or state.is_column_load or state.session._flushing:
            return
        criterion = current_restriction(build, get_config)
        if criterion is not None:
            # Lazy loads come through here themselves, so the option need not travel with the
            # loaded objects; if it did, it would follow them into whole_library() blocks.
            state.statement = state.statement.options(
                with_loader_criteria(books, criterion, include_aliases=True, propagate_to_loaders=False))
