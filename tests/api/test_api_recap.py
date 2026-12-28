# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

""""Your year in books" recap (GET /api/v1/recap)."""

from datetime import date, datetime

import pytest

from cps import ub
from cps.api.recap import local_day, longest_streak, season_year, shape_recap
from conftest import login, user_id

pytestmark = pytest.mark.unit


# ------------------------------------------------------------------ shaping rules

def _book(book_id, finished, pages=None, authors=("A",), tags=(), series=None, published=None):
    return {"id": book_id, "title": f"Book {book_id}", "authors": list(authors), "tags": list(tags),
            "series": series, "series_index": 1.0 if series else None, "language": "eng",
            "pages": pages, "published": published, "finished": finished,
            "cover_url": None, "cover_srcset": None}


def test_longest_streak_finds_the_longest_run():
    days = [date(2026, 3, d) for d in (1, 2, 3, 10, 11, 12, 13, 13)] + [date(2026, 2, 28)]
    assert longest_streak(days) == (4, date(2026, 2, 28), date(2026, 3, 3))
    assert longest_streak([]) == (0, None, None)


def test_local_day_uses_the_readers_offset():
    # 23:30 UTC on 31 Dec is already 1 Jan in Berlin (getTimezoneOffset() == -60).
    assert local_day(datetime(2026, 12, 31, 23, 30), -60) == date(2027, 1, 1)
    assert local_day("2026-12-31 23:30:00", 300) == date(2026, 12, 31)
    assert local_day(None, 0) is None


def test_shape_counts_months_pages_and_tops():
    books = [
        _book(1, date(2026, 1, 5), pages=300, authors=["Herbert"], tags=["SF"], series="Dune", published=1965),
        _book(2, date(2026, 1, 20), pages=200, authors=["Herbert"], tags=["SF"], series="Dune", published=1969),
        _book(3, date(2026, 7, 1), authors=["Austen"], tags=["Classic"], published=1815),
    ]
    body = shape_recap(2026, books, [date(2026, 7, 2)] * 3, [date(2026, 7, 3)], 0)
    assert body["finished"]["count"] == 3
    assert body["finished"]["pages"] == 500 and body["finished"]["pages_known"] == 2
    assert body["months"][0] == 2 and body["months"][6] == 1
    assert body["pages_by_month"][0] == 500
    assert body["activity_months"][6] == 3
    assert body["busiest_month"] == 0
    assert body["top_authors"][0] == {"name": "Herbert", "count": 2}
    assert body["series"] == [{"name": "Dune", "count": 2}]
    assert body["longest"]["id"] == 1 and body["shortest"]["id"] == 2
    assert body["oldest"]["id"] == 3
    assert body["first"]["id"] == 1 and body["last"]["id"] == 3
    assert body["first"]["finished"] == "2026-01-05"
    # 1 Jul finish + 2 Jul activity + 3 Jul highlight make a three-day streak.
    assert body["streak"] == {"days": 3, "from": "2026-07-01", "to": "2026-07-03"}
    assert body["active_days"] == 5
    assert body["calendar"]["2026-07-02"] == 3 and body["calendar"]["2026-01-05"] == 1
    assert body["highlights"] == 1
    assert body["kobo_minutes"] is None
    assert "tags" not in body["finished"]["books"][0]


def test_shape_of_an_empty_year():
    body = shape_recap(2026, [], [], [], 0)
    assert body["finished"]["count"] == 0
    assert body["busiest_month"] is None and body["busiest_weekday"] is None
    assert body["first"] is None and body["longest"] is None
    assert body["streak"]["days"] == 0


# ------------------------------------------------------------------ endpoint

def _clear():
    ub.session.query(ub.ReadBook).delete()
    ub.session.commit()


@pytest.fixture
def reads(api_app):
    _clear()
    yield
    _clear()


def _read(user, book_id, when, status=ub.ReadBook.STATUS_FINISHED):
    row = ub.ReadBook(user_id=user, book_id=book_id, read_status=status)
    ub.session.add(row)
    ub.session.commit()
    row.last_modified = when  # onupdate restamps it on the first flush
    ub.session.commit()


