# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""OAuth sign-in from the 5.0 web app: the login page's provider list, the queued
error messages, and the flow coming back to the app instead of the classic pages."""

import base64
import json

import pytest
import requests

from conftest import PASSWORD, login, user_id

pytestmark = pytest.mark.unit

oauth_bb = pytest.importorskip("cps.oauth_bb")


@pytest.fixture
def oauth_on(api_app, monkeypatch):
    from cps import config
    from cps.web import feature_support
    monkeypatch.setitem(feature_support, "oauth", True)
    monkeypatch.setattr(config, "config_login_type", 2)
    monkeypatch.setattr(oauth_bb, "oauth_check", {1: "github", 2: "google", 3: "generic"})
    return api_app


class TestLoginProviders:
    def test_none_unless_oauth_login(self, client):
        assert client.get("/api/v1/auth/config").get_json()["oauth_providers"] == []

    def test_lists_configured_providers(self, client, oauth_on, monkeypatch):
        generic = next(e for e in oauth_bb.oauthblueprints if e["provider_name"] == "generic")
        monkeypatch.setitem(generic, "login_button", "Authentik")
        monkeypatch.setitem(generic, "oauth_client_secret", "s3cret-value")
        monkeypatch.setitem(generic, "oauth_client_id", "client-id-value")
        resp = client.get("/api/v1/auth/config")
        data = resp.get_json()
        assert data["login_type"] == "oauth"
        by_name = {p["name"]: p for p in data["oauth_providers"]}
        assert by_name["google"] == {"id": 2, "name": "google", "label": "Google", "login_url": "/login/google"}
        assert by_name["github"]["label"] == "GitHub"
        assert by_name["generic"]["label"] == "Authentik"
        assert by_name["generic"]["login_url"] == "/login/generic"
        body = resp.get_data(as_text=True)
        assert "s3cret-value" not in body and "client-id-value" not in body

    def test_only_active_providers(self, client, oauth_on, monkeypatch):
        monkeypatch.setattr(oauth_bb, "oauth_check", {2: "google"})
        names = [p["name"] for p in client.get("/api/v1/auth/config").get_json()["oauth_providers"]]
        assert names == ["google"]

    def test_profile_link_url_is_provider_login(self, client, oauth_on):
        login(client, "reader")
        providers = client.get("/api/v1/auth/me/profile").get_json()["profile"]["oauth_providers"]
        assert {p["name"]: p["link_url"] for p in providers}["google"] == "/login/google"


class TestNotices:
    def test_flashed_messages_are_handed_out_once(self, client):
        with client.session_transaction() as sess:
            sess["_flashes"] = [("error", "No user account is linked"), ("success", "Hello")]
        notices = client.get("/api/v1/auth/notices").get_json()["notices"]
        assert notices == [{"kind": "error", "message": "No user account is linked"},
                           {"kind": "info", "message": "Hello"}]
        assert client.get("/api/v1/auth/notices").get_json()["notices"] == []

    def test_public(self, client):
        assert client.get("/api/v1/auth/notices").status_code == 200


@pytest.mark.usefixtures("oauth_on")
class TestRememberNext:
    def _start(self, client, query):
        # The provider redirect itself may fail without network; only the session matters.
        client.get("/login/google" + query)
        with client.session_transaction() as sess:
            return sess.get(oauth_bb.FRONTEND_NEXT_KEY)

    @pytest.mark.parametrize("target", ["/", "/book/3", "/admin", "/search?q=dune&sort=new"])
    def test_app_paths_are_kept(self, client, target):
        assert self._start(client, "?next=" + target.replace("?", "%3F").replace("&", "%26")) == target

    @pytest.mark.parametrize("target", ["//evil.example/", "https://evil.example/", "/apple", "/logout",
                                        "/api/v1/auth/me", "/login/google", "/\\evil.example", "/book\\..\\x",
                                        "/%09/evil.example", "/app/book/3"])
    def test_other_targets_are_refused(self, client, target):
        assert self._start(client, "?next=" + target) is None

    def test_classic_start_clears_a_stale_target(self, client):
        assert self._start(client, "?next=/") == "/"
        assert self._start(client, "") is None


class TestFlowEnds:
    def _bind(self, api_app, next_target, provider_user_id, provider_id="9902"):
        from flask import get_flashed_messages, session
        with api_app.test_request_context("/login/google/authorized"):
            if next_target:
                session[oauth_bb.FRONTEND_NEXT_KEY] = next_target
            resp = oauth_bb.bind_oauth_or_register(provider_id, provider_user_id, "google.login", "google")
            return resp, session.get(oauth_bb.FRONTEND_NEXT_KEY), get_flashed_messages()

    @pytest.fixture
    def linked(self, api_app):
        from cps import ub
        uid = user_id(ub, "reader")
        entry = ub.OAuth(provider="9902", user_id=uid, provider_user_id="g-77", token={})
        ub.session.add(entry)
        ub.session.commit()
        yield
        ub.session.query(ub.OAuth).filter_by(provider="9902").delete()
        ub.session.commit()

    def test_login_returns_to_the_app(self, api_app, linked):
        resp, left, flashes = self._bind(api_app, "/book/3", "g-77")
        assert resp.status_code == 302 and resp.location == "/book/3"
        assert left is None
        assert flashes == []  # the app shows no success flash; don't leave it for classic pages

    def test_login_page_target_goes_home(self, api_app, linked):
        resp, _, _ = self._bind(api_app, "/login", "g-77")
        assert resp.location == "/"

    def test_classic_flow_unchanged(self, api_app, linked):
        resp, _, _ = self._bind(api_app, None, "g-77")
        assert resp.location == "/"

    def test_failure_returns_to_app_login_with_reason(self, api_app):
        resp, left, flashes = self._bind(api_app, "/", "nobody-linked")
        assert resp.location == "/login"
        assert left is None
        assert flashes  # the login page reads it from /auth/notices

    def test_failure_in_classic_flow_goes_to_classic_login(self, api_app):
        resp, _, _ = self._bind(api_app, None, "")
        assert resp.location == "/login"

    def test_provider_error_signal(self, api_app):
        from flask import session
        with api_app.test_request_context("/login/google/authorized"):
            assert oauth_bb._login_redirect().location == "/login"
            session[oauth_bb.FRONTEND_NEXT_KEY] = "/"
            assert oauth_bb._login_redirect().location == "/login"


HOME, MOBILE, SITE = "10.0.0.1", "203.0.113.7", "https://books.example.com"


PEOPLE = {
    "google": lambda who: {"id": who},
    "github": lambda who: {"id": who},
    "generic": lambda who: {"sub": who, "preferred_username": "idp-" + who, "email": who + "@idp.example"},
}


@pytest.fixture(params=["google", "github", "generic"])
def provider(request, api_app, oauth_on, monkeypatch):
    """Each provider with its answers faked; its login "p-1" is linked to reader."""
    from cps import constants, ub
    from flask_dance.consumer.requests import OAuth2Session

    name = request.param
    element = next(e for e in oauth_bb.oauthblueprints if e["provider_name"] == name)
    if "oauth" not in api_app.blueprints:  # where the flow would end without the direct login
        monkeypatch.setattr(api_app, "_got_first_request", False)
        api_app.register_blueprint(oauth_bb.oauth)
    blueprint = element["blueprint"]
    # Flask-Dance rebuilds its OAuth session after each request from the configured ID.
    monkeypatch.setattr(blueprint, "_client_id", "reader:+%" if name == "generic" else "test-client")
    if name == "generic":
        monkeypatch.setattr(blueprint, "client_secret", "fixture:+%")
        monkeypatch.setitem(element, "oauth_client_id", "reader:+%")
        monkeypatch.setitem(element, "oauth_userinfo_url", "https://idp.example/userinfo")
        monkeypatch.setattr(blueprint, "authorization_url", "https://idp.example/auth")
        monkeypatch.setattr(blueprint, "token_url", "https://idp.example/token")
        def token(adapter, prepared, **kwargs):
            assert prepared.url == "https://idp.example/token"
            assert prepared.headers["User-Agent"] == constants.USER_AGENT
            auth = prepared.headers["Authorization"].removeprefix("Basic ")
            assert base64.b64decode(auth) == b"reader%3A%2B%25:fixture%3A%2B%25"
            reply = requests.Response()
            reply.status_code = 200
            reply._content = json.dumps({"access_token": "t", "token_type": "Bearer"}).encode()
            return reply

        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", token)
    monkeypatch.setattr(OAuth2Session, "fetch_token", lambda self, *a, **k: {"access_token": "t"})

    def signs_in(who):
        reply = type("Reply", (), {"ok": True, "json": lambda self: PEOPLE[name](who),
                                   "raise_for_status": lambda self: None})()
        monkeypatch.setattr(OAuth2Session, "get", lambda self, *a, **k: reply)

    signs_in.provider = name
    ub.session.add(ub.OAuth(provider=str(element["id"]), user_id=user_id(ub, "reader"),
                            provider_user_id="p-1", token={}))
    ub.session.commit()
    yield signs_in
    ub.session.query(ub.OAuth).filter_by(provider=str(element["id"])).delete()
    ub.session.query(ub.User).filter(ub.User.name.like("idp-%")).delete(synchronize_session=False)
    ub.session.commit()


def _sign_in(client, signs_in, back_to, query="code=1", base=SITE):
    from urllib.parse import parse_qs, urlparse
    route = "/login/" + signs_in.provider
    start = client.get(route + "?next=" + back_to, base_url=base)
    state = parse_qs(urlparse(start.location).query)["state"][0]
    return client.get("{}/authorized?state={}&{}".format(route, state, query), base_url=base)


def _me(client, base=SITE):
    return (client.get("/api/v1/auth/me", base_url=base).get_json() or {}).get("name")


def _sign_in_to_link(client, provider, name):
    base = SITE if provider.provider == "generic" else "http://localhost"
    assert client.post("/api/v1/auth/login", base_url=base,
                       json={"username": name, "password": PASSWORD}).status_code == 200
    return base


def _token_failure(monkeypatch, provider, fail):
    from flask_dance.consumer.requests import OAuth2Session

    if provider.provider == "generic":
        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", fail)
    else:
        monkeypatch.setattr(OAuth2Session, "fetch_token", fail)


def _errors(client, base=SITE):
    return [n["message"] for n in client.get("/api/v1/auth/notices", base_url=base).get_json()["notices"]]


def _owner(who):
    from cps import ub
    return ub.session.query(ub.OAuth).filter_by(provider_user_id=who).one().user_id


class TestWholeFlow:
    def test_sign_in_survives_a_change_of_network(self, api_app, provider):
        provider("p-1")
        client = api_app.test_client()
        client.environ_base["HTTP_X_FORWARDED_FOR"] = HOME
        resp = _sign_in(client, provider, "/book/3")
        assert resp.location == "/book/3" and _me(client) == "reader"
        assert any(c.startswith("remember_token=") and "xpires=" in c for c in resp.headers.getlist("Set-Cookie"))
        client.environ_base["HTTP_X_FORWARDED_FOR"] = MOBILE
        assert _me(client) == "reader"

    def test_linking_a_login_someone_else_has_changes_nothing(self, api_app, provider):
        from cps import ub
        provider("p-1")
        client = api_app.test_client()
        base = _sign_in_to_link(client, provider, "german")
        resp = _sign_in(client, provider, "/settings", base=base)
        assert resp.location == "/settings?link_error=taken"
        assert _me(client, base) == "german"
        assert _owner("p-1") == user_id(ub, "reader")
        assert _errors(client, base) == []  # the address carries the reason

    def test_linking_a_new_login_works(self, api_app, provider):
        from cps import ub
        provider("p-new")
        client = api_app.test_client()
        base = _sign_in_to_link(client, provider, "german")
        assert _sign_in(client, provider, "/settings", base=base).location == "/settings"
        assert _owner("p-new") == user_id(ub, "german")

    def test_a_login_nobody_linked(self, api_app, provider):
        provider("p-nobody")
        client = api_app.test_client()
        resp = _sign_in(client, provider, "/")
        if provider.provider == "generic":  # makes the account
            assert resp.location == "/" and _me(client) == "idp-p-nobody"
        else:
            assert resp.location == "/login" and _me(client) is None
            assert "No user account is linked" in _errors(client)[0]

    def test_cancelling_a_sign_in_explains_itself_on_the_login_page(self, api_app, provider):
        client = api_app.test_client()
        assert _sign_in(client, provider, "/", "error=access_denied").location == "/login"
        label = {"google": "Google", "github": "GitHub", "generic": "OpenID Connect"}[provider.provider]
        assert _errors(client) == ["The {} sign-in was cancelled or refused.".format(label)]

    def test_cancelling_a_link_goes_back_to_settings(self, api_app, provider):
        client = api_app.test_client()
        base = _sign_in_to_link(client, provider, "german")
        resp = _sign_in(client, provider, "/settings?tab=me", "error=access_denied", base=base)
        assert resp.location == "/settings?tab=me&link_error=cancelled"


@pytest.mark.parametrize("provider", ["generic"], indirect=True)
def test_generic_provider_failure_is_not_cancellation(api_app, provider):
    client = api_app.test_client()
    response = _sign_in(client, provider, "/", "error=temporarily_unavailable&error_description=untrusted")
    assert response.location == "/login"
    assert _errors(client) == ["OpenID Connect reported a problem: temporarily_unavailable"]
    assert _me(client) is None


@pytest.mark.parametrize("provider", ["generic"], indirect=True)
def test_generic_callback_preserves_another_providers_destination(api_app, provider, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    google = next(e for e in oauth_bb.oauthblueprints if e["provider_name"] == "google")["blueprint"]
    monkeypatch.setattr(google, "_client_id", "fixture-client")
    provider("p-1")
    client = api_app.test_client()
    generic_start = client.get("/login/generic?next=/book/3", base_url=SITE)
    google_start = client.get("/login/google?next=/settings", base_url=SITE)
    generic_state = parse_qs(urlsplit(generic_start.location).query)["state"][0]
    google_state = parse_qs(urlsplit(google_start.location).query)["state"][0]
    assert client.get("/login/generic/authorized", base_url=SITE,
                      query_string={"code": "g", "state": generic_state}).location == "/book/3"
    assert client.get("/login/google/authorized", base_url=SITE,
                      query_string={"error": "access_denied", "state": google_state}).location == "/settings?link_error=cancelled"


@pytest.mark.parametrize("provider", ["generic"], indirect=True)
@pytest.mark.parametrize("destinations", [(None, "/book/3"), ("/book/3", None), ("/book/3", "/book/7")])
@pytest.mark.parametrize("disabled", [False, True])
def test_generic_mixed_returns_use_only_their_own_attempt(api_app, provider, monkeypatch, destinations, disabled):
    from urllib.parse import parse_qs, urlsplit

    client = api_app.test_client()
    base = _sign_in_to_link(client, provider, "german")
    states = []
    for destination in destinations:
        start = client.get("/login/generic", base_url=base,
                           query_string={"next": destination} if destination else None)
        states.append(parse_qs(urlsplit(start.location).query)["state"][0])
    if disabled:
        monkeypatch.setattr(oauth_bb, "oauth_check", {})
    reason = "failed" if disabled else "cancelled"
    result = {"code": "fixture"} if disabled else {"error": "access_denied"}
    for state, destination in zip(states, destinations):
        returned = client.get("/login/generic/authorized", base_url=base,
                              query_string={"state": state, **result})
        assert returned.location == (f"{destination}?link_error={reason}" if destination else "/login")
    if not disabled:
        duplicate = client.get("/login/generic/authorized", base_url=base,
                               query_string={"state": states[0], "error": "access_denied"})
        assert duplicate.location == "/login?sign_in=unfinished"


class TestReturnOpenedTwice:
    """A phone can open the provider's return link in the browser and in the installed app."""

    def _both(self, api_app, signs_in, monkeypatch, back_to="/book/3", user=None):
        from urllib.parse import parse_qs, urlparse
        from oauthlib.oauth2 import InvalidGrantError

        client, late = api_app.test_client(), api_app.test_client()
        base = _sign_in_to_link(client, signs_in, user) if user else SITE
        route = "/login/" + signs_in.provider
        start = client.get(route + "?next=" + back_to, base_url=base)
        late._cookies = dict(client._cookies)  # sent before the first answer's cookies arrived
        url = "{}/authorized?code=1&state={}".format(route, parse_qs(urlparse(start.location).query)["state"][0])
        first = client.get(url, base_url=base)

        def used(self, *a, **k):
            raise InvalidGrantError("Bad Request")
        _token_failure(monkeypatch, signs_in, used)
        return client, url, first, late.get(url, base_url=base)

    def test_at_the_same_time(self, api_app, provider, monkeypatch):
        provider("p-1")
        client, _, first, second = self._both(api_app, provider, monkeypatch)
        assert first.location == "/book/3"
        # The login page sends people on when they are signed in by now.
        expected = "/login?sign_in=unfinished"
        assert second.location == (expected if provider.provider == "generic" else expected + "&next=%2Fbook%2F3")
        assert not second.headers.getlist("Set-Cookie")  # it must not replace the new session
        assert _me(client) == "reader"

    def test_afterwards(self, api_app, provider, monkeypatch):
        provider("p-1")
        client, url, _, _ = self._both(api_app, provider, monkeypatch)
        expected = "/login?sign_in=unfinished" if provider.provider == "generic" else "/"
        assert client.get(url, base_url=SITE).location == expected
        assert _me(client) == "reader"

    def test_while_linking(self, api_app, provider, monkeypatch):
        from cps import ub
        provider("p-new")
        _, _, first, second = self._both(api_app, provider, monkeypatch, "/settings", "german")
        assert first.location == "/settings" and _owner("p-new") == user_id(ub, "german")
        expected = ("/login?sign_in=unfinished" if provider.provider == "generic"
                    else "/settings?link_error=unfinished&link_provider=" + provider.provider)
        assert second.location == expected

    def test_provider_out_of_reach(self, api_app, provider, monkeypatch):
        def down(self, *a, **k):
            raise requests.exceptions.ConnectionError("no route")
        _token_failure(monkeypatch, provider, down)
        resp = _sign_in(api_app.test_client(), provider, "/")
        assert resp.location == "/login?sign_in=unfinished&next=%2F"

    def test_keeps_a_path_prefix(self, api_app, provider, monkeypatch):
        """example.com/cwa/: the login page only accepts a ?next= under its own address."""
        from urllib.parse import parse_qs, urlparse

        def down(self, *a, **k):
            raise requests.exceptions.ConnectionError("no route")
        _token_failure(monkeypatch, provider, down)
        client, route = api_app.test_client(), "/login/" + provider.provider
        prefix = {"X-Forwarded-Prefix": "/cwa"}
        start = client.get(route + "?next=/book/3", base_url=SITE, headers=prefix)
        state = parse_qs(urlparse(start.location).query)["state"][0]
        resp = client.get("{}/authorized?code=1&state={}".format(route, state), base_url=SITE, headers=prefix)
        assert resp.location == "/cwa/login?sign_in=unfinished&next=%2Fcwa%2Fbook%2F3"

    def test_classic_sign_in_gets_a_message(self, api_app, provider, monkeypatch):
        from oauthlib.oauth2 import InvalidGrantError

        def refused(self, *a, **k):
            raise InvalidGrantError("Bad Request")
        _token_failure(monkeypatch, provider, refused)
        client = api_app.test_client()
        assert _sign_in(client, provider, "").location == "/login"
        assert "didn't finish" in _errors(client)[0]


