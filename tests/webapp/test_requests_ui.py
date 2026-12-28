# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Download requests on the Review page: approving, declining, and what the settings say."""

import os
import re

import pytest

from webapp_helpers import login

pytestmark = pytest.mark.webapp


@pytest.fixture
def waiting(api_app, monkeypatch):
    """Two requests from anna that wait for an admin, and a source that accepts everything."""
    import cwa_external_downloads as d
    from cps.api import download_sources as api

    class Source:
        def search(self, query, kind="ebooks", page=1, scope="both"):
            return {"items": [{"id": "9", "title": "Jonathan Strange & Mr Norrell", "authors": ["Susanna Clarke"],
                               "formats": ["epub"]}], "found": 1, "has_more": False}

        def request(self, item, client_ref, requested_by, kind="ebooks"):
            return {"remote_id": "R-1", "duplicate": False, "message": None}

        def status(self, client_ref, remote_id):
            return {"state": "downloading", "progress": 0.4}

        def cancel(self, client_ref, remote_id):
            return True
    source = {"id": "src1", "name": "Shelfmark", "kind": "shelfmark"}
    monkeypatch.setattr(api, "_all", lambda: [source])
    monkeypatch.setattr(api, "_usable", bool)
    monkeypatch.setattr(api, "_usable_sources", lambda: [source])
    monkeypatch.setattr(api, "_adapter", lambda *a, **k: Source())

    def clear():
        with d._connect() as con:
            con.execute("DELETE FROM cwa_external_downloads")
    clear()
    for item, title, author in (("1", "Dune", "Frank Herbert"), ("2", "Piranesi", "Susanna Clarke")):
        d.add(user_id=2, user_name="anna", source="src1", source_id=item, title=title, authors=author,
              state=d.WAITING)
    yield d
    clear()


def test_approve_and_decline(page, live_server, waiting):
    page.goto(live_server + "/")
    review = page.get_by_role("navigation", name="Library").get_by_role("link", name=re.compile("^Review"))
    page.get_by_text("2 waiting for you").wait_for(state="attached")
    review.click()
    page.get_by_role("link", name=re.compile("^Requests")).click()
    page.wait_for_url(re.compile(r"/admin/review/requests$"))
    rows = page.get_by_role("list", name="Waiting requests").get_by_role("listitem")
    rows.nth(1).wait_for()
    assert page.get_by_role("link", name="Looks like a book you already have").count() == 1  # Dune

    page.get_by_role("button", name="Approve Piranesi").click()
    page.get_by_text("Approved “Piranesi”. Shelfmark is fetching it.").wait_for()
    page.get_by_text(re.compile("^Downloading")).first.wait_for()

    page.get_by_role("button", name="Decline Dune").click()
    page.get_by_label(re.compile("^Reason")).fill("Already on the shelf")
    page.get_by_role("dialog").get_by_role("button", name="Decline").click()
    page.get_by_text("Declined “Dune”.").wait_for()
    page.get_by_text("Reason: Already on the shelf").wait_for()
    rows.first.wait_for(state="detached")
    page.get_by_text(re.compile(r", \d+ waiting for you")).wait_for(state="detached")
    assert {r["title"]: r["state"] for r in waiting.list_requests()[0]} == {
        "Piranesi": "downloading", "Dune": "declined"}


def test_cancel(page, live_server, waiting):
    row = waiting.add(user_id=1, user_name="admin", source="src1", source_id="3", title="Emma", authors="Jane Austen",
                      state=waiting.QUEUED)
    waiting.update(row["id"], state=waiting.DOWNLOADING, remote_id="R-3", progress=0.0)
    page.goto(live_server + "/tasks")
    page.get_by_role("button", name="Cancel Emma").wait_for()
    _shot(page, "tasks-cancel.png")
    page.get_by_role("button", name="Cancel Emma").click()
    page.get_by_text("Cancelled", exact=True).wait_for()
    page.get_by_role("button", name="Cancel Emma").wait_for(state="detached")
    # Other people's waiting requests are declined on the Review page instead.
    assert page.get_by_role("button", name="Cancel Dune").count() == 0
    assert waiting.get(row["id"])["state"] == "cancelled"


@pytest.fixture
def unclear(waiting, monkeypatch):
    """The source has two files, and neither is clearly the book."""
    from cps.api import download_sources as api
    from cps.services.download_sources import SourceError
    sent = []

    class Source(type(api._adapter(None))):
        has_releases = True

        def releases(self, item, kind="ebooks"):
            return [{"id": i, "title": t, "authors": [], "format": "epub", "language": None, "size": "1.2 MB",
                     "availability": 4, "raw": i} for i, t in (("f1", "Clarke collection"), ("f2", "S. Clarke retail"))]

        def request(self, item, client_ref, requested_by, kind="ebooks", release=None):
            if release is None:
                raise SourceError("pick_file", "None of the files Shelfmark found is clearly “{}”".format(
                    item["title"]), 409)
            sent.append(release)
            return super().request(item, client_ref, requested_by, kind)
    monkeypatch.setattr(api, "_adapter", lambda *a, **k: Source())
    return sent


def _shot(page, name):
    if os.environ.get("CWA_SHOT_DIR"):
        page.screenshot(path=os.path.join(os.environ["CWA_SHOT_DIR"], name))


