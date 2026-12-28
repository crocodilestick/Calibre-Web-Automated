# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The KOReader sync page: a sync password per device, renaming and removing them."""

import re

import pytest

from webapp_helpers import DESKTOP, PHONE

pytestmark = pytest.mark.webapp

URL = "/settings/koreader"
MANUAL = URL + "/manual"
DEVICES = URL + "/devices"


@pytest.fixture
def sync(request, monkeypatch, api_app):
    from cps import ub
    from cps.api import koreader
    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: getattr(request, "param", True))
    yield
    from cps.progress_syncing.models import KOSyncAppPassword
    ub.session.rollback()
    ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.token_type == 2).delete()
    KOSyncAppPassword.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
    ub.session.query(KOSyncAppPassword).delete()
    ub.session.commit()


def test_sync_password_per_device(page, live_server, sync):
    from playwright.sync_api import expect
    page.goto(live_server + DEVICES)
    step = page.get_by_role("region", name="Your devices")
    step.get_by_placeholder("Kobo Clara, Phone…").fill("Kobo Clara")
    step.get_by_role("button", name="Create sync password").click()
    shown = step.locator("code")
    expect(shown).to_have_count(1)
    first = shown.inner_text().strip()
    assert len(first) == 16
    devices = step.get_by_role("list", name="Your devices")
    expect(devices).to_contain_text("Kobo Clara")
    expect(devices).to_contain_text("Not used yet")

    step.get_by_placeholder("Kobo Clara, Phone…").fill("Phone")
    step.get_by_role("button", name="Create sync password").click()
    expect(shown).not_to_have_text(first)
    expect(devices.get_by_role("listitem")).to_have_count(2)

    step.get_by_role("button", name="Rename Phone").click()
    step.get_by_label("Device name").fill("Pixel 8")
    step.get_by_role("button", name="Save").click()
    expect(devices).to_contain_text("Pixel 8")

    page.reload()
    expect(shown).to_have_count(0)
    expect(devices.get_by_role("listitem")).to_have_count(2)
    step.get_by_role("button", name="Remove Kobo Clara").click()
    step.get_by_role("button", name="Remove", exact=True).click()
    expect(devices.get_by_role("listitem")).to_have_count(1)
    expect(devices).to_contain_text("Pixel 8")


def test_steps_follow_the_app(page, live_server, sync):
    from playwright.sync_api import expect
    page.goto(live_server + MANUAL)
    expect(page.get_by_text(live_server + "/kosync", exact=True)).to_be_visible()
    expect(page.get_by_role("region", name="2. Enter it in KOReader")).to_contain_text("Custom sync server")
    page.get_by_role("link", name="Readest and other apps").click()
    expect(page.get_by_text(live_server + "/grimmory", exact=True)).to_be_visible()
    for name, words in (("Another app", "KOSync"), ("Readest", "Grimmory")):
        button = page.get_by_role("button", name=name, exact=True)
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(page.locator("ol[data-app]")).to_contain_text(words)


@pytest.mark.parametrize("sync", [False], indirect=True)
def test_turned_off(page, live_server, sync):
    from playwright.sync_api import expect
    page.goto(live_server + URL)
    # Admins get the server switch on this page (the KOReader tab of Settings).
    expect(page.get_by_text("Sync is off, so the steps below wait")).to_be_visible()
    switch = page.get_by_role("heading", name="KOReader sync for this server")
    for path in (URL, MANUAL, DEVICES):
        page.goto(live_server + path)
        expect(switch).to_have_count(1)
    expect(page.get_by_role("button", name="Create sync password")).to_be_disabled()


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_no_sideways_scroll(make_page, live_server, sync, viewport):
    page = make_page(viewport)
    for path in (MANUAL, URL + "/apps", DEVICES):
        page.goto(live_server + path)
        page.get_by_role("button", name="Create sync password").click()
        page.get_by_text("Enter it in your reading app now").wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), path


