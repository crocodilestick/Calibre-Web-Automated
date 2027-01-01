# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1 gate, error format and session auth."""

import re

import pytest

from conftest import _add_user, login


@pytest.mark.unit
class TestGate:
    def test_health_is_public(self, client):
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        assert resp.get_json() == {"status": "ok", "api": "v1"}

    def test_protected_route_returns_json_401_not_redirect(self, client):
        resp = client.get("/api/v1/books")
        assert resp.status_code == 401
        assert resp.get_json()["error"]["code"] == "unauthorized"

    def test_unknown_route_is_json_404(self, admin_client):
        resp = admin_client.get("/api/v1/nope")
        assert resp.status_code == 404
        assert resp.get_json()["error"]["code"] == "not_found"

    def test_responses_are_private(self, client):
        resp = client.get("/api/v1/health")
        assert resp.headers["Cache-Control"] == "private, no-store"
        assert "Cookie" in resp.headers["Vary"]

    def test_cross_site_post_is_rejected(self, admin_client):
        resp = admin_client.post("/api/v1/auth/logout", headers={"Origin": "https://evil.example"})
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "cross_site_request"

    def test_lookalike_origin_is_rejected(self, admin_client):
        resp = admin_client.post("/api/v1/auth/logout", headers={"Origin": "http://localhost.evil.example"})
        assert resp.status_code == 403

    def test_same_origin_post_is_allowed(self, admin_client):
        resp = admin_client.post("/api/v1/auth/logout", headers={"Origin": "http://localhost"})
        assert resp.status_code == 204


@pytest.mark.unit
class TestAuth:
    def test_login_returns_user(self, client):
        data = login(client, "admin").get_json()
        assert data["name"] == "admin"
        assert data["role"]["admin"] is True
        assert data["anonymous"] is False

    def test_me_after_login(self, client):
        login(client, "reader")
        data = client.get("/api/v1/auth/me").get_json()
        assert data["name"] == "reader"
        assert data["role"]["admin"] is False

    def test_me_when_logged_out(self, client):
        assert client.get("/api/v1/auth/me").status_code == 401

    def test_wrong_password(self, client):
        resp = client.post("/api/v1/auth/login", json={"username": "admin", "password": "nope"})
        assert resp.status_code == 401
        assert resp.get_json()["error"]["code"] == "invalid_credentials"

    def test_guest_cannot_log_in(self, client):
        resp = client.post("/api/v1/auth/login", json={"username": "Guest", "password": ""})
        assert resp.status_code == 401

    def test_username_is_case_insensitive(self, client):
        assert client.post("/api/v1/auth/login",
                           json={"username": " ADMIN ", "password": "admin123"}).status_code == 200

    def test_non_string_fields_fail_cleanly(self, client):
        resp = client.post("/api/v1/auth/login", json={"username": ["admin"], "password": 5})
        assert resp.status_code == 401

    def test_logout_ends_session(self, client):
        login(client, "admin")
        assert client.post("/api/v1/auth/logout").status_code == 204
        assert client.get("/api/v1/books").status_code == 401

    def test_standard_login_can_be_disabled(self, client):
        from cps import config
        config.config_disable_standard_login = True
        try:
            resp = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
        finally:
            config.config_disable_standard_login = False
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "standard_login_disabled"

    def test_auth_config(self, client):
        data = client.get("/api/v1/auth/config").get_json()
        assert data["login_type"] == "standard"
        assert data["standard_login"] is True
        assert data["oauth_providers"] == []


@pytest.mark.unit
class TestCsrf:
    def test_post_without_token_is_rejected(self, client, csrf_enabled):
        resp = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "bad_request"

    def test_expired_token_is_csrf_failed(self, client, csrf_enabled, monkeypatch):
        from flask_wtf.csrf import CSRFError
        from cps.api import cwa as api

        def expired(*_args, **_kwargs):
            raise CSRFError("The CSRF token has expired.")

        monkeypatch.setattr("flask_wtf.csrf.CSRFProtect.protect", expired)
        resp = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "csrf_failed"
        assert resp.content_type.startswith("application/json")

    def test_post_with_token_from_csrf_endpoint(self, client, csrf_enabled):
        token = client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
        assert re.fullmatch(r"[\w.\-]+", token)
        resp = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"},
                           headers={"X-CSRFToken": token})
        assert resp.status_code == 200


