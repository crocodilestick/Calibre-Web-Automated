# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Browser flows for the user table, path picker, shelf downloads and logged-out pages."""

import re

import pytest

from webapp_helpers import PHONE

pytestmark = pytest.mark.webapp


def _png(width, height):
    """A plain brass-coloured RGB PNG."""
    import struct
    import zlib

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\x00" + b"\xe0\xb0\x4a" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def test_bulk_edit_users_grants_role(page, live_server):
    from cps import constants, ub
    page.goto(live_server + "/admin/users")
    page.locator("input[aria-label='Select reader']:visible").check()
    page.locator("input[aria-label='Select german']:visible").check()
    page.get_by_role("button", name="Edit selected").click()

    panel = page.get_by_role("region", name="Edit selected users")
    roles = panel.locator("div", has=page.locator("p.eyebrow", has_text="Roles")).last
    roles.locator("label").filter(has_text=re.compile(r"^\s*Upload")).locator("select").select_option("on")
    panel.get_by_role("button", name=re.compile(r"^Apply")).click()
    panel.get_by_role("status").first.wait_for()

    ub.session.expire_all()
    for name in ("reader", "german"):
        user = ub.session.query(ub.User).filter(ub.User.name == name).one()
        assert user.role & constants.ROLE_UPLOAD, name
        user.role &= ~constants.ROLE_UPLOAD
    ub.session.commit()
    assert not page.problems.errors, page.problems.errors


@pytest.mark.parametrize("width", [390, 768, 1024, 1280, 1920])
def test_bulk_edit_panel_does_not_cover_the_users(browser, admin_state, live_server, width):
    """The panel is as tall as its fields, so the list of users starts below it."""
    ctx = browser.new_context(viewport={"width": width, "height": 900}, storage_state=admin_state)
    ctx.set_default_timeout(10000)
    page = ctx.new_page()
    try:
        page.goto(live_server + "/admin/users")
        page.locator("input[aria-label='Select reader']:visible").check()
        page.get_by_role("button", name="Edit selected").click()
        panel = page.get_by_role("region", name="Edit selected users")
        panel.wait_for()
        box = panel.bounding_box()
        bottom = box["y"] + box["height"]
        apply = panel.get_by_role("button", name=re.compile(r"^Apply")).bounding_box()
        users = page.locator("table:visible, ul:visible:has(input[aria-label='Select reader'])").first.bounding_box()
        assert apply["y"] + apply["height"] <= bottom, "the fields run out of the panel"
        assert users["y"] >= bottom, "the panel covers the users"
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth"), "the fields are wider than the panel"
        cut = panel.locator("label > span").evaluate_all(
            "els => els.filter(e => e.scrollWidth > e.clientWidth).map(e => e.textContent)")
        assert not cut, "labels are cut off"
    finally:
        ctx.close()


def test_users_table_sorts_by_name(page, live_server):
    page.goto(live_server + "/admin/users?sort=name&order=desc")
    page.wait_for_load_state("networkidle")
    names = page.locator("input[aria-label^='Select ']:visible").evaluate_all(
        "els => els.map(e => e.getAttribute('aria-label').slice(7)).filter(n => n !== 'all on this page')")
    assert names == sorted(names, reverse=True), names
    assert not page.problems.errors, page.problems.errors


def test_path_picker_fills_config_field(page, live_server, api_app):
    import os
    from cps import config
    # The first listing comes late, as from a slow disk: it must not replace the path typed meanwhile.
    page.add_init_script("""const real = window.fetch; let calls = 0;
        window.fetch = async (...args) => {
            if (String(args[0].url || args[0]).includes('/pathchooser') && ++calls === 1)
                await new Promise((done) => setTimeout(done, 1000));
            return real(...args);
        };""")
    page.goto(live_server + "/admin/libraries/folders")
    page.get_by_role("button", name="Browse for Calibre library").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Use this folder").wait_for()
    dialog.get_by_label("Path").fill(os.path.dirname(config.config_calibre_dir))
    dialog.get_by_role("button", name="Go").click()
    library = os.path.basename(config.config_calibre_dir.rstrip("/"))
    dialog.get_by_text(f"{library}/", exact=True).click()
    dialog.get_by_text("Up one level").wait_for()
    dialog.get_by_role("button", name="Use this folder").click()
    assert not dialog.is_visible()
    values = page.locator("input").evaluate_all("els => els.map(e => e.value)")
    assert config.config_calibre_dir.rstrip("/") in [v.rstrip("/") for v in values]
    assert not page.problems.errors, page.problems.errors


