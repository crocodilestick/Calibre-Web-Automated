# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Login changes merged from the main repo.

#1625: Enter on the classic login form must log in (not reset the password), and a reset for
a user with no e-mail address must not change their password.
#1653: a Generic OAuth login reuses the CWA user its provider identity is bound to.
#1654: CWA_OAUTH_AUTO_LOGIN_HOSTS starts Generic OAuth from the home page on listed hosts.
"""

import re
from unittest.mock import MagicMock, patch

import pytest
from werkzeug.security import check_password_hash, generate_password_hash

from conftest import login, user_id

pytestmark = pytest.mark.unit


@pytest.fixture
def mail_configured(api_app):
    from cps import config
    saved = (config.mail_server, config.mail_server_type)
    config.mail_server, config.mail_server_type = "smtp.example.com", 0
    yield
    config.mail_server, config.mail_server_type = saved


@pytest.fixture
def no_email_user(api_app):
    from cps import constants, ub
    user = ub.User()
    user.name = "noemail"
    user.email = ""
    user.password = generate_password_hash("secret123")
    user.role = constants.ROLE_VIEWER
    user.locale = "en"
    ub.session.add(user)
    ub.session.commit()
    yield user
    ub.session.query(ub.User).filter(ub.User.name == "noemail").delete()
    ub.session.commit()


class TestPasswordReset:
    def test_reset_without_email_keeps_the_password(self, api_app, mail_configured, no_email_user):
        from cps import helper, ub
        with patch.object(helper, "send_registration_mail") as send:
            ret, name = helper.reset_password(no_email_user.id)
        assert (ret, name) == (3, "noemail")
        send.assert_not_called()
        ub.session.expire_all()
        user = ub.session.query(ub.User).filter(ub.User.name == "noemail").one()
        assert check_password_hash(user.password, "secret123")

    def test_admin_api_explains_a_missing_email(self, client, mail_configured, no_email_user):
        login(client, "admin")
        resp = client.post("/api/v1/admin/users/{}/reset-password".format(no_email_user.id))
        assert resp.status_code == 409
        assert resp.get_json()["error"]["code"] == "no_email"

    def test_admin_api_reset_with_email_sends_mail(self, client, mail_configured):
        from cps import helper, ub
        login(client, "admin")
        reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
        old_hash = reader.password
        with patch.object(helper, "send_registration_mail") as send:
            resp = client.post("/api/v1/admin/users/{}/reset-password".format(reader.id))
        try:
            assert resp.status_code == 200, resp.get_data(as_text=True)
            send.assert_called_once()
        finally:
            ub.session.expire_all()
            reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
            reader.password = old_hash
            ub.session.commit()


def _oauth_login(api_app, userinfo):
    """Run the Generic OAuth callback with the provider answering `userinfo`."""
    from cps import oauth_bb
    response = MagicMock()
    response.json.return_value = userinfo
    response.raise_for_status.return_value = None
    fake_session = MagicMock()
    fake_session.get.return_value = response
    with api_app.test_request_context("/login/generic/authorized"):
        with patch.object(oauth_bb, "GenericOIDCSession", return_value=fake_session), \
                patch.object(oauth_bb, "bind_oauth_or_register", return_value="logged-in"):
            return oauth_bb.register_user_from_generic_oauth(token={"access_token": "t"})


def _bound_user(provider_user_id):
    from cps import oauth_bb, ub
    ub.session.expire_all()
    row = ub.session.query(ub.OAuth).filter_by(provider=str(oauth_bb.oauthblueprints[2]["id"]),
                                               provider_user_id=provider_user_id).first()
    return row.user.name if row and row.user else None


@pytest.fixture
def oauth_cleanup(api_app):
    from cps import ub
    yield
    ub.session.rollback()
    ub.session.query(ub.OAuth).filter(ub.OAuth.provider_user_id.like("test-sub-%")).delete(
        synchronize_session=False)
    ub.session.query(ub.User).filter(ub.User.name.like("oidc-%")).delete(synchronize_session=False)
    ub.session.commit()


class TestGenericOAuthBinding:
    def test_renamed_user_keeps_logging_in_to_the_same_account(self, api_app, oauth_cleanup):
        from cps import ub
        assert _oauth_login(api_app, {"sub": "test-sub-1", "preferred_username": "oidc-alice"}) == "logged-in"
        assert _bound_user("test-sub-1") == "oidc-alice"
        users_before = ub.session.query(ub.User).count()

        user = ub.session.query(ub.User).filter(ub.User.name == "oidc-alice").one()
        user.name = "oidc-alice-renamed"
        user.email = "oidc-alice-renamed@example.com"
        ub.session.commit()

        assert _oauth_login(api_app, {"sub": "test-sub-1", "preferred_username": "oidc-alice"}) == "logged-in"
        assert _bound_user("test-sub-1") == "oidc-alice-renamed"
        assert ub.session.query(ub.User).count() == users_before
        assert not ub.session.query(ub.User).filter(ub.User.name == "oidc-alice").first()

    def test_username_collision_does_not_move_a_bound_identity(self, api_app, oauth_cleanup):
        from cps import constants, ub
        _oauth_login(api_app, {"sub": "test-sub-2", "preferred_username": "oidc-carol"})
        other = ub.User()
        other.name = "oidc-dave"
        other.email = "dave@example.com"
        other.role = constants.ROLE_VIEWER
        ub.session.add(other)
        ub.session.commit()

        # The provider now calls the same person "oidc-dave": the binding wins over the name.
        _oauth_login(api_app, {"sub": "test-sub-2", "preferred_username": "oidc-dave"})
        assert _bound_user("test-sub-2") == "oidc-carol"

    @pytest.fixture
    def boss(self, api_app, oauth_cleanup, monkeypatch):
        """An admin account that has never used the provider."""
        from cps import config, constants, ub
        monkeypatch.setattr(config, "config_enable_oauth_group_admin_management", False)
        monkeypatch.setattr(config, "config_disable_standard_login", False)
        user = ub.User()
        user.name, user.email = "oidc-boss", "boss@example.com"
        user.role = constants.ROLE_ADMIN
        ub.session.add(user)
        ub.session.commit()
        return user

    @pytest.mark.parametrize("claims", [
        {"preferred_username": "oidc-boss"},
        {"preferred_username": "oidc-someone", "email": "boss@example.com"},
        {"preferred_username": "oidc-boss", "groups": ["admin"]},  # group management is off
    ])
    def test_a_matching_name_does_not_open_an_admin_account(self, api_app, boss, claims):
        from cps import ub
        users = ub.session.query(ub.User).count()
        answer = _oauth_login(api_app, {"sub": "test-sub-3", **claims})
        assert answer.status_code == 302 and answer.location == "/login"
        assert ub.session.query(ub.OAuth).filter_by(provider_user_id="test-sub-3").count() == 0
        assert ub.session.query(ub.User).count() == users

    def test_a_linked_admin_signs_in(self, api_app, boss):
        from cps import oauth_bb, ub
        ub.session.add(ub.OAuth(provider=str(oauth_bb.oauthblueprints[2]["id"]), user_id=boss.id,
                                provider_user_id="test-sub-4", token={}))
        ub.session.commit()
        assert _oauth_login(api_app, {"sub": "test-sub-4", "preferred_username": "oidc-boss"}) == "logged-in"

    def test_the_admin_group_vouches_for_an_admin(self, api_app, boss, monkeypatch):
        from cps import config, oauth_bb
        monkeypatch.setattr(config, "config_enable_oauth_group_admin_management", True)
        monkeypatch.setitem(oauth_bb.oauthblueprints[2], "oauth_admin_group", "librarians")
        who = {"sub": "test-sub-5", "preferred_username": "oidc-boss"}
        assert _oauth_login(api_app, {**who, "groups": ["readers"]}).location == "/login"
        assert _oauth_login(api_app, {**who, "groups": ["librarians"]}) == "logged-in"
        assert _bound_user("test-sub-5") == "oidc-boss"

    def test_admins_are_matched_when_passwords_are_off(self, api_app, boss, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_disable_standard_login", True)
        assert _oauth_login(api_app, {"sub": "test-sub-6", "preferred_username": "oidc-boss"}) == "logged-in"

    def test_other_accounts_are_still_matched_by_name(self, api_app, boss):
        from cps import constants, ub
        boss.role = constants.ROLE_VIEWER
        ub.session.commit()
        assert _oauth_login(api_app, {"sub": "test-sub-7", "preferred_username": "oidc-boss"}) == "logged-in"
        assert _bound_user("test-sub-7") == "oidc-boss"


@pytest.fixture
def auto_login_env(api_app, monkeypatch):
    from cps import config
    monkeypatch.setenv("CWA_OAUTH_AUTO_LOGIN_HOSTS", "books.example.com, Library.Example.com")
    from cps import constants
    saved = config.config_anonbrowse, config.config_login_type
    config.config_anonbrowse, config.config_login_type = 0, constants.LOGIN_OAUTH
    yield
    config.config_anonbrowse, config.config_login_type = saved


class TestAutoGenericOAuthWebApp:
    """The 5.0 login page asks /auth/config?auto=1 and follows auto_login_url."""

    def test_listed_host_gets_the_generic_login_once(self, api_app, auto_login_env):
        client = api_app.test_client()
        data = client.get("/api/v1/auth/config?auto=1", base_url="http://books.example.com").get_json()
        assert data["auto_login_url"] == "/login/generic"
        again = client.get("/api/v1/auth/config?auto=1", base_url="http://books.example.com").get_json()
        assert again["auto_login_url"] is None

    def test_only_when_asked(self, api_app, auto_login_env):
        client = api_app.test_client()
        assert client.get("/api/v1/auth/config", base_url="http://books.example.com").get_json()["auto_login_url"] is None
        # Asking without auto=1 used up nothing.
        data = client.get("/api/v1/auth/config?auto=1", base_url="http://books.example.com").get_json()
        assert data["auto_login_url"] == "/login/generic"

    def test_port_and_case_do_not_matter(self, api_app, auto_login_env):
        data = api_app.test_client().get("/api/v1/auth/config?auto=1",
                                         base_url="http://LIBRARY.example.com:8083").get_json()
        assert data["auto_login_url"] == "/login/generic"

    def test_off_without_the_variable(self, api_app, auto_login_env, monkeypatch):
        monkeypatch.delenv("CWA_OAUTH_AUTO_LOGIN_HOSTS", raising=False)
        data = api_app.test_client().get("/api/v1/auth/config?auto=1", base_url="http://books.example.com").get_json()
        assert data["auto_login_url"] is None

    def test_other_hosts(self, api_app, auto_login_env):
        data = api_app.test_client().get("/api/v1/auth/config?auto=1", base_url="http://192.168.0.10:8083").get_json()
        assert data["auto_login_url"] is None

    def test_off_unless_login_type_is_oauth(self, api_app, auto_login_env):
        from cps import config, constants
        config.config_login_type = constants.LOGIN_STANDARD
        data = api_app.test_client().get("/api/v1/auth/config?auto=1", base_url="http://books.example.com").get_json()
        assert data["auto_login_url"] is None

    def test_signed_in_users_get_none(self, api_app, auto_login_env):
        client = api_app.test_client()
        client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"},
                    base_url="http://books.example.com")
        data = client.get("/api/v1/auth/config?auto=1", base_url="http://books.example.com").get_json()
        assert data["auto_login_url"] is None
