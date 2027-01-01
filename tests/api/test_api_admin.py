# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin: users, configuration, mail, info, logs, restart."""

import json
import requests

import pytest

from conftest import login

STRONG = "Str0ng!Pass"


@pytest.fixture
def created_users(api_app):
    """Names of users a test creates; removed afterwards whatever happened."""
    names = []
    yield names
    from cps import ub
    for name in names:
        user = ub.session.query(ub.User).filter(ub.User.name == name).first()
        if user:
            ub.session.query(ub.User).filter(ub.User.id == user.id).delete()
    ub.session.commit()


@pytest.fixture
def stopped(monkeypatch):
    """Record restart/shutdown requests instead of closing databases or the server."""
    from cps import calibre_db, ub, web_server
    calls = []
    monkeypatch.setattr(calibre_db, "dispose", lambda: calls.append("calibre_db"))
    monkeypatch.setattr(ub, "dispose", lambda: calls.append("ub"))
    monkeypatch.setattr(web_server, "stop", lambda restart=False: calls.append(("stop", restart)))
    return calls


@pytest.fixture
def saved_config(api_app):
    """Restore the shared configuration after a test that changes it through the API."""
    from cps import config
    attrs = ["config_register_email", "config_password_min_length", "config_session",
             "config_hardcover_token", "config_goodreads_api_key", "config_calibre_web_title", "config_random_books",
             "config_columns_to_ignore", "config_denied_tags", "config_default_role", "config_default_show",
             "mail_server", "mail_port", "mail_login", "mail_password_e", "mail_from", "mail_size"]
    saved = {a: getattr(config, a) for a in attrs}
    yield
    for attr, value in saved.items():
        if getattr(config, attr) != value:
            # Encrypted fields can't store None; an empty value reads back as "not set".
            setattr(config, attr, "" if value is None and attr.endswith("_e") else value)
    config.save()


@pytest.fixture
def domains(api_app):
    """Put the registration domain lists back as they were."""
    from cps import ub
    saved = [(r.domain, r.allow) for r in ub.session.query(ub.Registration).order_by(ub.Registration.id)]
    yield
    ub.session.query(ub.Registration).delete()
    for domain, allow in saved:
        ub.session.add(ub.Registration(domain=domain, allow=allow))
    ub.session.commit()


@pytest.fixture
def saved_schedule(api_app, monkeypatch):
    """Restore the scheduled task settings; record re-scheduling instead of doing it."""
    from cps import config, schedule
    calls = []
    monkeypatch.setattr(schedule, "end_scheduled_tasks", lambda: calls.append("end"))
    monkeypatch.setattr(schedule, "register_scheduled_tasks",
                        lambda reconnect=True: calls.append(("register", reconnect)))
    saved = config.get_scheduled_task_settings()
    yield calls
    for attr, value in saved.items():
        setattr(config, attr, value)
    config.save()


def _create(client, name, **extra):
    body = {"name": name, "email": "{}@example.com".format(name), "password": STRONG}
    body.update(extra)
    return client.post("/api/v1/admin/users", json=body)


@pytest.mark.unit
class TestAccess:
    ENDPOINTS = [
        ("get", "/api/v1/admin/users"),
        ("post", "/api/v1/admin/users"),
        ("get", "/api/v1/admin/users/1"),
        ("patch", "/api/v1/admin/users/1"),
        ("delete", "/api/v1/admin/users/1"),
        ("post", "/api/v1/admin/users/1/reset-password"),
        ("get", "/api/v1/admin/config"),
        ("patch", "/api/v1/admin/config"),
        ("get", "/api/v1/admin/view-config"),
        ("patch", "/api/v1/admin/view-config"),
        ("get", "/api/v1/admin/mail"),
        ("patch", "/api/v1/admin/mail"),
        ("post", "/api/v1/admin/mail/test"),
        ("get", "/api/v1/admin/info"),
        ("get", "/api/v1/admin/logs"),
        ("post", "/api/v1/admin/restart"),
        ("post", "/api/v1/admin/shutdown"),
        ("get", "/api/v1/admin/domains"),
        ("post", "/api/v1/admin/domains"),
        ("patch", "/api/v1/admin/domains/1"),
        ("delete", "/api/v1/admin/domains/1"),
        ("post", "/api/v1/admin/ldap/import"),
        ("get", "/api/v1/admin/schedule"),
        ("patch", "/api/v1/admin/schedule"),
        ("get", "/api/v1/admin/update"),
        ("post", "/api/v1/admin/update"),
        ("post", "/api/v1/admin/mail/gmail/authorize"),
        ("post", "/api/v1/admin/schedule/run"),
        ("post", "/api/v1/admin/schedule/cancel"),
    ]
    NEW_ENDPOINTS = ENDPOINTS[17:]

    @pytest.mark.parametrize("method,url", ENDPOINTS)
    def test_reader_forbidden(self, reader_client, stopped, method, url):
        resp = getattr(reader_client, method)(url, json={})
        assert resp.status_code == 403, url
        assert resp.get_json()["error"]["code"] == "forbidden"
        assert stopped == []

    @pytest.mark.parametrize("method,url", ENDPOINTS[:3] + NEW_ENDPOINTS)
    def test_unauthenticated(self, client, method, url):
        resp = getattr(client, method)(url, json={})
        assert resp.status_code == 401
        assert resp.get_json()["error"]["code"] == "unauthorized"

    def test_csrf_enforced(self, admin_client, csrf_enabled, saved_config):
        resp = admin_client.patch("/api/v1/admin/view-config", json={"view": {"title": "CSRF"}})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "bad_request"
        token = admin_client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
        resp = admin_client.patch("/api/v1/admin/view-config", json={"view": {"title": "CSRF"}},
                                  headers={"X-CSRFToken": token})
        assert resp.status_code == 200
        assert resp.get_json()["view"]["title"] == "CSRF"

    def test_csrf_enforced_on_domains(self, admin_client, csrf_enabled, domains):
        resp = admin_client.post("/api/v1/admin/domains", json={"domain": "csrf.example", "allow": False})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "bad_request"
        token = admin_client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
        resp = admin_client.post("/api/v1/admin/domains", json={"domain": "csrf.example", "allow": False},
                                 headers={"X-CSRFToken": token})
        assert resp.status_code == 201


