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
from pathlib import Path
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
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
    assert response.status_code == 302
    params = parse_qs(urlsplit(response.location).query)
    assert params.get("code_challenge_method") == ["S256"]
    assert params["redirect_uri"] == ["https://books.example/login/generic/authorized"]
    return params["state"][0], params["code_challenge"][0]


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
                      if value.startswith("__Host-generic_oidc="))

        def replay():
            return app.test_client(use_cookies=False).get(
                "/login/generic/authorized", base_url="https://books.example",
                query_string={"state": state, "code": "one"}, headers={"Cookie": cookie}
            ).status_code

        return replay

    replay = attempt()
    barrier = Barrier(2)

    def simultaneous_callback():
        barrier.wait(timeout=5)
        return replay()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(simultaneous_callback) for _ in range(2)]
        assert [result.result() for result in results] == [400, 400]
    assert len(exchanges) == 1
    assert replay() == 400
    assert len(exchanges) == 1

    expired = attempt()
    deadline = time.time() + 601
    with monkeypatch.context() as patch:
        patch.setattr(time, "time", lambda: deadline)
        assert expired() == 400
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
    assert cookie_header.count("__Host-generic_oidc=") == 1
    assert len(cookie_header) < 256
    first, first_challenge = start(browser, "/book/1")
    second, second_challenge = start(browser, "/book/2")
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
    assert callback(browser, "bad", "one").status_code == 400
    state, _ = start(browser)
    assert callback(browser.application.test_client(), state, "one").status_code == 400
    assert browser.get("/login/generic/authorized", base_url="https://books.example",
                       query_string={"state": state, "code": ["one", "two"]}).status_code == 400
    assert browser.get("/login/generic/authorized", base_url="https://books.example",
                       query_string={"state": state, "error": "access_denied"}).location == "/login"
    assert callback(browser, state, "one").status_code == 400
    assert callback(browser, second, "two").status_code == 400
    state, _ = start(browser)
    codes["wrong"] = first_challenge
    assert callback(browser, state, "wrong").status_code == 400
    assert not codes


def test_generic_pkce():
    # CWA initializes the app and its database globally. Keep them out of
    # the pytest process and use a fresh interpreter for the login routes.
    subprocess.run([sys.executable, str(Path(__file__).resolve())], check=True,
                   cwd=Path(__file__).resolve().parents[2], env={**os.environ, "PYTHONPATH": "."})


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        client = browser(directory)
        check_single_use(client.application, patch)
        check_parallel_logins(client, patch)
