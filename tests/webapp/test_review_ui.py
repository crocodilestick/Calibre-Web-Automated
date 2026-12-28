# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Review page in the browser: flags, comparing the file with the fetched values, approving."""

import contextlib
import re

import pytest

pytestmark = pytest.mark.webapp


@pytest.fixture
def waiting(api_app, monkeypatch):
    """Emma with a weak match, Der Process without one, both waiting for review."""
    from cps import calibre_db, editbooks, ub
    from cps.services import metadata_history
    monkeypatch.setattr(editbooks, "_queue_duplicate_scan_after_change", lambda ids=None: None)
    calibre_db.session.rollback()
    emma = calibre_db.get_book(3)
    emma.publishers.clear()     # an earlier test may have saved one
    calibre_db.session.commit()

    def forget_fetches():
        with contextlib.closing(metadata_history._connect()) as log, log:
            log.execute("DELETE FROM cwa_metadata_fetches WHERE book_id IN (3, 4)")

    def row(book_id, **values):
        return ub.BookReview(book_id=book_id, book_uuid=calibre_db.get_book(book_id).uuid,
                             added_at="2026-12-22T21:15:00Z", source="folder", merged=0, **values)
    ub.session.add_all([
        row(3, uploader="anna", filename="emma.epub"), row(4, filename="process.pdf")])
    ub.session.commit()
    forget_fetches()     # earlier tests may have fetched for Emma
    metadata_history.record(
        3, calibre_db.get_book(3).uuid, "Emma", "import", metadata_history.APPLIED, ["Google"],
        [{"field": "publisher", "old": "John Murray", "new": "", "provider": "Google"},
         {"field": "tags", "old": ["Classic"], "new": ["Classic", "Regency"], "provider": "Google"}],
        [{"provider": "Google", "grade": "possible", "reason": "title", "title": "Emma"}])
    metadata_history.record(
        4, calibre_db.get_book(4).uuid, "Der Process", "import", metadata_history.NO_MATCH,
        closest={"provider": "Google", "grade": None, "reason": "title",
                 "result": {"title": "The Castle", "authors": ["Franz Kafka"]}})
    yield
    forget_fetches()
    ub.session.rollback()
    ub.session.query(ub.BookReview).delete()
    ub.session.commit()


def test_review_filter_pick_and_approve(page, live_server, waiting):
    from cps import calibre_db
    page.goto(live_server + "/")
    page.get_by_role("navigation", name="Library").get_by_role("link", name="Review").click()
    rows = page.locator("li.row")
    rows.nth(1).wait_for()
    page.get_by_role("link", name=re.compile("^No match")).click()
    page.wait_for_url(re.compile("show=no_match"))
    rows.nth(1).wait_for(state="detached")
    rows.first.locator("button.head").click()
    page.get_by_text("The closest result was “The Castle” by Franz Kafka").wait_for()

    page.get_by_role("link", name=re.compile("^Weak match")).click()
    page.wait_for_url(re.compile("show=weak_match"))
    head = page.get_by_role("button", name=re.compile("Emma"))
    head.click()
    page.get_by_text("by title alone, with no author to confirm it").wait_for()
    group = page.get_by_role("radiogroup", name="Publisher")
    assert group.get_by_role("radio", name="Fetched").is_checked()
    page.get_by_role("button", name="Use all file values").click()
    assert group.get_by_role("radio", name="From the file").is_checked()
    page.get_by_role("button", name="Approve").click()
    page.get_by_text("Approved “Emma”.").wait_for()
    head.wait_for(state="detached")
    calibre_db.session.rollback()
    calibre_db.session.expire_all()
    assert [p.name for p in calibre_db.get_book(3).publishers] == ["John Murray"]


def test_hidden_books_show_a_count_until_approved(page, live_server, waiting):
    from cps import ub
    ub.session.query(ub.BookReview).update({"held": 1})
    ub.session.commit()
    page.goto(live_server + "/admin/import")
    page.get_by_text("2 books are still hidden").wait_for()
    link = page.get_by_role("navigation", name="Library").get_by_role("link", name=re.compile("^Review"))
    assert "2" in link.inner_text()
    link.click()
    page.locator("li.row").first.get_by_text("Hidden until approved").wait_for()
    page.go_back()
    page.get_by_role("button", name="approve all of them").click()
    page.get_by_role("dialog").get_by_role("button", name="Approve").click()
    page.get_by_text("2 books are still hidden").wait_for(state="detached")
    ub.session.rollback()
    ub.session.expire_all()
    assert {r.held for r in ub.session.query(ub.BookReview)} == {0}


def test_remove_asks_first(page, live_server, waiting):
    page.goto(live_server + "/admin/review")
    page.get_by_role("button", name=re.compile("Der Process")).click()
    page.get_by_role("button", name="Remove", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("its files are deleted from the library").wait_for()
    dialog.get_by_role("button", name="Cancel").click()
    assert page.get_by_role("button", name=re.compile("Der Process")).is_visible()


def test_select_approve_and_find_it_under_reviewed(page, live_server, waiting):
    page.goto(live_server + "/admin/review")
    page.get_by_role("checkbox", name="Select Emma").check()
    bar = page.get_by_role("group", name="Selected books")
    bar.get_by_text("1 selected").wait_for()
    bar.get_by_role("button", name="Approve").click()
    page.get_by_text("Approved 1 book.").wait_for()
    page.get_by_role("link", name="Reviewed").click()
    # the waiting row stays until the reviewed list has loaded
    head = page.get_by_role("button", name=re.compile("Emma")).filter(has_text="approved by admin")
    head.wait_for()
    head.click()
    save = page.get_by_role("button", name="Save choices")
    assert save.is_disabled()
    page.get_by_role("radiogroup", name="Publisher").get_by_text("John Murray").click()
    save.click()
    page.get_by_text("Saved your choices for “Emma”.").wait_for()
