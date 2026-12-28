# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Integrations > Calibre plugins: what works here, why the rest doesn't, and the warning."""

import pytest
from webapp_helpers import DESKTOP, PHONE

pytestmark = pytest.mark.webapp


def _row(name, group, why_not="", description=""):
    return {"name": name, "title": name, "version": "1.0", "author": "Someone", "description": description,
            "updated": "2026-12-01", "size": 40000, "link": "", "works": group == "works", "why_not": why_not,
            "group": group, "note": ""}


@pytest.fixture
def plugins(api_app, monkeypatch):
    from cps.api import calibre_plugins as api
    calls = []
    monkeypatch.setattr(api.cwa_paths, "find_calibre_tool", lambda name: "/calibre-debug")
    monkeypatch.setattr(api.cplug, "inventory",
                        lambda refresh=False: {"plugins": [], "problems": [], "notice": None, "error": None})
    rows = [_row("KFX Input", "works"), _row("Goodreads", "covered", "CWA has its own metadata sources")]
    rows += [_row(f"Button {n:02}", "desktop", "Adds to Calibre's desktop window") for n in range(35)]
    monkeypatch.setattr(api.plugin_catalogue, "catalogue",
                        lambda refresh=False: {"plugins": rows, "fetched": 1, "error": None})
    monkeypatch.setattr(api.plugin_catalogue, "install", lambda name: calls.append(name) or {
        "plugins": [], "problems": [], "notice": None, "error": None, "added": [name], "settings_files": 0})
    return calls


@pytest.mark.parametrize("size", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_the_page_explains_itself(make_page, live_server, plugins, size):
    page = make_page(size)
    page.goto(live_server + "/admin/integrations/plugins")
    for heading in ("Why most don't work here", "You install at your own risk", "Help us support more"):
        page.get_by_role("heading", name=heading).wait_for()
    page.get_by_role("button", name="Browse plugins").click()
    browser = page.get_by_role("region", name="Browse Calibre plugins")
    browser.get_by_role("button", name="Install KFX Input").wait_for()
    cards = browser.get_by_role("list").get_by_role("listitem")
    assert cards.count() == 1

    browser.get_by_role("button", name="CWA does this itself 1").click()
    browser.get_by_role("link", name="Settings › Metadata").wait_for()
    assert browser.get_by_role("button", name="Install").count() == 0

    browser.get_by_role("button", name="Need Calibre’s desktop app 35").click()
    browser.get_by_text("where that window never opens").wait_for()
    assert cards.count() == 30
    browser.get_by_role("button", name="Show 5 more of 5").click()
    assert cards.count() == 35

    browser.get_by_role("searchbox").fill("goodreads")
    browser.get_by_text("1 of 37 plugins match").wait_for()
    browser.get_by_text("CWA has its own metadata sources.").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not page.problems.errors, page.problems.errors


def test_the_first_install_asks(page, live_server, plugins):
    page.goto(live_server + "/admin/integrations/plugins")
    page.get_by_role("button", name="Browse plugins").click()
    page.get_by_role("button", name="Install KFX Input").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("You install it at your own risk").wait_for()
    assert plugins == []
    dialog.get_by_role("button", name="Install at my own risk").click()
    page.get_by_text("KFX Input is installed.").wait_for()
    assert plugins == ["KFX Input"]
