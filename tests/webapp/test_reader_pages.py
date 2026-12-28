# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's reader on PDF, DjVu, TXT, RAR comics and audio files."""

import io
import shutil
import sys
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
import reader_books  # noqa: E402

pytestmark = pytest.mark.webapp


@pytest.fixture(scope="module")
def books(live_server):
    ids = {fmt: reader_books.make_book("Opens " + fmt, {fmt: getattr(reader_books, fmt.lower() + "_bytes")()})
           for fmt in ("PDF", "DJVU", "TXT", "CBR", "CBT", "WAV")}
    yield ids
    for book_id in ids.values():
        reader_books.remove_book(book_id)


def _saved(page):
    return page.expect_response(lambda r: "/reader/position" in r.url and r.request.method == "PUT", timeout=15000)


def _frame(page, part):
    page.wait_for_function("(p) => [...document.querySelectorAll('iframe')].some(f => f.contentWindow.location.pathname.endsWith(p))",
                           arg=part)
    return next(f for f in page.frames if f.url.split("?")[0].endswith(part))


@pytest.fixture
def words(live_server):
    """A PDF with text and a table of contents. A new one each time, so it opens at page 1."""
    book_id = reader_books.make_book("Opens words", {"PDF": reader_books.text_pdf_bytes()})
    yield book_id
    reader_books.remove_book(book_id)


def _open_pdf(page, live_server, book_id, at=1):
    page.goto("{}/read/{}".format(live_server, book_id))
    page.wait_for_function("(n) => document.querySelector('input[aria-label=Page]')?.value === String(n)", arg=at)
    return _frame(page, "/pdf")


def _on_page(frame, n):
    frame.wait_for_function("(n) => window.PDFViewerApplication.page === n", arg=n)


def test_pdf_keeps_its_page(page, live_server, books):
    frame = _open_pdf(page, live_server, books["PDF"])
    assert not frame.locator(".toolbar").is_visible()
    with _saved(page) as saved:
        page.get_by_role("textbox", name="Page").fill("2")
        page.keyboard.press("Enter")
    assert saved.value.status == 204
    assert saved.value.request.post_data_json["cfi"] == "page:2"
    # From the server, without this browser's own copy.
    page.evaluate("() => localStorage.clear()")
    frame = _open_pdf(page, live_server, books["PDF"], at=2)
    _on_page(frame, 2)


def test_pdf_contents_and_thumbnails(page, live_server, words):
    frame = _open_pdf(page, live_server, words)
    page.get_by_role("button", name="Contents", exact=True).click()
    page.get_by_role("button", name="A lantern 8").click()
    _on_page(frame, 8)
    page.get_by_role("button", name="Contents", exact=True).click()
    page.get_by_role("tab", name="Pages").click()
    page.wait_for_function("() => document.querySelector('[data-page=\"8\"] img')?.naturalWidth > 100")
    page.get_by_role("button", name="Page 5", exact=True).click()
    _on_page(frame, 5)


def test_pdf_search(page, live_server, words):
    frame = _open_pdf(page, live_server, words)
    # Ctrl+F in the page opens the reader's search, not PDF.js's or the browser's.
    frame.locator("#viewerContainer").press("Control+f")
    page.get_by_label("Search for").fill("lantern")
    page.get_by_text("3 matches").wait_for()
    assert frame.evaluate("() => window.PDFViewerApplication.page") == 1, "typing moved the place"
    page.get_by_role("button", name="He carried the LANTERN home").click()
    _on_page(frame, 8)
    hit = frame.locator(".highlight.selected", has_text="LANTERN")
    assert hit.evaluate("e => getComputedStyle(e).backgroundColor") == "rgba(224, 160, 40, 0.6)"
    page.get_by_role("button", name="Previous result").click()
    page.get_by_role("button", name="Previous result").click()
    _on_page(frame, 3)
    page.get_by_role("button", name="End search").click()
    frame.wait_for_function("() => !document.querySelector('.highlight')")
    # A second search must not show the first one's matches.
    page.get_by_role("button", name="Search in the book").click()
    page.get_by_label("Search for").fill("unicorn")
    page.get_by_text("No matches for").wait_for()


def test_pdf_page_colours_and_layout(page, live_server, words):
    frame = _open_pdf(page, live_server, words)
    canvas = frame.locator(".page[data-page-number='1'] canvas")
    canvas.wait_for()
    look = "e => getComputedStyle(e).filter"
    assert canvas.evaluate(look) == "none"
    page.get_by_role("button", name="Page and layout").click()
    page.get_by_role("radio", name="Night").click()
    assert "cwa-page" in canvas.evaluate(look)
    page.get_by_role("button", name="Two pages").click()
    page.get_by_role("button", name="Pages", exact=True).click()
    page.keyboard.press("Escape")
    # Pages 2 and 3 stand together after the cover.
    page.keyboard.press("ArrowRight")
    frame.wait_for_function("""() => [...document.querySelectorAll('.spread .page')]
        .filter(p => p.offsetParent).map(p => p.dataset.pageNumber).join() === '2,3'""")
    # Kept for the next PDF.
    page.reload()
    frame = _frame(page, "/pdf")
    frame.wait_for_function("() => window.PDFViewerApplication?.pdfViewer?.spreadMode === 2")


