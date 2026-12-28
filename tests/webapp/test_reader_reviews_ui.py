# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Rating and reviewing a book on its page: a plain line until there is something to read,
then the tabs About and Reviews."""

import re

import pytest

pytestmark = pytest.mark.webapp

LONG = "\n\n".join(f"Paragraph {n}. " + "The moor is long and so is this. " * 8 for n in range(6))


@pytest.fixture(autouse=True)
def clean(api_app):
    from cps import ub

    def wipe():
        ub.session.rollback()
        ub.session.query(ub.ReaderReview).delete()
        ub.session.commit()
    wipe()
    yield
    wipe()


def _write(name, rating, text="", book_id=1, shared=True):
    from cps import calibre_db, db, ub
    user = ub.session.query(ub.User).filter(ub.User.name == name).one()
    uuid = calibre_db.session.query(db.Books.uuid).filter(db.Books.id == book_id).scalar()
    ub.session.add(ub.ReaderReview(user_id=user.id, book_id=book_id, book_uuid=uuid, rating=rating, text=text,
                                   shared=shared))
    ub.session.commit()


def _spot(page, star, side=0.5):
    """The middle (or another part) of a star, in the page."""
    # The stars move sideways when the font of the label before them arrives.
    page.locator("[data-star-input]").wait_for()
    page.evaluate("document.fonts.ready.then(() => null)")
    box = page.locator("[data-star-input]").bounding_box()
    return box["x"] + box["width"] / 5 * (star - 1 + side), box["y"] + box["height"] / 2


def _click_star(page, star, side):
    page.locator("[data-star-input]").scroll_into_view_if_needed()
    page.mouse.click(*_spot(page, star, side))


def _stored():
    from cps import ub
    ub.session.rollback()
    return [r.rating for r in ub.session.query(ub.ReaderReview)]


def test_half_stars_with_mouse_and_keys(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/book/1")
    _click_star(page, 4, side=0.25)
    expect(page.get_by_text("3.5 from 1 reader")).to_be_visible()
    slider = page.get_by_role("slider", name="Your rating")
    expect(slider).to_have_attribute("aria-valuetext", "3.5 stars")
    slider.press("ArrowRight")
    slider.press("ArrowRight")
    slider.press("ArrowRight")
    expect(page.get_by_text("5.0 from 1 reader")).to_be_visible()
    slider.press("Home")
    expect(page.get_by_text("Read it? Rate it.")).to_be_visible()
    assert _stored() == []


@pytest.fixture
def phone(browser, admin_state, live_server):
    """A phone's page, and a finger that sends real touches."""
    ctx = browser.new_context(viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True,
                              storage_state=admin_state)
    ctx.set_default_timeout(10000)
    page = ctx.new_page()
    page.goto(live_server + "/book/1")
    page.locator("[data-star-input]").scroll_into_view_if_needed()
    cdp = ctx.new_cdp_session(page)

    def touch(kind, *points):
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in points]})
    yield page, touch
    ctx.close()


def test_a_tap_gives_whole_stars_and_a_slide_halves(phone):
    from playwright.sync_api import expect
    page, touch = phone
    x, y = _spot(page, 3, side=0.2)
    touch("touchStart", (x, y))
    touch("touchEnd")
    expect(page.get_by_text("3.0 from 1 reader")).to_be_visible()

    x, y = _spot(page, 2)
    touch("touchStart", (x, y))
    for step in range(1, 12):
        touch("touchMove", (x + step * 7, y + 2))
    bubble = page.locator("[data-star-input] > span")
    expect(bubble).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    picked = bubble.inner_text()
    assert picked in ("2.5", "3", "3.5")
    while not picked.endswith(".5"):
        step += 1
        touch("touchMove", (x + step * 7, y + 2))
        page.wait_for_timeout(50)
        picked = bubble.inner_text()
    touch("touchEnd")
    expect(page.get_by_text(f"{picked} from 1 reader")).to_be_visible()
    expect(bubble).to_have_count(0)