class TestEverythingElse:
    def test_signing_out_ends_it(self, api_app, provider):
        provider("p-1")
        client = api_app.test_client()
        _sign_in(client, provider, "/")
        token = client.get("/api/v1/auth/csrf", base_url=SITE).get_json()["csrf_token"]
        client.post("/api/v1/auth/logout", base_url=SITE, headers={"X-CSRFToken": token, "Referer": SITE})
        assert _me(client) is None

    @pytest.mark.parametrize("answer", [{}, ValueError("not JSON"), RuntimeError("database is locked")])
    def test_a_broken_answer_is_not_an_error_page(self, api_app, provider, monkeypatch, answer):
        from flask_dance.consumer.requests import OAuth2Session

        def json(self):
            if isinstance(answer, Exception):
                raise answer
            return answer
        reply = type("Reply", (), {"ok": True, "json": json, "raise_for_status": lambda self: None})()
        monkeypatch.setattr(OAuth2Session, "get", lambda self, *a, **k: reply)
        client = api_app.test_client()
        assert _sign_in(client, provider, "/").location.startswith("/login")
        assert _me(client) is None

    @pytest.mark.parametrize("off", ["login type", "provider"])
    def test_turned_off_means_off(self, api_app, provider, monkeypatch, off):
        from cps import config
        provider("p-1")
        if off == "provider":
            monkeypatch.setattr(oauth_bb, "oauth_check", {})
        else:
            monkeypatch.setattr(config, "config_login_type", 0)
        client = api_app.test_client()
        route = "/login/" + provider.provider
        assert client.get(route + "?next=/", base_url=SITE).location == "/login"
        assert "turned off" in _errors(client)[0]
        with client.session_transaction(base_url=SITE) as sess:
            sess[provider.provider + "_oauth_state"] = "s"
        assert client.get(route + "/authorized?code=1&state=s", base_url=SITE).location == "/login"
        assert _me(client) is None

    def test_cancelling_a_classic_sign_in_does_not_start_over(self, api_app, provider, monkeypatch):
        client = api_app.test_client()
        assert _sign_in(client, provider, "", "error=access_denied").location == "/login"

    def test_an_error_nobody_asked_for_is_ignored(self, api_app, provider):
        client = api_app.test_client()
        client.get("/login/{}/authorized?error=x&error_description=Call+555".format(provider.provider), base_url=SITE)
        assert _errors(client) == []


