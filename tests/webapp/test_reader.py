# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's EPUB reader against real files: opening, turning, saving, and that a
book's own scripts cannot run."""

import os
import re
import shutil
import zipfile
from pathlib import Path

import pytest

from webapp_helpers import PHONE

pytestmark = pytest.mark.webapp

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "positions" / "alice-pg11.epub"


def _book_file(book_id, title, author):
    from cps import config
    folder = os.path.join(config.get_book_path(), f"{author}/{title} ({book_id})")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{title}.epub")


def _hostile_epub(path):
    """A tiny EPUB whose page tries to reach the app through script."""
    page = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title>'
            '<script>window.parent.parent.__pwned = "inline"</script></head><body><p id="t">Hostile page</p>'
            '<img src="data:," onerror="window.parent.parent.__pwned = \'handler\'"/></body></html>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("c.opf",
                   '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x</dc:identifier>'
                   '<dc:title>Dune</dc:title><dc:language>en</dc:language></metadata>'
                   '<manifest><item id="p" href="p.xhtml" media-type="application/xhtml+xml" properties="scripted"/></manifest>'
                   '<spine><itemref idref="p"/></spine></package>')
        z.writestr("p.xhtml", page)


@pytest.fixture(scope="module")
def books(live_server):
    emma = _book_file(3, "Emma", "Jane Austen")
    dune = _book_file(1, "Dune", "Frank Herbert")
    shutil.copy(FIXTURE, emma)
    _hostile_epub(dune)
    yield
    for p in (emma, dune):
        os.remove(p)


def _frame_text(page):
    return page.evaluate("""() => {
        const view = document.querySelector('foliate-view');
        const docs = view?.renderer?.getContents?.() ?? [];
        return docs.map(c => c.doc.body?.innerText).join(' ');
    }""")


def test_read_button_opens_the_reader_and_the_place_is_saved(page, live_server, books):
    page.goto(live_server + "/book/3")
    page.locator("a.btn-primary[href*=\"/read/3\"]").first.click()
    page.wait_for_url("**/read/3?format=epub")
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    page.wait_for_function("() => document.querySelector('input[aria-label=\"Position in the book\"]:not([disabled])')")
    for _ in range(4):
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(250)
    with page.expect_response(lambda r: "/reader/position" in r.url and r.request.method == "PUT") as saved:
        pass
    assert saved.value.status == 204
    start = page.evaluate("() => fetch('/api/v1/books/3/reader').then(r => r.json())")["start"]
    assert start["source"] == "web" and start["cfi"].startswith("epubcfi(")

    page.get_by_role("button", name="Contents").click()
    page.get_by_role("button", name="CHAPTER III. A Caucus-Race and a Long Tale").click()
    page.wait_for_function("() => /Caucus-Race/.test(document.querySelector('footer')?.innerText ?? '')")
    page.get_by_role("link", name="Back to the book").click()
    page.wait_for_url("**/book/3")


def test_turning_a_page_while_a_chapter_loads_does_not_jam_the_reader(page, live_server, books):
    """The page turn has nothing to turn yet. It used to throw, or skip to the next chapter, and
    keep the reader locked, so no later page turn or chapter link did anything."""
    page.goto(live_server + "/read/3")
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.()[0]?.doc?.body?.childElementCount")
    page.wait_for_function("() => document.querySelector('input[aria-label=\"Position in the book\"]:not([disabled])')")
    page.wait_for_timeout(500)
    went = page.evaluate("""async () => {
        const r = document.querySelector('foliate-view').renderer;
        const chapter = () => r.getContents()[0].index;
        const within = p => Promise.race([p.catch(e => String(e)), new Promise(ok => setTimeout(ok, 3000))]);
        const before = r.getContents()[0].doc, first = chapter() === 4 ? 6 : 4, seen = [];
        const jump = r.goTo({ index: first });
        const soon = () => new Promise(ok => {
            const c = new MessageChannel(); c.port1.onmessage = ok; c.port2.postMessage(0);
        });
        while (r.getContents()[0].doc === before) await soon();
        const turn = r.next();
        await within(jump);
        await within(turn);
        seen.push(chapter() - first);
        await within(r.goTo({ index: first + 2 }));
        seen.push(chapter() - first);
        return seen;
    }""")
    assert went == [0, 2]


