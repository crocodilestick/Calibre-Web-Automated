# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from functools import wraps

from sqlalchemy.sql.expression import func
from .cw_login import login_required

from flask import request, g
from flask_httpauth import HTTPBasicAuth
from werkzeug.datastructures import Authorization

from . import lm, ub, config, logger, limiter, constants, passwords, services, cloudflare_access
from .services import device_sign_in


log = logger.create()
auth = HTTPBasicAuth()

# What e-readers and reading apps talk to, by blueprint. Gateways have to let these past their
# login page, because a device can't fill one in, so a bare username header here can come from
# anyone. Only one that Cloudflare Access signed counts; other devices give their own password.
DEVICE_BLUEPRINTS = frozenset({"opds", "kobo", "kosync", "reader_sync", "sync_pairing", "grimmory_bridge",
                               "readingservices_api_v3", "readingservices_userstorage"})


def _email_taken(email):
    return ub.session.query(ub.User).filter(func.lower(ub.User.email) == email.lower()).first() is not None


def _user_with_email(address):
    """The account whose email is this address, or None. Only a single valid address is
    looked up, so a header value that isn't an email never touches the email column."""
    address = (address or "").strip()
    if "@" not in address or "," in address:
        return None
    from .helper import valid_email
    try:
        address = valid_email(address)
    except Exception:
        return None
    return ub.session.query(ub.User).filter(func.lower(ub.User.email) == address.lower()).first()


def _auto_create_email(username):
    """Pick the email for a user auto-created from proxy headers.

    Uses the username when it is an email address. Header-auth proxies such as
    Cloudflare Access, Authelia and authentik put the address in the username
    header. A separate Remote-Email style header is deliberately not used: the proxy
    does not always set it, so a client can send any value, and an address stored
    from it would later match that address's real owner into this account (see
    load_user_from_reverse_proxy_header).
    The username is skipped if it isn't a single valid address or another account
    already has it: User.email is unique, so a clash would fail the insert on every
    login attempt and the person could never get in. Falls back to a placeholder,
    <username>@localhost, with any @ in the username turned into a dot: a double-@
    fails valid_email() on the next profile save, and the user could never set a
    password.
    """
    from .helper import valid_email
    candidate = (username or "").strip()
    if "@" in candidate and "," not in candidate:
        try:
            candidate = valid_email(candidate)
        except Exception:
            candidate = None
        if candidate and _email_taken(candidate):
            log.warning("Email %s already belongs to another account, not using it for new user '%s'",
                        candidate, username)
        elif candidate:
            return candidate
    return f"{username.replace('@', '.')}@localhost"


def create_authenticated_user(username, auth_source="unknown"):
    """Create new user with default configuration settings for external authentication"""
    try:
        # Sanitize and validate username
        if not username:
            log.error("Cannot create user: username is None or empty")
            return None
            
        username = username.strip()
        if not username or len(username) < 1:
            log.error("Cannot create user: username is empty after stripping")
            return None
            
        if len(username) > 64:  # Reasonable username length limit
            log.error("Cannot create user: username too long (%d chars)", len(username))
            return None
            
        # Check for existing user to prevent duplicate creation
        existing_user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).first()
        if existing_user:
            log.warning("User '%s' already exists, returning existing user", username)
            return existing_user
            
        email = _auto_create_email(username)

        # Create user with same defaults as OAuth users
        user = ub.User()
        user.name = username
        user.email = email
        user.password = ''  # No local password for external auth users
        
        # Apply default configuration settings (same pattern as OAuth and normal registration)
        user.role = config.config_default_role
        user.sidebar_view = config.config_default_show
        user.locale = config.config_default_locale
        user.default_language = config.config_default_language
        
        # Apply default restrictions and permissions
        user.allowed_tags = getattr(config, 'config_allowed_tags', '')
        user.denied_tags = getattr(config, 'config_denied_tags', '')
        user.allowed_column_value = getattr(config, 'config_allowed_column_value', '')
        user.denied_column_value = getattr(config, 'config_denied_column_value', '')
        
        # Force dark theme (light theme deprecated)
        user.theme = 1
            
        # Kobo sync setting defaults to 0 (disabled) for new users
        user.kobo_only_shelves_sync = 0
        
        ub.session.add(user)
        ub.session.commit()
        
        log.info("Auto-created user '%s' from %s authentication", username, auth_source)
        return user
        
    except Exception as e:
        log.error("Failed to create authenticated user '%s': %s", username, e)
        ub.session.rollback()
        return None


