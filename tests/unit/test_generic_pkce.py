"""Exercise the generic login routes with a real Flask client and a temporary app.db."""
import base64
import hashlib
import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
from pathlib import Path
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Blueprint
from flask_babel import Babel


def browser(directory):
    from cps import app, config, constants, lm, oauth_bb, ub
    from cps.cw_login import current_user, login_required

    ub.init_db(str(Path(directory) / "app.db"))
    for name in ("github", "google"):
        ub.session.add(ub.OAuthProvider(provider_name=name, active=False))
    ub.session.add(ub.OAuthProvider(
        provider_name="generic", active=True, oauth_client_id="reader",
        oauth_client_secret="test-only", oauth_authorize_url="https://issuer.example/authorize",
        oauth_token_url="https://issuer.example/token", oauth_userinfo_url="https://issuer.example/userinfo",
    ))
    ub.session.commit()
    config.config_oauth_redirect_host = ""
    config.config_login_type = constants.LOGIN_OAUTH
    config.config_default_role = 0
    config.config_enable_oauth_group_admin_management = False
    app.secret_key = "test-only"
    app.testing = True
    Babel(app)
    lm.init_app(app)
    web = Blueprint("web", __name__)
    web.add_url_rule("/", "index", login_required(lambda: current_user.name))
    web.add_url_rule("/login", "login", lambda: "login")
    app.register_blueprint(web)
    app.register_blueprint(oauth_bb.oauth)
    oauth_bb.init_oauth_blueprints()
    return app.test_client()


def start(browser, target=None):
    response = browser.get("/login/generic", base_url="https://books.example",
                           query_string={"next": target} if target else None)
    return authorization_params(response)


def authorization_params(response):
    assert response.status_code == 302
    params = parse_qs(urlsplit(response.location).query)
    assert params.get("code_challenge_method") == ["S256"]
    assert params["redirect_uri"] == ["https://books.example/login/generic/authorized"]
    return params["state"][0], params["code_challenge"][0]


def start_in_fresh_tabs(app):
    # Both starts are sent with an empty jar before either response can set cookies.
    responses = [app.test_client().get("/login/generic", base_url="https://books.example",
                                       query_string={"next": f"/book/{book}"}) for book in (1, 2)]
    browser = app.test_client()
    for response in responses:
        for header in response.headers.getlist("Set-Cookie"):
            for name, cookie in SimpleCookie(header).items():
                browser.set_cookie(name, cookie.value, domain="books.example")
    first, second = map(authorization_params, responses)
    return browser, first, second


def callback(browser, state, code):
    return browser.get("/login/generic/authorized", base_url="https://books.example",
                       query_string={"state": state, "code": code})


def check_single_use(app, monkeypatch):
    exchanges = []

    def reject_code(adapter, request, **kwargs):
        assert request.url == "https://issuer.example/token"
        exchanges.append(request.url)
        response = requests.Response()
        response.status_code = 400
        response._content = b'{"error":"invalid_grant"}'
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", reject_code)

    def attempt():
        response = app.test_client().get("/login/generic", base_url="https://books.example")
        state = parse_qs(urlsplit(response.location).query)["state"][0]
        cookie = next(value.split(";", 1)[0] for value in response.headers.getlist("Set-Cookie")
                      if value.startswith("__Host-generic_oidc_" + state + "="))

        def replay():
            return app.test_client(use_cookies=False).get(
                "/login/generic/authorized", base_url="https://books.example",
                query_string={"state": state, "code": "one"}, headers={"Cookie": cookie}
            )

        return replay

    replay = attempt()
    barrier = Barrier(2)

    def simultaneous_callback():
        barrier.wait(timeout=5)
        return replay()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(simultaneous_callback) for _ in range(2)]
        assert sorted(result.result().location for result in results) == ["/login", "/login?sign_in=unfinished"]
    assert len(exchanges) == 1
    assert replay().location == "/login?sign_in=unfinished"
    assert len(exchanges) == 1

    expired = attempt()
    web_client = app.test_client()
    web_state, _ = start(web_client, "/book/3")
    current_state, _ = start(web_client, "/book/7")
    deadline = time.time() + 601
    with monkeypatch.context() as patch:
        patch.setattr(time, "time", lambda: deadline)
        assert expired().status_code == 400
        assert callback(web_client, web_state, "one").location == "/login?sign_in=unfinished&next=%2Fbook%2F3"
        web_client.delete_cookie("__Host-generic_oidc_" + current_state, domain="books.example")
        start(web_client, "/book/9")
        assert callback(web_client, current_state, "one").location == "/login?sign_in=unfinished"
    assert len(exchanges) == 1


