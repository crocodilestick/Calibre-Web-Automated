# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Tasks page: hiding rows, search, filters and sorting."""

import os
import re

import pytest

from webapp_helpers import PHONE

pytestmark = pytest.mark.webapp


@pytest.fixture
def requests_made(api_app):
    """Five requests from two people, oldest first, in every kind of state."""
    import cwa_external_downloads as d

    def clear():
        with d._connect() as con:
            con.execute("DELETE FROM cwa_external_downloads")
    clear()
    for title, author, who, state, error in (
            ("Emma", "Jane Austen", (2, "anna"), d.IN_LIBRARY, None),
            ("Dune", "Frank Herbert", (1, "admin"), d.IN_LIBRARY, None),
            ("Persuasion", "Jane Austen", (1, "admin"), d.FAILED, "Shelfmark no longer knows this download"),
            ("Piranesi", "Susanna Clarke", (2, "anna"), d.DECLINED, "Already on the shelf"),
            ("Red God", "Pierce Brown", (1, "admin"), d.LOOKING, None)):
        row = d.add(user_id=who[0], user_name=who[1], source=d.ASKED, source_id="", title=title, authors=author,
                    state=state)
        d.update(row["id"], error=error, delivered=1)
    yield d
    clear()


def _titles(page):
    return page.get_by_role("region", name="Book downloads").get_by_role("listitem").locator(
        ".font-serif").all_inner_texts()


def _shot(page, name):
    if os.environ.get("CWA_SHOT_DIR"):
        page.screenshot(path=os.path.join(os.environ["CWA_SHOT_DIR"], name))


def test_hide_and_put_back(page, live_server, requests_made):
    page.goto(live_server + "/tasks")
    page.get_by_role("button", name="Hide Persuasion").wait_for()
    assert _titles(page) == ["Red God", "Piranesi", "Persuasion", "Dune", "Emma"]
    _shot(page, "tasks-desktop.png")

    page.get_by_role("button", name="Hide Persuasion").click()
    page.get_by_text("Hid “Persuasion”").wait_for()
    assert "Persuasion" not in _titles(page)
    page.get_by_role("button", name="Undo").click()
    page.get_by_role("button", name="Hide Persuasion").wait_for()

    # Everything finished goes, what is still under way stays, and a reload keeps it so.
    page.get_by_role("button", name=re.compile(r"^Hide \d+ finished$")).click()
    page.get_by_role("button", name="Undo").wait_for()
    _shot(page, "tasks-hidden.png")
    assert _titles(page) == ["Red God"]
    page.reload()
    page.get_by_role("button", name="Hide Red God").wait_for()
    assert _titles(page) == ["Red God"]
    assert requests_made.list_requests()[1] == 5  # nothing is deleted

    page.get_by_role("button", name=re.compile(r"^Hidden")).click()
    page.get_by_role("button", name="Put back Emma").click()
    assert _titles(page) == ["Piranesi", "Persuasion", "Dune"]
    page.get_by_role("button", name=re.compile(r"^Put back all")).click()
    page.get_by_role("button", name="Hide Emma").wait_for()
    assert len(_titles(page)) == 5


def test_search_filter_and_sort(page, live_server, requests_made):
    page.goto(live_server + "/tasks")
    search = page.get_by_role("searchbox", name="Search tasks")
    search.fill("austen")
    page.get_by_role("button", name="Hide Dune").wait_for(state="detached")
    assert _titles(page) == ["Persuasion", "Emma"]
    search.fill("no such thing")
    page.get_by_text("Nothing matches.").wait_for()
    page.get_by_role("button", name="Show everything").click()
    page.get_by_role("button", name="Hide Dune").wait_for()

    page.get_by_role("combobox", name="Sort").select_option("title")
    assert _titles(page) == ["Dune", "Emma", "Persuasion", "Piranesi", "Red God"]
    page.get_by_role("button", name=re.compile(r"^Failed")).click()
    assert _titles(page) == ["Persuasion", "Piranesi"]
    page.get_by_role("combobox", name="Whose tasks").select_option("anna")
    assert _titles(page) == ["Piranesi"]
    # Hides only what the filters leave.
    page.get_by_role("button", name="Hide 1 failed").click()
    page.get_by_text("Nothing matches.").wait_for()
    page.get_by_role("button", name="Show everything").click()
    page.get_by_role("button", name="Hide Emma").wait_for()
    assert _titles(page) == ["Dune", "Emma", "Persuasion", "Red God"]


def test_phone_fits(make_page, live_server, requests_made):
    page = make_page(PHONE)
    page.goto(live_server + "/tasks")
    page.get_by_role("button", name="Hide Persuasion").click()
    page.get_by_role("button", name="Undo").wait_for()
    _shot(page, "tasks-phone.png")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_background_tasks_too(page, live_server, requests_made):
    from cps.services.worker import WorkerThread
    from cps.tasks.upload import TaskUpload
    WorkerThread.add("admin", TaskUpload("Upload: Middlemarch", "Middlemarch"))
    page.goto(live_server + "/tasks")
    page.get_by_role("searchbox", name="Search tasks").fill("middlemarch")
    row = page.get_by_role("listitem").filter(has_text="Middlemarch")
    row.wait_for()
    page.get_by_role("heading", name="Book downloads").wait_for(state="hidden")
    row.get_by_role("button", name=re.compile("^Hide")).click()
    row.wait_for(state="detached")
    page.get_by_role("button", name=re.compile(r"^Hidden")).click()
    row.get_by_role("button", name=re.compile("^Put back")).wait_for()