def _sync_password_matches(user, password):
    try:
        from .progress_syncing.settings import is_koreader_sync_enabled
        from .progress_syncing.sync_password import note_use, verify_sync_password
        if not password or not is_koreader_sync_enabled():
            return False
        row = verify_sync_password(user.id, password)
    except Exception as e:  # the catalog must not break when sync's tables can't be read
        log.debug("Sync password check for OPDS failed: %s", e)
        return False
    if row:
        note_use(row)
        return True
    return False


def _check_password(user, username, password):
    """The user if this is their password or one of their devices' sync passwords."""
    name = user.name.lower()
    with device_sign_in.one_at_a_time(name):
        device_sign_in.stop_guessing("opds", name)
        if passwords.matches(user, password) or _sync_password_matches(user, password):
            device_sign_in.succeeded("opds", name)
            return user
        device_sign_in.failed("opds", name)
    _log_failure(username)
    return None


def _log_failure(username):
    # Use request.remote_addr (already corrected by ProxyFix) instead of raw header
    log.warning('OPDS Login failed for user "%s" IP-address: %s', username, request.remote_addr)


@auth.verify_password
def verify_password(username, password):
    if not username and not password:
        # No credentials yet: the 401 that asks for them (Readest, KOReader, browsers do
        # this first) is not a failed login, and fail2ban must not count it as one.
        return None
    user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).first()
    
    # Handle existing users
    if user:
        if user.name.lower() == "guest":
            if config.config_anonbrowse == 1:
                return user
        if config.config_login_type == constants.LOGIN_LDAP and services.ldap:
            login_result, error = services.ldap.bind_user(user.name, password)
            if login_result:
                [limiter.limiter.storage.clear(k.key) for k in limiter.current_limits]
                return user
            if error is not None:
                log.error(error)
        else:
            return _check_password(user, username, password)
        # A device's sync password (KOReader settings page) also opens the catalog, so one
        # password per device covers progress sync, OPDS and highlights.
        if _sync_password_matches(user, password):
            [limiter.limiter.storage.clear(k.key) for k in limiter.current_limits]
            return user
    
    # Handle new LDAP users (auto-creation for OPDS/API access)
    elif config.config_login_type == constants.LOGIN_LDAP and services.ldap and getattr(config, 'config_ldap_auto_create_users', True):
        try:
            # Try LDAP authentication for new user
            login_result, error = services.ldap.bind_user(username, password)
            if login_result:
                # Authentication successful, get user details and create account
                ldap_user_details = services.ldap.get_object_details(username)
                if ldap_user_details:
                    from . import admin
                    create_result, error_msg = admin.ldap_import_create_user(username, ldap_user_details)
                    if create_result:
                        # Get the newly created user
                        user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).first()
                        if user:
                            log.info("LDAP auto-created user for OPDS/API: '%s'", username)
                            [limiter.limiter.storage.clear(k.key) for k in limiter.current_limits]
                            return user
                
                log.warning("LDAP authentication succeeded but user creation failed for '%s'", username)
            elif error:
                log.debug("LDAP authentication failed for new user '%s': %s", username, error)
        except Exception as ex:
            log.error("LDAP auto-creation error for OPDS user '%s': %s", username, ex)
    
    _log_failure(username)
    return None