def test_settings_change_the_page_and_stick(page, live_server, books):
    page.goto(live_server + "/read/3")
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    page.get_by_role("button", name="Text and layout").first.click()
    page.get_by_role("radio", name="Sepia").click()
    page.wait_for_function("""() => {
        const c = document.querySelector('foliate-view').renderer.getContents()[0];
        return getComputedStyle(c.doc.body).backgroundColor === 'rgb(241, 229, 201)';
    }""")
    assert page.evaluate("() => JSON.parse(localStorage.getItem('cwa.reader.settings')).theme") == "sepia"
    page.evaluate("() => localStorage.removeItem('cwa.reader.settings')")


def _fixed_size_epub(path):
    """An EPUB sized like the HMH Lord of the Rings: every paragraph `font-size: small`,
    headings in points, a style attribute in pixels. None of it follows <body>."""
    css = "p{display: block;font-size: small;text-indent: 20pt;} h1{font-size: 21pt;}"
    page = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title>'
            '<link href="s.css" rel="stylesheet" type="text/css"/></head><body><h1 id="h">Prologue</h1>'
            '<p id="p">Hobbits are an unobtrusive but very ancient people.</p>'
            '<p id="q" style="font-size: 12px">A note.</p></body></html>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("c.opf",
                   '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">fixed</dc:identifier>'
                   '<dc:title>Dune Messiah</dc:title><dc:language>en</dc:language></metadata>'
                   '<manifest><item id="p" href="p.html" media-type="application/xhtml+xml"/>'
                   '<item id="s" href="s.css" media-type="text/css"/></manifest>'
                   '<spine><itemref idref="p"/></spine></package>')
        z.writestr("p.html", page)
        z.writestr("s.css", css)


@pytest.fixture(scope="module")
def fixed_size_book(live_server):
    path = _book_file(2, "Dune Messiah", "Frank Herbert")
    _fixed_size_epub(path)
    yield
    os.remove(path)


def _sizes(page):
    return page.evaluate("""() => {
        const doc = document.querySelector('foliate-view').renderer.getContents()[0].doc;
        return Object.fromEntries(['h', 'p', 'q'].map(id =>
            [id, parseFloat(getComputedStyle(doc.getElementById(id)).fontSize)]));
    }""")


@pytest.mark.parametrize("reader", ["/read/2", "/read/2/epub"])
def test_text_size_moves_fixed_font_sizes(page, live_server, fixed_size_book, reader):
    """Keyword, point and pixel sizes in a book's CSS follow the Text size setting,
    in the web app's reader and the classic one."""
    ready = "() => document.querySelector('foliate-view')?.renderer?.getContents?.()[0]?.doc?.getElementById('p')"
    page.goto(live_server + reader)
    page.wait_for_function(ready)
    page.wait_for_timeout(300)
    before = _sizes(page)
    assert before == {"h": 28, "p": 13, "q": 12}
    key = "cwa.reader.settings"
    page.evaluate(f"""() => {{
        const s = JSON.parse(localStorage.getItem('{key}') ?? '{{}}');
        localStorage.setItem('{key}', JSON.stringify({{...s, fontSize: 150}}));
    }}""")
    page.reload()
    page.wait_for_function(ready)
    page.wait_for_function("() => { const d = document.querySelector('foliate-view').renderer.getContents()[0].doc;"
                           " return parseFloat(getComputedStyle(d.getElementById('p')).fontSize) > 13 }")
    assert _sizes(page) == {"h": 42, "p": 19.5, "q": 18}
    page.evaluate(f"() => localStorage.removeItem('{key}')")


