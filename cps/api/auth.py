# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Endpoint shapes follow Calibre-Web NextGen's /api/v1/auth
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""Session login for API clients: CSRF token, login, logout, current user, login options.

The rules mirror web.login_post: the same rate limits, "disable standard login" switch,
LDAP bind with local fallback when the directory is unreachable, LDAP auto-creation,
and CWA login activity logging.
"""

import json
from datetime import datetime

from flask import current_app, get_flashed_messages, jsonify, request, session as flask_session, url_for
from flask_limiter import RateLimitExceeded
from sqlalchemy.sql.expression import func
from werkzeug.routing import BuildError

from . import api_v1, api_error
from .serializers import serialize_user
from .. import config, constants, libraries, limiter, logger, passwords, services, spa, ub
from ..cw_login import current_user, login_user, logout_user
from ..string_helper import strip_whitespaces

try:
    from flask_wtf.csrf import generate_csrf
except ImportError:
    generate_csrf = None

log = logger.create()


def _request_data():
    return request.get_json(silent=True) or request.form.to_dict() or {}


def _username(data):
    value = data.get("username")
    if not isinstance(value, str):
        return ""
    return strip_whitespaces(value).lower().replace("\n", "").replace("\r", "")


def _login_rate_key():
    return _username(_request_data())


def _log_activity(event_type, user=None, username_attempted=None, method=None):
    try:
        from cwa_db import CWA_DB
        extra = None
        if username_attempted is not None:
            extra = json.dumps({"username_attempted": username_attempted, "ip": request.remote_addr,
                                "method": method})
        CWA_DB().log_activity(user_id=int(user.id) if user else None,
                              user_name=user.name if user else "Anonymous",
                              event_type=event_type, extra_data=extra)
    except Exception as e:
        log.debug("Failed to log %s activity: %s", event_type, e)


def _complete_login(user, remember):
    login_user(user, remember=remember)
    _log_activity("LOGIN", user=user)
    [limiter.limiter.storage.clear(k.key) for k in limiter.current_limits]
    flask_session.pop('_login_redirect_count', None)
    return jsonify(serialize_user(user))


def _invalid_credentials(username, method):
    log.warning('API login failed for user "%s" IP-address: %s', username, request.remote_addr)
    _log_activity("LOGIN_FAILED", username_attempted=username, method=method)
    return api_error("invalid_credentials", "Wrong username or password", 401)


def _ldap_login(user, username, password, remember):
    login_result, error = services.ldap.bind_user(username, password)
    if login_result:
        if user:
            return _complete_login(user, remember)
        if not getattr(config, "config_ldap_auto_create_users", True):
            return api_error("no_local_account", "Authenticated, but no local account exists", 403)
        try:
            details = services.ldap.get_object_details(username)
            if details:
                from .. import admin
                created, __ = admin.ldap_import_create_user(username, details)
                if created:
                    user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == username).first()
                    if user:
                        log.info("LDAP auto-created user: '%s'", username)
                        return _complete_login(user, remember)
        except Exception as ex:
            log.error("LDAP auto-creation error for user '%s': %s", username, ex)
        return api_error("account_creation_failed", "Authenticated, but account creation failed", 500)
    if login_result is None:
        # Directory unreachable or user unknown: same local fallback as the classic login.
        if user and user.name != "Guest" and passwords.matches(user, password):
            log.info("Local Fallback Login as: '%s'", user.name)
            return _complete_login(user, remember)
        log.info(error)
        return api_error("ldap_unavailable", "Could not log in: {}".format(error), 503)
    return _invalid_credentials(username, "LDAP")


def oauth_login_providers():
    """The OAuth providers the login page offers, as the classic login lists them.

    Names and button text only, never client ids or secrets. login_url starts the
    provider's flow; add ?next=/<page> to come back to the web app afterwards.
    """
    from ..web import feature_support
    if not feature_support.get("oauth") or config.config_login_type != constants.LOGIN_OAUTH:
        return []
    from .. import oauth_bb
    providers = []
    for provider_id, name in oauth_bb.oauth_check.items():
        try:
            login_url = oauth_bb.provider_login_url(name)
        except BuildError:
            continue
        providers.append({"id": provider_id, "name": name, "label": oauth_bb.provider_button_label(name),
                          "login_url": login_url})
    return providers


@api_v1.route("/auth/notices")
def auth_notices():
    """Messages the server queued for the next page (failed OAuth login and the like), once."""
    return jsonify({"notices": [{"kind": "error" if category in ("error", "danger") else "info",
                                 "message": str(message)}
                                for category, message in get_flashed_messages(with_categories=True)]})


@api_v1.route("/auth/csrf")
def auth_csrf():
    """Token to send as the X-CSRFToken header on every POST, PUT, PATCH and DELETE."""
    return jsonify({"csrf_token": generate_csrf() if generate_csrf else ""})


@api_v1.route("/auth/config")
def auth_config():
    """What a login screen needs: which login methods are on."""
    return jsonify({
        "login_type": {constants.LOGIN_STANDARD: "standard", constants.LOGIN_LDAP: "ldap",
                       constants.LOGIN_OAUTH: "oauth"}.get(config.config_login_type, "standard"),
        "standard_login": not config.config_disable_standard_login,
        "oauth_providers": oauth_login_providers(),
        # Session cookies are marked Secure (OAuth login type, or CWA set to use HTTPS), so
        # browsers drop them on a plain http:// address and nobody can sign in there.
        "https_only": bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        "https_url": _https_url(),
        "registration": bool(config.config_public_reg),
        # With registration on: the email address doubles as the username (no name field).
        "registration_email_as_username": bool(config.config_register_email),
        "password_reset": bool(config.get_mail_server_configured()),
        "remote_login": bool(config.config_remote_login),
        "anonymous_browsing": config.config_anonbrowse == 1,
        "auto_login_url": _auto_login_url() if request.args.get("auto") else None,
    })


def _https_url():
    """The public https:// address, when the admin set one as the OAuth redirect host."""
    host = (getattr(config, "config_oauth_redirect_host", "") or "").strip().rstrip("/")
    return host if host.startswith("https://") else None


