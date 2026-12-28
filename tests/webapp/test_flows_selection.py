# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Selecting books on a list: shift-click ranges, a new shelf from the selection,
bulk edit and the one-by-one edit queue."""

import re

import pytest

pytestmark = pytest.mark.webapp

BOOK = 'button[aria-pressed][aria-label^="Select "]'


def _start(page, live_server):
    page.goto(live_server + "/")
    page.get_by_role("button", name="Select", exact=True).click()
    books = page.locator(BOOK)
    books.first.wait_for()
    return books


def _count(page):
    bar = page.get_by_role("region", name="Selected books")
    return int(bar.locator(".font-serif").first.inner_text())


def test_shift_click_selects_a_range(page, live_server):
    books = _start(page, live_server)
    books.nth(0).click()
    books.nth(3).click(modifiers=["Shift"])
    assert _count(page) == 4
    # Ctrl-click toggles one book without touching the others.
    books.nth(1).click(modifiers=["Control"])
    assert _count(page) == 3
    assert books.nth(1).get_attribute("aria-pressed") == "false"
    # Shift-click from an unselected anchor clears the range.
    books.nth(3).click(modifiers=["Shift"])
    assert _count(page) == 1
    page.get_by_role("button", name="Invert").click()
    assert _count(page) == books.count() - 1


def test_bar_labels(page, live_server):
    _start(page, live_server)
    bar = page.get_by_role("region", name="Selected books")
    assert bar.get_by_role("button", name="Mark as read").is_visible()
    assert bar.get_by_role("button", name="Mark as unread").is_visible()


def test_new_shelf_from_selection(page, live_server):
    from cps import ub
    books = _start(page, live_server)
    books.nth(0).click()
    books.nth(1).click(modifiers=["Shift"])
    bar = page.get_by_role("region", name="Selected books")
    bar.get_by_role("button", name="Shelf", exact=True).click()
    bar.get_by_label("New shelf name").fill("Picked Together")
    bar.get_by_role("button", name="Create & add").click()
    bar.get_by_text(re.compile(r"2 books added to .Picked Together")).wait_for()
    ub.session.expire_all()
    shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.name == "Picked Together").one()
    assert ub.session.query(ub.BookShelf).filter_by(shelf=shelf.id).count() == 2
    ub.session.query(ub.BookShelf).filter_by(shelf=shelf.id).delete()
    ub.session.delete(shelf)
    ub.session.commit()


def _tags(book_id):
    from cps import calibre_db, db
    calibre_db.session.expire_all()
    return {t.name for t in calibre_db.session.get(db.Books, book_id).tags}


def test_bulk_edit_adds_and_removes_a_tag(page, live_server):
    books = _start(page, live_server)
    books.nth(0).click()
    books.nth(1).click(modifiers=["Shift"])
    assert page.locator(BOOK + '[aria-pressed="true"]').count() == 2
    bar = page.get_by_role("region", name="Selected books")

    def open_editor():
        bar.get_by_role("button", name="Edit", exact=True).click()
        bar.get_by_role("button", name=re.compile(r"^Edit all 2 books")).click()
        dialog = page.get_by_role("dialog", name="Change these books together")
        dialog.wait_for()
        return dialog

    dialog = open_editor()
    dialog.locator("#bulk-add-tags").fill("Bulk Browser Tag")
    dialog.locator("#bulk-add-tags").press("Enter")
    dialog.get_by_role("button", name="Apply to 2 books").click()
    bar.get_by_text("2 books updated.").wait_for()
    # The grid reloads after the edit; let the server finish before the test reads the same DB session.
    page.wait_for_load_state("networkidle")

    from cps import calibre_db, db
    calibre_db.session.expire_all()
    tagged = [b.id for b in calibre_db.session.query(db.Books).join(db.Books.tags)
              .filter(db.Tags.name == "Bulk Browser Tag").all()]
    assert len(tagged) == 2
    before = {i: _tags(i) for i in tagged}

    books.nth(0).click()
    books.nth(1).click(modifiers=["Shift"])
    dialog = open_editor()
    dialog.get_by_role("button", name=re.compile(r"^Bulk Browser Tag")).click()
    with page.expect_response(lambda r: r.url.endswith("/api/v1/books/bulk/edit")) as resp:
        dialog.get_by_role("button", name="Apply to 2 books").click()
    assert resp.value.json()["ok"] and not resp.value.json()["failed"]
    page.wait_for_load_state("networkidle")
    for i in tagged:
        assert _tags(i) == before[i] - {"Bulk Browser Tag"}


def test_edit_queue_walks_the_selection(page, live_server):
    books = _start(page, live_server)
    books.nth(0).click()
    books.nth(1).click(modifiers=["Shift"])
    bar = page.get_by_role("region", name="Selected books")
    bar.get_by_role("button", name="Edit", exact=True).click()
    bar.get_by_role("button", name="Edit one by one").click()

    page.wait_for_url(re.compile(r"/book/\d+/edit$"))
    first = page.url
    queue = page.get_by_role("region", name="Edit queue")
    queue.get_by_text("of 2").wait_for()
    queue.get_by_role("button", name="Next", exact=True).click()
    page.wait_for_url(lambda u: u != first and u.endswith("/edit"))
    queue.get_by_role("button", name="Finish", exact=True).wait_for()
    queue.get_by_role("button", name="Finish", exact=True).click()

    page.wait_for_url(re.compile(r"//[^/]+/$"))
    page.get_by_text("Edit queue finished").wait_for()