def test_book_styles_can_be_switched_off_and_on(page, live_server, fixed_size_book):
    """Book's own styles off drops the book's stylesheet and style attributes on the
    page already shown; on brings them back."""
    page.goto(live_server + "/read/2")
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.()[0]?.doc?.getElementById('p')")
    page.wait_for_timeout(300)
    assert _sizes(page) == {"h": 28, "p": 13, "q": 12}
    page.get_by_role("button", name="Text and layout").first.click()
    switch = page.get_by_role("checkbox", name="Book's own styles")
    switch.click()
    page.wait_for_function("() => { const d = document.querySelector('foliate-view').renderer.getContents()[0].doc;"
                           " return parseFloat(getComputedStyle(d.getElementById('p')).fontSize) === 16 }")
    assert _sizes(page)["q"] == 16
    assert page.evaluate("() => JSON.parse(localStorage.getItem('cwa.reader.settings')).bookStyles") is False
    switch.click()
    page.wait_for_function("() => { const d = document.querySelector('foliate-view').renderer.getContents()[0].doc;"
                           " return parseFloat(getComputedStyle(d.getElementById('p')).fontSize) === 13 }")
    assert _sizes(page) == {"h": 28, "p": 13, "q": 12}
    page.evaluate("() => localStorage.removeItem('cwa.reader.settings')")


def test_scripts_inside_a_book_do_not_run(page, live_server, books):
    page.goto(live_server + "/read/1")
    # The section's document can be listed before its body is filled: wait for the text.
    page.wait_for_function("""() => (document.querySelector('foliate-view')?.renderer?.getContents?.() ?? [])
        .some(c => c.doc?.body?.innerText?.includes('Hostile page'))""")
    assert "Hostile page" in _frame_text(page)
    page.wait_for_timeout(500)
    assert page.evaluate("() => window.__pwned ?? null") is None


def test_phone_layout_fits_the_screen(make_page, live_server, books):
    pg = make_page(PHONE)
    pg.goto(live_server + "/read/3")
    pg.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    assert pg.evaluate("() => document.documentElement.scrollWidth") <= PHONE["width"]
    assert pg.get_by_role("button", name="Full screen").count() == 0 or not pg.get_by_role("button", name="Full screen").is_visible()


READER_API = re.compile(r"/api/v1/books/3/reader(\?.*)?$")


def test_far_apart_places_are_offered(page, live_server, books):
    """A device place that differs from this browser's is opened, and the browser's is offered."""
    def with_places(route):
        body = route.fetch().json()
        body["start"] = {"source": "koreader", "fraction": 0.5, "percentage": 50, "device": "Readest (Android)",
                         "at": "2026-12-13T18:00:00+00:00",
                         "others": [{"source": "web", "fraction": 0.02, "percentage": 2,
                                     "at": "2026-12-13T12:00:00+00:00"}]}
        route.fulfill(json=body)

    page.route(READER_API, with_places)
    page.goto(live_server + "/read/3")
    offer = page.get_by_role("dialog", name="Your places in this book differ")
    offer.wait_for()
    assert "Readest (Android) · 50%" in offer.inner_text()
    assert "This browser · 2%" in offer.inner_text()
    page.wait_for_function("() => Number(document.querySelector('input[aria-label=\"Position in the book\"]')?.value) > 0.4")
    offer.get_by_role("button", name="Go to 2%").click()
    page.wait_for_function("() => Number(document.querySelector('input[aria-label=\"Position in the book\"]')?.value) < 0.1")
    assert page.get_by_role("dialog").count() == 0
    page.unroute(READER_API)


@pytest.fixture
def alice_highlight(api_app):
    """A KOReader highlight in book 3 (the Alice EPUB, filed as Emma by Jane Austen)."""
    from cps import ub
    from cps.progress_syncing import highlights
    from cps.progress_syncing.models import EXPORT_SOURCE, ReaderAnnotation
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    content = ("# Emma\n##### Jane Austen\n\n## CHAPTER I.\n### Page 1 @ 18 December 2026 03:04:05 PM\n"
               "**Alice was beginning to get very tired of sitting by her sister on the bank**\n\n---\nWhere it starts")
    note = highlights.save_note(admin.id, "Jane Austen - Emma", content, "KOReader")
    assert note.book_id == 3
    yield
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.source == EXPORT_SOURCE).delete()
    ub.session.commit()


