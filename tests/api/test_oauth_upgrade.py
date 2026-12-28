# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""People who set up OAuth in 4.0.8 upgrade and sign in, without touching their provider.

The address registered there is <site>/login/<provider>/authorized. It has to stay exactly
that, wherever the web app lives, and the login has to open the account it opened before.
"""

import json
import shutil
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
pytest.importorskip("flask_dance")

REPO = Path(__file__).resolve().parents[2]
SITE = "https://books.example.com"


@pytest.fixture(scope="module", params=["", SITE], ids=["no redirect host", "redirect host"])
def upgraded(request, tmp_path_factory):
    folder = tmp_path_factory.mktemp("upgrade")
    shutil.copytree(REPO / "empty_library", folder / "library")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    dump = (REPO / "tests" / "fixtures" / "upgrade" / "app-4.0.8-oauth.sql").read_text(encoding="utf-8")
    con = sqlite3.connect(folder / "app.db")
    con.executescript(dump.replace("@LIBRARY@", str(folder / "library")).replace("@PORT@", str(port)))
    con.execute("UPDATE settings SET config_oauth_redirect_host = ?", (request.param,))
    con.commit()
    con.close()
    run = subprocess.run([sys.executable, str(Path(__file__).with_name("oauth_upgrade_app.py")), str(folder), str(port)],
                         capture_output=True, text=True, timeout=120, check=False)
    lines = [line for line in run.stdout.splitlines() if line.startswith("RESULT ")]
    assert lines, run.stdout[-3000:] + run.stderr[-3000:]
    return json.loads(lines[-1].removeprefix("RESULT "))


def test_the_provider_gets_the_address_it_knows(upgraded):
    for start, provider in [("bookmark", "generic"), ("button", "generic"), ("google", "google"), ("github", "github")]:
        assert upgraded[start]["asked"] == "{}/login/{}/authorized".format(SITE, provider)
    assert upgraded["told"] == [SITE + "/login/generic/authorized"]


def test_the_login_opens_the_account_it_opened_before(upgraded):
    for start in ("bookmark", "button"):
        assert upgraded[start]["me"] == "alice", start
    assert upgraded["accounts"] == [[1, "admin"], [2, "Guest"], [3, "alice"]]
    assert upgraded["links"] == [["p-1", 3]]


def test_it_ends_on_the_page_it_started_from(upgraded):
    assert upgraded["bookmark"]["way"] == ["/"]
    assert upgraded["button"]["way"] == ["/book/3"]


def test_behind_a_path_prefix(upgraded):
    signed_in = upgraded["prefix"]
    assert signed_in["asked"] == SITE + "/cwa/login/generic/authorized"
    assert signed_in["way"] == ["/cwa/book/3"] and signed_in["me"] == "alice"
