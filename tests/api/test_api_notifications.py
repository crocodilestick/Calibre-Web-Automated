# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Notifications: settings, linking Telegram, and who hears what about a request.

Apprise is the real one; it talks to a local server playing ntfy and Telegram.
"""

import logging
import sys
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notify_servers  # noqa: E402
from conftest import login as _login, user_id  # noqa: E402
from notify_servers import BOT_TOKEN  # noqa: E402

pytestmark = pytest.mark.unit
ADMIN = "/api/v1/admin/notifications"
MINE = "/api/v1/auth/me/notifications"


def login(client, name):
    client.post("/api/v1/auth/logout")  # signing in while signed in keeps the old account
    _login(client, name)


@pytest.fixture
def fake(api_app, monkeypatch):
    # An earlier test may have started the app's own worker, which would look for news in between.
    monkeypatch.setattr("cps.services.scheduler_leader.is_leader", lambda: False)
    notify_servers.reset()
    server = notify_servers.start(monkeypatch)
    yield server
    server.close()
    notify_servers.reset()


@pytest.fixture
def ready(fake, client):
    """ntfy on, with a topic for the reader and one for the admin."""
    login(client, "admin")
    assert client.patch(ADMIN, json={"ntfy_server": fake.url}).status_code == 200
    assert client.patch(MINE, json={"ntfy_topic": "boss"}).status_code == 200
    login(client, "reader")
    assert client.patch(MINE, json={"ntfy_topic": "reader-topic"}).status_code == 200
    return fake


@pytest.fixture
def ask(api_app):
    import cwa_external_downloads as d
    from cps import ub

    def add(name="reader", **fields):
        fields = {"source": "src", "source_id": "1", "title": "Dune", "authors": "Frank Herbert",
                  "state": d.WAITING, **fields}
        return d.add(user_id=user_id(ub, name), user_name=name, **fields)["id"]
    return add


def tick(api_app):
    from cps.services import notifications
    with api_app.app_context():
        return notifications.run_once()


class TestAdminSettings:
    def test_only_admins(self, fake, client):
        assert client.get(ADMIN).status_code == 401
        login(client, "reader")
        assert client.get(ADMIN).status_code == 403
        assert client.patch(ADMIN, json={"ntfy_server": "https://ntfy.sh"}).status_code == 403
        assert client.post(ADMIN + "/alerts", json={"url": "json://localhost"}).status_code == 403

    def test_bot_is_checked_and_its_token_stays_here(self, fake, admin_client):
        assert admin_client.patch(ADMIN, json={"telegram_token": "nonsense"}).status_code == 400
        wrong = admin_client.patch(ADMIN, json={"telegram_token": "1234567:" + "b" * 35})
        assert wrong.get_json()["error"]["code"] == "telegram_token"
        answer = admin_client.patch(ADMIN, json={"telegram_token": BOT_TOKEN})
        assert answer.get_json()["telegram_bot"] == "cwa_test_bot"
        assert BOT_TOKEN not in answer.get_data(as_text=True)
        assert admin_client.patch(ADMIN, json={"telegram_token": ""}).get_json()["telegram_bot"] is None

    def test_settings_are_encrypted_on_disk(self, fake, admin_client):
        from cps import config
        admin_client.patch(ADMIN, json={"telegram_token": BOT_TOKEN})
        stored = config._read_from_storage().config_notifications_e
        assert BOT_TOKEN not in str(stored)
        assert BOT_TOKEN in config.config_notifications_e

    @pytest.mark.parametrize("server", ["ntfy.sh", "ftp://ntfy.sh", "https://ntfy.sh/topic", "https://me:pw@ntfy.sh",
                                        "https://ntfy.sh:port", "https://ntfy.sh?x=1"])
    def test_bad_ntfy_server(self, fake, admin_client, server):
        assert admin_client.patch(ADMIN, json={"ntfy_server": server}).status_code == 400

    def test_ntfy_token_never_moves_to_another_server(self, fake, admin_client):
        first = admin_client.patch(ADMIN, json={"ntfy_server": fake.url, "ntfy_token": "tk_secret"})
        assert first.get_json()["ntfy_token_set"] is True and "tk_secret" not in first.get_data(as_text=True)
        assert admin_client.patch(ADMIN, json={"ntfy_server": fake.url + "/"}).get_json()["ntfy_token_set"] is True
        assert admin_client.patch(ADMIN, json={"ntfy_server": "https://ntfy.sh"}).get_json()["ntfy_token_set"] is False

    def test_alert_addresses(self, fake, admin_client):
        assert admin_client.post(ADMIN + "/alerts", json={"url": "file:///etc/passwd"}).status_code == 400
        url = "ntfy://someone:hunter2secret@{}/admins".format(fake.url.split("//")[1])
        added = admin_client.post(ADMIN + "/alerts", json={"url": url})
        assert added.status_code == 201 and "hunter2secret" not in added.get_data(as_text=True)
        assert admin_client.post(ADMIN + "/alerts", json={"url": url}).status_code == 409
        alert = added.get_json()["alerts"][0]
        assert alert["service"] == "ntfy"
        assert admin_client.post(f"{ADMIN}/alerts/{alert['id']}/test").get_json()["ok"] is True
        assert fake.ntfy[0][:2] == ("admins", "Test from CWA")
        fake.fail = 500
        assert admin_client.post(f"{ADMIN}/alerts/{alert['id']}/test").get_json()["ok"] is False
        assert admin_client.delete(f"{ADMIN}/alerts/{alert['id']}").get_json()["alerts"] == []
        assert admin_client.delete(f"{ADMIN}/alerts/{alert['id']}").status_code == 404


class TestMine:
    def test_topic_only_no_address(self, ready, client):
        for bad in ("http://192.168.0.1/x", "a/b", "x" * 65, "a b", "a?b", "@a"):
            assert client.patch(MINE, json={"ntfy_topic": bad}).status_code == 400
        assert client.patch(MINE, json={"ntfy_server": "http://192.168.0.1"}).status_code == 400
        assert client.get(MINE).get_json()["ntfy_topic"] == "reader-topic"

    def test_test_message(self, ready, client):
        assert client.post(MINE + "/test").get_json()["ok"] is True
        assert ready.ntfy[-1][0] == "reader-topic"
        client.patch(MINE, json={"ntfy_topic": ""})
        assert client.post(MINE + "/test").status_code == 409

    def test_access_token_is_used(self, ready, client):
        login(client, "admin")
        client.patch(ADMIN, json={"ntfy_token": "tk_secret"})
        client.post(MINE + "/test")
        assert ready.ntfy[-1][3] == "Bearer tk_secret"

    def test_redirects_are_not_followed(self, ready, client):
        ready.fail = 302
        assert client.post(MINE + "/test").get_json()["ok"] is False
        assert ready.ntfy == []


class TestTelegramLink:
    def _link(self, client):
        url = client.post(MINE + "/telegram").get_json()["url"]
        assert url.startswith("https://t.me/cwa_test_bot?start=")
        return url.split("start=")[1]

    @pytest.fixture
    def bot(self, fake, client):
        login(client, "reader")
        assert client.post(MINE + "/telegram").status_code == 409  # no bot yet
        login(client, "admin")
        client.patch(ADMIN, json={"telegram_token": BOT_TOKEN})
        login(client, "reader")
        return fake

    def test_link_send_unlink(self, bot, client):
        token = self._link(client)
        assert client.post(MINE + "/telegram/check").get_json()["telegram_linked"] is False
        bot.press_start(token)
        linked = client.post(MINE + "/telegram/check").get_json()
        assert linked["telegram_linked"] is True and linked["telegram_name"] == "@reader_tg"
        assert bot.updates == []  # confirmed, so the next check starts clean
        assert client.post(MINE + "/test").get_json()["ok"] is True
        assert bot.telegram[0][0] == "77" and "Notifications work." in bot.telegram[0][1]
        assert client.delete(MINE + "/telegram").get_json()["telegram_linked"] is False

    def test_one_check_links_everyone_who_pressed_start(self, bot, client):
        mine = self._link(client)
        login(client, "admin")
        other = self._link(client)
        bot.press_start(mine, chat_id=1)
        bot.press_start(other, chat_id=2)
        assert client.post(MINE + "/telegram/check").get_json()["telegram_linked"] is True
        login(client, "reader")
        assert client.get(MINE).get_json()["telegram_linked"] is True

    def test_wrong_expired_and_group_links_do_nothing(self, bot, client, monkeypatch):
        from cps.services import notifications
        bot.press_start("guess")
        token = self._link(client)
        bot.press_start(token, chat_type="group")
        assert client.post(MINE + "/telegram/check").get_json()["telegram_linked"] is False
        now = notifications.time.time()
        bot.press_start(token)
        monkeypatch.setattr(notifications.time, "time", lambda: now + 3600)
        assert client.post(MINE + "/telegram/check").get_json()["telegram_linked"] is False

    def test_another_bot_needs_a_new_link(self, bot, client):
        from cps.services import notifications
        bot.press_start(self._link(client))
        client.post(MINE + "/telegram/check")
        settings = notifications.load()
        settings["telegram"]["bot_id"] = 5
        notifications.store(settings)
        assert client.get(MINE).get_json()["telegram_linked"] is False


class TestRequests:
    def test_life_of_a_request(self, api_app, ready, ask):
        import cwa_external_downloads as d
        rid = ask(note="For the book club")
        assert tick(api_app) == 1
        topic, title, body = ready.ntfy[0][:3]
        assert (topic, title) == ("boss", "New book request")
        assert "reader" in body and "Dune" in body and "For the book club" in body
        assert tick(api_app) == 0  # once

        d.move(rid, (d.WAITING,), d.QUEUED)
        assert tick(api_app) == 0  # the source may still refuse
        d.update(rid, state=d.DOWNLOADING, started_at=d.now())
        assert tick(api_app) == 1
        assert ready.ntfy[1][:2] == ("reader-topic", "Request approved")
        d.update(rid, state=d.IMPORTING)
        assert tick(api_app) == 0

        d.update(rid, state=d.IN_LIBRARY, book_id=1)
        assert tick(api_app) == 0  # may be held for review
        assert d.claim_delivery(rid)
        assert tick(api_app) == 1
        assert ready.ntfy[2][:2] == ("reader-topic", "Your book is here")

    def test_a_refused_approval_is_silent(self, api_app, ready, ask):
        import cwa_external_downloads as d
        rid = ask()
        tick(api_app)
        d.move(rid, (d.WAITING,), d.QUEUED)
        tick(api_app)
        d.update(rid, state=d.WAITING)
        assert tick(api_app) == 0

    def test_declined_with_reason(self, api_app, ready, ask):
        import cwa_external_downloads as d
        rid = ask()
        tick(api_app)
        d.move(rid, (d.WAITING,), d.DECLINED, error="We have the hardback")
        assert tick(api_app) == 1
        assert ready.ntfy[-1][1] == "Request declined" and "We have the hardback" in ready.ntfy[-1][2]

    def test_failure_reaches_reader_admin_and_alerts(self, api_app, ready, ask, client):
        import cwa_external_downloads as d
        login(client, "admin")
        client.post(ADMIN + "/alerts", json={"url": "ntfy://{}/alerts".format(ready.url.split("//")[1])})
        rid = ask(state=d.QUEUED)
        d.update(rid, state=d.DOWNLOADING, started_at=d.now())
        assert tick(api_app) == 0
        d.update(rid, state=d.FAILED, error="No file")
        assert tick(api_app) == 3
        assert {n[0] for n in ready.ntfy} == {"reader-topic", "boss", "alerts"}

    def test_failures_that_need_no_message(self, api_app, ready, ask):
        import cwa_external_downloads as d
        ask(state=d.FAILED)  # refused on the spot, never started
        rid = ask(state=d.LOOKING, wanted_id=9)  # Upcoming looks for it again
        d.update(rid, state=d.FAILED, started_at=d.now())
        assert tick(api_app) == 0 and ready.ntfy == []

    def test_admins_own_request_is_not_news_to_them(self, api_app, ready, ask):
        ask("admin")
        assert tick(api_app) == 0

    def test_a_childs_request_reaches_the_adult_who_answers(self, api_app, ready, ask):
        from cps import ub
        users = {u.name: u for u in ub.session.query(ub.User).all()}
        child, adult = users["admin"], users["reader"]  # any second account will do as the child
        role = child.role
        child.is_child, child.role = True, 0
        ub.session.add(ub.ChildApprover(child_id=child.id, user_id=adult.id))
        ub.session.commit()
        try:
            ask("admin")
            assert tick(api_app) == 1
            assert ready.ntfy[0][:2] == ("reader-topic", "New book request")
        finally:
            child.is_child, child.role = False, role
            ub.session.query(ub.ChildApprover).delete()
            ub.session.commit()

    def test_old_requests_stay_quiet(self, api_app, ready, ask):
        import cwa_external_downloads as d
        rid = ask()
        with d._connect() as con:  # as after an upgrade
            con.execute("UPDATE cwa_external_downloads SET updated_at = '2026-01-01T00:00:00Z' WHERE id = ?", (rid,))
        assert tick(api_app) == 0
        assert d.get(rid)["notified"] == "waiting"

    def test_turning_it_on_brings_up_nothing_old(self, api_app, fake, ask, client):
        ask()
        assert tick(api_app) == 0
        login(client, "admin")
        client.patch(ADMIN, json={"ntfy_server": fake.url})
        client.patch(MINE, json={"ntfy_topic": "boss"})
        assert tick(api_app) == 0

    def test_a_dead_service_loses_one_message_and_leaks_nothing(self, api_app, ready, ask, client, caplog):
        login(client, "admin")
        client.patch(ADMIN, json={"telegram_token": BOT_TOKEN, "ntfy_token": "tk_secret"})
        token = client.post(MINE + "/telegram").get_json()["url"].split("start=")[1]
        ready.press_start(token)
        client.post(MINE + "/telegram/check")
        ready.fail = 500
        caplog.set_level(logging.INFO)
        ask()
        assert tick(api_app) == 0
        ready.fail = None
        assert tick(api_app) == 0
        assert BOT_TOKEN not in caplog.text and "tk_secret" not in caplog.text

    def test_a_reader_with_another_language(self, api_app, ready, ask):
        import cwa_external_downloads as d
        from cps import ub
        user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
        before, user.locale = user.locale, "de"
        ub.session.commit()
        try:
            rid = ask()
            tick(api_app)
            d.move(rid, (d.WAITING,), d.DECLINED)
            assert tick(api_app) == 1
        finally:
            user.locale = before
            ub.session.commit()


def test_columns_are_added_to_an_old_database(tmp_path):
    import sqlalchemy as sa
    from cps import ub
    engine = sa.create_engine("sqlite:///{}".format(tmp_path / "app.db"))
    ub.Base.metadata.create_all(engine)
    with engine.begin() as con:
        con.execute(sa.text("ALTER TABLE user DROP COLUMN notifications"))
    session = sa.orm.sessionmaker(bind=engine)()
    ub.migrate_user_table(engine, session)
    session.close()
    assert "notifications" in {c["name"] for c in sa.inspect(engine).get_columns("user")}


def test_a_title_with_a_bracket_does_not_break_telegram(fake):
    """Telegram reads the message as HTML and refuses all of it over one stray "<"."""
    from cps.services import notifications
    settings = {"telegram": {"token": BOT_TOKEN, "bot_id": 1, "username": "bot"}}
    assert notifications.deliver(lambda: notifications._telegram_service(settings, 5), "New", "Tom & <Jerry> <3")
    assert "Tom &amp; &lt;Jerry&gt; &lt;3" in fake.telegram[-1][1]


FRIDAY_NOON = datetime(2026, 12, 18, 12, 0).timestamp()
HOUR = 3600


class TestChoices:
    def test_defaults_and_switches(self, api_app, ready, ask, client):
        mine = client.get(MINE).get_json()
        assert mine["events"] == {"approved": True, "declined": True, "arrived": True, "series": True}
        assert mine["digest"]["every"] == "off"
        for bad in ({"asked": True}, {"update": True}, {"new_books": True}, {"approved": "yes"}, ["approved"]):
            assert client.patch(MINE, json={"events": bad}).status_code == 400
        for bad in ({"every": "hour", "day": 1, "hour": 1}, {"every": "day"}, {"every": "day", "day": 7, "hour": 1},
                    {"every": "day", "day": True, "hour": 1}, "day"):
            assert client.patch(MINE, json={"digest": bad}).status_code == 400
        login(client, "admin")
        events = client.get(MINE).get_json()["events"]
        assert events["asked"] and events["request_failed"]
        assert not (events["import_failed"] or events["review"] or events["update"])
        assert client.patch(MINE, json={"events": {"asked": False}}).get_json()["events"]["asked"] is False
        assert client.get(MINE).get_json()["ntfy_topic"] == "boss"  # the rest stays
        ask()
        assert tick(api_app) == 0

    def test_declined_switch_covers_failed(self, api_app, ready, ask, client):
        import cwa_external_downloads as d
        client.patch(MINE, json={"events": {"declined": False}})
        rid = ask(state=d.QUEUED)
        d.update(rid, state=d.FAILED, started_at=d.now(), error="No file")
        assert tick(api_app) == 1 and ready.ntfy[0][0] == "boss"

    def test_an_alert_address_gets_only_what_was_picked(self, api_app, ready, ask, client):
        login(client, "admin")
        client.patch(MINE, json={"ntfy_topic": ""})
        added = client.post(ADMIN + "/alerts", json={"url": "ntfy://{}/alerts".format(ready.url.split("//")[1])})
        alert = added.get_json()["alerts"][0]
        assert alert["events"] == {"asked": True, "request_failed": True, "import_failed": False, "review": False,
                                   "update": False}
        url = "{}/alerts/{}".format(ADMIN, alert["id"])
        assert client.patch(url, json={"events": {"approved": True}}).status_code == 400
        assert client.patch(url, json={"url": "json://elsewhere"}).status_code == 400
        assert client.patch(ADMIN + "/alerts/nope", json={}).status_code == 404
        assert client.patch(url, json={"events": {"asked": False}}).status_code == 200
        ask()
        assert tick(api_app) == 0
        login(client, "reader")
        assert client.patch(url, json={"events": {"asked": True}}).status_code == 403


class TestTexts:
    def _set(self, client, event, title, body):
        return client.put("{}/texts/{}".format(ADMIN, event), json={"title": title, "body": body})

    def test_own_text_and_back(self, api_app, ready, ask, client):
        import cwa_external_downloads as d
        assert self._set(client, "arrived", "x", "y").status_code == 403
        login(client, "admin")
        texts = {t["event"]: t for t in client.get(ADMIN).get_json()["texts"]}
        assert "{title}" in texts["arrived"]["body"] and texts["arrived"]["own"] is False
        assert client.patch(ADMIN, json={"address": "https://books.example.com/"}).status_code == 200
        assert self._set(client, "arrived", "Here: {title}", "{author} {nope} {title.__class__}\n{link}\n{reason}") \
            .status_code == 200
        rid = ask(state=d.QUEUED)
        d.update(rid, state=d.IN_LIBRARY, book_id=1)
        d.claim_delivery(rid)
        assert tick(api_app) == 1
        assert ready.ntfy[0][1] == "Here: Dune"
        assert ready.ntfy[0][2] == "Frank Herbert {nope} {title.__class__}\nhttps://books.example.com/book/1\n{reason}"
        back = client.delete(ADMIN + "/texts/arrived").get_json()["texts"]
        assert next(t for t in back if t["event"] == "arrived")["own"] is False

    def test_what_is_refused(self, fake, admin_client):
        assert self._set(admin_client, "nope", "a", "b").status_code == 404
        assert self._set(admin_client, "arrived", "", "b").status_code == 400
        assert self._set(admin_client, "arrived", "a", " ").status_code == 400
        assert self._set(admin_client, "arrived", "a", "b" * 1501).status_code == 400
        for bad in ("books.example.com", "javascript:alert(1)", "https://me:pw@x.org", "https://x.org/?a=1", "https://a b"):
            assert admin_client.patch(ADMIN, json={"address": bad}).status_code == 400

    def test_no_address_no_link(self, api_app, ready, ask):
        ask()
        tick(api_app)
        assert "http" not in ready.ntfy[0][2] and "/admin" not in ready.ntfy[0][2]

    def test_every_event_has_a_text(self, api_app):
        from cps.services import notification_events as events
        with api_app.test_request_context():
            for key, event in events.EVENTS.items():
                title, body = events.template(key)
                assert title and body
                assert all("{%s}" % field in title + body for field in event.fields)
                assert events.compose(key, {f: 1 for f in event.fields}, {})[1]


class TestNews:
    @pytest.fixture
    def at(self, api_app, ready, client):
        """Look for news at a time; the admin has every switch on."""
        login(client, "admin")
        client.patch(MINE, json={"events": {"import_failed": True, "review": True, "update": True}})

        def look(when):
            from cps.services import notifications
            with api_app.app_context():
                return notifications.run_once(when)
        return look

    def test_failed_imports_come_in_one_message(self, at, ready, tmp_path, monkeypatch):
        from cps.services import notification_watch as watch
        monkeypatch.setattr(watch.paths, "processed_books_dir", lambda *parts: str(tmp_path.joinpath(*parts)))
        folder = tmp_path / "failed"
        folder.mkdir()
        (folder / "old.epub").touch()
        now = FRIDAY_NOON
        assert at(now) == 0
        for n in range(7):
            (folder / "new{}.epub".format(n)).touch()
        (folder / ".half.tmp").touch()
        assert at(now + 10) == 0  # there may be more
        assert at(now + 80) == 1
        title, body = ready.ntfy[0][1:3]
        assert title == "Import failed" and body.startswith("7 files") and "and 2 more" in body
        assert "new0.epub" in body and "old" not in body
        (folder / "late.epub").touch()
        assert at(now + 90) == at(now + 200) == 0
        assert at(now + 800) == 1 and "late.epub" in ready.ntfy[1][2]
        assert at(now + 5000) == 0

    def test_a_failed_import_in_the_same_moment_as_a_look(self, at, ready, tmp_path, monkeypatch):
        """Older kernels give a folder the same date for changes a few milliseconds apart."""
        from cps.services import notification_watch as watch
        monkeypatch.setattr(watch.paths, "processed_books_dir", lambda *parts: str(tmp_path.joinpath(*parts)))
        folder = tmp_path / "failed"
        folder.mkdir()
        date = folder.stat().st_mtime_ns
        assert at(FRIDAY_NOON) == 0
        (folder / "new.epub").touch()
        os.utime(folder, ns=(date, date))
        assert at(FRIDAY_NOON + 10) == 0
        assert at(FRIDAY_NOON + 80) == 1

    def test_review(self, at, ready, api_app):
        from cps import ub
        assert at(FRIDAY_NOON) == 0
        rows = [ub.BookReview(book_id=9000 + n, book_uuid="u%d" % n, added_at="2026-12-18T11:00:00Z", source="folder")
                for n in range(3)]
        rows[2].reviewed_at = "2026-12-18T11:01:00Z"
        ub.session.add_all(rows)
        ub.session.commit()
        try:
            assert at(FRIDAY_NOON + 10) == 0
            assert at(FRIDAY_NOON + 80) == 1 and "2 new books wait in Review." in ready.ntfy[0][2]
            assert at(FRIDAY_NOON + 2 * HOUR) == 0
        finally:
            ub.session.query(ub.BookReview).filter(ub.BookReview.book_id >= 9000).delete()
            ub.session.commit()

    def test_new_version_once(self, at, ready, monkeypatch):
        from cps.services import notification_watch as watch
        found = {"update_available": False, "latest_version": "v5.0.0"}
        monkeypatch.setattr(watch.cwa_release, "notice", lambda: found)
        assert at(FRIDAY_NOON) == 0
        found.update(update_available=True, latest_version="v5.1.0")
        assert at(FRIDAY_NOON + 10) == 1 and ready.ntfy[0][1] == "CWA v5.1.0 is out"
        assert at(FRIDAY_NOON + 20) == 0

    def test_nothing_is_sent_when_it_cant_be_remembered(self, at, ready, monkeypatch):
        from cps.services import notification_watch as watch
        at(FRIDAY_NOON)
        monkeypatch.setattr(watch.cwa_release, "notice",
                            lambda: {"update_available": True, "latest_version": "v9.0.0"})
        monkeypatch.setattr(watch, "_write", lambda state: False)
        assert at(FRIDAY_NOON + 10) == 0 and ready.ntfy == []


class TestDigest:
    @pytest.fixture
    def at(self, api_app):
        def look(when):
            from cps.services import notifications
            with api_app.app_context():
                return notifications.run_once(when)
        return look

    @pytest.fixture
    def added(self, api_app):
        """Date books at a time, and put their dates back."""
        from cps import calibre_db, db
        before = {}

        def put(when, *ids):
            with api_app.app_context():
                for book in calibre_db.session.query(db.Books).filter(db.Books.id.in_(ids)):
                    before.setdefault(book.id, book.timestamp)
                    book.timestamp = datetime.fromtimestamp(when, timezone.utc).replace(tzinfo=None)
                calibre_db.session.commit()
        yield put
        with api_app.app_context():
            for book in calibre_db.session.query(db.Books).filter(db.Books.id.in_(before)):
                book.timestamp = before[book.id]
            calibre_db.session.commit()

    def test_slots(self):
        from cps.services.notification_watch import last_slot

        def slot(every, day, hour, now=FRIDAY_NOON):
            return datetime.fromtimestamp(last_slot({"every": every, "day": day, "hour": hour}, now))
        assert slot("day", 0, 12) == datetime(2026, 12, 18, 12)
        assert slot("day", 0, 13) == datetime(2026, 12, 17, 13)
        assert slot("week", 4, 12) == datetime(2026, 12, 18, 12)
        assert slot("week", 4, 18) == datetime(2026, 12, 11, 18)
        assert slot("week", 5, 9) == datetime(2026, 12, 12, 9)

    def test_daily(self, at, ready, client, added):
        client.patch(MINE, json={"digest": {"every": "day", "day": 0, "hour": 18}})
        added(FRIDAY_NOON - HOUR, 1)
        assert at(FRIDAY_NOON) == 0  # just turned on
        added(FRIDAY_NOON + HOUR, 2, 3)
        assert at(FRIDAY_NOON + 5 * HOUR) == 0
        assert at(FRIDAY_NOON + 6 * HOUR + 5) == 1
        assert ready.ntfy[0][:2] == ("reader-topic", "2 new books")
        assert len(ready.ntfy[0][2].splitlines()) == 2
        assert at(FRIDAY_NOON + 6 * HOUR + 15) == 0
        assert at(FRIDAY_NOON + 31 * HOUR) == 0  # nothing new, no message

    def test_nobody_reads_about_books_they_may_not_see(self, at, ready, client, added, api_app):
        from cps import calibre_db, db, ub
        login(client, "admin")
        client.patch(MINE, json={"digest": {"every": "day", "day": 0, "hour": 18}})
        alert = client.post(ADMIN + "/alerts", json={"url": "ntfy://{}/alerts".format(ready.url.split("//")[1])}) \
            .get_json()["alerts"][0]["id"]
        client.patch("{}/alerts/{}".format(ADMIN, alert), json={"digest": {"every": "day", "day": 0, "hour": 18}})
        login(client, "reader")
        client.patch(MINE, json={"digest": {"every": "day", "day": 0, "hour": 18}})
        at(FRIDAY_NOON)
        added(FRIDAY_NOON + HOUR, 1, 2)
        with api_app.app_context():
            held, private = calibre_db.session.query(db.Books).filter(db.Books.id.in_((1, 2))).order_by(db.Books.id)
            names = {"held": (held.title, held.uuid), "private": (private.title, private.uuid)}
        reader = user_id(ub, "reader")
        library = ub.session.query(ub.Library).filter(ub.Library.owner_id == reader).first()
        made = library is None
        if made:
            library = ub.Library(owner_id=reader)
            ub.session.add(library)
        was = library.is_private
        library.is_private = True
        ub.session.flush()
        said = ub.LibraryBook(library_id=library.id, book_id=2, book_uuid=names["private"][1], state="added", at="2026-12-18T11:00:00Z")
        waiting = ub.BookReview(book_id=1, book_uuid=names["held"][1], added_at="2026-12-18T11:00:00Z",
                                source="folder", held=1)
        ub.session.add_all([said, waiting])
        ub.session.commit()
        try:
            assert at(FRIDAY_NOON + 7 * HOUR) == 1  # the owner of the private one, and nobody else
            assert ready.ntfy[0][:2] == ("reader-topic", "1 new book")
            assert ready.ntfy[0][2].startswith(names["private"][0])
        finally:
            ub.session.delete(said)
            ub.session.delete(waiting)
            library.is_private = was
            if made:
                ub.session.delete(library)
            ub.session.commit()
