# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Import > Move from another book server. The move itself: tests/api/test_move_in.py."""

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.webapp
DUMP = Path(__file__).parents[1] / "fixtures" / "migration" / "grimmory.sql"
REPORT = {
    "books_added": 9, "accounts_added": 1, "places": 4, "ratings": 2, "problems": 1, "left_out": {"pdf_highlights": 2, "magic_shelves": 3, "something_new": 1},
    "left_shelves": [{"name": "Read aloud", "person": "mia", "rule": "narrator"}, {"name": "New", "person": "mia", "rule": "addedOn"},
                     {"name": "Odd", "person": None, "rule": None}],
    "accounts": [{"name": "leo", "account": "leo", "created": True, "child": True, "sign_in": "password", "koreader": True}],
    "listed": [{"what": "no_file", "about": "Night Radio", "detail": "/books/Night Radio.m4b"}]}


@pytest.fixture
def box(page, live_server):
    from cps.migration import store
    store.discard()
    page.goto(live_server + "/admin/import")
    yield page.locator("#move-in")
    store.discard()


def test_from_the_dump_to_the_start(page, box, tmp_path):
    box.get_by_text("mariadb-dump").wait_for()
    box.get_by_label("You are moving from").select_option("bookorbit")
    box.get_by_text("pg_dump").wait_for()
    broken = tmp_path / "notes.sql"
    broken.write_text("hello")
    box.get_by_test_id("move-file").set_input_files(str(broken))
    box.get_by_text("isn’t a database copy CWA can read").wait_for()
    box.get_by_test_id("move-file").set_input_files(str(DUMP))
    box.get_by_text("9 books, 3 people").wait_for()

    start = box.get_by_role("button", name="Start the move")
    assert start.is_disabled()
    folder = tmp_path / "cwa-move"
    folder.mkdir()
    box.get_by_label("Folder with the old server’s files").fill(str(tmp_path / "nowhere"))
    box.get_by_role("button", name="Check the files").click()
    box.get_by_text("There is no folder").wait_for()
    box.get_by_label("Folder with the old server’s files").fill(str(folder))
    box.get_by_role("button", name="Check the files").click()
    box.get_by_text("9 books not found in this folder").wait_for()

    # admin is here already: no second account by that name. Leo saw one library only.
    admin = box.get_by_label("Account for admin")
    assert admin.locator("option").all_text_contents()[0] == "Add to admin"
    leo = box.get_by_label("Adult or child: leo")
    assert leo.input_value() == "child" and box.get_by_label("Adult or child: mia").input_value() == "adult"
    assert not box.get_by_label("Adult or child: admin").count()
    box.get_by_text("Could open only Books there").wait_for()
    leo.select_option("adult")
    mia = box.get_by_label("Account for mia")
    mia.select_option(label="Add to admin")
    box.get_by_text("Two people are set to become admin").wait_for()
    assert start.is_disabled()
    mia.select_option("skip")

    sent = []
    page.route("**/api/v1/admin/move-in/start", lambda route: (sent.append(route.request.post_data_json), route.abort()))
    start.click()
    page.get_by_role("dialog").get_by_role("button", name="Start", exact=True).click()
    page.wait_for_timeout(200)
    people = sorted((str(p["account"]), p["child"]) for p in sent[0]["people"].values())
    assert sent[0]["folder"] == str(folder) and people[1:] == [("new", False), ("skip", False)]


def test_running_then_the_report(page, live_server, box):
    from cps.migration import store
    state = {"phase": "running", "app": "grimmory", "file": "g.sql", "uploaded_at": "2026-12-26T12:00:00+00:00",
             "holds": {"books": 9, "people": 3, "shelves": 1, "read": 1, "places": 4, "highlights": 1, "reviews": 2, "bookmarks": 1, "hours": 0.5, "left_out": {}},
             "folder": "/cwa-move", "people": [], "chosen": {}, "accounts": [], "progress": 0.42, "error": None, "report": None}
    page.route("**/api/v1/admin/move-in", lambda route: route.fulfill(json=state) if route.request.method == "GET"
               else route.continue_())
    page.reload()
    box.get_by_text("Moving in from Grimmory: 42%").wait_for()
    box.get_by_role("button", name="Stop").wait_for()
    state.update(phase="done", progress=None, report=json.loads(json.dumps(REPORT)))
    box.get_by_text("The move from Grimmory is finished.").wait_for()
    box.get_by_text("(child account)").wait_for()
    box.get_by_text("Ratings and reviews are still private").wait_for()
    box.get_by_text("What to look at (1)").click()
    box.get_by_text("File not found: Night Radio").wait_for()
    box.get_by_text("What stays behind, and why").click()
    box.get_by_text("PDF highlights (2): CWA can’t read where the old app put them").wait_for()
    box.get_by_text("Read aloud (mia): CWA has no rule for the narrator.").wait_for()
    box.get_by_text("New (mia): CWA has no matching rule for “Added on”.").wait_for()
    box.get_by_text("Odd: CWA can’t read its rules.").wait_for()
    box.get_by_text("Something new (1)").wait_for()
    box.get_by_text("It all stays on your old server.").wait_for()
    assert store.state() is None


def test_an_interrupted_move_can_carry_on(page, box):
    from cps.migration import store
    box.get_by_test_id("move-file").set_input_files(str(DUMP))
    box.get_by_text("9 books, 3 people").wait_for()
    store.save_state(phase=store.RUNNING, folder="/cwa-move", people={})
    page.reload()
    box.get_by_text("CWA restarted during the move").wait_for()
    box.get_by_role("button", name="Carry on").wait_for()
    box.get_by_role("button", name="Start over").click()
    page.get_by_role("dialog").get_by_role("button", name="Start over").click()
    box.get_by_role("button", name="Add database copy").wait_for()
