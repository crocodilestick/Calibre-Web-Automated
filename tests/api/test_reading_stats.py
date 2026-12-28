# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Reading sessions from every source, and the "My reading" numbers made from them."""

import base64
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from conftest import login

pytestmark = pytest.mark.unit

DAV = "/kosync/statistics"
FILE = DAV + "/KOReader/statistics.sqlite3"
T0 = int(datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc).timestamp())


def basic(name="reader", password="secret123"):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


@pytest.fixture(autouse=True)
def clean(api_app, monkeypatch, tmp_path):
    from cps import ub
    from cps.progress_syncing import koreader_statistics, login_pacing, sessions
    from cps.progress_syncing.models import ReadingSession
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    monkeypatch.setattr(kosync, "is_koreader_sync_enabled", lambda: True)
    # The folder of the statistics files is otherwise the same for every worker of a parallel run.
    monkeypatch.setattr(koreader_statistics.constants, "CONFIG_DIR", str(tmp_path))

    def wipe():
        login_pacing.reset()
        ub.session.rollback()
        sessions.ensure_table()
        ub.session.query(ReadingSession).delete()
        ub.session.commit()
        for user in ub.session.query(ub.User):
            koreader_statistics.forget_user(user.id)
    wipe()
    yield
    wipe()


def user_id(name="reader"):
    from cps import ub
    return ub.session.query(ub.User.id).filter(ub.User.name == name).scalar()


def rows(name="reader"):
    from cps import ub
    from cps.progress_syncing.models import ReadingSession
    ub.session.expire_all()
    return (ub.session.query(ReadingSession).filter(ReadingSession.user_id == user_id(name))
            .order_by(ReadingSession.started).all())


def statistics(path, books, wal=False):
    """A database as KOReader makes it. books: [(title, authors, md5, [(page, start, seconds, total)])]"""
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE book (id integer PRIMARY KEY autoincrement, title text, authors text, notes integer, "
                "last_open integer, highlights integer, pages integer, series text, language text, md5 text, "
                "total_read_time integer, total_read_pages integer)")
    con.execute("CREATE TABLE page_stat_data (id_book integer, page integer NOT NULL DEFAULT 0, start_time integer "
                "NOT NULL DEFAULT 0, duration integer NOT NULL DEFAULT 0, total_pages integer NOT NULL DEFAULT 0, "
                "UNIQUE (id_book, page, start_time), FOREIGN KEY(id_book) REFERENCES book(id))")
    for title, authors, md5, pages in books:
        book = con.execute("INSERT INTO book (title, authors, md5) VALUES (?, ?, ?)", (title, authors, md5)).lastrowid
        con.executemany("INSERT INTO page_stat_data VALUES (?, ?, ?, ?, ?)", [(book, *p) for p in pages])
    con.commit()
    con.close()
    data = bytearray(open(path, "rb").read())
    if wal:
        data[18] = data[19] = 2  # KOReader's database stays marked as WAL
    return bytes(data)


def turns(start, count, seconds=60, first=1, total=300):
    return [(first + i, start + i * seconds, seconds, total) for i in range(count)]


