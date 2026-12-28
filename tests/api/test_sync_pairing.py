# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""QR pairing: a device gets a sync password without anyone typing one on it."""

import hashlib
import sys
from datetime import timedelta

import pytest

from conftest import login

pytestmark = pytest.mark.unit

START = "/api/sync/v1/pair/start"
POLL = "/api/sync/v1/pair/poll"
PAIR = "/api/v1/koreader/pair/"


@pytest.fixture(autouse=True)
def sync_on(api_app, monkeypatch):
    from cps import ub
    from cps.api import koreader
    from cps.progress_syncing import login_pacing, pairing
    from cps.progress_syncing.models import KOSyncAppPassword, SyncPairing
    protocol = sys.modules["cps.progress_syncing.protocols.pairing"]
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    for module in (koreader, protocol, kosync):
        monkeypatch.setattr(module, "is_koreader_sync_enabled", lambda: True)
    pairing.reset_pacing()
    login_pacing.reset()
    yield
    pairing.reset_pacing()
    login_pacing.reset()
    ub.session.rollback()
    for model in (KOSyncAppPassword, SyncPairing):
        model.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
        ub.session.query(model).delete()
    ub.session.commit()


@pytest.fixture
def device(api_app):
    return api_app.test_client()


def start(device, name="Kobo Libra Colour"):
    resp = device.post(START, json={"device": name, "device_id": "abc123"})
    assert resp.status_code == 201, resp.get_data(as_text=True)
    assert resp.headers["Cache-Control"] == "no-store"
    return resp.get_json()


def test_pair_end_to_end(device, client):
    started = start(device)
    code = started["code"]
    assert len(code) == 9 and code[4] == "-"
    assert started["approve_url"].endswith("/pair?code=" + code)
    assert started["interval"] > 0 and started["expires_in"] == 600
    assert device.post(POLL, json={"poll_token": started["poll_token"]}).status_code == 202

    login(client, "reader")
    shown = client.get(PAIR + code.lower().replace("-", ""))
    assert shown.status_code == 200
    assert shown.get_json()["device"] == "Kobo Libra Colour"
    approved = client.post(PAIR + code, json={})
    assert approved.status_code == 200
    assert approved.get_json()["item"]["name"] == "Kobo Libra Colour"

    got = device.post(POLL, json={"poll_token": started["poll_token"]})
    assert got.status_code == 200
    body = got.get_json()
    assert body["username"] == "reader" and body["kosync_path"] == "/kosync"
    password = body["sync_password"]
    # Stock KOReader Progress sync signs in with it.
    auth = device.get("/kosync/users/auth", headers={
        "x-auth-user": "reader", "x-auth-key": hashlib.md5(password.encode()).hexdigest(),
        "accept": "application/vnd.koreader.v1+json"})
    assert auth.status_code == 200
    # The password is handed over once only.
    assert device.post(POLL, json={"poll_token": started["poll_token"]}).status_code == 410
    from cps import ub
    from cps.progress_syncing.models import SyncPairing
    assert ub.session.query(SyncPairing).count() == 0


def test_code_cannot_be_used_twice_or_by_a_second_user(device, client, api_app):
    code = start(device)["code"]
    login(client, "reader")
    assert client.post(PAIR + code, json={}).status_code == 200
    other = api_app.test_client()
    login(other, "admin")
    assert other.post(PAIR + code, json={}).status_code == 404


def test_refused_pairing_tells_the_device(device, client):
    started = start(device)
    login(client, "reader")
    assert client.delete(PAIR + started["code"]).status_code == 200
    assert device.post(POLL, json={"poll_token": started["poll_token"]}).status_code == 410


def test_expired_pairing_is_gone(device, client):
    from cps import ub
    from cps.progress_syncing.models import SyncPairing
    started = start(device)
    row = ub.session.query(SyncPairing).one()
    row.expires = row.expires - timedelta(minutes=11)
    ub.session.commit()
    login(client, "reader")
    assert client.get(PAIR + started["code"]).status_code == 404
    assert device.post(POLL, json={"poll_token": started["poll_token"]}).status_code == 410


def test_custom_name_and_secrets_not_stored_plain(device, client):
    from cps import ub
    from cps.progress_syncing.models import SyncPairing
    started = start(device)
    row = ub.session.query(SyncPairing).one()
    stored = " ".join(str(v) for v in (row.code_hash, row.poll_hash))
    assert started["code"].replace("-", "") not in stored and started["poll_token"] not in stored
    login(client, "reader")
    resp = client.post(PAIR + started["code"], json={"name": "Bedside Kobo"})
    assert resp.get_json()["item"]["name"] == "Bedside Kobo"


def test_wrong_codes_are_paced(client):
    login(client, "reader")
    statuses = [client.get(PAIR + "AAAA-AAAA").status_code for _ in range(11)]
    assert statuses[:10] == [404] * 10 and statuses[10] == 429


def test_starts_are_paced_per_address(device):
    statuses = [device.post(START, json={"device": "x"}).status_code for _ in range(11)]
    assert statuses[:10] == [201] * 10 and statuses[10] == 429


def test_approve_needs_sign_in(device, client):
    code = start(device)["code"]
    assert client.get(PAIR + code).status_code == 401
    assert client.post(PAIR + code, json={}).status_code == 401


def test_bad_poll_tokens(device):
    assert device.post(POLL, json={}).status_code == 410
    assert device.post(POLL, json={"poll_token": "nope"}).status_code == 410
    assert device.post(POLL, data="junk", content_type="application/json").status_code == 410


def test_disabled_sync_refuses_start(device, monkeypatch):
    protocol = sys.modules["cps.progress_syncing.protocols.pairing"]
    monkeypatch.setattr(protocol, "is_koreader_sync_enabled", lambda: False)
    assert device.post(START, json={"device": "x"}).status_code == 403


def test_pairing_makes_the_send_to_device_shelf_once(device, client):
    """The plugin downloads what is put on it, so nobody has to find a button for it first."""
    from cps import ub
    from cps.send_to_device import send_shelf

    def reader():
        ub.session.expire_all()
        return ub.session.query(ub.User).filter(ub.User.name == "reader").one()

    def pair():
        assert client.post(PAIR + start(device)["code"], json={}).status_code == 200
        return send_shelf(reader())

    login(client, "reader")
    before = send_shelf(reader())
    shelf = pair()
    try:
        assert shelf is not None and not shelf.is_public
        assert before is None or before.id == shelf.id
        assert pair().id == shelf.id
        ub.session.delete(shelf)
        ub.session.commit()
        assert pair() is None  # deleted on purpose
    finally:
        user = reader()
        user.view_settings = {k: v for k, v in (user.view_settings or {}).items() if k != "koreader"}
        ub.session.commit()
