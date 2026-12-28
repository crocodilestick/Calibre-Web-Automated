# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The daily update check (cps/cwa_release.py): once a day per install, off when switched off,
GitHub when calibre-web-automated.org doesn't answer. conftest.py keeps both off the network."""

import pytest
import requests

from cps import constants, cwa_release

pytestmark = pytest.mark.unit


@pytest.fixture
def site(monkeypatch):
    """calibre-web-automated.org, answering v5.0.1; returns the clock and the requests made."""
    class Site:
        now = 1_800_000_000.0
        asked = 0
        answer = "v5.0.1"
    monkeypatch.setattr(constants, "INSTALLED_VERSION", "v5.0.0")
    monkeypatch.setattr(cwa_release, "daily_check_wanted", lambda: True)
    monkeypatch.setattr(cwa_release.time, "time", lambda: Site.now)

    def ask():
        Site.asked += 1
        if Site.answer is None:
            raise requests.ConnectionError("down")
        return Site.answer
    monkeypatch.setattr(cwa_release, "_ask_site", ask)
    return Site


def test_asks_once_a_day(site):
    for _ in range(24 * 60 * 3):  # three days of ticks
        cwa_release.daily_check()
        site.now += 60
    assert site.asked == 3
    assert cwa_release.notice() == {"update_available": True, "latest_version": "v5.0.1"}


def test_a_clock_that_was_ahead_does_not_stop_it(site):
    cwa_release.daily_check()
    site.now -= 400 * 86400
    assert cwa_release.daily_check() is True


def test_off_means_off(site, monkeypatch):
    monkeypatch.setattr(cwa_release, "daily_check_wanted", lambda: False)
    monkeypatch.setattr(cwa_release, "_fetch", lambda: pytest.fail("asked GitHub"))
    assert cwa_release.daily_check() is False and site.asked == 0


@pytest.mark.parametrize("version", ["v0.0.0", "", "dev"])
def test_a_checkout_without_a_version_is_not_counted(site, monkeypatch, version):
    monkeypatch.setattr(constants, "INSTALLED_VERSION", version)
    assert cwa_release.daily_check() is False and site.asked == 0


def test_github_when_the_site_is_down(site, monkeypatch):
    site.answer = None
    monkeypatch.setattr(cwa_release, "_fetch", lambda: [{"version": "v5.0.2"}])
    cwa_release.daily_check()
    assert cwa_release.notice()["latest_version"] == "v5.0.2"
    site.now += 3 * 3600
    assert cwa_release.daily_check() is False


def test_both_down_keeps_the_last_answer_and_tries_again_in_an_hour(site):
    cwa_release.daily_check()
    site.answer = None
    site.now += 86400
    cwa_release.daily_check()
    assert cwa_release.notice()["latest_version"] == "v5.0.1"
    site.now += 1800
    assert cwa_release.daily_check() is False
    site.now += 1800
    assert cwa_release.daily_check() is True


def test_a_config_folder_that_cannot_be_written_never_asks(site, monkeypatch):
    monkeypatch.setattr(cwa_release, "_daily_file", lambda: "/nowhere/at/all.json")
    assert cwa_release.daily_check() is False and site.asked == 0


def test_sends_nothing_about_the_install(monkeypatch):
    sent = {}

    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return {"version": "v5.0.1"}

    def get(url, **kwargs):
        sent.update(kwargs, url=url)
        return Answer()
    monkeypatch.undo()  # the real _ask_site
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cwa_release.requests, "get", get)
        assert cwa_release._ask_site() == "v5.0.1"
    assert sent.pop("timeout")
    assert sent == {"url": "https://updates.calibre-web-automated.org/latest",
                    "headers": {"User-Agent": "Calibre-Web-Automated"}}


def test_the_switch_is_read_from_the_settings(monkeypatch):
    import sys
    from types import SimpleNamespace
    for value in (0, 1):
        fake = SimpleNamespace(CWA_DB=lambda: SimpleNamespace(cwa_settings={"cwa_update_notifications": value}))
        monkeypatch.setitem(sys.modules, "cwa_db", fake)
        assert cwa_release.daily_check_wanted() is bool(value)
