# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""save_cover_from_url follows redirects hop by hop, each through advocate (#1699)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from cps import helper

pytestmark = pytest.mark.unit


class _Resp:
    def __init__(self, status, location=None, body=b""):
        self.status_code = status
        self.headers = {"location": location} if location else {"content-length": str(len(body))}
        self.is_redirect = location is not None
        self._body = body
        self.closed = False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=8192):
        yield self._body

    def close(self):
        self.closed = True


@pytest.fixture
def advocate_get():
    calls = []
    with patch.object(helper, "use_advocate", True), \
         patch.object(helper, "cli_param", SimpleNamespace(allow_localhost=False)), \
         patch.object(helper, "_get_cover_download_limit", return_value=(1024 * 1024, 1)), \
         patch.object(helper, "save_cover", return_value=(True, None)) as save, \
         patch.object(helper.cw_advocate, "get") as get:
        yield get, save, calls


def test_relative_and_absolute_redirects_are_followed(advocate_get):
    get, save, _ = advocate_get
    get.side_effect = [
        _Resp(302, "https://cdn.example.org/c/1.jpg"),
        _Resp(301, "/c/1-large.jpg"),
        _Resp(200, body=b"img"),
    ]
    assert helper.save_cover_from_url("https://www.example.org/cover", "/tmp/book") == (True, None)
    urls = [c.args[0] for c in get.call_args_list]
    assert urls == [
        "https://www.example.org/cover",
        "https://cdn.example.org/c/1.jpg",
        "https://cdn.example.org/c/1-large.jpg",
    ]
    assert all(c.kwargs["allow_redirects"] is False for c in get.call_args_list)
    assert save.call_args.args[0]._content == b"img"


def test_redirect_loop_gives_up(advocate_get):
    get, save, _ = advocate_get
    get.side_effect = lambda *a, **k: _Resp(302, "https://example.org/again")
    ok, message = helper.save_cover_from_url("https://example.org/start", "/tmp/book")
    assert ok is False and message
    assert get.call_count == 6
    save.assert_not_called()


@pytest.mark.parametrize("flag, saved", [("true", False), ("false", True)])
def test_a_placeholder_is_no_cover(advocate_get, flag, saved):
    """IBDb's covers: "Book cover not available" arrives as a normal picture with this header."""
    get, save, _ = advocate_get
    answer = _Resp(200, body=b"img")
    answer.headers["x-image-not-found"] = flag
    get.side_effect = [answer]
    ok, message = helper.save_cover_from_url("https://images.example.org/1.jpg", "/tmp/book")
    assert ok is saved and save.called is saved
    assert isinstance(message, helper.NoCover) is not saved
