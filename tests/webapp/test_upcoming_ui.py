# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Upcoming page and its part of Review › Requests, with a fake source and a fake provider."""

import re
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from webapp_helpers import login

pytestmark = pytest.mark.webapp

TITLE, AUTHOR = "The Unwritten Sequel", "Ada Quill"
SOON = date.today() + timedelta(days=400)


@pytest.fixture
def world(api_app, monkeypatch):
    """A source without the book, and a provider that knows it with a date in the far future."""
    import cwa_wanted_books as books
    from cps import metadata_helper
    from cps.api import download_sources as api, upcoming

    class Source:
        has_releases = False
        items = []

        def search(self, query, kind="ebooks", page=1, scope="both"):
            return {"items": self.items, "found": len(self.items), "has_more": False}

        def request(self, item, client_ref, requested_by, kind="ebooks", release=None):
            return {"remote_id": "R", "duplicate": False, "message": None}

        def status(self, client_ref, remote_id):
            return {"state": "downloading", "progress": 0.4}

    class Provider:
        __id__, __name__, active, provides = "fakebooks", "Fake Books", True, None
        dates = {TITLE: SOON.isoformat(), "The Undated One": ""}

        def search(self, query, generic_cover="", locale="en"):
            return [SimpleNamespace(id=t, title=t, authors=[AUTHOR], publishedDate=when, identifiers={}, languages=[],
                                    series="", series_index=1, cover="") for t, when in self.dates.items()]
    source, provider = Source(), Provider()
    row = {"id": "src1", "name": "Shelfmark", "kind": "shelfmark"}
    monkeypatch.setattr(api, "_all", lambda: [row])
    monkeypatch.setattr(api, "_usable", bool)
    monkeypatch.setattr(api, "_usable_sources", lambda: [row])
    monkeypatch.setattr(api, "_adapter", lambda *a, **k: source)
    monkeypatch.setattr(upcoming, "_date_providers", lambda: [provider])
    monkeypatch.setattr(metadata_helper, "metadata_providers", [provider])
    monkeypatch.setattr(metadata_helper, "_refusals", {})
    monkeypatch.setattr(metadata_helper, "_CALL_GAP_SECONDS", 0)

    def clear():
        with books._connect() as con:
            con.execute("DELETE FROM cwa_external_downloads")
            con.execute("DELETE FROM cwa_wanted_books")

    def search():
        with books._connect() as con:
            con.execute("UPDATE cwa_wanted_books SET next_try = '2020-01-01T00:00:00Z'")
        with api_app.app_context():
            return upcoming.run_due()
    clear()
    yield SimpleNamespace(source=source, provider=provider, search=search)
    clear()


def find(page, words):
    page.get_by_label("Find an upcoming book").fill(words)
    page.get_by_role("button", name="Find it").click()


def test_date_from_a_provider_or_typed(page, live_server, world):
    page.goto(live_server + "/search/sources")
    page.get_by_role("navigation", name="Requests").get_by_role("link", name="Upcoming").click()
    page.wait_for_url(re.compile(r"/upcoming$"))
    nav = page.get_by_role("navigation", name="Library")
    assert nav.locator("a[aria-current=page]").inner_text().strip() == "Upcoming"

    find(page, "ada quill")
    page.get_by_role("button", name="Choose " + TITLE).click()
    form = page.get_by_role("form", name="Wait for this book")
    assert form.get_by_label("Release date").input_value() == SOON.isoformat()
    form.get_by_text("Date from Fake Books.").wait_for()
    form.get_by_role("button", name="Wait for this book").click()
    page.get_by_text("Added “%s”." % TITLE).wait_for()
    rows = page.get_by_role("list", name="Your list").get_by_role("listitem")
    rows.filter(has_text=TITLE).get_by_text(re.compile(r"^Out .*%d" % SOON.year)).wait_for()

    # No provider has a date for this one, so the form asks for it.
    find(page, "ada quill")
    page.get_by_role("button", name="Choose The Undated One").click()
    form.get_by_text("No release date found. Type one if you know it").wait_for()
    form.get_by_label("Release date").fill("%d-03-09" % SOON.year)
    form.get_by_text("Your own date. CWA won’t change it.").wait_for()
    form.get_by_role("button", name="Wait for this book").click()
    undated = rows.filter(has_text="The Undated One")
    undated.get_by_text(re.compile("%d" % SOON.year)).wait_for()

    undated.get_by_role("button", name="Change the date of The Undated One").click()
    undated.get_by_label("Release date of The Undated One").fill("%d-04-10" % (SOON.year + 1))
    undated.get_by_role("button", name="Save").click()
    undated.get_by_text(re.compile("%d" % (SOON.year + 1))).wait_for()
    undated.get_by_role("button", name="Cancel The Undated One").click()
    undated.wait_for(state="detached")
    assert rows.count() == 1


