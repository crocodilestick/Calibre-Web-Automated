# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Settings > Metadata: the wrench next to a provider opens its own settings."""

import os

import pytest

pytestmark = pytest.mark.webapp


def test_wrench_saves_and_clears_a_provider_key(page, live_server):
    page.goto(live_server + "/admin/metadata")
    section = page.locator("section", has=page.get_by_role("heading", name="Providers", exact=True))
    # providers without settings get no wrench
    assert section.get_by_role("button", name="Kobo settings").count() == 0
    if os.environ.get("CWA_SCREENSHOT_DIR"):
        section.screenshot(path=os.path.join(os.environ["CWA_SCREENSHOT_DIR"], "provider-wrenches.png"))
    section.get_by_role("button", name="ComicVine settings").click()
    dialog = page.get_by_role("dialog", name="ComicVine settings")
    dialog.get_by_text("Get one here").wait_for()
    dialog.get_by_label("API key").fill("my-comicvine-key")
    if os.environ.get("CWA_SCREENSHOT_DIR"):
        dialog.screenshot(path=os.path.join(os.environ["CWA_SCREENSHOT_DIR"], "provider-settings.png"))
    dialog.get_by_role("button", name="Save").click()
    dialog.get_by_text("Saved.").wait_for()
    assert dialog.get_by_label("API key").input_value() == ""  # typed secret isn't kept on the page
    dialog.get_by_role("button", name="Close").click()

    section.get_by_role("button", name="ComicVine settings").click()
    dialog = page.get_by_role("dialog", name="ComicVine settings")
    key = dialog.get_by_label("API key")
    key.wait_for()
    assert key.get_attribute("placeholder") == "Saved, type to replace"
    dialog.get_by_role("button", name="Remove").click()
    dialog.get_by_role("button", name="Save").click()
    dialog.get_by_text("Saved.").wait_for()
    assert dialog.get_by_label("API key").get_attribute("placeholder") != "Saved, type to replace"


def test_hardcover_token_is_under_metadata(page, live_server):
    page.goto(live_server + "/admin/metadata")
    page.get_by_role("button", name="Hardcover settings").click()
    page.get_by_role("dialog", name="Hardcover settings").get_by_label("API token").wait_for()


def test_setup_pills_and_test_connection(page, live_server):
    page.goto(live_server + "/admin/metadata")
    section = page.locator("section", has=page.get_by_role("heading", name="Providers", exact=True))
    # Google works without a key, so it only gets the soft pill
    section.get_by_role("button", name="No key").first.wait_for()
    if os.environ.get("CWA_SCREENSHOT_DIR"):
        section.screenshot(path=os.path.join(os.environ["CWA_SCREENSHOT_DIR"], "provider-pills.png"))
    section.get_by_role("button", name="Google settings").click()
    dialog = page.get_by_role("dialog", name="Google settings")
    dialog.get_by_role("button", name="Test connection").click()
    dialog.get_by_role("status").wait_for(timeout=30000)
    if os.environ.get("CWA_SCREENSHOT_DIR"):
        dialog.screenshot(path=os.path.join(os.environ["CWA_SCREENSHOT_DIR"], "provider-test.png"))
