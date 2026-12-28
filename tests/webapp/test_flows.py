# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""User flows through the web app, checked in the UI and in the database."""

import re

import pytest

pytestmark = pytest.mark.webapp


def _admin_id(ub):
    return ub.session.query(ub.User).filter(ub.User.name == "admin").one().id


def test_mark_read_and_archive(page, live_server):
    from cps import ub
    page.goto(live_server + "/book/1")
    actions = page.get_by_role("region", name="Book actions")

    actions.get_by_role("button", name="Mark read").click()
    unread = actions.get_by_role("button", name="Mark unread")
    unread.wait_for()
    assert unread.get_attribute("aria-pressed") == "true"

    actions.get_by_role("button", name="Hide for me", exact=True).click()
    unarchive = actions.get_by_role("button", name="Unhide")
    unarchive.wait_for()
    assert unarchive.get_attribute("aria-pressed") == "true"

    ub.session.expire_all()
    uid = _admin_id(ub)
    rb = ub.session.query(ub.ReadBook).filter_by(user_id=uid, book_id=1).one()
    assert rb.read_status == ub.ReadBook.STATUS_FINISHED
    ab = ub.session.query(ub.ArchivedBook).filter_by(user_id=uid, book_id=1).one()
    assert ab.is_archived

    # Put the book back the way it was for the other tests.
    unread.click()
    actions.get_by_role("button", name="Mark read").wait_for()
    unarchive.click()
    actions.get_by_role("button", name="Hide for me", exact=True).wait_for()


def test_add_to_shelf_from_book_page(page, live_server, shelves):
    from cps import ub
    # Emma (3) is on "Admin Private" but not on "Everyone".
    page.goto(live_server + "/book/3")
    section = page.locator("details", has=page.locator("summary", has_text="Shelves"))
    section.locator("summary").click()
    button = section.get_by_role("button", name=re.compile(r"^Everyone"))
    button.wait_for()
    page.wait_for_function(
        "b => !b.disabled", arg=button.element_handle())  # membership finished loading
    assert button.get_attribute("aria-pressed") == "false"
    button.click()
    page.wait_for_function("b => b.getAttribute('aria-pressed') === 'true'", arg=button.element_handle())
    assert "On shelf" in button.inner_text()

    ub.session.expire_all()
    assert ub.session.query(ub.BookShelf).filter_by(shelf=shelves["public"], book_id=3).count() == 1
    private = section.get_by_role("button", name=re.compile(r"^Admin Private"))
    assert private.get_attribute("aria-pressed") == "true"


def test_create_shelf(page, live_server):
    from cps import ub
    page.goto(live_server + "/shelves")
    page.get_by_role("button", name="New shelf").click()
    region = page.get_by_role("region", name="New shelf")
    region.locator("input:not([type=checkbox])").first.fill("Browser Test Shelf")
    region.get_by_role("button", name="Create shelf").click()
    page.wait_for_url(re.compile(r"/shelves/\d+$"))

    shelf_id = int(page.url.rsplit("/", 1)[1])
    ub.session.expire_all()
    shelf = ub.session.get(ub.Shelf, shelf_id)
    assert shelf is not None and shelf.name == "Browser Test Shelf"
    assert page.get_by_role("heading", name=re.compile("Browser Test Shelf")).first.is_visible()


def test_the_new_shelf_address_opens_the_form(page, live_server):
    """Where the classic "Create a Shelf" address leads."""
    page.goto(live_server + "/shelf/create")
    page.wait_for_url(live_server + "/shelves")
    page.get_by_role("button", name="Create shelf").wait_for()
    assert not page.problems.errors


def test_save_profile_email(page, live_server):
    from cps import ub
    page.goto(live_server + "/settings")
    email = page.locator("input[type=email]").first
    email.wait_for()
    email.fill("browser-test@example.org")
    page.get_by_role("button", name="Save changes").click()
    page.get_by_role("status").filter(has_text="Profile saved.").wait_for()

    ub.session.expire_all()
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    assert admin.email == "browser-test@example.org"

    page.reload()
    assert page.locator("input[type=email]").first.input_value() == "browser-test@example.org"


def test_create_magic_shelf(page, live_server):
    from cps import ub
    page.goto(live_server + "/magic-shelves/new")
    page.get_by_placeholder("Unread fantasy").fill("Browser Magic")
    rules = page.get_by_role("group", name="Rules", exact=True)
    rules.get_by_label("Field").first.select_option("title")
    rules.get_by_label("Value").first.fill("Dune")
    page.get_by_role("button", name="Create magic shelf").click()
    page.wait_for_url(re.compile(r"/magic-shelves/\d+$"))

    shelf_id = int(page.url.rsplit("/", 1)[1])
    ub.session.expire_all()
    shelf = ub.session.get(ub.MagicShelf, shelf_id)
    assert shelf is not None and shelf.name == "Browser Magic"
    assert "Dune" in str(shelf.rules)
    page.wait_for_load_state("networkidle")
    assert page.get_by_text("Dune Messiah").first.is_visible()


def test_magic_shelf_icon_preview_and_recipe(page, live_server):
    from cps import ub
    page.goto(live_server + "/magic-shelves/new")
    page.get_by_placeholder("Unread fantasy").fill("Browser Line Icon")
    # A tinted Night Shelf line icon from the picker.
    page.get_by_role("button", name=re.compile("Icon")).first.click()
    page.get_by_placeholder(re.compile("Search: fantasy")).fill("quill")
    page.get_by_role("radio", name="rose").click()
    page.get_by_role("button", name="Quill", exact=True).click()
    # Every emoji is searchable on the other tab.
    page.get_by_role("tab", name="Emoji").click()
    page.get_by_placeholder(re.compile("Search every emoji")).fill("dragon")
    # The emoji data loads lazily, so wait for it rather than checking once.
    page.get_by_role("button", name="dragon", exact=True).wait_for(state="visible")
    page.get_by_role("tab", name="Night Shelf icons").click()
    page.get_by_role("button", name="Done", exact=True).last.click()

    # Live preview of unsaved rules.
    rules = page.get_by_role("group", name="Rules", exact=True)
    rules.get_by_label("Value").first.fill("Dune")
    count = page.get_by_test_id("preview-count")
    count.wait_for()
    assert count.inner_text().strip() == "2"

    # A recipe from the guide replaces the rules.
    page.get_by_role("button", name=re.compile("What are")).click()
    page.locator("li", has_text="Needs a cover").get_by_role("button", name="Use").click()
    assert rules.get_by_label("Field").first.input_value() == "has_cover"

    page.get_by_role("button", name="Create magic shelf").click()
    page.wait_for_url(re.compile(r"/magic-shelves/\d+$"))
    shelf = ub.session.get(ub.MagicShelf, int(page.url.rsplit("/", 1)[1]))
    ub.session.refresh(shelf)
    assert shelf.icon == "ns:feather:rose"
    assert "has_cover" in str(shelf.rules)
