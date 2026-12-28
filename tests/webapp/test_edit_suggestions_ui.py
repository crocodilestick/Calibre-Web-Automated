# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The book edit page suggests the library's own authors, series, tags, publishers and languages."""

import re

import pytest

pytestmark = pytest.mark.webapp


@pytest.fixture
def emma(page, live_server):
    page.goto(live_server + "/book/3/edit")
    page.locator("#f-tags").wait_for()
    return page


def _chips(page, field):
    boxes = page.locator(f".ns-input:has(#{field}) .ns-chip")
    return [t.replace("×", "").strip() for t in boxes.all_inner_texts()]


def test_pick_tags_and_authors(emma):
    page = emma
    tags = page.get_by_label("Tags", exact=True)
    tags.fill("fict")
    page.get_by_role("option", name="Science Fiction").click()
    assert _chips(page, "f-tags") == ["Classic", "Science Fiction"]
    assert tags.input_value() == ""
    # The list stays open for the next one, and a tag the book has is ticked: again takes it away.
    ticked = page.get_by_role("option", name="Classic")
    ticked.wait_for()
    assert ticked.get_attribute("aria-selected") == "true"
    ticked.click()
    assert _chips(page, "f-tags") == ["Science Fiction"]
    # New tags still work, by Enter, by comma and by leaving the box.
    tags.press_sequentially("Brand new")
    tags.press("Enter")
    tags.press_sequentially("Second,Third")
    page.get_by_label("Title", exact=True).click()
    assert _chips(page, "f-tags") == ["Science Fiction", "Brand new", "Second", "Third"]
    authors = page.locator("#f-authors")
    authors.fill("kaf")
    page.get_by_role("option", name="Franz Kafka").wait_for()
    authors.press("ArrowDown")
    authors.press("Enter")
    assert _chips(page, "f-authors") == ["Jane Austen", "Franz Kafka"]


def test_known_spelling_wins(emma):
    tags = emma.get_by_label("Tags", exact=True)
    tags.fill("science fiction")
    emma.get_by_role("option", name="Science Fiction").wait_for()
    tags.press("Enter")
    assert _chips(emma, "f-tags") == ["Classic", "Science Fiction"]


def test_series_and_publisher(emma):
    page = emma
    series = page.get_by_label("Series", exact=True)
    series.click()
    # The list lies over the fields below it, also once the field has an unsaved change.
    series.press_sequentially("du")
    option = page.get_by_role("option", name="Dune")
    option.wait_for()
    option.click()
    assert series.input_value() == "Dune"
    assert page.get_by_role("listbox").count() == 0
    series.fill("My own series")
    assert series.input_value() == "My own series"
    publisher = page.get_by_label("Publisher", exact=True)
    publisher.click()
    page.get_by_role("option", name="Chilton").click()
    assert publisher.input_value() == "Chilton"


def test_languages_by_name_or_code(emma):
    page = emma
    languages = page.get_by_label("Languages", exact=True)
    assert _chips(page, "f-langs") == ["English"]
    languages.fill("fren")
    page.get_by_role("option", name="French", exact=True).click()
    languages.fill("deu")
    languages.press("Enter")
    page.locator(".ns-chip", has_text="German").wait_for()
    assert _chips(page, "f-langs") == ["English", "French", "German"]
    languages.fill("Klingonish")
    languages.press("Enter")
    assert len(_chips(page, "f-langs")) == 3 and languages.input_value() == "Klingonish"


def test_saved(emma):
    """What was picked is what is stored; put back afterwards."""
    page = emma
    page.get_by_label("Tags", exact=True).fill("fict")
    page.get_by_role("option", name="Science Fiction").click()
    page.get_by_role("button", name="Save changes").click()
    page.get_by_role("status").filter(has_text="Saved.").wait_for()
    page.reload()
    page.get_by_role("button", name="Remove Science Fiction").wait_for()
    assert sorted(_chips(page, "f-tags")) == ["Classic", "Science Fiction"]
    page.get_by_role("button", name="Remove Science Fiction").click()
    page.get_by_role("button", name="Save changes").click()
    page.get_by_role("status").filter(has_text="Saved.").wait_for()


def test_table_cell(page, live_server):
    page.goto(live_server + "/table")
    page.get_by_role("button", name="Edit Tags of Emma").first.click()
    box = page.locator("input:focus")
    box.fill("fict")
    option = page.get_by_role("option", name="Science Fiction")
    option.click()
    # Save stays in reach with the list open, and saves what was picked.
    page.get_by_role("button", name="Save", exact=True).click()
    cell = page.get_by_role("button", name="Edit Tags of Emma").first
    cell.get_by_text("Science Fiction").wait_for()
    cell.click()
    page.get_by_role("button", name="Remove Science Fiction").click()
    page.get_by_role("button", name="Save", exact=True).click()
    # The page went idle long ago, so waiting for that doesn't wait for the save.
    cell.get_by_text("Science Fiction").wait_for(state="hidden")
    cell.get_by_text("Saving…").wait_for(state="hidden")
    assert "Science Fiction" not in cell.inner_text()

    # One value: Enter takes the highlighted suggestion, the next one saves.
    series = page.get_by_role("button", name="Edit Series of Emma").first
    series.click()
    page.get_by_role("option", name="Dune").wait_for()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    assert page.locator("input:focus").input_value() == "Dune"
    page.keyboard.press("Escape")
    assert series.inner_text() == "—"


def test_bulk_editors(page, live_server):
    page.goto(live_server + "/table")
    page.get_by_label("Select Emma").first.check()
    page.get_by_role("button", name="Edit selected (1)").click()
    panel = page.get_by_role("region", name="Edit selected books")
    for field, typed, wanted in (("Tags", "fict", "Science Fiction"), ("Publisher", "chil", "Chilton")):
        panel.get_by_label("Field to change").select_option(label=field)
        panel.get_by_role("button", name="Add", exact=True).click()
        panel.get_by_label(field, exact=True).fill(typed)
        page.get_by_role("option", name=wanted).click()
    assert panel.get_by_label("Publisher", exact=True).input_value() == "Chilton"
    panel.get_by_role("button", name="Remove Science Fiction").wait_for()

    # The dialog of the stacks: it scrolls, and its lists must not be cut off by it.
    page.goto(live_server + "/")
    page.get_by_role("button", name="Select", exact=True).click()
    page.locator('button[aria-pressed="false"][aria-label*="Emma"], [aria-pressed="false"]:has-text("Emma")').first.click()
    bar = page.get_by_role("region", name="Selected books")
    bar.get_by_role("button", name="Edit", exact=True).click()
    bar.get_by_role("button", name=re.compile("^Edit (all|this)")).first.click()
    dialog = page.get_by_role("dialog", name="Change these books together")
    tags = dialog.get_by_label("Add to every book")
    tags.fill("fict")
    dialog.get_by_role("option", name="Science Fiction").click()
    dialog.get_by_role("button", name="Remove Science Fiction").wait_for()
    # Escape closes the list first and leaves the dialog open.
    tags.press("Escape")
    assert dialog.is_visible() and page.get_by_role("listbox").count() == 0
    dialog.get_by_role("radiogroup", name="Languages: change").get_by_role("radio", name="Set").click()
    dialog.get_by_label("Languages", exact=True).fill("fren")
    dialog.get_by_role("option", name="French", exact=True).click()
    dialog.get_by_text("Languages: fra").wait_for()
