# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The wiki inside the web app: /wiki in the search bar, the panel, /wiki and the ? marks."""

import re

import pytest
from webapp_helpers import DESKTOP, PHONE

# The unit job collects this file too, on runners that may not have Playwright.
expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.webapp

WIDE = {"width": 1600, "height": 900}
IMPORT = "/admin/import/conversion"


def panel(page):
    return page.get_by_role("complementary", name="Wiki")


def mark(page, setting):
    """The ? beside a setting."""
    return page.locator("label").filter(has_text=re.compile(rf"^\s*{setting}")).locator("[data-wiki-help]")


def search_bar(page):
    return page.locator('header input[type="search"]')


def test_search_opens_the_wiki_beside_the_page(make_page, live_server):
    page = make_page(WIDE)
    page.goto(live_server + IMPORT)
    box = search_bar(page)
    box.fill("/wiki blank covers kobo")
    first = page.get_by_role("option").first
    expect(first).to_contain_text("covers can stay blank")
    box.press("Enter")
    expect(panel(page)).to_be_visible()
    expect(panel(page)).to_contain_text("Kobo")
    assert page.url.endswith(IMPORT), "the page underneath stays"
    # On a wide screen the page makes room instead of being covered.
    main = page.locator("main").bounding_box()
    assert main["x"] + main["width"] <= panel(page).bounding_box()["x"] + 1
    page.keyboard.press("Escape")
    expect(panel(page)).to_have_count(0)


def test_plain_search_offers_wiki_headings_after_the_rest(page, live_server):
    page.goto(live_server + "/")
    box = search_bar(page)
    box.fill("reverse proxy")
    expect(page.get_by_role("option", name=re.compile("Reverse proxy sign-in")).first).to_be_visible()


def test_mark_explains_a_setting_and_opens_its_section(make_page, live_server):
    page = make_page(WIDE)
    page.goto(live_server + IMPORT)
    help_mark = mark(page, "Target format")
    help_mark.hover()
    tip = page.locator("[popover]:popover-open")
    expect(tip).to_contain_text("EPUB, KEPUB, MOBI")
    help_mark.click()
    expect(panel(page).locator('[data-section="conversion"]')).to_be_in_viewport()
    expect(tip).to_have_count(0)


def test_mark_leaves_the_switch_alone_and_out_of_its_name(page, live_server):
    page.goto(live_server + IMPORT)
    switch = page.get_by_label("Auto-convert", exact=True)
    before = switch.is_checked()
    row = page.locator("label", has=switch)
    row.locator("[data-wiki-help]").click()
    expect(panel(page)).to_be_visible()
    assert switch.is_checked() == before
    page.keyboard.press("Escape")
    row.click(position={"x": 8, "y": 10})
    assert switch.is_checked() != before, "the label itself still works the switch"


def test_mark_works_from_the_keyboard(page, live_server):
    page.goto(live_server + IMPORT)
    help_mark = mark(page, "Target format")
    help_mark.wait_for()
    help_mark.focus()
    page.keyboard.press("Enter")
    expect(panel(page)).to_be_visible()
    page.keyboard.press("Escape")
    expect(panel(page)).to_have_count(0)
    expect(help_mark).to_be_focused()


def test_links_in_the_panel(make_page, live_server):
    page = make_page(WIDE)
    page.goto(live_server + "/admin/kobo")
    page.locator("h2", has_text="Book details from your columns").locator("xpath=..").locator("[data-wiki-help]").click()
    aside = panel(page)
    # A wiki link stays in the panel, and Back returns.
    aside.locator('a[data-wiki^="use/shelves"]').first.click()
    expect(aside.locator("header")).to_contain_text("Shelves and magic shelves")
    aside.get_by_role("button", name="Back").click()
    expect(aside.locator("header")).to_contain_text("Kobo")
    # "Settings → Kobo → ..." goes to that setting in the app; the panel stays.
    aside.locator("a.wiki-app", has_text="Kobo").last.click()
    expect(page).to_have_url(re.compile("/admin/kobo"))
    expect(aside).to_be_visible()


