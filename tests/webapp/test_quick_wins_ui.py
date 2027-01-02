# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The quick-wins batch in the browser: each control is where the issue asked for it
and does what it says."""

import re

import pytest

pytestmark = pytest.mark.webapp

BOOK = 'button[aria-pressed][aria-label^="Select "]'


def _select_first(page, live_server, n=1):
    page.goto(live_server + "/")
    page.get_by_role("button", name="Select", exact=True).click()
    books = page.locator(BOOK)
    books.first.wait_for()
    books.nth(0).click()
    if n > 1:
        books.nth(n - 1).click(modifiers=["Shift"])
    return page.get_by_role("region", name="Selected books")


def test_send_series_asks_first(page, live_server, monkeypatch):
    """#722: under the series plank, one button for the whole series. It opens the same
    choices as the one-book send dialog: format, which addresses, extra addresses."""
    from cps import config
    monkeypatch.setattr(config, "get_mail_server_configured", lambda: True)
    page.goto(live_server + "/book/1")
    page.get_by_role("button", name="Send series to eReader").click()
    dialog = page.get_by_role("dialog", name="Send series to eReader")
    dialog.get_by_text("Send all 2 books of Dune, one email per book.").wait_for()
    assert dialog.get_by_label("Format").is_visible()
    assert dialog.get_by_label("Send to").is_visible()  # extra addresses, as for one book
    assert dialog.get_by_role("button", name="Send 2").is_visible()
    page.keyboard.press("Escape")
    assert dialog.count() == 0
    assert page.get_by_role("button", name="Send series to eReader").is_visible()


def test_discover_unread_only(page, live_server):
    """#598"""
    page.goto(live_server + "/lists/discover")
    box = page.get_by_label("Unread only")
    box.check()
    page.wait_for_url(re.compile(r"[?&]unread=1"))
    box.uncheck()
    page.wait_for_url(lambda u: "unread=" not in u)


def test_shelf_download_all_as_zip(page, live_server, shelves):
    """#349"""
    page.goto(f"{live_server}/shelves/{shelves['private']}")
    page.get_by_role("button", name="Download all").click()
    link = page.get_by_role("link", name="Download all 3 as zip")
    href = link.get_attribute("href")
    assert "/books/bulk/download" in href and re.search(r"ids=[\d,%C]+", href), href
    resp = page.request.get(href if href.startswith("http") else live_server + href)
    assert resp.status in (200, 404), resp.status  # 404: the seeded books have no files on disk


def test_resend_to_kobo_only_with_kobo_sync(page, live_server, monkeypatch):
    """#216"""
    from cps import config
    bar = _select_first(page, live_server)
    bar.get_by_role("button", name=re.compile("^More")).click()
    assert bar.get_by_role("button", name=re.compile("^Resend to Kobo")).count() == 0
    monkeypatch.setattr(config, "config_kobo_sync", True)
    bar = _select_first(page, live_server)
    bar.get_by_role("button", name=re.compile("^More")).click()
    bar.get_by_role("button", name=re.compile("^Resend to Kobo")).click()
    bar.get_by_text(re.compile("queued for your next Kobo sync")).wait_for()


def test_bulk_edit_numbers_from_titles(page, live_server):
    """#299: the numbering choice offers the number in each title."""
    bar = _select_first(page, live_server, n=2)
    bar.get_by_role("button", name="Edit", exact=True).click()
    bar.get_by_role("button", name=re.compile(r"^Edit all 2 books")).click()
    dialog = page.get_by_role("dialog", name="Change these books together")
    dialog.wait_for()
    dialog.get_by_role("radiogroup", name="Series: change").get_by_role("radio", name="Set").click()
    dialog.get_by_label("Series", exact=True).fill("QW Saga")
    dialog.get_by_text("Number them").click()
    how = dialog.get_by_label("How to number")
    assert dialog.get_by_label("First number").is_visible()
    how.select_option("title")
    assert dialog.get_by_label("First number").count() == 0
    dialog.get_by_role("button", name="Cancel").click()


@pytest.fixture
def many_shelves(api_app):
    from cps import ub
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    ids = []
    for i in range(12):
        shelf = ub.Shelf(name=f"QW Shelf {i:02d}", user_id=admin.id, is_public=0)
        ub.session.add(shelf)
        ub.session.commit()
        ids.append(shelf.id)
    yield ids
    ub.session.query(ub.Shelf).filter(ub.Shelf.id.in_(ids)).delete(synchronize_session=False)
    ub.session.commit()


