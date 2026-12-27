# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Unit tests for when CWA answers Kobo reading-services calls locally."""

import importlib.util
from pathlib import Path

import pytest


def _load_module():
    module_path = Path(__file__).resolve().parents[2] / "cps" / "kobo_reading_services.py"
    spec = importlib.util.spec_from_file_location("kobo_reading_services", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


krs = _load_module()

ANNOTATIONS = "/api/v3/content/0b8f3c2e-1111-2222-3333-444455556666/annotations"
READING_SERVICE_PATHS = [
    "/api/v3/content/checkforchanges",
    ANNOTATIONS,
    "/api/UserStorage/Metadata",
    "/api/internal/notebooks",
]


@pytest.mark.unit
class TestLocalResponseBody:
    def test_bodies_match_kobo_shapes(self):
        assert krs.local_response_body("/api/v3/content/checkforchanges") == []
        assert krs.local_response_body(ANNOTATIONS) == {"data": [], "totalResults": 0}
        assert krs.local_response_body("/api/UserStorage/Metadata") == {}
        assert krs.local_response_body("/api/internal/notebooks") == {"data": [], "totalResults": 0}

    @pytest.mark.parametrize("path", ["/", "/kobo/abc/v1/library/sync", "/api/other", "/opds"])
    def test_other_paths_are_not_reading_services(self, path):
        assert krs.local_response_body(path) is None


@pytest.mark.unit
class TestShouldAnswerLocally:
    @pytest.mark.parametrize("path", READING_SERVICE_PATHS)
    @pytest.mark.parametrize("method", ["GET", "PATCH", "POST"])
    @pytest.mark.parametrize("annotation_sync", [False, True])
    def test_never_stubbed_with_kobo_proxy(self, path, method, annotation_sync):
        # Regression: with Kobo Store proxying the stub swallowed annotation
        # PATCHes, so Hardcover annotation sync never ran and nothing reached Kobo.
        assert not krs.should_answer_locally(path, method, kobo_proxy=True,
                                             annotation_sync=annotation_sync)

    @pytest.mark.parametrize("path", READING_SERVICE_PATHS)
    def test_stubbed_in_fully_local_mode(self, path):
        assert krs.should_answer_locally(path, "GET", kobo_proxy=False, annotation_sync=False)

    def test_local_mode_annotation_change_reaches_hardcover_sync(self):
        assert not krs.should_answer_locally(ANNOTATIONS, "PATCH", kobo_proxy=False,
                                             annotation_sync=True)

    def test_local_mode_annotation_change_stubbed_without_hardcover(self):
        assert krs.should_answer_locally(ANNOTATIONS, "PATCH", kobo_proxy=False,
                                         annotation_sync=False)

    def test_local_mode_annotation_read_still_stubbed(self):
        assert krs.should_answer_locally(ANNOTATIONS, "GET", kobo_proxy=False,
                                         annotation_sync=True)

    @pytest.mark.parametrize("path", ["/", "/kobo/abc/v1/library/sync", "/opds"])
    def test_other_paths_fall_through(self, path):
        assert not krs.should_answer_locally(path, "GET", kobo_proxy=False, annotation_sync=False)