def test_koreader_highlights_are_marked_in_the_book(page, live_server, books, alice_highlight):
    page.goto(live_server + "/read/3")
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    page.get_by_role("button", name="Contents").click()
    page.get_by_role("button", name="CHAPTER I. Down the Rabbit-Hole").click()
    page.wait_for_function("() => Number(document.querySelector('[data-marked]')?.dataset.marked) >= 1")
    # Tap the marked words: their place inside the book's frame, plus the frame's place.
    box = page.evaluate("""() => {
        const c = document.querySelector('foliate-view').renderer.getContents()
            .find(x => x.doc.body?.innerText.includes('Alice was beginning'));
        const walker = c.doc.createTreeWalker(c.doc.body, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
            const i = n.data.indexOf('Alice was beginning');
            if (i < 0) continue;
            const r = c.doc.createRange(); r.setStart(n, i + 2); r.setEnd(n, i + 8);
            const a = r.getBoundingClientRect(), f = c.doc.defaultView.frameElement.getBoundingClientRect();
            return { x: f.left + a.left + a.width / 2, y: f.top + a.top + a.height / 2 };
        }
    }""")
    page.mouse.click(box["x"], box["y"])
    dialog = page.get_by_role("dialog", name="Your highlight · KOReader")
    dialog.wait_for()
    assert "Alice was beginning to get very tired" in dialog.inner_text()
    assert "Where it starts" in dialog.inner_text()
    dialog.get_by_role("button", name="Close").click()


