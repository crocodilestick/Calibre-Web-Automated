# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The app in another language, and the way to Weblate."""

import re

import pytest

pytestmark = pytest.mark.webapp

WEBLATE = "https://hosted.weblate.org/projects/calibre-web-automated/"


@pytest.fixture
def german(page, api_app):
    """What /i18n.js answers someone reading CWA in German."""
    from cps import web_messages
    body = "window.__cwa_i18n={};document.documentElement.lang='de';".format(web_messages.payload("de"))
    page.route("**/i18n.js", lambda route: route.fulfill(content_type="text/javascript", body=body))
    # The signed-in account is English; an app in another language than its account reloads.
    page.route(re.compile(r"/api/v1/auth/me$"),
               lambda route: route.fulfill(json={**route.fetch().json(), "locale": "de"}))
    return page


def test_the_app_in_german_asks_for_corrections_until_hidden(german, live_server):
    german.goto(live_server + "/")
    german.get_by_role("link", name="Autoren", exact=True).first.wait_for()
    link = german.get_by_role("link", name="auf Weblate korrigieren")
    link.wait_for()
    assert link.get_attribute("href") == WEBLATE
    german.locator("aside", has=link).get_by_role("button").click()
    link.wait_for(state="detached")
    german.reload()
    german.get_by_role("link", name="Autoren", exact=True).first.wait_for()
    assert link.count() == 0


def test_english_shows_the_link_by_the_language_setting_only(page, live_server):
    page.goto(live_server + "/")
    page.get_by_role("link", name="Authors", exact=True).first.wait_for()
    assert page.locator(f'a[href="{WEBLATE}"]').count() == 0
    page.goto(live_server + "/settings")
    assert page.get_by_role("link", name="Help translate CWA").get_attribute("href") == WEBLATE


def test_wiki_marks_know_translated_settings(german, live_server):
    german.goto(live_server + "/settings")
    label = german.locator("label", has_text="Sprache der Benutzeroberfläche").first
    label.wait_for()
    mark = label.locator("[data-wiki-help]")
    mark.wait_for()
    mark.click()
    german.get_by_role("complementary").filter(has=german.locator("[data-section]")).first.wait_for()


def test_the_wiki_is_in_german_too(german, live_server):
    german.goto(live_server + "/wiki/security/libraries#children")
    german.get_by_role("heading", name="Kinder", exact=True).first.wait_for()
    # Sections keep their English address, and a path into the app still leads there.
    assert german.locator("#children h2").inner_text() == "Kinder"
    german.locator("#children a.wiki-app[href='/admin/libraries']").first.wait_for()
    german.goto(live_server + "/settings")
    label = german.locator("label", has_text="Sprache der Benutzeroberfläche").first
    label.locator("[data-wiki-help]").hover()
    german.locator("[popover]", has_text="Sprache").wait_for()


def test_read_the_button_is_not_read_the_status(german, live_server):
    german.goto(live_server + "/book/1")
    german.get_by_role("link", name="Lesen", exact=False).first.wait_for()
    assert "##" not in german.locator("body").inner_text()


def test_hints_for_translators_stay_out_of_the_english_page(page, live_server):
    page.goto(live_server + "/book/1")
    page.get_by_role("link", name="Read", exact=False).first.wait_for()
    assert "##" not in page.locator("body").inner_text()