class TestKoreaderStatistics:
    DUNE = ("Dune", "Frank Herbert", "a" * 32)

    def test_first_sync_then_a_longer_one(self, client, tmp_path):
        path = str(tmp_path / "s.sqlite3")
        assert client.get(FILE, headers=basic()).status_code == 404
        sent = statistics(path, [(*self.DUNE, turns(T0, 20) + turns(T0 + 7200, 10, first=21))], wal=True)
        assert client.put(FILE, data=sent, headers=basic()).status_code == 201
        first, second = rows()
        assert (first.book_id, first.seconds, second.seconds) == (1, 1200, 600)  # matched by title and author
        assert first.started == datetime(2026, 12, 1, 20, 0) and first.source == "koreader"
        assert second.end_percent == 10

        back = client.get(FILE, headers=basic())
        assert back.data == sent and back.headers["ETag"].startswith('"')
        more = statistics(path, [(*self.DUNE, turns(T0, 20) + turns(T0 + 7200, 25, first=21))])
        headers = {**basic(), "If-Match": back.headers["ETag"]}
        assert client.put(FILE, data=more, headers=headers).status_code == 204
        assert [r.seconds for r in rows()] == [1200, 1500]
        # The same file again changes nothing, and one that lost its books takes nothing away.
        assert client.put(FILE, data=more, headers=basic()).status_code == 204
        assert client.put(FILE, data=statistics(path, []), headers=basic()).status_code == 204
        assert [r.seconds for r in rows()] == [1200, 1500]

    def test_etag_rules(self, client, tmp_path):
        data = statistics(str(tmp_path / "s.sqlite3"), [(*self.DUNE, turns(T0, 5))])
        client.put(FILE, data=data, headers=basic())
        tag = client.get(FILE, headers=basic()).headers["ETag"]
        assert client.put(FILE, data=data, headers={**basic(), "If-Match": '"old"'}).status_code == 412
        # A proxy that compresses may weaken the tag; older KOReader versions would then loop for ever.
        for seen in ("W/" + tag, tag[:-1] + '-gzip"'):
            assert client.put(FILE, data=data, headers={**basic(), "If-Match": seen}).status_code == 204

    def test_each_device_has_its_own_file_and_history_counts_once(self, client, tmp_path):
        from cps.progress_syncing import koreader_statistics, sync_password
        uid = user_id()
        kobo, kobo_pw = sync_password.add_sync_password(uid, "Kobo")
        phone, phone_pw = sync_password.add_sync_password(uid, "Phone")
        kobo_id, phone_id = kobo.id, phone.id
        try:
            path = str(tmp_path / "s.sqlite3")
            history = turns(T0, 10)
            client.put(FILE, data=statistics(path, [(*self.DUNE, history)]), headers=basic(password=kobo_pw))
            assert client.get(FILE, headers=basic(password=phone_pw)).status_code == 404
            both = history + turns(T0 + 86400, 5, first=11)
            client.put(FILE, data=statistics(path, [(*self.DUNE, both)]), headers=basic(password=phone_pw))
            assert [r.seconds for r in rows()] == [600, 300]
            assert {u["password_id"] for u in koreader_statistics.last_uploads(uid)} == {kobo_id, phone_id}
            assert client.get("/api/v1/koreader/statistics").status_code == 401
            login(client, "reader")
            shown = client.get("/api/v1/koreader/statistics").get_json()
            assert shown["server_url"].endswith(DAV) and len(shown["uploads"]) == 2
        finally:
            sync_password.delete_sync_password(uid)
        assert koreader_statistics.last_uploads(uid) == []
        assert len(rows()) == 2  # the reading stays

    def test_the_plugin_sends_the_file_with_the_progress_sync_account(self, client, tmp_path):
        """cwatimes.lua: no WebDAV, no If-Match, the username and MD5 key KOReader has already."""
        import hashlib
        from cps.progress_syncing import koreader_statistics, sync_password
        uid = user_id()
        kobo, password = sync_password.add_sync_password(uid, "Kobo")
        kobo_id = kobo.id
        headers = {"x-auth-user": "reader", "x-auth-key": hashlib.md5(password.encode()).hexdigest()}
        try:
            path = str(tmp_path / "s.sqlite3")
            assert client.put(FILE, data=statistics(path, [(*self.DUNE, turns(T0, 10))]), headers=headers).status_code == 201
            assert client.put(FILE, data=statistics(path, [(*self.DUNE, turns(T0, 15))]), headers=headers).status_code == 204
            assert [r.seconds for r in rows()] == [900]
            assert [u["password_id"] for u in koreader_statistics.last_uploads(uid)] == [kobo_id]
            assert client.put(FILE, data=b"x", headers={**headers, "x-auth-key": "0" * 32}).status_code == 401
        finally:
            sync_password.delete_sync_password(uid)

    def test_moved_history_counts_once(self, client, tmp_path):
        """Sessions brought over from another server, before and after KOReader sends its own."""
        from cps.progress_syncing.sessions import record
        def at(seconds):
            return datetime.fromtimestamp(T0 + seconds, timezone.utc).replace(tzinfo=None)
        uid, path, day = user_id(), str(tmp_path / "s.sqlite3"), 86400
        send = lambda *pages: client.put(FILE, data=statistics(path, [(*self.DUNE, sum(pages, []))]), headers=basic())
        send(turns(T0, 10))
        dune = rows()[0].book_id
        # Already sent by the device, with other edges; a second one it doesn't know; one of another book.
        assert not record(uid, dune, "koreader", "bookorbit:1", at(60), 500, ended=at(700))
        assert record(uid, dune, "koreader", "bookorbit:2", at(day - 30), 580, ended=at(day + 550))
        assert record(uid, dune, "koreader", "bookorbit:a-b", at(9 * day), 300)
        assert record(uid, 4, "koreader", "bookorbit:4", at(day), 300)
        for _ in range(2):  # the second time nothing changes
            assert send(turns(T0, 10), turns(T0 + day, 10)).status_code in (201, 204)
            assert {r.key for r in rows() if "bookorbit" in r.key} == {"bookorbit:a-b", "bookorbit:4"}
            assert sorted(r.seconds for r in rows()) == [300, 300, 600, 600]
        assert not record(uid, dune, "koreader", "bookorbit:2", at(day - 30), 580, ended=at(day + 550))

    def test_folder_listing_as_koreader_reads_it(self, client, tmp_path):
        import re
        top = client.open(DAV, method="PROPFIND", headers={**basic(), "Depth": "1"})
        assert top.status_code == 207
        items = re.findall(r"<[^>]*response[^>]*>(.*?)</[^>]*response>", top.text)
        assert [re.search(r"<[^>]*href[^>]*>(.*)</[^>]*href>", i)[1] for i in items] == [DAV + "/", DAV + "/KOReader/"]
        assert all(re.search(r"<[^>]*collection[^<]*/>", i) for i in items)
        client.put(FILE, data=statistics(str(tmp_path / "s"), [(*self.DUNE, turns(T0, 5))]), headers=basic())
        inside = client.open(DAV + "/KOReader/", method="PROPFIND", headers=basic()).text
        assert re.search(r"statistics\.sqlite3</D:href>.*<D:resourcetype/><D:getcontentlength>\d+<", inside)
        assert client.open(DAV, method="OPTIONS", headers=basic()).headers["DAV"] == "1"

    def test_refuses_strangers_and_other_files(self, client, tmp_path, monkeypatch):
        from cps.progress_syncing import koreader_statistics
        for method, url in (("PROPFIND", DAV), ("GET", FILE), ("PUT", FILE)):
            answer = client.open(url, method=method)
            assert answer.status_code == 401 and "Basic" in answer.headers["WWW-Authenticate"]
        assert client.put(FILE, data=b"not a database", headers=basic()).status_code == 422
        other = sqlite3.connect(tmp_path / "o.db")
        other.execute("CREATE TABLE x (y)")
        other.execute("CREATE VIEW book AS SELECT 1")
        other.commit()
        other.close()
        assert client.put(FILE, data=(tmp_path / "o.db").read_bytes(), headers=basic()).status_code == 422
        monkeypatch.setattr(koreader_statistics, "MAX_BYTES", 10)
        assert client.put(FILE, data=b"x" * 50, headers=basic()).status_code == 413
        assert client.get(FILE, headers=basic()).status_code == 404
        assert os.listdir(koreader_statistics.folder(user_id())) == []

    def test_unknown_books_and_odd_rows(self, client, tmp_path):
        future = int(datetime.now(timezone.utc).timestamp()) + 10 * 86400
        pages = turns(T0, 5) + [(9, 0, 60, 300), (10, future, 60, 300), (11, T0 + 400, -5, 300), (12, T0 + 420, 10, 0)]
        data = statistics(str(tmp_path / "s"), [("Nowhere", "Nobody", None, pages)])
        assert client.put(FILE, data=data, headers=basic()).status_code == 201
        (row,) = rows()
        assert row.book_id is None and row.seconds == 310

    def test_overlapping_pages_cannot_exceed_the_clock(self):
        from cps.progress_syncing.koreader_statistics import sittings
        (s,) = sittings([(1, 1000, 100, 10), (2, 1000, 100, 10), (3, 1050, 100, 10)])
        assert s["seconds"] == 150


