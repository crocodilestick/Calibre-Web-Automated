# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Filter button beside the sort menu: panel, active filters, address, saving as a magic shelf."""

import re

import pytest

from webapp_helpers import PHONE

pytestmark = pytest.mark.webapp


def _open(page):
    page.get_by_role("button", name=re.compile("^Filter")).click()
    return page.locator("#filter-panel")


def _tag(panel, name):
    return panel.get_by_role("group", name="Tags", exact=True).get_by_role("button", name=re.compile(name))


def test_filters_show_in_the_list_the_address_and_as_chips(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/")
    panel = _open(page)
    expect(_tag(panel, "Classic")).to_contain_text("2")
    # Two taps in a row: the second must not forget the first.
    _tag(panel, "Classic").click()
    panel.get_by_role("group", name="Language").get_by_role("button", name=re.compile("English")).click()
    expect(page).to_have_url(re.compile(r"\?tag=Classic&lang=eng$"))
    expect(page.locator("header p").first).to_have_text("1 book")
    chips = page.get_by_role("list", name="Active filters")
    expect(chips.get_by_role("button")).to_have_count(2)
    chips.get_by_role("button", name=re.compile("English")).click()
    expect(page.locator("header p").first).to_have_text("2 books")
    _tag(panel, "Classic").click()  # twice leaves the tag out
    expect(page).to_have_url(re.compile(r"\?notag=Classic$"))
    page.get_by_role("button", name="Clear all").click()
    expect(page).to_have_url(live_server + "/")


def test_a_filter_becomes_a_magic_shelf(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/?tag=Classic&read=unread")
    page.get_by_role("link", name="Save as magic shelf").click()
    expect(page.get_by_text("books match")).to_be_visible()
    expect(page.get_by_label("picked values")).to_contain_text("Classic")
    page.goto(live_server + "/search?q=dune&format=PDF")  # words can't be a rule
    expect(page.get_by_role("button", name="Clear all")).to_be_visible()
    expect(page.get_by_role("link", name="Save as magic shelf")).to_have_count(0)


def test_the_panel_fills_a_phone(page, live_server):
    from playwright.sync_api import expect
    page.set_viewport_size(PHONE)
    page.goto(live_server + "/")
    panel = _open(page)
    expect(panel).to_be_visible()
    assert panel.bounding_box() == {"x": 0, "y": 0, **PHONE}
    _tag(panel, "Classic").click()
    panel.get_by_role("button", name="Show 2 books").click()
    expect(panel).to_have_count(0)
    expect(page.locator("header p").first).to_have_text("2 books")


def test_half_stars_with_a_mouse(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/")
    panel = _open(page)
    stars = panel.locator("[data-star-input]")
    box = stars.bounding_box()
    left_of_four = {"x": box["width"] * 0.65, "y": box["height"] / 2}
    stars.click(position=left_of_four)
    expect(page).to_have_url(re.compile(r"\?stars=3\.5$"))
    expect(page.get_by_role("list", name="Active filters")).to_contain_text("3.5★ and up")
    stars.click(position=left_of_four)  # the same again takes it off
    expect(page).to_have_url(live_server + "/")


@pytest.mark.parametrize("width", [390, 800])
def test_half_stars_with_a_finger(browser, admin_state, live_server, width):
    from playwright.sync_api import expect
    ctx = browser.new_context(viewport={"width": width, "height": 800}, is_mobile=True, has_touch=True,
                              storage_state=admin_state)
    ctx.set_default_timeout(10000)
    page = ctx.new_page()
    page.goto(live_server + "/")
    panel = _open(page)
    stars = panel.locator("[data-star-input]")
    expect(stars).to_be_visible()
    page.wait_for_timeout(300)
    cdp = ctx.new_cdp_session(page)

    def touch(kind, *points):
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in points]})

    box = stars.bounding_box()
    x, y = box["x"] + box["width"] * 0.7, box["y"] + box["height"] / 2
    touch("touchStart", (x, y))
    touch("touchEnd")
    expect(page).to_have_url(re.compile(r"\?stars=4$"))

    touch("touchStart", (x, y))
    bubble = stars.locator("> span")
    for step in range(3, 60):
        touch("touchMove", (x - step * 3, y))
        page.wait_for_timeout(30)
        if bubble.inner_text().endswith(".5"):
            break
    page.wait_for_timeout(200)
    grown, frame = stars.locator("> div").bounding_box(), panel.bounding_box()
    assert grown["width"] > box["width"]
    assert frame["x"] <= grown["x"] and grown["x"] + grown["width"] <= frame["x"] + frame["width"]
    assert panel.evaluate("p => [...p.querySelectorAll('*')].every(e => !e.scrollLeft)")
    picked = bubble.inner_text()
    touch("touchEnd")
    expect(page).to_have_url(re.compile(rf"\?stars={re.escape(picked)}$"))
    ctx.close()
