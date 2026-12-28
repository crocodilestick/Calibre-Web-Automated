# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Runs CWA the way the container does (cps.main.main, gevent server) on soak data.

Differences from production, all needed to run outside the container:
- every file goes under --data (settings, cwa.db, cache, internal token);
- the library path is forced to --library;
- the login rate limiter is off, so many harness sessions can sign in;
- optional dependency checks are skipped (LDAP and similar may be missing);
- SIGUSR1 dumps all thread stacks to stderr, so a freeze can be diagnosed.

The harness (tests/soak/run.py) starts this as a child process; run it by hand with
`python tests/soak/serve.py --data DIR --library DIR --port 8099`.
"""

import argparse
import faulthandler
import os
import signal
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True)
    parser.add_argument("--library", required=True)
    parser.add_argument("--port", type=int, default=8099)
    args = parser.parse_args()

    data = os.path.abspath(args.data)
    library = os.path.abspath(args.library)
    os.makedirs(data, exist_ok=True)
    os.environ.update({
        "CALIBRE_DBPATH": data,
        "CWA_DB_PATH": data,
        "CACHE_DIR": os.path.join(data, "cache"),
        "CWA_PORT_OVERRIDE": str(args.port),
        "CWA_INTERNAL_TOKEN_FILE": os.path.join(data, "internal_token"),
    })
    for p in (REPO, os.path.join(REPO, "scripts")):
        if p not in sys.path:
            sys.path.insert(0, p)
    faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)

    sys.argv = ["cps.py", "-p", os.path.join(data, "app.db")]
    import cps
    from cps import main as cps_main
    cps.dependency_check = lambda *a, **k: []
    cps.updater_thread.start = lambda: None
    original_create_app = cps_main.create_app

    def create_app():
        app = original_create_app()
        from cps import config, db, limiter
        if config.config_calibre_dir != library:
            config.config_calibre_dir = library
            config.save()
            db.CalibreDB.setup_db(library, os.path.join(data, "app.db"))
        limiter.enabled = False
        print(f"soak: serving {library} on port {args.port}, pid {os.getpid()}", flush=True)
        return app

    cps_main.create_app = create_app
    cps_main.main()


if __name__ == "__main__":
    main()