class TestOtherSources:
    URL = "/api/v1/books/1/reader/session"

    def test_web_reader(self, client):
        login(client, "reader")
        body = {"key": "abcd-1234", "elapsed": 100, "seconds": 90, "fraction": 0.25}
        assert client.put(self.URL, json=body).status_code == 204
        assert client.put(self.URL, json={**body, "elapsed": 400, "seconds": 300, "fraction": 0.3}).status_code == 204
        assert client.put(self.URL, json=body).status_code == 204  # late, out of order
        (row,) = rows()
        assert (row.seconds, row.start_percent, row.end_percent, row.source) == (300, 25, 30, "web")
        for wrong in ({"key": "x"}, {"seconds": 500}, {"elapsed": "1"}, {"fraction": 2}, {"seconds": True},
                      {"elapsed": float("nan")}):
            assert client.put(self.URL, json={**body, **wrong}).status_code == 400
        assert client.put("/api/v1/books/5/reader/session", json=body).status_code == 404  # denied tag
        assert client.put(self.URL, json={**body, "key": "short-one", "seconds": 3}).status_code == 204
        assert len(rows()) == 1

    def test_readest(self, client):
        token = client.post("/grimmory/api/v1/auth/login",
                            json={"username": "reader", "password": "secret123"}).get_json()["accessToken"]
        auth = {"Authorization": "Bearer " + token}
        body = {"bookId": 1, "startTime": "2026-12-01T20:00:00Z", "endTime": "2026-12-01T20:30:00Z",
                "durationSeconds": 1500, "startProgress": 10, "endProgress": 14.5}
        for __ in range(2):
            assert client.post("/grimmory/api/v1/reading-sessions", json=body, headers=auth).status_code == 200
        client.post("/grimmory/api/v1/reading-sessions", json={**body, "startTime": "nonsense"}, headers=auth)
        assert client.post("/grimmory/api/v1/reading-sessions", json={**body, "bookId": 5},
                           headers=auth).status_code == 404
        (row,) = rows()
        assert (row.seconds, row.source, row.end_percent) == (1500, "readest", 14.5)

    def test_kobo_growth(self):
        from cps.progress_syncing.sessions import kobo_growth
        now = datetime(2026, 12, 1, 12)
        hour_ago = now - timedelta(hours=1)
        assert kobo_growth(None, 25, hour_ago, now) == 25
        assert kobo_growth(None, 900, hour_ago, now) == 0      # a long book from before
        assert kobo_growth(100, 130, hour_ago, now) == 30
        assert kobo_growth(100, 400, hour_ago, now) == 0       # more than the clock allows
        assert kobo_growth(100, 20, hour_ago, now) == 0        # the Kobo was reset
        assert kobo_growth(100, 100, hour_ago, now) == 0

    def test_kobo_sync_repeated(self):
        from cps.progress_syncing.sessions import kobo_total
        kobo_total(user_id(), 1, None, 20, None)
        kobo_total(user_id(), 1, None, 20, None)
        (row,) = rows()
        assert row.seconds == 1200 and row.timed is False


