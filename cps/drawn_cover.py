# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's cloth cover as a JPEG, for books without a cover.

The web app draws it with CSS (frontend/src/lib/components/Cover.svelte, colours in
lib/spines.ts). E-readers need a picture, so the same cover is drawn here for Kobo, OPDS and
e-mailed books. It is made on demand and never stored: the book still counts as having no
cover, so the metadata lookup can find it a real one.
"""

import io
import os
import re
import unicodedata
import zlib
from functools import lru_cache

from PIL import Image, ImageColor, ImageDraw, ImageFont, features

from . import logger
from .constants import BASE_DIR

log = logger.create()

# Same list and order as SPINE_PALETTE in frontend/src/lib/spines.ts
PALETTE = (
    ("#c1543a", "#1a140a"), ("#e0b04a", "#1a140a"), ("#6c8fb8", "#0e1a17"), ("#ede4cf", "#1a140a"),
    ("#2f5d50", "#ede4cf"), ("#8a3b4e", "#ede4cf"), ("#d08b5b", "#1a140a"), ("#3c4a6b", "#ede4cf"),
    ("#a9b98a", "#1a140a"), ("#5a4b7a", "#ede4cf"),
)

FULL_WIDTH = 1000
_FONTS = os.path.join(BASE_DIR, "cps", "fonts")
# Cyrillic and Greek, bundled. In the Docker image also Hebrew and Arabic (fonts-dejavu-core)
# and Chinese, Japanese and Korean (fonts-wqy-microhei).
_FALLBACKS = (os.path.join(BASE_DIR, "cps", "static", "standard_fonts", "LiberationSans-Regular.ttf"),
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
_TITLE_FONTS = (os.path.join(_FONTS, "InstrumentSerif-Regular.ttf"),
                os.path.join(_FONTS, "SpaceGrotesk-Regular.ttf")) + _FALLBACKS       # the second has Vietnamese
_AUTHOR_FONTS = (os.path.join(_FONTS, "SpaceGrotesk-Regular.ttf"),) + _FALLBACKS

# Chinese and Japanese break between any two characters; Korean uses spaces
_CJK = "\u2e80-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef\U00020000-\U0003ffff"
_NAME_PARTS = re.compile(r"[^_.\-]*[_.\-]+|[^_.\-]+")       # where a file name used as title may break
_TOKENS = re.compile(rf"\s+|[{_CJK}]|[^\s{_CJK}]+")


class _NoFont(Exception):
    """No font here has every character of the text."""


def colors_for(book_id, title):
    """colorsFor() of spines.ts: FNV-1a over the UTF-16 code units of "id:title"."""
    units = f"{book_id}:{title}".encode("utf-16-le", "surrogatepass")
    value = 2166136261
    for i in range(0, len(units), 2):
        value = ((value ^ int.from_bytes(units[i:i + 2], "little")) * 16777619) & 0xffffffff
    return PALETTE[value % len(PALETTE)]


def cover_version(title, author):
    """A number that changes with the text on the cover, for clients that cache by address."""
    return zlib.crc32(f"{title}\n{author}".encode("utf-8", "replace"))


def book_text(book):
    """(title, first author) of a db.Books row, as the web app shows them."""
    from .db import _ordered_authors
    authors = _ordered_authors(book)
    return book.title or "", authors[0].name.replace("|", ",") if authors else ""


def for_book(book, width=FULL_WIDTH):
    """JPEG bytes, or None when the title can't be written with the fonts here."""
    title, author = book_text(book)
    return draw(book.id, title, author, width)


