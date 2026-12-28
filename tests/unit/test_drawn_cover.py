# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's cloth cover, drawn on the server for e-readers."""

import io
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from cps import helper  # noqa: F401  (first: drawn_cover needs the app's modules in this order)
from cps import drawn_cover

pytestmark = pytest.mark.unit

SPINES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "spines.ts"
NIGHT_SHELF = Path(__file__).parents[2] / "koreader" / "plugins" / "cwasync.koplugin" / "cwanightshelf.lua"


def _open(data):
    return Image.open(io.BytesIO(data)).convert("RGB")


def _near(pixel, color):
    wanted = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    return all(abs(a - b) < 8 for a, b in zip(pixel, wanted))


class TestColours:
    def test_palette_is_the_web_apps(self):
        block = SPINES.read_text().split("SPINE_PALETTE", 1)[1].split("];", 1)[0]
        assert tuple(re.findall(r"\['(#\w+)', '(#\w+)'\]", block)) == drawn_cover.PALETTE
        line = next(x for x in NIGHT_SHELF.read_text().splitlines() if x.startswith("Night.PALETTE"))
        assert re.findall(r'"(#\w+)"', line) == [bg for bg, _fg in drawn_cover.PALETTE]

    @pytest.mark.parametrize("book_id,title,index", [
        # printed by colorsFor() in spines.ts
        (7, "Dune", 4), (611, "Alice's Adventures in Wonderland", 7), (5, "ノルウェイの森", 2),
        (9, "Emoji 😀", 7), (1, "", 8)])
    def test_same_colour_as_the_web_app(self, book_id, title, index):
        assert drawn_cover.colors_for(book_id, title) == drawn_cover.PALETTE[index]


class TestDraw:
    def test_a_jpeg_in_the_books_colour(self):
        data = drawn_cover.draw(7, "Dune", "Frank Herbert")
        assert data[:3] == b"\xff\xd8\xff"
        image = _open(data)
        assert image.size == (1000, 1500)
        assert _near(image.getpixel((500, 800)), "#2f5d50")
        assert not _near(image.getpixel((10, 800)), "#2f5d50")      # the fold

    def test_title_on_top_and_author_below(self):
        image = _open(drawn_cover.draw(7, "Dune", "Frank Herbert"))
        without = _open(drawn_cover.draw(7, "Dune", ""))

        def inked(img, box):
            return any(high > 150 for _low, high in img.crop(box).getextrema())
        assert inked(image, (120, 100, 920, 300))
        assert inked(image, (120, 1300, 920, 1400))
        assert not inked(without, (120, 1300, 920, 1400))

    def test_smaller_sizes(self):
        assert _open(drawn_cover.draw(7, "Dune", "Frank Herbert", 170)).size == (170, 255)

    @pytest.mark.parametrize("title", [
        "Преступление и наказание", "Tiếng Việt đời thường", "Dune 😀", "word " * 200, "x" * 300])
    def test_titles_it_can_write(self, title):
        assert drawn_cover.draw(1, title, "A" * 200)

    @pytest.mark.parametrize("title", ["", "😀", "ᚠᚢᚦ"])
    def test_no_boxes_for_a_title_without_a_font(self, title):
        assert drawn_cover.draw(1, title, "Someone") is None

    def test_an_author_without_a_font_is_left_out(self):
        assert drawn_cover.draw(7, "Dune", "ᚠᚢᚦ") == drawn_cover.draw(7, "Dune", "")

    def test_long_title_stays_clear_of_the_author(self):
        size, lines = drawn_cover._fit("word " * 100, 800, 1110)
        assert len(lines) * size * drawn_cover._LINE_HEIGHT <= 1110

    @pytest.mark.parametrize("title", ["a_file_name_that_nobody_ever_turned_into_a_real_title_2019_retail", "x" * 90])
    def test_an_endless_word_is_broken_into_lines(self, title):
        size, lines = drawn_cover._fit(title, 800, 1110)
        assert size >= 60 and len(lines) > 1
        assert all(sum(width for _token, _font, width in line) <= 800 for line in lines)
        assert "".join(token for line in lines for token, _font, _width in line) == title


def _book(**changes):
    values = dict(id=3, uuid="0b2ff0a4-9f0c-4a07-a1b4-1e9f7f4e3a55", title="Dune", path="x", has_cover=0,
                  author_sort="Herbert, Frank", last_modified=None,
                  authors=[SimpleNamespace(name="Frank Herbert", sort="Herbert, Frank")])
    return SimpleNamespace(**{**values, **changes})


class TestServing:
    @pytest.fixture
    def app(self):
        from flask import Flask
        return Flask(__name__)

    @pytest.mark.parametrize("path", ["/kobo/token/uuid/355/530/false/image.jpg", "/opds/cover/3"])
    def test_ereaders_get_the_picture(self, app, path):
        with app.test_request_context(path):
            response = helper.get_book_cover_internal(_book(), resolution=2)
        assert response.status_code == 200 and response.mimetype == "image/jpeg"
        assert _open(response.data).size == (340, 510)

    def test_the_web_app_draws_its_own(self, app):
        with app.test_request_context("/cover/3/sm"):
            assert helper.get_book_cover_internal(_book(), resolution=1).status_code == 404

    def test_no_book_no_cover(self, app):
        with app.test_request_context("/opds/cover/3"):
            assert helper.get_book_cover_internal(None, resolution=1).status_code == 404

    def test_kobo_id_follows_the_text(self):
        """Kobos keep a cover for as long as its id stays the same."""
        from cps import kobo
        first = kobo._get_cover_image_id(_book())
        assert kobo._normalize_cover_uuid(first) == _book().uuid != first
        assert kobo._get_cover_image_id(_book()) == first
        assert kobo._get_cover_image_id(_book(title="Dune Messiah")) != first
