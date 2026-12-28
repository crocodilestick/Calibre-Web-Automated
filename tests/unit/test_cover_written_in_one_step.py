# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Covers and thumbnails never sit half-written where they are served from."""

import io
import os
from types import SimpleNamespace

import pytest

from cps import fs, helper
from cps.tasks import thumbnail

pytestmark = pytest.mark.unit


def test_the_old_file_stays_until_the_new_one_is_complete(tmp_path):
    target = tmp_path / "cover.jpg"
    target.write_bytes(b"old")
    os.chmod(target, 0o664)
    with fs.write_then_replace(str(target)) as tmp:
        assert tmp.endswith(".jpg")
        with open(tmp, "wb") as f:
            f.write(b"ne")
            f.flush()
            assert target.read_bytes() == b"old"
            f.write(b"w")
    assert target.read_bytes() == b"new"
    assert target.stat().st_mode & 0o777 == 0o664
    assert os.listdir(tmp_path) == ["cover.jpg"]


def test_a_failed_write_keeps_the_old_file_and_leaves_nothing_behind(tmp_path):
    target = tmp_path / "cover.jpg"
    target.write_bytes(b"old")
    with pytest.raises(OSError):
        with fs.write_then_replace(str(target)) as tmp:
            open(tmp, "wb").close()
            raise OSError("disk full")
    assert target.read_bytes() == b"old"
    assert os.listdir(tmp_path) == ["cover.jpg"]


@pytest.mark.skipif(not thumbnail.use_IM, reason="ImageMagick is not installed")
def test_a_thumbnail_appears_complete(tmp_path, monkeypatch):
    """Looks at the served path at the end of Wand's save, before the thumbnail is moved there."""
    from PIL import Image as PILImage

    book_dir = tmp_path / "library" / "book"
    book_dir.mkdir(parents=True)
    PILImage.new("RGB", (600, 900), (180, 40, 40)).save(book_dir / "cover.jpg")
    served = tmp_path / "thumb.webp"
    monkeypatch.setattr(thumbnail, "config", SimpleNamespace(
        config_use_google_drive=False, get_book_path=lambda: str(tmp_path / "library")))
    seen = []
    save = thumbnail.Image.save

    def watched(self, *args, **kwargs):
        save(self, *args, **kwargs)
        seen.append(served.exists())
    monkeypatch.setattr(thumbnail.Image, "save", watched)
    task = object.__new__(thumbnail.TaskGenerateCoverThumbnails)
    task.cache = SimpleNamespace(get_cache_file_path=lambda *a: str(served))
    task.generate_book_thumbnail(
        SimpleNamespace(path="book"), SimpleNamespace(resolution=2, filename="thumb.webp", format="webp"))
    assert seen == [False]
    with PILImage.open(served) as img:
        assert (img.format, img.height) == ("WEBP", 510)


def test_an_uploaded_cover_replaces_the_old_one(tmp_path):
    from werkzeug.datastructures import FileStorage

    (tmp_path / "cover.jpg").write_bytes(b"old")
    ok, message = helper.save_cover_from_filestorage(str(tmp_path), "cover.jpg", FileStorage(io.BytesIO(b"new")))
    assert ok, message
    assert (tmp_path / "cover.jpg").read_bytes() == b"new"
    assert os.listdir(tmp_path) == ["cover.jpg"]
