# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Every main page of the web app loads cleanly on desktop and phone widths."""

from pathlib import Path

import pytest

from webapp_helpers import DESKTOP, PHONE, login

pytestmark = pytest.mark.webapp

ADMIN_ROUTES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "routes" / "(app)" / "admin"
ADMIN_PAGES = sorted("/admin/" + f.parent.relative_to(ADMIN_ROUTES).as_posix() for f in ADMIN_ROUTES.rglob("+page.svelte")
                     if "[" not in f.parent.as_posix()) \
    if ADMIN_ROUTES.is_dir() else []

PAGES = [
    "/",
    "/book/1",
    "/book/1/edit",
    "/shelves",
    "/shelves/{private}",
    "/magic-shelves/new",
    "/settings",
    "/settings/koreader",
    "/settings/koreader/manual",
    "/settings/koreader/apps",
    "/settings/koreader/devices",
    "/browse/authors/1",
    "/magic-shelves",
    *ADMIN_PAGES,
    "/tasks",
    "/upload",
    "/browse/authors",
    "/search?q=dune",
    "/?read=unread&tag=Classic&stars=1",
    "/lists/archived",
    "/lists/hot",
    "/lists/rated",
    "/lists/discover",
    "/lists/read",
    "/lists/unread",
    "/lists/downloads",
    "/table",
]

ERROR_TITLES = ("Error ", "Not found", "Forbidden", "Offline", "Log in")

# Elements sticking out past the viewport, ignoring ones inside intentional scrollers.
OVERFLOW_JS = """() => [...document.querySelectorAll('body *')]
  .filter(e => e.getBoundingClientRect().right > innerWidth + 1)
  .filter(e => { for (let p = e.parentElement; p; p = p.parentElement) {
      const o = getComputedStyle(p).overflowX; if (o !== 'visible') return false; } return true; })
  .slice(0, 5)
  .map(e => e.tagName.toLowerCase() + '.' + String(e.className).slice(0, 80) + ' "' + (e.textContent || '').trim().slice(0, 40) + '"')"""


def test_login(make_page, live_server):
    pg = make_page(logged_in=False)
    login(pg, live_server)
    pg.wait_for_url(lambda u: "/login" not in u)
    assert pg.url == live_server + "/"
    assert not pg.problems.errors, pg.problems.errors


def test_login_wrong_password_shows_error(make_page, live_server):
    pg = make_page(logged_in=False)
    login(pg, live_server, password="definitely-wrong")
    alert = pg.locator("form [role=alert]")
    alert.wait_for()
    assert alert.inner_text().strip()
    assert "/login" in pg.url
    assert not pg.problems.errors, pg.problems.errors


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
@pytest.mark.parametrize("path", PAGES)
def test_page_loads(make_page, live_server, shelves, path, viewport, monkeypatch):
    pg = make_page(viewport)
    pg.goto(live_server + path.format(**shelves))
    pg.wait_for_load_state("networkidle")
    pg.wait_for_timeout(200)

    assert "/login" not in pg.url, f"redirected to {pg.url}"
    title = pg.title()
    assert not title.startswith(ERROR_TITLES), f"error page: {title!r}"
    assert not pg.problems.errors, pg.problems.errors
    if viewport == PHONE:
        width = pg.evaluate("document.documentElement.scrollWidth")
        assert width <= viewport["width"] + 1, f"page is {width}px wide: {pg.evaluate(OVERFLOW_JS)}"