@pytest.fixture
def no_send_shelf(api_app):
    from cps import ub

    def clear():
        ub.session.rollback()
        admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
        for shelf in ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == admin.id,
                                                      ub.Shelf.name == "Send to device").all():
            ub.session.delete(shelf)
        settings = dict(admin.view_settings or {})
        settings.pop("koreader", None)
        admin.view_settings = settings
        ub.session.commit()
    clear()
    yield
    clear()


def test_send_to_device_shelf(page, live_server, sync, no_send_shelf):
    from playwright.sync_api import expect
    page.goto(live_server + MANUAL)
    step = page.get_by_role("region", name="Send books to KOReader by themselves")
    title = step.get_by_role("heading")
    title.click()
    step.get_by_role("button", name="Make my Send to device shelf").click()
    expect(step.get_by_role("link", name="Send to device")).to_be_visible()
    expect(step).to_contain_text("0 books")
    expect(step.get_by_text(live_server + "/opds/send-to-device", exact=True)).to_be_visible()
    # The names in KOReader 2026.07, its newest release.
    expect(step).to_contain_text("Open the same menu and tap Set sync folder")
    expect(step).to_contain_text("Sync all OPDS catalogs")
    page.reload()
    title.click()
    expect(step.get_by_role("button", name="Make my Send to device shelf")).to_have_count(0)
    expect(step.get_by_role("link", name="Send to device")).to_be_visible()


@pytest.fixture
def dune_highlights(api_app):
    from cps import ub
    from cps.progress_syncing import highlights
    from cps.progress_syncing.models import EXPORT_SOURCE, ReaderAnnotation
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    lines = ["# Dune", "##### Frank Herbert\n", "## Book One"]
    for page in range(1, 8):
        lines += [f"### Page {page} @ 18 December 2026 03:04:05 PM", f"**Highlight number {page}.**"]
    lines += ["\n---\nA note on the last one"]
    highlights.save_note(admin.id, "Frank Herbert - Dune", "\n".join(lines), "KOReader")
    highlights.save_note(admin.id, "Nobody - Lost Book", "# Lost Book\n##### Nobody\n\n### Page 1 @ x\nhi", "KOReader")
    yield
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.source == EXPORT_SOURCE).delete()
    ub.session.commit()


def test_highlights_on_the_book_page(page, live_server, dune_highlights):
    from playwright.sync_api import expect
    page.goto(live_server + "/book/1")
    page.get_by_role("tab", name="Highlights").click()
    section = page.get_by_role("region", name="Your highlights · 7")
    expect(section.get_by_role("listitem")).to_have_count(5)
    expect(section).to_contain_text("Highlight number 1.")
    expect(section).to_contain_text("Book One · page 1")
    section.get_by_role("button", name="Show all 7").click()
    expect(section.get_by_role("listitem")).to_have_count(7)
    expect(section).to_contain_text("A note on the last one")
    page.goto(live_server + "/book/2")
    expect(page.get_by_role("heading", name="Dune Messiah")).to_be_visible()
    expect(page.get_by_role("tab")).to_have_count(0)


def test_highlight_setup_lists_received_books(page, live_server, sync, dune_highlights):
    from playwright.sync_api import expect
    page.goto(live_server + MANUAL + "#highlights")  # a link here opens the folded part
    step = page.get_by_role("region", name="Bring your highlights to CWA")
    expect(step.get_by_text(live_server + "/kosync/notes", exact=True)).to_be_visible()
    expect(step).to_contain_text(
        "Tools → Export highlights → Choose formats and services → Nextcloud Notes")
    expect(step).to_contain_text("Export all notes in all books in history")
    received = step.get_by_role("list", name="Books with highlights")
    expect(received.get_by_role("link", name="Dune")).to_have_attribute("href", "/book/1")
    expect(received).to_contain_text("7 highlights")
    expect(received).to_contain_text("Nobody - Lost Book · no matching book in your library")