def test_no_provider_knows_the_book(page, live_server, world):
    world.provider.dates = {}
    page.goto(live_server + "/upcoming")
    find(page, "A Secret Novel")
    page.get_by_text("No metadata provider knows this book.").wait_for()
    page.get_by_role("button", name="Add it by hand").click()
    form = page.get_by_role("form", name="Wait for this book")
    assert form.get_by_label("Title").input_value() == "A Secret Novel"
    form.get_by_label("Author").fill(AUTHOR)
    form.get_by_label("Language").select_option("")
    form.get_by_role("button", name="Wait for this book").click()
    row = page.get_by_role("list", name="Your list").get_by_role("listitem")
    row.get_by_text("No date yet").wait_for()
    row.get_by_role("button", name="Set the date of A Secret Novel").wait_for()


def test_approve_then_answer_is_this_it(page, make_page, live_server, world):
    reader = make_page(logged_in=False)
    login(reader, live_server, "reader", "secret123")
    reader.wait_for_url(lambda u: "/login" not in u)
    reader.goto(live_server + "/")
    nav = reader.get_by_role("navigation", name="Library")
    nav.get_by_role("link", name="Upcoming").click()
    assert not nav.get_by_role("link", name="Request a book").count()  # may only wait: one link, not two to one page
    reader.wait_for_url(re.compile(r"/upcoming$"))
    find(reader, "ada quill")
    reader.get_by_role("button", name="Choose " + TITLE).click()
    form = reader.get_by_role("form", name="Wait for this book")
    form.get_by_text("An admin has to approve it once.").wait_for()
    form.get_by_role("button", name="Wait for this book").click()
    mine = reader.get_by_role("list", name="Your list").get_by_role("listitem")
    mine.get_by_text("Waiting for an admin’s OK").wait_for()

    page.goto(live_server + "/admin/review/requests")
    page.get_by_role("button", name="Decline " + TITLE).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("textbox").fill("Ask again in spring")
    dialog.get_by_role("button", name="Decline").click()
    page.get_by_text("Declined “%s”." % TITLE).wait_for()
    reader.reload()
    mine.get_by_text("An admin declined it").wait_for()
    mine.get_by_text("“Ask again in spring”").wait_for()
    mine.get_by_role("button", name="Remove " + TITLE).click()
    mine.wait_for(state="detached")
    find(reader, "ada quill")
    reader.get_by_role("button", name="Choose " + TITLE).click()
    form.get_by_role("button", name="Wait for this book").click()
    mine.get_by_text("Waiting for an admin’s OK").wait_for()

    page.reload()
    page.get_by_role("button", name="Approve " + TITLE).click()
    page.get_by_text("Approved “%s”. CWA adds it when it’s out." % TITLE).wait_for()

    # A file without an author might be the book: the admin says so.
    world.source.items = [{"id": "9", "title": TITLE, "authors": [], "language": "en", "formats": ["epub"]}]
    world.search()
    page.reload()
    row = page.get_by_role("list", name="Upcoming books").get_by_role("listitem")
    row.get_by_text("Is this it?").wait_for()
    row.get_by_text(re.compile("On Shelfmark")).wait_for()
    row.get_by_role("button", name="Yes, download " + TITLE).click()
    page.get_by_text("Downloading “%s”." % TITLE).wait_for()
    row.get_by_text("Is this it?").wait_for(state="detached")
    reader.reload()
    mine.get_by_text("Downloading").wait_for()


def test_keep_looking_from_the_ask_form(page, live_server, world):
    page.goto(live_server + "/search/sources?q=Old+Rarity")  # nothing found: the form is open
    form = page.get_by_role("form", name="Ask for a book")
    form.get_by_label("Author").fill(AUTHOR)
    form.get_by_role("checkbox", name=re.compile("^Keep looking")).check()
    form.get_by_role("button", name="Ask for this book").click()
    form.get_by_text("“Old Rarity” is on your Upcoming list.").wait_for()
    page.goto(live_server + "/upcoming")
    page.get_by_role("list", name="Your list").get_by_text("Already out").wait_for()


def test_phone_and_setting(make_page, page, live_server, world):
    phone = make_page(viewport={"width": 360, "height": 740})
    phone.goto(live_server + "/upcoming")
    find(phone, "ada quill")
    phone.get_by_role("button", name="Choose " + TITLE).click()
    phone.get_by_role("form", name="Wait for this book").wait_for()
    assert phone.evaluate("document.documentElement.scrollWidth") <= 360

    page.goto(live_server + "/admin/integrations")
    page.get_by_label("Let everyone wait for upcoming books").wait_for(state="attached")