@pytest.fixture
def profile_user(api_app):
    """A throwaway user with the change-password role, removed again afterwards."""
    from cps import constants, ub
    user = _add_user(ub, "profiler", role=constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_PASSWD)
    yield user.id
    ub.session.rollback()
    ub.session.query(ub.User).filter(ub.User.id == user.id).delete()
    ub.session.commit()


@pytest.mark.unit
class TestProfile:
    def test_get_profile(self, client, profile_user):
        login(client, "profiler")
        data = client.get("/api/v1/auth/me/profile").get_json()
        assert data["name"] == "profiler"
        assert data["profile"]["email"] == "profiler@example.com"
        assert data["profile"]["can_change_password"] is True
        assert data["profile"]["can_rename"] is False
        assert "en" in data["options"]["locales"]
        assert {"code": "eng", "name": "English"} in data["options"]["languages"]

    def test_requires_login(self, client):
        assert client.patch("/api/v1/auth/me", json={"email": "x@example.com"}).status_code == 401
        assert client.get("/api/v1/auth/me/profile").status_code == 401

    def test_update_fields(self, client, profile_user):
        login(client, "profiler")
        locales = client.get("/api/v1/auth/me/profile").get_json()["options"]["locales"]
        locale = next((code for code in locales if code != "en"), "en")
        resp = client.patch("/api/v1/auth/me", json={
            "email": "new@example.com", "kindle_mail": "me@kindle.com", "kindle_mail_subject": "  Hi  ",
            "locale": locale, "default_language": "eng", "auto_send_enabled": True,
            "sidebar": {"hot": False, "detail_random": True}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        data = resp.get_json()
        assert data["name"] == "profiler" and data["locale"] == locale
        assert data["sidebar"]["hot"] is False
        p = data["profile"]
        assert p["email"] == "new@example.com"
        assert p["kindle_mail"] == "me@kindle.com"
        assert p["kindle_mail_subject"] == "Hi"
        assert p["default_language"] == "eng"
        assert p["auto_send_enabled"] is True
        assert p["sidebar"]["detail_random"] is True
        assert client.get("/api/v1/auth/me").get_json()["locale"] == locale

    def test_invalid_values(self, client, profile_user):
        login(client, "profiler")
        for body, code in (({"email": "not-an-email"}, "invalid_email"),
                           ({"email": ""}, "invalid_email"),
                           ({"locale": "xx"}, "invalid_locale"),
                           ({"default_language": "zzz"}, "invalid_default_language"),
                           ({"sidebar": {"bogus": True}}, "invalid_sidebar"),
                           ({"auto_send_enabled": "yes"}, "invalid_auto_send_enabled")):
            resp = client.patch("/api/v1/auth/me", json=body)
            assert resp.status_code == 400, body
            assert resp.get_json()["error"]["code"] == code

    def test_email_taken(self, client, profile_user):
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={"email": "reader@example.com"})
        assert resp.status_code == 409
        assert resp.get_json()["error"]["code"] == "email_taken"

    def test_non_admin_cannot_rename(self, client, profile_user):
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={"name": "renamed"})
        assert resp.status_code == 403
        # Sending the unchanged name is fine (a form may echo it back).
        assert client.patch("/api/v1/auth/me", json={"name": "profiler"}).status_code == 200

    def test_change_password(self, client, profile_user):
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={"current_password": "wrong", "new_password": "NewPass1!x"})
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "wrong_password"
        resp = client.patch("/api/v1/auth/me", json={"current_password": "secret123", "new_password": "NewPass1!x"})
        assert resp.status_code == 200
        client.post("/api/v1/auth/logout")
        login(client, "profiler", "NewPass1!x")

    def test_password_policy(self, client, profile_user):
        from cps import config
        login(client, "profiler")
        saved = config.config_password_policy, config.config_password_min_length
        config.config_password_policy, config.config_password_min_length = True, 20
        try:
            resp = client.patch("/api/v1/auth/me", json={"current_password": "secret123", "new_password": "short1"})
        finally:
            config.config_password_policy, config.config_password_min_length = saved
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "password_policy"

    def test_password_needs_role(self, client):
        login(client, "reader")
        resp = client.patch("/api/v1/auth/me", json={"current_password": "secret123", "new_password": "x"})
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "forbidden"

    def test_guest_cannot_edit(self, client):
        from cps import config
        config.config_anonbrowse = 1
        try:
            resp = client.patch("/api/v1/auth/me", json={"kindle_mail": ""})
        finally:
            config.config_anonbrowse = 0
        assert resp.status_code == 403

    def test_profile_extras_defaults(self, client, profile_user):
        login(client, "profiler")
        p = client.get("/api/v1/auth/me/profile").get_json()["profile"]
        assert p["kobo_token_exists"] is False
        assert p["kobo_only_shelves_sync"] is False
        assert p["hardcover_token_set"] is False
        assert "hardcover_token" not in p
        assert p["oauth_enabled"] is False and p["oauth_providers"] == []

    def test_hardcover_token(self, client, profile_user):
        from cps import ub
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={"hardcover_token": "Bearer abc123"})
        assert resp.status_code == 200
        assert resp.get_json()["profile"]["hardcover_token_set"] is True
        assert "abc123" not in resp.get_data(as_text=True)
        assert ub.session.query(ub.User).get(profile_user).hardcover_token == "abc123"
        # Absent keeps it, empty clears it.
        client.patch("/api/v1/auth/me", json={"kindle_mail_subject": "x"})
        assert client.get("/api/v1/auth/me/profile").get_json()["profile"]["hardcover_token_set"] is True
        resp = client.patch("/api/v1/auth/me", json={"hardcover_token": ""})
        assert resp.get_json()["profile"]["hardcover_token_set"] is False
        assert client.patch("/api/v1/auth/me", json={"hardcover_token": 5}).status_code == 400

    def test_kobo_only_shelves_sync_archives(self, client, profile_user, monkeypatch):
        from cps import kobo_sync_status
        calls = []
        monkeypatch.setattr(kobo_sync_status, "update_on_sync_shelfs", calls.append)
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={"kobo_only_shelves_sync": True})
        assert resp.status_code == 200
        assert resp.get_json()["profile"]["kobo_only_shelves_sync"] is True
        assert calls == [profile_user]
        client.patch("/api/v1/auth/me", json={"kobo_only_shelves_sync": True})
        client.patch("/api/v1/auth/me", json={"kobo_only_shelves_sync": False})
        assert calls == [profile_user]  # only the 0 -> 1 change archives
        assert client.patch("/api/v1/auth/me", json={"kobo_only_shelves_sync": "on"}).status_code == 400

    def test_kobo_token_flow(self, client, profile_user, monkeypatch):
        from cps import config, services, ub
        login(client, "profiler")
        monkeypatch.setattr(config, "config_kobo_sync", False)
        assert client.get("/api/v1/auth/me/kobo-token").get_json() == {"enabled": False, "exists": False}
        assert client.post("/api/v1/auth/me/kobo-token").status_code == 409
        monkeypatch.setattr(config, "config_kobo_sync", True)
        monkeypatch.setattr(services, "kobo", services.kobo or object())
        try:
            first = client.post("/api/v1/auth/me/kobo-token").get_json()
            assert first["created"] is True and len(first["token"]) == 32
            assert first["warning"]  # the test client talks to localhost
            if first["api_endpoint"]:
                assert first["token"] in first["api_endpoint"]
            again = client.post("/api/v1/auth/me/kobo-token").get_json()
            assert again["created"] is False and again["token"] == first["token"]
            assert client.get("/api/v1/auth/me/kobo-token").get_json() == {"enabled": True, "exists": True}
            assert client.get("/api/v1/auth/me/profile").get_json()["profile"]["kobo_token_exists"] is True
            # Another user never sees this token.
            client.post("/api/v1/auth/logout")
            login(client, "reader")
            assert first["token"] not in client.get("/api/v1/auth/me/profile").get_data(as_text=True)
            assert client.get("/api/v1/auth/me/kobo-token").get_json()["exists"] is False
            client.post("/api/v1/auth/logout")
            login(client, "profiler")
            assert client.delete("/api/v1/auth/me/kobo-token").get_json()["deleted"] == 1
            assert client.get("/api/v1/auth/me/kobo-token").get_json()["exists"] is False
        finally:
            ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.user_id == profile_user).delete()
            ub.session.commit()

    def test_kobo_full_sync(self, client, profile_user):
        from cps import ub
        ub.session.add(ub.KoboSyncedBooks(user_id=profile_user, book_id=1))
        ub.session.add(ub.KoboSyncedBooks(user_id=profile_user, book_id=3))
        ub.session.commit()
        login(client, "profiler")
        assert client.post("/api/v1/auth/me/kobo-full-sync").get_json() == {"deleted": 2}
        assert ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.user_id == profile_user).count() == 0

    def test_kobo_endpoints_need_login(self, client):
        assert client.get("/api/v1/auth/me/kobo-token").status_code == 401
        assert client.post("/api/v1/auth/me/kobo-token").status_code == 401
        assert client.delete("/api/v1/auth/me/kobo-token").status_code == 401
        assert client.post("/api/v1/auth/me/kobo-full-sync").status_code == 401

    def test_oauth_unlink(self, client, profile_user, monkeypatch):
        from cps import config, oauth_bb, ub
        login(client, "profiler")
        assert client.delete("/api/v1/auth/me/oauth/1").status_code == 404  # OAuth login not enabled
        monkeypatch.setattr(config, "config_login_type", 2)
        monkeypatch.setattr(oauth_bb, "oauth_check", {9901: "github"})
        p = client.get("/api/v1/auth/me/profile").get_json()["profile"]
        assert p["oauth_enabled"] is True
        assert p["oauth_providers"][0]["id"] == "9901" and p["oauth_providers"][0]["linked"] is False
        assert client.delete("/api/v1/auth/me/oauth/9901").get_json()["error"]["code"] == "not_linked"
        assert client.delete("/api/v1/auth/me/oauth/42").get_json()["error"]["code"] == "not_found"
        ub.session.add(ub.OAuth(provider="9901", user_id=profile_user, provider_user_id="gh-1", token={}))
        ub.session.commit()
        assert client.get("/api/v1/auth/me/profile").get_json()["profile"]["oauth_providers"][0]["linked"] is True
        resp = client.delete("/api/v1/auth/me/oauth/9901")
        assert resp.status_code == 200
        assert resp.get_json()["profile"]["oauth_providers"][0]["linked"] is False
        assert ub.session.query(ub.OAuth).filter_by(user_id=profile_user).count() == 0


