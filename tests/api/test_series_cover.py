# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Per-user choice of the cover that stands for a series (issue #753, PR #1381)."""

import pytest

from conftest import login, user_id

pytestmark = pytest.mark.unit


def _cover_book(client):
    items = client.get("/api/v1/browse/series").get_json()["items"]
    dune = next(i for i in items if i["name"] == "Dune")
    return dune["cover"]["book_id"] if dune["cover"] else None


def _choose(client, strategy):
    resp = client.patch("/api/v1/auth/me", json={"series_cover": strategy})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["profile"]["display"]["series_cover"] == strategy


@pytest.fixture
def series_state(api_app):
    """Lets a test change Dune's series indexes and admin's finished books, then restores them."""
    from cps import calibre_db, db, ub

    def set_index(book_id, value):
        calibre_db.session.query(db.Books).filter(db.Books.id == book_id).update({"series_index": value})
        calibre_db.session.commit()

    def finish(*book_ids):
        uid = user_id(ub, "admin")
        for book_id in book_ids:
            ub.session.add(ub.ReadBook(user_id=uid, book_id=book_id, read_status=ub.ReadBook.STATUS_FINISHED))
        ub.session.commit()

    yield set_index, finish
    set_index(1, 1.0)
    set_index(2, 2.0)
    ub.session.query(ub.ReadBook).filter(ub.ReadBook.user_id == user_id(ub, "admin")).delete()
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    settings = dict(admin.view_settings or {})
    settings.pop("series", None)
    admin.view_settings = settings
    ub.session.commit()


def test_default_is_last_in_series(admin_client, series_state):
    display = admin_client.get("/api/v1/auth/me/profile").get_json()["profile"]["display"]
    assert display["series_cover"] == "last"
    assert [o["key"] for o in display["series_cover_options"]][:2] == ["last", "first"]
    assert _cover_book(admin_client) == 2


def test_entry_carries_cover_urls(admin_client, series_state):
    _choose(admin_client, "first")
    dune = next(i for i in admin_client.get("/api/v1/browse/series").get_json()["items"] if i["name"] == "Dune")
    assert dune["cover"]["book_id"] == 1
    assert dune["cover"]["cover_url"].startswith("/cover/1/sm")
    assert "170w" in dune["cover"]["cover_srcset"]
    none = next(i for i in admin_client.get("/api/v1/browse/series").get_json()["items"] if i["id"] == -1)
    assert "cover" not in none


def test_first_unread_skips_finished_and_falls_back(admin_client, series_state):
    set_index, finish = series_state
    _choose(admin_client, "first_unread")
    assert _cover_book(admin_client) == 1
    finish(1)
    assert _cover_book(admin_client) == 2
    finish(2)
    assert _cover_book(admin_client) == 1  # everything finished: first in series


def test_whole_number_choices_skip_novellas_and_zero(admin_client, series_state):
    set_index, finish = series_state
    set_index(1, 0.5)
    _choose(admin_client, "first_whole")
    assert _cover_book(admin_client) == 2
    set_index(1, 1.0)
    set_index(2, 1.5)
    _choose(admin_client, "last_whole")
    assert _cover_book(admin_client) == 1
    _choose(admin_client, "first_unread_whole")
    finish(1)
    assert _cover_book(admin_client) == 1  # no unread whole number left: first whole number


def test_unknown_choice_rejected(admin_client, series_state):
    resp = admin_client.patch("/api/v1/auth/me", json={"series_cover": "random"})
    assert resp.status_code == 400


def test_reader_restrictions_apply(client, series_state):
    login(client, "reader")
    _choose(client, "first")
    assert _cover_book(client) == 1

