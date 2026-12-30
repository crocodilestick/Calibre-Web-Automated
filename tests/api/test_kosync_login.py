# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Sync passwords, and logging in to /kosync with them the way reading apps do."""

import base64
import hashlib
import re
import sys

import pytest

from conftest import PASSWORD, _add_user, user_id

pytestmark = pytest.mark.unit

AUTH = "/kosync/users/auth"
SYNC_PASSWORD = "/api/v1/koreader/sync-password"
SETUP = "/api/v1/koreader/setup"


@pytest.fixture(autouse=True)
def sync_on(api_app, monkeypatch):
    from cps import ub
    from cps.api import koreader
    # The package re-exports the blueprint under the module's name.
    kosync = sys.modules["cps.progress_syncing.protocols.kosync"]
    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: True)
    monkeypatch.setattr(kosync, "is_koreader_sync_enabled", lambda: True)
    from cps.progress_syncing import login_pacing
    from cps.progress_syncing.models import KOSyncAppPassword, KOSyncProgress
    login_pacing.reset()
    yield
    login_pacing.reset()
    ub.session.rollback()
    ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.token_type == 2).delete()
    for model in (KOSyncAppPassword, KOSyncProgress):
        model.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
        ub.session.query(model).delete()
    ub.session.commit()


@pytest.fixture
def device(api_app):
    """A reading app: no browser session."""
    return api_app.test_client()


@pytest.fixture
def sync_password(reader_client):
    return reader_client.post(SYNC_PASSWORD).get_json()["password"]


def stock(password, name="reader"):
    """KOReader's built-in Progress sync."""
    return {"x-auth-user": name, "x-auth-key": hashlib.md5(password.encode()).hexdigest(),
            "accept": "application/vnd.koreader.v1+json"}


def basic(password, name="reader"):
    """The CWA plugin, and Readest's second try."""
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


def test_password_is_typeable_and_not_stored(sync_password):
    from cps import ub
    assert re.fullmatch(r"[a-z]{16}", sync_password) and not set(sync_password) & set("ilo")
    from cps.progress_syncing.models import KOSyncAppPassword
    stored = [p.key_hash for p in ub.session.query(KOSyncAppPassword)]
    assert len(stored) == 1
    assert stored[0] not in (sync_password, hashlib.md5(sync_password.encode()).hexdigest())


def test_create_response_is_not_cached(reader_client):
    assert reader_client.post(SYNC_PASSWORD).headers["Cache-Control"] == "no-store"


def test_setup_reports_but_never_returns_it(reader_client):
    before = reader_client.get(SETUP).get_json()
    assert before["has_sync_password"] is False
    assert before["sync_url"] == "http://localhost/kosync"
    password = reader_client.post(SYNC_PASSWORD).get_json()["password"]
    after = reader_client.get(SETUP)
    assert after.get_json()["has_sync_password"] is True
    assert password not in after.get_data(as_text=True)


def test_needs_a_signed_in_user(client):
    assert client.post(SYNC_PASSWORD).status_code == 401
    assert client.delete(SYNC_PASSWORD).status_code == 401


def test_not_made_while_sync_is_off(reader_client, monkeypatch):
    from cps.api import koreader
    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: False)
    assert reader_client.post(SYNC_PASSWORD).status_code == 409


def test_stock_koreader_logs_in(device, sync_password):
    resp = device.get(AUTH, headers=stock(sync_password))
    assert (resp.status_code, resp.get_json()) == (200, {"authorized": "OK"})


def test_username_case_is_ignored(device, sync_password):
    assert device.get(AUTH, headers=stock(sync_password, "READER")).status_code == 200


def test_non_ascii_username(api_app, device):
    from cps import ub
    from cps.progress_syncing.sync_password import create_sync_password
    user = _add_user(ub, "jörg")
    try:
        headers = stock(create_sync_password(user.id))
        headers["x-auth-user"] = "jörg".encode().decode("latin-1")  # UTF-8 bytes on the wire
        assert device.get(AUTH, headers=headers).status_code == 200
    finally:
        ub.session.delete(user)
        ub.session.commit()


def test_basic_takes_either_password(device, sync_password):
    assert device.get(AUTH, headers=basic(sync_password)).status_code == 200
    assert device.get(AUTH, headers=basic(PASSWORD)).status_code == 200


def test_account_without_a_local_password(device, sync_password):
    """OAuth accounts have none."""
    from cps import ub
    user = ub.session.query(ub.User).filter_by(name="reader").one()
    saved, user.password = user.password, ""
    ub.session.commit()
    try:
        assert device.get(AUTH, headers=basic(sync_password)).status_code == 200
        assert device.get(AUTH, headers=stock(sync_password)).status_code == 200
        assert device.get(AUTH, headers=basic("")).status_code == 401
    finally:
        user.password = saved
        ub.session.commit()


def test_readest_retries_with_basic(device):
    """Readest tries x-auth first; with the account password only its Basic retry works."""
    assert device.get(AUTH, headers=stock(PASSWORD)).status_code == 401
    assert device.get(AUTH, headers={**stock(PASSWORD), **basic(PASSWORD)}).status_code == 200


@pytest.mark.parametrize("key", ["", "0" * 32, "not-a-key", "é", "f" * 64])
def test_wrong_keys(device, sync_password, key):
    headers = {"x-auth-user": "reader", "x-auth-key": key}
    assert device.get(AUTH, headers=headers).status_code == 401


