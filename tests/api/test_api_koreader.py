# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/koreader/setup: KOReader sync plugin setup details."""

import hashlib
import io
import json
import os
import re
import zipfile

import pytest
import requests

from conftest import login

pytestmark = pytest.mark.unit

URL = "/api/v1/koreader/setup"


@pytest.fixture
def sync_enabled(monkeypatch):
    from cps.api import koreader
    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: True)
    monkeypatch.setattr(koreader, "_plugin_available", lambda: True)


@pytest.fixture
def sync_disabled(monkeypatch):
    from cps.api import koreader
    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: False)
    monkeypatch.setattr(koreader, "_plugin_available", lambda: True)


def test_requires_login(client):
    assert client.get(URL).status_code == 401


def test_enabled_reader(reader_client, sync_enabled):
    resp = reader_client.get(URL)
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["enabled"] is True
    assert data["server_url"] == "http://localhost/"
    assert data["username"] == "reader"
    assert data["plugin"] == {"available": True, "url": "/api/v1/koreader/plugin.zip",
                              "filename": "koplugin.zip", "folder": "cwasync.koplugin"}
    assert data["can_configure"] is False


def test_disabled_hides_download(admin_client, sync_disabled):
    data = admin_client.get(URL).get_json()
    assert data["enabled"] is False
    assert data["plugin"]["available"] is False
    assert data["plugin"]["url"] is None
    assert data["username"] == "admin"
    assert data["can_configure"] is True


def test_missing_plugin_file(client, monkeypatch):
    from cps.api import koreader
    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: True)
    monkeypatch.setattr(koreader, "_plugin_available", lambda: False)
    login(client, "reader")
    data = client.get(URL).get_json()
    assert data["enabled"] is True
    assert data["plugin"]["available"] is False
    assert data["plugin"]["url"] is None


def test_plugin_download_needs_no_image_build(client, reader_client, monkeypatch):
    """The zip is made from the repo's folder, so a checkout and the pip package have it too."""
    from cps.api import koreader
    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: True)
    url = reader_client.get(URL).get_json()["plugin"]["url"]
    resp = reader_client.get(url)
    assert resp.status_code == 200
    assert resp.mimetype == "application/zip"
    assert "koplugin.zip" in resp.headers["Content-Disposition"]
    names = zipfile.ZipFile(io.BytesIO(resp.data)).namelist()
    assert {"cwasync.koplugin/main.lua", "cwasync.koplugin/_meta.lua"} <= set(names)
    assert all(n.startswith("cwasync.koplugin/") for n in names)

    monkeypatch.setattr(koreader, "is_koreader_sync_enabled", lambda: False)
    assert reader_client.get(url).status_code == 404


def test_plugin_download_requires_login(client):
    assert client.get("/api/v1/koreader/plugin.zip").status_code == 401


# The set-up builder: other people's plugins and the look in the same zip ------------------

BUNDLE = "/api/v1/koreader/bundle"
PLUGIN_ZIP = "/api/v1/koreader/plugin.zip"


def _addon_zip(folder):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(folder + "/main.lua", "return " + folder)
        z.writestr(folder + "/LICENSE", "AGPL")
    return out.getvalue()


