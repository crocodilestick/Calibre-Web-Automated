# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Metadata manager in the browser: a merge that becomes a rule and is undone, a rule
written by hand, what is left out, rules from a file, and the windows on a phone."""

import re
from contextlib import closing

import pytest
from webapp_helpers import PHONE

pytestmark = pytest.mark.webapp

NAMES = ("zz stars", "zz cosmos", "zz junk")


@pytest.fixture(autouse=True)
def tags(api_app):
    """Three tags on the first books, and no rules."""
    import value_rules
    from cps import calibre_db, db

    def wipe():
        s = calibre_db.session
        s.rollback()
        for tag in s.query(db.Tags).filter(db.Tags.name.like("zz %")).all():
            for book in s.query(db.Books).filter(db.Books.tags.contains(tag)).all():
                book.tags.remove(tag)
            s.delete(tag)
        s.commit()
        with closing(value_rules.connect()) as con, con:
            for table in ("rules", "options", "left_out", "changes"):
                con.execute("DELETE FROM cwa_value_" + table)
    wipe()
    s = calibre_db.session
    books = s.query(db.Books).order_by(db.Books.id).limit(3).all()
    for i, name in enumerate(NAMES):
        tag = db.Tags(name)
        s.add(tag)
        for book in books[i:]:
            book.tags.append(tag)
    s.commit()
    yield
    wipe()


def _books(name):
    from cps import calibre_db, db
    calibre_db.session.rollback()
    return calibre_db.session.query(db.Books).filter(db.Books.tags.any(db.Tags.name == name)).count()


def _rules():
    import value_rules
    return {r.source: r.targets for r in value_rules.load().rules}


def test_merge_becomes_a_rule_and_can_be_undone(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/metadata/tags")
    for name in NAMES[:2]:
        page.get_by_role("checkbox", name="Select " + name).click()
    page.get_by_role("button", name="Merge into…").click()
    window = page.get_by_role("dialog", name="What should they become?")
    window.locator("#mm-target").fill("zz Space")
    expect(window.get_by_role("checkbox", name="Do this for new books too")).to_be_checked()
    window.get_by_role("button", name=re.compile(r"Merge · 3 books")).click()
    expect(page.get_by_text("Merged 2 tags into “zz Space” on 3 books.")).to_be_visible()
    assert _books("zz Space") == 3 and _rules() == {"zz stars": ["zz Space"], "zz cosmos": ["zz Space"]}

    page.get_by_role("button", name="Undo").click()
    expect(page.get_by_text("Undone on 3 books.")).to_be_visible()
    assert (_books("zz Space"), _books("zz stars"), _books("zz cosmos")) == (0, 3, 2)
    assert _rules() == {}
    page.get_by_role("link", name="History").click()
    expect(page.get_by_text(re.compile("^Undone"))).to_have_count(2)      # the line and the notice


def test_delete_offers_the_rule_only_for_tags_in_use(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/metadata/tags")
    page.get_by_role("checkbox", name="Select zz junk").click()
    page.get_by_role("button", name="Delete", exact=True).click()
    window = page.get_by_role("dialog", name="Delete 1 tag?")
    rule = window.get_by_role("checkbox", name="Do this for new books too")
    expect(rule).to_be_checked()
    rule.uncheck()
    window.get_by_role("button", name="Delete", exact=True).click()
    expect(page.get_by_text("Deleted 1 tag, taken off 1 book.")).to_be_visible()
    assert _books("zz junk") == 0 and _rules() == {}


def test_a_new_spelling_of_the_same_tag(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/metadata/tags")
    page.get_by_role("button", name="Rename zz stars").click()
    window = page.get_by_role("dialog", name="Rename or merge “zz stars”")
    window.locator("#mm-target").fill("zz Stars")
    expect(window.get_by_text("same value, new spelling")).to_be_visible()
    window.get_by_role("button", name=re.compile("3 books")).click()
    expect(page.get_by_text("Renamed “zz stars” to “zz Stars” on 3 books.")).to_be_visible()
    assert _books("zz Stars") == 3


def test_write_edit_and_delete_a_rule(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/metadata/tags/rules")
    page.get_by_role("button", name="Add a rule").click()
    window = page.get_by_role("dialog", name="New rule")
    window.locator("#mr-from").fill("zz s*, zz cosmos,")
    window.locator("#mr-to").fill("zz Space")
    expect(window.get_by_text("Fix the 3 books that have it now")).to_be_visible()
    window.get_by_role("button", name="Save · 3 books").click()
    expect(page.get_by_text("Rule saved, and 3 books changed.")).to_be_visible()
    assert _books("zz Space") == 3 and _rules() == {"zz s*": ["zz Space"], "zz cosmos": ["zz Space"]}

    page.locator("#mr-try-box").fill("zz supernova")
    expect(page.get_by_text("“zz supernova” becomes “zz Space” (rule “zz s*”)")).to_be_visible()

    page.get_by_role("button", name="Edit the rule for zz Space").click()
    window = page.get_by_role("dialog", name="Edit rule")
    window.get_by_role("button", name="Remove zz cosmos").click()
    window.get_by_role("radio", name="Leave it out").click()
    window.get_by_role("button", name=re.compile("^Save")).click()
    expect(page.get_by_role("heading", name="Left out")).to_be_visible()
    assert _rules() == {"zz s*": []}

    page.get_by_role("button", name="Delete the rule for Left out").click()
    page.get_by_role("dialog", name="").get_by_role("button", name="Delete").last.click()
    expect(page.get_by_text("No rules yet.")).to_be_visible()
    assert _rules() == {}


def test_add_picked_tags_to_a_rule(page, live_server):
    from playwright.sync_api import expect
    import value_rules
    with closing(value_rules.connect()) as con, con:
        value_rules.set_rules(con, "tags", ["zz stars"], ["zz Space"])
        value_rules.set_rules(con, "tags", ["zz ads"], [])
    page.goto(live_server + "/metadata/tags")
    for name in NAMES[1:]:
        page.get_by_role("checkbox", name="Select " + name).click()
    page.get_by_role("button", name="Add to a rule…").click()
    picker = page.get_by_role("dialog", name="Add 2 tags to a rule")
    search = picker.get_by_role("searchbox", name="Filter rules")
    expect(search).to_be_focused()
    page.keyboard.type("stars")         # a name the rule looks for finds it too
    expect(picker.get_by_role("button", name=re.compile("^Left out"))).to_have_count(0)
    expect(picker.get_by_role("button", name=re.compile("^zz Space"))).to_be_visible()
    search.press("Enter")
    window = page.get_by_role("dialog", name="Edit rule")
    for name in NAMES:
        expect(window.get_by_role("button", name="Remove " + name)).to_be_visible()
    window.get_by_role("button", name="Remove zz junk").click()
    window.get_by_role("button", name="Save · 3 books").click()
    expect(page.get_by_text("Rule saved, and 3 books changed.")).to_be_visible()
    expect(page.get_by_role("region", name="Selection")).to_have_count(0)
    assert _books("zz Space") == 3
    assert _rules() == {"zz stars": ["zz Space"], "zz cosmos": ["zz Space"], "zz ads": []}


def test_what_a_rule_gives_cannot_be_added_to_it(page, live_server):
    from playwright.sync_api import expect
    import value_rules
    with closing(value_rules.connect()) as con, con:
        value_rules.set_rules(con, "tags", ["zz stars"], ["zz cosmos"])
    page.goto(live_server + "/metadata/tags/rules")
    page.get_by_role("button", name="Edit the rule for zz cosmos").click()
    window = page.get_by_role("dialog", name="Edit rule")
    window.locator("#mr-from").fill("zz cos")
    option = window.get_by_role("option", name=re.compile("zz cosmos"))
    expect(option).to_be_disabled()
    expect(option).to_contain_text("What it becomes")
    option.click(force=True)
    expect(window.get_by_role("button", name="Remove zz cosmos")).to_have_count(1)     # the one it becomes
    # Typed in full it is left out, and the window says so.
    window.locator("#mr-from").fill("ZZ Cosmos,")
    expect(window.get_by_text("is what the others become")).to_be_visible()
    window.get_by_role("button", name=re.compile("^Save")).click()
    expect(page.get_by_text(re.compile("^Rule saved"))).to_be_visible()
    assert _rules() == {"zz stars": ["zz cosmos"]}


def test_only_known_tags_lists_what_it_left_out(page, live_server):
    from playwright.sync_api import expect
    import value_rules
    page.goto(live_server + "/metadata/tags/rules")
    with page.expect_response(re.compile("/rules/options")):
        page.get_by_text("Only tags already in use").click()
    expect(page.get_by_role("checkbox", name=re.compile("Only tags already in use"))).to_be_checked()
    with closing(value_rules.connect()) as con, con:
        rules = value_rules.load(con, known=lambda field, keys: set())
        assert rules.clean("tags", ["zz new"]) == []
    value_rules.save_use(rules)
    page.reload()
    page.get_by_role("button", name="Keep zz new from now on").click()
    expect(page.get_by_role("heading", name="Kept as they are")).to_be_visible()
    expect(page.get_by_text("Left out lately")).to_have_count(0)
    assert _rules() == {"zz new": ["zz new"]}


def test_rules_from_a_file(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/metadata/tags/rules")
    page.locator("input[type=file]").set_input_files(
        {"name": "rules.csv", "mimeType": "text/csv", "buffer": b"from,to\nzz stars,zz Space\nzz junk\n*,x\n"})
    window = page.get_by_role("dialog", name="rules.csv")
    expect(window.get_by_text("2 new rules")).to_be_visible()
    expect(window.get_by_text(re.compile("^Line 4"))).to_be_visible()
    window.get_by_role("button", name="Import 2 rules").click()
    expect(page.get_by_text("Imported 2 rules.")).to_be_visible()
    page.get_by_role("button", name="See and fix…").click()
    page.get_by_role("button", name="Fix 3 books").click()
    expect(page.get_by_text("Fixed 3 books.")).to_be_visible()
    assert _books("zz Space") == 3 and _books("zz junk") == 0


def test_a_language_is_picked_by_name(page, live_server):
    from playwright.sync_api import expect
    page.goto(live_server + "/metadata/languages/rules")
    page.get_by_role("button", name="Add a rule").click()
    window = page.get_by_role("dialog", name="New rule")
    for box, name in (("#mr-from", "Latin"), ("#mr-to", "English")):
        window.locator(box).fill(name)
        window.get_by_role("option", name=re.compile("^" + name)).first.click()
        window.locator(box).press("Escape")
    window.get_by_role("button", name=re.compile("^Save")).click()
    expect(page.get_by_role("heading", name="English")).to_be_visible()
    assert _rules() == {"lat": ["eng"]}


def test_windows_fill_a_phone(page, live_server):
    from playwright.sync_api import expect
    page.set_viewport_size(PHONE)
    page.goto(live_server + "/metadata/tags/rules")
    page.get_by_role("button", name="Add a rule").click()
    window = page.get_by_role("dialog", name="New rule")
    expect(window).to_be_visible()
    assert window.bounding_box() == {"x": 0, "y": 0, "width": PHONE["width"], "height": PHONE["height"]}
    expect(window.get_by_role("button", name="Save")).to_be_in_viewport()
    assert page.evaluate("document.documentElement.scrollWidth") <= PHONE["width"]


def test_ticks_match_the_picked_rows(page, live_server):
    """However a row is picked, its checkbox and the selection bar say the same."""
    from playwright.sync_api import expect
    page.goto(live_server + "/metadata/tags")
    page.get_by_role("searchbox", name="Filter tags").fill("zz ")
    boxes = {n: page.get_by_role("checkbox", name="Select " + n) for n in NAMES}
    every = page.get_by_role("checkbox", name="Select all shown")
    bar = page.get_by_role("region", name="Selection")
    # The rows are in order of name.
    cosmos, junk, stars = sorted(NAMES)

    def picked(*names):
        for name, box in boxes.items():
            expect(box).to_be_checked(checked=name in names)
        expect(every).to_be_checked(checked=len(names) == len(NAMES))
        if names:
            expect(bar.locator("strong")).to_have_text(str(len(names)))
        else:
            expect(bar).to_have_count(0)

    boxes[stars].click()
    picked(stars)
    boxes[stars].click()
    picked()
    # The box and the name take turns.
    boxes[junk].click()
    page.get_by_role("button", name=junk, exact=True).click()
    picked()
    page.get_by_role("button", name=junk, exact=True).click()
    boxes[junk].click()
    picked()
    boxes[junk].press("Space")
    picked(junk)
    bar.get_by_role("button", name="Clear").click()
    picked()
    # A run of rows, on and off again.
    boxes[cosmos].click()
    boxes[stars].click(modifiers=["Shift"])
    picked(*NAMES)
    boxes[cosmos].click(modifiers=["Shift"])
    picked()
    every.click()
    picked(*NAMES)
    boxes[junk].click()
    picked(cosmos, stars)