def requires_basic_auth_if_no_ano(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        authorisation = auth.get_auth()
        status = None
        user = None
        if config.config_allow_reverse_proxy_header_login and not authorisation:
            user = load_user_from_reverse_proxy_header(request)
        if config.config_anonbrowse == 1 and not authorisation:
            authorisation = Authorization(
                b"Basic", {'username': "Guest", 'password': ""})
        if not user:
            user = auth.authenticate(authorisation, "")
        if user in (False, None):
            status = 401
        if status:
            try:
                return auth.auth_error_callback(status)
            except TypeError:
                return auth.auth_error_callback()
        g.flask_httpauth_user = user if user is not True \
            else auth.username if auth else None
        return auth.ensure_sync(f)(*args, **kwargs)
    return decorated


def login_required_if_no_ano(func):
    @wraps(func)
    def decorated_view(*args, **kwargs):
        if config.config_allow_reverse_proxy_header_login:
            user = load_user_from_reverse_proxy_header(request)
            if user:
                g.flask_httpauth_user = user
                return func(*args, **kwargs)
            g.flask_httpauth_user = None
        if config.config_anonbrowse == 1:
            return func(*args, **kwargs)
        return login_required(func)(*args, **kwargs)

    return decorated_view


def user_login_required(func):
    @wraps(func)
    def decorated_view(*args, **kwargs):
        if config.config_allow_reverse_proxy_header_login:
            user = load_user_from_reverse_proxy_header(request)
            if user:
                g.flask_httpauth_user = user
                return func(*args, **kwargs)
            g.flask_httpauth_user = None
        return login_required(func)(*args, **kwargs)

    return decorated_view


def load_user_from_reverse_proxy_header(req):
    """Load user from reverse proxy header, optionally creating new users"""
    rp_header_name = config.config_reverse_proxy_login_header_name
    if not rp_header_name:
        return None

    if not config.config_reverse_proxy_access_team_domain and req.blueprint in DEVICE_BLUEPRINTS:
        return None
        
    rp_header_username = req.headers.get(rp_header_name)
    if not rp_header_username:
        return None
        
    # Clean username (strip whitespace, etc.)
    rp_header_username = rp_header_username.strip()
    if not rp_header_username:
        return None

    if not cloudflare_access.header_login_permitted(req, rp_header_username, config):
        return None
    
    # Look for existing user first
    user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == rp_header_username.lower()).first()
    if user:
        [limiter.limiter.storage.clear(k.key) for k in limiter.current_limits]
        log.debug("Reverse proxy authentication: found existing user '%s'", user.name)
        return user

    # If user not found and auto-creation is enabled, create new user
    if getattr(config, 'config_reverse_proxy_auto_create_users', False):
        # The header is the identity the proxy verified. If it is an email address that
        # an existing account already has (an admin created "rob" with rob@example.com,
        # then Rob arrives through the proxy as rob@example.com), that is the same
        # person: log them in instead of creating a second account. This only runs when
        # auto-create is on, because that is the only case where the alternative is a
        # duplicate account; with it off nothing is matched and behaviour is unchanged.
        # Only the identity header is matched. Remote-Email / X-Remote-Email are never
        # read: proxies such as Cloudflare Access don't set them, so a client can send
        # any value.
        user = _user_with_email(rp_header_username)
        if user:
            [limiter.limiter.storage.clear(k.key) for k in limiter.current_limits]
            log.debug("Reverse proxy authentication: '%s' matched existing user '%s' by email",
                      rp_header_username, user.name)
            return user

        log.info("Reverse proxy authentication: attempting to create user '%s'", rp_header_username)

        user = create_authenticated_user(rp_header_username, "reverse proxy")
        if user:
            [limiter.limiter.storage.clear(k.key) for k in limiter.current_limits]
            log.info("Reverse proxy authentication: successfully created user '%s'", user.name)
            return user
        else:
            log.error("Reverse proxy authentication: failed to create user '%s'", rp_header_username)
    else:
        log.debug("Reverse proxy authentication: user '%s' not found, auto-creation disabled", rp_header_username)
    
    return None


@lm.user_loader
def load_user(user_id, random, session_key):
    try:
        # Handle potential invalid user_id
        if not user_id:
            return None
        user = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
        if not user:
            return None
            
        if session_key:
            entry = ub.session.query(ub.User_Sessions).filter(ub.User_Sessions.random == random,
                                                              ub.User_Sessions.session_key == session_key).first()
            if not entry or entry.user_id != user.id:
                return None
        elif random:
            entry = ub.session.query(ub.User_Sessions).filter(ub.User_Sessions.random == random).first()
            if not entry or entry.user_id != user.id:
                return None
        return user
    except (ValueError, TypeError) as e:
        log.error("Invalid user_id in load_user: %s", e)
        return None

