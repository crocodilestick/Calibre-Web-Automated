# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The upload page follows each file from queued to the library, also after a refresh."""

import re

import pytest

pytestmark = pytest.mark.webapp

PHONE = {"width": 390, "height": 844}


@pytest.fixture
def ingest(api_app, tmp_path, monkeypatch):
    """The job table the page reads, with this test as its worker."""
    from cps import config, editbooks
    from cps.services import task_jobs
    import cwa_jobs  # not at the top: loaded before the app, the scripts get their own copy of cps.paths
    folder, db = tmp_path / "ingest", str(tmp_path / "jobs.db")
    monkeypatch.setattr(editbooks, "get_ingest_dir", lambda: str(folder))
    monkeypatch.setattr(task_jobs, "store", lambda: cwa_jobs.JobStore(db))  # one per server thread
    monkeypatch.setattr(task_jobs, "worker_alive", lambda: True)
    saved = config.config_uploading, config.config_check_extensions
    config.config_uploading, config.config_check_extensions = 1, 0
    yield cwa_jobs.JobStore(db)
    config.config_uploading, config.config_check_extensions = saved


def _choose(page, *names):
    page.locator("main input[type=file]").set_input_files(
        [{"name": n, "mimeType": "application/octet-stream", "buffer": b"book"} for n in names])
    page.get_by_role("button", name=re.compile(f"^Upload {len(names)}")).click()


def _row(page, text):
    return page.locator("main li").filter(has_text=text)


def test_each_file_is_followed_to_its_end(page, live_server, ingest):
    page.goto(live_server + "/upload")
    _choose(page, "dune.epub", "broken.pdf", "again.epub")
    for name in ("dune.epub", "broken.pdf", "again.epub"):
        _row(page, name).get_by_text("Queued").wait_for()
    job = ingest.claim("w", ["writer"])
    _row(page, "dune.epub").get_by_text("Importing…").wait_for()
    assert _row(page, "broken.pdf").get_by_text("Queued").count() == 1
    ingest.complete(job.id, "w", {"book_id": 1})
    _row(page, "Dune").get_by_text("In your library").wait_for()
    ingest.complete(ingest.claim("w", ["writer"]).id, "w", {"exit": 0})
    failed = _row(page, "broken.pdf")
    failed.get_by_text("CWA couldn’t import this file.").wait_for()
    assert failed.get_by_role("link", name="Open the logs").count() == 1
    ingest.complete(ingest.claim("w", ["writer"]).id, "w", {"duplicate": True, "book_id": 2})
    page.get_by_text("Already in your library").wait_for()
    assert page.get_by_text("once processed").count() == 0  # nothing is on its way any more

    # Everything is still there after a refresh, and stays away once cleared.
    page.reload()
    _row(page, "broken.pdf").get_by_text("Failed").wait_for()
    assert page.get_by_role("button", name=re.compile("^Upload")).count() == 0
    page.set_viewport_size(PHONE)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("link", name="Dune", exact=True).click()
    page.wait_for_url("**/book/1")
    page.go_back()
    page.get_by_role("button", name="Clear finished").click()
    assert page.locator("main li").count() == 0
    with page.expect_response("**/api/v1/uploads"):
        page.reload()
    page.get_by_text("Drop books anywhere on this page").wait_for()
    assert page.locator("main li").count() == 0


def test_the_same_file_can_go_again(page, live_server, ingest):
    page.goto(live_server + "/upload")
    _choose(page, "broken.pdf")
    _row(page, "broken.pdf").get_by_text("Queued").wait_for()
    ingest.fail(ingest.claim("w", ["writer"]).id, "w", "ingest processor exited with 1")
    _row(page, "broken.pdf").get_by_text("Failed").wait_for()
    _choose(page, "broken.pdf")
    _row(page, "broken.pdf").get_by_text("Queued").wait_for()
    assert _row(page, "broken.pdf").count() == 2


def test_a_book_can_be_uploaded_in_russian(page, live_server, ingest):
    """A translated header name ("Accept" is a button too) stops the upload in the browser."""
    from cps import web_messages
    body = "window.__cwa_i18n={};document.documentElement.lang='ru';".format(web_messages.payload("ru"))
    page.route("**/i18n.js", lambda route: route.fulfill(content_type="text/javascript", body=body))
    page.route(re.compile(r"/api/v1/auth/me$"),
               lambda route: route.fulfill(json={**route.fetch().json(), "locale": "ru"}))
    page.goto(live_server + "/upload")
    page.locator("main input[type=file]").set_input_files(
        [{"name": "dune.epub", "mimeType": "application/octet-stream", "buffer": b"book"}])
    with page.expect_response("**/api/v1/upload") as sent:
        page.get_by_role("button", name=re.compile("^Загрузить 1")).click()
    assert sent.value.ok
    _row(page, "dune.epub").get_by_text("В очереди").wait_for()