def _auto_login_url():
    """Generic OAuth's login route when CWA_OAUTH_AUTO_LOGIN_HOSTS lists this host, at most
    once per session (the same flag as the classic home page), so a failing provider or a
    sign-out lands on the normal login page instead of looping."""
    from ..web import auto_generic_oauth_allowed
    if not auto_generic_oauth_allowed():
        return None
    flask_session["_cwa_auto_oauth_attempted"] = True
    return url_for("generic.login")


@api_v1.route("/auth/me")
def auth_me():
    # Public so a client can ask "am I logged in?"; with anonymous browsing on, the
    # Guest user is a valid answer.
    if not current_user.is_authenticated and config.config_anonbrowse != 1:
        return api_error("unauthorized", "Authentication required", 401)
    from .libraries import library_state
    return jsonify({**serialize_user(current_user), **library_state(current_user)})


@api_v1.route("/auth/login", methods=["POST"])
@limiter.limit("40/day", key_func=_login_rate_key)
@limiter.limit("3/minute", key_func=_login_rate_key)
def auth_login():
    if config.config_disable_standard_login:
        return api_error("standard_login_disabled", "Standard login is disabled", 403)
    try:
        limiter.check()
    except RateLimitExceeded:
        return api_error("rate_limited", "Please wait one minute before the next login", 429)
    except Exception as e:
        log.error("Connection error to limiter backend: %s", e)
        return api_error("limiter_unavailable", "Connection error to limiter backend", 503)

    data = _request_data()
    username = _username(data)
    password = data.get("password")
    password = password if isinstance(password, str) else ""
    remember = bool(data.get("remember"))
    if current_user.is_authenticated:
        return jsonify(serialize_user(current_user))
    if not username:
        return _invalid_credentials(username, "standard")

    user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == username).first()
    if config.config_login_type == constants.LOGIN_LDAP and services.ldap and password:
        return _ldap_login(user, username, password, remember)
    if user and user.name != "Guest" and passwords.matches(user, password):
        config.config_is_initial = False
        return _complete_login(user, remember)
    return _invalid_credentials(username, "standard")


@api_v1.route("/auth/logout", methods=["POST"])
def auth_logout():
    if current_user.is_authenticated:
        from ..web import feature_support, logout_oauth_user
        if feature_support.get("oauth") and config.config_login_type in (2, 3):
            logout_oauth_user()
        ub.delete_user_session(current_user.id, flask_session.get('_id', ""))
        logout_user()
    flask_session.pop('_login_redirect_count', None)
    return "", 204