@pytest.fixture
def mail_on(api_app, monkeypatch):
    """Pretend a mail server is configured and capture registration mails instead of sending them."""
    from cps import config, helper
    sent = []
    monkeypatch.setattr(config, "get_mail_server_configured", lambda: True)
    monkeypatch.setattr(helper, "send_registration_mail",
                        lambda e_mail, user_name, password, resend=False: sent.append(
                            {"email": e_mail, "name": user_name, "password": password, "resend": resend}))
    return sent


@pytest.fixture
def public_reg(api_app):
    from cps import config, ub
    config.config_public_reg = True
    # Classic semantics: with no allow rule every domain is refused.
    ub.session.add(ub.Registration(domain="%example.org", allow=1))
    ub.session.commit()
    yield config
    config.config_public_reg = False
    config.config_register_email = False
    ub.session.rollback()
    ub.session.query(ub.User).filter(ub.User.name.in_(["newbie", "mailname@example.org"])).delete(
        synchronize_session=False)
    ub.session.query(ub.Registration).filter(ub.Registration.domain.in_(["%blocked.test", "%.test", "%example.org"])).delete(
        synchronize_session=False)
    ub.session.commit()


@pytest.mark.unit
class TestRegister:
    def test_disabled_by_default(self, client, mail_on):
        resp = client.post("/api/v1/auth/register", json={"name": "newbie", "email": "newbie@example.org"})
        assert resp.status_code == 404
        assert resp.get_json()["error"]["code"] == "registration_disabled"
        assert mail_on == []

    def test_register_mails_password(self, client, mail_on, public_reg):
        resp = client.post("/api/v1/auth/register", json={"name": "newbie", "email": "newbie@example.org"})
        assert resp.status_code == 201, resp.get_data(as_text=True)
        assert len(mail_on) == 1 and mail_on[0]["name"] == "newbie"
        login(client, "newbie", mail_on[0]["password"])

    def test_needs_mail_server(self, client, public_reg):
        resp = client.post("/api/v1/auth/register", json={"name": "newbie", "email": "newbie@example.org"})
        assert resp.status_code == 503

    def test_missing_and_duplicate_fields(self, client, mail_on, public_reg):
        assert client.post("/api/v1/auth/register", json={"name": "newbie"}).status_code == 400
        resp = client.post("/api/v1/auth/register", json={"name": "Reader", "email": "x@example.org"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_fields"
        resp = client.post("/api/v1/auth/register", json={"name": "newbie", "email": "reader@example.com"})
        assert resp.status_code == 400
        assert mail_on == []

    def test_denied_domain(self, client, mail_on, public_reg):
        from cps import ub
        ub.session.add(ub.Registration(domain="%blocked.test", allow=0))
        ub.session.add(ub.Registration(domain="%.test", allow=1))
        ub.session.commit()
        resp = client.post("/api/v1/auth/register", json={"name": "newbie", "email": "newbie@blocked.test"})
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "email_not_allowed"

    def test_email_as_username(self, client, mail_on, public_reg):
        public_reg.config_register_email = True
        resp = client.post("/api/v1/auth/register", json={"email": "mailname@example.org"})
        assert resp.status_code == 201
        assert mail_on[0]["name"] == "mailname@example.org"

    def test_logged_in_user_cannot_register(self, admin_client, mail_on, public_reg):
        resp = admin_client.post("/api/v1/auth/register", json={"name": "newbie", "email": "newbie@example.org"})
        assert resp.status_code == 409


@pytest.mark.unit
class TestForgot:
    def test_resets_and_mails(self, client, mail_on, profile_user):
        resp = client.post("/api/v1/auth/forgot", json={"username": "Profiler"})
        assert resp.status_code == 200
        assert mail_on[0]["name"] == "profiler" and mail_on[0]["resend"] is True
        login(client, "profiler", mail_on[0]["password"])

    def test_unknown_user(self, client, mail_on):
        # Unknown names get the same answer as real ones, so usernames can't be probed.
        for name in ("nobody", "Guest"):
            resp = client.post("/api/v1/auth/forgot", json={"username": name})
            assert resp.status_code == 200
            assert resp.get_json()["status"] == "sent"
        assert client.post("/api/v1/auth/forgot", json={"username": ""}).status_code == 400
        assert mail_on == []

    def test_needs_mail_server(self, client, profile_user):
        assert client.post("/api/v1/auth/forgot", json={"username": "profiler"}).status_code == 503

    def test_standard_login_disabled(self, client, mail_on, profile_user):
        from cps import config
        config.config_disable_standard_login = True
        try:
            resp = client.post("/api/v1/auth/forgot", json={"username": "profiler"})
        finally:
            config.config_disable_standard_login = False
        assert resp.status_code == 403


@pytest.fixture
def remote_on(api_app):
    from cps import config, ub
    config.config_remote_login = True
    yield
    config.config_remote_login = False
    ub.session.rollback()
    ub.session.query(ub.RemoteAuthToken).delete()
    ub.session.commit()


@pytest.mark.unit
class TestRemoteLogin:
    def test_disabled_by_default(self, client):
        assert client.post("/api/v1/auth/remote/start").status_code == 403

    def test_full_flow(self, api_app, client, remote_on):
        start = client.post("/api/v1/auth/remote/start")
        assert start.status_code == 201
        token = start.get_json()["token"]
        assert start.get_json()["verify_path"] == "/verify/" + token
        assert start.get_json()["verify_url"].endswith("/verify/" + token)
        assert client.get("/api/v1/auth/remote/status?token=" + token).get_json()["status"] == "pending"

        approver = api_app.test_client()
        login(approver, "reader")
        assert approver.post("/api/v1/auth/remote/verify", json={"token": token}).status_code == 200
        # single use: a second approval is refused
        assert approver.post("/api/v1/auth/remote/verify", json={"token": token}).status_code == 409

        data = client.get("/api/v1/auth/remote/status?token=" + token).get_json()
        assert data["status"] == "verified" and data["user"]["name"] == "reader"
        assert client.get("/api/v1/auth/me").get_json()["name"] == "reader"
        # token consumed
        assert client.get("/api/v1/auth/remote/status?token=" + token).status_code == 404

    def test_other_session_cannot_redeem(self, api_app, client, remote_on):
        token = client.post("/api/v1/auth/remote/start").get_json()["token"]
        other = api_app.test_client()
        assert other.get("/api/v1/auth/remote/status?token=" + token).status_code == 404

    def test_verify_requires_login(self, client, remote_on):
        token = client.post("/api/v1/auth/remote/start").get_json()["token"]
        assert client.post("/api/v1/auth/remote/verify", json={"token": token}).status_code == 401

    def test_unknown_token(self, admin_client, remote_on):
        resp = admin_client.post("/api/v1/auth/remote/verify", json={"token": "deadbeef"})
        assert resp.status_code == 404

    def test_expired_token(self, api_app, client, remote_on):
        from datetime import datetime, timedelta
        from cps import ub
        token = client.post("/api/v1/auth/remote/start").get_json()["token"]
        row = ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.auth_token == token).first()
        row.expiration = datetime.now() - timedelta(minutes=1)
        ub.session.commit()
        approver = api_app.test_client()
        login(approver, "admin")
        assert approver.post("/api/v1/auth/remote/verify", json={"token": token}).status_code == 410
        assert client.get("/api/v1/auth/remote/status?token=" + token).status_code == 404

    def test_auth_config_flags(self, client, remote_on):
        data = client.get("/api/v1/auth/config").get_json()
        assert data["remote_login"] is True
        assert "registration" in data and "password_reset" in data


@pytest.mark.unit
class TestDisplayPreferences:
    def test_defaults(self, client, profile_user):
        login(client, "profiler")
        display = client.get("/api/v1/auth/me/profile").get_json()["profile"]["display"]
        assert display["magic_shelf_order_mode"] in display["magic_shelf_order_modes"]
        assert "manual" in display["magic_shelf_order_modes"]
        assert display["opds_root_order"][:3] == ["reading", "recent", "my_shelves"]
        assert display["opds_hidden_entries"] == []
        assert {e["key"] for e in display["opds_entries"]} >= {"books", "shelves"}
        assert sorted(display["magic_shelf_order"]) == sorted(s["id"] for s in display["magic_shelves"])

    def test_update_order_and_opds(self, client, profile_user):
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={
            "magic_shelf_order_mode": "manual", "opds_root_order": ["shelves", "books"],
            "opds_hidden_entries": ["hot"]})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        display = resp.get_json()["profile"]["display"]
        assert display["magic_shelf_order_mode"] == "manual"
        # Entries added since an order was saved open the home; the saved order follows.
        assert display["opds_root_order"][:4] == ["reading", "my_shelves", "shelves", "books"]
        assert display["opds_hidden_entries"] == ["hot"]
        shelves = display["magic_shelves"]
        if len(shelves) > 1:
            wanted = [s["id"] for s in reversed(shelves)]
            display = client.patch("/api/v1/auth/me", json={"magic_shelf_order": wanted}) \
                .get_json()["profile"]["display"]
            assert display["magic_shelf_order"] == wanted
            listed = [s["id"] for s in client.get("/api/v1/magic-shelves").get_json()["items"]]
            assert listed == [i for i in wanted if i in listed]
        resp = client.patch("/api/v1/auth/me", json={"opds_root_order": [], "opds_hidden_entries": []})
        assert resp.get_json()["profile"]["display"]["opds_hidden_entries"] == []

    def test_hide_all_system_shelves(self, client, profile_user):
        from cps import magic_shelf
        login(client, "profiler")
        keys = sorted(magic_shelf.SYSTEM_SHELF_TEMPLATES)
        display = client.patch("/api/v1/auth/me", json={"hidden_system_shelves": keys}) \
            .get_json()["profile"]["display"]
        assert all(s["hidden"] for s in display["magic_shelves"] if s["kind"] == "system")
        listed = client.get("/api/v1/magic-shelves").get_json()["items"]
        assert not any(s["is_system"] and s["is_owner"] for s in listed)
        display = client.patch("/api/v1/auth/me", json={"hidden_system_shelves": []}) \
            .get_json()["profile"]["display"]
        assert not any(s["hidden"] for s in display["magic_shelves"] if s["kind"] == "system")

    def test_rejects_bad_values(self, client, profile_user):
        login(client, "profiler")
        for body, code in [({"magic_shelf_order_mode": "random"}, "invalid_magic_shelf_order_mode"),
                           ({"magic_shelf_order": ["1"]}, "invalid_magic_shelf_order"),
                           ({"hidden_system_shelves": ["nope"]}, "invalid_hidden_system_shelves"),
                           ({"opds_hidden_entries": ["nope"]}, "invalid_opds_hidden_entries"),
                           ({"hidden_public_shelves": "1"}, "invalid_hidden_public_shelves"),
                           ({"sidebar_order": ["browse", "nope"]}, "invalid_sidebar_order"),
                           ({"sidebar_order": "browse"}, "invalid_sidebar_order")]:
            resp = client.patch("/api/v1/auth/me", json=body)
            assert resp.status_code == 400 and resp.get_json()["error"]["code"] == code, body


