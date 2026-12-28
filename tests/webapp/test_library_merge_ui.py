# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Libraries > Another Calibre library."""

import os
import shutil

import pytest

pytestmark = pytest.mark.webapp


@pytest.fixture
def other(api_app, tmp_path):
    import cwa_jobs
    from cps import config
    folder = tmp_path / "other"
    folder.mkdir()
    shutil.copy(os.path.join(config.config_calibre_dir, "metadata.db"), folder)
    with cwa_jobs.JobStore() as store:
        store.con.execute("DELETE FROM cwa_jobs WHERE kind = 'library_merge'")
        yield folder, store
        store.con.execute("DELETE FROM cwa_jobs WHERE kind = 'library_merge'")


def test_look_copy_and_the_result(page, live_server, other):
    folder, store = other
    page.goto(live_server + "/admin/libraries/merge")
    box = page.get_by_label("Folder of the other library", exact=True)
    box.fill("/nope")
    page.get_by_role("button", name="Look inside").click()
    page.get_by_text("CWA can’t find this folder.").wait_for()
    box.fill(str(folder))
    page.get_by_role("button", name="Look inside").click()
    page.get_by_text("CWA seems to have all of them already.").wait_for()
    page.get_by_role("button", name="Add missing formats").wait_for()
    page.get_by_text("Is the whole library mounted?").wait_for()
    # at the start of the line: the middle can be the ? beside the text, depending on the fonts
    page.get_by_text("Keep both when CWA has the book already").click(position={"x": 5, "y": 5})
    assert page.get_by_role("checkbox", name="Keep both when CWA has the book already").is_checked()
    page.get_by_role("button", name="Copy ").click()
    page.get_by_role("heading", name=f"Copying {folder}").wait_for()
    job = store.list(kind="library_merge")[0]
    assert job.payload["keep_both"] is True

    result = {"books": 9, "added": 5, "formats": 1, "here": 2, "problems": 1, "columns": ["Mood"],
              "first_problems": [{"title": "Gone", "problem": "its files are missing"}]}
    claimed = store.claim("test", lanes=["story"])
    store.complete(claimed.id, "test", result=result)
    page.get_by_role("heading", name=f"Done: {folder}").wait_for()
    page.get_by_text("5 books copied").wait_for()
    page.get_by_text("Copied books keep the date they were added to the other library").wait_for()
    page.get_by_text("1 book you had got formats they lacked").wait_for()
    page.get_by_text("What went wrong").click()
    page.get_by_text("Gone: its files are missing").wait_for()


def test_stopping(page, live_server, other):
    folder, _store = other
    page.goto(live_server + "/admin/libraries/merge")
    page.get_by_label("Folder of the other library", exact=True).fill(str(folder))
    page.get_by_role("button", name="Look inside").click()
    page.get_by_role("button", name="Add missing formats").click()
    page.get_by_role("button", name="Stop", exact=True).click()
    page.get_by_text("Stopped. The books copied so far are in.").wait_for()
