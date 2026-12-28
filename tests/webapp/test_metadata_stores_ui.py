# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Settings > Metadata: every added Amazon or Kobo store is a provider; add one, then remove it."""

import os
import re

import pytest

pytestmark = pytest.mark.webapp


def test_add_and_remove_an_amazon_store(page, live_server):
    page.goto(live_server + "/admin/metadata")
    section = page.locator("section", has=page.get_by_role("heading", name="Providers", exact=True))
    stores = section.get_by_role("group", name="Amazon stores")
    stores.get_by_label("Amazon store to add").select_option("de")
    stores.get_by_role("button", name="Add as provider").click()
    # listed straight away, before saving
    section.get_by_text("Amazon.de", exact=True).wait_for()
    section.get_by_role("button", name=re.compile(r"^Save \d+ change")).click()
    section.get_by_role("button", name="Saved").wait_for()
    if os.environ.get("CWA_SCREENSHOT_DIR"):
        section.screenshot(path=os.path.join(os.environ["CWA_SCREENSHOT_DIR"], "amazon-stores.png"))

    page.goto(live_server + "/book/1/edit")
    page.get_by_role("button", name="Fetch metadata").click()
    page.get_by_role("group", name="Sources").get_by_role("button", name="Amazon.de").wait_for()

    page.goto(live_server + "/admin/metadata")
    section = page.locator("section", has=page.get_by_role("heading", name="Providers", exact=True))
    section.get_by_role("button", name="Remove amazon.de").click()
    assert section.get_by_text("Amazon.de", exact=True).count() == 0
    section.get_by_role("button", name=re.compile(r"^Save \d+ change")).click()
    section.get_by_role("button", name="Saved").wait_for()


def test_add_and_remove_a_kobo_store(page, live_server):
    page.goto(live_server + "/admin/metadata")
    section = page.locator("section", has=page.get_by_role("heading", name="Providers", exact=True))
    stores = section.get_by_role("group", name="Kobo stores")
    stores.get_by_label("Kobo store to add").select_option(label="Brazil")
    stores.get_by_role("button", name="Add as provider").click()
    section.get_by_text("Kobo Brazil", exact=True).wait_for()
    assert section.get_by_text("Kobo", exact=True).count() == 1  # the one that follows the language stays
    section.get_by_role("button", name=re.compile(r"^Save \d+ change")).click()
    section.get_by_role("button", name="Saved").wait_for()
    if os.environ.get("CWA_SCREENSHOT_DIR"):
        section.screenshot(path=os.path.join(os.environ["CWA_SCREENSHOT_DIR"], "kobo-stores.png"))

    page.goto(live_server + "/book/1/edit")
    page.get_by_role("button", name="Fetch metadata").click()
    page.get_by_role("group", name="Sources").get_by_role("button", name="Kobo Brazil").wait_for()

    page.goto(live_server + "/admin/metadata")
    section = page.locator("section", has=page.get_by_role("heading", name="Providers", exact=True))
    section.get_by_role("button", name="Remove Brazil").click()
    assert section.get_by_text("Kobo Brazil", exact=True).count() == 0
    section.get_by_role("button", name=re.compile(r"^Save \d+ change")).click()
    section.get_by_role("button", name="Saved").wait_for()
