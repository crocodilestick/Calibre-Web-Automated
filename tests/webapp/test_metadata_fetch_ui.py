# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Automatic metadata fetching in the web app: the settings card, the button for books with
gaps, and what a fetch changed on the book page, with undo."""

import os
import re

import pytest

pytestmark = pytest.mark.webapp


def _shot(target, name):
    folder = os.environ.get("CWA_SCREENSHOT_DIR")
    if folder:
        target.screenshot(path=os.path.join(folder, name + ".png"))


@pytest.fixture
def fetched_book(api_app, monkeypatch):
    """Book 3 (Emma) after a fetch from two providers."""
    from cwa_db import CWA_DB
    from cps import calibre_db, metadata_helper
    from cps.services.Metadata import MetaRecord, MetaSourceInfo

    def provider(name, **fields):
        def search(query, generic_cover="", locale="en"):
            return [MetaRecord(id="1", title="Emma", authors=["Jane Austen"], url="", cover="",
                               source=MetaSourceInfo(name, name, ""), **fields)]
        return type(name, (), {"__name__": name, "__id__": name.lower(), "active": True,
                               "search": staticmethod(search)})()

    found = [provider("IBDb", publisher="John Murray", publishedDate="1815-12-23",
                      description="<p>Emma Woodhouse, handsome, clever, and rich, takes up matchmaking.</p>"),
             provider("Hardcover", tags=["Matchmaking", "Regency"], rating=4)]
    monkeypatch.setattr(metadata_helper, "metadata_providers", found)
    monkeypatch.setattr("cps.search_metadata.refresh_if_changed", lambda *a, **k: None)
    monkeypatch.setattr(metadata_helper, "_CALL_GAP_SECONDS", 0)
    db = CWA_DB()
    names = ("auto_metadata_fetch_enabled", "auto_metadata_smart_application", "metadata_provider_hierarchy")
    before = {n: db.cwa_settings[n] for n in names}

    def save(values):
        for name, value in values.items():
            db.cur.execute(f"UPDATE cwa_settings SET {name} = ?", (value,))
        db.con.commit()
    save(dict(zip(names, (1, 1, '["ibdb", "hardcover"]'))))
    with api_app.app_context():
        result = metadata_helper.fetch_for_book(3)
        calibre_db.session.expire_all()
    save(before)
    assert result.outcome == "applied", result
    return 3


def test_what_a_fetch_changed_and_undo(page, live_server, fetched_book):
    page.goto(f"{live_server}/book/{fetched_book}")
    page.get_by_text("Filled by IBDb and Hardcover").wait_for()
    _shot(page, "filled-by")
    page.get_by_role("button", name="See changes").click()
    dialog = page.get_by_role("dialog", name="Fetched metadata")
    dialog.get_by_text("Matchmaking, Regency").wait_for()
    _shot(page, "filled-by-changes")

    dialog.get_by_role("button", name="Undo tags").click()
    dialog.get_by_text("Matchmaking, Regency").wait_for(state="detached")
    dialog.get_by_role("button", name="Undo all").click()
    dialog.wait_for(state="hidden")
    assert page.get_by_text("Filled by").count() == 0
    book = page.evaluate(f"fetch('/api/v1/books/{fetched_book}').then((r) => r.json())")
    assert "Matchmaking" not in [t["name"] for t in book["tags"]]


def test_the_line_shows_on_a_wide_screen(make_page, live_server, fetched_book):
    page = make_page({"width": 1920, "height": 1080})
    page.goto(f"{live_server}/book/{fetched_book}")
    page.get_by_text("Filled by IBDb and Hardcover").wait_for()
    _shot(page, "filled-by-wide")
    page.get_by_role("button", name="See changes").click()
    page.get_by_role("dialog", name="Fetched metadata").get_by_role("button", name="Undo all").click()
    page.get_by_text("Filled by").wait_for(state="detached")


def test_fetch_settings(page, live_server):
    page.goto(live_server + "/admin/metadata")
    card = page.locator("section", has=page.get_by_role("heading", name="Fetch for new books"))
    fill, replace = card.get_by_role("radio", name="Fill gaps"), card.get_by_role("radio", name="Replace what's there")
    card.get_by_text("Fetch metadata for new books", exact=True).click()
    was_filling = fill.is_checked()
    (replace if was_filling else fill).check()
    card.get_by_role("button", name=re.compile(r"^Save \d+ change")).click()
    card.get_by_role("button", name="Saved").wait_for()
    page.reload()
    assert fill.is_checked() is not was_filling and replace.is_checked() is was_filling
    # the skip text is out of the way until asked for
    assert card.get_by_label("Skip books whose description contains").count() == 0
    card.get_by_role("button", name="Skip some books").click()
    card.get_by_label("Skip books whose description contains").wait_for()
    _shot(page, "fetch-settings")
    card.get_by_role("button", name="Use defaults").click()
    card.get_by_role("button", name=re.compile(r"^Save \d+ change")).click()
    card.get_by_role("button", name="Saved").wait_for()


def test_books_with_gaps(page, live_server, monkeypatch):
    from cps.services import task_jobs
    monkeypatch.setattr(task_jobs, "worker_alive", lambda *a, **k: True)
    page.goto(live_server + "/admin/metadata/repair")
    card = page.locator("section", has=page.get_by_role("heading", name="Books with missing details"))
    card.get_by_role("button", name=re.compile(r"^Fetch for \d+ books?$")).click()
    card.get_by_text(re.compile(r"0 of \d+ books? looked up")).wait_for()
    _shot(card, "gaps-running")
    card.get_by_role("button", name="Stop").click()
    card.get_by_role("button", name=re.compile(r"^Fetch for")).wait_for()


def test_a_blocked_source_is_named(page, live_server, monkeypatch):
    """Kobo's bot check is shown as what it is, and a normal answer shows nothing about it."""
    from cps import search_metadata
    from cps.metadata_provider.kobo import Kobo

    class Page:
        status_code = 403
        headers = {"cf-mitigated": "challenge"}
        text = "Challenged"

        def raise_for_status(self):
            assert self.status_code == 200

    kobo = next(c for c in search_metadata.cl if type(c) is Kobo)
    monkeypatch.setattr(kobo, "_get", lambda url, **kw: Page())
    monkeypatch.setattr("cps.api.metadata._providers", lambda: [kobo])
    page.goto(live_server + "/book/1/edit")
    page.get_by_role("button", name="Fetch metadata").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Search", exact=True).click()
    message = dialog.get_by_text("Kobo blocked this search. It may work again later.")
    message.wait_for()
    assert dialog.get_by_text("No source answered.").is_visible()
    _shot(dialog, "kobo-blocked")

    Page.status_code, Page.headers, Page.text = 200, {}, "<html></html>"
    dialog.get_by_role("button", name="Search", exact=True).click()
    dialog.get_by_text("No matches.").wait_for()
    assert message.count() == 0


