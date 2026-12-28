# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Fetching metadata for selected books: the window, the page with the results, and undo."""

import os
import re

import pytest
from webapp_helpers import PHONE

pytestmark = pytest.mark.webapp


def _shot(page, name):
    folder = os.environ.get("CWA_SCREENSHOT_DIR")
    if folder:
        page.screenshot(path=os.path.join(folder, name + ".png"))


@pytest.fixture
def provider(api_app, monkeypatch):
    """One provider that knows every book by its title, except Der Process."""
    from cps import calibre_db, db, metadata_helper
    from cps.services import task_jobs
    from cps.services.Metadata import MetaRecord, MetaSourceInfo
    with api_app.app_context():
        known = [(b.title, [a.name for a in b.authors]) for b in calibre_db.session.query(db.Books)
                 if b.title != "Der Process"]

    class IBDb:
        __name__, __id__, active = "IBDb", "ibdb", True

        @staticmethod
        def search(query, generic_cover="", locale="en"):
            return [MetaRecord(id="1", title=title, authors=authors, url="", cover="", publisher="Refreshed House",
                               source=MetaSourceInfo("IBDb", "IBDb", "")) for title, authors in known]
    monkeypatch.setattr(metadata_helper, "metadata_providers", [IBDb()])
    monkeypatch.setattr("cps.search_metadata.refresh_if_changed", lambda *a, **k: None)
    monkeypatch.setattr(metadata_helper, "_CALL_GAP_SECONDS", 0)
    monkeypatch.setattr(task_jobs, "worker_alive", lambda *a, **k: True)
    yield
    store = task_jobs.store()
    for job in store.list(kind="metadata_refresh"):
        store.request_cancel(job.id)


def _work(api_app, run):
    from cps import calibre_db, metadata_helper
    from cps.services import metadata_refresh as refresh
    with api_app.app_context():
        for book_id, _tries in refresh.waiting(run):
            refresh.note(run, book_id, metadata_helper.fetch_for_book(
                book_id, source="refresh", refresh=refresh.asked_for(run)))
        calibre_db.session.expire_all()


@pytest.mark.parametrize("size", [None, PHONE], ids=["desktop", "phone"])
def test_fetch_for_selected_books(page, make_page, live_server, api_app, provider, size):
    if size:
        page = make_page(size)
    page.goto(live_server + "/search?q=austen")
    page.get_by_role("button", name=re.compile("^Select")).first.click()
    page.get_by_role("button", name="Select page").click()
    bar = page.get_by_role("region", name="Selected books")
    bar.get_by_role("button", name="Edit", exact=True).click()
    bar.get_by_role("button", name=re.compile("^Fetch metadata")).click()
    window = page.get_by_role("dialog", name="Fetch metadata")
    title = window.get_by_role("button", name="Title")
    window.get_by_role("button", name="Description", pressed=True).wait_for()
    assert title.get_attribute("aria-pressed") == "true"
    window.get_by_role("radio", name=re.compile("^Replace")).check()
    assert title.get_attribute("aria-pressed") == "false", "replacing leaves the title alone unless asked"
    _shot(page, f"refresh-window-{'phone' if size else 'desktop'}")
    window.get_by_role("button", name=re.compile(r"^Fetch for \d+ books?$")).click()

    page.wait_for_url(re.compile(r"/metadata/fetches\?run=\d+"))
    page.get_by_role("progressbar", name="Books looked up").wait_for()
    _work(api_app, int(page.url.rsplit("=", 1)[1]))
    page.get_by_role("button", name="Undo all").wait_for()      # the page notices by itself
    page.get_by_role("button", name=re.compile("^See changes")).first.click()
    page.get_by_text("Refreshed House").first.wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    _shot(page, f"refresh-results-{'phone' if size else 'desktop'}")

    page.get_by_role("button", name="Undo all").click()
    page.get_by_role("dialog").get_by_role("button", name="Undo all").click()
    page.get_by_text(re.compile(r"\d+ books? put back\.")).wait_for()
    assert page.get_by_role("button", name="Undo all").count() == 0
    assert page.get_by_text("Refreshed House").count() == 0


def test_a_book_nobody_knows_and_a_stopped_run(page, live_server, api_app, provider):
    from cps import calibre_db, db
    from cps.services import metadata_refresh as refresh, task_jobs
    with api_app.app_context():
        books = [(b.id, b.uuid) for b in calibre_db.session.query(db.Books) if b.title == "Der Process"]
    assert books
    run = refresh.create(1, "admin", books, {"tags", "publisher"}, False)
    task_jobs.store().enqueue("metadata_refresh", {"run": run}, lane="fetch")
    page.goto(f"{live_server}/metadata/fetches?run={run}")
    page.get_by_role("button", name="Stop").click()
    page.get_by_role("button", name=re.compile(r"^Try \d+ books? again$")).click()
    page.wait_for_url(re.compile(rf"run=(?!{run}$)\d+"))
    page.get_by_role("progressbar", name="Books looked up").wait_for()
    _work(api_app, int(page.url.rsplit("=", 1)[1]))
    page.get_by_text("No provider knows this book").first.wait_for()
    page.get_by_role("link", name="Pick it by hand").first.wait_for()
