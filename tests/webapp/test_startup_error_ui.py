# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""An app that can't start says so and offers a reload, instead of an empty page."""

import re

import pytest

pytestmark = pytest.mark.webapp

NOTE = "#cwa-boot-error"


def test_a_startup_file_that_fails_shows_the_reason_and_a_retry(page, live_server):
    entry = re.compile(r"/_app/immutable/entry/app\.")
    page.route(entry, lambda route: route.abort())
    page.goto(live_server + "/")
    page.locator(NOTE).wait_for()
    text = page.locator(NOTE).inner_text()
    assert "/_app/immutable/entry/app." in text and "Couldn't reach the server" in text
    page.problems.errors.clear()  # expected: the file was refused above
    page.unroute(entry)
    page.locator(NOTE).get_by_role("button", name="Try again").click()
    page.get_by_role("link", name="Authors", exact=True).first.wait_for()
    assert page.locator(NOTE).count() == 0


def test_a_server_that_never_answers_shows_a_retry_until_the_app_draws(page, live_server):
    held = []
    page.clock.install()
    page.route(re.compile(r"/api/v1/auth/me$"), lambda route: held.append(route))
    with page.expect_request(re.compile(r"/api/v1/auth/me$")):
        page.goto(live_server + "/")
    page.clock.run_for(21000)
    page.locator(NOTE).wait_for()
    for route in held:
        route.continue_()
    page.get_by_role("link", name="Authors", exact=True).first.wait_for()
    assert page.locator(NOTE).count() == 0


def test_a_fault_while_drawing_shows_what_it_was(page, live_server):
    page.route(re.compile(r"/api/v1/books\?"), lambda route: route.fulfill(json={"items": None}))
    page.goto(live_server + "/")
    page.locator(NOTE).wait_for()
    text = page.locator(NOTE).inner_text()
    assert "Cannot read properties" in text and "Couldn't reach the server" not in text
    page.problems.errors.clear()


def test_an_error_that_does_not_stop_the_app_shows_nothing(page, live_server):
    page.add_init_script("Promise.reject(new Error('harmless'))")
    page.goto(live_server + "/")
    page.get_by_role("link", name="Authors", exact=True).first.wait_for()
    page.wait_for_timeout(1700)
    assert page.locator(NOTE).count() == 0
    page.problems.errors.clear()
