# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The sign-in limit on /kobo and /opds stops guessing, never a device with the right key.

A Kobo and an OPDS reader fetch several covers at once. Each request counted as an attempt
until one of them had finished signing in, so the fourth cover was answered with 429.
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from requests.auth import _basic_auth_str

TOKEN = "limit0token0kobo0000000000000000"


@pytest.fixture
def limited(api_app):
    from cps import limiter, ub

    limiter.enabled = True
    limiter.reset()
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    row = ub.RemoteAuthToken()
    row.user_id, row.token_type, row.auth_token = admin.id, 1, TOKEN
    ub.session.add(row)
    ub.session.commit()
    yield api_app
    limiter.reset()
    limiter.enabled = False
    ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.auth_token == TOKEN).delete()
    ub.session.commit()


def _all_at_once(app, path, count, headers=None):
    from cps import ub

    def ask(_):
        try:
            return app.test_client().get(path, headers=headers).status_code
        finally:
            ub.session.remove()
    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(ask, range(count)))


def test_an_opds_reader_loads_many_covers_at_once(limited):
    codes = _all_at_once(limited, "/opds", 12, {"Authorization": _basic_auth_str("admin", "admin123")})
    assert codes == [200] * 12


def test_a_kobo_asks_many_things_at_once(limited):
    codes = _all_at_once(limited, f"/kobo/{TOKEN}/v1/initialization", 12)
    assert codes == [200] * 12


def test_guessing_an_opds_password_is_still_stopped(limited):
    wrong = {"Authorization": _basic_auth_str("admin", "wrong")}
    client = limited.test_client()
    assert [client.get("/opds", headers=wrong).status_code for _ in range(5)] == [401, 401, 401, 429, 429]


def test_guessing_a_kobo_address_is_still_stopped(limited):
    client = limited.test_client()
    codes = [client.get(f"/kobo/wrong{n}/v1/initialization").status_code for n in range(5)]
    assert codes == [401, 401, 401, 429, 429]
