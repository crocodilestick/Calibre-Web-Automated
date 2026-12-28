# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Filter button of the book lists: /books, /search and /browse/<kind>/<id>/books take
?filter=<magic shelf rules as JSON>, so a filter and the shelf saved from it find the same books."""

import json

from flask import abort, jsonify, request
from sqlalchemy.sql.expression import false, true

from . import api_v1, api_error
from .. import calibre_db, config, magic_shelf
from ..cw_login import current_user
from ..libraries import follows_library
from ..string_helper import strip_whitespaces
from ..usermanagement import login_required_if_no_ano

FILTER_MAX = 8000


def is_filtered():
    return bool(request.args.get("filter"))


def list_filter():
    """The condition ?filter= stands for: true() without one. A rule about something that is gone,
    such as a deleted shelf, matches no book, so the reader sees the filter and can take it off."""
    text = request.args.get("filter")
    if not text:
        return true()
    try:
        rules = json.loads(text) if len(text) <= FILTER_MAX else None
        usable = magic_shelf.well_formed(rules)
    except (ValueError, RecursionError):
        usable = False
    if not usable:
        abort(400, "filter must be magic shelf rules")
    calibre_db.create_functions()
    try:
        return magic_shelf.build_strict_filter(rules, current_user.id)
    except magic_shelf.UnusableRule:
        return false()


@api_v1.route("/books/values")
@login_required_if_no_ano
@follows_library
def book_values():
    """What a field holds in a book list, for the choices of the Filter panel.

    ?field= and ?q= as in /magic-shelves/values, and the same answer. The list is ?search=words,
    ?kind=&id= for a browse page, or every book, narrowed by ?filter=.
    """
    from .browse import KINDS, books_of
    from .shelves import field_values
    where = [list_filter()]
    words = strip_whitespaces(request.args.get("search") or "")
    kind = request.args.get("kind")
    if words:
        where.append(calibre_db.search_filter(words, config))
    elif kind:
        if kind not in KINDS:
            return api_error("invalid_parameter", "Unknown browse kind", 400)
        where.append(books_of(kind, request.args.get("id") or ""))
    result = field_values(request.args.get("field") or "", request.args.get("q"), *where, archived=bool(words))
    if result is None:
        return api_error("invalid_field", "This field has no list of values", 400)
    return jsonify(result)
