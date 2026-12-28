# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Hardcover matches waiting for review, on the Review page and in Settings > Hardcover."""

import json
import re

import pytest

pytestmark = pytest.mark.webapp


def _candidate(cid, title, author):
    return {"id": cid, "title": title, "authors": [author], "url": f"https://hardcover.app/books/{cid}",
            "cover": "", "identifiers": {"hardcover-id": cid}}


@pytest.fixture
def matches(api_app):
    from cps import calibre_db, db, ub
    ub.session.query(ub.HardcoverMatchQueue).delete()
    for book_id, title in ((1, "Dune"), (3, "Emma")):
        ub.session.add(ub.HardcoverMatchQueue(
            book_id=book_id, book_title=title, book_authors="Someone", search_query=title, reviewed=0,
            hardcover_results=json.dumps([_candidate(f"{book_id}01", title, "Someone Else"),
                                          _candidate(f"{book_id}02", title + " again", "Someone")]),
            confidence_scores=json.dumps([
                [0.5, "Different author: Possible match: title exact match (1.00), some authors match (0.20)"],
                [0.4, "Low confidence: title partial match (0.50), all authors match (1.00)"]]),
            created_at=f"2026-01-0{book_id}T00:00:00"))
    ub.session.commit()
    yield
    for session in (ub.session, calibre_db.session):
        session.rollback()
    calibre_db.session.query(db.Identifiers).filter(db.Identifiers.type == "hardcover-id",
                                                    db.Identifiers.val.in_(["102", "301"])).delete()
    calibre_db.session.commit()
    ub.session.query(ub.HardcoverMatchQueue).delete()
    ub.session.commit()


def _actions():
    from cps import ub
    ub.session.rollback()
    ub.session.expire_all()
    return {m.book_id: (m.review_action, m.selected_result_id) for m in ub.session.query(ub.HardcoverMatchQueue)}


def test_accept_and_reject_on_the_review_page(page, live_server, matches):
    page.goto(live_server + "/admin/review")
    tab = page.get_by_role("navigation", name="Views").get_by_role("link", name=re.compile("^Hardcover"))
    tab.get_by_text("2").wait_for()
    tab.click()
    cards = page.get_by_role("list", name="Matches to review").locator("> li")
    dune = cards.filter(has=page.get_by_role("heading", name="Dune", exact=True, level=3))
    dune.get_by_text("Different author").wait_for()
    dune.get_by_role("button", name="Accept Dune again by Someone").click()
    page.get_by_text("Saved the Hardcover ID of “Dune again” on “Dune”.").wait_for()
    dune.wait_for(state="detached")
    tab.get_by_text("1").wait_for()
    cards.get_by_role("button", name="None of these").click()
    page.get_by_text("No matches are waiting.").wait_for()
    assert _actions() == {1: ("accept", "102"), 3: ("reject", None)}


def test_reject_all_in_settings(page, live_server, matches):
    page.goto(live_server + "/admin/hardcover")
    page.get_by_text("2 matches waiting").wait_for()
    page.get_by_role("button", name="Reject all").click()
    page.get_by_role("dialog").get_by_role("button", name="Reject all").click()
    page.get_by_text("Rejected 2 matches.").wait_for()
    assert {action for action, _ in _actions().values()} == {"reject"}


def test_cards_fit_a_phone(make_page, live_server, matches):
    page = make_page({"width": 360, "height": 740})
    page.goto(live_server + "/admin/review/hardcover")
    page.get_by_role("button", name="None of these").first.wait_for()
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
