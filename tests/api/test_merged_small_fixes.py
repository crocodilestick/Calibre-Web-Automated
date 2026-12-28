# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Smaller fixes merged from the main repo.

#1539: books with the same publication date sort by series index.
#1557: KOSync progress timestamps are UTC whatever the server's time zone.
#1562: classic search is rate limited per address.
"""

import hashlib
import os
import sys
import time

import pytest

from conftest import login
from test_merged_delete_cleanup import _add_book, _delete

pytestmark = pytest.mark.unit


class TestPubdateTies:
    @pytest.mark.parametrize("sort", ["pubnew", "pubold"])
    def test_same_date_orders_by_series_index(self, client, sort):
        login(client, "admin")
        day = "1999-09-09 00:00:00+00:00"
        third = _add_book("Tie Three", series_index=3.0, pubdate=day)
        first = _add_book("Tie One", series_index=1.0, pubdate=day)
        second = _add_book("Tie Two", series_index=2.0, pubdate=day)
        try:
            body = client.get("/api/v1/books", query_string={"sort": sort, "per_page": 100}).get_json()
            ids = [b["id"] for b in body["items"] if b["id"] in (first, second, third)]
            assert ids == [first, second, third]
        finally:
            for book_id in (first, second, third):
                _delete(client, book_id)


@pytest.fixture
def kosync_on(api_app, monkeypatch):
    from cps import ub
    from cps.api import koreader
    from cps.progress_syncing import settings, web_reader
    from cps.progress_syncing.models import KOSyncProgress
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    for module in (koreader, kosync, web_reader, settings):
        monkeypatch.setattr(module, "is_koreader_sync_enabled", lambda: True)
    KOSyncProgress.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
    yield
    ub.session.rollback()
    ub.session.query(KOSyncProgress).delete()
    ub.session.commit()


@pytest.fixture
def far_time_zone():
    saved = os.environ.get("TZ")
    os.environ["TZ"] = "Pacific/Kiritimati"  # UTC+14: a local-time reading is 14 h off
    time.tzset()
    yield
    if saved is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = saved
    time.tzset()


def test_kosync_timestamp_is_utc(api_app, client, kosync_on, far_time_zone):
    from cps import ub
    from cps.progress_syncing.sync_password import add_sync_password
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    __, password = add_sync_password(reader.id, "Kobo")
    headers = {"x-auth-user": "reader", "x-auth-key": hashlib.md5(password.encode()).hexdigest(),
               "accept": "application/vnd.koreader.v1+json"}
    doc = "fedcba9876543210fedcba9876543210"
    body = {"document": doc, "progress": "/body/p[1]", "percentage": 0.5, "device": "Kobo", "device_id": "x"}
    device = api_app.test_client()
    assert device.put("/kosync/syncs/progress", json=body, headers=headers).status_code == 200
    got = device.get(f"/kosync/syncs/progress/{doc}", headers=headers).get_json()
    assert abs(got["timestamp"] - time.time()) < 300
