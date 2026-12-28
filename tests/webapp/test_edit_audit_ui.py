# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The book edit page: custom columns, and typing while a save is running."""

import re

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.webapp


def _save(page):
    page.get_by_role("button", name="Save changes").click()


def test_custom_columns(page, live_server):
    page.goto(live_server + "/book/3/edit")
    pages = page.get_by_label("Pagecount", exact=True)
    pages.fill("many")
    _save(page)
    page.get_by_text("Pagecount: Expected a number").wait_for()
    pages.fill("412")
    page.get_by_label("Genre", exact=True).fill("Noir")
    _save(page)
    page.get_by_text("Saved.", exact=True).wait_for()
    page.reload()
    expect(pages).to_have_value("412")
    expect(page.get_by_label("Genre", exact=True)).to_have_value("Noir")
    pages.fill("")
    page.get_by_label("Genre", exact=True).fill("")
    _save(page)
    page.get_by_text("Saved.", exact=True).wait_for()
    page.reload()
    expect(pages).to_have_value("")


def test_typing_while_a_save_runs_is_kept(page, live_server):
    page.goto(live_server + "/book/3/edit")
    waiting = []
    page.route(re.compile(r"/api/v1/books/3$"),
               lambda route: waiting.append(route) if route.request.method == "PATCH" else route.continue_())
    publisher, number = page.locator("#f-publisher"), page.locator("#f-index")
    before = number.input_value()
    publisher.fill("Audit House")
    _save(page)
    page.get_by_role("button", name="Saving…").wait_for()
    number.fill("7")
    # "Saving…" shows at once, but the save itself goes out only after the CSRF token has come back
    for _ in range(100):
        if waiting:
            break
        page.wait_for_timeout(50)
    waiting[0].continue_()
    page.get_by_text("Saved.", exact=True).wait_for()
    expect(number).to_have_value("7")
    expect(page.get_by_text("1 unsaved change")).to_be_visible()
    page.unroute_all()
    number.fill(before)
    publisher.fill("")
    _save(page)
    page.get_by_text("Saved.", exact=True).wait_for()