# Where some words are, in the window's coordinates.
_PDF_WORDS = """([page, words]) => {
    const f = [...document.querySelectorAll('iframe')].find(f => f.contentWindow.PDFViewerApplication);
    const doc = f.contentDocument;
    const layer = doc.querySelector(`.page[data-page-number="${page}"] .textLayer`);
    const walker = doc.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const i = n.data.indexOf(words);
        if (i < 0) continue;
        const r = doc.createRange(); r.setStart(n, i); r.setEnd(n, i + words.length);
        const b = r.getBoundingClientRect(), o = f.getBoundingClientRect();
        return { x0: o.left + b.left + 1, x1: o.left + b.right - 1, y: o.top + b.top + b.height / 2 };
    }
}"""


@pytest.fixture
def no_highlights(api_app):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
    ensure_reader_annotation_table(ub.session.get_bind())
    yield
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).delete()
    ub.session.commit()


def _words_drawn(frame, n):
    frame.locator(".page[data-page-number='{}'] .textLayer .endOfContent".format(n)).wait_for(state="attached")


def _highlights(page, book_id):
    return page.evaluate("(id) => fetch(`/api/v1/books/${id}/highlights`).then(r => r.json())", book_id)["items"]


def _drag(page, start, end):
    page.mouse.move(start["x0"], start["y"])
    page.mouse.down()
    page.mouse.move((start["x0"] + end["x1"]) / 2, end["y"], steps=4)
    page.mouse.move(end["x1"], end["y"], steps=4)
    page.mouse.up()


def test_pdf_highlight_with_a_mouse(page, live_server, words, no_highlights):
    frame = _open_pdf(page, live_server, words)
    _words_drawn(frame, 1)
    menu = page.get_by_role("toolbar", name="Highlight")
    _drag(page, page.evaluate(_PDF_WORDS, [1, "page 1 of"]), page.evaluate(_PDF_WORDS, [1, "The road went on"]))
    menu.get_by_role("button", name="Green").click()
    menu.wait_for(state="detached")
    boxes = frame.locator(".cwa-marks > div > div")
    boxes.nth(1).wait_for()
    assert boxes.count() == 2, "one box for each line"
    (item,) = _highlights(page, words)
    # The line's end reads as a space.
    assert item["text"] == "page 1 of the journey. The road went on"
    assert (item["page"], item["color"], item["chapter"]) == ("1", "green", "Setting out")

    # On its words after a reload, at another size and on its side.
    _open_pdf(page, live_server, words)
    frame = _frame(page, "/pdf")
    boxes = frame.locator(".cwa-marks > div > div")

    def on_the_words():
        frame.locator(".page[data-page-number='1'] .textLayer:not([hidden])").wait_for()
        boxes.nth(1).wait_for()
        box, at = boxes.nth(1).bounding_box(), page.evaluate(_PDF_WORDS, [1, "The road went on"])
        assert box["x"] - 3 <= at["x0"] and at["x1"] <= box["x"] + box["width"] + 3
        assert box["y"] <= at["y"] <= box["y"] + box["height"]
    on_the_words()
    wide = boxes.nth(1).bounding_box()["width"]
    page.get_by_role("button", name="Zoom in").click()
    frame.wait_for_function("(w) => document.querySelectorAll('.cwa-marks > div > div')[1]?.getBoundingClientRect().width > w + 5", arg=wide)
    on_the_words()

    # A click opens it.
    at = page.evaluate(_PDF_WORDS, [1, "The road went on"])
    page.mouse.click(at["x0"] + 20, at["y"])
    card = page.get_by_role("dialog", name="Your highlight")
    card.get_by_role("button", name="Violet").click()
    card.get_by_role("button", name="Add note").click()
    card.get_by_label("Note").fill("Remember this")
    card.get_by_role("button", name="Save note").click()
    card.get_by_text("Remember this").wait_for()
    (item,) = _highlights(page, words)
    assert (item["color"], item["note"]) == ("violet", "Remember this")
    card.get_by_role("button", name="Delete").click()
    frame.locator(".cwa-marks").wait_for(state="detached")
    page.get_by_role("button", name="Undo").click()
    boxes.nth(1).wait_for()

    # And the book's page has it.
    page.goto("{}/book/{}".format(live_server, words))
    page.get_by_role("tab", name="Highlights").click()
    page.get_by_text("page 1 of the journey. The road went on").wait_for()
    page.get_by_text("Setting out · page 1", exact=True).wait_for()