@pytest.fixture
def github(monkeypatch, tmp_path, sync_enabled):
    """A GitHub with small stand-ins for the real downloads. ``answers`` can be changed; ``asked`` counts."""
    from cps import koreader_bundle

    class GitHub:
        asked = []
        answers = {}

    addons = {}
    for addon_id, addon in koreader_bundle.ADDONS.items():
        data = _addon_zip(addon["folder"])
        GitHub.answers[addon["url"]] = data
        addons[addon_id] = dict(addon, size=len(data), sha256=hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(koreader_bundle, "ADDONS", addons)
    monkeypatch.setattr(koreader_bundle.constants, "CONFIG_DIR", str(tmp_path))

    class Response(io.BytesIO):
        def raise_for_status(self):
            pass

        def iter_content(self, size):
            return iter(lambda: self.read(size), b"")

    def get(url, **_kwargs):
        GitHub.asked.append(url)
        if GitHub.answers[url] is None:
            raise requests.ConnectionError("offline")
        return Response(GitHub.answers[url])

    monkeypatch.setattr(koreader_bundle.requests, "get", get)
    GitHub.asked = []
    return GitHub


def _open(client, url):
    resp = client.get(url)
    assert resp.status_code == 200
    return zipfile.ZipFile(io.BytesIO(resp.data))


def _setup_in(archive):
    return json.loads(archive.read("cwasync.koplugin/extras/setup.json"))


def test_setup_lists_the_parts(reader_client, sync_enabled):
    extras = reader_client.get(URL).get_json()["extras"]
    assert [a["name"] for a in extras["bookshelf"]] == ["Bookshelf", "Bookends"]
    assert [a["name"] for a in extras["zenos"]] == ["ZenOS"]
    assert extras["look"] == []


def test_everything_in_one_zip(reader_client, github):
    made = reader_client.post(BUNDLE, json={"parts": ["look", "zenos", "bookshelf"]}).get_json()
    assert made["missing"] == []
    archive = _open(reader_client, made["url"])
    assert archive.testzip() is None
    names = archive.namelist()
    assert len(names) == len(set(names))
    # Plugin folders only: a whole "settings" or "fonts" can replace KOReader's own on a Mac.
    assert {n.split("/")[0] for n in names} == {
        "cwasync.koplugin", "zenos.koplugin", "bookshelf.koplugin", "bookends.koplugin"}
    assert archive.read("bookshelf.koplugin/main.lua") == b"return bookshelf.koplugin"
    assert archive.read("bookends.koplugin/LICENSE") == b"AGPL"
    assert _setup_in(archive)["parts"] == ["zenos", "bookshelf", "look"]
    # Fetched once, then kept.
    assert len(github.asked) == 3
    reader_client.post(BUNDLE, json={"parts": ["zenos", "bookshelf"]})
    assert len(github.asked) == 3


def test_look_files_are_where_the_plugin_copies_them_from(reader_client, github):
    names = _open(reader_client, PLUGIN_ZIP + "?with=look").namelist()
    extras = "cwasync.koplugin/extras/"
    assert {extras + "settings/bookshelf/ornaments/Night Shelf/theme/theme.json",
            extras + "settings/bookends_presets/night_shelf.lua",
            extras + "settings/bookends_backgrounds/Night Shelf.dark.png",
            extras + "fonts/InstrumentSerif-Regular.ttf",
            extras + "fonts/LICENSE_INSTRUMENT_SERIF"} <= set(names)
    assert not [n for n in _open(reader_client, PLUGIN_ZIP).namelist() if "Night Shelf" in n]


def test_without_internet_the_rest_still_downloads(reader_client, github):
    from cps import koreader_bundle
    github.answers[koreader_bundle.ADDONS["bookends"]["url"]] = None
    made = reader_client.post(BUNDLE, json={"parts": ["bookshelf", "look"]}).get_json()
    assert [a["name"] for a in made["missing"]] == ["Bookends"]
    assert made["missing"][0]["page"].startswith("https://github.com/AndyHazz/")
    folders = {n.split("/")[0] for n in _open(reader_client, made["url"]).namelist()}
    assert folders == {"cwasync.koplugin", "bookshelf.koplugin"}


@pytest.mark.parametrize("change", [lambda d: d[:-1], lambda d: d + b"x", lambda d: b"X" + d[1:]])
def test_a_changed_file_is_refused(reader_client, github, tmp_path, change):
    from cps import koreader_bundle
    url = koreader_bundle.ADDONS["zenos"]["url"]
    github.answers[url] = change(github.answers[url])
    made = reader_client.post(BUNDLE, json={"parts": ["zenos"]}).get_json()
    assert [a["name"] for a in made["missing"]] == ["ZenOS"]
    assert list((tmp_path / "koreader_plugins").iterdir()) == []


def test_a_damaged_or_older_copy_is_replaced(reader_client, github, tmp_path):
    kept = tmp_path / "koreader_plugins"
    kept.mkdir()
    (kept / "zenos-4.4.2.zip").write_bytes(b"half")
    (kept / "zenos-4.4.1.zip").write_bytes(b"old")
    (kept / "bookends-6.0.0.zip").write_bytes(b"other")
    (kept / "bookends-stopped.part").write_bytes(b"left by a killed server")
    os.utime(kept / "bookends-stopped.part", (0, 0))
    assert reader_client.post(BUNDLE, json={"parts": ["zenos"]}).get_json()["missing"] == []
    assert sorted(p.name for p in kept.iterdir()) == ["bookends-6.0.0.zip", "zenos-4.4.2.zip"]


def test_the_server_address_is_filled_in(reader_client, sync_enabled):
    from cps.koreader_bundle import _address
    assert _setup_in(_open(reader_client, PLUGIN_ZIP))["server"] is None  # localhost: no use to an e-reader
    assert _address("http://127.0.0.1:8083/") is None
    assert _address("http://192.168.1.20:8083/") == "http://192.168.1.20:8083/"


@pytest.mark.parametrize("body", [None, {}, {"parts": "zenos"}, {"parts": ["../x"]}, {"parts": [["zenos"]]}])
def test_unknown_parts_are_refused(reader_client, github, body):
    assert reader_client.post(BUNDLE, json=body).status_code == 400
    assert github.asked == []


def test_bundle_needs_sync_on(reader_client, sync_disabled):
    assert reader_client.post(BUNDLE, json={"parts": []}).status_code == 404


def test_bundle_requires_login(client):
    assert client.post(BUNDLE, json={"parts": []}).status_code == 401


def test_pinned_versions_are_complete():
    from cps.koreader_bundle import ADDONS, PARTS
    assert {a for addons in PARTS.values() for a in addons} == set(ADDONS)
    for addon in ADDONS.values():
        assert re.fullmatch(r"[0-9a-f]{64}", addon["sha256"])
        assert "/v{}/".format(addon["version"]) in addon["url"]
        assert addon["page"].endswith("/v" + addon["version"])