def test_recap_lists_this_years_finished_books(admin_client, reads):
    admin = user_id(ub, "admin")
    _read(admin, 1, datetime(2026, 3, 4, 12))
    _read(admin, 3, datetime(2026, 8, 9, 12))
    _read(admin, 2, datetime(2025, 6, 1, 12))                           # last year
    _read(admin, 4, datetime(2026, 5, 1, 12), ub.ReadBook.STATUS_IN_PROGRESS)  # not finished
    resp = admin_client.get("/api/v1/recap?year=2026")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert [b["id"] for b in body["finished"]["books"]] == [1, 3]
    assert body["finished"]["books"][0]["authors"] == ["Frank Herbert"]
    assert body["months"][2] == 1 and body["months"][7] == 1
    assert 2025 in body["years"] and 2026 in body["years"]
    assert body["user"]["name"] == "admin"


def test_recap_respects_the_users_tag_filter(client, reads):
    reader = user_id(ub, "reader")
    _read(reader, 5, datetime(2026, 2, 1, 12))  # "Private"-tagged, hidden from reader
    _read(reader, 3, datetime(2026, 2, 2, 12))
    login(client, "reader")
    body = client.get("/api/v1/recap?year=2026").get_json()
    assert [b["id"] for b in body["finished"]["books"]] == [3]


def test_recap_is_per_user(client, reads):
    _read(user_id(ub, "admin"), 1, datetime(2026, 3, 4, 12))
    login(client, "reader")
    body = client.get("/api/v1/recap?year=2026").get_json()
    assert body["finished"]["count"] == 0


def test_recap_rejects_a_silly_year(admin_client):
    assert admin_client.get("/api/v1/recap?year=99").status_code == 400


def test_recap_needs_a_session(client):
    assert client.get("/api/v1/recap").status_code == 401


def test_opening_the_web_app_reader_counts_as_activity(admin_client, reads):
    year = datetime.now().year
    before = admin_client.get(f"/api/v1/recap?year={year}").get_json()["active_days"]
    assert admin_client.get("/api/v1/books/1/reader").status_code == 200
    body = admin_client.get(f"/api/v1/recap?year={year}").get_json()
    assert body["active_days"] >= max(before, 1)
    assert sum(body["activity_months"]) >= 1


def test_season_is_december_and_january():
    assert season_year(date(2026, 12, 1)) == 2026
    assert season_year(date(2027, 1, 31)) == 2026
    assert season_year(date(2026, 11, 30)) is None
    assert season_year(date(2026, 2, 1)) is None


def test_teaser_counts_visible_finished_books(client, reads, monkeypatch):
    import cps.api.recap as recap_module
    monkeypatch.setattr(recap_module, "season_year", lambda today: 2026)
    reader = user_id(ub, "reader")
    _read(reader, 5, datetime(2026, 2, 1, 12))  # hidden from reader
    _read(reader, 3, datetime(2026, 2, 2, 12))
    login(client, "reader")
    assert client.get("/api/v1/recap/teaser").get_json() == {"year": 2026, "count": 1}
    monkeypatch.setattr(recap_module, "season_year", lambda today: None)
    assert client.get("/api/v1/recap/teaser").get_json()["year"] is None


def test_new_years_eve_is_still_the_old_year(admin_client, reads, monkeypatch):
    """The browser sends its offset; at 20:00 in New York it is already January in UTC."""
    from cps.api import recap

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 1, 1, 0, tzinfo=tz)
    monkeypatch.setattr(recap, "datetime", Clock)
    years = [admin_client.get("/api/v1/recap?tz={}".format(tz)).get_json()["year"] for tz in (300, -300)]
    assert sorted(years) == [2026, 2027]


def test_opening_a_finished_book_in_koreader_keeps_its_day(api_app, reads):
    from cps.progress_syncing.protocols.kosync import update_book_read_status
    admin = user_id(ub, "admin")
    _read(admin, 1, datetime(2026, 3, 4, 12))
    with api_app.test_request_context():
        user = ub.session.query(ub.User).filter(ub.User.id == admin).one()
        update_book_read_status(user, 1, 1.0)
        ub.session.commit()
    row = ub.session.query(ub.ReadBook).filter_by(user_id=admin, book_id=1).one()
    assert row.last_modified.date().isoformat() == "2026-03-04"
