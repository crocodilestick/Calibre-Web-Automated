# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Reading progress on /api/v1 book list rows, for the progress bar on covers."""

from datetime import datetime, timedelta, timezone

import pytest

from cps import ub
from conftest import user_id

pytestmark = pytest.mark.unit

NOW = datetime.now(timezone.utc)


def _clear_places():
    from cps.progress_syncing.models import KOSyncDocumentLink, KOSyncProgress
    ub.session.query(KOSyncProgress).delete()
    ub.session.query(KOSyncDocumentLink).delete()
    ub.session.query(ub.KoboBookmark).delete()
    ub.session.query(ub.KoboReadingState).delete()
    ub.session.commit()


@pytest.fixture
def places(api_app):
    # Other tests in the same process (the web reader's, KOSync's) leave places behind.
    _clear_places()
    yield
    _clear_places()


def _kobo(user, book_id, pct, when):
    state = ub.KoboReadingState(user_id=user, book_id=book_id)
    state.current_bookmark = ub.KoboBookmark(progress_percent=pct)
    ub.session.add(state)
    ub.session.commit()
    state.current_bookmark.last_modified = when  # onupdate would restamp it on the first flush
    ub.session.commit()


def _kosync(user, document, pct, when):
    from cps.progress_syncing.models import KOSyncProgress
    ub.session.add(KOSyncProgress(user_id=user, document=document, progress="/body/p[1]/text().0",
                                  percentage=pct, device="KOReader", device_id="dev-1", timestamp=when))
    ub.session.commit()


def _progress(client):
    resp = client.get("/api/v1/books?per_page=50")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {item["id"]: item["progress"] for item in resp.get_json()["items"]}


def test_no_place_means_no_progress(admin_client, places):
    assert all(v is None for v in _progress(admin_client).values())


def test_kobo_and_kosync_places_show_and_the_newer_wins(admin_client, places):
    from cps.progress_syncing.models import KOSyncDocumentLink
    admin = user_id(ub, "admin")
    _kobo(admin, 1, 42.25, NOW - timedelta(hours=1))
    _kosync(admin, "1", 61.0, NOW)                      # newer than the Kobo place
    _kobo(admin, 2, 80.0, NOW)
    _kosync(admin, "2", 12.0, NOW - timedelta(days=1))  # older than the Kobo place
    ub.session.add(KOSyncDocumentLink(document="f" * 32, book_id=3))
    ub.session.commit()
    _kosync(admin, "f" * 32, 33.3, NOW)                 # fingerprint linked by metadata

    progress = _progress(admin_client)
    assert progress[1] == 61.0
    assert progress[2] == 80.0
    assert progress[3] == 33.3
    assert progress[4] is None


def test_places_are_per_user(admin_client, places):
    _kobo(user_id(ub, "reader"), 1, 50.0, NOW)
    assert _progress(admin_client)[1] is None


def test_reading_progress_clamps_and_skips_empty(api_app, places):
    from cps.api.reading_progress import reading_progress
    admin = user_id(ub, "admin")
    _kobo(admin, 1, 140.0, NOW)
    assert reading_progress(admin, [1, 2]) == {1: 100.0}
    assert reading_progress(admin, []) == {}
    assert reading_progress(None, [1]) == {}


def test_book_page_carries_progress(admin_client, places):
    _kobo(user_id(ub, "admin"), 1, 42.25, NOW)
    assert admin_client.get("/api/v1/books/1").get_json()["progress"] == 42.2
    assert admin_client.get("/api/v1/books/2").get_json()["progress"] is None
