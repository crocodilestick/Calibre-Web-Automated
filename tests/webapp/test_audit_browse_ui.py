# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What the audit before 5.0 found on the browsing and shelf pages and in the book table."""

import re

import pytest

pytestmark = pytest.mark.webapp


def test_a_page_past_the_end_goes_to_the_last_one(page, live_server):
    page.goto(live_server + "/?page=40")
    page.wait_for_url(live_server + "/")
    page.get_by_text("Emma").first.wait_for()


def test_the_table_says_that_a_bulk_edit_worked(page, live_server):
    page.goto(live_server + "/table")
    for value in ("Audit House", ""):  # set it, and clear it again
        page.get_by_label("Select Emma").first.check()
        page.get_by_role("button", name="Edit selected (1)").click()
        panel = page.get_by_role("region", name="Edit selected books")
        panel.get_by_label("Field to change").select_option(label="Publisher")
        panel.get_by_role("button", name="Add", exact=True).click()
        panel.get_by_label("Publisher", exact=True).fill(value)
        page.keyboard.press("Escape")
        panel.get_by_role("button", name="Apply to 1 book").click()
        page.get_by_text("Updated 1 book.").wait_for()
        assert page.get_by_role("region", name="Edit selected books").count() == 0


def test_the_sidebar_count_follows_an_opened_magic_shelf(page, live_server, api_app):
    from cps import calibre_db, db, ub
    admin = ub.session.query(ub.User).filter_by(name="admin").one()
    rule = {"id": "tag", "field": "tag", "type": "string", "input": "text", "operator": "equal", "value": "Audited"}
    shelf = ub.MagicShelf(name="Audited books", user_id=admin.id, rules={"condition": "AND", "rules": [rule]})
    ub.session.add(shelf)
    ub.session.commit()
    shelf_id = shelf.id
    try:
        page.goto(live_server + "/")
        link = page.get_by_role("link", name=re.compile("Audited books"))
        assert "0" in link.first.inner_text()
        book = calibre_db.session.get(db.Books, 3)
        book.tags.append(db.Tags("Audited"))
        calibre_db.session.commit()
        link.first.click()
        page.get_by_text("1 book", exact=False).first.wait_for()
        assert re.search(r"\b1\b", link.first.inner_text())
    finally:
        book = calibre_db.session.get(db.Books, 3)
        for tag in [t for t in book.tags if t.name == "Audited"]:
            book.tags.remove(tag)
            calibre_db.session.delete(tag)
        calibre_db.session.commit()
        ub.session.query(ub.MagicShelfCache).filter_by(shelf_id=shelf_id).delete()
        ub.session.query(ub.MagicShelf).filter_by(id=shelf_id).delete()
        ub.session.commit()