def check_parallel_logins(browser, monkeypatch):
    with monkeypatch.context() as patch:
        blueprint = browser.application.blueprints["generic"]
        patch.setattr(blueprint, "redirect_url", "http://books.example/login/generic/authorized")
        assert browser.get("/login/generic", base_url="https://books.example").status_code == 400
        patch.setattr(blueprint, "redirect_url", None)
        assert browser.get("/login/generic", base_url="http://books.example").status_code == 400
    for _ in range(32):
        start(browser)
    cookie_header = browser.get("/login/generic", base_url="https://books.example").request.headers["Cookie"]
    assert cookie_header.count("__Host-generic_oidc_") == 8
    assert len(cookie_header) < 1024
    browser, (first, first_challenge), (second, second_challenge) = start_in_fresh_tabs(browser.application)
    assert first != second
    assert first_challenge != second_challenge
    codes = {"one": first_challenge, "two": second_challenge}

    verifiers = []

    def provider(adapter, request, **kwargs):
        response = requests.Response()
        response.request = request
        response.status_code = 200
        if request.url == "https://issuer.example/token":
            params = parse_qs(request.body)
            verifier, = params["code_verifier"]
            verifiers.append(verifier)
            assert 43 <= len(verifier) <= 128
            assert params["redirect_uri"] == ["https://books.example/login/generic/authorized"]
            digest = hashlib.sha256(verifier.encode("ascii")).digest()
            challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
            if params["code"] == ["redirect"]:
                response.status_code = 307
                response.headers["Location"] = "https://other.example/token"
                data = {}
            elif codes.pop(params["code"][0]) != challenge:
                response.status_code = 400
                data = {"error": "invalid_grant"}
            else:
                data = {"access_token": "test-token", "token_type": "Bearer"}
        else:
            assert request.url == "https://issuer.example/userinfo"
            assert request.headers["Authorization"] == "Bearer test-token"
            data = {"sub": "reader-1", "preferred_username": "reader", "email": "reader@example.org"}
        response._content = json.dumps(data).encode()
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", provider)
    logs = io.StringIO()
    logging.getLogger().addHandler(logging.StreamHandler(logs))
    logging.getLogger().setLevel(logging.DEBUG)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.DEBUG)
    for state, code, target in ((second, "two", "/book/2"), (first, "one", "/book/1")):
        assert callback(browser, state, code).location == target
        assert browser.get("/", base_url="https://books.example").data == b"reader"
    assert not codes
    state, _ = start(browser)
    assert callback(browser, state, "redirect").status_code == 400
    assert all(verifier not in logs.getvalue() for verifier in verifiers)
    state, _ = start(browser)
    with monkeypatch.context() as patch:
        blueprint = browser.application.blueprints["generic"]
        patch.setattr(blueprint, "token_url", "http://issuer.example/token")
        assert callback(browser, state, "insecure").status_code == 400
    from cps import constants
    state, _ = start(browser)
    with monkeypatch.context() as patch:
        patch.setattr(constants, "OAUTH_SSL_STRICT", False)
        assert callback(browser, state, "insecure").status_code == 400
    state, _ = start(browser)
    assert browser.get("/login/generic/authorized", base_url="https://books.example:8443",
                       query_string={"state": state, "code": "one"}).status_code == 400
    valid_return = browser.get("/login/generic/authorized", base_url="https://books.example",
                               query_string={"state": state, "error": "access_denied"})
    assert valid_return.location == "/login"
    assert callback(browser, state, "one").location == "/login?sign_in=unfinished"
    assert callback(browser, "bad", "one").status_code == 400
    state, _ = start(browser)
    assert callback(browser.application.test_client(), state, "one").location == "/login?sign_in=unfinished"
    assert browser.get("/login/generic/authorized", base_url="https://books.example",
                       query_string={"state": state, "code": ["one", "two"]}).status_code == 400
    for malformed in ({"code": "one\n"}, {"code": "café"}, {"error": "access_denied\n"}, {"error": 'bad"error'}):
        response = browser.get("/login/generic/authorized", base_url="https://books.example",
                               query_string={"state": state, **malformed})
        assert response.status_code == 400
    for fields in ({"error_description": "bad\nvalue"}, {"error_uri": "/help\n"}, {"error_uri": "/help/%ZZ"}):
        response = browser.get("/login/generic/authorized", base_url="https://books.example",
                               query_string={"state": state, "error": "access_denied", **fields})
        assert response.status_code == 400
    assert browser.get("/login/generic/authorized", base_url="https://books.example",
                       query_string={"state": state, "error": "access_denied", "error_description": "Consent denied",
                                     "error_uri": "/help/consent"}).location == "/login"
    assert callback(browser, state, "one").location == "/login?sign_in=unfinished"
    assert callback(browser, second, "two").location == "/login?sign_in=unfinished"
    unverified = browser.application.test_client()
    state, _ = start(unverified)
    codes["wrong"] = first_challenge
    assert callback(unverified, state, "wrong").location == "/login"
    assert unverified.get("/", base_url="https://books.example").data != b"reader"
    assert not codes
    with monkeypatch.context() as patch:
        redirect_uri = "https://Books.Example:443/login/generic/authorized"
        patch.setattr(browser.application.blueprints["generic"], "redirect_url", redirect_uri)
        response = browser.get("/login/generic", base_url="https://books.example")
        params = parse_qs(urlsplit(response.location).query)
        assert params["redirect_uri"] == [redirect_uri]
        assert browser.get("/login/generic/authorized", base_url="https://books.example",
                           query_string={"state": params["state"][0], "error": "access_denied"}).location == "/login"