def test_wiki_pages(page, live_server):
    page.goto(live_server + "/wiki")
    expect(page.get_by_role("heading", level=1)).to_contain_text("wiki")
    page.locator("main").get_by_role("link", name=re.compile("^The library")).last.click()
    expect(page.get_by_role("heading", level=1, name="The library")).to_be_visible()
    image = page.locator(".wiki img").first
    image.scroll_into_view_if_needed()
    page.wait_for_function("() => document.querySelector('.wiki img').naturalWidth > 0")
    page.goto(live_server + "/wiki/devices/kobo#how-shelves-sync")
    expect(page.locator("#how-shelves-sync")).to_be_in_viewport()
    page.goto(live_server + "/wiki/no/such-page")
    expect(page.get_by_text("The wiki has no such page.")).to_be_visible()


def test_contents_stay_beside_the_page(make_page, live_server):
    page = make_page(DESKTOP)
    page.goto(live_server + "/wiki/devices/kobo")
    contents = page.get_by_role("navigation", name="Wiki contents")
    expect(contents.locator('[aria-current="page"]')).to_have_text("Kobo")
    expect(contents.locator('[aria-current="page"]')).to_be_in_viewport()
    contents.get_by_role("link", name="Before you start").click()
    expect(page).to_have_url(re.compile("#before-you-start$"))
    contents.get_by_role("link", name="Duplicates").first.click()
    expect(page.get_by_role("heading", level=1, name="Duplicates")).to_be_visible()
    expect(contents).to_be_visible()


def test_shelves_are_a_choice_that_sticks(make_page, live_server):
    page = make_page(DESKTOP)
    page.goto(live_server + "/wiki")
    views = page.get_by_role("group", name="Show the wiki as")
    expect(views.get_by_role("button", name="List")).to_have_attribute("aria-pressed", "true")
    views.get_by_role("button", name="Shelves").click()
    expect(page.locator(".volume").first).to_be_visible()
    page.reload()
    expect(page.locator(".volume").first).to_be_visible()
    # Pages read the same either way.
    page.get_by_role("link", name="The library", exact=True).click()
    expect(page.get_by_role("navigation", name="Wiki contents")).to_be_visible()


def test_search_button_fills_the_search_bar(page, live_server):
    page.goto(live_server + "/wiki")
    page.get_by_role("button", name="Search the wiki").click()
    box = search_bar(page)
    expect(box).to_have_value("/wiki ")
    expect(box).to_be_focused()
    expect(page.get_by_role("option").first).to_contain_text("What CWA is")


def test_no_request_leaves_the_server(page, live_server):
    outside = []
    page.on("request", lambda r: outside.append(r.url) if not r.url.startswith((live_server, "data:", "blob:")) else None)
    page.goto(live_server + "/wiki/use/library")
    page.locator(".wiki img").first.wait_for()
    assert outside == []


def test_on_a_phone(make_page, live_server):
    page = make_page(PHONE)
    page.goto(live_server + IMPORT)
    help_mark = mark(page, "Target format")
    help_mark.wait_for()
    # A finger has nothing to hover with: the first tap shows the text, its link the wiki.
    help_mark.dispatch_event("pointerdown", {"pointerType": "touch", "bubbles": True})
    help_mark.dispatch_event("click")
    tip = page.locator("[popover]:popover-open")
    expect(tip).to_be_visible()
    box = tip.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"]
    tip.get_by_role("button").click()
    aside = panel(page)
    expect(aside).to_be_visible()
    assert round(aside.bounding_box()["width"]) == PHONE["width"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    aside.get_by_role("button", name="Close the wiki").click()
    expect(aside).to_have_count(0)
    page.goto(live_server + "/wiki")
    page.locator("main").get_by_role("link", name=re.compile("^First run")).click()
    page.get_by_text("Contents", exact=True).click()
    page.get_by_role("navigation", name="Wiki contents").get_by_role("link", name="What CWA is").click()
    expect(page.get_by_role("heading", level=1, name="What CWA is")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_marks_on_accounts_and_libraries(page, live_server):
    page.goto(live_server + "/admin/libraries/new")
    mark(page, "Also add books that match rules").click()
    expect(panel(page).locator('[data-section="shared-libraries"]')).to_be_in_viewport()
    page.goto(live_server + "/admin/users/1")
    page.get_by_text(re.compile("^Hide books tagged")).locator("[data-wiki-help]").click()
    expect(panel(page)).to_contain_text("books with any of these tags never show")
