# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""One sync password per device, the devices list, and pacing of wrong passwords on /kosync."""

import hashlib
import sys

import pytest

pytestmark = pytest.mark.unit

AUTH = "/kosync/users/auth"
PROGRESS = "/kosync/syncs/progress"
DEVICES = "/api/v1/koreader/devices"
PASSWORDS = "/api/v1/koreader/sync-passwords"


@pytest.fixture(autouse=True)
def sync_on(api_app, monkeypatch):
    from cps import ub
    from cps.api import koreader
    from cps.progress_syncing import login_pacing
    from cps.progress_syncing.models import KOSyncAppPassword, KOSyncProgress
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: True)
    monkeypatch.setattr(kosync, "is_koreader_sync_enabled", lambda: True)
    login_pacing.reset()
    yield
    login_pacing.reset()
    ub.session.rollback()
    ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.token_type == 2).delete()
    for model in (KOSyncAppPassword, KOSyncProgress):
        model.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
        ub.session.query(model).delete()
    ub.session.query(ub.ReadBook).delete()
    ub.session.commit()


def stock(password, name="reader"):
    return {"x-auth-user": name, "x-auth-key": hashlib.md5(password.encode()).hexdigest(),
            "accept": "application/vnd.koreader.v1+json"}


@pytest.fixture
def device(api_app):
    return api_app.test_client()


def add(client, name):
    resp = client.post(PASSWORDS, json={"name": name})
    assert resp.status_code == 201
    assert resp.headers["Cache-Control"] == "no-store"
    return resp.get_json()


def test_each_device_gets_its_own_password(reader_client, device):
    kobo, phone = add(reader_client, "Kobo Clara"), add(reader_client, "  Phone  ")
    assert kobo["password"] != phone["password"]
    assert phone["item"]["name"] == "Phone"
    for p in (kobo, phone):
        assert device.get(AUTH, headers=stock(p["password"])).status_code == 200

    # Revoking one leaves the other signed in.
    assert reader_client.delete(f"{PASSWORDS}/{kobo['item']['id']}").status_code == 200
    assert device.get(AUTH, headers=stock(kobo["password"])).status_code == 401
    assert device.get(AUTH, headers=stock(phone["password"])).status_code == 200


def test_list_shows_names_and_the_app_that_last_used_each(reader_client, device):
    p = add(reader_client, "Phone")
    device.put(PROGRESS, headers=stock(p["password"]),
               json={"document": "a" * 32, "progress": "x", "percentage": 0.5, "device": "Readest (Android)",
                     "device_id": "r-1"})
    body = reader_client.get(DEVICES).get_json()
    (item,) = body["passwords"]
    assert (item["name"], item["last_device"]) == ("Phone", "Readest (Android)")
    assert item["last_used"]
    assert p["password"] not in str(body)
    (seen,) = body["devices"]
    assert (seen["device"], seen["device_id"], seen["books"]) == ("Readest (Android)", "r-1", 1)


def test_rename_and_ownership(reader_client, api_app):
    admin_client = api_app.test_client()
    assert admin_client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"}).status_code == 200
    p = add(reader_client, "Phone")
    url = f"{PASSWORDS}/{p['item']['id']}"
    assert reader_client.patch(url, json={"name": "Pixel 8"}).get_json()["name"] == "Pixel 8"
    assert reader_client.patch(url, json={"name": "  "}).status_code == 400
    # Another user can neither rename nor revoke it.
    assert admin_client.patch(url, json={"name": "Mine"}).status_code == 404
    assert admin_client.delete(url).status_code == 404
    assert admin_client.get(DEVICES).get_json()["passwords"] == []


def test_the_old_single_password_keeps_working(reader_client, device):
    """A password made before per-device passwords is moved over, not lost."""
    from cps import ub
    from cps.progress_syncing.sync_password import _stored_form
    token = ub.RemoteAuthToken()
    token.user_id = ub.session.query(ub.User).filter_by(name="reader").one().id
    token.token_type = 2
    token.auth_token = _stored_form(hashlib.md5(b"oldpassword").hexdigest())
    ub.session.add(token)
    ub.session.commit()
    assert device.get(AUTH, headers=stock("oldpassword")).status_code == 200
    (item,) = reader_client.get(DEVICES).get_json()["passwords"]
    assert item["name"] == "Sync password"


def test_needs_a_signed_in_user(client):
    assert client.get(DEVICES).status_code == 401
    assert client.post(PASSWORDS, json={"name": "x"}).status_code == 401


# ---- pacing ------------------------------------------------------------------

def test_many_different_wrong_passwords_are_paced(reader_client, device):
    p = add(reader_client, "Phone")
    for i in range(10):
        assert device.get(AUTH, headers=stock(f"guess{i}")).status_code == 401
    resp = device.get(AUTH, headers=stock(f"guess{99}"))
    assert resp.status_code == 429 and resp.headers["Retry-After"] == "60"
    # Even the right password waits, from this address...
    assert device.get(AUTH, headers=stock(p["password"])).status_code == 429
    assert device.get(f"{PROGRESS}/{'b' * 32}", headers=stock(p["password"])).status_code == 429
    # ...but another address is not affected.
    other = device.get(AUTH, headers=stock(p["password"]), environ_base={"REMOTE_ADDR": "10.9.9.9"})
    assert other.status_code == 200


def test_one_stale_password_repeated_is_not_paced(reader_client, device):
    p = add(reader_client, "Phone")
    for __ in range(30):
        assert device.get(AUTH, headers=stock("revokedpassword")).status_code == 401
    assert device.get(AUTH, headers=stock(p["password"])).status_code == 200
