# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1 stats series for the stats page: daily counts per Machinery service (system tab),
API traffic per client by hour (api tab), change vs the previous period per activity event
type (activity tab). Rows are written in 2011, far from anything else the suite records."""

from datetime import date

import pytest

pytestmark = pytest.mark.unit

MARK = "series-test"


@pytest.fixture
def db(api_app):
    from cwa_db import CWA_DB
    db = CWA_DB()
    yield db
    for table, col in (("cwa_import", "filename"), ("cwa_conversions", "filename"),
                       ("epub_fixes", "filename"), ("cwa_enforcement", "book_title"),
                       ("cwa_user_activity", "item_title")):
        db.cur.execute("DELETE FROM {} WHERE {} LIKE ?".format(table, col), (MARK + "%",))
    db.con.commit()


@pytest.fixture
def machinery(db):
    rows = {
        "cwa_import": ["2011-03-01 09:00:00", "2011-03-01 23:59:00", "2011-03-03 10:00:00"],
        "cwa_conversions": ["2011-03-02 12:00:00"],
        "epub_fixes": ["2011-03-03 00:00:01", "2011-03-03 08:00:00", "2011-03-05 08:00:00"],
        "cwa_enforcement": ["2011-02-28 23:00:00"],  # day before the range
    }
    for ts in rows["cwa_import"]:
        db.cur.execute("INSERT INTO cwa_import(timestamp, filename, original_backed_up) VALUES (?, ?, 'True')",
                       (ts, MARK + ".epub"))
    for ts in rows["cwa_conversions"]:
        db.cur.execute("INSERT INTO cwa_conversions(timestamp, filename, original_format, end_format, "
                       "original_backed_up) VALUES (?, ?, 'MOBI', 'EPUB', 'True')", (ts, MARK + ".mobi"))
    for ts in rows["epub_fixes"]:
        db.cur.execute("INSERT INTO epub_fixes(timestamp, filename, manually_triggered, num_of_fixes_applied, "
                       "original_backed_up, file_path, fixes_applied) VALUES (?, ?, 'False', 1, 'True', '', '')",
                       (ts, MARK + ".epub"))
    for ts in rows["cwa_enforcement"]:
        db.cur.execute("INSERT INTO cwa_enforcement(timestamp, book_id, book_title, author, file_path, "
                       "trigger_type) VALUES (?, 1, ?, 'A', '', 'auto')", (ts, MARK))
    db.con.commit()
    return rows


def _activity(db, rows):
    db.cur.executemany(
        "INSERT INTO cwa_user_activity (user_id, user_name, event_type, item_title, timestamp) "
        "VALUES (?, ?, ?, ?, ?)", [(uid, "u{}".format(uid), ev, MARK, ts) for uid, ev, ts in rows])
    db.con.commit()


class TestServiceDaily:
    def test_system_tab_counts_each_day(self, admin_client, machinery):
        resp = admin_client.get("/api/v1/cwa/stats/system?start_date=2011-03-01&end_date=2011-03-05")
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["tab"] == "system" and body["start_date"] == "2011-03-01"
        daily = body["service_daily"]
        assert daily["days"] == ["2011-03-0{}".format(d) for d in range(1, 6)]
        services = {s["service"]: s for s in daily["services"]}
        assert [s["service"] for s in daily["services"]] == ["imports", "conversions", "enforcement", "epub_fixes"]
        assert services["imports"] == {"service": "imports", "label": "Imports", "total": 3,
                                       "counts": [2, 0, 1, 0, 0]}
        assert services["conversions"]["counts"] == [0, 1, 0, 0, 0]
        assert services["epub_fixes"]["counts"] == [0, 0, 2, 0, 1]
        assert services["enforcement"]["counts"] == [0] * 5 and services["enforcement"]["total"] == 0

    def test_listed_as_dashboard_tab(self, admin_client):
        assert "system" in admin_client.get("/api/v1/cwa/stats").get_json()["tabs"]
        for query in ("", "?days=7", "?days=all"):
            resp = admin_client.get("/api/v1/cwa/stats/system" + query)
            assert resp.status_code == 200, query
            daily = resp.get_json()["service_daily"]
            assert all(len(s["counts"]) == len(daily["days"]) for s in daily["services"])
        assert len(admin_client.get("/api/v1/cwa/stats/system?days=7").get_json()["service_daily"]["days"]) == 7
        assert admin_client.get("/api/v1/cwa/stats/system?days=0").status_code == 400
        assert admin_client.get("/api/v1/cwa/stats/system.csv").status_code == 404

    def test_days_end_today_and_all_starts_at_first_row(self, db, machinery):
        today = date(2011, 3, 4)
        daily = db.get_service_daily_counts(days=3, today=today)
        assert daily["days"] == ["2011-03-02", "2011-03-03", "2011-03-04"]
        assert {s["service"]: s["counts"] for s in daily["services"]}["epub_fixes"] == [0, 2, 0]
        everything = db.get_service_daily_counts(today=today)
        assert everything["days"][0] <= "2011-02-28"
        assert everything["days"][-1] == "2011-03-04"


class TestApiClientHourly:
    def test_split_matches_usage_breakdown(self, admin_client, db):
        _activity(db, [(1, "KOBO_SYNC", "2011-03-02 02:10:00"), (1, "KOBO_SYNC", "2011-03-02 02:50:00"),
                       (1, "KOBO_SYNC", "2011-03-03 22:00:00"), (2, "OPDS_ACCESS", "2011-03-02 21:00:00"),
                       (2, "DOWNLOAD", "2011-03-02 21:30:00"), (2, "READ", "2011-03-04 08:00:00"),
                       (2, "EMAIL", "2011-03-04 08:05:00"), (2, "KOBO_SYNC", "2011-04-01 02:00:00")])
        body = admin_client.get("/api/v1/cwa/stats/api?start_date=2011-03-01&end_date=2011-03-31").get_json()
        split = body["client_hourly"]
        assert split["hours"] == list(range(24))
        clients = {c["client"]: c for c in split["clients"]}
        assert [c["client"] for c in split["clients"]][:2] == ["Kobo Sync", "Web UI"]
        assert clients["Kobo Sync"]["total"] == 3
        assert clients["Kobo Sync"]["counts"][2] == 2 and clients["Kobo Sync"]["counts"][22] == 1
        assert clients["Web UI"]["counts"][21] == 1 and clients["Web UI"]["counts"][8] == 1
        assert clients["OPDS Feed"]["counts"][21] == 1 and clients["Email Delivery"]["total"] == 1
        assert all(len(c["counts"]) == 24 for c in split["clients"])
        assert {name: n for name, n in body["usage_breakdown"]} == {k: c["total"] for k, c in clients.items()}

    def test_user_filter(self, admin_client, db):
        _activity(db, [(1, "KOBO_SYNC", "2011-03-02 02:10:00"), (2, "OPDS_ACCESS", "2011-03-02 21:00:00")])
        body = admin_client.get("/api/v1/cwa/stats/api?start_date=2011-03-01&end_date=2011-03-31&user_id=2")
        clients = body.get_json()["client_hourly"]["clients"]
        assert [(c["client"], c["total"]) for c in clients] == [("OPDS Feed", 1)]


class TestEventChanges:
    def test_previous_period_of_equal_length(self, admin_client, db):
        # Range 2011-03-11..2011-03-20 (10 days); previous period 2011-03-01..2011-03-10.
        _activity(db, [(1, "READ", "2011-03-11 00:00:00"), (1, "READ", "2011-03-20 23:59:00"),
                       (1, "READ", "2011-03-15 12:00:00"), (1, "READ", "2011-03-05 12:00:00"),
                       (1, "LOGIN", "2011-03-01 00:00:00"), (1, "LOGIN", "2011-03-10 23:00:00"),
                       (1, "DOWNLOAD", "2011-03-12 10:00:00"), (1, "SEARCH", "2011-02-28 10:00:00"),
                       (1, "SEARCH", "2011-03-21 10:00:00")])
        body = admin_client.get("/api/v1/cwa/stats/activity?start_date=2011-03-11&end_date=2011-03-20").get_json()
        changes = body["event_changes"]
        assert changes["current"] == {"start": "2011-03-11", "end": "2011-03-20"}
        assert changes["previous"] == {"start": "2011-03-01", "end": "2011-03-10"}
        events = {e["event_type"]: e for e in changes["events"]}
        assert events["READ"] == {"event_type": "READ", "current": 3, "previous": 1, "change": 2,
                                  "change_pct": 200.0}
        assert events["LOGIN"] == {"event_type": "LOGIN", "current": 0, "previous": 2, "change": -2,
                                   "change_pct": -100.0}
        assert events["DOWNLOAD"]["change_pct"] is None and events["DOWNLOAD"]["change"] == 1
        assert "SEARCH" not in events
        assert changes["events"][0]["event_type"] == "READ"

    def test_default_is_this_month_against_last(self, admin_client, db):
        db.cur.executemany(
            "INSERT INTO cwa_user_activity (user_id, user_name, event_type, item_title, timestamp) "
            "VALUES (1, 'u1', 'OPDS_ACCESS', ?, datetime('now', ?))",
            [(MARK, "-1 days"), (MARK, "-2 days"), (MARK, "-40 days"), (MARK, "-70 days")])
        db.con.commit()
        changes = admin_client.get("/api/v1/cwa/stats/activity").get_json()["event_changes"]
        opds = {e["event_type"]: e for e in changes["events"]}["OPDS_ACCESS"]
        assert opds["current"] >= 2 and opds["previous"] >= 1
        first = date.fromisoformat(changes["current"]["start"])
        last = date.fromisoformat(changes["current"]["end"])
        prev_first = date.fromisoformat(changes["previous"]["start"])
        prev_last = date.fromisoformat(changes["previous"]["end"])
        assert (last - first).days == 30 and (first - prev_last).days == 1 and (first - prev_first).days == 30

    def test_user_filter(self, admin_client, db):
        _activity(db, [(1, "READ", "2011-03-15 12:00:00"), (2, "READ", "2011-03-15 12:00:00"),
                       (2, "READ", "2011-03-05 12:00:00")])
        body = admin_client.get("/api/v1/cwa/stats/activity?start_date=2011-03-11&end_date=2011-03-20&user_id=2")
        events = {e["event_type"]: e for e in body.get_json()["event_changes"]["events"]}
        assert events["READ"]["current"] == 1 and events["READ"]["previous"] == 1
        assert events["READ"]["change_pct"] == 0.0


def test_all_time_reaches_back_all_the_way(admin_client, db):
    _activity(db, [(1, "READ", "2011-03-01 10:00:00")])
    db.cur.execute("UPDATE cwa_user_activity SET extra_data = 'not json' WHERE item_title = ?", (MARK,))
    db.con.commit()
    everything, month = (str(admin_client.get("/api/v1/cwa/stats/activity?days=" + days).get_json())
                         for days in ("all", "30"))
    assert "2011-" in everything and "2011-" not in month


def test_unknown_users_with_none_of_them_shows_nobody(admin_client, db):
    db.cur.execute("SELECT COUNT(*) FROM cwa_user_activity WHERE user_name IS NULL AND user_id IS NOT NULL")
    if db.cur.fetchone()[0]:
        pytest.skip("another test left nameless activity")
    _activity(db, [(1, "READ", "2011-03-01 10:00:00")])
    db.con.commit()
    q = "?start_date=2011-03-01&end_date=2011-03-02&user_id={}"
    seen = [admin_client.get("/api/v1/cwa/stats/activity" + q.format(uid)).get_json()["dashboard"]["event_breakdown"]
            for uid in (1, -1)]
    assert seen[0] and not seen[1]


@pytest.mark.parametrize("days", ["0", "-1", "99999999999", "x"])
def test_silly_numbers_of_days(admin_client, days):
    assert admin_client.get("/api/v1/cwa/stats/activity?days=" + days).status_code == 400