def test_synced_highlights_are_marked_at_their_cfi(page, live_server, books):
    """A highlight an app sent through the sync API is drawn at its exact CFI."""
    import base64
    import json
    import urllib.request
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    page.goto(live_server + "/read/3")
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    page.get_by_role("button", name="Contents").click()
    page.get_by_role("button", name="CHAPTER I. Down the Rabbit-Hole").click()
    page.wait_for_function("""() => document.querySelector('foliate-view').renderer.getContents()
        .some(x => x.doc.body?.innerText.includes('So she was considering'))""")
    # The CFI an app on foliate-js would make for this selection.
    cfi = page.evaluate("""() => {
        const v = document.querySelector('foliate-view');
        const c = v.renderer.getContents().find(x => x.doc.body?.innerText.includes('So she was considering'));
        const walker = c.doc.createTreeWalker(c.doc.body, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
            const i = n.data.indexOf('So she was considering');
            if (i < 0) continue;
            const r = c.doc.createRange(); r.setStart(n, i); r.setEnd(n, i + 'So she was considering'.length);
            return v.getCFI(c.index, r);
        }
    }""")
    body = json.dumps({"kind": "highlight", "cfi": cfi, "text": "So she was considering",
                       "note": "From the phone", "device": "Readest"}).encode()
    req = urllib.request.Request(live_server + "/api/sync/v1/books/3/annotations", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Basic " + base64.b64encode(b"admin:admin123").decode()})
    try:
        assert urllib.request.urlopen(req).status == 201
        page.reload()
        page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
        page.get_by_role("button", name="Contents").click()
        page.get_by_role("button", name="CHAPTER I. Down the Rabbit-Hole").click()
        page.wait_for_function("() => Number(document.querySelector('[data-marked]')?.dataset.marked) >= 1")
        box = page.evaluate("""() => {
            const c = document.querySelector('foliate-view').renderer.getContents()
                .find(x => x.doc.body?.innerText.includes('So she was considering'));
            const walker = c.doc.createTreeWalker(c.doc.body, NodeFilter.SHOW_TEXT);
            for (let n = walker.nextNode(); n; n = walker.nextNode()) {
                const i = n.data.indexOf('So she was considering');
                if (i < 0) continue;
                const r = c.doc.createRange(); r.setStart(n, i + 3); r.setEnd(n, i + 10);
                const a = r.getBoundingClientRect(), f = c.doc.defaultView.frameElement.getBoundingClientRect();
                return { x: f.left + a.left + a.width / 2, y: f.top + a.top + a.height / 2 };
            }
        }""")
        page.mouse.click(box["x"], box["y"])
        dialog = page.get_by_role("dialog", name="Your highlight · Readest")
        dialog.wait_for()
        assert "From the phone" in dialog.inner_text()
    finally:
        ub.session.rollback()
        ub.session.query(ReaderAnnotation).delete()
        ub.session.commit()


def test_search_finds_words_across_the_book_and_jumps_to_them(page, live_server, books):
    page.goto(live_server + "/read/3")
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    page.wait_for_function("() => !document.querySelector('button[aria-label=\"Search in the book\"]').disabled")
    page.keyboard.press("Control+f")
    box = page.get_by_role("searchbox", name="Search for")
    box.wait_for()
    box.fill("Mock Turtle")
    box.press("Enter")
    status = page.locator(".search-status")
    page.wait_for_function("() => /\\d+ matches in \\d+ sections/.test(document.querySelector('.search-status').innerText)")
    count = int(status.inner_text().split()[0])
    assert count > 10
    assert page.locator(".hit mark").first.inner_text().lower() == "mock turtle"
    page.locator(".hit").nth(3).click()
    page.get_by_role("toolbar", name="Search results").wait_for()
    assert "4 of" in page.get_by_role("toolbar", name="Search results").inner_text()
    page.wait_for_function("() => document.querySelector('foliate-view').renderer.getContents().some(c => c.doc.body?.innerText.includes('Mock Turtle'))")
    page.get_by_role("button", name="Next result").click()
    assert "5 of" in page.get_by_role("toolbar", name="Search results").inner_text()
    page.get_by_role("button", name="End search").click()
    assert page.get_by_role("toolbar", name="Search results").count() == 0

    page.keyboard.press("/")
    box.fill("zzqxj")
    box.press("Enter")
    page.wait_for_function("() => document.querySelector('.search-status').innerText.startsWith('No matches')")


def _position(page):
    return float(page.locator('input[aria-label="Position in the book"]').input_value())


def test_mouse_wheel_turns_pages(page, live_server, books):
    """#386: one wheel notch, one page; a trackpad swipe of small deltas, still one page."""
    page.goto(live_server + "/read/3")
    page.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    page.wait_for_function("() => document.querySelector('input[aria-label=\"Position in the book\"]:not([disabled])')")
    box = page.locator("foliate-view").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for _ in range(3):
        page.mouse.wheel(0, 120)
        page.wait_for_timeout(400)
    after_three = _position(page)
    assert after_three > 0
    page.mouse.wheel(0, -120)
    page.wait_for_timeout(400)
    assert _position(page) < after_three
    # A swipe: many small deltas inside one gesture turns only one page.
    before = _position(page)
    for _ in range(20):
        page.mouse.wheel(0, 10)
        page.wait_for_timeout(15)
    page.wait_for_timeout(400)
    one_turn = _position(page) - before
    assert 0 < one_turn <= (after_three / 3) * 1.6


def test_keep_awake_takes_a_wake_lock(page, live_server, books):
    """#1093: the reader holds a screen wake lock, and the switch lets it go."""
    page.add_init_script("""
        window.__locks = 0;
        Object.defineProperty(navigator, 'wakeLock', {configurable: true, value: {request: async () => {
            window.__locks++;
            return {released: false, release: async () => { window.__locks--; }};
        }}});
    """)
    page.goto(live_server + "/read/3")
    page.wait_for_function("() => window.__locks === 1")
    page.get_by_role("button", name="Text and layout").first.click()
    page.get_by_label("Keep screen awake").uncheck()
    page.wait_for_function("() => window.__locks === 0")
    page.evaluate("() => localStorage.removeItem('cwa.reader.settings')")


# ---- highlighting ------------------------------------------------------------

_WORDS_BOX = """(words) => {
    for (const c of document.querySelector('foliate-view').renderer.getContents()) {
        const walker = c.doc.createTreeWalker(c.doc.body, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
            const i = n.data.indexOf(words);
            if (i < 0) continue;
            const r = c.doc.createRange(); r.setStart(n, i); r.setEnd(n, i + words.length);
            const rects = [...r.getClientRects()], a = rects[0], z = rects.at(-1);
            const f = c.doc.defaultView.frameElement.getBoundingClientRect();
            return { x0: f.left + a.left + 1, y0: f.top + a.top + a.height / 2,
                     x1: f.left + z.right - 1, y1: f.top + z.top + z.height / 2 };
        }
    }
}"""


@pytest.fixture
def no_highlights(api_app):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    yield
    ub.session.rollback()
    ub.session.query(ReaderAnnotation).delete()
    ub.session.commit()


def _open_chapter_one(pg, live_server):
    pg.goto(live_server + "/read/3")
    pg.wait_for_function("() => document.querySelector('foliate-view')?.renderer?.getContents?.().length")
    pg.get_by_role("button", name="Contents", exact=True).click()
    pg.get_by_role("button", name="CHAPTER I. Down the Rabbit-Hole").click()
    pg.wait_for_function("""() => document.querySelector('foliate-view').renderer.getContents()
        .some(x => x.doc.body?.innerText.includes('Alice was beginning'))""")
    pg.wait_for_timeout(400)


def _drag_over(pg, words):
    box = pg.evaluate(_WORDS_BOX, words)
    pg.mouse.move(box["x0"], box["y0"])
    pg.mouse.down()
    pg.mouse.move((box["x0"] + box["x1"]) / 2, box["y1"], steps=4)
    pg.mouse.move(box["x1"], box["y1"], steps=4)
    pg.mouse.up()


def _tap_words(pg, words):
    box = pg.evaluate(_WORDS_BOX, words)
    pg.mouse.click(box["x0"] + 8, box["y0"])


def _marked(pg, n):
    pg.wait_for_function("(n) => Number(document.querySelector('[data-marked]')?.dataset.marked) === n", arg=n)


def _saved(pg):
    return pg.evaluate("() => fetch('/api/v1/books/3/highlights').then(r => r.json())")["items"]


def test_select_words_to_highlight_then_change_and_delete(page, live_server, books, no_highlights):
    _open_chapter_one(page, live_server)
    menu = page.get_by_role("toolbar", name="Highlight")
    _drag_over(page, "beginning to get very")
    menu.get_by_role("button", name="Green").click()
    menu.wait_for(state="detached")
    _marked(page, 1)
    (item,) = _saved(page)
    assert item["text"].startswith("beginning to get") and item["color"] == "green"
    assert item["source"] == "Web reader" and item["cfi"].startswith("epubcfi(")

    # Still there after a reload, and tapping it opens it.
    _open_chapter_one(page, live_server)
    _marked(page, 1)
    _tap_words(page, "beginning to get very")
    card = page.get_by_role("dialog", name="Your highlight · Web reader")
    card.get_by_role("button", name="Blue").click()
    page.wait_for_function("() => document.querySelector('[role=dialog] [aria-label=Blue]').ariaPressed === 'true'")
    card.get_by_role("button", name="Add note").click()
    card.get_by_role("textbox", name="Note").fill("Not yet")
    page.keyboard.press("Escape")
    card.get_by_role("button", name="Add note").click()
    card.get_by_role("textbox", name="Note").fill("The heat of the day")
    card.get_by_role("button", name="Save note").click()
    card.get_by_role("button", name="Edit note").wait_for()
    (item,) = _saved(page)
    assert (item["color"], item["note"]) == ("blue", "The heat of the day")

    card.get_by_role("button", name="Delete").click()
    _marked(page, 0)
    assert _saved(page) == []
    page.get_by_role("button", name="Undo").click()
    _marked(page, 1)
    assert _saved(page)[0]["note"] == "The heat of the day"


def test_note_from_a_selection_and_clicking_away(page, live_server, books, no_highlights):
    _open_chapter_one(page, live_server)
    menu = page.get_by_role("toolbar", name="Highlight")
    _drag_over(page, "once or twice she had")
    menu.wait_for()
    # A click elsewhere only lets go of the words: the bars stay as they are.
    _tap_words(page, "Alice was")
    menu.wait_for(state="detached")
    page.wait_for_timeout(100)
    assert page.locator(".reader.chrome-hidden").count() == 0
    _tap_words(page, "Alice was")
    page.locator(".reader.chrome-hidden").wait_for()

    _drag_over(page, "once or twice she had")
    menu.get_by_role("button", name="Note").click()
    note = page.get_by_role("textbox", name="Note")
    note.fill("Peeping")
    note.press("Control+Enter")
    page.get_by_role("button", name="Edit note").wait_for()
    assert [i["note"] for i in _saved(page)] == ["Peeping"]


def test_a_whole_paragraph_keeps_exact_ends(page, live_server, books, no_highlights):
    """A triple click ends in the next paragraph; the highlight ends with its own words, at
    a place KOReader can find."""
    from cps.progress_syncing.positions import cfi_range_to_xpointers
    _open_chapter_one(page, live_server)
    box = page.evaluate(_WORDS_BOX, "beginning")
    page.mouse.click(box["x0"] + 10, box["y0"], click_count=3)
    page.get_by_role("toolbar", name="Highlight").get_by_role("button", name="Red").click()
    _marked(page, 1)
    (item,) = _saved(page)
    assert item["text"].startswith("Alice was beginning") and item["text"].endswith("conversations?”")
    assert cfi_range_to_xpointers(str(FIXTURE), item["cfi"])


def test_a_failed_save_keeps_the_selection(page, live_server, books, no_highlights):
    _open_chapter_one(page, live_server)
    page.route("**/api/v1/books/3/highlights", lambda r: r.abort() if r.request.method == "POST" else r.continue_())
    _drag_over(page, "beginning to get very")
    menu = page.get_by_role("toolbar", name="Highlight")
    menu.get_by_role("button", name="Yellow").click()
    page.get_by_text("The highlight was not saved").wait_for()
    page.unroute("**/api/v1/books/3/highlights")
    menu.get_by_role("button", name="Yellow").click()
    _marked(page, 1)


class _Finger:
    """Real touch events, which Playwright's touchscreen.tap alone cannot hold or drag."""

    def __init__(self, pg):
        self.pg, self.cdp = pg, pg.context.new_cdp_session(pg)

    def down(self, x, y):
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})

    def move(self, x, y):
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y}]})
        self.pg.wait_for_timeout(60)

    def up(self):
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.fixture
def phone(browser, admin_state, live_server, books, no_highlights):
    ctx = browser.new_context(viewport=PHONE, storage_state=admin_state, has_touch=True, is_mobile=True)
    ctx.set_default_timeout(10000)
    pg = ctx.new_page()
    _open_chapter_one(pg, live_server)
    yield pg
    ctx.close()


