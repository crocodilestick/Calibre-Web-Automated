# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import traceback

from flask import render_template, request
from flask_babel import gettext as _
from werkzeug.exceptions import default_exceptions
try:
    from werkzeug.exceptions import FailedDependency
except ImportError:
    from werkzeug.exceptions import UnprocessableEntity as FailedDependency

from . import config, app, logger, services


log = logger.create()

# custom error page

def _for_admin():
    """Whether to show the technical details; they tell a stranger too much about the server."""
    try:
        from .cw_login import current_user
        return bool(current_user and current_user.is_authenticated and current_user.role_admin())
    except Exception:  # the error may be in loading the user
        return False


def error_http(error):
    headers = {'WWW-Authenticate': f'Basic realm="{config.config_calibre_web_title or "calibre-web-automated"}"'} if error.code == 401 else {}
    return render_template('http_error.html',
                           home=request.script_root + "/",
                           error_code="Error {0}".format(error.code),
                           error_name=error.name,
                           issue=False,
                           instance=config.config_calibre_web_title
                           ), error.code, headers


def internal_error(error):
    return render_template('http_error.html',
                           home=request.script_root + "/",
                           error_code="Error 500",
                           error_name=_("Something went wrong"),
                           issue=True,
                           error_stack=traceback.format_exc() if _for_admin() else None,
                           instance=config.config_calibre_web_title
                           ), 500


def init_errorhandler():
    # http error handling
    for ex in default_exceptions:
        if ex < 500:
            app.register_error_handler(ex, error_http)
        elif ex == 500:
            app.register_error_handler(ex, internal_error)

    if services.ldap:
        # Only way of catching the LDAPException upon logging in with LDAP server down
        @app.errorhandler(services.ldap.LDAPException)
        # pylint: disable=unused-variable
        def handle_exception(e):
            log.debug('LDAP server not accessible while trying to login to opds feed')
            return error_http(FailedDependency())

