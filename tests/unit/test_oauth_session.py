# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The OAuth session for generic providers (#819), and the direct login: the answer to a
sign-in goes out at once, before Flask-Dance sends its own redirect."""

from types import SimpleNamespace

import pytest
from flask import Flask, redirect
from flask_dance.consumer import OAuth2ConsumerBlueprint, oauth_authorized
from werkzeug.exceptions import HTTPException

from cps import oauth_bb

TOKEN = {"access_token": "test_token", "token_type": "Bearer"}


def test_a_given_token_is_used_without_a_blueprint():
    assert oauth_bb.GenericOIDCSession(client_id="c", token=TOKEN).token == TOKEN


def test_without_a_token_the_blueprint_has_it():
    session = oauth_bb.GenericOIDCSession(client_id="c")
    session.blueprint = SimpleNamespace(token=TOKEN)
    assert session.token == TOKEN


def test_the_token_can_be_replaced():
    session = oauth_bb.GenericOIDCSession(client_id="c")
    session.token = TOKEN
    assert session.token == TOKEN


def test_registering_passes_the_token_on(monkeypatch):
    seen = {}

    class Session:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        def get(self, *args, **kwargs):
            raise oauth_bb.TokenExpiredError()

    monkeypatch.setattr(oauth_bb, "GenericOIDCSession", Session)
    monkeypatch.setattr(oauth_bb, "flash", lambda *args, **kwargs: None)
    monkeypatch.setattr(oauth_bb, "oauthblueprints", [None, None, {
        "blueprint": None, "oauth_client_id": "c", "oauth_userinfo_url": "http://example.com/user"}],
        raising=False)
    assert oauth_bb.register_user_from_generic_oauth(token=TOKEN) is None
    assert seen["token"] == TOKEN


@pytest.fixture
def signed_in(monkeypatch):
    """Sends the "signed in" signal of a provider the way Flask-Dance does."""
    class Session:
        def get(self, path):
            return SimpleNamespace(ok=True, json=lambda: {"id": "12345"})

    blueprints = []
    for number, name in enumerate(("github", "google", "generic"), 1):
        blueprint = OAuth2ConsumerBlueprint(name, __name__, client_id="c")
        blueprint.session = Session()
        blueprints.append({"blueprint": blueprint, "id": number, "provider_name": name})
    # put back afterwards: init_oauth_blueprints() sets the module's list
    monkeypatch.setattr(oauth_bb, "oauthblueprints", [], raising=False)
    monkeypatch.setattr(oauth_bb, "generate_oauth_blueprints", lambda: blueprints)
    monkeypatch.setattr(oauth_bb, "oauth_update_token", lambda *args: None)
    oauth_bb.init_oauth_blueprints()

    def send(number):
        with Flask(__name__).test_request_context():
            return oauth_authorized.send(blueprints[number]["blueprint"], token=TOKEN)
    return send


@pytest.mark.parametrize("number", [0, 1])
def test_github_and_google_answer_at_once(signed_in, monkeypatch, number):
    answer = redirect("/")
    monkeypatch.setattr(oauth_bb, "bind_oauth_or_register", lambda *args: answer)
    with pytest.raises(HTTPException) as aborted:
        signed_in(number)
    assert aborted.value.response is answer


def test_a_generic_provider_answers_at_once(signed_in, monkeypatch):
    answer = redirect("/")
    monkeypatch.setattr(oauth_bb, "register_user_from_generic_oauth", lambda token, userinfo, *, linking: answer)
    # Flask-Dance sends a returned response instead of its own redirect
    assert [result for __, result in signed_in(2)] == [answer]