def test_shelf_download_all_lists_formats(page, live_server, shelves):
    page.goto(live_server + f"/shelves/{shelves['private']}")
    page.get_by_role("button", name="Download all").click()
    region = page.get_by_role("region", name="Download all books")
    region.locator("a[href*='/download/']").first.wait_for()
    assert region.get_by_text("Dune Messiah").first.is_visible()
    assert not page.problems.errors, page.problems.errors


@pytest.mark.parametrize("path", ["/register", "/forgot", "/remote"])
def test_logged_out_pages_load(make_page, live_server, path):
    pg = make_page(PHONE, logged_in=False)
    pg.goto(live_server + path)
    pg.wait_for_load_state("networkidle")
    assert not pg.title().startswith(("Error ", "Not found")), pg.title()
    assert not pg.problems.errors, pg.problems.errors
    width = pg.evaluate("document.documentElement.scrollWidth")
    assert width <= PHONE["width"] + 1


def test_table_cell_edit_saves(page, live_server):
    from cps import calibre_db
    page.goto(live_server + "/table")
    cell = page.get_by_role("button", name="Edit Publisher of Dune Messiah").first
    cell.click()
    editor = page.locator("td input:focus, input:focus").first
    editor.fill("Browser Press")
    editor.press("Enter")
    page.get_by_role("button", name="Edit Publisher of Dune Messiah").filter(has_text="Browser Press").first.wait_for()

    calibre_db.session.expire_all()
    book = calibre_db.get_book(2)
    assert [p.name for p in book.publishers] == ["Browser Press"]

    page.get_by_role("button", name="Edit Publisher of Dune Messiah").first.click()
    editor = page.locator("input:focus").first
    editor.fill("")
    editor.press("Enter")
    page.wait_for_load_state("networkidle")
    assert not page.problems.errors, page.problems.errors


def test_user_columns_toggle_and_persist(page, live_server):
    from cps import ub
    page.goto(live_server + "/admin/users")
    page.get_by_text("Columns", exact=True).click()
    group = page.get_by_role("group", name="Visible columns")
    with page.expect_response(lambda r: r.url.endswith("/admin/users/table-settings") and r.request.method == "PUT"):
        group.get_by_label("eReader e-mail").check()
    header = page.locator("thead").get_by_role("button", name="eReader e-mail")
    header.wait_for()

    ub.session.expire_all()
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    assert admin.view_settings["useredit"]["kindle_mail"] is True

    page.reload()
    page.locator("thead").get_by_role("button", name="eReader e-mail").wait_for()
    page.get_by_text("Columns", exact=True).click()
    page.get_by_role("group", name="Visible columns").get_by_label("eReader e-mail").uncheck()
    header.wait_for(state="detached")
    assert not page.problems.errors, page.problems.errors


def test_admin_sets_and_removes_user_picture(page, live_server, tmp_path, monkeypatch):
    import json
    from cps import ub
    from cps.api import avatars
    store = tmp_path / "user_profiles.json"
    monkeypatch.setattr(avatars, "_profiles_path", lambda: str(store))
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    png = _png(4, 4)
    image = tmp_path / "face.png"
    image.write_bytes(png)

    page.goto(live_server + f"/admin/users/{reader.id}")
    page.get_by_label("Upload a profile picture").set_input_files(str(image))
    page.get_by_role("img", name="Profile picture of reader").wait_for()
    assert json.loads(store.read_text())["reader"].startswith("data:image/jpeg;base64,")

    page.get_by_role("button", name="Remove", exact=True).click()
    page.get_by_role("img", name="Profile picture of reader").wait_for(state="detached")
    assert "reader" not in json.loads(store.read_text())
    assert not page.problems.errors, page.problems.errors