def test_pdf_highlight_over_two_pages(page, live_server, words, no_highlights):
    frame = _open_pdf(page, live_server, words)
    page.get_by_role("button", name="Page and layout").click()
    page.get_by_role("button", name="Two pages").click()
    page.get_by_role("button", name="Whole page").click()
    page.keyboard.press("Escape")
    page.get_by_role("textbox", name="Page").fill("3")
    page.keyboard.press("Enter")
    _words_drawn(frame, 2)
    _words_drawn(frame, 3)
    page.wait_for_timeout(300)
    frame.evaluate("""() => {
        const spans = (n) => [...document.querySelectorAll(`.page[data-page-number="${n}"] .textLayer span`)].filter(s => s.textContent.trim());
        getSelection().setBaseAndExtent(spans(2).at(-1).firstChild, 4, spans(3)[0].firstChild, 12);
    }""")
    page.get_by_role("toolbar", name="Highlight").get_by_role("button", name="Blue").click()
    for n in (2, 3):
        frame.locator(".page[data-page-number='{}'] .cwa-marks".format(n)).wait_for()
    (item,) = _highlights(page, words)
    assert item["text"] == "road went on over the hills and down again. This is page"
    assert item["page"] == "2" and "-3:" in page.evaluate(
        "(id) => fetch(`/api/v1/books/${id}/highlights?format=PDF`).then(r => r.json())", words)["items"][0]["cfi"]


def test_pdf_highlight_on_a_phone(browser, admin_state, live_server, words, no_highlights):
    """A long press selects a word and a drag adds more, without the phone's own Copy bar."""
    from test_reader import PHONE, _Finger
    ctx = browser.new_context(viewport=PHONE, storage_state=admin_state, has_touch=True, is_mobile=True)
    ctx.set_default_timeout(10000)
    pg = ctx.new_page()
    try:
        frame = _open_pdf(pg, live_server, words)
        _words_drawn(frame, 1)
        finger, menu = _Finger(pg), pg.get_by_role("toolbar", name="Highlight")
        start, end = pg.evaluate(_PDF_WORDS, [1, "page"]), pg.evaluate(_PDF_WORDS, [1, "journey"])
        finger.down(start["x0"] + 4, start["y"])
        pg.locator("[data-touch-selection]").wait_for()
        finger.move(end["x0"] + 4, end["y"])
        assert menu.count() == 0
        finger.up()
        menu.wait_for()
        assert frame.evaluate("() => getSelection().type") != "Range"
        # The right handle carries it on.
        knob = pg.locator("[data-handle='end']").bounding_box()
        x, y = knob["x"] + knob["width"] / 4, knob["y"] + 10
        line = pg.evaluate(_PDF_WORDS, [1, "The road"])
        finger.down(x, y)
        finger.move(x - 10, y + 4)
        finger.move(line["x1"] - 3 + (x - end["x1"]), y + (line["y"] - end["y"]))
        finger.up()
        menu.get_by_role("button", name="Red").tap()
        frame.locator(".cwa-marks").wait_for()
        (item,) = _highlights(pg, words)
        assert item["text"] == "page 1 of the journey. The road"
        # A tap on it opens its card, a tap elsewhere is still a tap on the page.
        pg.touchscreen.tap(end["x0"] + 4, end["y"])
        pg.get_by_role("dialog", name="Your highlight").get_by_role("button", name="Close").tap()
        pg.touchscreen.tap(end["x0"] + 4, end["y"] + 200)
        pg.locator(".reader.chrome-hidden").wait_for()
    finally:
        ctx.close()


def test_pdf_marks_words_highlighted_elsewhere(page, live_server, words, no_highlights):
    """KOReader's exporter and a book's EPUB give the words alone."""
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    user = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    ub.session.add(ReaderAnnotation(user_id=user.id, book_id=words, cfi="epubcfi(/6/4!/4/2:1)", kind="highlight",
                                    text="She lit the lantern and\nlooked at the map.", device="Readest"))
    ub.session.commit()
    frame = _open_pdf(page, live_server, words)
    page.get_by_role("textbox", name="Page").fill("3")
    page.keyboard.press("Enter")
    frame.locator(".page[data-page-number='3'] .cwa-marks > div").wait_for()
    assert frame.locator(".cwa-marks > div").count() == 1


def test_pdf_links_open_beside_the_app(page, live_server, words):
    frame = _open_pdf(page, live_server, words)
    link = frame.locator(".annotationLayer a[href='https://example.com/']")
    link.wait_for(state="attached")
    assert link.get_attribute("target") == "_blank"