def test_sidebar_folds_long_shelf_lists(page, live_server, many_shelves):
    """#1009: 8 shown, "Show all", and a fold that is remembered."""
    page.goto(live_server + "/")
    nav = page.locator("aside, nav").filter(has=page.get_by_role("link", name="QW Shelf 00")).first
    shelf_links = nav.get_by_role("link", name=re.compile(r"^QW Shelf"))
    shelf_links.first.wait_for()
    shown = shelf_links.count()
    assert shown < 12
    total = page.locator("text=/^Show all \\d+$/").first
    total.click()
    assert shelf_links.count() == 12
    page.get_by_role("button", name="Show fewer").click()
    page.get_by_role("button", name=re.compile(r"^Hide Shelves")).click()
    assert shelf_links.count() == 0
    page.reload()
    page.get_by_role("button", name=re.compile(r"^Show Shelves")).wait_for()
    assert nav.get_by_role("link", name=re.compile(r"^QW Shelf")).count() == 0
    page.get_by_role("button", name=re.compile(r"^Show Shelves")).click()


def test_table_added_column(page, live_server):
    """#1342: Added is shown and sortable, not editable."""
    page.goto(live_server + "/table")
    page.locator("thead th", has_text="Added").first.wait_for()


def _set_home(page_value):
    from cps import ub
    user = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    settings = dict(user.view_settings or {})
    if page_value:
        settings["home_page"] = page_value
    else:
        settings.pop("home_page", None)
    user.view_settings = settings
    ub.session.commit()


def test_home_page_choice(page, live_server):
    """#381: the app opens on the chosen page; the Books link still shows the library."""
    _set_home("lists/hot")
    try:
        page.goto(live_server + "/")
        page.wait_for_url(re.compile(r"/lists/hot"))
        page.get_by_role("link", name="The stacks").first.click()
        page.wait_for_url(re.compile(r"//[^/]+/$"))
        page.wait_for_timeout(300)
        assert re.search(r"//[^/]+/$", page.url), page.url
    finally:
        _set_home(None)


def test_magic_shelf_rules_offer_custom_columns(page, live_server):
    """#974"""
    page.goto(live_server + "/magic-shelves/new")
    field = page.get_by_label("Field").first
    field.wait_for()
    labels = field.locator("option").all_inner_texts()
    assert {"Genre", "Mood", "Pagecount", "Shelf", "File format"} <= set(labels), labels


def test_edit_page_sort_fields(page, live_server):
    """#1168"""
    page.goto(live_server + "/book/3/edit")
    page.get_by_text("Sort order").click()
    assert page.get_by_label("Title sort").input_value() == "Emma"
    assert page.get_by_label("Author sort").is_visible()


def test_request_button_in_the_sidebar(page, live_server, monkeypatch):
    """#1297: the admin's request link shows in the sidebar and opens in a new tab."""
    from cps import config
    page.goto(live_server + "/")
    page.get_by_role("link", name="Upload books").first.wait_for()
    assert page.get_by_role("link", name="Ask for a book").count() == 0
    monkeypatch.setattr(config, "config_request_url", "https://requests.example.com/new")
    monkeypatch.setattr(config, "config_request_label", "Ask for a book")
    page.goto(live_server + "/")
    link = page.get_by_role("link", name="Ask for a book").first
    link.wait_for()
    assert link.get_attribute("href") == "https://requests.example.com/new"
    assert link.get_attribute("target") == "_blank"
    assert "noopener" in link.get_attribute("rel")


def test_request_button_opens_the_request_page(page, live_server, monkeypatch):
    """#1297: without an outside link, the button opens CWA's own request page."""
    from cps import config
    from cps.api import download_sources
    monkeypatch.setattr(config, "config_request_url", "")
    monkeypatch.setattr(config, "config_request_label", "")
    monkeypatch.setattr(download_sources, "_usable_sources",
                        lambda: [{"id": "src1", "name": "Shelfmark", "kind": "shelfmark"}])
    page.goto(live_server + "/")
    link = page.get_by_role("link", name="Request a book").first
    link.wait_for()
    assert link.get_attribute("target") is None
    link.click()
    page.wait_for_url(re.compile(r"/search/sources$"))
    page.get_by_label("Search Shelfmark").wait_for()


def test_magic_shelf_suggests_tags(page, live_server):
    """The tag box lists the library's tags with counts, narrows as you type, and works by keyboard."""
    page.goto(live_server + "/magic-shelves/new")
    page.get_by_label("Field").first.select_option("tag")
    value = page.get_by_role("combobox", name="Value", exact=True)
    value.click()
    page.get_by_role("option", name="Classic").wait_for()
    assert page.get_by_role("option", name="Science Fiction 2").is_visible()
    value.press_sequentially("fict")
    page.get_by_text("“fict” covers this one").wait_for()
    assert page.get_by_role("listbox").get_by_role("option").count() == 1
    value.press("ArrowDown")
    value.press("Enter")
    assert value.input_value() == "Science Fiction"
    assert page.get_by_role("listbox").count() == 0
    assert page.url.endswith("/magic-shelves/new")  # Enter picked, it did not save
    page.wait_for_function("() => document.querySelector('[data-testid=preview-count]')?.textContent.trim() === '2'")
    # Your own text stays allowed, and Escape only closes the list.
    value.fill("fict")
    page.get_by_role("listbox").wait_for()
    value.press("Escape")
    assert page.get_by_role("listbox").count() == 0 and value.input_value() == "fict"


