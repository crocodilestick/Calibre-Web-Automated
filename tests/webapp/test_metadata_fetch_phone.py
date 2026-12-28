# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Fetch metadata window on a phone: it covers the visible screen, before and after a
search, and makes room for the on-screen keyboard. Applying a result never widens the page."""

import os

import pytest

from webapp_helpers import DESKTOP, PHONE

pytestmark = pytest.mark.webapp

RESULT = {
    "provider": "google", "id": "1", "title": "Emma", "authors": ["Jane Austen"], "url": "",
    "cover_url": None, "series": None, "series_index": None, "tags": ["Regency", "Matchmaking"],
    "publisher": "John Murray", "publishedDate": "1815-12-23", "languages": ["eng"],
    "language_names": ["English"], "rating": 4, "identifiers": {"isbn": "9780141439587"},
    "description": "Emma Woodhouse, handsome, clever, and rich, takes up matchmaking. " * 6,
    "source": {"id": "google", "description": "Google", "link": "", "name": "Google"},
}


def _shot(page, name):
    folder = os.environ.get("CWA_SCREENSHOT_DIR")
    if folder:
        page.screenshot(path=os.path.join(folder, name + ".png"))


def _open(page, live_server, size, results=()):
    page.set_viewport_size(size)
    page.route("**/api/v1/metadata/search", lambda route: route.fulfill(
        json={"results": list(results), "failed": [], "blocked": [], "providers": ["google"]}))
    page.goto(f"{live_server}/book/3/edit")
    page.get_by_role("button", name="Fetch metadata").first.click()
    dialog = page.get_by_role("dialog", name="Fetch metadata")
    dialog.wait_for()
    return dialog


def _keyboard(page, height, top=0):
    """Headless Chromium has no on-screen keyboard: report the viewport one would leave."""
    page.evaluate(
        """([height, top]) => {
            const vv = window.visualViewport;
            Object.defineProperty(vv, 'height', { value: height, configurable: true });
            Object.defineProperty(vv, 'offsetTop', { value: top, configurable: true });
            vv.dispatchEvent(new Event('resize'));
        }""", [height, top])


def test_covers_the_screen_and_makes_room_for_the_keyboard(page, live_server):
    dialog = _open(page, live_server, PHONE, [RESULT] * 6)
    screen = {"x": 0, "y": 0, **PHONE}
    assert dialog.bounding_box() == screen
    _shot(page, "fetch-phone-empty")

    dialog.get_by_role("button", name="Search", exact=True).click()
    dialog.get_by_role("button", name="Apply selected").first.wait_for()
    assert dialog.bounding_box() == screen
    _shot(page, "fetch-phone-results")

    _keyboard(page, 480, 40)
    assert dialog.bounding_box() == {"x": 0, "y": 40, "width": PHONE["width"], "height": 480}
    _shot(page, "fetch-phone-keyboard")
    # The results scroll inside what is left, down to the last one.
    last = dialog.get_by_role("button", name="Apply selected").last
    last.scroll_into_view_if_needed()
    box = last.bounding_box()
    assert 40 <= box["y"] and box["y"] + box["height"] <= 520

    _keyboard(page, PHONE["height"])
    assert dialog.bounding_box() == screen


def test_stays_a_centred_window_on_a_desktop(page, live_server):
    dialog = _open(page, live_server, DESKTOP)
    box = dialog.bounding_box()
    assert box["width"] < DESKTOP["width"] and box["height"] < DESKTOP["height"]
    assert abs(box["x"] * 2 + box["width"] - DESKTOP["width"]) <= 1
    assert abs(box["y"] * 2 + box["height"] - DESKTOP["height"]) <= 1
    _shot(page, "fetch-desktop")


@pytest.mark.parametrize("old", [
    "A long old value that does not fit on one line of a phone screen, " * 3 + "end",
    "Unbroken" * 20,
], ids=["sentence", "one-word"])
def test_applying_a_result_keeps_the_page_as_wide_as_the_phone(browser, admin_state, live_server, old):
    """The struck-through old value under a changed field is one long line. It has to be cut
    short: when it widened the form, phones zoomed out and the window over it grew too."""
    ctx = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True, storage_state=admin_state)
    ctx.set_default_timeout(10000)
    page = ctx.new_page()

    def long_values(route):
        resp = route.fetch()
        book = resp.json()
        book.update(title=old, title_sort=old, author_sort=old, description_html=f"<p>{old}</p>",
                    authors=[{**book["authors"][0], "name": old}], tags=[{"id": 1, "name": old}])
        route.fulfill(response=resp, json=book)

    def is_phone_wide():
        return page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]") == [PHONE["width"]] * 2

    page.route("**/api/v1/books/3", long_values)
    try:
        dialog = _open(page, live_server, PHONE, [{**RESULT, "tags": [old + "2", "Regency"]}])
        assert is_phone_wide()
        dialog.get_by_role("button", name="Search", exact=True).click()
        dialog.get_by_role("button", name="Apply selected").click()
        dialog.get_by_role("button", name="Applied").wait_for()
        _shot(page, "fetch-phone-applied")
        assert is_phone_wide()
        assert dialog.bounding_box()["width"] == PHONE["width"]

        dialog.get_by_role("button", name="Close").click()
        # Opens the Sort order group as well, which holds two more of these fields.
        page.locator("#f-title-sort").evaluate("el => { el.closest('details').open = true; }")
        page.locator("#f-title-sort").fill("Emma")
        page.get_by_role("button", name="Remove…").click()
        page.get_by_role("dialog").get_by_role("button", name="Delete").click()
        page.get_by_role("button", name="Delete for good").wait_for()
        _shot(page, "edit-phone-applied")
        assert is_phone_wide()
    finally:
        ctx.close()


def test_a_result_that_repeats_a_tag_still_applies(page, live_server):
    dialog = _open(page, live_server, PHONE, [{**RESULT, "tags": ["Regency", "Regency"]}])
    dialog.get_by_role("button", name="Search", exact=True).click()
    dialog.get_by_role("button", name="Apply selected").click()
    dialog.get_by_role("button", name="Applied").wait_for()
