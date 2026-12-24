# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import sys

from . import create_app, limiter
from .jinjia import jinjia
from flask import request, g


def request_username():
    return request.authorization.username


def _register_stack_dump_signal():
    """On SIGUSR1, print every thread's Python stack to stderr (the container log).

    faulthandler answers from its C signal handler without taking the GIL, so this works
    even when the process is deadlocked. The web watchdog sends SIGUSR1 before it restarts
    a hung cps.py, which leaves a record of where it was stuck. Anyone can also run
    `kill -USR1 <pid of cps.py>` by hand.
    """
    try:
        import faulthandler
        import signal
        if hasattr(signal, "SIGUSR1"):
            faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)
    except Exception:  # never stop the server from starting over diagnostics
        pass


def main():
    _register_stack_dump_signal()
    app = create_app()

    from .cwa_functions import switch_theme, library_refresh, convert_library, epub_fixer, cwa_stats, cwa_check_status, cwa_settings, cwa_logs, profile_pictures, cwa_internal
    from .cwa_plugins import cwa_calibre_plugins
    from .web import web
    from .opds import opds
    from .admin import admi
    from .gdrive import gdrive
    from .editbooks import editbook
    from .about import about
    from .search import search
    from .search_metadata import meta
    from .shelf import shelf
    from .tasks_status import tasks
    from .error_handler import init_errorhandler
    from .remotelogin import remotelogin
    from .progress_syncing.protocols.kosync import kosync
    from .duplicates import duplicates
    try:
        from .kobo import kobo, get_kobo_activated
        from .kobo_auth import kobo_auth
        from .readingservices import readingservices_api_v3, readingservices_userstorage
        from flask_limiter.util import get_remote_address
        kobo_available = get_kobo_activated()
    except (ImportError, AttributeError):  # Catch also error for not installed flask-WTF (missing csrf decorator)
        kobo_available = False
        kobo = kobo_auth = get_remote_address = None

    try:
        from .oauth_bb import oauth
        oauth_available = True
    except ImportError:
        oauth_available = False
        oauth = None

    from . import web_server
    init_errorhandler()


    # CWA Blueprints
    app.register_blueprint(switch_theme)
    app.register_blueprint(library_refresh)
    app.register_blueprint(convert_library)
    app.register_blueprint(epub_fixer)
    app.register_blueprint(cwa_stats)
    app.register_blueprint(cwa_check_status)
    app.register_blueprint(cwa_settings)
    app.register_blueprint(cwa_logs)
    app.register_blueprint(profile_pictures)
    app.register_blueprint(cwa_internal)
    app.register_blueprint(cwa_calibre_plugins)

    # Stock CW
    app.register_blueprint(search)
    app.register_blueprint(tasks)
    app.register_blueprint(web)
    app.register_blueprint(opds)
    limiter.limit("3/minute", key_func=request_username)(opds)
    app.register_blueprint(jinjia)
    app.register_blueprint(about)
    app.register_blueprint(shelf)
    app.register_blueprint(admi)
    app.register_blueprint(remotelogin)
    app.register_blueprint(meta)
    app.register_blueprint(gdrive)
    app.register_blueprint(editbook)
    app.register_blueprint(kosync)
    app.register_blueprint(duplicates)
    if kobo_available:
        app.register_blueprint(kobo)
        app.register_blueprint(kobo_auth)
        limiter.limit("3/minute", key_func=get_remote_address)(kobo)
        app.register_blueprint(readingservices_api_v3)
        app.register_blueprint(readingservices_userstorage)
    if oauth_available:
        app.register_blueprint(oauth)
    success = web_server.start()
    sys.exit(0 if success else 1)
