# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import sys

from . import create_app
from .jinjia import jinjia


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
    """Run the web app. CWA_SERVER=gevent keeps the old single-thread server; the default
    is gunicorn supervising a uvicorn worker (see cps/serve.py)."""
    import os
    if _one_shot_command(sys.argv[1:]):
        # One-shot commands (-d: cwa-init creates app.db with it on first boot; -s: set a
        # password) run in this process and exit from create_app(). Under gunicorn the
        # worker's sys.exit(0) only made the arbiter start another worker, forever.
        build_app()
        sys.exit(0)
    if os.environ.get("CWA_SERVER", "gunicorn").lower() != "gevent":
        from .serve import run
        sys.exit(run())
    _register_stack_dump_signal()
    build_app()
    from . import web_server
    success = web_server.start()
    sys.exit(0 if success else 1)


def _one_shot_command(argv):
    """-d (updater dry run) or -s user:pass: commands that do their job and exit."""
    for arg in argv:
        if arg == "--":
            break
        if arg.startswith("-") and not arg.startswith("--") and ("d" in arg[1:] or arg.startswith("-s")):
            # short flags may be combined (-ld); -s takes its value next
            if arg.startswith("-s") or set(arg[1:]) <= set("dlmr"):
                return True
    return False


def build_app():
    """Create the Flask app with every blueprint registered (no server started)."""
    app = create_app()

    from .cwa_functions import cwa_internal
    from .web import web
    from .opds import opds
    from .admin import admi
    from .gdrive import gdrive
    from .error_handler import init_errorhandler
    from .progress_syncing.protocols.kosync import kosync
    from .progress_syncing.protocols.reader_sync import reader_sync
    from .progress_syncing.protocols.grimmory_bridge import grimmory_bridge
    from .progress_syncing.protocols.pairing import sync_pairing
    from .api import api_v1
    from .old_links import old_links
    from .spa import spa
    try:
        from .kobo import kobo, get_kobo_activated
        from .readingservices import readingservices_api_v3, readingservices_userstorage
        kobo_available = get_kobo_activated()
    except (ImportError, AttributeError):  # Catch also error for not installed flask-WTF (missing csrf decorator)
        kobo_available = False
        kobo = None

    try:
        from .oauth_bb import oauth
        oauth_available = True
    except ImportError:
        oauth_available = False
        oauth = None

    init_errorhandler()


    app.register_blueprint(cwa_internal)
    app.register_blueprint(web)
    app.register_blueprint(opds)
    app.register_blueprint(jinjia)
    app.register_blueprint(admi)
    app.register_blueprint(gdrive)
    app.register_blueprint(kosync)
    app.register_blueprint(reader_sync)
    app.register_blueprint(grimmory_bridge)
    app.register_blueprint(sync_pairing)
    app.register_blueprint(api_v1)
    app.register_blueprint(spa)
    app.register_blueprint(old_links)
    if kobo_available:
        app.register_blueprint(kobo)
        app.register_blueprint(readingservices_api_v3)
        app.register_blueprint(readingservices_userstorage)
    if oauth_available:
        app.register_blueprint(oauth)
    return app