def _overlaps(a, b):
    return a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"] \
        and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"]


def test_long_press_and_drag_on_a_phone(phone):
    """The reader selects words itself, so the phone's Copy bar and Chrome's search panel,
    which come with a native selection, never show."""
    pg, finger = phone, _Finger(phone)
    a, z = pg.evaluate(_WORDS_BOX, "beginning"), pg.evaluate(_WORDS_BOX, "sister")
    finger.down(a["x0"] + 10, a["y0"])
    pg.locator("[data-touch-selection]").wait_for()
    menu = pg.get_by_role("toolbar", name="Highlight")
    finger.move(z["x0"] + 10, z["y0"])
    assert menu.count() == 0  # not while the finger is down
    finger.up()
    menu.wait_for()
    assert pg.evaluate("() => document.querySelector('foliate-view').renderer.getContents()[0].doc.getSelection().type") != "Range"
    # Beside the words, off them, and on the screen.
    at = menu.bounding_box()
    assert at["x"] >= 0 and at["x"] + at["width"] <= PHONE["width"] and at["height"] > 90
    for i in range(pg.locator(".wash").count()):
        assert not _overlaps(at, pg.locator(".wash").nth(i).bounding_box())

    # The end handle grows it by whole words; the start handle can cross to the other side.
    knob, to = pg.locator("[data-handle=end]").bounding_box(), pg.evaluate(_WORDS_BOX, "having nothing")
    x, y = knob["x"] + 20, knob["y"] + 10
    finger.down(x, y)
    finger.move(x, y + 5)
    finger.move(to["x1"] - 5 + (x - z["x1"]), to["y1"] + (y - z["y1"]))
    finger.up()
    menu.wait_for()
    menu.get_by_role("button", name="Violet").tap()
    _marked(pg, 1)
    (item,) = _saved(pg)
    assert item["text"].startswith("beginning to get very tired") and item["text"].endswith("having nothing")
    assert item["color"] == "violet"
    assert pg.locator("[data-touch-selection]").count() == 0