def test_scrolling_over_the_stars_does_not_rate(phone):
    page, touch = phone
    before = page.evaluate("scrollY")
    x, y = _spot(page, 3)
    touch("touchStart", (x, y))
    for step in range(1, 15):
        touch("touchMove", (x + 1, y - step * 12 if y > 400 else y + step * 12))
        page.wait_for_timeout(16)
    touch("touchEnd")
    page.wait_for_timeout(600)
    assert page.evaluate("scrollY") != before
    assert _stored() == []


def test_stars_then_a_review(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/book/1")
    expect(page.get_by_text("Read it? Rate it.")).to_be_visible()
    expect(page.get_by_role("tab")).to_have_count(0)
    _click_star(page, 4, side=0.7)
    expect(page.get_by_text("4.0 from 1 reader")).to_be_visible()
    expect(page.get_by_role("tab")).to_have_count(0)  # stars alone need no tab

    page.get_by_role("button", name="Write a review").click()
    field = page.get_by_role("textbox", name="Your review")
    expect(field).to_be_focused()
    field.fill("Better than the film.")
    page.get_by_role("button", name="Save").click()
    tab = page.get_by_role("tab", name="Reviews")
    expect(tab).to_have_attribute("aria-selected", "true")
    panel = page.get_by_role("tabpanel", name="Reviews")
    expect(panel).to_contain_text("Better than the film.")

    # Half a review survives a look at another tab, and leaving asks first.
    panel.get_by_role("button", name="Edit").click()
    field.fill("Better than both films.")
    tab.press("ArrowLeft")
    expect(page.get_by_role("tab", name="About")).to_be_focused()
    expect(field).to_be_hidden()
    page.get_by_role("tab", name="About").press("ArrowRight")
    expect(field).to_have_value("Better than both films.")
    asked = []
    page.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    with page.expect_event("dialog"):  # the app asks a moment after the click
        page.get_by_role("link", name="The stacks").first.click()
    expect(field).to_have_value("Better than both films.")
    assert asked == ["Leave without saving your review?"]

    panel.get_by_role("button", name="Delete").click()
    panel.get_by_role("button", name="Yes, delete").click()
    expect(page.get_by_text("Read it? Rate it.")).to_be_visible()
    expect(page.get_by_role("tab")).to_have_count(0)


def test_what_others_wrote(page, live_server):
    from playwright.sync_api import expect
    _write("reader", 6, LONG)
    page.goto(live_server + "/book/1")
    expect(page.get_by_role("tab", name="About")).to_have_attribute("aria-selected", "true")
    page.get_by_role("button", name="3.0 from 1 reader").click()
    panel = page.get_by_role("tabpanel", name="Reviews")
    expect(panel.get_by_text("reader", exact=True)).to_be_visible()
    more = panel.get_by_role("button", name="Read more")
    height = panel.bounding_box()["height"]
    more.click()
    assert panel.bounding_box()["height"] > height + 200
    expect(panel.get_by_role("button", name="Show less")).to_be_visible()
    expect(panel.get_by_text("Read it? Rate it.")).to_be_visible()

    # Another book starts at About again; an administrator may delete it.
    page.goto(live_server + "/book/2")
    expect(page.get_by_text("Read it? Rate it.")).to_be_visible()
    page.goto(live_server + "/book/1")
    page.get_by_role("tab", name=re.compile("Reviews")).click()
    panel.get_by_role("button", name="Delete").click()
    panel.get_by_role("button", name="Yes, delete").click()
    expect(page.get_by_role("tab")).to_have_count(0)


def test_a_private_one_can_be_shared(page, live_server):
    from playwright.sync_api import expect
    _write("admin", 8, "From NextGen", shared=False)
    page.goto(live_server + "/book/1")
    expect(page.get_by_text("from 1 reader")).to_have_count(0)
    page.get_by_role("tab", name="Reviews").click()
    expect(page.get_by_text("Only you can see this.")).to_be_visible()
    page.get_by_role("button", name="Share it").click()
    expect(page.get_by_text("Only you can see this.")).to_have_count(0)
    expect(page.get_by_role("button", name="4.0 from 1 reader")).to_be_visible()
