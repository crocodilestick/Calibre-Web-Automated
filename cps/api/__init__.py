# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# The blueprint layout, auth gate, Origin check and JSON error format are adapted from
# Calibre-Web NextGen (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""Versioned JSON API (/api/v1) for frontends and other clients.

Every route uses the CalibreDB filters and user roles that OPDS, Kobo sync and the readers use
too, so a user can see and do the same things through each of them.

Many comments here name the view of the classic interface (4.x) that a route replaced, such as
web.show_book or admin.delete_user. Those views are gone; release v4.0.8 has them.
"""

import os
import traceback
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request, g
from werkzeug.exceptions import HTTPException

from .. import logger, config
from ..cw_login import current_user
from ..usermanagement import load_user_from_reverse_proxy_header

log = logger.create()

api_v1 = Blueprint("api_v1", __name__, url_prefix="/api/v1")

# Endpoints reachable without a session. auth_me answers the anonymous case itself.
_PUBLIC_ENDPOINTS = {
    "api_v1.health",
    "api_v1.auth_csrf",
    "api_v1.auth_login",
    "api_v1.auth_me",
    "api_v1.auth_logout",
    "api_v1.auth_config",
    "api_v1.auth_notices",
}

# What the first setup page needs while there is no library yet; all of it is for admins.
_SETUP_ENDPOINTS = {
    "api_v1.library_setup",
    "api_v1.library_setup_save",
    # A damaged metadata.db leaves the server without a library until it is rebuilt.
    "api_v1.maintenance_restore_calibre_db",
    "api_v1.admin_pathchooser",
    "api_v1.admin_gdrive_status",
    "api_v1.admin_gdrive_update",
    "api_v1.admin_gdrive_watch",
    "api_v1.admin_gdrive_revoke",
}

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


def api_error(code, message, status):
    """The one error shape every /api/v1 route returns."""
    return jsonify({"error": {"code": code, "message": message}}), status


MAX_PER_PAGE = 200


def paging():
    """(page, per_page) from ?page=&per_page=, clamped; per_page defaults to the admin's setting."""
    page = request.args.get("page", 1, type=int) or 1
    per_page = request.args.get("per_page", config.config_books_per_page, type=int) or config.config_books_per_page
    return max(page, 1), min(max(per_page, 1), MAX_PER_PAGE)


def _parse_trusted_origins(raw):
    return tuple(o.strip() for o in (raw or "").split(",") if o.strip())


# For a reverse proxy that rewrites Host without sending X-Forwarded-Host, e.g.
# CWA_TRUSTED_ORIGINS=https://books.example.com. Not needed for normal deployments.
_EXTRA_TRUSTED_ORIGINS = _parse_trusted_origins(os.environ.get("CWA_TRUSTED_ORIGINS"))


def _origin_key(value):
    """(scheme, host) of `value`, or None when it names no usable origin.

    Structured comparison keeps `books.example.com.evil.test` and userinfo tricks
    (`http://books.example.com@evil.test`) from matching. Ports are ignored on purpose:
    proxies commonly strip them from X-Forwarded-Host.
    """
    try:
        parts = urlsplit(value)
        parts.port  # raises on a malformed port
    except ValueError:
        return None
    if not parts.scheme or not parts.hostname:
        return None
    return parts.scheme.lower(), parts.hostname.lower()


@api_v1.before_request
def _require_api_auth():
    """Answer unauthenticated calls with JSON 401 instead of a redirect to the login page.

    Mirrors usermanagement.login_required_if_no_ano: reverse-proxy header login, then
    anonymous browsing, then the session.
    """
    if request.endpoint in _PUBLIC_ENDPOINTS:
        return None
    if config.config_allow_reverse_proxy_header_login:
        user = load_user_from_reverse_proxy_header(request)
        if user:
            g.flask_httpauth_user = user
            return None
        g.flask_httpauth_user = None
    if config.config_anonbrowse == 1:
        return None
    if current_user.is_authenticated:
        return None
    return api_error("unauthorized", "Authentication required", 401)


@api_v1.before_request
def _reject_cross_site_mutation():
    """Refuse a state-changing request whose stated Origin/Referer is another site.

    The CSRF token is enforced by the global CSRFProtect; this is a second layer
    because WTF_CSRF_SSL_STRICT is off. Requests without Origin/Referer (curl, native
    clients) carry no ambient browser credentials and pass. Registered after the auth
    gate so an unauthenticated call still gets 401 and the check can't be used to
    probe which origins are trusted.
    """
    if request.method in _SAFE_METHODS:
        return None
    stated = request.headers.get("Origin") or request.headers.get("Referer")
    if not stated:
        return None
    stated_key = _origin_key(stated)
    if stated_key is not None:
        expected_key = _origin_key(request.host_url)
        if (stated_key == expected_key
                # TLS terminated before the trusted proxy hop
                or (stated_key[0] == "https" and expected_key == ("http", stated_key[1]))
                or any(stated_key == _origin_key(extra) for extra in _EXTRA_TRUSTED_ORIGINS)):
            return None
    log.warning("Rejected cross-site %s %.128s (stated origin %.128r, expected %.128r). "
                "Check TRUSTED_PROXY_COUNT, or set CWA_TRUSTED_ORIGINS if your proxy rewrites Host.",
                request.method, request.path, stated, request.host_url)
    return api_error("cross_site_request", "Cross-site request rejected", 403)