def test_maintenance_invalidates_duplicate_cache(page, live_server):
    page.goto(live_server + "/admin/maintenance")
    page.get_by_role("button", name="Invalidate duplicate cache").click()
    dialog = page.get_by_role("dialog")
    if dialog.count() and dialog.first.is_visible():
        dialog.get_by_role("button").last.click()
    page.get_by_role("status").filter(has_text=re.compile(r"\S")).first.wait_for()
    assert not page.problems.errors, page.problems.errors


def test_stats_tabs_render(page, live_server):
    """Each spine tab opens with its finding headline and draws without page errors."""
    page.goto(live_server + "/admin/stats")
    page.get_by_role("heading", name="What CWA has done so far").wait_for()
    page.get_by_role("heading", name="Each kind of activity, day by day").wait_for()
    for tab, heading in (("Library", "When the books were written"), ("API usage", "Requests by hour of day"),
                         ("Machinery", "History")):
        page.get_by_role("navigation", name="Statistics").get_by_role("link", name=tab).click()
        page.get_by_role("heading", name=heading, exact=True).wait_for()
    page.get_by_role("navigation", name="History").get_by_role("link", name="Imports").click()
    page.wait_for_url(re.compile(r"tab=imports"))
    page.get_by_role("button", name="7 days").click()
    page.wait_for_url(re.compile(r"days=7"))
    assert not page.problems.errors, page.problems.errors


def test_stats_phone_layout(page, live_server):
    page.set_viewport_size(PHONE)
    page.goto(live_server + "/admin/stats?tab=machinery")
    page.get_by_role("heading", name="History", exact=True).wait_for()
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= PHONE["width"], width
    assert not page.problems.errors, page.problems.errors


def test_stats_diagnostics_open(page, live_server):
    page.goto(live_server + "/admin/stats?tab=machinery")
    page.get_by_text("Diagnostics", exact=True).click()
    page.get_by_role("heading", name="Events recorded").wait_for()
    assert not page.problems.errors, page.problems.errors


def test_gdrive_turn_on_and_off(page, live_server, tmp_path, monkeypatch):
    import json
    from cps import config, gdriveutils
    secrets = tmp_path / "client_secrets.json"
    secrets.write_text(json.dumps({"web": {"client_id": "cid", "client_secret": "csec",
                                           "redirect_uris": ["https://books.example/gdrive/callback"]}}))
    monkeypatch.setattr(gdriveutils, "gdrive_support", True)
    monkeypatch.setattr(gdriveutils, "CLIENT_SECRETS", str(secrets))
    monkeypatch.setattr(gdriveutils, "SETTINGS_YAML", str(tmp_path / "settings.yaml"))
    monkeypatch.setattr(gdriveutils, "CREDENTIALS", str(tmp_path / "gdrive_credentials"))
    monkeypatch.setattr(config, "config_use_google_drive", False)
    monkeypatch.setattr(config, "save", lambda: None)

    page.goto(live_server + "/admin/libraries/folders")
    page.get_by_role("button", name="Use Google Drive").click()
    page.get_by_text("Google Drive is on.").wait_for()
    assert config.config_use_google_drive is True
    assert (tmp_path / "settings.yaml").is_file()

    page.get_by_role("button", name="Stop using Google Drive").click()
    page.get_by_role("button", name="Use Google Drive").wait_for()
    assert config.config_use_google_drive is False
    assert not page.problems.errors, page.problems.errors