def test_results_without_a_cover_show_the_cloth_one(page, live_server, monkeypatch):
    """No stock picture: a source without a cover, or one that doesn't load, gets the cloth cover."""
    from cps.services.Metadata import MetaRecord, MetaSourceInfo

    class Source:
        __name__, __id__ = "Hardcover", "hardcover"

        @staticmethod
        def search(query, generic_cover="", locale="en"):
            def record(title, cover):
                return MetaRecord(id=title, title=title, authors=["Arthur Conan Doyle"], url="", cover=cover,
                                  source=MetaSourceInfo("hardcover", "Hardcover", ""))
            return [record("The Complete Novels of Arthur Conan Doyle (Illustrated): Mysteries, Science Fiction "
                           "Classics &amp; Historical Novels: A Study in Scarlet, The Hound of the Baskervilles",
                           generic_cover),
                    record("A Study in Scarlet", live_server + "/static/gone.jpg")]

    monkeypatch.setattr("cps.api.metadata._providers", lambda: [Source])
    page.goto(live_server + "/book/3/edit")
    page.get_by_role("button", name="Fetch metadata").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Search", exact=True).click()
    covers = dialog.locator("li .cover")
    covers.nth(1).wait_for()
    assert covers.count() == 2 and "A Study in Scarlet" in covers.nth(1).inner_text()
    assert "Classics & Historical" in covers.nth(0).inner_text()
    assert dialog.locator("li img").count() == 0
    # only the result that has a cover can be ticked for it
    assert dialog.get_by_label("Use this cover").count() == 1
    _shot(dialog, "no-cover")