@api_v1.before_request
def _require_library():
    if request.endpoint in _PUBLIC_ENDPOINTS:
        return None
    if not config.db_configured and request.endpoint not in _SETUP_ENDPOINTS:
        return api_error("library_not_configured", "The Calibre library is not configured", 503)
    return None


@api_v1.after_request
def _private_responses(response):
    # Every answer depends on who is asking; never let a shared cache keep one.
    response.headers.setdefault("Cache-Control", "private, no-store")
    response.vary.add("Cookie")
    return response


try:
    from flask_wtf.csrf import CSRFError
except ImportError:  # flask_wtf is optional, see cps/__init__.py
    CSRFError = None


@api_v1.errorhandler(HTTPException)
def _handle_http_exception(exc):
    # A missing token is still bad_request. An expired one is what a long-open tab sends.
    if CSRFError is not None and isinstance(exc, CSRFError) and "expired" in (exc.description or "").lower():
        return api_error("csrf_failed", exc.description or exc.name, 400)
    return api_error(exc.name.lower().replace(" ", "_"), exc.description, exc.code)


if CSRFError is not None:
    # init_errorhandler() registers error_http for code 400 on the app, which Flask checks
    # before blueprint HTTPException handlers. Registering CSRFError directly wins that lookup.
    api_v1.register_error_handler(CSRFError, _handle_http_exception)


@api_v1.errorhandler(Exception)
def _handle_exception(exc):
    log.error("Unhandled exception in api_v1: %s", traceback.format_exc())
    return api_error("internal_server_error", "An unexpected error occurred", 500)


@api_v1.route("/health")
def health():
    return jsonify({"status": "ok", "api": "v1"})


@api_v1.route("/<path:_unknown>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def not_found(_unknown):
    # Without this, an unknown /api/v1 path falls through to the classic UI's
    # catch-all routes (e.g. /<data>/<sort_param>) and answers with HTML.
    return api_error("not_found", "No such API endpoint", 404)


# Route modules attach their views to api_v1 on import.
from . import auth     # noqa: E402,F401
from . import books    # noqa: E402,F401
from . import list_filter  # noqa: E402,F401
from . import browse   # noqa: E402,F401
from . import search   # noqa: E402,F401
from . import shelves  # noqa: E402,F401
from . import actions  # noqa: E402,F401
from . import edit     # noqa: E402,F401
from . import admin    # noqa: E402,F401
from . import profile  # noqa: E402,F401
from . import cwa      # noqa: E402,F401
from . import metadata  # noqa: E402,F401
from . import metadata_repair  # noqa: E402,F401
from . import metadata_refresh  # noqa: E402,F401
from . import lists    # noqa: E402,F401
from . import bulk     # noqa: E402,F401
from . import bulk_edit  # noqa: E402,F401
from . import table    # noqa: E402,F401
from . import merge    # noqa: E402,F401
from . import maintenance  # noqa: E402,F401
from . import hardcover  # noqa: E402,F401
from . import download_sources  # noqa: E402,F401
from . import koreader  # noqa: E402,F401
from . import avatars  # noqa: E402,F401
from . import admin_helpers  # noqa: E402,F401
from . import reader   # noqa: E402,F401
from . import reader_highlights  # noqa: E402,F401
from . import reader_reviews  # noqa: E402,F401
from . import metadata_manager  # noqa: E402,F401
from . import metadata_rules  # noqa: E402,F401
from . import calibre_setup  # noqa: E402,F401
from . import calibre_plugins  # noqa: E402,F401
from . import community_providers  # noqa: E402,F401
from . import recap    # noqa: E402,F401
from . import reading_stats    # noqa: E402,F401
from . import originals  # noqa: E402,F401
from . import move_in  # noqa: E402,F401
from . import library_merge  # noqa: E402,F401
from . import libraries  # noqa: E402,F401
from . import review   # noqa: E402,F401
from . import library_setup  # noqa: E402,F401
from . import upcoming  # noqa: E402,F401
from . import series_news  # noqa: E402,F401
from . import web_stories  # noqa: E402,F401
from . import notifications  # noqa: E402,F401
