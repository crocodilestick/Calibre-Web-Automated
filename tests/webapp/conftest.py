# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Browser tests for the SvelteKit web app (frontend/build) served by the real Flask app.

Reuses the seeded library and users from tests/api/conftest.py, serves the app with a
single-threaded werkzeug server on a free port, and drives it with Playwright's sync API.
Skips when the frontend is not built or Playwright is not installed.
"""

import importlib.util
import os
import socket
import sys
import threading
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FRONTEND_BUILD = REPO / "frontend" / "build"
LOCAL_CHROMIUM = "/opt/pw-browsers/chromium"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from webapp_helpers import DESKTOP, login  # noqa: E402


def _load_api_conftest():
    """tests/api/conftest.py as a module, reusing the copy pytest already imported."""
    path = str(REPO / "tests" / "api" / "conftest.py")
    for mod in list(sys.modules.values()):
        if getattr(mod, "__file__", None) == path:
            return mod
    spec = importlib.util.spec_from_file_location("cwa_tests_api_conftest", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_api = _load_api_conftest()
shelves = _api.shelves
_create_api_app = getattr(_api.api_app, "__wrapped__", _api.api_app)  # the undecorated generator


@pytest.fixture(scope="session")
def api_app():
    """The seeded app from tests/api. In a run that also includes tests/api, the app that
    tests/api's fixture already built is reused (the Flask app is a process-wide singleton
    and cannot be set up twice)."""
    cps = sys.modules.get("cps")
    existing = getattr(cps, "app", None)
    if existing is not None and existing.config.get("TESTING") and "api_v1" in existing.blueprints:
        yield existing
        return
    yield from _create_api_app()


def _missing_requirement():
    if not (FRONTEND_BUILD / "index.html").is_file():
        return "frontend/build/index.html is missing (run `npm run build` in frontend/)"
    if importlib.util.find_spec("playwright") is None:
        return "playwright is not installed"
    return None


@pytest.fixture(scope="session", autouse=True)
def _webapp_requirements():
    reason = _missing_requirement()
    if reason:
        pytest.skip(reason)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def live_server(api_app):
    """Base URL of the app (API + built SPA) on a background werkzeug server."""
    from werkzeug.serving import WSGIRequestHandler, make_server
    from cps import spa

    class Handler(WSGIRequestHandler):
        # Chromium opens spare connections and may send nothing on them. With one request at a
        # time, such a connection would hold up every other one until the browser closes it.
        timeout = 0.5

    mp = pytest.MonkeyPatch()
    mp.setattr(spa, "FRONTEND_DIR", str(FRONTEND_BUILD))
    mp.setitem(api_app.config, "WTF_CSRF_ENABLED", True)
    # threaded=False: concurrent requests race on the shared SQLite sessions in this harness.
    server = make_server("127.0.0.1", _free_port(), api_app, threaded=False, request_handler=Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=10)
        mp.undo()


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    kwargs = {"args": ["--no-sandbox"]}
    if os.path.exists(LOCAL_CHROMIUM):
        kwargs["executable_path"] = LOCAL_CHROMIUM
    with sync_playwright() as p:
        b = p.chromium.launch(**kwargs)
        yield b
        b.close()


@pytest.fixture(scope="session")
def admin_state(browser, live_server):
    """Storage state of a signed-in admin, so each test starts logged in."""
    ctx = browser.new_context(viewport=DESKTOP)
    page = ctx.new_page()
    login(page, live_server)
    page.wait_for_url(lambda u: "/login" not in u, timeout=10000)
    state = ctx.storage_state()
    ctx.close()
    return state


class PageProblems:
    """Uncaught page errors and 5xx API responses seen by a page."""

    def __init__(self, page):
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(f"page error: {e}"))
        page.on("response", self._response)

    def _response(self, resp):
        if "/api/" in resp.url and resp.status >= 500:
            self.errors.append(f"{resp.request.method} {resp.url} -> {resp.status}")

    def clear(self):
        self.errors.clear()


def _new_page(browser, viewport, storage_state=None):
    ctx = browser.new_context(viewport=viewport, storage_state=storage_state)
    ctx.set_default_timeout(10000)
    page = ctx.new_page()
    page.problems = PageProblems(page)
    return ctx, page


@pytest.fixture
def page(browser, admin_state):
    """A desktop page signed in as admin; fails the test on page errors or 5xx API responses."""
    ctx, pg = _new_page(browser, DESKTOP, admin_state)
    yield pg
    problems = list(pg.problems.errors)
    ctx.close()
    assert not problems, problems


@pytest.fixture
def make_page(browser, admin_state):
    """Factory for pages at a given viewport; signed out when logged_in=False."""
    contexts = []

    def make(viewport=DESKTOP, logged_in=True):
        ctx, pg = _new_page(browser, viewport, admin_state if logged_in else None)
        contexts.append(ctx)
        return pg

    yield make
    for ctx in contexts:
        ctx.close()
