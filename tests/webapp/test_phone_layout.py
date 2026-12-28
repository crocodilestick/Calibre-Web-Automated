# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Phone widths: the provider list on Settings > Metadata gives every row the same layout,
reordered by dragging or, after a tap on the handle, with arrows; the top bar fits."""

import os

import pytest

pytestmark = pytest.mark.webapp


def _names(rows):
    return rows.evaluate_all("rows => rows.map(r => r.dataset.id)")


@pytest.mark.parametrize("width", [320, 360, 412])
def test_provider_rows_on_a_phone(browser, admin_state, live_server, width):
    ctx = browser.new_context(viewport={"width": width, "height": 800}, is_mobile=True, has_touch=True,
                              storage_state=admin_state)
    ctx.set_default_timeout(10000)
    page = ctx.new_page()

    def shot(name):
        folder = os.environ.get("CWA_SCREENSHOT_DIR")
        if folder:
            page.locator(".rank-wrap").first.screenshot(path=os.path.join(folder, f"{name}-{width}.png"))

    try:
        page.goto(f"{live_server}/admin/metadata")
        rows = page.locator(".rank-wrap").first.locator("li[data-row]")
        rows.first.wait_for()
        assert page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]") == [width] * 2
        layout = rows.evaluate_all(
            """rows => rows.map(r => [r.offsetHeight, ...[r.querySelector('.drag-handle'),
                r.querySelector('label')].map(e => Math.round(e.getBoundingClientRect().left))])""")
        assert len({tuple(r) for r in layout}) == 1, layout
        assert rows.evaluate_all("rows => rows.every(r => { const n = r.querySelector('.truncate'); return n.scrollWidth <= n.clientWidth; })")
        shot("rank")

        before = _names(rows)
        up = rows.nth(1).get_by_role("button", name="Move ", exact=False).first
        assert not up.is_visible()
        rows.nth(1).locator(".drag-handle").tap()
        shot("rank-arrows")
        up.tap()
        assert _names(rows) == [before[1], before[0], *before[2:]]
        # The arrows stay with the moved row; a second tap on its handle puts the switch back.
        rows.first.locator(".drag-handle").tap()
        assert rows.first.locator("label").is_visible()

        box = rows.first.locator(".drag-handle").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        step = rows.first.bounding_box()["height"]
        touch = ctx.new_cdp_session(page)
        touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        for part in range(1, 7):
            touch.send("Input.dispatchTouchEvent",
                       {"type": "touchMove", "touchPoints": [{"x": x, "y": y + step * 1.3 * part / 6}]})
        shot("rank-drag")
        touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.wait_for_timeout(100)
        assert _names(rows) == before
        assert rows.nth(1).locator("label").is_visible()  # a drag is not a tap
    finally:
        ctx.close()


@pytest.mark.parametrize("width", [320, 360, 412])
def test_top_bar_fits_a_phone(browser, admin_state, live_server, width):
    ctx = browser.new_context(viewport={"width": width, "height": 800}, is_mobile=True, storage_state=admin_state)
    page = ctx.new_page()
    try:
        page.goto(f"{live_server}/admin/metadata")
        page.get_by_role("button", name="Log out").first.wait_for()
        assert page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]") == [width] * 2
        if width >= 360:  # the name stays on one line
            assert page.locator("header a").first.bounding_box()["height"] < 30
        folder = os.environ.get("CWA_SCREENSHOT_DIR")
        if folder:
            page.screenshot(path=os.path.join(folder, f"topbar-{width}.png"), clip={"x": 0, "y": 0, "width": width, "height": 110})
    finally:
        ctx.close()


def test_mobile_menu_keyboard_focus(make_page, live_server):
    from playwright.sync_api import expect

    page = make_page({"width": 320, "height": 800})
    page.goto(live_server)
    opener = page.get_by_role("button", name="Open menu")
    opener.press("Enter")

    menu = page.get_by_role("dialog", name="Menu")
    expect(menu.locator("aside").get_by_role("button", name="Close menu")).to_be_focused()
    opener.evaluate("button => button.focus()")
    page.keyboard.press("Tab")
    expect(menu.locator(":focus")).to_have_count(1)

    page.keyboard.press("Escape")
    expect(menu).not_to_be_visible()
    expect(opener).to_be_focused()

    opener.press("Enter")
    expect(menu).to_be_visible()
    page.mouse.click(319, 400)
    expect(menu).not_to_be_visible()
    opener.press("Enter")
    menu.get_by_role("link", name="Search", exact=True).press("Enter")
    expect(page).to_have_url(f"{live_server}/search")
    expect(menu).not_to_be_visible()


@pytest.mark.parametrize("path", ["/", "/recap", "/stats", "/settings", "/admin/updates", "/admin/view", "/admin/stats"])
def test_page_fits_a_phone(browser, admin_state, live_server, path):
    ctx = browser.new_context(viewport={"width": 360, "height": 800}, is_mobile=True, storage_state=admin_state)
    page = ctx.new_page()
    try:
        page.goto(f"{live_server}{path}")
        page.get_by_role("button", name="Log out").first.wait_for()
        page.wait_for_load_state("networkidle")
        assert page.evaluate("() => document.documentElement.scrollWidth") == 360
    finally:
        ctx.close()


def test_the_open_settings_tab_is_in_view(browser, admin_state, live_server):
    ctx = browser.new_context(viewport={"width": 360, "height": 800}, is_mobile=True, storage_state=admin_state)
    page = ctx.new_page()
    try:
        page.goto(f"{live_server}/admin/updates")
        tab = page.locator("nav a[aria-current=page]", has_text="Updates").first
        tab.wait_for()
        page.wait_for_timeout(500)
        box = tab.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 360
    finally:
        ctx.close()