def test_generic_pkce():
    # CWA initializes the app and its database globally. Keep them out of
    # the pytest process and use a fresh interpreter for the login routes.
    subprocess.run([sys.executable, str(Path(__file__).resolve())], check=True,
                   cwd=Path(__file__).resolve().parents[2], env={**os.environ, "PYTHONPATH": ".",
                                                             "CWA_OIDC_ISSUER": ""})


def test_generic_openid_connect():
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "oidc"], check=True,
                   cwd=Path(__file__).resolve().parents[2], env={**os.environ, "PYTHONPATH": ".",
                                                             "CWA_OIDC_ISSUER": "https://issuer.example"})


def check_openid_connect(client, patch):
    from cps import config, constants

    issuer = "https://issuer.example"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update(kid="test", alg="RS256", use="sig")
    endpoints = {"issuer": issuer, "authorization_endpoint": issuer + "/authorize",
                 "token_endpoint": issuer + "/token", "userinfo_endpoint": issuer + "/userinfo",
                 "jwks_uri": issuer + "/jwks", "id_token_signing_alg_values_supported": ["RS256"]}
    token_subject = "reader-1"
    provider_username = "reader"
    claims = {}
    userinfo_requests = []
    token_options = {"key": key, "algorithm": "RS256"}

    def provider(adapter, request, **kwargs):
        assert kwargs["verify"] is True
        data = endpoints
        if request.url == endpoints["token_endpoint"]:
            data = {"access_token": "fixture", "token_type": "Bearer"}
            if claims:
                data["id_token"] = jwt.encode(claims, headers={"kid": "test"}, **token_options)
        elif request.url == endpoints["jwks_uri"]:
            data = {"keys": [jwk]}
        elif request.url == endpoints["userinfo_endpoint"]:
            assert request.headers["Authorization"] == "Bearer fixture"
            userinfo_requests.append(request.url)
            data = {"sub": token_subject, "preferred_username": provider_username,
                    "email": f"{provider_username}@example.org"}
        else:
            assert request.url == issuer + "/.well-known/openid-configuration"
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(data).encode()
        response._content_consumed = True
        return response

    patch.setattr(requests.adapters.HTTPAdapter, "send", provider)

    def begin(browser, target=None, route="/login/generic"):
        response = browser.get(route, base_url="https://books.example",
                               query_string={"next": target} if target else None)
        assert response.status_code == 302
        params = parse_qs(urlsplit(response.location).query)
        assert params["code_challenge_method"] == ["S256"]
        now = int(time.time())
        claims.clear()
        claims.update(iss=issuer, aud="reader", sub="reader-1", iat=now, exp=now + 60,
                      nonce=params["nonce"][0])
        return params["state"][0]

    for update in ({"iss": "https://other.example"}, {"aud": "other"}, {"aud": ["reader", "other"]},
                   {"azp": "other"}, {"nonce": "wrong"}, {"exp": 1}, {"sub": ""}, {"iat": "invalid"},
                   {"at_hash": "different-access-token"}, {"sub": "réader"}, {"sub": "a" * 256}):
        browser = client.application.test_client()
        state = begin(browser)
        claims.update(update)
        token_subject = claims["sub"]
        failure = callback(browser, state, "one")
        assert failure.status_code == 400
        assert browser.get("/", base_url="https://books.example").data != b"reader"
    for options in ({"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)},
                    {"key": None, "algorithm": "none"}):
        browser = client.application.test_client()
        state = begin(browser)
        with patch.context() as settings:
            for name, value in options.items():
                settings.setitem(token_options, name, value)
            assert callback(browser, state, "one").status_code == 400
    state = begin(client)
    claims.clear()
    assert callback(client, state, "one").status_code == 400
    assert not userinfo_requests

    state = begin(client)
    with patch.context() as settings:
        settings.setitem(endpoints, "issuer", "https://wrong.example")
        failure = callback(client, state, "one")
        assert failure.status_code == 400
        assert b"Start a new sign-in" in failure.data
    state = begin(client)
    claims["nonce"] = "wrong"
    failure = callback(client, state, "one")
    assert failure.status_code == 400
    assert b"Start a new sign-in" in failure.data

    state = begin(client)
    token_subject = "another-reader"
    assert callback(client, state, "one").status_code == 400
    assert client.get("/", base_url="https://books.example").data != b"reader"
    state = begin(client)
    token_subject = "reader-1"
    assert callback(client, state, "one").location == "/"
    assert client.get("/", base_url="https://books.example").data == b"reader"
    pending_state = begin(client)
    link_url = client.get("/link/generic", base_url="https://books.example").location
    assert callback(client, pending_state, "one").location == "/"
    state = begin(client, route=link_url)
    token_subject = claims["sub"] = "new-link"
    provider_username = "new-link"
    assert callback(client, state, "one").location == "/"
    assert client.get("/", base_url="https://books.example").data == b"reader"

    endpoints["issuer"] = "https://different.example"
    assert client.get("/login/generic", base_url="https://books.example",
                      query_string={"next": "/book/2"}).location == "/book/2?link_error=failed"
    endpoints["issuer"] = issuer
    state = begin(client, "/book/3")
    token_subject = claims["sub"]
    provider_username = ""
    assert callback(client, state, "one").location == "/book/3?link_error=failed"
    with patch.context() as settings:
        settings.setattr(config, "config_login_type", constants.LOGIN_STANDARD)
        refused = client.get("/login/generic", base_url="https://books.example",
                             query_string={"next": "/book/4"})
        assert refused.location == "/book/4?link_error=failed"
    state = begin(client)
    token_subject = claims["sub"] = "reader-2"
    provider_username = "another-reader"
    assert callback(client, state, "one").location == "/settings"
    assert client.get("/", base_url="https://books.example").data == b"reader"
    fresh_client = client.application.test_client()
    state = begin(fresh_client)
    claims["sub"] = token_subject
    assert callback(fresh_client, state, "one").location == "/"
    assert fresh_client.get("/", base_url="https://books.example").data == b"another-reader"


if __name__ == "__main__":
    openid = len(sys.argv) > 1 and sys.argv.pop() == "oidc"
    with tempfile.TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        client = browser(directory)
        if openid:
            check_openid_connect(client, patch)
        else:
            check_single_use(client.application, patch)
            check_parallel_logins(client, patch)