@lru_cache(maxsize=64)
def draw(book_id, title, author, width=FULL_WIDTH, color=None):
    """JPEG bytes or None, see for_book(). color is a place in PALETTE; None is the book's own."""
    try:
        image = _paint(title, author, colors_for(book_id, title) if color is None else PALETTE[color])
    except _NoFont:
        log.debug("No font for the title of book %s, no cover drawn", book_id)
        return None
    except (OSError, ValueError) as ex:
        log.warning("Could not draw a cover for book %s: %s", book_id, ex)
        return None
    if width != FULL_WIDTH:
        image = image.resize((width, width * 3 // 2), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


def _paint(title, author, colors):
    """Proportions of Cover.svelte, with larger type: an e-reader shows covers small."""
    width, height = FULL_WIDTH, FULL_WIDTH * 3 // 2
    background, ink = (ImageColor.getrgb(c) for c in colors)
    image = Image.new("RGB", (width, height), background)
    pen = ImageDraw.Draw(image)
    left, right, edge = width * 12 // 100, width * 92 // 100, width * 8 // 100

    author_size = 50
    size, lines = _fit(_clean(title), right - left, height - 2 * edge - 3 * author_size)
    y = edge + size * 0.8       # baseline of the first line
    for line in lines:
        _write(pen, line, y, left, right, ink)
        y += size * _LINE_HEIGHT

    faded = tuple(round(i * 0.8 + b * 0.2) for i, b in zip(ink, background))
    try:
        _write_author(pen, _clean(author), height - edge - author_size * 0.2, left, right, author_size, faded)
    except _NoFont:
        pass        # the title alone still says which book it is

    # the fold of the binding: black at 20%
    fold = width * 5 // 100
    image.paste(tuple(round(b * 0.8) for b in background), (0, 0, fold, height))
    return image


_LINE_HEIGHT = 0.95


def _clean(text):
    """One line of composed characters, without emoji and invisible characters."""
    text = "".join(" " if c.isspace() else c for c in unicodedata.normalize("NFC", text or ""))
    text = "".join(c for c in text if unicodedata.category(c) not in ("So", "Cc", "Cf", "Co", "Cn", "Cs"))
    return " ".join(re.sub("[\ufe00-\ufe0f]", "", text).split())


@lru_cache(maxsize=64)
def _font(path, size):
    return ImageFont.truetype(path, size)


@lru_cache(maxsize=4096)
def _has_glyph(path, char):
    """Pillow doesn't say which characters a font has: compare with the "missing" box."""
    font = _font(path, 40)
    mask, missing = font.getmask(char), font.getmask("\uffff")
    return mask.size != missing.size or bytes(mask) != bytes(missing)


def _font_for(token, paths):
    """The first font with every character of the token."""
    if any(unicodedata.bidirectional(c) in ("R", "AL") for c in token) and not features.check("fribidi"):
        raise _NoFont(token)    # it would come out back to front
    for path in paths:
        if os.path.isfile(path) and all(_has_glyph(path, c) for c in token):
            return path
    raise _NoFont(token)


def _split(text, paths):
    """[(token, font path)], None as the path of a space. One font for the whole text where
    one of ours has it all, else the first that has the token."""
    tokens = _TOKENS.findall(text)
    for path in paths[:-len(_FALLBACKS)]:
        if all(t.isspace() or all(_has_glyph(path, c) for c in t) for t in tokens):
            return [(t, None if t.isspace() else path) for t in tokens]
    return [(t, None if t.isspace() else _font_for(t, paths)) for t in tokens]


def _is_rtl(tokens):
    for token, _path, _width in tokens:
        for char in token:
            direction = unicodedata.bidirectional(char)
            if direction in ("L", "R", "AL"):
                return direction != "L"
    return False


def _fit(text, room, max_height):
    """(font size, lines) of the largest title that fits; a line is [(token, font, width)]."""
    if not text:
        raise _NoFont("no title")
    parts = _split(text, _TITLE_FONTS)
    for size in range(140, 39, -10):
        lines = _wrap(parts, size, room)
        too_wide = any(sum(w for _t, _p, w in line) > room for line in lines)
        if too_wide and size <= 70:     # one endless word, such as a file name: break it
            lines = _wrap(_broken(parts, size, room), size, room)
            too_wide = False
        if len(lines) * size * _LINE_HEIGHT <= max_height and not too_wide:
            return size, lines
    # a title too long for any size: cut it
    return size, lines[:int(max_height // (size * _LINE_HEIGHT))]


def _broken(parts, size, room):
    """The parts with every word that is wider than a line in pieces that fit."""
    out = []
    for token, path in parts:
        if path is None or _font(path, size).getlength(token) <= room:
            out.append((token, path))
            continue
        font = _font(path, size)
        for piece in _NAME_PARTS.findall(token):
            start = 0
            for end in range(1, len(piece) + 1):
                if end - start > 1 and font.getlength(piece[start:end]) > room:
                    out.append((piece[start:end - 1], path))
                    start = end - 1
            out.append((piece[start:], path))
    return out


def _wrap(parts, size, room):
    space = _font(_TITLE_FONTS[0], size).getlength(" ")
    lines, line, used = [], [], 0
    for token, path in parts:
        width = space if path is None else _font(path, size).getlength(token)
        if line and path is not None and used + width > room:
            lines.append(line)
            line, used = [], 0
        if line or path is not None:
            line.append((token, path and _font(path, size), width))
            used += width
    lines.append(line)
    # a space at the end of a line takes no room
    return [ln[:-1] if ln[-1][1] is None else ln for ln in lines]


def _write(pen, line, y, left, right, ink):
    rtl = _is_rtl(line)
    x = right if rtl else left
    for token, font, width in line:
        if rtl:
            x -= width
        if font is not None:
            pen.text((x, y), token, font=font, fill=ink, anchor="ls")
        if not rtl:
            x += width


def _write_author(pen, text, y, left, right, size, ink):
    """Spaced capitals on one line, shortened with an ellipsis like the web app's."""
    if not text:
        return
    parts = _split(text, _AUTHOR_FONTS)
    if any(path not in (None, _AUTHOR_FONTS[0]) for _t, path in parts):
        # Other scripts are written as they are: spacing breaks joined letters
        _write(pen, _wrap(parts, size, right - left)[0], y, left, right, ink)
        return
    font, spacing = _font(_AUTHOR_FONTS[0], size), size * 0.12
    text = text.upper()

    def length(value):
        return sum(font.getlength(c) + spacing for c in value) - spacing

    if length(text) > right - left:
        while text and length(text + "…") > right - left:
            text = text[:-1].rstrip()
        text += "…"
    x = left
    for char in text:
        pen.text((x, y), char, font=font, fill=ink, anchor="ls")
        x += font.getlength(char) + spacing
