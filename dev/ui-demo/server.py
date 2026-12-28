# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The real CWA backend on a generated sample library, for working on the web app.

Run it next to `npm run dev` in frontend/ (or use docker-compose.yml in this folder,
which starts both). Data lives in CWA_DEMO_DATA (default .ui-demo-data/ at the repo
root) and is built on first start; delete that folder for a fresh library.

Sign in as admin / admin123 (also reader / reader123, editor / editor123).

It serves through gunicorn and a uvicorn worker, like CWA itself (cps/serve.py), and
restarts the worker when Python files change. CWA_DEMO_SERVER=werkzeug brings back the
old single-thread werkzeug server.
"""

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DATA = Path(os.environ.get("CWA_DEMO_DATA") or REPO / ".ui-demo-data").resolve()
LIBRARY = DATA / "library"
PORT = int(os.environ.get("CWA_DEMO_PORT", "8083"))
HOST = os.environ.get("CWA_DEMO_HOST", "127.0.0.1")

for p in (str(REPO), str(REPO / "scripts"), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

# Everything CWA writes goes under DATA, never /config.
os.environ.setdefault("CALIBRE_DBPATH", str(DATA))
os.environ.setdefault("CWA_DB_PATH", str(DATA))
os.environ.setdefault("CACHE_DIR", str(DATA / "cache"))


def _first_run_seed():
    from seed import build_library
    DATA.mkdir(parents=True, exist_ok=True)
    print(f"Building the sample library in {LIBRARY} ...", flush=True)
    build_library(str(LIBRARY), str(REPO / "empty_library"))


def _create_app():
    saved = sys.argv
    sys.argv = ["cps.py", "-p", str(DATA / "app.db")]
    try:
        import cps
        cps.dependency_check = lambda *a, **k: []  # LDAP and other optional extras may be absent
        cps.updater_thread.start = lambda: None
        app = cps.create_app()
    finally:
        sys.argv = saved

    from cps import config, db, limiter
    if config.config_calibre_dir != str(LIBRARY):
        config.config_calibre_dir = str(LIBRARY)
        config.save()
    db.CalibreDB.setup_db(str(LIBRARY), str(DATA / "app.db"))
    limiter.enabled = False  # no login lockouts while poking at the UI

    # The same blueprints cps.main registers. Kobo is registered when Kobo sync is on, as in
    # cps.main, so a real Kobo can sync against the preview. OAuth's own routes (/link/...) are
    # where Google and GitHub sign-ins finish.
    from cps.cwa_functions import cwa_internal
    from cps.web import web
    from cps.opds import opds
    from cps.admin import admi
    from cps.gdrive import gdrive
    from cps.jinjia import jinjia
    from cps.progress_syncing.protocols.kosync import kosync
    from cps.progress_syncing.protocols.reader_sync import reader_sync
    from cps.progress_syncing.protocols.grimmory_bridge import grimmory_bridge
    from cps.progress_syncing.protocols.pairing import sync_pairing
    from cps.api import api_v1
    from cps.old_links import old_links
    from cps.spa import spa
    from cps.error_handler import init_errorhandler
    init_errorhandler()
    for bp in (cwa_internal, web, opds, jinjia, admi, gdrive, kosync, reader_sync, grimmory_bridge, sync_pairing,
               api_v1, spa, old_links):
        if bp.name not in app.blueprints:
            app.register_blueprint(bp)
    try:
        from cps.kobo import kobo, get_kobo_activated
        from cps.readingservices import readingservices_api_v3, readingservices_userstorage
        kobo_bps = (kobo, readingservices_api_v3, readingservices_userstorage) if get_kobo_activated() else ()
    except (ImportError, AttributeError) as e:
        print(f"Kobo sync unavailable in the demo: {e}", flush=True)
        kobo_bps = ()
    try:
        from cps.oauth_bb import oauth
        oauth_bps = (oauth,)
    except ImportError as e:
        print(f"OAuth sign-in unavailable in the demo: {e}", flush=True)
        oauth_bps = ()
    for bp in kobo_bps + oauth_bps:
        if bp.name not in app.blueprints:
            app.register_blueprint(bp)
    return app


def _seed_users_and_shelves():
    """Extra users, shelves and read states; skipped once the reader user exists."""
    from werkzeug.security import generate_password_hash
    from cps import constants, ub, calibre_db, db
    from catalog import SHELVES, USERS, READ, IN_PROGRESS

    if ub.session.query(ub.User).filter(ub.User.name == "reader").first():
        return
    roles = {
        "viewer": constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_PASSWD | constants.ROLE_EDIT_SHELFS,
        "editor": constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_PASSWD | constants.ROLE_EDIT_SHELFS
                  | constants.ROLE_UPLOAD | constants.ROLE_EDIT,
    }
    for name, password, role in USERS:
        user = ub.User()
        user.name = name
        user.email = f"{name}@example.com"
        user.password = generate_password_hash(password)
        user.role = roles[role]
        user.sidebar_view = constants.ADMIN_USER_SIDEBAR
        user.denied_tags = user.allowed_tags = user.denied_column_value = user.allowed_column_value = ""
        user.default_language = "all"
        user.locale = "en"
        ub.session.add(user)
    ub.session.commit()

    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    by_title = {b.title: b.id for b in calibre_db.session.query(db.Books).all()}
    for name, public, titles in SHELVES:
        shelf = ub.Shelf(name=name, is_public=int(public), user_id=admin.id)
        ub.session.add(shelf)
        ub.session.commit()
        for order, title in enumerate(titles):
            shelf.books.append(ub.BookShelf(book_id=by_title[title], order=order))
    now = datetime.now(timezone.utc)
    for titles, status in ((READ, ub.ReadBook.STATUS_FINISHED), (IN_PROGRESS, ub.ReadBook.STATUS_IN_PROGRESS)):
        for title in titles:
            ub.session.add(ub.ReadBook(book_id=by_title[title], user_id=admin.id, read_status=status,
                                       last_time_started_reading=now, times_started_reading=1))
    ub.session.commit()


def _build_demo_app():
    """Everything a serving process needs: the Flask app, seeded users and stats."""
    app = _create_app()
    with app.app_context():
        _seed_users_and_shelves()
    from stats_seed import seed_stats
    seed_stats(str(DATA / "cwa.db"), str(LIBRARY / "metadata.db"))
    return app


def _watched_files():
    for root in (REPO / "cps", HERE):
        yield from root.rglob("*.py")


def _start_reload_watcher(interval=1.0, settle=2.0):
    """Restart this worker when a .py file under cps/ or dev/ui-demo/ changes.

    Polls mtimes, like werkzeug's stat reloader, because file events don't always cross
    bind mounts. SIGTERM ends the worker gracefully and gunicorn starts a fresh one: the
    same path an admin restart takes under gunicorn.
    """
    import signal
    import threading
    import time

    def snapshot():
        stamps = {}
        for f in _watched_files():
            try:
                stamps[f] = f.stat().st_mtime_ns
            except OSError:
                pass
        return stamps

    def watch():
        before = snapshot()
        while True:
            time.sleep(interval)
            now = snapshot()
            if now == before:
                continue
            # A checkout or fast-forward writes many files over a few seconds. Restarting
            # on the first one imports a half-written tree, so wait until nothing has
            # changed for `settle` seconds.
            quiet_since = time.monotonic()
            latest = now
            while time.monotonic() - quiet_since < settle:
                time.sleep(interval / 2)
                again = snapshot()
                if again != latest:
                    latest, quiet_since = again, time.monotonic()
            changed = sorted(str(f.relative_to(REPO)) for f in set(latest) | set(before)
                             if latest.get(f) != before.get(f))
            print(f"Backend reloading: {', '.join(changed[:3])} changed", flush=True)
            os.kill(os.getpid(), signal.SIGTERM)
            return

    threading.Thread(target=watch, name="demo-reload-watcher", daemon=True).start()


_MASTER_RESTART = {"wanted": False, "watching": False}


def _master_module_files():
    """Repo files of the modules this process has imported.

    The gunicorn master imports cps (and with it db, config_sql, paths...) when it loads
    cps.serve.CWAUvicornWorker, even with preload_app off. Workers are forked from it, so a
    worker restart alone keeps those modules at their old version: a new helper.py calling
    a new db.py function then fails with TypeError (covers broke this way in Dec 2026).
    """
    files = set()
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if path and path.endswith(".py"):
            try:
                resolved = Path(path).resolve()
            except OSError:
                continue
            if REPO in resolved.parents and ".venv" not in resolved.parts:
                files.add(resolved)
    return files


def _start_master_watcher(interval=1.0, settle=2.0):
    """In the gunicorn master: when a module the master itself imported changes, stop
    gunicorn and start the whole server again (see main), so new workers fork from
    fresh code."""
    import signal
    import threading
    import time

    if _MASTER_RESTART["watching"]:  # load_config runs again on a HUP
        return
    _MASTER_RESTART["watching"] = True

    def snapshot():
        stamps = {}
        for f in _master_module_files():
            try:
                stamps[f] = f.stat().st_mtime_ns
            except OSError:
                pass
        return stamps

    def watch():
        before = snapshot()
        while True:
            time.sleep(interval)
            now = snapshot()
            changed = [f for f in before if now.get(f) != before[f]]
            if not changed:
                before.update(now)  # modules imported since the last look
                continue
            time.sleep(settle)  # let a checkout finish writing
            names = ", ".join(str(f.relative_to(REPO)) for f in sorted(changed)[:3])
            print(f"Backend restarting gunicorn: {names} changed (loaded in the master)", flush=True)
            _MASTER_RESTART["wanted"] = True
            os.kill(os.getpid(), signal.SIGTERM)
            return

    threading.Thread(target=watch, name="demo-master-watcher", daemon=True).start()


def _load_error_app(error):
    """A bare ASGI app that answers every request with 503 and the load error."""
    body = ("CWA demo backend failed to load. It restarts when the code changes.\n\n"
            + error).encode()

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            return
        await send({"type": "http.response.start", "status": 503,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8"),
                                (b"retry-after", b"5")]})
        await send({"type": "http.response.body", "body": body})

    return app


def _serve_gunicorn(reload):
    """gunicorn supervising one uvicorn worker, the server CWA itself runs (cps/serve.py)."""
    from gunicorn.app.base import BaseApplication

    os.environ["CWA_SERVER_MANAGED"] = "gunicorn"  # admin restart/shutdown go through gunicorn

    class DemoApplication(BaseApplication):
        def load_config(self):
            host = f"[{HOST}]" if ":" in HOST else HOST
            options = {
                "bind": [f"{host}:{PORT}"],
                "workers": 1,  # one process owns the scheduler and task queue, as in CWA
                "worker_class": "cps.serve.CWAUvicornWorker",
                "timeout": int(os.environ.get("CWA_WORKER_TIMEOUT", "120")),
                "graceful_timeout": 5,
                "keepalive": 5,
                "preload_app": False,
                "accesslog": None,
                "errorlog": "-",
                "loglevel": "info",
                "control_socket_disable": True,  # gunicorn 25+; skipped where unknown
            }
            for key, value in options.items():
                if key in self.cfg.settings:
                    self.cfg.set(key, value)
            if reload:
                _start_master_watcher()  # load_config runs in the master

        def load(self):
            # Runs in the worker after the fork: the parent never opens a database.
            try:
                from cps.asgi import create_asgi_app, _release_sessions
                app = _build_demo_app()
                _release_sessions(app)
                asgi = create_asgi_app(app)
            except Exception:
                if not reload:
                    raise
                # gunicorn stops for good when a worker fails to boot. With the reloader
                # on, serve a 503 instead and restart once the code changes again.
                import traceback
                error = traceback.format_exc()
                print(f"\nCWA demo backend failed to load; waiting for a code change.\n{error}",
                      flush=True)
                _start_reload_watcher()
                return _load_error_app(error)
            if reload:
                _start_reload_watcher()
            print(f"\nCWA demo backend on http://{HOST}:{PORT}  (gunicorn + uvicorn; "
                  f"sign in: admin / admin123)\n", flush=True)
            return asgi

    try:
        DemoApplication().run()
    except SystemExit:
        if not _MASTER_RESTART["wanted"]:
            raise
    if _MASTER_RESTART["wanted"]:
        # Same process id, so the container and its restart policy don't notice.
        os.execv(sys.executable, [sys.executable] + sys.argv)


def _serve_werkzeug(reload):
    """The old single-threaded werkzeug dev server, kept behind CWA_DEMO_SERVER=werkzeug."""
    from werkzeug.serving import run_simple
    if reload and not os.environ.get("WERKZEUG_RUN_MAIN"):
        # The reloader's watcher process only spawns and restarts the serving child.
        run_simple(HOST, PORT, lambda environ, start_response: [], use_reloader=True, reloader_type="stat")
        return
    app = _build_demo_app()
    print(f"\nCWA demo backend on http://{HOST}:{PORT}  (werkzeug; sign in: admin / admin123)\n", flush=True)
    # threaded=False: the old server's sessions were shared process-wide.
    run_simple(HOST, PORT, app, threaded=False, use_reloader=reload, reloader_type="stat")


def main():
    reload = os.environ.get("CWA_DEMO_RELOAD", "1") == "1"
    if not (LIBRARY / "metadata.db").exists():
        _first_run_seed()  # in the parent: no app, no database sessions to carry across the fork
    server = os.environ.get("CWA_DEMO_SERVER", "gunicorn").lower()
    if server != "werkzeug":
        try:
            import gunicorn, uvicorn_worker, a2wsgi, fastapi  # noqa: F401
        except ImportError as e:
            # A venv built before requirements.txt gained the 5.0 server: keep the demo up.
            print(f"\n*** {e.name} is not installed; falling back to the werkzeug dev server. "
                  f"Reinstall requirements.txt to run gunicorn + uvicorn. ***\n", flush=True)
            server = "werkzeug"
    if server == "werkzeug":
        _serve_werkzeug(reload)
    else:
        _serve_gunicorn(reload)


if __name__ == "__main__":
    main()
