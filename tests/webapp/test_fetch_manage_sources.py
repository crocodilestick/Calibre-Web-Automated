# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Fetch metadata dialog links admins to Settings > Metadata to add or remove sources."""

import os

import pytest

pytestmark = pytest.mark.webapp


def test_fetch_dialog_links_to_source_settings(page, live_server):
    page.goto(live_server + "/book/1/edit")
    page.get_by_role("button", name="Fetch metadata").click()
    sources = page.get_by_role("group", name="Sources")
    link = sources.get_by_role("link", name="+ Add or remove sources")
    link.wait_for()
    assert link.get_attribute("href").endswith("/admin/metadata#community")
    if os.environ.get("CWA_SCREENSHOT_DIR"):
        page.get_by_role("dialog").screenshot(path=os.path.join(os.environ["CWA_SCREENSHOT_DIR"], "fetch-sources.png"))
    with page.context.expect_page() as popup:
        link.click()
    settings = popup.value
    settings.wait_for_load_state()
    assert settings.url.endswith("/admin/metadata#community")
    settings.locator("#community").get_by_role("heading", name="Community providers").wait_for()


def test_sources_switched_off_for_everyone_are_hidden(page, live_server):
    """A provider the admin turned off in Settings isn't offered in the dialog at all."""
    def providers(route):
        response = route.fetch()
        data = response.json()
        for p in data["providers"]:
            p["globally_enabled"] = p["id"] != "google"
        route.fulfill(response=response, json=data)
    page.route("**/api/v1/metadata/providers", providers)
    page.goto(live_server + "/book/1/edit")
    page.get_by_role("button", name="Fetch metadata").click()
    sources = page.get_by_role("group", name="Sources")
    sources.get_by_role("link", name="+ Add or remove sources").wait_for()
    names = sources.get_by_role("button").all_inner_texts()
    assert names and "Google" not in names