def test_export_highlights_from_the_book_page(page, live_server, dune_highlights):
    from playwright.sync_api import expect
    page.goto(live_server + "/book/1")
    page.get_by_role("tab", name="Highlights").click()
    section = page.get_by_role("region", name="Your highlights · 7")
    with page.expect_download() as info:
        section.get_by_role("link", name="Markdown").click()
    download = info.value
    assert download.suggested_filename == "Dune highlights.md"
    md = open(download.path(), encoding="utf-8").read()
    assert md.startswith("# Dune\n*Frank Herbert*\n\n7 highlights")
    assert "**Note:** A note on the last one" in md
    with page.expect_download() as info:
        section.get_by_role("link", name="CSV").click()
    assert info.value.suggested_filename == "Dune highlights.csv"
    expect(section.get_by_role("link", name="Markdown")).to_have_attribute(
        "href", "/api/v1/books/1/highlights/export?format=md")


def test_export_all_highlights_from_profile(page, live_server, dune_highlights):
    from playwright.sync_api import expect
    page.goto(live_server + "/settings")
    section = page.locator("section").filter(has=page.get_by_role("heading", name="Highlights", exact=True))
    expect(section).to_contain_text("8 highlights in 2 books.")
    with page.expect_download() as info:
        section.get_by_role("link", name="Download CSV").click()
    csv_text = open(info.value.path(), encoding="utf-8-sig").read()
    assert csv_text.splitlines()[0] == "Title,Authors,Book ID,Source,Chapter,Page,Date,Highlight,Note"
    assert "Lost Book,Nobody,,KOReader" in csv_text  # unmatched books are kept
    with page.expect_download() as info:
        section.get_by_role("link", name="Download Markdown").click()
    assert info.value.suggested_filename.startswith("highlights ")


def test_profile_without_highlights(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/settings")
    section = page.locator("section").filter(has=page.get_by_role("heading", name="Highlights", exact=True))
    expect(section).to_contain_text("No highlights yet.")
    expect(section.get_by_role("link", name="Download CSV")).to_have_count(0)


def test_choose_what_goes_in_the_download(page, live_server, sync, monkeypatch):
    """Ticked parts come in one zip; a plugin CWA could not fetch is named with a link."""
    import zipfile
    from cps import koreader_bundle
    from playwright.sync_api import expect
    monkeypatch.setattr(koreader_bundle, "fetch", lambda parts: ["zenos"] if "zenos" in parts else [])
    monkeypatch.setattr(koreader_bundle, "_cached", lambda addon_id: None)
    page.goto(live_server + URL)
    section = page.get_by_role("region", name="1. Choose what to install")
    expect(section.get_by_role("button", name="Download the plugin")).to_be_visible()
    section.get_by_role("checkbox", name="The CWA look").check()
    with page.expect_download() as started:
        section.get_by_role("button", name="Download my choice").click()
    assert started.value.suggested_filename == "cwa-koreader.zip"
    names = zipfile.ZipFile(started.value.path()).namelist()
    assert "cwasync.koplugin/extras/settings/bookends_presets/night_shelf.lua" in names
    expect(section.get_by_role("alert")).to_have_count(0)

    section.get_by_role("checkbox", name="ZenOS").last.check()
    with page.expect_download():
        section.get_by_role("button", name="Download my choice").click()
    expect(section.get_by_role("alert").get_by_role("link", name="ZenOS 4.4.2")).to_have_attribute(
        "href", re.compile("github.com/xZenLabs"))


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_pictures_and_select_all(make_page, live_server, sync, viewport):
    from playwright.sync_api import expect
    page = make_page(viewport)
    page.goto(live_server + URL)
    section = page.get_by_role("region", name="1. Choose what to install")
    section.get_by_role("button", name="Select all (recommended)").click()
    expect(section.get_by_role("checkbox", checked=True)).to_have_count(3)
    section.get_by_role("button", name="Clear all").click()
    expect(section.get_by_role("checkbox", checked=True)).to_have_count(0)

    section.get_by_role("button", name="ZenOS: the home page").click()
    large = page.get_by_role("dialog", name="ZenOS")
    expect(large.get_by_role("img", name="ZenOS: the home page")).to_be_in_viewport(ratio=1)
    large.get_by_role("button", name="Next picture").click()
    expect(large).to_contain_text("ZenOS: your library")
    large.get_by_role("button", name="Close").click()
    expect(large).to_have_count(0)
    expect(section.get_by_role("checkbox", checked=True)).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