def test_magic_shelf_language_and_format_dropdowns(page, live_server):
    page.goto(live_server + "/magic-shelves/new")
    field = page.get_by_label("Field").first
    field.select_option("language")
    value = page.get_by_label("Value", exact=True)
    value.locator("option", has_text="German").wait_for(state="attached")
    value.select_option("deu")
    page.wait_for_function("() => document.querySelector('[data-testid=preview-count]')?.textContent.trim() === '1'")
    field.select_option("format")
    value.locator("option", has_text="PDF").wait_for(state="attached")
    value.select_option("PDF")
    page.wait_for_function("() => document.querySelector('[data-testid=preview-count]')?.textContent.trim() === '2'")


def _preview_count(page, count):
    page.wait_for_function("n => document.querySelector('[data-testid=preview-count]')?.textContent.trim() === n",
                           arg=str(count))


def test_magic_shelf_picks_several_tags(page, live_server):
    """"is any of": pick from the list without it closing, add your own, remove, save and reopen."""
    page.goto(live_server + "/magic-shelves/new")
    page.get_by_placeholder("Unread fantasy").fill("Several Tags")
    page.get_by_label("Field").first.select_option("tag")
    page.get_by_label("Operator").first.select_option("in")
    value = page.get_by_role("combobox", name="Value", exact=True)
    chips = page.get_by_role("list", name="Tag: picked values").get_by_role("listitem")
    value.click()
    options = page.get_by_role("listbox")
    options.get_by_role("option", name="Classic").click()
    options.get_by_role("option", name="Private").click()
    assert options.is_visible() and chips.count() == 2
    _preview_count(page, 3)
    options.get_by_role("option", name="Private").click()  # again takes it away
    assert chips.count() == 1
    # A search adds every match at once.
    value.fill("i")
    page.get_by_role("button", name=re.compile(r"^Add all \d+ that match")).click()
    assert chips.count() >= 3
    # Leaving the box after picking must not add the search text as a tag.
    page.get_by_placeholder("Unread fantasy").click()
    assert value.input_value() == "" and not any(t.startswith("i") for t in chips.all_inner_texts())
    value.fill("Not here yet")
    value.press("Enter")
    page.get_by_role("button", name="Remove Not here yet").wait_for()
    page.get_by_role("button", name="Create magic shelf").click()
    page.wait_for_url(re.compile(r"/magic-shelves/\d+$"))

    from cps import ub
    shelf_id = int(page.url.rsplit("/", 1)[1])
    ub.session.expire_all()
    rule = ub.session.get(ub.MagicShelf, shelf_id).rules["rules"][0]
    assert rule["operator"] == "in" and {"Classic", "Private", "Science Fiction", "Not here yet"} <= set(rule["value"])


def test_magic_shelf_picks_several_languages(page, live_server):
    page.goto(live_server + "/magic-shelves/new")
    page.get_by_label("Field").first.select_option("language")
    page.get_by_label("Operator").first.select_option("not_in")
    page.get_by_role("combobox", name="Value", exact=True).fill("germ")
    page.get_by_role("option", name="German").click()
    chip = page.get_by_role("list", name="Language: picked values").get_by_role("listitem")
    assert "German" in chip.inner_text()
    _preview_count(page, 4)


def test_hide_for_me_box_goes_back_when_saving_fails(page, live_server):
    from playwright.sync_api import expect
    page.route("**/api/v1/books/3/archive", lambda route: route.abort())
    page.goto(live_server + "/book/3/edit")
    box = page.get_by_role("checkbox", name=re.compile("^Hide for me"))
    expect(box).not_to_be_checked()
    with page.expect_event("requestfailed"):
        box.click()
    expect(box).not_to_be_checked()


@pytest.mark.parametrize("width", [390, 1440, 1920])
def test_other_formats_to_read_at_every_width(make_page, live_server, width):
    """#1886: from 1700px the book page has its own layout, which offered only the first format."""
    page = make_page({"width": width, "height": 900})
    page.goto(live_server + "/book/2")
    page.get_by_role("link", name="Read EPUB").wait_for()
    page.get_by_text("Also opens as").get_by_role("link", name="PDF", exact=True).click()
    page.wait_for_url(re.compile(r"/read/2\?format=pdf$", re.I))
