# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""save_cover goes by the image itself, not by the type its sender names."""

import io
from types import SimpleNamespace

import pytest
import requests
from PIL import Image
from werkzeug.datastructures import FileStorage

from cps import helper

pytestmark = pytest.mark.unit


@pytest.fixture
def save(tmp_path, monkeypatch):
    monkeypatch.setattr(helper, "config", SimpleNamespace(config_use_google_drive=False,
                                                          get_book_path=lambda: str(tmp_path)))
    monkeypatch.setattr(helper, "_", lambda text, **kwargs: text)

    def run(data, content_type="image/jpeg"):
        ok, _message = helper.save_cover(FileStorage(io.BytesIO(data), "c", content_type=content_type), "b")
        cover = tmp_path / "b" / "cover.jpg"
        return cover.read_bytes() if ok else None
    return run


def _image(kind, mode="RGB", colour="red", size=(60, 90)):
    out = io.BytesIO()
    Image.new(mode, size, colour).save(out, kind)
    return out.getvalue()


def test_a_jpeg_is_kept_byte_for_byte_whatever_its_type_says(save):
    data = _image("JPEG")
    assert save(data) == data
    assert save(data, "application/octet-stream") == data


@pytest.mark.parametrize("kind", ["PNG", "WEBP", "BMP", "GIF"])
def test_other_formats_become_jpeg(save, kind):
    img = Image.open(io.BytesIO(save(_image(kind), "image/jpeg")))
    assert img.format == "JPEG" and img.size == (60, 90)
    assert img.convert("RGB").getpixel((30, 45))[0] > 240


def test_transparent_parts_turn_white(save):
    img = Image.open(io.BytesIO(save(_image("PNG", "RGBA", (0, 0, 0, 0)), "image/png"))).convert("RGB")
    assert min(img.getpixel((30, 45))) > 250


@pytest.mark.parametrize("data", [b"<html>Not found</html>", b"\xff\xd8\xff\xe0not really", b"",
                                  _image("GIF", size=(1, 1)), _image("JPEG", size=(1, 1))])
def test_no_picture_is_refused(save, data):
    assert save(data) is None


def _turned(kind):
    """Top half red, bottom half blue once turned upright (EXIF orientation 6), like a phone's photo."""
    upright = Image.new("RGB", (60, 90), "red")
    upright.paste("blue", (0, 45, 60, 90))
    exif = Image.Exif()
    exif[274] = 6
    out = io.BytesIO()
    upright.rotate(90, expand=True).save(out, kind, exif=exif)
    return out.getvalue()


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_a_photo_lying_on_its_side_is_turned_upright(save, kind):
    img = Image.open(io.BytesIO(save(_turned(kind))))
    assert img.size == (60, 90) and img.getexif().get(274, 1) == 1
    red, blue = img.convert("RGB").getpixel((30, 10)), img.convert("RGB").getpixel((30, 80))
    assert red[0] > 200 > red[2] and blue[2] > 200 > blue[0]


def _grey16():
    out = io.BytesIO()
    Image.new("I;16", (60, 90), 257 * 80).save(out, "PNG")
    return out.getvalue()


def test_sixteen_bit_grey_keeps_its_shade(save):
    assert abs(Image.open(io.BytesIO(save(_grey16()))).convert("L").getpixel((30, 45)) - 80) < 4


def test_sixteen_bit_grey_keeps_its_shade_on_import():
    from cps.library.native_writer import _to_jpeg
    assert abs(Image.open(io.BytesIO(_to_jpeg(_grey16()))).convert("L").getpixel((30, 45)) - 80) < 4


@pytest.mark.parametrize("error", [requests.exceptions.ChunkedEncodingError("the server hung up"),
                                   requests.exceptions.InvalidSchema("redirected to ftp://")])
def test_a_download_that_breaks_off_is_an_error_message(monkeypatch, error):
    def get(*args, **kwargs):
        raise error
    monkeypatch.setattr(helper, "_", lambda text, **kwargs: text)
    monkeypatch.setattr(helper, "cli_param", SimpleNamespace(allow_localhost=True))
    monkeypatch.setattr(helper.requests, "get", get)
    assert helper.save_cover_from_url("https://example.org/c.jpg", "b") == (False, "Error Downloading Cover")