@pytest.mark.unit
class TestSidebarOrder:
    def test_default_order_on_me(self, client, profile_user):
        login(client, "profiler")
        assert client.get("/api/v1/auth/me").get_json()["sidebar_order"] == [
            "browse", "reading", "shelves", "magic_shelves", "account"]

    def test_partial_order_is_completed_and_reset(self, client, profile_user):
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={"sidebar_order": ["shelves", "account", "shelves"]})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        expected = ["shelves", "account", "browse", "reading", "magic_shelves"]
        assert resp.get_json()["sidebar_order"] == expected
        assert client.get("/api/v1/auth/me").get_json()["sidebar_order"] == expected
        resp = client.patch("/api/v1/auth/me", json={"sidebar_order": []})
        assert resp.get_json()["sidebar_order"][0] == "browse"

    def test_order_is_per_user(self, api_app, client, profile_user):
        login(client, "profiler")
        client.patch("/api/v1/auth/me", json={"sidebar_order": ["account"]})
        other = api_app.test_client()
        login(other, "admin")
        assert other.get("/api/v1/auth/me").get_json()["sidebar_order"][0] == "browse"


@pytest.mark.unit
class TestSidebarNotices:
    def test_number_by_default_and_saved_per_user(self, client, profile_user):
        login(client, "profiler")

        def shown():
            return client.get("/api/v1/auth/me").get_json()["sidebar_notices"]
        assert shown() == "count"
        for choice in ("dot", "off", "count"):
            resp = client.patch("/api/v1/auth/me", json={"sidebar_notices": choice})
            assert resp.status_code == 200 and shown() == choice
        resp = client.patch("/api/v1/auth/me", json={"sidebar_notices": "loud"})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "invalid_sidebar_notices"