def test_taps_and_swipes_around_a_phone_selection(phone):
    pg, finger = phone, _Finger(phone)
    menu = pg.get_by_role("toolbar", name="Highlight")
    box = pg.evaluate(_WORDS_BOX, "beginning")

    def press():
        finger.down(box["x0"] + 10, box["y0"])
        pg.locator("[data-touch-selection]").wait_for()
        finger.up()
        menu.wait_for()

    press()
    pg.touchscreen.tap(200, 600)  # lets go of the word, and does nothing else
    menu.wait_for(state="detached")
    pg.wait_for_timeout(100)
    assert pg.locator(".reader.chrome-hidden").count() == 0

    press()
    menu.get_by_role("button", name="Yellow").tap()
    _marked(pg, 1)
    pg.touchscreen.tap(box["x0"] + 10, box["y0"])
    card = pg.get_by_role("dialog", name="Your highlight · Web reader")
    card.get_by_role("button", name="Add note").tap()
    card.get_by_role("textbox", name="Note").wait_for()
    assert card.bounding_box()["y"] < 100  # off the keyboard
    card.get_by_role("button", name="Cancel").tap()
    card.get_by_role("button", name="Close").tap()

    # A swipe and a tap at the side still turn the page.
    before = _position(pg)
    finger.down(320, 500)
    for x in (260, 180, 90, 30):
        finger.move(x, 500)
    finger.up()
    turned = "(p) => Number(document.querySelector('input[aria-label=\"Position in the book\"]').value) > p"
    pg.wait_for_function(turned, arg=before)
    pg.wait_for_timeout(500)
    before = _position(pg)
    pg.touchscreen.tap(PHONE["width"] - 12, PHONE["height"] / 2)
    pg.wait_for_function(turned, arg=before)


