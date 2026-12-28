# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's reader opening MOBI, AZW3, FB2 and CBZ files through foliate-js."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
import reader_books  # noqa: E402

pytestmark = pytest.mark.webapp

# Text each book shows on its first page or two.
TEXT = {"MOBI": "Alice", "AZW3": "Chapter One", "FB2": "FictionBook part 1"}


@pytest.fixture(scope="module")
def format_books(live_server):
    ids = {fmt: reader_books.make_book("Reader " + fmt, {fmt: build()})
           for fmt, build in reader_books.BUILDERS.items()}
    ids["MIXED"] = reader_books.make_book("Reader Mixed", {"PDF": b"%PDF-1.4\n", "MOBI": reader_books.mobi_bytes()})
    yield ids
    for book_id in ids.values():
        reader_books.remove_book(book_id)


# foliate's paginator can lay out a section whose document is still parsing (no <body>
# yet) when the view resizes mid-turn; it lays it out again once loaded, so the page is
# fine. Seen with MOBI/AZW3 sections, never with the EPUB fixture.
KNOWN_RACE = "Cannot destructure property 'style' of 'el' as it is null"


def _forget_known_race(page):
    page.problems.errors[:] = [e for e in page.problems.errors if KNOWN_RACE not in e]


def _wait_open(page):
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    page.wait_for_function("() => document.querySelector('input[aria-label=\"Position in the book\"]:not([disabled])')")


def _wait_text(page, text):
    """The reader reports itself open before a section has finished parsing, so wait for its text."""
    page.wait_for_function("(t) => (document.querySelector('foliate-view')?.renderer?.getContents?.() ?? [])"
                           ".some(c => (c.doc?.body?.innerText ?? '').includes(t))", arg=text)


@pytest.mark.parametrize("fmt", ["MOBI", "AZW3", "FB2"])
def test_text_formats_open_and_turn_pages(page, live_server, format_books, fmt):
    page.goto(live_server + "/read/{}".format(format_books[fmt]))
    _wait_open(page)
    _wait_text(page, TEXT[fmt])
    assert page.get_by_text("Could not open the book").count() == 0
    # Turning the page moves the place, and the place is saved under this format.
    for _ in range(3):
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(200)
    with page.expect_response(lambda r: "/reader/position" in r.url and r.request.method == "PUT") as saved:
        pass
    assert saved.value.status == 204
    assert saved.value.request.post_data_json["format"] == fmt
    _forget_known_race(page)


def test_comic_pages_are_drawn(page, live_server, format_books):
    page.goto(live_server + "/read/{}".format(format_books["CBZ"]))
    _wait_open(page)
    # Each page is one image; it must have loaded (blob images under the reader's CSP).
    page.wait_for_function("""() => (document.querySelector('foliate-view')?.renderer?.getContents?.() ?? [])
        .some(c => [...(c.doc?.images ?? [])].some(i => i.complete && i.naturalWidth === 600))""")
    page.keyboard.press("ArrowRight")
    with page.expect_response(lambda r: "/reader/position" in r.url and r.request.method == "PUT") as saved:
        pass
    assert saved.value.request.post_data_json["format"] == "CBZ"
    # The footer names the page, not its image file.
    page.wait_for_function("() => /Page \\d/.test(document.querySelector('footer')?.innerText ?? '')")
    assert ".png" not in page.locator("footer").inner_text()
    _forget_known_race(page)


def test_read_button_prefers_the_web_reader_over_pdf(page, live_server, format_books):
    book_id = format_books["MIXED"]
    page.goto(live_server + "/book/{}".format(book_id))
    page.get_by_role("link", name="Read MOBI").first.click()
    page.wait_for_url("**/read/{}?format=mobi".format(book_id))
    _wait_open(page)
    _wait_text(page, "Alice")
    _forget_known_race(page)


def test_damaged_file_offers_a_way_back(page, live_server, format_books):
    """No classic reader exists for FB2: a broken file shows the error without that link."""
    def broken(route):
        route.fulfill(status=200, body=b"", headers={"Content-Type": "application/octet-stream"})
    page.route("**/show/{}/fb2/**".format(format_books["FB2"]), broken)
    page.goto(live_server + "/read/{}".format(format_books["FB2"]))
    page.get_by_text("Could not open the book").wait_for()
    page.get_by_role("link", name="Back to the book").last.wait_for()
    assert page.get_by_role("link", name="Try the classic reader").count() == 0
