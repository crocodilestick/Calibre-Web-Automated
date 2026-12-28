# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The next book of a series on the Upcoming, series and book pages. The news is put in the database."""

from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.webapp

NEXT = "Children of Dune"
SOON = (date.today() + timedelta(days=400)).isoformat()


@pytest.fixture
def dune(api_app, monkeypatch):
    import cwa_external_downloads as d
    import cwa_series_news as store
    from cps import calibre_db, db, ub
    from cps.api import series_news
    monkeypatch.setattr(series_news, "_hardcover", lambda: (object(), None))

    def clear():
        with store._connect() as con:
            for table in ("cwa_series", "cwa_series_news", "cwa_series_choices", "cwa_series_hidden", "cwa_series_state"):
                con.execute("DELETE FROM " + table)
        with d._connect() as con:
            con.execute("DELETE FROM cwa_external_downloads")
        for user in ub.session.query(ub.User).all():
            user.view_settings = {k: v for k, v in (user.view_settings or {}).items() if k != "series_news"}
        ub.session.commit()
    clear()
    with api_app.app_context():
        series = calibre_db.session.query(db.Series.id).filter(db.Series.name == "Dune").scalar()
        calibre_db.session.rollback()
    store.sync({series: "Dune"})
    store.set_match({series: 77})
    store.store(series, [])
    store.store(series, [{"provider_id": "300", "title": NEXT, "authors": ["Frank Herbert"], "cover": None, "position": 3,
                          "release_date": SOON, "date_rough": 0, "date_source": "hardcover"}])
    store.set_state("last", store.now())
    yield series
    clear()


def test_add_from_the_upcoming_page(page, live_server, dune):
    page.goto(live_server + "/")
    nav = page.get_by_role("navigation", name="Library")
    nav.get_by_text("1 new in your series").wait_for(state="attached")
    page.goto(live_server + "/upcoming")
    news = page.get_by_role("region", name="Next in your series")
    row = news.get_by_role("listitem").filter(has_text=NEXT)
    row.get_by_text("New", exact=True).wait_for()
    assert "Dune 3" in row.inner_text()
    nav.get_by_text("1 new in your series").wait_for(state="detached")

    row.get_by_role("button", name="Add").click()
    mine = page.get_by_role("list", name="Your list")
    mine.get_by_text(NEXT).wait_for()
    news.get_by_text("No new books announced.").wait_for()
    news.get_by_role("button", name="Undo").click()
    row.wait_for()
    assert not mine.is_visible()

    row.get_by_role("button", name="Not interested").click()
    news.get_by_text("won’t be shown again").wait_for()
    page.reload()
    news.get_by_text("No new books announced.").wait_for()


def test_which_series_is_remembered(page, live_server, dune):
    page.goto(live_server + "/upcoming")
    news = page.get_by_role("region", name="Next in your series")
    news.get_by_label("Which series to show").select_option("follow")
    news.get_by_text("No new books announced. Open a series").wait_for()
    page.goto("%s/browse/series/%d" % (live_server, dune))
    switch = page.get_by_role("switch", name="Tell me about new books")
    assert not switch.is_checked() and not page.get_by_text(NEXT).count()
    page.get_by_text("Tell me about new books").click()
    page.get_by_role("list", name="Next in this series").get_by_text(NEXT).wait_for()
    page.goto(live_server + "/upcoming")
    news.get_by_text(NEXT).first.wait_for()
    assert news.get_by_label("Which series to show").input_value() == "follow"


def test_follow_switch_goes_back_when_saving_fails(page, live_server, dune):
    from playwright.sync_api import expect
    page.goto("%s/browse/series/%d" % (live_server, dune))
    switch = page.get_by_role("switch", name="Tell me about new books")
    expect(switch).to_be_checked()  # every series counts until you choose
    page.route("**/api/v1/**", lambda route: route.abort() if route.request.method != "GET" else route.continue_())
    page.get_by_text("Tell me about new books").click()
    page.get_by_text("Could not reach the server.").wait_for()
    expect(switch).to_be_checked()


@pytest.mark.parametrize("width", [390, 1280, 1800])
def test_at_the_end_of_the_series(page, live_server, dune, width):
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(live_server + "/book/1")
    page.get_by_role("button", name="Next: " + NEXT).click()
    mine = page.get_by_role("list", name="Next in this series")
    mine.get_by_role("button", name="Add %s to Upcoming" % NEXT).click()
    mine.get_by_role("link", name="On your Upcoming list").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto("%s/browse/series/%d" % (live_server, dune))
    mine.get_by_role("link", name="On your Upcoming list").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
