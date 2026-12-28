# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Duplicates tab and the Duplicates view of the Review tab, on a stubbed list."""

import json
import re

import pytest

pytestmark = pytest.mark.webapp


def _book(book_id, fmt):
    return {"id": book_id, "title": "Emma", "authors": ["Jane Austen"], "formats": [fmt], "cover_url": None,
            "date_added": "2026-01-03T10:00:00Z", "format_origins": {}}


LIST = {
    "items": [{"group_hash": "a" * 32, "title": "Emma", "author": "Jane Austen", "count": 2,
               "doubt": "unknown_language", "books": [_book(3, "EPUB"), _book(9, "PDF")]}],
    "page": 1, "pages": 1, "total": 1, "per_page": 60, "needs_full_scan": False, "scan_running": False,
    "next_scan_run": None, "strategy": "oldest", "auto_resolve": True,
    "dismissed": [{"group_hash": "b" * 32, "title": "Persuasion", "author": "Jane Austen"}],
    "removed": [{"id": 1, "title": "Dracula", "author": "Bram Stoker", "date": "2026-01-05T10:00:00+00:00", "kept_id": 3,
                 "deleted": 1, "automatic": True,
                 "backup": "/config/processed_books/duplicate_resolutions/20260105_100000_group_cccccccc", "restored": []}],
    "removed_total": 2,
}
PREVIEW = {
    "success": True, "dry_run": True, "resolved_count": 1, "kept_count": 1, "deleted_count": 1, "errors": [],
    "preview": [{"group_hash": "a" * 32, "title": "Emma", "author": "Jane Austen", "kept_book_id": 3,
                 "kept_book_timestamp": "2026-01-03 10:00", "kept_book_formats": ["EPUB"], "deleted_book_ids": [9],
                 "deleted_books_info": [{"id": 9, "timestamp": "2026-01-04 10:00", "formats": ["PDF"]}]}],
}


@pytest.fixture
def stubbed(page):
    sent = []

    def answer(route):
        if route.request.method == "POST":
            sent.append(route.request.post_data_json)
            route.fulfill(status=200, content_type="application/json", body=json.dumps(PREVIEW))
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(LIST))
    page.route(re.compile(r"/api/v1/duplicates(/resolve)?(\?|$)"), answer)
    return sent


def test_settings_come_first_and_hold_the_automatic_removal(page, live_server, stubbed):
    page.goto(live_server + "/admin/users")
    page.get_by_role("navigation", name="Settings").get_by_role("link", name="Duplicates").click()
    page.wait_for_url("**/admin/duplicates/settings")
    assert page.get_by_role("navigation", name="Views").get_by_role("link").all_inner_texts() == ["Settings", "Review"]
    page.get_by_role("heading", name="Resolve automatically").wait_for()
    page.get_by_role("navigation", name="Views").get_by_role("link", name="Review").click()
    page.get_by_role("heading", name="Resolve now").wait_for()
    assert page.get_by_role("heading", name="Resolve automatically").count() == 0
    assert not page.problems.errors, page.problems.errors


def test_review_tab_has_the_duplicates_too(page, live_server, stubbed):
    page.goto(live_server + "/admin/review")
    views = page.get_by_role("navigation", name="Views")
    views.get_by_role("link", name="Duplicates").click()
    page.wait_for_url("**/admin/review/duplicates")
    page.get_by_text("Never resolved automatically: a copy has no language.").wait_for()
    assert views.count() == 1
    page.get_by_role("button", name="Undo for Persuasion").wait_for()
    page.get_by_text("20260105_100000_group_cccccccc").wait_for()
    # the saved choice, not always "newest"
    assert page.get_by_label("Which copy to keep").input_value() == "oldest"
    page.get_by_role("button", name="Preview").click()
    page.get_by_text("only in the deleted copy: PDF").wait_for()
    assert stubbed == [{"strategy": "oldest", "dry_run": True}]
    assert not page.problems.errors, page.problems.errors


def test_a_removed_copy_can_be_restored(page, live_server, stubbed):
    calls = []

    def answer(route):
        calls.append(route.request.url)
        route.fulfill(status=200, content_type="application/json", body='{"restored": [12]}')
    page.route(re.compile(r"/duplicates/removed/1/restore$"), answer)
    page.goto(live_server + "/admin/duplicates")
    page.get_by_role("button", name="Restore Dracula").click()
    page.get_by_text("Restored, and marked").wait_for()
    assert len(calls) == 1
    assert not page.problems.errors, page.problems.errors


def test_older_removals_can_be_shown(page, live_server, stubbed):
    older = dict(LIST["removed"][0], id=2, title="Carmilla")
    page.route(re.compile(r"/duplicates/removed\?limit="), lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps({"items": LIST["removed"] + [older], "total": 2})))
    page.goto(live_server + "/admin/duplicates")
    page.get_by_role("button", name="Show more").click()
    page.get_by_role("button", name="Restore Carmilla").wait_for()
    assert page.get_by_role("button", name="Show more").count() == 0
    assert not page.problems.errors, page.problems.errors


def test_the_sidebar_shows_a_number_a_dot_or_nothing(page, live_server):
    summary = {"holding": False, "held": 0, "requests": 2, "hardcover": 1, "duplicates": 4}
    page.route("**/api/v1/admin/review/summary",
               lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(summary)))
    page.goto(live_server + "/settings")
    review = page.locator('a[href$="/admin/review"]').first
    duplicates = page.locator('a[href$="/admin/duplicates"]').first

    def choose(label):
        page.locator("fieldset label", has_text=label).click()
        page.locator("section", has=page.get_by_role("heading", name="Visible in the sidebar")).get_by_role(
            "button", name="Save").click()
        page.get_by_text("Profile saved.").wait_for()
    review.get_by_text("3", exact=True).wait_for()
    duplicates.get_by_text("4", exact=True).wait_for()
    try:
        choose("Dot")
        review.locator(".animate-pulse").wait_for()
        assert duplicates.locator(".animate-pulse").count() == 1
        assert review.get_by_text("3", exact=True).count() == 0
        choose("Nothing")
        review.locator(".animate-pulse").wait_for(state="detached")
        assert duplicates.inner_text().strip() == "Duplicates"
    finally:
        choose("Number")
    review.get_by_text("3", exact=True).wait_for()
    assert not page.problems.errors, page.problems.errors


def test_the_switches_match_the_links_in_the_sidebar(page, live_server):
    page.goto(live_server + "/settings")
    section = page.locator("section", has=page.get_by_role("heading", name="Visible in the sidebar"))
    duplicates = page.locator('nav a[href$="/admin/duplicates"]')
    best_rated = page.locator('nav a[href$="/lists/rated"]')
    duplicates.first.wait_for()
    best_rated.first.wait_for()
    for gone in ("Detail random", "List", "Recent"):
        assert section.get_by_text(gone, exact=True).count() == 0

    def flip():
        for name in ("Duplicates", "Best rated"):
            section.get_by_text(name, exact=True).click()
        section.get_by_role("button", name="Save").click()
        page.get_by_text("Profile saved.").wait_for()
    flip()
    try:
        page.reload()
        section.wait_for()
        assert duplicates.count() == 0 and best_rated.count() == 0
    finally:
        flip()
    page.reload()
    duplicates.first.wait_for()
    best_rated.first.wait_for()
    assert not page.problems.errors, page.problems.errors