def test_choose_the_file(page, live_server, unclear):
    page.goto(live_server + "/search/sources?q=clarke")
    page.get_by_role("button", name="Download", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Choose the file myself").wait_for()
    dialog.get_by_role("button", name="Download", exact=True).click()
    dialog.get_by_text("Choose one yourself:").wait_for()
    download = dialog.get_by_role("button", name="Download", exact=True)
    files = dialog.get_by_role("radio")
    files.nth(1).wait_for()
    assert files.count() == 2 and download.is_disabled()
    files.nth(1).check()
    _shot(page, "choose-file.png")
    download.click()
    dialog.wait_for(state="hidden")
    assert unclear == ["f2"]


def test_admin_chooses_the_file_while_approving(page, live_server, unclear):
    page.goto(live_server + "/admin/review/requests")
    page.get_by_role("button", name="Approve Piranesi").click()
    dialog = page.get_by_role("dialog").filter(has_text="Choose the file for “Piranesi”")
    dialog.get_by_role("radio").first.check()
    _shot(page, "choose-file-approve.png")
    dialog.get_by_role("button", name="Approve this file").click()
    page.get_by_text("Approved “Piranesi”. Shelfmark is fetching it.").wait_for()
    assert unclear == ["f1"]


def test_setting_and_link_from_integrations(page, live_server, api_app, monkeypatch):
    from cps import config
    monkeypatch.setattr(config, "config_download_approval", False)
    page.goto(live_server + "/admin/integrations")
    toggle = page.get_by_label("Approve requests before they download")
    toggle.wait_for(state="attached")
    toggle.check(force=True)
    with page.expect_response(lambda r: r.request.method == "PATCH") as resp:
        page.get_by_role("button", name="Save", exact=True).click()
    assert resp.value.json()["approval"] is True
    page.get_by_role("link", name="Review › Requests").click()
    page.get_by_text("No requests are waiting.").wait_for()
    config.config_download_approval = False
    config.save()


@pytest.fixture
def uploader(api_app, monkeypatch):
    """reader, allowed to request books, with approval on."""
    from cps import config, constants, ub
    monkeypatch.setattr(config, "config_download_approval", True)
    user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    before = user.role
    user.role = before | constants.ROLE_UPLOAD
    ub.session.commit()
    yield
    ub.session.query(ub.User).filter(ub.User.name == "reader").one().role = before
    ub.session.commit()


def test_what_the_person_asking_sees(make_page, live_server, waiting, uploader):
    page = make_page(logged_in=False)
    login(page, live_server, "reader", "secret123")
    page.wait_for_url(lambda u: "/login" not in u)
    page.goto(live_server + "/search/sources?q=clarke")
    nav = page.get_by_role("navigation", name="Library")
    nav.get_by_role("link", name="Request a book").wait_for()
    assert nav.locator("a[aria-current=page]").count() == 1
    page.get_by_role("button", name="Request", exact=True).click()
    page.get_by_text("An admin has to approve it before it downloads.").wait_for()
    page.get_by_role("button", name="Send request").click()
    mine = page.get_by_role("complementary", name="Your downloads")
    mine.get_by_text("Waiting for an admin’s OK").wait_for()

    (row,), __ = waiting.list_requests(waiting=True, limit=1)
    assert row["user_name"] == "reader" and row["title"] == "Jonathan Strange & Mr Norrell"
    waiting.move(row["id"], (waiting.WAITING,), waiting.DECLINED, error="Too long")
    page.reload()
    mine.get_by_text("Reason: Too long").wait_for()
    page.get_by_role("button", name="Request", exact=True).wait_for()  # may ask again


def test_ask_for_a_book_no_source_has(page, make_page, live_server, waiting, uploader):
    reader = make_page(logged_in=False)
    login(reader, live_server, "reader", "secret123")
    reader.wait_for_url(lambda u: "/login" not in u)
    reader.goto(live_server + "/search/sources?q=The+Wood")
    reader.get_by_text("Can’t find it? Ask for it anyway").click()
    form = reader.get_by_role("form", name="Ask for a book")
    assert form.get_by_label("Title").input_value() == "The Wood"
    form.get_by_label("Author").fill("Susanna Clarke")
    form.get_by_label("Note").fill("The illustrated one")
    form.get_by_role("button", name="Ask for this book").click()
    form.get_by_text("Asked for “The Wood”.").wait_for()
    reader.get_by_role("complementary", name="Your downloads").get_by_text("Asked an admin").wait_for()

    page.goto(live_server + "/admin/review/requests")
    row = page.get_by_role("list", name="Waiting requests").get_by_role("listitem").filter(has_text="The Wood")
    row.get_by_text("“The illustrated one”").wait_for()
    assert row.get_by_role("link", name="Upload it").is_visible()
    row.get_by_role("button", name="Pick the book for The Wood").click()
    dialog = page.get_by_role("dialog", name="Pick the book")
    dialog.get_by_label("Search the library").fill("Emma")
    dialog.get_by_role("button", name=re.compile("^Emma")).click()
    page.get_by_text("“The Wood” is done.").wait_for()
    (done,) = [r for r in waiting.list_requests()[0] if r["title"] == "The Wood"]
    assert done["state"] == "in_library" and done["book_id"] == 3


def test_request_page_without_a_source(make_page, live_server, api_app, monkeypatch):
    from cps import config
    monkeypatch.setattr(config, "config_download_ask_everyone", True)
    page = make_page(logged_in=False)
    login(page, live_server, "reader", "secret123")
    page.wait_for_url(lambda u: "/login" not in u)
    page.get_by_role("link", name="Request a book").first.click()
    page.get_by_role("form", name="Ask for a book").wait_for()
    page.get_by_role("heading", name="Your requests").wait_for()
    assert page.get_by_role("button", name="Search", exact=True).count() == 0