class TestErrorPage:
    def _page(self, api_app, admin):
        from cps import error_handler
        with api_app.test_request_context("/x"):
            from unittest import mock
            with mock.patch.object(error_handler, "_for_admin", lambda: admin):
                try:
                    raise RuntimeError("secret path")
                except RuntimeError as e:
                    return error_handler.internal_error(e)

    def test_details_only_for_admins(self, api_app):
        body, status = self._page(api_app, False)
        assert status == 500 and "secret path" not in body and 'href="/"' in body
        assert "secret path" in self._page(api_app, True)[0]

    def test_strangers_are_not_admins(self, api_app):
        from cps import error_handler
        with api_app.test_request_context("/x"):
            assert error_handler._for_admin() is False


class TestAddresses:
    def _config(self, api_app, base):
        return api_app.test_client().get("/api/v1/auth/config", base_url=base).get_json()

    def test_button_starts_at_the_redirect_host(self, api_app, oauth_on, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_oauth_redirect_host", SITE + "/")
        url = {base: self._config(api_app, base)["oauth_providers"][1]["login_url"]
               for base in ("http://192.168.0.10:8083", SITE)}
        assert url == {"http://192.168.0.10:8083": SITE + "/login/google", SITE: "/login/google"}

    def test_says_when_signing_in_needs_https(self, api_app, oauth_on, monkeypatch):
        from cps import config
        before = self._config(api_app, "http://localhost")
        assert before["https_only"] is False and before["https_url"] is None
        monkeypatch.setitem(api_app.config, "SESSION_COOKIE_SECURE", True)
        monkeypatch.setattr(config, "config_oauth_redirect_host", SITE)
        after = self._config(api_app, "http://localhost")
        assert after["https_only"] is True and after["https_url"] == SITE

    def test_generic_discovery_error_explains_how_to_recover(self, api_app, oauth_on, monkeypatch):
        from cps import constants

        def offline(*args, **kwargs):
            raise requests.ConnectionError("offline fixture")

        monkeypatch.setattr(constants, "OIDC_ISSUER", "https://idp.example")
        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", offline)
        client = api_app.test_client()
        assert client.get("/login/generic", base_url=SITE).location == "/login"
        assert _errors(client) == ["OpenID Connect sign-in is unavailable. Check the provider configuration."]


@pytest.mark.parametrize("provider", ["generic"], indirect=True)
def test_an_admin_links_the_login_first(api_app, provider, monkeypatch):
    """Refused with the reason on the sign-in page; after linking in the profile it signs them in."""
    from cps import ub
    admin = user_id(ub, "admin")
    monkeypatch.setitem(PEOPLE, "generic", lambda who: {"sub": who, "preferred_username": "admin"})
    provider("p-admin")
    stranger = api_app.test_client()
    assert _sign_in(stranger, provider, "/").location == "/login"
    assert _me(stranger) != "admin"
    assert "administrator account" in _errors(stranger)[0]

    boss = api_app.test_client()
    with boss:
        assert boss.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"},
                         base_url=SITE).status_code == 200
        _sign_in(boss, provider, "/settings")
    assert _owner("p-admin") == admin
    later = api_app.test_client()
    _sign_in(later, provider, "/")
    assert _me(later) == "admin"
