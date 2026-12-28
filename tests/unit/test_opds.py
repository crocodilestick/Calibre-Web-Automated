# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Unit tests for cps/opds.py

Tests cover the OPDS cover-image route contract:
- feed_get_cover() must request a cacheable (non-original) thumbnail
  resolution. feed.xml/json.txt reuse this single route for every book's
  "image" and "image/thumbnail" rel on every catalog page, so if it ever
  regresses to requesting no resolution (or COVER_THUMBNAIL_ORIGINAL, which
  is falsy), get_book_cover_internal()'s `if resolution:` check silently
  skips the thumbnail cache/on-demand generation and every OPDS cover
  request falls back to reading the raw cover.jpg from disk every time.

- feed_get_cover() does not require HTTP Basic Auth so OPDS reader apps that
  omit the Authorization header on cover image fetches can still display covers
  (visibility/private-library filtering is still enforced inside
  get_book_cover() via calibre_db.get_filtered_book()).
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from cps import constants, helper
from cps.opds import feed_get_cover


class TestFeedGetCover:
    """Test that OPDS cover requests use a cacheable resolution and allow unauthenticated fetches"""

    @patch('cps.opds.get_book_cover')
    def test_requests_medium_resolution(self, mock_get_book_cover):
        """feed_get_cover must pass COVER_THUMBNAIL_MEDIUM through to
        get_book_cover so the request actually reaches the thumbnail
        cache/on-demand generation path instead of always serving the
        uncached original file."""
        mock_get_book_cover.return_value = "sentinel-response"

        result = feed_get_cover("42")

        mock_get_book_cover.assert_called_once_with("42", constants.COVER_THUMBNAIL_MEDIUM)
        assert result == "sentinel-response"

    @patch('cps.opds.get_book_cover')
    def test_resolution_argument_is_truthy(self, mock_get_book_cover):
        """Regression guard: COVER_THUMBNAIL_ORIGINAL is 0, which is falsy
        and is silently treated as "no resolution requested" by
        get_book_cover_internal()'s `if resolution:` check. Whatever
        resolution feed_get_cover passes must stay nonzero, or OPDS covers
        silently go back to being served uncached on every request."""
        feed_get_cover("1")

        called_resolution = mock_get_book_cover.call_args.args[1]
        assert called_resolution, "resolution passed to get_book_cover must be truthy"
        assert called_resolution != constants.COVER_THUMBNAIL_ORIGINAL

    def test_does_not_require_basic_auth(self):
        """Regression guard: feed_get_cover must not be wrapped with
        @requires_basic_auth_if_no_ano so OPDS clients that omit Basic Auth on
        cover image requests do not receive HTTP 401."""
        assert not hasattr(feed_get_cover, "__wrapped__")


class TestOpdsCoverFormat:
    """feed.xml advertises every cover as type="image/jpeg", so OPDS cover
    requests must get the jpg thumbnail even when a webp one is cached
    (many e-ink OPDS clients can't decode WebP)."""

    @staticmethod
    def _serve(path):
        book = SimpleNamespace(id=1, has_cover=True)
        thumbs = {fmt: SimpleNamespace(filename=f"1.{fmt}") for fmt in ("webp", "jpg")}
        with patch.object(helper, "get_book_cover_thumbnail_by_format",
                          side_effect=lambda b, r, fmt: thumbs[fmt]), \
                patch.object(helper.fs, "FileSystem") as mock_fs, \
                patch.object(helper, "send_from_directory",
                             side_effect=lambda d, name: name), \
                patch.object(helper, "use_IM", False), \
                patch.object(helper, "has_request_context", lambda: True), \
                patch.object(helper, "request", SimpleNamespace(path=path)):
            mock_fs.return_value.get_cache_file_exists.return_value = True
            mock_fs.return_value.get_cache_file_dir.return_value = "/cache"
            return helper.get_book_cover_internal(book, constants.COVER_THUMBNAIL_MEDIUM)

    @pytest.mark.parametrize("path", ["/opds/cover/1", "/opds/cover_240_240/1", "/opds/thumb_240_240/1"])
    def test_opds_requests_get_jpg(self, path):
        assert self._serve(path) == "1.jpg"

    def test_kobo_requests_get_jpg(self):
        assert self._serve("/kobo/abc/v1/library/1/thumbnail/1/1/false/image.jpg") == "1.jpg"

    def test_web_requests_still_get_webp(self):
        assert self._serve("/cover/1/md") == "1.webp"


# ============================================================================
# Test Markers
# ============================================================================

# Mark all tests in this module as unit tests
pytestmark = pytest.mark.unit
