# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Cover thumbnails from the request to the files on disk, through the real task thread. Only
the drawing is left out: the CI runners have no ImageMagick."""

import os
import time

import pytest

from cps import config, constants, fs, helper, ub
from cps.tasks import thumbnail

DUNE = 1        # the one book of the test library that has a cover


@pytest.fixture
def cover(api_app, monkeypatch):
    monkeypatch.setattr(helper, "_pending_thumbnail_books", {})
    monkeypatch.setattr(helper, "use_IM", True)
    monkeypatch.setattr(thumbnail, "use_IM", True)
    monkeypatch.setattr(thumbnail.TaskGenerateCoverThumbnails, "generate_book_thumbnail", _draw)
    folder = os.path.join(config.config_calibre_dir, "Frank Herbert", "Dune (1)")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "cover.jpg")
    with open(path, "wb") as file:
        file.write(b"cover")
    _forget_thumbnails()
    yield path
    _forget_thumbnails()
    os.remove(path)


def _draw(task, book, row):
    with open(task.cache.get_cache_file_path(row.filename, constants.CACHE_TYPE_THUMBNAILS), "wb") as file:
        file.write(b"thumbnail")


def _forget_thumbnails():
    session = ub.get_new_session_instance()
    for thumbnail in session.query(ub.Thumbnail).filter(ub.Thumbnail.entity_id == DUNE):
        fs.FileSystem().delete_cache_file(thumbnail.filename, constants.CACHE_TYPE_THUMBNAILS)
        session.delete(thumbnail)
    session.commit()
    session.remove()


def _made():
    session = ub.get_new_session_instance()
    names = [t.filename for t in session.query(ub.Thumbnail).filter(ub.Thumbnail.entity_id == DUNE)]
    session.remove()
    return [n for n in names if fs.FileSystem().get_cache_file_exists(n, constants.CACHE_TYPE_THUMBNAILS)]


def _wait_until_made():
    """Three sizes, each as webp and jpg; the mark goes when the task ends."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and (len(_made()) < 6 or helper._pending_thumbnail_books):
        time.sleep(0.05)
    assert len(_made()) == 6
    assert helper._pending_thumbnail_books == {}


def test_asking_for_a_cover_makes_its_thumbnails(admin_client, cover):
    assert admin_client.get(f"/cover/{DUNE}/sm").status_code == 200
    _wait_until_made()
    assert admin_client.get(f"/cover/{DUNE}/sm").mimetype == "image/webp"


def test_a_changed_cover_makes_its_thumbnails(api_app, cover, monkeypatch):
    monkeypatch.setattr(helper, "current_user", type("User", (), {"name": "admin"}))
    helper.trigger_thumbnail_generation_for_book(DUNE)
    _wait_until_made()


@pytest.mark.parametrize("queue", [helper.add_book_to_thumbnail_cache, helper.replace_cover_thumbnail_cache])
def test_a_new_or_edited_book_gets_its_thumbnails(api_app, cover, queue):
    queue(DUNE)
    _wait_until_made()


def test_a_request_whose_task_cannot_be_built_can_be_repeated(admin_client, cover, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no")
    with monkeypatch.context() as patch:
        patch.setattr(thumbnail, "TaskGenerateCoverThumbnails", broken)
        assert admin_client.get(f"/cover/{DUNE}/sm").status_code == 200
    assert helper._pending_thumbnail_books == {}
    admin_client.get(f"/cover/{DUNE}/sm")
    _wait_until_made()


@pytest.fixture
def jpg_not_made_yet(cover):
    """The moment between a size's webp and its jpg."""
    session = ub.get_new_session_instance()
    row = ub.Thumbnail(type=constants.THUMBNAIL_TYPE_COVER, entity_id=DUNE, format="webp",
                       resolution=constants.COVER_THUMBNAIL_MEDIUM)
    session.add(row)
    session.commit()
    _draw(type("Task", (), {"cache": fs.FileSystem()}), None, row)
    session.remove()


def test_ereaders_never_get_webp(admin_client, jpg_not_made_yet, monkeypatch):
    monkeypatch.setattr(helper, "use_IM", False)
    from cps import calibre_db
    with admin_client.application.test_request_context("/opds/cover/1"):
        response = helper.get_book_cover_internal(calibre_db.get_book(DUNE), constants.COVER_THUMBNAIL_MEDIUM)
        response.direct_passthrough = False
        assert (response.mimetype, response.data) == ("image/jpeg", b"cover")
    with admin_client.application.test_request_context("/cover/1/md"):
        response = helper.get_book_cover_internal(calibre_db.get_book(DUNE), constants.COVER_THUMBNAIL_MEDIUM)
        assert response.mimetype == "image/webp"
        response.close()


def test_a_cover_replaced_while_its_thumbnail_was_made_is_read_again(cover, monkeypatch):
    monkeypatch.undo()
    read = []

    class Image:
        def __init__(self, filename):
            with open(filename, "rb") as file:
                self.data = file.read()
            if not read:        # another web worker saves a new cover
                with open(filename, "wb") as file:
                    file.write(b"new cover")
                os.utime(filename, ns=(1, 1))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    task = object.__new__(thumbnail.TaskGenerateCoverThumbnails)
    monkeypatch.setattr(thumbnail, "Image", Image, raising=False)
    monkeypatch.setattr(task, "_save_thumbnail", lambda img, row: read.append(img.data), raising=False)
    task.generate_book_thumbnail(type("Book", (), {"path": "Frank Herbert/Dune (1)"}), object())
    assert read == [b"cover", b"new cover"]
