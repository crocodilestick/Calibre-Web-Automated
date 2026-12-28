# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import pytest


@pytest.fixture
def koreader_sync_on(cwa_api_client):
    """KOReader sync is off on a new install, and every /kosync route then answers 503."""
    token = cwa_api_client.get("/api/v1/auth/csrf").json()["csrf_token"]
    answer = cwa_api_client.request("PATCH", "/api/v1/cwa/settings", headers={"X-CSRFToken": token},
                                    json={"koreader_sync_enabled": True})
    assert answer.status_code == 200, answer.text
