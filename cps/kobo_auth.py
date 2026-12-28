#!/usr/bin/env python
# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""This module is used to control authentication/authorization of Kobo sync requests.
This module also includes research notes into the auth protocol used by Kobo devices.

Log-in:
When first booting a Kobo device the user must sign into a Kobo (or affiliate) account.
Upon successful sign-in, the user is redirected to
    https://auth.kobobooks.com/CrossDomainSignIn?id=<some id>
which serves the following response:
    <script type='text/javascript'>
        location.href='kobo://UserAuthenticated?userId=<redacted>&userKey<redacted>&email=<redacted>&returnUrl=https%3a%2f%2fwww.kobo.com';
    </script>
And triggers the insertion of a userKey into the device's User table.

Together, the device's DeviceId and UserKey act as an *irrevocable* authentication
token to most (if not all) Kobo APIs. In fact, in most cases only the UserKey is
required to authorize the API call.

Changing Kobo password *does not* invalidate user keys! This is apparently a known
issue for a few years now https://www.mobileread.com/forums/showpost.php?p=3476851&postcount=13
(although this poster hypothesised that Kobo could blacklist a DeviceId, many endpoints
will still grant access given the userkey.)

Official Kobo Store Api authorization:
* For most of the endpoints we care about (sync, metadata, tags, etc), the userKey is
passed in the x-kobo-userkey header, and is sufficient to authorize the API call.
* Some endpoints (e.g: AnnotationService) instead make use of Bearer tokens pass through
an authorization header. To get a BearerToken, the device makes a POST request to the
v1/auth/device endpoint with the secret UserKey and the device's DeviceId.
* The book download endpoint passes an auth token as a URL param instead of a header.

Our implementation:
We pretty much ignore all of the above. To authenticate the user, we generate a random
and unique token that they append to the CalibreWeb Url when setting up the api_store
setting on the device.
Thus, every request from the device to the api_store will hit CalibreWeb with the
auth_token in the url (e.g: https://mylibrary.com/<auth_token>/v1/library/sync).
In addition, once authenticated we also set the login cookie on the response that will
be sent back for the duration of the session to authorize subsequent API calls (in
particular calls to non-Kobo specific endpoints such as the CalibreWeb book download).
"""

import base64
from os import urandom
from functools import wraps

from flask import g, abort, request, current_app
from itsdangerous import BadData, URLSafeTimedSerializer
from .cw_login import login_user

from . import logger, ub, lm
from .services import device_sign_in


log = logger.create()


def disable_failed_auth_redirect_for_blueprint(bp):
    lm.blueprint_login_views[bp.name] = None


def get_auth_token():
    if "auth_token" in g:
        return g.get("auth_token")
    else:
        return None


def register_url_value_preprocessor(kobo):
    @kobo.url_value_preprocessor
    # pylint: disable=unused-variable
    def pop_auth_token(__, values):
        g.auth_token = values.pop("auth_token")


# Without a Kobo account CWA answers the device's auth calls itself. The access token it
# hands out is the device's sync token, signed, so the reading-services calls that carry
# only that Bearer token (annotations) can be tied to the user. Regenerating the sync
# token in CWA cuts these off too, because the user is looked up by it.
_DEVICE_BEARER_SALT = "kobo-device-bearer"
_DEVICE_BEARER_MAX_AGE = 90 * 24 * 3600


def _bearer_serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt=_DEVICE_BEARER_SALT)


def device_bearer_token():
    """The access token for CWA's own Kobo auth responses."""
    auth_token = get_auth_token()
    if not auth_token:
        return base64.b64encode(urandom(24)).decode("utf-8")
    return _bearer_serializer().dumps(auth_token)


def _user_for_auth_token(auth_token):
    return (
        ub.session.query(ub.User)
        .join(ub.RemoteAuthToken)
        .filter(ub.RemoteAuthToken.auth_token == auth_token).filter(ub.RemoteAuthToken.token_type == 1)
        .first()
    )


def login_from_device_bearer():
    """Log in the user whose device sent a token from device_bearer_token(); None if not one."""
    header = request.headers.get("Authorization", "")
    if not header[:7].lower() == "bearer ":
        return None
    try:
        auth_token = _bearer_serializer().loads(header[7:].strip(), max_age=_DEVICE_BEARER_MAX_AGE)
    except BadData:
        return None
    user = _user_for_auth_token(auth_token) if isinstance(auth_token, str) else None
    if user is not None:
        g.cwa_token_login = True  # no user_session row per device request (#1602)
        login_user(user)
    return user


def requires_kobo_auth(f):
    @wraps(f)
    def inner(*args, **kwargs):
        auth_token = get_auth_token()
        if auth_token is not None:
            user = _user_for_auth_token(auth_token)
            if user is not None:
                g.cwa_token_login = True  # no user_session row per token request (#1602)
                login_user(user)
                return f(*args, **kwargs)
            address = request.remote_addr or ""
            device_sign_in.stop_guessing("kobo", address)
            device_sign_in.failed("kobo", address)
        log.debug("Received Kobo request without a recognizable auth token.")
        return abort(401)
    return inner
