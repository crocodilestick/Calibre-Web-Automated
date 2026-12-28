# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Setting up notifications: the admin's page, then the profile."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notify_servers  # noqa: E402

pytestmark = pytest.mark.webapp


@pytest.fixture
def fake(api_app, monkeypatch):
    notify_servers.reset()
    server = notify_servers.start(monkeypatch)
    yield server
    server.close()
    notify_servers.reset()


def test_admin_sets_up_and_links(page, live_server, fake):
    page.goto(live_server + "/settings")
    page.get_by_role("link", name="Set up notifications").click()
    page.wait_for_url("**/admin/integrations/notifications")
    page.get_by_label("Bot token").fill(notify_servers.BOT_TOKEN)
    page.get_by_role("button", name="Connect bot").click()
    page.get_by_text("@cwa_test_bot").wait_for()
    page.get_by_label("ntfy server").fill(fake.url)
    page.get_by_role("region", name="ntfy").get_by_role("button", name="Save").click()
    page.get_by_text("Saved.", exact=True).wait_for()
    page.get_by_label("Apprise address").fill("ntfy://{}/admins".format(fake.url.split("//")[1]))
    page.get_by_role("button", name="Add address").click()
    page.get_by_role("button", name="Send a test").click()
    page.get_by_text("Test message sent.").wait_for()
    assert fake.ntfy[0][0] == "admins"

    # Right under the bot, without a trip to the profile.
    mine = page.get_by_role("region", name="Your own messages")
    mine.get_by_role("button", name="Link Telegram").click()
    url = mine.get_by_role("link", name="Open @cwa_test_bot").get_attribute("href")
    mine.get_by_role("button", name="I pressed Start").click()
    mine.get_by_text("Nothing from you yet.").wait_for()
    token = url.split("start=")[1]
    mine.get_by_role("img", name="QR code that opens the bot").wait_for()
    mine.get_by_text("/start " + token, exact=True).wait_for()  # for a computer without Telegram
    mine.get_by_role("button", name="Copy message").click()
    mine.get_by_role("button", name="Copied").wait_for()
    fake.press_start(token)
    mine.get_by_role("button", name="I pressed Start").click()
    mine.get_by_text("Linked to @reader_tg").wait_for()
    mine.get_by_role("button", name="Suggest one").click()
    mine.get_by_role("button", name="Save topic").click()
    mine.get_by_text("Topic saved.").wait_for()
    mine.get_by_role("button", name="Send me a test").click()
    mine.get_by_text("Test message sent to Telegram and ntfy.").wait_for()
    assert fake.telegram[0][0] == "77" and fake.ntfy[1][0].startswith("cwa-")
    page.goto(live_server + "/settings")
    page.get_by_role("region", name="Notifications").get_by_text("Linked to @reader_tg").wait_for()


def test_offered_where_books_are_requested(page, live_server, fake, monkeypatch):
    from cps.api import download_sources as api

    source = {"id": "src1", "name": "Shelfmark", "kind": "shelfmark"}
    monkeypatch.setattr(api, "_all", lambda: [source])
    monkeypatch.setattr(api, "_usable", bool)
    monkeypatch.setattr(api, "_usable_sources", lambda: [source])
    offer = page.get_by_text("Get a message when your book is ready")
    with page.expect_response("**/auth/me/notifications"):
        page.goto(live_server + "/search/sources")
    page.get_by_role("complementary", name="Your downloads").wait_for()
    assert offer.count() == 0  # nothing to link to yet

    page.goto(live_server + "/admin/integrations/notifications")
    page.get_by_label("Bot token").fill(notify_servers.BOT_TOKEN)
    page.get_by_role("button", name="Connect bot").click()
    page.get_by_text("Bot connected.").wait_for()
    page.goto(live_server + "/search/sources")
    offer.click()
    page.get_by_role("button", name="Link Telegram").click()
    url = page.get_by_role("link", name="Open @cwa_test_bot").get_attribute("href")
    fake.press_start(url.split("start=")[1])
    page.get_by_role("button", name="I pressed Start").click()
    page.get_by_text("Linked to @reader_tg").wait_for()
    with page.expect_response("**/auth/me/notifications"):
        page.reload()
    page.get_by_role("complementary", name="Your downloads").wait_for()
    assert offer.count() == 0  # linked, so nothing to offer


def test_choices_and_texts(page, live_server, fake):
    from cps import config, ub
    from cps.services import notifications
    page.goto(live_server + "/admin/integrations/notifications")
    page.get_by_label("ntfy server").fill(fake.url)
    page.get_by_role("region", name="ntfy").get_by_role("button", name="Save").click()
    mine = page.get_by_role("region", name="Your own messages")
    mine.get_by_label("ntfy topic").fill("boss")
    mine.get_by_role("button", name="Save topic").click()
    asked = mine.get_by_label("Someone requests a book")
    assert asked.is_checked() and not mine.get_by_label("Books wait in Review").is_checked()
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        asked.locator("xpath=..").get_by_text("Someone requests a book").click()
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        mine.get_by_text("Every week", exact=True).click()
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        mine.get_by_label("Day of the week").select_option(label="Sunday")

    texts = page.get_by_role("region", name="Message texts")
    texts.get_by_role("button", name="Book is in the library").click()
    texts.get_by_label("Message title").fill("It's here")
    texts.get_by_label("Message text").fill("Enjoy ")
    texts.get_by_role("button", name="Title", exact=True).click()
    texts.get_by_test_id("preview").get_by_text("Enjoy Piranesi").wait_for()
    texts.get_by_role("button", name="Save").click()
    texts.get_by_text("Text saved.").wait_for()

    links = page.get_by_role("region", name="Links in messages")
    links.get_by_role("button", name="Use http").click()
    links.get_by_role("button", name="Save").click()
    links.get_by_text("Saved.", exact=True).wait_for()

    page.get_by_label("Apprise address").fill("ntfy://{}/club".format(fake.url.split("//")[1]))
    page.get_by_role("button", name="Add address").click()
    alerts = page.get_by_role("region", name="Admin alerts elsewhere")
    alerts.get_by_role("button", name="Choose what it gets").click()
    assert alerts.get_by_text("Books you request").count() == 0
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        alerts.get_by_text("Every day", exact=True).click()

    page.reload()
    assert not mine.get_by_label("Someone requests a book").is_checked()
    assert mine.get_by_label("Day of the week").input_value() == "6"
    ub.session.rollback()
    config.load()
    saved = notifications.load()
    assert saved["texts"]["arrived"] == {"title": "It's here", "body": "Enjoy {title}"}
    assert saved["address"].startswith("http") and saved["alerts"][0]["digest"]["every"] == "day"