def test_the_stored_form_is_not_a_key(device, sync_password):
    from cps import ub
    from cps.progress_syncing.models import KOSyncAppPassword
    stored = ub.session.query(KOSyncAppPassword).one().key_hash
    for key in (stored, stored[:32]):
        assert device.get(AUTH, headers={"x-auth-user": "reader", "x-auth-key": key}).status_code == 401


def test_another_users_password(device, sync_password):
    assert device.get(AUTH, headers=stock(sync_password, "admin")).status_code == 401
    assert device.get(AUTH, headers=basic(sync_password, "admin")).status_code == 401


def test_no_sync_password_means_no_key_login(device):
    assert device.get(AUTH, headers=stock(PASSWORD)).status_code == 401


def test_it_does_not_sign_in_to_cwa(device, sync_password):
    resp = device.post("/api/v1/auth/login", json={"username": "reader", "password": sync_password})
    assert resp.status_code == 401


def test_replacing_ends_the_old_one(reader_client, device, sync_password):
    new = reader_client.post(SYNC_PASSWORD).get_json()["password"]
    assert device.get(AUTH, headers=stock(sync_password)).status_code == 401
    assert device.get(AUTH, headers=stock(new)).status_code == 200


def test_removing(reader_client, device, sync_password):
    assert reader_client.delete(SYNC_PASSWORD).status_code == 200
    assert reader_client.get(SETUP).get_json()["has_sync_password"] is False
    assert device.get(AUTH, headers=stock(sync_password)).status_code == 401


def test_other_tokens_are_left_alone(reader_client):
    from datetime import datetime
    from cps import ub
    kobo = ub.RemoteAuthToken()
    kobo.user_id, kobo.token_type, kobo.expiration = user_id(ub, "reader"), 1, datetime.max
    ub.session.add(kobo)
    ub.session.commit()
    try:
        reader_client.post(SYNC_PASSWORD)
        reader_client.delete(SYNC_PASSWORD)
        assert ub.session.query(ub.RemoteAuthToken).filter_by(token_type=1).count() == 1
    finally:
        ub.session.query(ub.RemoteAuthToken).filter_by(token_type=1).delete()
        ub.session.commit()


def test_survives_the_startup_cleanup(device, sync_password):
    """clean_database drops expired tokens."""
    from cps import ub
    ub.clean_database(ub.session)
    assert device.get(AUTH, headers=stock(sync_password)).status_code == 200


def test_register_button_explains(device):
    resp = device.post("/kosync/users/create", json={"username": "x", "password": "y"})
    assert resp.status_code == 402
    assert "Login" in resp.get_json()["message"]


def test_register_passes_csrf(device, csrf_enabled):
    assert device.post("/kosync/users/create", json={"username": "x", "password": "y"}).status_code == 402


def test_place_round_trip_with_the_builtin_sync(device, sync_password):
    from cps import ub
    from cps.progress_syncing.models import KOSyncProgress
    KOSyncProgress.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
    doc = "0123456789abcdef0123456789abcdef"
    body = {"document": doc, "progress": "/body/DocFragment[3]/body/p[2]/text().0", "percentage": 0.25,
            "device": "Kobo", "device_id": "abc", "metadata": {"title": "T", "authors": "A", "filename": "f.epub"}}
    put = device.put("/kosync/syncs/progress", json=body, headers=stock(sync_password))
    assert put.status_code == 200, put.get_data(as_text=True)
    got = device.get(f"/kosync/syncs/progress/{doc}", headers=stock(sync_password)).get_json()
    assert got["progress"] == body["progress"]
    assert got["percentage"] == 0.25
    assert got["device_id"] == "abc"
    # A failed login is 401, which KOReader reports as such.
    assert device.get(f"/kosync/syncs/progress/{doc}").status_code == 401
    assert device.put("/kosync/syncs/progress", json=body, headers=stock("wrong")).status_code == 401


def test_place_round_trip_without_a_device_id(device, sync_password):
    """An app that sends no device_id gets no device_id key back, not null."""
    from cps import ub
    from cps.progress_syncing.models import KOSyncProgress
    KOSyncProgress.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
    doc = "abcdef0123456789abcdef0123456789"
    body = {"document": doc, "progress": "/body/DocFragment[1]/body/p[1]/text().0", "percentage": 0.5,
            "device": "KOReader"}
    put = device.put("/kosync/syncs/progress", json=body, headers=stock(sync_password))
    assert put.status_code == 200, put.get_data(as_text=True)
    got = device.get(f"/kosync/syncs/progress/{doc}", headers=stock(sync_password)).get_json()
    assert "device_id" not in got
    assert got["document"] == doc
    assert got["progress"] == body["progress"]
    assert got["percentage"] == 0.5
    assert got["device"] == "KOReader"
    assert isinstance(got["timestamp"], int)


def test_deleting_the_user_deletes_it(api_app, device):
    from cps import ub
    from cps.admin import _delete_user
    from cps.progress_syncing.sync_password import create_sync_password
    user = _add_user(ub, "shortlived")
    create_sync_password(user.id)
    with api_app.test_request_context():
        _delete_user(user)
    assert ub.session.query(ub.RemoteAuthToken).filter_by(token_type=2).count() == 0