def test_cwa_settings_schedule_providers_and_formats(page, live_server):
    """Weekday dropdown, provider ranking with switches and format ranking save as real values,
    each from the tab it now lives on, and each section saves only its own fields."""
    from cwa_db import CWA_DB
    import json
    keys = ("archived_cleanup_schedule", "archived_cleanup_schedule_day", "archived_cleanup_schedule_hour",
            "metadata_provider_hierarchy", "metadata_providers_enabled", "duplicate_format_priority",
            "auto_send_delay_minutes")
    before = {k: CWA_DB().cwa_settings[k] for k in keys}
    save = lambda section: section.get_by_role("button", name=re.compile(r"^Save \d+ changes?$"))
    try:
        # The old address lands on Import.
        page.goto(live_server + "/admin/cwa")
        page.wait_for_url("**/admin/import")
        page.goto(live_server + "/admin/mail")
        sends = page.locator("section", has=page.get_by_role("heading", name="Automatic sends"))
        sends.locator("input[name=auto_send_delay_minutes]").fill("99")
        page.get_by_text("Must be between 1 and 60").wait_for()
        assert sends.get_by_role("button", name="Fix to save").is_disabled()
        sends.get_by_role("button", name="Discard").click()
        assert sends.get_by_role("button", name="Saved", exact=True).is_disabled()

        page.goto(live_server + "/admin/maintenance")
        cleanup = page.locator("section", has=page.get_by_role("heading", name="Hidden book cleanup"))
        cleanup.locator("select[name=archived_cleanup_schedule]").select_option("weekly")
        cleanup.locator("select[name=archived_cleanup_schedule_day]").select_option("friday")
        cleanup.locator("select[name=archived_cleanup_schedule_hour]").select_option("5")
        page.get_by_text("Runs every Friday at 05:00").wait_for()
        save(cleanup).click()
        cleanup.get_by_role("button", name="Saved", exact=True).wait_for()

        page.goto(live_server + "/admin/metadata")
        section = page.locator("section", has=page.get_by_role("heading", name="Providers"))
        providers = page.get_by_role("list", name="provider ranking")
        first = providers.locator("li").first.get_attribute("data-id")
        second = providers.locator("li").nth(1).get_attribute("data-id")
        providers.locator("li").first.get_by_role("button", name=re.compile(" down$")).click()
        providers.locator("li").nth(2).locator("input[type=checkbox]").evaluate("e => e.click()")
        off = providers.locator("li").nth(2).get_attribute("data-id")
        save(section).click()
        section.get_by_role("button", name="Saved", exact=True).wait_for()

        page.goto(live_server + "/admin/duplicates/settings")
        section = page.locator("section", has=page.get_by_role("heading", name="Resolve automatically"))
        formats = page.get_by_role("list", name="format ranking")
        last = formats.locator("li").last
        fmt = last.get_attribute("data-id")
        last.locator("[data-handle]").focus()
        page.keyboard.press("Space")
        page.keyboard.press("Home")
        page.keyboard.press("Space")
        assert formats.locator("li").first.get_attribute("data-id") == fmt
        save(section).click()
        section.get_by_role("button", name="Saved", exact=True).wait_for()

        stored = CWA_DB().cwa_settings
        assert (stored["archived_cleanup_schedule"], stored["archived_cleanup_schedule_day"],
                stored["archived_cleanup_schedule_hour"]) == ("weekly", "friday", 5)
        hierarchy = json.loads(stored["metadata_provider_hierarchy"])
        assert hierarchy[:2] == [second, first]
        assert json.loads(stored["metadata_providers_enabled"])[off] is False
        priority = json.loads(stored["duplicate_format_priority"])
        assert priority[fmt] == 100 and max(priority.values()) == 100
        assert stored["auto_send_delay_minutes"] == before["auto_send_delay_minutes"]
        assert not page.problems.errors, page.problems.errors
    finally:
        db = CWA_DB()
        db.update_cwa_settings(before)


def test_nightly_maintenance_saves(page, live_server, monkeypatch):
    from cps import config, schedule, ub
    monkeypatch.setattr(schedule, "end_scheduled_tasks", lambda: None)
    monkeypatch.setattr(schedule, "register_scheduled_tasks", lambda *a: None)
    before = (config.schedule_duration, config.schedule_metadata_backup)
    try:
        page.goto(live_server + "/admin/tasks")
        section = page.locator("section", has=page.get_by_role("heading", name="Nightly maintenance"))
        section.get_by_label("Maximum duration (minutes)").fill("25")
        section.get_by_text("Back up metadata").click()
        section.get_by_role("button", name="Save", exact=True).click()
        section.get_by_text("Schedule saved.").wait_for()
        config.load()
        assert (config.schedule_duration, config.schedule_metadata_backup) == (25, not before[1])
        assert not page.problems.errors, page.problems.errors
    finally:
        config.schedule_duration, config.schedule_metadata_backup = before
        ub.session.expire_all()  # the server thread saved; this thread's copy of the row is old
        config.save()