@pytest.mark.unit
class TestCoverPreviewFx:
    def test_default_is_scrying_light(self, client, profile_user):
        login(client, "profiler")
        assert client.get("/api/v1/auth/me").get_json()["cover_preview_fx"] == "scry"

    def test_set_reset_and_reject(self, client, profile_user):
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={"cover_preview_fx": "off"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["cover_preview_fx"] == "off"
        assert client.get("/api/v1/auth/me").get_json()["cover_preview_fx"] == "off"
        resp = client.patch("/api/v1/auth/me", json={"cover_preview_fx": "sparkles"})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "invalid_cover_preview_fx"
        assert client.get("/api/v1/auth/me").get_json()["cover_preview_fx"] == "off"
        client.patch("/api/v1/auth/me", json={"cover_preview_fx": "scry"})
        assert client.get("/api/v1/auth/me").get_json()["cover_preview_fx"] == "scry"


class TestThemePalette:
    def test_default_is_night(self, client, profile_user):
        login(client, "profiler")
        assert client.get("/api/v1/auth/me").get_json()["theme_palette"] == "night"

    def test_set_reset_and_reject(self, client, profile_user):
        login(client, "profiler")
        resp = client.patch("/api/v1/auth/me", json={"theme_palette": "oxblood"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["theme_palette"] == "oxblood"
        assert client.get("/api/v1/auth/me").get_json()["theme_palette"] == "oxblood"
        resp = client.patch("/api/v1/auth/me", json={"theme_palette": "neon"})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "invalid_theme_palette"
        assert client.get("/api/v1/auth/me").get_json()["theme_palette"] == "oxblood"
        client.patch("/api/v1/auth/me", json={"theme_palette": "night"})
        assert client.get("/api/v1/auth/me").get_json()["theme_palette"] == "night"

    def test_palette_is_per_user(self, api_app, client, profile_user):
        login(client, "profiler")
        client.patch("/api/v1/auth/me", json={"theme_palette": "garnet"})
        other = api_app.test_client()
        login(other, "admin")
        assert other.get("/api/v1/auth/me").get_json()["theme_palette"] == "night"
