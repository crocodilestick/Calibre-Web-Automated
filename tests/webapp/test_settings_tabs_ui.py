# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The server's configuration, spread over the Settings tabs it belongs to."""

import re

import pytest

pytestmark = pytest.mark.webapp


def _section(page, title):
    return page.locator("section", has=page.get_by_role("heading", name=title, exact=True))


def _toggle(section, label):
    section.locator("label").filter(has_text=label).first.click()


def _save(section):
    section.get_by_role("button", name=re.compile(r"^Save \d+ changes?$")).click()
    section.get_by_role("button", name="Saved", exact=True).wait_for()


@pytest.fixture
def kept_config(api_app):
    """Puts back the settings a test changes."""
    from cps import config, ub
    names = ("config_uploading", "config_upload_formats", "config_check_extensions", "config_embed_metadata",
             "config_password_min_length", "config_request_url", "config_request_label")
    before = {n: getattr(config, n) for n in names}
    yield config
    for name, value in before.items():
        setattr(config, name, value)
    ub.session.expire_all()  # the server thread saved; this thread's copy of the row is old
    config.save()


@pytest.mark.parametrize("old, new", [("config", "sign-in"), ("domains", "sign-in/registration")])
def test_old_addresses_lead_to_the_new_tab(page, live_server, old, new):
    page.goto(f"{live_server}/admin/{old}")
    page.wait_for_url(f"**/admin/{new}")
    nav = page.get_by_role("navigation", name="Settings")
    assert nav.get_by_role("link", name="Sign-in").get_attribute("aria-current") == "page"
    assert nav.get_by_role("link", name="Configuration").count() == 0
    assert not page.problems.errors, page.problems.errors


def test_libraries_tab_holds_the_folders_too(page, live_server):
    page.goto(live_server + "/admin/libraries/new")
    nav, views = (page.get_by_role("navigation", name=n) for n in ("Settings", "Views"))
    assert views.get_by_role("link", name="Your libraries").get_attribute("aria-current") == "page"
    views.get_by_role("link", name="Folders and files").click()
    _section(page, "Library folder").wait_for()
    _section(page, "Originals folder").wait_for()
    assert views.get_by_role("link", name="Folders and files").get_attribute("aria-current") == "page"
    assert nav.get_by_role("link", name="Libraries").get_attribute("aria-current") == "page"
    assert not page.problems.errors, page.problems.errors


def test_repair_is_a_view_of_the_metadata_tab(page, live_server):
    page.goto(live_server + "/admin/metadata")
    nav, views = (page.get_by_role("navigation", name=n) for n in ("Settings", "Views"))
    views.get_by_role("link", name="Repair").click()
    _section(page, "Books with missing details").wait_for()
    assert views.get_by_role("link", name="Repair").get_attribute("aria-current") == "page"
    assert nav.get_by_role("link", name="Metadata").get_attribute("aria-current") == "page"
    page.get_by_role("button", name="Check your library").click()
    page.get_by_text(re.compile(r"books? checked, ")).wait_for()
    page.get_by_role("button", name="Check again").wait_for()
    assert not page.problems.errors, page.problems.errors


def test_the_arrows_reach_the_last_tab(page, live_server):
    page.goto(live_server + "/admin/users")
    nav = page.get_by_role("navigation", name="Settings")
    more, earlier = (nav.get_by_role("button", name=n) for n in ("More tabs", "Earlier tabs"))
    more.wait_for()
    assert earlier.count() == 0
    for _ in range(6):
        if not more.count():
            break
        more.click()
        page.wait_for_timeout(600)
    assert more.count() == 0
    nav.get_by_role("link", name="Support").click()
    page.wait_for_url("**/admin/support")
    earlier.wait_for()
    assert not page.problems.errors, page.problems.errors


def test_calibre_plugins_are_under_integrations(page, live_server):
    page.goto(live_server + "/admin/integrations")
    views = page.get_by_role("navigation", name="Views")
    views.get_by_role("link", name="Calibre plugins").click()
    page.wait_for_url("**/admin/integrations/plugins")
    _section(page, "Calibre plugins").wait_for()
    assert page.get_by_role("navigation", name="Settings").get_by_role("link", name="Integrations").get_attribute("aria-current") == "page"
    page.goto(live_server + "/admin/import")
    assert views.get_by_role("link", name="Calibre plugins").count() == 0
    assert not page.problems.errors, page.problems.errors