# --- Registration, password reset and remote (device) login --------------------------------
# These mirror web.register_post, the "forgot" branch of web.login_post and remotelogin.py.

from . import _PUBLIC_ENDPOINTS  # noqa: E402

_PUBLIC_ENDPOINTS.update({
    "api_v1.auth_register",
    "api_v1.auth_forgot",
    "api_v1.auth_remote_start",
    "api_v1.auth_remote_status",
})

_REMOTE_SESSION_KEY = "api_remote_login_tokens"


def _check_limiter(message):
    try:
        limiter.check()
    except RateLimitExceeded:
        return api_error("rate_limited", message, 429)
    except Exception as e:
        log.error("Connection error to limiter backend: %s", e)
        return api_error("limiter_unavailable", "Connection error to limiter backend", 503)
    return None


def _remote_addr_key():
    from flask_limiter.util import get_remote_address
    return get_remote_address()


@api_v1.route("/auth/register", methods=["POST"])
@limiter.limit("40/day", key_func=_remote_addr_key)
@limiter.limit("3/minute", key_func=_remote_addr_key)
def auth_register():
    """Self-registration: a random password is generated and mailed, as in the classic UI."""
    if not config.config_public_reg:
        return api_error("registration_disabled", "Public registration is disabled", 404)
    limited = _check_limiter("Please wait one minute to register next user")
    if limited:
        return limited
    if current_user.is_authenticated:
        return api_error("already_logged_in", "You are already logged in", 409)
    if not config.get_mail_server_configured():
        return api_error("mail_not_configured",
                         "Email server is not configured, please contact your administrator", 503)
    from ..helper import (check_email, check_username, check_valid_domain, generate_random_password,
                          send_registration_mail)
    from werkzeug.security import generate_password_hash
    data = _request_data()
    raw_email = data.get("email") if isinstance(data.get("email"), str) else ""
    raw_name = data.get("name") if isinstance(data.get("name"), str) else ""
    nickname = strip_whitespaces(raw_email) if config.config_register_email else raw_name
    if not nickname or not strip_whitespaces(nickname) or not raw_email:
        return api_error("missing_fields", "Please complete all fields", 400)
    try:
        nickname = check_username(nickname)
        email = check_email(raw_email)
    except Exception as ex:
        return api_error("invalid_fields", str(ex), 400)
    if not check_valid_domain(email):
        log.warning('Registering failed for user "%s" Email: %s', nickname, raw_email)
        return api_error("email_not_allowed", "Your Email is not allowed", 403)

    content = ub.User()
    content.name = nickname
    content.email = email
    password = generate_random_password(config.config_password_min_length)
    content.password = generate_password_hash(password)
    content.role = config.config_default_role
    content.locale = config.config_default_locale
    content.sidebar_view = config.config_default_show
    try:
        content.theme = getattr(config, 'config_theme', 1)
    except Exception:
        pass
    try:
        ub.session.add(content)
        ub.session.commit()
        from ..web import feature_support, register_user_with_oauth
        if feature_support.get("oauth"):
            register_user_with_oauth(content)
        send_registration_mail(strip_whitespaces(raw_email), nickname, password)
    except Exception as ex:
        ub.session.rollback()
        log.error("API registration failed: %s", ex)
        return api_error("registration_failed", "An unknown error occurred. Please try again later", 500)
    return jsonify({"status": "registered", "message": "Confirmation Email has been sent"}), 201


@api_v1.route("/auth/forgot", methods=["POST"])
@limiter.limit("40/day", key_func=_login_rate_key)
@limiter.limit("3/minute", key_func=_login_rate_key)
def auth_forgot():
    """Reset the password of `username` to a random one and mail it (classic "forgot password").

    Mirrors the classic flow, which tells an unknown username apart from a sent reset.
    """
    if config.config_disable_standard_login:
        return api_error("standard_login_disabled", "Standard login is disabled", 403)
    if config.config_login_type == constants.LOGIN_LDAP:
        return api_error("password_reset_unavailable", "Password reset is not available with LDAP login", 403)
    limited = _check_limiter("Please wait one minute before the next attempt")
    if limited:
        return limited
    if not config.get_mail_server_configured():
        return api_error("mail_not_configured",
                         "Email server is not configured, please contact your administrator", 503)
    username = _username(_request_data())
    user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == username).first() if username else None
    if not username:
        return api_error("invalid_username", "Please enter valid username to reset password", 400)
    if user is None or user.name == "Guest":
        # Same answer as a real reset, so the endpoint can't be used to probe usernames.
        log.warning('Password reset for unknown user, IP-address: %s', request.remote_addr)
        return jsonify({"status": "sent", "message": "New Password was sent to your email address"})
    from ..helper import reset_password
    ret, __ = reset_password(user.id)
    if ret != 1:
        log.error("An unknown error occurred. Please try again later")
        return api_error("reset_failed", "An unknown error occurred. Please try again later", 500)
    log.info('Password reset for user "%s" IP-address: %s', username, request.remote_addr)
    return jsonify({"status": "sent", "message": "New Password was sent to your email address"})