@pytest.mark.unit
class TestUsers:
    def test_crud_round_trip(self, admin_client, created_users):
        created_users.append("adm_round")
        resp = _create(admin_client, "adm_round", roles={"upload": True}, locale="en",
                       kindle_mail="adm_round@kindle.com")
        assert resp.status_code == 201, resp.get_data(as_text=True)
        user = resp.get_json()
        assert user["name"] == "adm_round"
        assert user["email"] == "adm_round@example.com"
        assert user["role"]["upload"] is True
        assert user["role"]["admin"] is False
        assert "password" not in json.dumps(user).lower().replace("passwd", "")
        uid = user["id"]

        listing = admin_client.get("/api/v1/admin/users?q=adm_round").get_json()
        assert [u["id"] for u in listing["items"]] == [uid]
        assert listing["total"] == 1
        assert all(u["name"] != "Guest" for u in admin_client.get("/api/v1/admin/users").get_json()["items"])

        resp = admin_client.patch("/api/v1/admin/users/{}".format(uid), json={
            "name": "adm_round2", "email": "round2@example.com", "kindle_mail": "",
            "roles": {"edit": True, "upload": False}, "sidebar": {"hot": False, "duplicates": True},
            "denied_tags": ["Private", " Classic ", "Private"], "allowed_column_values": ["x"],
            "kobo_only_shelves_sync": True, "default_language": "all"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        created_users.append("adm_round2")
        user = admin_client.get("/api/v1/admin/users/{}".format(uid)).get_json()
        assert user["name"] == "adm_round2"
        assert user["email"] == "round2@example.com"
        assert user["kindle_mail"] == ""
        assert user["role"]["edit"] is True and user["role"]["upload"] is False
        assert user["sidebar"]["hot"] is False and user["sidebar"]["duplicates"] is True
        assert user["denied_tags"] == ["Private", "Classic"]
        assert user["allowed_column_values"] == ["x"]
        assert user["kobo_only_shelves_sync"] is True

        assert admin_client.post("/api/v1/admin/users/{}/kobo-sync-reset".format(uid)).get_json() == {"deleted": 0}

        # The new password works for logging in.
        assert admin_client.patch("/api/v1/admin/users/{}".format(uid),
                                  json={"password": STRONG + "2"}).status_code == 200
        other = admin_client.application.test_client()
        login(other, "adm_round2", STRONG + "2")

        assert admin_client.delete("/api/v1/admin/users/{}".format(uid)).status_code == 204
        assert admin_client.get("/api/v1/admin/users/{}".format(uid)).status_code == 404
        assert admin_client.delete("/api/v1/admin/users/{}".format(uid)).status_code == 404

    def test_create_validation(self, admin_client, created_users):
        created_users.extend(["adm_valid", "adm_valid2"])
        assert admin_client.post("/api/v1/admin/users", json={"name": "adm_valid"}).status_code == 400
        assert admin_client.post("/api/v1/admin/users", data="nope").status_code == 400
        resp = _create(admin_client, "adm_valid", password="weak")
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "password_policy"
        resp = _create(admin_client, "adm_valid", email="not-an-email")
        assert resp.get_json()["error"]["code"] == "invalid_email"
        assert _create(admin_client, "adm_valid", locale="xx").get_json()["error"]["code"] == "invalid_locale"
        assert _create(admin_client, "adm_valid", roles={"root": True}).status_code == 400
        assert _create(admin_client, "adm_valid", roles={"admin": "yes"}).status_code == 400
        assert _create(admin_client, "Guest").get_json()["error"]["code"] == "invalid_name"
        assert _create(admin_client, "adm_valid").status_code == 201
        resp = _create(admin_client, "ADM_VALID", email="other@example.com")
        assert resp.status_code == 409
        assert resp.get_json()["error"]["code"] == "name_taken"
        resp = _create(admin_client, "adm_valid2", email="adm_valid@example.com")
        assert resp.status_code == 409
        assert resp.get_json()["error"]["code"] == "email_taken"

    def test_patch_validation(self, admin_client, created_users):
        created_users.append("adm_patch")
        uid = _create(admin_client, "adm_patch").get_json()["id"]
        url = "/api/v1/admin/users/{}".format(uid)
        for body, code in [({"email": ""}, "invalid_email"), ({"email": "reader@example.com"}, "email_taken"),
                           ({"name": "reader"}, "name_taken"), ({"locale": "zz"}, "invalid_locale"),
                           ({"default_language": "xyz"}, "invalid_default_language"),
                           ({"sidebar": {"nope": True}}, "invalid_sidebar"),
                           ({"denied_tags": "Private"}, "invalid_denied_tags"),
                           ({"password": "short"}, "password_policy")]:
            resp = admin_client.patch(url, json=body)
            assert resp.status_code in (400, 409), body
            assert resp.get_json()["error"]["code"] == code, body
        user = admin_client.get(url).get_json()
        assert user["email"] == "adm_patch@example.com" and user["name"] == "adm_patch"
        assert admin_client.patch("/api/v1/admin/users/999999", json={}).status_code == 404

    def test_last_admin_protected(self, admin_client, created_users):
        from cps import constants, ub
        admins = ub.session.query(ub.User).filter(
            ub.User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN).all()
        assert [a.name for a in admins] == ["admin"]
        admin_id = admins[0].id
        resp = admin_client.patch("/api/v1/admin/users/{}".format(admin_id), json={"roles": {"admin": False}})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "last_admin"
        resp = admin_client.delete("/api/v1/admin/users/{}".format(admin_id))
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "last_admin"
        assert admin_client.get("/api/v1/admin/users/{}".format(admin_id)).get_json()["role"]["admin"] is True

        # With a second admin the first may be demoted again.
        created_users.append("adm_second")
        second = _create(admin_client, "adm_second", roles={"admin": True}).get_json()
        resp = admin_client.patch("/api/v1/admin/users/{}".format(second["id"]), json={"roles": {"admin": False}})
        assert resp.status_code == 200
        assert resp.get_json()["role"]["admin"] is False

    def test_guest_protected(self, admin_client):
        from cps import ub
        guest = ub.session.query(ub.User).filter(ub.User.name == "Guest").one()
        # Hidden while anonymous browsing is off, as in the classic user list.
        assert admin_client.get("/api/v1/admin/users/{}".format(guest.id)).status_code == 404
        resp = admin_client.delete("/api/v1/admin/users/{}".format(guest.id))
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "guest_protected"

    def test_reset_password(self, admin_client, created_users, monkeypatch):
        from cps import config, helper, ub
        created_users.append("adm_reset")
        uid = _create(admin_client, "adm_reset").get_json()["id"]
        url = "/api/v1/admin/users/{}/reset-password".format(uid)
        monkeypatch.setattr(config, "get_mail_server_configured", lambda: False)
        resp = admin_client.post(url)
        assert resp.status_code == 409
        assert resp.get_json()["error"]["code"] == "mail_not_configured"

        sent = []
        monkeypatch.setattr(config, "get_mail_server_configured", lambda: True)
        monkeypatch.setattr(helper, "send_registration_mail", lambda *a, **k: sent.append(a))
        before = ub.session.query(ub.User).filter(ub.User.id == uid).one().password
        resp = admin_client.post(url)
        assert resp.status_code == 200
        assert resp.get_json() == {"reset": True, "user": "adm_reset"}
        assert sent and sent[0][0] == "adm_reset@example.com"
        ub.session.expire_all()
        assert ub.session.query(ub.User).filter(ub.User.id == uid).one().password != before
        assert admin_client.post("/api/v1/admin/users/999999/reset-password").status_code == 404


@pytest.mark.unit
class TestConfig:
    def test_round_trip(self, admin_client, saved_config):
        data = admin_client.get("/api/v1/admin/config").get_json()
        assert {"server", "logging", "features", "binaries", "security", "ldap", "login", "oauth",
                "library"} <= set(data)
        original = data["features"]["register_email"]
        resp = admin_client.patch("/api/v1/admin/config", json={
            "features": {"register_email": not original}, "security": {"password_min_length": 12}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["restart_required"] is False
        assert body["config"]["features"]["register_email"] is (not original)
        assert body["config"]["security"]["password_min_length"] == 12
        # Untouched checkboxes keep their value (a PATCH is not a form post).
        assert body["config"]["security"]["password_policy"] == data["security"]["password_policy"]
        assert body["config"]["features"]["uploading"] == data["features"]["uploading"]
        from cps import config
        assert config.config_password_min_length == 12

    def test_kobo_magic_shelves_in_features(self, admin_client, saved_config):
        # Moved from CWA settings to Configuration, next to Kobo sync itself.
        from cps import config
        before = config.config_kobo_sync_magic_shelves
        resp = admin_client.patch("/api/v1/admin/config", json={"features": {"kobo_sync_magic_shelves": not before}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["config"]["features"]["kobo_sync_magic_shelves"] is (not before)
        assert config.config_kobo_sync_magic_shelves is (not before)
        cwa = admin_client.get("/api/v1/cwa/settings").get_json()["settings"]
        assert cwa["kobo_sync_magic_shelves"] is (not before)

    def test_invalid_values(self, admin_client, saved_config):
        from cps import config
        before = config.config_password_min_length
        resp = admin_client.patch("/api/v1/admin/config", json={"security": {"password_min_length": 50}})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_config"
        assert config.config_password_min_length == before
        for body in [{"security": {"password_min_length": "8"}}, {"features": {"uploading": 1}},
                     {"server": {"port": 1234}}, {"features": {"nope": True}}, {"bogus": {}},
                     {"login": {"type": "kerberos"}}, {"oauth": {"providers": {"nope": {}}}},
                     {"library": {"calibre_dir": "/x"}, "features": {}}]:
            resp = admin_client.patch("/api/v1/admin/config", json=body)
            assert resp.status_code == 400, body
        resp = admin_client.patch("/api/v1/admin/config", json={"server": {"keyfile": "/no/such/key"}})
        assert resp.status_code == 400
        assert config.config_keyfile in ("", None)

    def test_restart_required(self, admin_client, saved_config, stopped):
        from cps import config
        new = 0 if config.config_session else 1
        resp = admin_client.patch("/api/v1/admin/config", json={"security": {"session_protection": new}})
        assert resp.status_code == 200
        assert resp.get_json()["restart_required"] is True
        assert ("stop", True) in stopped

    def test_secrets_never_returned(self, admin_client, saved_config):
        token = "hc-secret-token-123"
        resp = admin_client.patch("/api/v1/admin/config", json={"features": {"goodreads_api_key": token}})
        assert resp.status_code == 200
        assert token not in resp.get_data(as_text=True)
        data = admin_client.get("/api/v1/admin/config").get_json()
        assert data["features"]["goodreads_api_key_set"] is True
        assert "goodreads_api_key" not in data["features"]
        assert "service_password" not in data["ldap"] and "service_password_set" in data["ldap"]
        assert "limiter_uri" not in data["security"]
        for provider in data["oauth"]["providers"]:
            assert "client_secret" not in provider
        # Leaving a secret out keeps it.
        admin_client.patch("/api/v1/admin/config", json={"features": {"register_email": True}})
        from cps import config
        assert config.config_goodreads_api_key == token

        resp = admin_client.patch("/api/v1/admin/mail", json={"password": "mail-secret-456"})
        assert resp.status_code == 200
        assert "mail-secret-456" not in resp.get_data(as_text=True)
        assert resp.get_json()["password_set"] is True
        assert "mail-secret-456" not in admin_client.get("/api/v1/admin/mail").get_data(as_text=True)
        # An empty password leaves the stored one alone, as in the classic form.
        admin_client.patch("/api/v1/admin/mail", json={"password": ""})
        assert config.mail_password_e == "mail-secret-456"

    def test_library_path_validated(self, admin_client, saved_config):
        from cps import config
        library = config.config_calibre_dir
        resp = admin_client.patch("/api/v1/admin/config", json={"library": {"calibre_dir": "/no/such/library"}})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_library"
        assert config.config_calibre_dir == library
        resp = admin_client.patch("/api/v1/admin/config", json={"library": {"calibre_dir": library}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["config"]["library"]["calibre_dir"] == library
        assert admin_client.get("/api/v1/books").status_code == 200

    def test_view_config(self, admin_client, saved_config):
        data = admin_client.get("/api/v1/admin/view-config").get_json()
        assert {"view", "new_user_defaults", "choices"} <= set(data)
        before_roles = data["new_user_defaults"]["roles"]
        resp = admin_client.patch("/api/v1/admin/view-config", json={
            "view": {"title": "API Library", "random_books": 7},
            "new_user_defaults": {"roles": {"upload": not before_roles["upload"]}, "denied_tags": ["Private"]}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["view"]["title"] == "API Library"
        assert body["view"]["random_books"] == 7
        assert body["new_user_defaults"]["roles"]["upload"] is (not before_roles["upload"])
        assert body["new_user_defaults"]["roles"]["download"] == before_roles["download"]
        assert body["new_user_defaults"]["sidebar"] == data["new_user_defaults"]["sidebar"]
        assert body["new_user_defaults"]["denied_tags"] == ["Private"]
        for bad in [{"view": {"read_column": 99}}, {"view": {"books_per_page": 0}},
                    {"view": {"title": 5}}, {"new_user_defaults": {"locale": "zz"}}, {"other": {}}]:
            assert admin_client.patch("/api/v1/admin/view-config", json=bad).status_code == 400, bad
        assert admin_client.get("/api/v1/admin/view-config").get_json()["view"]["title"] == "API Library"


    @pytest.mark.parametrize("pattern", [None, "genre|mood"])
    def test_view_config_round_trips_the_complete_form(self, admin_client, saved_config, pattern):
        from cps import config
        config.config_columns_to_ignore = pattern
        config.save()

        data = admin_client.get("/api/v1/admin/view-config").get_json()
        assert config.config_columns_to_ignore == pattern
        data["view"]["random_books"] = 7
        # The view settings page submits the full form, not just the changed field.
        resp = admin_client.patch("/api/v1/admin/view-config", json={
            "view": data["view"], "new_user_defaults": data["new_user_defaults"]})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert data["view"]["columns_to_ignore"] == (pattern or "")
        assert resp.get_json()["view"]["random_books"] == 7
        assert resp.get_json()["view"]["columns_to_ignore"] == (pattern or "")
        assert config.config_columns_to_ignore == (pattern or "")
        assert admin_client.patch("/api/v1/admin/view-config",
                                  json={"view": {"columns_to_ignore": None}}).status_code == 400


@pytest.mark.unit
class TestMail:
    def test_round_trip(self, admin_client, saved_config):
        resp = admin_client.patch("/api/v1/admin/mail", json={
            "server": " smtp.example.com ", "port": 587, "encryption": 1, "login": "bot",
            "from": "Library <bot@example.com>", "max_size_mb": 10})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        data = admin_client.get("/api/v1/admin/mail").get_json()
        assert data["server"] == "smtp.example.com"
        assert data["port"] == 587 and data["encryption"] == 1 and data["max_size_mb"] == 10
        assert data["configured"] is True
        for bad in [{"port": 0}, {"encryption": 5}, {"server_type": "pigeon"}, {"max_size_mb": "1"},
                    {"unknown": 1}]:
            assert admin_client.patch("/api/v1/admin/mail", json=bad).status_code == 400, bad

    def test_test_mail(self, admin_client, monkeypatch):
        from cps import helper
        sent = []
        monkeypatch.setattr(helper, "send_test_mail", lambda mail, name: sent.append((mail, name)))
        resp = admin_client.post("/api/v1/admin/mail/test")
        assert resp.status_code == 202
        assert resp.get_json() == {"queued": True, "recipient": "admin@example.org"}
        assert sent == [("admin@example.org", "admin")]


@pytest.mark.unit
class TestInfoLogsRestart:
    def test_info(self, admin_client):
        data = admin_client.get("/api/v1/admin/info").get_json()
        assert "Python" in data["versions"]
        assert data["stats"]["books"] >= 5
        assert data["stats"]["users"] >= 3
        assert "calibre_web_automated" in data["packages"]

    def test_logs_bounded(self, admin_client, monkeypatch, tmp_path):
        from cps import config
        logfile = tmp_path / "access.log"
        logfile.write_text("".join("line {}\n".format(i) for i in range(3000)))
        monkeypatch.setattr(config, "config_access_logfile", str(logfile))
        data = admin_client.get("/api/v1/admin/logs?name=access&lines=10").get_json()
        assert data["lines"] == ["line {}".format(i) for i in range(2990, 3000)]
        assert data["truncated"] is True
        data = admin_client.get("/api/v1/admin/logs?name=access&lines=100000").get_json()
        assert len(data["lines"]) == 2000
        assert data["lines"][-1] == "line 2999"
        assert len(admin_client.get("/api/v1/admin/logs?name=access").get_json()["lines"]) == 200
        assert admin_client.get("/api/v1/admin/logs?name=secrets").status_code == 400
        assert admin_client.get("/api/v1/admin/logs?name=access&lines=-1").status_code == 400

    def test_main_log_from_memory(self, admin_client):
        # CWA streams the main log to stdout; the API serves the lines this process kept.
        from cps import logger
        logger.get("cps.test").warning("marker for the log viewer")
        data = admin_client.get("/api/v1/admin/logs?name=main&lines=50").get_json()
        assert data["source"] == "memory"
        assert data["capacity"] == logger.RECENT_LOG.capacity
        assert any("marker for the log viewer" in line for line in data["lines"])
        assert len(data["lines"]) <= 50

    def test_package_versions_fall_back(self, monkeypatch):
        # Outside the Docker image there are no *_RELEASE files: ask git and the binaries.
        from cps import admin, converter
        monkeypatch.setattr(admin, "_read_release", lambda _p: "")
        monkeypatch.setattr(admin, "_source_checkout_version", lambda: "v4.0.0-3-gabc1234 (source)")
        monkeypatch.setattr(converter, "get_kepubify_version", lambda: "kepubify v4.0.4")
        monkeypatch.setattr(converter, "get_calibre_version", lambda: "ebook-convert (calibre 9.1.0)")
        assert admin.cwa_get_package_versions() == ("v4.0.0-3-gabc1234 (source)", "v4.0.4", "9.1.0")
        monkeypatch.setattr(converter, "get_kepubify_version", lambda: "not installed")
        assert admin.cwa_get_package_versions()[1] == "not installed"

    def test_restart_and_shutdown(self, admin_client, stopped):
        resp = admin_client.post("/api/v1/admin/restart")
        assert resp.status_code == 202
        assert stopped == [("stop", True)]     # requests are still answered, so the databases stay open
        resp = admin_client.post("/api/v1/admin/shutdown")
        assert resp.status_code == 202
        assert stopped[-1] == ("stop", False)


@pytest.mark.unit
class TestDomains:
    URL = "/api/v1/admin/domains"

    def test_round_trip(self, admin_client, domains):
        from cps import helper, ub
        data = admin_client.get(self.URL).get_json()
        assert set(data) == {"allowed", "denied"}
        resp = admin_client.post(self.URL, json={"domain": " *.Example.ORG ", "allow": True})
        assert resp.status_code == 201, resp.get_data(as_text=True)
        entry = resp.get_json()
        assert entry["domain"] == "*.example.org" and entry["allow"] is True
        stored = ub.session.query(ub.Registration).filter(ub.Registration.id == entry["id"]).one()
        assert stored.domain == "%.example.org"
        resp = admin_client.post(self.URL, json={"domain": "spam?.test", "allow": False})
        denied = resp.get_json()
        assert resp.status_code == 201 and denied["allow"] is False
        data = admin_client.get(self.URL).get_json()
        assert entry in data["allowed"] and denied in data["denied"]
        assert helper.check_valid_domain("someone@mail.example.org")
        assert not helper.check_valid_domain("bob@spam1.test")

        resp = admin_client.patch("{}/{}".format(self.URL, denied["id"]), json={"domain": "junk.test"})
        assert resp.status_code == 200
        assert resp.get_json() == {"id": denied["id"], "domain": "junk.test", "allow": False}
        assert admin_client.delete("{}/{}".format(self.URL, denied["id"])).status_code == 204
        assert admin_client.delete("{}/{}".format(self.URL, denied["id"])).status_code == 404
        assert all(d["id"] != denied["id"] for d in admin_client.get(self.URL).get_json()["denied"])

    def test_an_underscore_is_a_plain_character(self, admin_client, domains):
        from cps import helper
        for domain, allow in (("*@example.org", True), ("spam_bot@*", False)):
            resp = admin_client.post(self.URL, json={"domain": domain, "allow": allow})
            assert resp.status_code == 201 and resp.get_json()["domain"] == domain
        shown = admin_client.get(self.URL).get_json()
        assert "spam_bot@*" in [entry["domain"] for entry in shown["denied"]]
        assert not helper.check_valid_domain("spam_bot@example.org")
        assert helper.check_valid_domain("spamxbot@example.org")

    def test_last_allowed_domain_restores_default(self, admin_client, domains):
        admin_client.post(self.URL, json={"domain": "only.test", "allow": True})
        for entry in admin_client.get(self.URL).get_json()["allowed"]:
            assert admin_client.delete("{}/{}".format(self.URL, entry["id"])).status_code == 204
        allowed = admin_client.get(self.URL).get_json()["allowed"]
        assert [d["domain"] for d in allowed] == ["*.*"]

    def test_validation(self, admin_client, domains):
        url = self.URL
        for body, code in [({"domain": "", "allow": True}, "invalid_domain"),
                           ({"domain": 5, "allow": True}, "invalid_domain"),
                           ({"domain": "x.test"}, "invalid_allow"),
                           ({"domain": "x.test", "allow": 1}, "invalid_allow"),
                           ({"domain": "x.test", "allow": True, "id": 3}, "unknown_field")]:
            resp = admin_client.post(url, json=body)
            assert resp.status_code == 400, body
            assert resp.get_json()["error"]["code"] == code, body
        assert admin_client.post(url, data="nope").status_code == 400
        first = admin_client.post(url, json={"domain": "dup.test", "allow": True}).get_json()
        resp = admin_client.post(url, json={"domain": "DUP.test", "allow": True})
        assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "domain_exists"
        # The same domain may be on the other list.
        assert admin_client.post(url, json={"domain": "dup.test", "allow": False}).status_code == 201
        other = admin_client.post(url, json={"domain": "other.test", "allow": True}).get_json()
        assert admin_client.patch("{}/{}".format(url, other["id"]), json={"domain": "dup.test"}).status_code == 409
        assert admin_client.patch("{}/{}".format(url, first["id"]), json={"domain": ""}).status_code == 400
        assert admin_client.patch("{}/{}".format(url, first["id"]), json={"allow": False}).status_code == 400
        assert admin_client.patch("{}/999999".format(url), json={"domain": "a.test"}).status_code == 404


class _FakeLdap:
    class LDAPException(Exception):
        pass

    def __init__(self, members, details, fail=None):
        self.members, self.details, self.fail = members, details, fail

    def get_group_members(self, group):
        if self.fail:
            raise self.LDAPException(self.fail)
        return self.members

    def get_object_details(self, user=None, query_filter=None):
        return self.details.get(user)


@pytest.fixture
def ldap_login(api_app, monkeypatch, created_users):
    from cps import config, constants
    monkeypatch.setattr(config, "config_login_type", constants.LOGIN_LDAP)
    monkeypatch.setattr(config, "config_ldap_user_object", "(uid=%s)")
    monkeypatch.setattr(config, "config_ldap_member_user_object", "")
    monkeypatch.setattr(config, "config_ldap_group_name", "readers")
    return created_users


@pytest.mark.unit
class TestLdapImport:
    URL = "/api/v1/admin/ldap/import"

    def test_import(self, admin_client, ldap_login, monkeypatch):
        from cps import services, ub
        ldap_login.extend(["ldap_anna", "ldap_bert"])
        fake = _FakeLdap(
            members=[b"uid=ldap_anna,ou=people,dc=example,dc=org", "ldap_bert", "reader", "ghost", "cn=nouid"],
            details={"ldap_anna": {"uid": [b"ldap_anna"], "mail": [b"anna@ldap.test", b"anna@kindle.com"]},
                     "ldap_bert": {"uid": [b"ldap_bert"]},
                     "reader": {"uid": [b"reader"], "mail": [b"reader@example.com"]}})
        monkeypatch.setattr(services, "ldap", fake)
        resp = admin_client.post(self.URL)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["imported"] == 2 and body["skipped"] == 1
        assert [f["user"] for f in body["failures"]] == ["ghost", "cn=nouid"]
        anna = ub.session.query(ub.User).filter(ub.User.name == "ldap_anna").one()
        assert anna.email == "anna@ldap.test" and anna.kindle_mail == "anna@kindle.com"
        assert ub.session.query(ub.User).filter(ub.User.name == "ldap_bert").one().email == "ldap_bert@email.com"

    def test_ldap_errors(self, admin_client, ldap_login, monkeypatch):
        from cps import services
        monkeypatch.setattr(services, "ldap", _FakeLdap([], {}, fail="server down"))
        resp = admin_client.post(self.URL)
        assert resp.status_code == 502
        assert resp.get_json()["error"] == {"code": "ldap_error", "message": "Error: server down"}
        monkeypatch.setattr(services, "ldap", _FakeLdap([], {}))
        assert admin_client.post(self.URL).get_json()["error"]["code"] == "ldap_error"

    def test_unavailable(self, admin_client, monkeypatch):
        from cps import config, constants, services
        monkeypatch.setattr(services, "ldap", _FakeLdap([], {}))
        monkeypatch.setattr(config, "config_login_type", constants.LOGIN_STANDARD)
        resp = admin_client.post(self.URL)
        assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "ldap_not_enabled"
        monkeypatch.setattr(services, "ldap", None)
        monkeypatch.setattr(config, "config_login_type", constants.LOGIN_LDAP)
        resp = admin_client.post(self.URL)
        assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "ldap_unavailable"


@pytest.mark.unit
class TestSchedule:
    URL = "/api/v1/admin/schedule"

    def test_round_trip(self, admin_client, saved_schedule):
        from cps import config
        data = admin_client.get(self.URL).get_json()
        assert set(data) == {"start_time", "duration", "tasks", "scheduler_available", "active_tasks"}
        assert set(data["tasks"]) == {"generate_book_covers", "metadata_backup", "reconnect"}
        resp = admin_client.patch(self.URL, json={"start_time": 23, "duration": 45,
                                                  "tasks": {"reconnect": not data["tasks"]["reconnect"]}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["start_time"] == 23 and body["duration"] == 45
        assert body["tasks"]["reconnect"] is (not data["tasks"]["reconnect"])
        assert body["tasks"]["metadata_backup"] == data["tasks"]["metadata_backup"]
        assert saved_schedule == ["end", ("register", not data["tasks"]["reconnect"])]
        config.load()
        assert config.schedule_start_time == 23 and config.schedule_duration == 45

    def test_validation(self, admin_client, saved_schedule):
        before = admin_client.get(self.URL).get_json()
        for body, code in [({"start_time": 24}, "invalid_start_time"), ({"start_time": "4"}, "invalid_start_time"),
                           ({"duration": 0}, "invalid_duration"), ({"duration": 61}, "invalid_duration"),
                           ({"tasks": {"reconnect": 1}}, "invalid_tasks"), ({"tasks": {"x": True}}, "invalid_tasks"),
                           ({"start_time": 5, "nope": 1}, "unknown_field")]:
            resp = admin_client.patch(self.URL, json=body)
            assert resp.status_code == 400, body
            assert resp.get_json()["error"]["code"] == code, body
        assert admin_client.patch(self.URL, data="nope").status_code == 400
        assert admin_client.get(self.URL).get_json() == before
        assert saved_schedule == []


class _FakeTask:
    def __init__(self, name, scheduled=True, stat=0, cancellable=True):
        self.id = name
        self.name = name
        self.scheduled = scheduled
        self.stat = stat
        self.is_cancellable = cancellable


@pytest.fixture
def fake_worker(monkeypatch):
    """A worker queue the schedule helpers read and write instead of the real one."""
    from cps import admin as classic, schedule
    from cps.services.worker import STAT_CANCELLED, STAT_ENDED, STAT_WAITING

    class Worker:
        def __init__(self):
            self.queued = []

        @property
        def tasks(self):
            return [(i, "admin", None, task, False) for i, task in enumerate(self.queued)]

        def end_task(self, task_id):
            for task in self.queued:
                if task.id == task_id and task.is_cancellable:
                    task.stat = STAT_CANCELLED if task.stat == STAT_WAITING else STAT_ENDED

    worker = Worker()

    class FakeWorkerThread:
        @staticmethod
        def get_instance():
            return worker

        @staticmethod
        def add(user, task, hidden=False):
            task.added_by = user
            worker.queued.append(task)

    monkeypatch.setattr(schedule, "WorkerThread", FakeWorkerThread)
    monkeypatch.setattr(schedule, "get_scheduled_tasks", lambda reconnect=True: [
        [lambda: _FakeTask("clean", scheduled=False), "delete temp", True],
        [lambda: _FakeTask("backup", scheduled=False), "backup metadata", False],
    ])
    monkeypatch.setitem(classic.feature_support, "scheduler", True)
    return worker


@pytest.mark.unit
class TestScheduleRunCancel:
    def test_run_now_queues_enabled_tasks_once(self, admin_client, fake_worker):
        resp = admin_client.post("/api/v1/admin/schedule/run")
        assert resp.status_code == 202, resp.get_data(as_text=True)
        assert resp.get_json() == {"started": ["delete temp", "backup metadata"]}
        assert [t.id for t in fake_worker.queued] == ["clean", "backup"]
        assert all(t.scheduled and t.added_by == "admin" for t in fake_worker.queued)
        assert admin_client.get("/api/v1/admin/schedule").get_json()["active_tasks"] == 2
        again = admin_client.post("/api/v1/admin/schedule/run")
        assert again.status_code == 409 and again.get_json()["error"]["code"] == "already_running"
        assert len(fake_worker.queued) == 2

    def test_cancel_stops_only_active_scheduled_tasks(self, admin_client, fake_worker):
        from cps.services.worker import STAT_CANCELLED, STAT_ENDED, STAT_FINISH_SUCCESS, STAT_STARTED
        waiting, running = _FakeTask("waiting"), _FakeTask("running", stat=STAT_STARTED)
        done = _FakeTask("done", stat=STAT_FINISH_SUCCESS)
        upload = _FakeTask("upload", scheduled=False)
        fake_worker.queued.extend([waiting, running, done, upload])
        resp = admin_client.post("/api/v1/admin/schedule/cancel")
        assert resp.status_code == 200 and resp.get_json() == {"cancelled": 2}
        assert waiting.stat == STAT_CANCELLED and running.stat == STAT_ENDED
        assert done.stat == STAT_FINISH_SUCCESS and upload.stat == 0
        assert admin_client.get("/api/v1/admin/schedule").get_json()["active_tasks"] == 0
        assert admin_client.post("/api/v1/admin/schedule/cancel").get_json() == {"cancelled": 0}
        # Once nothing is active, a new run is allowed again.
        assert admin_client.post("/api/v1/admin/schedule/run").status_code == 202

    def test_run_without_scheduler(self, admin_client, fake_worker, monkeypatch):
        from cps import admin as classic
        monkeypatch.setitem(classic.feature_support, "scheduler", False)
        resp = admin_client.post("/api/v1/admin/schedule/run")
        assert resp.status_code == 503 and resp.get_json()["error"]["code"] == "scheduler_unavailable"
        assert fake_worker.queued == []

    def test_csrf_enforced(self, admin_client, csrf_enabled, fake_worker):
        for url in ("/api/v1/admin/schedule/run", "/api/v1/admin/schedule/cancel"):
            assert admin_client.post(url).status_code == 400, url
        assert fake_worker.queued == []


@pytest.mark.unit
class TestUpdate:
    @staticmethod
    def _releases(monkeypatch, tags, fail=False):
        from cps import cwa_release
        calls = []

        def fetch():
            calls.append(1)
            if fail:
                raise requests.ConnectionError("offline")
            return [{"version": t, "name": t, "published_at": "2026-12-01T00:00:00Z",
                     "url": "https://example.org/" + t, "notes": "notes for " + t} for t in tags]
        monkeypatch.setattr(cwa_release, "_fetch", fetch)
        return calls

    def test_cwa_update_notice(self, admin_client, monkeypatch):
        from cps import constants
        monkeypatch.setattr(constants, "INSTALLED_VERSION", "v3.0.0")
        self._releases(monkeypatch, ["v3.1.0", "v3.0.1", "v3.0.0", "v2.9.0"])
        data = admin_client.get("/api/v1/admin/update").get_json()
        assert data["updater_available"] is False
        assert data["state"] == "update_available" and data["update_available"] is True
        assert (data["current_version"], data["latest_version"]) == ("v3.0.0", "v3.1.0")
        # Notes for every release between the installed one and the newest.
        assert [r["version"] for r in data["releases"]] == ["v3.1.0", "v3.0.1"]
        assert data["releases"][0]["notes"] == "notes for v3.1.0"
        resp = admin_client.post("/api/v1/admin/update")
        assert resp.status_code == 501
        assert resp.get_json()["error"]["code"] == "updater_disabled"

    def test_up_to_date_and_ahead(self, admin_client, monkeypatch):
        from cps import constants
        self._releases(monkeypatch, ["3.0.0"])
        monkeypatch.setattr(constants, "INSTALLED_VERSION", "v3.0.0")
        data = admin_client.get("/api/v1/admin/update").get_json()
        assert data["state"] == "up_to_date" and data["releases"] == []
        # A newer build than the newest release is not an "update" to the older one.
        monkeypatch.setattr(constants, "INSTALLED_VERSION", "v3.2.0")
        data = admin_client.get("/api/v1/admin/update").get_json()
        assert data["state"] == "ahead" and data["update_available"] is False

    def test_failed_check_is_not_up_to_date(self, admin_client, monkeypatch):
        from cps import constants, cwa_release
        monkeypatch.setattr(constants, "INSTALLED_VERSION", "v3.0.0")
        self._releases(monkeypatch, [], fail=True)
        data = admin_client.get("/api/v1/admin/update").get_json()
        assert data["state"] == "check_failed" and data["update_available"] is False
        assert "GitHub" in data["error"]
        # What the daily check found still counts when GitHub can't be reached now.
        cwa_release._write_daily({"at": 1.0, "ok": True, "version": "v3.0.5"})
        data = admin_client.get("/api/v1/admin/update").get_json()
        assert data["state"] == "update_available" and data["latest_version"] == "v3.0.5"

    def test_switched_off_asks_only_on_check_again(self, admin_client, monkeypatch):
        from cps import constants, cwa_release
        monkeypatch.setattr(constants, "INSTALLED_VERSION", "v3.0.0")
        monkeypatch.setattr(cwa_release, "daily_check_wanted", lambda: False)
        calls = self._releases(monkeypatch, ["v3.0.0"])
        assert admin_client.get("/api/v1/admin/update").get_json()["state"] == "checks_off"
        assert calls == []
        assert admin_client.get("/api/v1/admin/update?force=1").get_json()["state"] == "up_to_date"
        assert len(calls) == 1

    def test_notice_uses_the_daily_check_and_asks_nobody(self, admin_client, monkeypatch):
        from cps import constants, cwa_release
        monkeypatch.setattr(constants, "INSTALLED_VERSION", "v3.0.0")
        calls = self._releases(monkeypatch, ["v3.1.0"])
        assert admin_client.get("/api/v1/admin/update?notice=1").get_json()["update_available"] is False
        cwa_release._write_daily({"at": 1.0, "ok": True, "version": "v3.0.5"})
        data = admin_client.get("/api/v1/admin/update?notice=1").get_json()
        assert data["update_available"] is True and data["latest_version"] == "v3.0.5"
        assert calls == []

    def test_check_again_bypasses_cache(self, admin_client, monkeypatch):
        from cps import constants, cwa_release
        monkeypatch.setattr(constants, "INSTALLED_VERSION", "v3.0.0")
        calls = self._releases(monkeypatch, ["v3.0.0"])
        admin_client.get("/api/v1/admin/update")
        admin_client.get("/api/v1/admin/update")
        assert len(calls) == 1
        monkeypatch.setitem(cwa_release._cache, "at", cwa_release._cache["at"] - 120)
        admin_client.get("/api/v1/admin/update?force=1")
        assert len(calls) == 2

    def test_notes_rendered_and_sanitized(self):
        from cps.cwa_release import notes_html
        html = notes_html("## Fixes\n\n* **Kobo** [issue](https://example.org/1)\n<script>x()</script>"
                          "\n[bad](javascript:alert(1)) ![img](https://example.org/i.png)")
        assert "<h2>Fixes</h2>" in html and "<strong>Kobo</strong>" in html
        assert 'target="_blank" rel="noopener noreferrer" href="https://example.org/1"' in html
        assert "<script" not in html and "javascript:" not in html and "<img" not in html

    def test_version_order(self):
        from cps.cwa_release import compare_versions
        assert compare_versions("v4.0.10", "v4.0.9") == 1
        assert compare_versions("4.1.0-beta1", "v4.1.0") == -1
        assert compare_versions("V4.0.8", "4.0.8") == 0
        assert compare_versions("dev", "4.0.8") is None

    def test_builtin_updater(self, admin_client, monkeypatch):
        from cps import admin as classic, updater_thread
        calls = []
        monkeypatch.setitem(classic.feature_support, "updater", True)
        monkeypatch.setattr(updater_thread, "get_available_updates",
                            lambda method: json.dumps({"update": True, "success": True, "message": "new"}))
        monkeypatch.setattr(updater_thread, "resume", lambda: calls.append("resume"))
        monkeypatch.setattr(updater_thread, "get_update_status", lambda: 1)
        data = admin_client.get("/api/v1/admin/update").get_json()
        assert data == {"updater_available": True, "status": {"update": True, "success": True, "message": "new"}}
        resp = admin_client.post("/api/v1/admin/update")
        assert resp.status_code == 202
        assert resp.get_json() == {"started": True, "status": 1}
        assert calls == ["resume"]


@pytest.mark.unit
class TestGmail:
    URL = "/api/v1/admin/mail/gmail/authorize"

    @pytest.fixture
    def saved_gmail(self, api_app):
        from cps import config
        saved = (dict(config.mail_gmail_token or {}), config.mail_server_type)
        yield
        config.mail_gmail_token, config.mail_server_type = saved
        config.save()

    def test_refresh_stored_sign_in(self, admin_client, monkeypatch, saved_gmail):
        from cps import config, services
        seen = []

        def fake_setup(token, interactive=True):
            seen.append((dict(token), interactive))
            return {"token": "t2", "refresh_token": "r", "email": "bot@gmail.com"}
        monkeypatch.setattr(services.gmail, "setup_gmail", fake_setup)
        config.mail_gmail_token = {"token": "t1", "refresh_token": "r"}
        resp = admin_client.post(self.URL)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["authorized"] is True and body["email"] == "bot@gmail.com"
        assert body["mail"]["server_type"] == "gmail" and body["mail"]["gmail_authorized"] is True
        assert "t2" not in resp.get_data(as_text=True)
        assert seen == [({"token": "t1", "refresh_token": "r"}, False)]
        assert config.mail_gmail_token["token"] == "t2"

    def test_first_sign_in(self, admin_client, monkeypatch, saved_gmail, tmp_path):
        from datetime import datetime
        from types import SimpleNamespace
        from urllib.parse import parse_qs, urlsplit
        from cps import config, services
        gmail = services.gmail
        monkeypatch.setattr(gmail, "CONFIG_DIR", str(tmp_path))
        (tmp_path / "gmail.json").write_text(json.dumps({"installed": {
            "client_id": "id", "client_secret": "s", "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token"}}))
        config.mail_gmail_token = {}
        body = admin_client.post(self.URL).get_json()
        assert body["authorized"] is False
        asked = parse_qs(urlsplit(body["consent_url"]).query)
        assert asked["redirect_uri"] == ["http://localhost"] and asked["access_type"] == ["offline"]
        state = asked["state"][0]

        finish = lambda address: admin_client.post(self.URL.replace("authorize", "finish"), json={"address": address})
        assert finish("http://localhost/").get_json()["error"]["code"] == "gmail_refused"
        assert finish("http://localhost/?error=access_denied").status_code == 400
        assert finish("http://localhost/?state=other&code=abc").status_code == 400
        assert not config.mail_gmail_token

        seen = {}

        def fetch_token(flow, code):
            seen.update(code=code, verifier=flow.code_verifier, redirect=flow.redirect_uri)
        creds = SimpleNamespace(token="t1", refresh_token="r1", token_uri="u", client_id="id", client_secret="s",
                                scopes=gmail.SCOPES, expiry=datetime(2030, 1, 1))
        monkeypatch.setattr(gmail.InstalledAppFlow, "fetch_token", fetch_token)
        monkeypatch.setattr(gmail.InstalledAppFlow, "credentials", creds)
        monkeypatch.setattr(gmail, "get_user_info", lambda c: "bot@gmail.com")
        resp = finish(" http://localhost/?state={}&code=abc&scope=x ".format(state))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["email"] == "bot@gmail.com" and "r1" not in resp.get_data(as_text=True)
        assert seen["code"] == "abc" and seen["redirect"] == "http://localhost" and seen["verifier"]
        assert config.mail_gmail_token["refresh_token"] == "r1"
        # used up
        assert finish("http://localhost/?state={}&code=abc".format(state)).status_code == 400

    def test_first_sign_in_not_started(self, admin_client, monkeypatch, saved_gmail, tmp_path):
        from cps import config, services
        gmail = services.gmail
        monkeypatch.setattr(gmail, "CONFIG_DIR", str(tmp_path))
        config.mail_gmail_token = {}
        resp = admin_client.post(self.URL)
        assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "gmail_not_configured"
        (tmp_path / "gmail.json").write_text("{}")
        assert admin_client.post(self.URL).get_json()["error"]["code"] == "gmail_error"
        assert not config.mail_gmail_token

        def broken(token, interactive=True):
            raise RuntimeError("invalid_grant")
        monkeypatch.setattr(gmail, "setup_gmail", broken)
        assert admin_client.post(self.URL).get_json()["error"]["code"] == "gmail_error"
        monkeypatch.setattr(services, "gmail", None)
        assert admin_client.post(self.URL).status_code == 501

    def test_valid_token_kept(self):
        from datetime import datetime, timedelta
        from cps.services import gmail
        token = {"token": "t", "refresh_token": "r", "token_uri": "https://oauth2.googleapis.com/token",
                 "client_id": "c", "client_secret": "s", "scopes": gmail.SCOPES,
                 "expiry": (datetime.utcnow() + timedelta(hours=1)).isoformat(), "email": "bot@gmail.com"}
        assert gmail.setup_gmail(token) == token


@pytest.mark.unit
class TestConfigReload:
    def test_load_reverts_after_commit(self, api_app, saved_config):
        # Regression: a commit on the settings session expired the row and load() then
        # restored nothing, so a rejected value stayed in memory.
        from cps import config
        title = config.config_calibre_web_title
        config.config_calibre_web_title = "never saved"
        config._session.commit()
        config.load()
        assert config.config_calibre_web_title == title

    def test_rejected_save_does_not_block_next(self, admin_client, saved_config):
        from cps import config
        resp = admin_client.patch("/api/v1/admin/config", json={"features": {"register_email": True}})
        assert resp.status_code == 200
        resp = admin_client.patch("/api/v1/admin/config", json={"server": {"keyfile": "/no/such/key"}})
        assert resp.status_code == 400
        assert config.config_keyfile in ("", None)
        resp = admin_client.patch("/api/v1/admin/config", json={"features": {"register_email": False}})
        assert resp.status_code == 200, resp.get_data(as_text=True)


@pytest.fixture
def saved_sign_in(api_app, stopped):
    """Restore the login type, OAuth redirect host and the oauthProvider rows."""
    from cps import config, ub
    attrs = ["config_login_type", "config_oauth_redirect_host", "config_ldap_provider_url",
             "config_ldap_port", "config_ldap_dn", "config_ldap_user_object",
             "config_ldap_authentication", "config_ldap_member_user_object",
             "config_ldap_group_object_filter"]
    saved = {a: getattr(config, a) for a in attrs}
    columns = [c.name for c in ub.OAuthProvider.__table__.columns if c.name != "id"]
    rows = {r.id: {c: getattr(r, c) for c in columns} for r in ub.session.query(ub.OAuthProvider)}
    yield stopped
    for row_id, values in rows.items():
        ub.session.query(ub.OAuthProvider).filter(ub.OAuthProvider.id == row_id).update(values)
    ub.session.commit()
    for attr, value in saved.items():
        setattr(config, attr, value)
    config.save()


@pytest.mark.unit
class TestSignInConfig:
    URL = "/api/v1/admin/config"

    def test_oauth_round_trip(self, admin_client, saved_sign_in):
        from cps import config, constants, ub
        data = admin_client.get(self.URL).get_json()
        if not data["login"]["oauth_available"]:
            pytest.skip("OAuth support is not installed")
        resp = admin_client.patch(self.URL, json={
            "login": {"type": "oauth"},
            "oauth": {"redirect_host": "https://books.example.org",
                      "providers": {"github": {"client_id": "gh-id", "client_secret": "gh-secret-789"},
                                    "generic": {"client_id": "oidc-id", "client_secret": "oidc-secret",
                                                "scope": "openid email",
                                                "login_button": "Sign in with SSO"}}}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert "gh-secret-789" not in resp.get_data(as_text=True)
        assert "oidc-secret" not in resp.get_data(as_text=True)
        assert body["restart_required"] is True and ("stop", True) in saved_sign_in
        assert config.config_login_type == constants.LOGIN_OAUTH
        assert body["config"]["login"]["type"] == "oauth"
        assert body["config"]["oauth"]["redirect_host"] == "https://books.example.org"
        providers = {p["provider"]: p for p in body["config"]["oauth"]["providers"]}
        assert providers["github"]["client_id"] == "gh-id"
        assert providers["github"]["client_secret_set"] is True and providers["github"]["active"] is True
        assert "client_secret" not in providers["github"]
        assert providers["generic"]["scope"] == "openid email"
        assert providers["generic"]["login_button"] == "Sign in with SSO"
        assert providers["generic"]["client_secret_set"] is True
        assert providers["google"]["active"] is False

        # An empty secret keeps the stored one; a new client id still saves.
        resp = admin_client.patch(self.URL, json={"oauth": {"providers": {
            "github": {"client_id": "gh-id-2", "client_secret": ""},
            "generic": {"client_secret": ""}}}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        github = ub.session.query(ub.OAuthProvider).filter_by(provider_name="github").one()
        assert github.oauth_client_id == "gh-id-2" and github.oauth_client_secret == "gh-secret-789"
        generic = ub.session.query(ub.OAuthProvider).filter_by(provider_name="generic").one()
        assert generic.oauth_client_secret == "oidc-secret"

        # Clearing the client id deactivates the provider.
        resp = admin_client.patch(self.URL, json={"oauth": {"providers": {"github": {"client_id": ""}}}})
        providers = {p["provider"]: p for p in resp.get_json()["config"]["oauth"]["providers"]}
        assert providers["github"]["active"] is False

        resp = admin_client.patch(self.URL, json={"login": {"type": "standard"}})
        assert resp.status_code == 200
        assert config.config_login_type == constants.LOGIN_STANDARD

    def test_oauth_validation(self, admin_client, saved_sign_in):
        for body in [{"oauth": {"providers": {"github": {"scope": "x"}}}},
                     {"oauth": {"providers": {"generic": {"client_id": 5}}}},
                     {"oauth": {"redirect_host": 1}}, {"oauth": {"other": "x"}},
                     {"login": {"type": "standard", "extra": 1}}, {"login": {"type": 0}}]:
            resp = admin_client.patch(self.URL, json=body)
            assert resp.status_code == 400, body

    def test_ldap_unavailable(self, admin_client, saved_sign_in, monkeypatch):
        from cps import admin as classic, config, constants
        monkeypatch.setitem(classic.feature_support, "ldap", False)
        before = config.config_login_type
        resp = admin_client.patch(self.URL, json={"login": {"type": "ldap"}})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "unavailable"
        assert config.config_login_type == before
        assert admin_client.get(self.URL).get_json()["login"]["ldap_available"] is False

    def test_ldap_settings_validated(self, admin_client, saved_sign_in, monkeypatch):
        # python-ldap is optional; the classic validation runs whenever LDAP login is chosen.
        from cps import admin as classic, config, constants
        monkeypatch.setitem(classic.feature_support, "ldap", True)
        resp = admin_client.patch(self.URL, json={"login": {"type": "ldap"},
                                                  "ldap": {"provider_url": "", "dn": ""}})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "invalid_config"
        assert config.config_login_type != constants.LOGIN_LDAP
        resp = admin_client.patch(self.URL, json={
            "login": {"type": "ldap"},
            "ldap": {"provider_url": "ldap://ldap.example.org/", "port": 389, "dn": "dc=example,dc=org",
                     "user_object": "(uid=%s)", "authentication": constants.LDAP_AUTH_ANONYMOUS,
                     "member_user_object": "", "group_object_filter": ""}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()["config"]
        assert body["login"]["type"] == "ldap"
        assert body["ldap"]["provider_url"] == "ldap.example.org"
        assert config.config_ldap_user_object == "(uid=%s)"
        resp = admin_client.patch(self.URL, json={"ldap": {"user_object": "(uid=x)"}})
        assert resp.status_code == 400


@pytest.mark.unit
class TestUserBulk:
    def _ids(self, client, *names):
        ids = []
        for name in names:
            resp = _create(client, name)
            assert resp.status_code == 201, resp.get_data(as_text=True)
            ids.append(resp.get_json()["id"])
        return ids

    def test_list_sort_and_options(self, admin_client, created_users):
        created_users.extend(["bulk_b", "bulk_a"])
        self._ids(admin_client, "bulk_b", "bulk_a")
        items = admin_client.get("/api/v1/admin/users?q=bulk_&sort=name&order=asc").get_json()["items"]
        assert [u["name"] for u in items] == ["bulk_a", "bulk_b"]
        items = admin_client.get("/api/v1/admin/users?q=bulk_&sort=name&order=desc").get_json()["items"]
        assert [u["name"] for u in items] == ["bulk_b", "bulk_a"]
        assert admin_client.get("/api/v1/admin/users?sort=password").status_code == 400
        page = admin_client.get("/api/v1/admin/users?q=bulk_&per_page=1&page=2").get_json()
        assert page["total"] == 2 and len(page["items"]) == 1
        options = admin_client.get("/api/v1/admin/users/options").get_json()
        assert "en" in options["locales"] and options["languages"][0]["code"] == "all"
        assert "admin" in options["roles"] and "hot" in options["sidebar"]

    def test_table_settings_round_trip(self, admin_client):
        assert admin_client.put("/api/v1/admin/users/table-settings", json={"columns": {"email": False}}) \
            .get_json() == {"columns": {"email": False}}
        assert admin_client.get("/api/v1/admin/users/table-settings").get_json()["columns"] == {"email": False}
        assert admin_client.put("/api/v1/admin/users/table-settings", json={"columns": []}).status_code == 400

    def test_bulk_update(self, admin_client, created_users):
        created_users.extend(["bulk_c", "bulk_d"])
        ids = self._ids(admin_client, "bulk_c", "bulk_d")
        admin_client.patch("/api/v1/admin/users/{}".format(ids[0]), json={"denied_tags": ["Old", "Keep"]})
        resp = admin_client.post("/api/v1/admin/users/bulk", json={"user_ids": ids, "changes": {
            "roles": {"upload": True}, "sidebar": {"hot": False}, "locale": "en", "default_language": "all",
            "denied_tags": {"add": ["New"], "remove": ["Old"]}, "allowed_column_values": ["x"],
            "kobo_only_shelves_sync": True}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["updated"] == 2
        first, second = (admin_client.get("/api/v1/admin/users/{}".format(i)).get_json() for i in ids)
        assert first["denied_tags"] == ["Keep", "New"] and second["denied_tags"] == ["New"]
        for user in (first, second):
            assert user["role"]["upload"] is True and user["sidebar"]["hot"] is False
            assert user["allowed_column_values"] == ["x"] and user["kobo_only_shelves_sync"] is True

    def test_bulk_update_rejects(self, admin_client, created_users):
        created_users.append("bulk_e")
        ids = self._ids(admin_client, "bulk_e")
        post = lambda body: admin_client.post("/api/v1/admin/users/bulk", json=body)  # noqa: E731
        assert post({"user_ids": [], "changes": {"locale": "en"}}).status_code == 400
        assert post({"user_ids": ids, "changes": {"name": "x"}}).get_json()["error"]["code"] == "invalid_changes"
        assert post({"user_ids": ids + [99999], "changes": {"locale": "en"}}).status_code == 404
        assert post({"user_ids": ids, "changes": {"locale": "xx"}}).get_json()["error"]["code"] == "invalid_locale"
        from cps import ub
        admins = [u.id for u in ub.session.query(ub.User).all() if u.role_admin()]
        resp = post({"user_ids": admins, "changes": {"roles": {"admin": False}}})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "last_admin"
        assert admin_client.get("/api/v1/admin/users/{}".format(admins[0])).get_json()["role"]["admin"] is True
        # all-or-nothing: a refusal leaves every selected user unchanged
        resp = post({"user_ids": ids, "changes": {"roles": {"upload": True}, "locale": "xx"}})
        assert resp.status_code == 400
        assert admin_client.get("/api/v1/admin/users/{}".format(ids[0])).get_json()["role"]["upload"] is False

    def test_bulk_delete(self, admin_client, created_users):
        created_users.extend(["bulk_f", "bulk_g"])
        ids = self._ids(admin_client, "bulk_f", "bulk_g")
        from cps import ub
        me = ub.session.query(ub.User).filter(ub.User.name == "admin").one().id
        resp = admin_client.post("/api/v1/admin/users/bulk-delete", json={"user_ids": ids + [me, 99999]})
        assert resp.status_code == 200
        data = resp.get_json()
        assert sorted(data["deleted"]) == sorted(ids)
        assert {e["code"] for e in data["errors"]} == {"self", "not_found"}
        assert admin_client.get("/api/v1/admin/users/{}".format(ids[0])).status_code == 404
        assert admin_client.post("/api/v1/admin/users/bulk-delete", json={"user_ids": "x"}).status_code == 400

    def test_bulk_requires_admin(self, reader_client):
        assert reader_client.post("/api/v1/admin/users/bulk",
                                  json={"user_ids": [1], "changes": {"locale": "en"}}).status_code == 403
        assert reader_client.post("/api/v1/admin/users/bulk-delete", json={"user_ids": [1]}).status_code == 403


@pytest.mark.parametrize("login, expected", [("", []), ("user", [("user", "secret")])])
def test_smtp_auth_only_with_a_login(api_app, monkeypatch, login, expected):
    """#1141: a relay without authentication; a stored password alone must not trigger AUTH."""
    from email.message import EmailMessage
    from cps.tasks import mail as mail_task
    logins = []

    class _SMTP:
        def __init__(self, *a, **k): pass
        def set_debuglevel(self, *a): pass
        def starttls(self, **k): pass
        def login(self, *a): logins.append(a)
        def sendmail(self, *a): pass
        def quit(self): pass

    monkeypatch.setattr(mail_task, "Email", _SMTP)
    from types import SimpleNamespace
    task = SimpleNamespace(recipient="reader@example.com", _handleSuccess=lambda: None, _progress=0, settings={
        "mail_server": "relay", "mail_port": 25, "mail_use_ssl": 0,
        "mail_login": login, "mail_password_e": "secret", "mail_from": "cwa@example.com"})
    msg = EmailMessage()
    msg["Subject"] = "t"
    mail_task.TaskEmail.send_standard_email(task, msg)
    assert logins == expected


def test_long_attachment_name_is_sent_as_one_plain_parameter(api_app):
    """#1309: no RFC 2231 continuations (filename*0*=), which PocketBook's mail service ignores."""
    from io import StringIO
    from email.generator import Generator
    from types import SimpleNamespace
    from cps.tasks import mail as mail_task
    name = "Darksight Dare_ A Penric & Desdemona Novella - Lois McMaster Bujold.epub"
    task = SimpleNamespace(
        settings={"mail_from": "cwa@example.com"}, recipient="reader@pbsync.com", subject="Send to eReader",
        text="Book", attachment=name, filepath="Lois McMaster Bujold/Darksight Dare (9)",
        _get_attachment=lambda path, filename: b"PK" * 200, _attachment_name=lambda: name,
        get_msgid_domain=lambda: "example.com", _handleError=lambda msg: None)
    msg = mail_task.TaskEmail.prepare_message(task)
    fp = StringIO()
    Generator(fp, mangle_from_=False).flatten(msg)
    raw = fp.getvalue()
    assert f'filename="{name}"' in raw
    assert "filename*0" not in raw
    assert max(len(line) for line in raw.splitlines()) < 998
    assert msg.as_bytes().count(b'filename="') == 1