def test_uploads_save_across_groups_and_keep_the_format_order(page, live_server, kept_config):
    kept_config.config_upload_formats = "pdf,epub,xyz"
    kept_config.config_check_extensions = True
    kept_config.config_uploading = 1
    kept_config.save()
    page.goto(live_server + "/admin/import")
    uploads = _section(page, "Uploads")
    # A format added by hand is still offered.
    assert uploads.get_by_role("button", name="xyz", exact=True).get_attribute("aria-pressed") == "true"
    pdf = uploads.get_by_role("button", name="pdf", exact=True)
    pdf.click()
    pdf.click()
    uploads.get_by_role("button", name="Saved", exact=True).wait_for()
    uploads.get_by_role("button", name="epub", exact=True).click()
    _toggle(uploads, "Check that files are what they claim")
    _save(uploads)
    assert kept_config.config_upload_formats == "pdf,xyz"
    assert not kept_config.config_check_extensions
    assert not page.problems.errors, page.problems.errors


def test_book_files_is_first_on_metadata_and_saves_both(page, live_server, kept_config):
    from cwa_db import CWA_DB
    enforce = CWA_DB().cwa_settings["auto_metadata_enforcement"]
    embed = bool(kept_config.config_embed_metadata)
    page.goto(live_server + "/admin/metadata")
    files = _section(page, "Book files")
    files.wait_for()
    assert page.locator("main section h2").first.inner_text() == "Book files"
    try:
        _toggle(files, "Write metadata and covers into book files")
        _toggle(files, "Add metadata when a book leaves CWA")
        _save(files)
        assert bool(CWA_DB().cwa_settings["auto_metadata_enforcement"]) != bool(enforce)
        assert bool(kept_config.config_embed_metadata) != embed
    finally:
        CWA_DB().update_cwa_settings({"auto_metadata_enforcement": enforce})
    assert not page.problems.errors, page.problems.errors


def test_password_length_is_checked_before_saving(page, live_server, kept_config):
    page.goto(live_server + "/admin/sign-in/security")
    rules = _section(page, "Password rules")
    rules.get_by_label("Shortest password").fill("41")
    rules.get_by_text("Must be a whole number between 1 and 40").wait_for()
    assert rules.get_by_role("button", name="Fix to save").is_disabled()
    rules.get_by_label("Shortest password").fill("12")
    _save(rules)
    assert kept_config.config_password_min_length == 12


def test_request_button_says_why_an_address_is_refused(page, live_server, kept_config):
    page.goto(live_server + "/admin/integrations")
    button = _section(page, "Request button")
    button.get_by_label("Your own request page").fill("javascript:alert(1)")
    button.get_by_role("button", name="Save 1 change").click()
    button.get_by_role("alert").wait_for()
    button.get_by_label("Your own request page").fill("/request")
    _save(button)
    assert kept_config.config_request_url == "/request"


def test_search_opens_a_moved_setting(page, live_server):
    page.goto(live_server + "/")
    box = page.get_by_role("combobox").first
    box.fill("port for download")
    page.get_by_role("option").filter(has_text="Port for download links").first.click()
    page.wait_for_url("**/admin/kobo#find=*")
    page.get_by_label("Port for download links").wait_for()


def test_support_tab_links_to_the_project(page, live_server):
    page.goto(live_server + "/admin/support")
    section = _section(page, "Lend a hand")
    section.wait_for()
    links = {a.get_attribute("href") for a in page.locator("main a[target=_blank]").all()}
    assert {"https://ko-fi.com/crocodilestick", "https://github.com/crocodilestick/Calibre-Web-Automated",
            "https://github.com/crocodilestick/cwa-metadata-providers",
            "https://hosted.weblate.org/projects/calibre-web-automated/"} <= links
    _section(page, "Get help").get_by_role("link", name="Open the wiki").click()
    page.wait_for_url("**/wiki")
    assert not page.problems.errors, page.problems.errors


def test_updates_points_to_support(page, live_server):
    page.goto(live_server + "/admin/updates")
    page.get_by_role("link", name="Ways to support the project").click()
    page.wait_for_url("**/admin/support")
    assert not page.problems.errors, page.problems.errors


def test_kobo_tab_says_what_the_koreader_plugin_adds(make_page, live_server):
    page = make_page(viewport={"width": 390, "height": 844})
    page.goto(live_server + "/admin/kobo")
    section = _section(page, "Why there’s a KOReader plugin")
    section.get_by_text("Highlights you make in KOReader").wait_for()
    assert section.get_by_text("With the plugin", exact=True).count() == 4
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    section.get_by_role("link", name="Get the plugin").click()
    page.wait_for_url("**/settings/koreader#pair")
    page.get_by_role("heading", name="1. Choose what to install").wait_for()