def test_pdf_save_and_print(page, live_server, words):
    frame = _open_pdf(page, live_server, words)
    frame.evaluate("() => { window.print = () => { window.printed = true; }; }")
    page.get_by_role("button", name="Page and layout").click()
    with page.expect_download() as saved:
        page.get_by_role("button", name="Save", exact=True).click()
    assert saved.value.suggested_filename.endswith(".pdf")
    page.get_by_role("button", name="Print", exact=True).click()
    frame.wait_for_function("() => window.printed")


def test_pdf_password_can_be_typed(page, live_server):
    writer, out = PdfWriter(clone_from=PdfReader(io.BytesIO(reader_books.text_pdf_bytes(3)))), io.BytesIO()
    writer.encrypt("open sesame", algorithm="RC4-128")
    writer.write(out)
    book_id = reader_books.make_book("Opens locked", {"PDF": out.getvalue()})
    try:
        page.goto("{}/read/{}".format(live_server, book_id))
        frame = _frame(page, "/pdf")
        frame.locator("#password").fill("open sesame")
        frame.locator("#passwordSubmit").click()
        page.wait_for_function("() => document.querySelector('input[aria-label=Page]')?.value === '1'")
    finally:
        reader_books.remove_book(book_id)


def test_damaged_pdf_says_so(page, live_server):
    book_id = reader_books.make_book("Opens nothing", {"PDF": b"%PDF-1.4\nnot really"})
    try:
        page.goto("{}/read/{}".format(live_server, book_id))
        page.get_by_text("Could not open the book").wait_for()
    finally:
        reader_books.remove_book(book_id)


@pytest.mark.parametrize("fmt", ["PDF", "DJVU"])
def test_every_file_of_a_viewer_is_there(page, live_server, books, fmt):
    """cps/static holds only what these two pages load."""
    asked = {}
    page.on("response", lambda r: asked.update({r.url: r.status}) if "/static/" in r.url else None)
    page.goto(live_server + "/read/{}".format(books[fmt]))
    page.wait_for_function("() => document.querySelector('iframe')?.contentDocument?.querySelector('canvas')")
    page.wait_for_load_state("networkidle")
    assert asked and {url: status for url, status in asked.items() if status >= 400} == {}


def test_djvu_draws_and_keeps_its_page(page, live_server, books):
    url = live_server + "/read/{}".format(books["DJVU"])
    page.goto(url)
    page.get_by_text("1 / 3").wait_for(timeout=15000)
    frame = _frame(page, "/djvu")
    frame.wait_for_function("() => document.querySelector('canvas')?.width > 100")


def test_text_opens_as_a_book(page, live_server, books):
    page.goto(live_server + "/read/{}".format(books["TXT"]))
    page.wait_for_function("() => (document.querySelector('foliate-view')?.renderer?.getContents?.() ?? [])"
                           ".some(c => (c.doc.body?.innerText ?? '').includes('café'))")
    page.get_by_role("button", name="Contents", exact=True).click()
    page.get_by_role("button", name="Chapter 2: Later").wait_for()


@pytest.mark.parametrize("fmt", ["CBR", "CBT"])
def test_comic_archives_draw_their_pages(page, live_server, books, fmt):
    if fmt == "CBR" and not (shutil.which("unrar") or shutil.which("unar")):
        pytest.skip("needs unrar or unar")
    page.goto(live_server + "/read/{}".format(books[fmt]))
    page.wait_for_function("""() => (document.querySelector('foliate-view')?.renderer?.getContents?.() ?? [])
        .some(c => [...(c.doc?.images ?? [])].some(i => i.complete && i.naturalWidth === 600))""")


def test_audio_plays_on_from_where_it_stopped(page, live_server, books):
    url = live_server + "/read/{}".format(books["WAV"])
    page.goto(url)
    page.get_by_role("button", name="Forward 30 seconds").wait_for()
    page.wait_for_function("() => document.querySelector('audio').duration > 59")
    page.get_by_role("button", name="Play", exact=True).click()
    page.get_by_role("button", name="Forward 30 seconds").click()
    page.wait_for_function("() => document.querySelector('audio')?.currentTime > 30")
    with _saved(page) as saved:
        page.get_by_role("button", name="Pause").click()
    assert saved.value.request.post_data_json["cfi"].startswith("time:3")
    page.evaluate("() => localStorage.clear()")
    page.goto(url)
    page.wait_for_function("() => document.querySelector('audio')?.currentTime >= 30")


def test_book_page_offers_listen_and_read(page, live_server, books):
    page.goto(live_server + "/book/{}".format(books["WAV"]))
    assert page.get_by_role("link", name="Listen").get_attribute("href").endswith("/read/{}?format=wav".format(books["WAV"]))