def test_a_phone_selection_runs_on_to_the_next_page(phone):
    pg, finger = phone, _Finger(phone)
    before = _position(pg)
    box = pg.evaluate(_WORDS_BOX, "actually")
    finger.down(box["x0"] + 10, box["y0"])
    pg.locator("[data-touch-selection]").wait_for()
    finger.move(PHONE["width"] - 8, 720)
    pg.wait_for_function("(p) => Number(document.querySelector('input[aria-label=\"Position in the book\"]').value) > p", arg=before)
    finger.move(200, 300)
    finger.up()
    pg.get_by_role("toolbar", name="Highlight").get_by_role("button", name="Blue").tap()
    _marked(pg, 1)
    (item,) = _saved(pg)
    assert item["text"].startswith("actually took a watch") and len(item["text"]) > 200


def test_selected_words_take_the_accent_colour(page, live_server, books):
    _open_chapter_one(page, live_server)
    inside, outside = page.evaluate("""() => {
        const c = document.querySelector('foliate-view').renderer.getContents()[0];
        const of = (el) => getComputedStyle(el, '::selection').backgroundColor;
        return [of(c.doc.querySelector('p')), of(document.querySelector('header'))];
    }""")
    assert inside == outside != "rgba(0, 0, 0, 0)"


def test_copying_on_a_phone_after_a_change_of_page_colour(phone):
    """Changing a setting lays the page out again, which once froze on the next selection."""
    pg, finger = phone, _Finger(phone)
    pg.get_by_role("button", name="Text and layout").first.tap()
    pg.get_by_role("radio", name="Paper").tap()
    pg.get_by_role("button", name="Close text and layout").tap()
    pg.wait_for_timeout(400)
    box = pg.evaluate(_WORDS_BOX, "daisy")
    finger.down(box["x0"] + 10, box["y0"])
    pg.locator("[data-touch-selection]").wait_for()
    finger.up()
    pg.get_by_role("toolbar", name="Highlight").wait_for()
    pg.get_by_role("button", name="Copy").tap()
    pg.get_by_text("Copied", exact=True).wait_for()
    assert pg.locator("[data-touch-selection]").count() == 0


def _back_from_reader(page, live_server, fail):
    """Open a book, leave the reader, and have the book page's first `fail` requests get no answer."""
    asked = []

    def drop(route):
        asked.append(1)
        route.abort("connectionreset") if len(asked) <= fail else route.continue_()

    page.goto(live_server + "/book/3")
    page.locator("a.btn-primary[href*=\"/read/3\"]").first.click()
    page.wait_for_url("**/read/3?format=epub")
    page.route("**/api/v1/books/3", drop)
    page.get_by_role("link", name="Back to the book").click()
    return asked


def test_a_dropped_connection_on_the_way_back_is_asked_again(page, live_server, books):
    asked = _back_from_reader(page, live_server, fail=1)
    page.locator("a.btn-primary[href*=\"/read/3\"]").first.wait_for()
    assert len(asked) == 2


def test_no_answer_at_all_says_so_instead_of_error_500(page, live_server, books):
    _back_from_reader(page, live_server, fail=99)
    page.get_by_text("Can't reach the library").wait_for()
    assert "Error 500" not in page.inner_text("body")