class TestNumbers:
    BERLIN = ZoneInfo("Europe/Berlin")

    def session(self, started, minutes, **more):
        return {"book_id": 1, "source": "web", "started": started, "ended": started + timedelta(minutes=minutes),
                "seconds": minutes * 60, "timed": True, **more}

    def test_midnight_and_time_zone(self):
        from cps.api.reading_stats import spread
        # 22:40 to 23:20 UTC is 23:40 to 00:20 in Berlin.
        parts = spread(datetime(2026, 12, 1, 22, 40), datetime(2026, 12, 1, 23, 20), 2400, self.BERLIN)
        assert parts == [(date(2026, 12, 1), 23, 1200), (date(2026, 12, 2), 0, 1200)]
        india = spread(datetime(2026, 12, 1, 10, 0), datetime(2026, 12, 1, 11, 0), 3600, ZoneInfo("Asia/Kolkata"))
        assert [(h, s) for __, h, s in india] == [(15, 1800), (16, 1800)]

    def test_shape(self):
        from cps.api.reading_stats import shape_stats
        today = date(2026, 12, 9)  # a Wednesday
        body = shape_stats(today, [
            self.session(datetime(2026, 12, 8, 19), 60),
            self.session(datetime(2026, 12, 7, 19), 30, book_id=2, source="koreader"),
            self.session(datetime(2026, 12, 1, 19), 45),
            self.session(datetime(2026, 12, 4, 19), 90),   # a Friday: later in the week than today
            self.session(datetime(2026, 12, 6, 19), 20, source="kobo", timed=False),
            self.session(datetime(2024, 1, 1, 12), 600),
        ], {date(2026, 12, 5)}, [date(2026, 12, 8), date(2025, 12, 30)], {1: ["SF"], 2: ["SF", "Classic"]},
            timezone.utc)
        assert body["streak"] == {"current": 5, "today": False, "longest": 5, "from": "2026-12-04",
                                  "to": "2026-12-08"}
        assert body["week"]["seconds"] == 90 * 60 and body["week"]["before"] == 45 * 60
        assert body["clock"][1][19] == 105 * 60 and body["clock"][6] == [0] * 24
        assert body["tags"] == [{"name": "SF", "seconds": 245 * 60}, {"name": "Classic", "seconds": 1800}]
        assert body["sources"][0] == {"source": "web", "seconds": 195 * 60}
        assert body["books"][0]["sittings"] == 4 and body["year_seconds"] == 245 * 60
        assert body["total_seconds"] == 845 * 60 and body["finished_this_year"] == 1
        assert body["days"]["2026-12-05"] == 0 and body["months"][-1]["finished"] == 1

    def test_nothing_yet(self):
        from cps.api.reading_stats import shape_stats
        body = shape_stats(date(2026, 1, 1), [], set(), [], {}, timezone.utc)
        assert body["streak"]["current"] == 0 and body["days"] == {} and len(body["months"]) == 12

    def test_endpoint_goal_and_privacy(self, client):
        from cps.progress_syncing.sessions import record, utcnow
        now = utcnow()
        for book in (1, 5):  # 5 is hidden from this reader
            record(user_id(), book, "web", f"key-{book}", now - timedelta(minutes=30), 1200, ended=now)
        record(user_id("german"), 4, "web", "key-4", now - timedelta(minutes=30), 1200, ended=now)
        assert client.get("/api/v1/reading-stats").status_code == 401
        login(client, "reader")
        body = client.get("/api/v1/reading-stats?zone=Europe/Berlin").get_json()
        assert body["total_seconds"] == 2400 and [b["title"] for b in body["books"]] == ["Dune"]
        assert "Private" not in str(body) and body["streak"]["current"] >= 1
        assert client.get("/api/v1/reading-stats?zone=Not/AZone&tz=-60").status_code == 200
        assert client.put("/api/v1/reading-stats/goal", json={"books": 24}).status_code == 200
        assert client.get("/api/v1/reading-stats").get_json()["goal"]["books"] == 24
        for wrong in (0, 1001, "3", True, 1.5):
            assert client.put("/api/v1/reading-stats/goal", json={"books": wrong}).status_code == 400
        assert client.put("/api/v1/reading-stats/goal", json={"books": None}).get_json() == {"books": None}
        assert client.get("/api/v1/reading-stats").get_json()["goal"]["books"] is None
