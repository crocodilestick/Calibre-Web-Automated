# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A new server's first library, and the app behind a proxy that serves CWA under /cwa."""

import threading

import pytest

from webapp_helpers import login

pytestmark = pytest.mark.webapp

PAGES = ["/", "/books", "/book/1", "/book/1/edit", "/search?q=a", "/shelves", "/browse/authors", "/settings",
         "/tasks", "/admin", "/admin/users", "/admin/server", "/read/1?format=EPUB"]


@pytest.fixture
def no_library(live_server, monkeypatch):
    """The server as it is before a library is chosen. The seeded library stays in place: what a
    save would switch to is recorded."""
    from cps import admin, config
    applied = []

    def apply(form):
        applied.append(form.get("config_calibre_dir"))
        config.db_configured = True
        return None, None, None
    monkeypatch.setattr(config, "db_configured", False)
    monkeypatch.setattr(admin, "apply_db_configuration", apply)
    return applied


def test_a_new_server_asks_for_a_library_and_creates_it(make_page, live_server, no_library, tmp_path):
    page = make_page(logged_in=False)
    page.goto(live_server + "/")
    page.locator("input[name=username]").wait_for()
    login(page, live_server)
    page.wait_for_url("**/setup")

    # A folder without a library can't be opened as one.
    folder = tmp_path / "books"
    page.get_by_label("I have a Calibre library").check()
    page.locator("#library-path").fill(str(folder))
    page.get_by_role("button", name="Open this library").click()
    page.get_by_role("alert").filter(has_text="There is no metadata.db in this folder").wait_for()
    assert no_library == []

    page.get_by_label("Start a new, empty library").check()
    page.get_by_role("button", name="Create the library").click()
    page.wait_for_url(lambda url: "/setup" not in url)
    page.get_by_role("link", name="Authors", exact=True).first.wait_for()
    assert no_library == [str(folder)] and (folder / "metadata.db").is_file()
    # Without a library, the API answers 503: that is what leads to the setup.
    assert [e for e in page.problems.errors if not e.endswith("-> 503")] == []


@pytest.fixture(scope="module")
def prefixed(live_server, api_app):
    """The app as a proxy at /cwa passes it on, and every request that missed the prefix."""
    from werkzeug.serving import make_server
    missed = []

    def proxy(environ, start_response):
        if not environ["PATH_INFO"].startswith("/cwa"):
            missed.append(environ["PATH_INFO"])
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"outside /cwa"]
        environ["HTTP_X_SCRIPT_NAME"] = "/cwa"
        return api_app(environ, start_response)

    server = make_server("127.0.0.1", 0, proxy, threaded=False)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/cwa", missed
    server.shutdown()
    thread.join(timeout=10)


def test_the_app_stays_under_a_path_prefix(make_page, prefixed):
    base, missed = prefixed
    page = make_page(logged_in=False)
    page.goto(base + "/")
    page.locator("input[name=username]").wait_for()
    login(page, base)
    page.wait_for_url(lambda url: "/login" not in url)
    for path in PAGES:
        page.goto(base + path)
        page.wait_for_load_state("networkidle")
        outside = page.eval_on_selector_all(
            "a[href], img[src], iframe[src], form[action]",
            "els => els.map(e => e.getAttribute('href') || e.getAttribute('src') || e.getAttribute('action'))"
            ".filter(u => u.startsWith('/') && !u.startsWith('/cwa/'))")
        assert not outside, (path, outside)
        assert page.locator("body").inner_text().strip(), path
    assert [p for p in missed if p != "/favicon.ico"] == []
    assert not page.problems.errors