def _remote_disabled():
    if not config.config_remote_login:
        return api_error("remote_login_disabled", "Remote login is disabled", 403)
    return None


def _find_remote_token(token):
    if not isinstance(token, str) or not token:
        return None
    return ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.auth_token == token,
                                                       ub.RemoteAuthToken.token_type == 0).first()


def _expire_token(auth_token):
    ub.session.delete(auth_token)
    ub.session_commit()


@api_v1.route("/auth/remote/start", methods=["POST"])
def auth_remote_start():
    """Create a 10-minute remote-login token for this browser session to wait on."""
    disabled = _remote_disabled()
    if disabled:
        return disabled
    auth_token = ub.RemoteAuthToken()
    ub.session.add(auth_token)
    ub.session_commit()
    # Only the session that asked for the token may redeem it.
    tokens = [t for t in flask_session.get(_REMOTE_SESSION_KEY, []) if isinstance(t, str)][-4:]
    tokens.append(auth_token.auth_token)
    flask_session[_REMOTE_SESSION_KEY] = tokens
    verify_path = "/verify/{}".format(auth_token.auth_token)
    return jsonify({
        "token": auth_token.auth_token,
        # verify_path is relative to the app's base path; verify_url is the full link to open.
        "verify_path": verify_path,
        "verify_url": spa.address(verify_path.lstrip("/"), external=True),
        "expires_at": auth_token.expiration.isoformat(),
    }), 201


@api_v1.route("/auth/remote/status")
def auth_remote_status():
    """Poll a token: pending, verified (this session is now logged in) or expired."""
    disabled = _remote_disabled()
    if disabled:
        return disabled
    token = request.args.get("token", "")
    if token not in flask_session.get(_REMOTE_SESSION_KEY, []):
        return api_error("token_not_found", "Token not found", 404)
    auth_token = _find_remote_token(token)
    if auth_token is None:
        return api_error("token_not_found", "Token not found", 404)
    if datetime.now() > auth_token.expiration:
        _expire_token(auth_token)
        return jsonify({"status": "expired"})
    if not auth_token.verified:
        return jsonify({"status": "pending"})
    user = ub.session.query(ub.User).filter(ub.User.id == auth_token.user_id).first()
    _expire_token(auth_token)  # single use
    flask_session[_REMOTE_SESSION_KEY] = [t for t in flask_session.get(_REMOTE_SESSION_KEY, []) if t != token]
    if user is None or user.name == "Guest":
        return api_error("token_not_found", "Token not found", 404)
    login_user(user)
    _log_activity("LOGIN", user=user)
    log.debug("Remote Login for userid %s succeeded", user.id)
    return jsonify({"status": "verified", "user": serialize_user(user)})


@api_v1.route("/auth/remote/verify", methods=["POST"])
def auth_remote_verify():
    """The logged-in user approves a token shown on another device."""
    disabled = _remote_disabled()
    if disabled:
        return disabled
    if not current_user.is_authenticated or current_user.is_anonymous or current_user.name == "Guest":
        return api_error("unauthorized", "Authentication required", 401)
    auth_token = _find_remote_token(_request_data().get("token"))
    if auth_token is None:
        log.error("Remote Login token not found")
        return api_error("token_not_found", "Token not found", 404)
    if datetime.now() > auth_token.expiration:
        _expire_token(auth_token)
        log.error("Remote Login token expired")
        return api_error("token_expired", "Token has expired", 410)
    if auth_token.verified:
        return api_error("token_used", "Token was already approved", 409)
    auth_token.user_id = current_user.id
    auth_token.verified = True
    ub.session_commit()
    log.debug("Remote Login token for userid %s verified", auth_token.user_id)
    return jsonify({"status": "verified"})
