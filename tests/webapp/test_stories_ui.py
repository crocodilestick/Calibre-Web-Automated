# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Web stories page says what a check found."""

import os
import time

import pytest

pytestmark = pytest.mark.webapp

LINK = "https://archiveofourown.org/works/1"


@pytest.fixture
def story(api_app, monkeypatch):
    import cwa_web_stories as stories

    from cps import config
    from cps.api import web_stories as api

    def clear():
        for s in stories.entries():
            stories.remove(s["id"])
    monkeypatch.setattr(api.plugin_store, "is_on", lambda name: True)
    monkeypatch.setattr(api, "_start", lambda story_id: None)
    monkeypatch.setattr(config, "config_uploading", 1, raising=False)
    working = {}
    monkeypatch.setattr(api, "_working", lambda: dict(working))
    clear()
    row = stories.add(LINK, user_id=1, user_name="admin")
    stories.update(row["id"], state=stories.FOLLOWING, title="The Long Road", chapters=4, book_id=1,
                   checked_at=time.time() - 7200, updated_at=time.time() - 7200)

    class Story:
        def check_runs(self):
            working[row["id"]] = None

        def check_ends(self, **changes):
            stories.update(row["id"], checked_at=time.time(), **changes)
            working.clear()
    yield Story()
    clear()


def _open(page, live_server):
    page.goto(live_server + "/stories")
    return page.get_by_role("list", name="Followed stories").get_by_role("listitem")


def test_a_check_that_finds_nothing_says_so(page, live_server, story):
    row = _open(page, live_server)
    row.get_by_text("Checked 2 hours ago, new chapters downloaded").wait_for()
    story.check_runs()
    row.get_by_role("button", name="Check now").click()
    row.get_by_text("Looking for new chapters, this can take a minute").wait_for()
    story.check_ends()
    row.get_by_text("Checked just now, no new chapters").wait_for()
    if os.environ.get("CWA_SHOT_DIR"):
        page.screenshot(path=os.path.join(os.environ["CWA_SHOT_DIR"], "stories-checked.png"))


def test_a_failed_check_shows_only_the_error(page, live_server, story):
    story.check_ends(error="The site can't be reached", error_code="unreachable")
    row = _open(page, live_server)
    row.get_by_text("The site can't be reached.").wait_for()
    assert row.get_by_text("no new chapters").count() == 0
