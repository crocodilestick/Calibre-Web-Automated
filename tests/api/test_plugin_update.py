# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The KOReader plugin's updates over Wi-Fi: the list of its files, and the files."""

import base64
import hashlib
import json
import re
import shutil
import sys
import zipfile

import pytest

pytestmark = pytest.mark.unit

LIST = "/api/sync/v1/plugin"
FILE = LIST + "/file"
READER = {"Authorization": "Basic " + base64.b64encode(b"reader:secret123").decode()}


@pytest.fixture(autouse=True)
def sync_on(monkeypatch):
    from cps.progress_syncing import login_pacing
    monkeypatch.setattr(sys.modules["cps.progress_syncing.protocols.kosync"], "is_koreader_sync_enabled", lambda: True)
    login_pacing.reset()
    yield
    login_pacing.reset()


@pytest.mark.parametrize("look", [False, True])
def test_the_list_and_the_files_are_the_download(client, look):
    from cps import koreader_bundle
    more = {"look": "1"} if look else {}
    listed = client.get(LIST, headers=READER, query_string=more).get_json()
    main = (koreader_bundle.PLUGIN_DIR + "/main.lua")
    assert listed["version"] == re.search(r'version = "([^"]+)"', open(main, encoding="utf-8").read()).group(1)
    archive = zipfile.ZipFile(koreader_bundle.build("http://books.example.com/", ["look"] if look else []))
    folder = koreader_bundle.PLUGIN_FOLDER + "/"
    zipped = {name[len(folder):]: archive.read(name) for name in archive.namelist()}
    setup = json.loads(zipped.pop("extras/setup.json"))
    assert setup["build"] == listed["build"]
    assert {f["name"] for f in listed["files"]} == set(zipped)
    assert any(name.startswith("extras/fonts/") for name in zipped) == look
    for entry in listed["files"]:
        answer = client.get(FILE, headers=READER, query_string={"name": entry["name"], **more})
        assert answer.status_code == 200 and answer.data == zipped[entry["name"]]
        assert (len(answer.data), hashlib.sha256(answer.data).hexdigest()) == (entry["size"], entry["sha256"])


def test_only_the_plugin_and_only_signed_in(client):
    assert client.get(LIST).status_code == 401
    assert client.get(FILE, query_string={"name": "main.lua"}).status_code == 401
    for name in ("../../themes/README.md", "/etc/passwd", "extras/setup.json", "extras/fonts/SpaceGrotesk-Regular.ttf", "", None):
        assert client.get(FILE, headers=READER, query_string={"name": name} if name is not None else {}).status_code == 404


def test_any_change_makes_another_build(client, monkeypatch, tmp_path):
    from cps import koreader_bundle
    copy = tmp_path / "cwasync.koplugin"
    shutil.copytree(koreader_bundle.PLUGIN_DIR, copy)
    monkeypatch.setattr(koreader_bundle, "PLUGIN_DIR", str(copy))
    before = client.get(LIST, headers=READER).get_json()
    (copy / "icons" / "book.svg").write_text("<svg/>")
    after = client.get(LIST, headers=READER).get_json()
    assert before["version"] == after["version"] and before["build"] != after["build"]
    shutil.rmtree(copy)
    assert client.get(LIST, headers=READER).status_code == 404


def test_a_new_image_of_the_same_plugin_is_no_update(monkeypatch, tmp_path):
    """The image build adds a file with the build date, which must not reach the device."""
    from cps import koreader_bundle
    copy = tmp_path / "cwasync.koplugin"
    shutil.copytree(koreader_bundle.PLUGIN_DIR, copy)
    monkeypatch.setattr(koreader_bundle, "PLUGIN_DIR", str(copy))
    before = koreader_bundle.plugin_list()
    (copy / "0a1b2c.digest").write_text("Build date: Mon Dec 28 07:00:00 UTC 2026")
    assert koreader_bundle.plugin_list() == before
