# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Real cover images load on the library and book pages.

The seeded library has no cover files, so every other browser test sees the cloth
fallback and a broken cover route went unnoticed (Dec 2026: /cover raised TypeError and
the whole library showed placeholder bindings).
"""

import os

import pytest

pytestmark = pytest.mark.webapp

# Every <img> inside a cover, with whether the browser decoded it.
COVER_IMAGES_JS = """() => [...document.querySelectorAll('.cover img')]
  .map(i => ({alt: i.alt, src: i.currentSrc || i.src, ok: i.complete && i.naturalWidth > 0}))"""


@pytest.fixture
def dune_cover(api_app):
    from PIL import Image
    from cps import config
    folder = os.path.join(config.config_calibre_dir, "Frank Herbert", "Dune (1)")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "cover.jpg")
    Image.new("RGB", (300, 450), (180, 40, 40)).save(path)
    yield path
    os.remove(path)


def _wait_for_cover(page, alt_part):
    page.wait_for_function(
        """(part) => [...document.querySelectorAll('.cover img')]
             .some(i => i.alt.includes(part) && i.complete && i.naturalWidth > 0)""",
        arg=alt_part, timeout=15000)


@pytest.mark.parametrize("path", ["/", "/book/1"])
def test_cover_image_loads(page, live_server, dune_cover, path):
    statuses = []
    page.on("response", lambda r: "/cover/" in r.url and statuses.append((r.url, r.status)))
    page.goto(live_server + path)
    if path == "/":
        page.get_by_role("button", name="Cover view").click()  # the grid of covers, as in the bug report
    try:
        _wait_for_cover(page, "Dune")
    except Exception:
        raise AssertionError(f"no decoded Dune cover on {path}: images {page.evaluate(COVER_IMAGES_JS)}, "
                             f"cover responses {statuses}")
    assert statuses and all(status == 200 for __, status in statuses), statuses


def test_cover_route_serves_an_image(page, live_server, dune_cover):
    for size in ("sm", "md", "lg"):
        resp = page.request.get(f"{live_server}/cover/1/{size}")
        assert resp.status == 200, (size, resp.status, resp.text()[:300])
        assert resp.headers["content-type"].startswith("image/"), resp.headers["content-type"]


BARE = 3     # a seeded book without a cover


def test_generate_cover(page, live_server, api_app):
    """Edit page: the cloth cover with the title in the form, saved only when asked."""
    from cps import calibre_db, config, db
    book = calibre_db.session.query(db.Books).filter(db.Books.id == BARE).one()
    path, had = os.path.join(config.config_calibre_dir, book.path, "cover.jpg"), book.has_cover
    os.makedirs(os.path.dirname(path), exist_ok=True)
    assert not had and not os.path.exists(path)
    try:
        page.goto(live_server + f"/book/{BARE}/edit")
        # no cover: the page shows the cloth cover, as the library does
        page.wait_for_function("""() => { const i = document.querySelector('img.cfx-img');
            return i && i.src.includes('/cover/drawn') && i.complete && i.naturalWidth > 0 }""")
        page.get_by_label("Title", exact=True).fill("Dune, drawn")
        with page.expect_response(lambda r: "/cover/drawn" in r.url) as drawn:
            page.get_by_role("button", name="Generate cover").click()
        assert drawn.value.status == 200 and "title=Dune" in drawn.value.url
        use = page.get_by_role("button", name="Use this cover")
        use.wait_for()
        assert not os.path.exists(path)
        # the book's own colour is chosen; another one redraws the preview
        dots = page.get_by_role("group", name="Cover colour").get_by_role("radio")
        assert dots.count() == 10 and page.locator("[name=cover-colour]:checked").count() == 1
        for name in ("Mustard", "Navy"):
            with page.expect_response(lambda r: "/cover/drawn" in r.url):
                page.locator(f"label[title='{name}']").click()
        page.wait_for_function("() => !document.querySelector('button.ns-btn-brass.flex-1').disabled")
        assert page.get_by_role("radio", name="Navy").is_checked()
        with page.expect_response(lambda r: r.url.endswith(f"/books/{BARE}/cover")) as saved:
            use.click()
        assert saved.value.status == 200, saved.value.text()
        page.wait_for_function("""() => { const i = document.querySelector('img.cfx-img');
            return /\\/cover\\/\\d+\\//.test(i.src) && i.complete && i.naturalWidth > 0 }""")
        with open(path, "rb") as f:
            data = f.read()
        from io import BytesIO
        from PIL import Image
        red, green, blue = Image.open(BytesIO(data)).convert("RGB").getpixel((500, 800))
        assert abs(red - 0x3c) < 8 and abs(green - 0x4a) < 8 and abs(blue - 0x6b) < 8     # navy
    finally:
        if os.path.exists(path):
            os.remove(path)
        calibre_db.session.expire_all()
        calibre_db.session.query(db.Books).filter(db.Books.id == BARE).update({"has_cover": had})
        calibre_db.session.commit()
