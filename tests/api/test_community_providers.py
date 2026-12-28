# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Community metadata providers: install from the community list, verify, reload, remove."""

import hashlib
import json
import os
import threading

import pytest

pytestmark = pytest.mark.unit

REPO = "https://raw.githubusercontent.com/crocodilestick/cwa-metadata-providers"
INDEX = f"{REPO}/main/index.json"

PROVIDER = b'''
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata


class Fjord(Metadata):
    __name__ = "Fjord Books"
    __id__ = "fjord"

    def search(self, query, generic_cover="", locale="en"):
        source = MetaSourceInfo(id=self.__id__, description=self.__name__, link="https://example.invalid")
        return [MetaRecord(id="1", title="Found " + query, authors=["A"], url="https://example.invalid",
                           source=source, cover=generic_cover)]
'''


def _entry(pid="fjord", body=PROVIDER, **extra):
    row = {"id": pid, "name": "Fjord Books", "description": "Norwegian books", "languages": ["nb"],
           "regions": ["NO"], "author": "someone", "version": "1.0.0", "api_version": 1, "min_cwa": "5.0.0",
           "url": f"{REPO}/abc123/providers/{pid}/provider.py", "sha256": hashlib.sha256(body).hexdigest()}
    row.update(extra)
    return row


@pytest.fixture
def community(api_app, tmp_path, monkeypatch):
    from cps.services import community_providers as cp
    from cps import search_metadata
    folder = tmp_path / "providers"
    monkeypatch.setenv("CWA_METADATA_PROVIDERS_DIR", str(folder))
    monkeypatch.setenv("CWA_PROVIDER_INDEX_URL", INDEX)
    files = {}
    index = {"schema": 1, "providers": []}

    def fake_fetch(url, limit):
        if url == INDEX:
            return json.dumps(index).encode()
        if url in files:
            return files[url]
        raise OSError("not found: " + url)

    monkeypatch.setattr(cp, "_fetch", fake_fetch)
    cp.forget_index()

    class World:
        pass
    w = World()
    w.cp, w.folder, w.files, w.index = cp, folder, files, index

    def publish(entry, body=PROVIDER):
        index["providers"].append(entry)
        files[entry["url"]] = body
        cp.forget_index()
    w.publish = publish
    yield w
    for f in folder.glob("*.py") if folder.exists() else []:
        f.unlink()
    search_metadata.reload_providers()


def _ids():
    from cps import search_metadata
    return {c.__id__: c for c in search_metadata.cl}


def test_install_verifies_writes_and_loads_without_restart(admin_client, community):
    community.publish(_entry())
    listed = admin_client.get("/api/v1/admin/metadata/community").get_json()
    row = next(r for r in listed["providers"] if r["id"] == "fjord")
    assert row["installed"] is False and row["name"] == "Fjord Books"

    resp = admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    row = next(r for r in resp.get_json()["providers"] if r["id"] == "fjord")
    assert row["installed"] and row["installed_version"] == "1.0.0" and not row["update_available"]
    assert (community.folder / "fjord.py").read_bytes() == PROVIDER
    assert json.loads((community.folder / "installed.json").read_text())["fjord"]["version"] == "1.0.0"

    provider = _ids()["fjord"]
    assert provider.community == "fjord"
    assert provider.search("x")[0].title == "Found x"
    # it shows in the settings provider list, marked as community
    providers = admin_client.get("/api/v1/metadata/providers").get_json()["providers"]
    assert "fjord" in {p["id"] for p in providers}


def test_remove_unloads_it(admin_client, community):
    community.publish(_entry())
    admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    resp = admin_client.post("/api/v1/admin/metadata/community/remove", json={"id": "fjord"})
    assert resp.status_code == 200
    assert not (community.folder / "fjord.py").exists()
    assert "fjord" not in _ids()
    assert admin_client.post("/api/v1/admin/metadata/community/remove", json={"id": "fjord"}).status_code == 404


def test_a_file_that_does_not_match_the_list_is_refused(admin_client, community):
    community.publish(_entry(), body=PROVIDER + b"\nimport os  # changed after review\n")
    resp = admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    assert resp.status_code == 502
    assert resp.get_json()["error"]["code"] == "hash_mismatch"
    assert not (community.folder / "fjord.py").exists()


def test_files_only_come_from_the_community_repo(admin_client, community):
    community.publish(_entry(url="https://raw.githubusercontent.com/someone/else/abc/provider.py"))
    resp = admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    assert resp.get_json()["error"]["code"] == "bad_url"


@pytest.mark.parametrize("entry, code", [
    (dict(broken=True, broken_reason="site changed"), "broken"),
    (dict(api_version=2), "incompatible"),
])
def test_unusable_entries_are_refused(admin_client, community, entry, code):
    community.publish(_entry(**entry))
    resp = admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == code


def test_a_builtin_name_cannot_be_replaced(admin_client, community):
    community.publish(_entry(pid="google"))
    resp = admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "google"})
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "conflict"


def test_update_is_offered_when_the_list_has_a_new_file(admin_client, community):
    community.publish(_entry())
    admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    newer = PROVIDER + b"\n# 1.1\n"
    community.index["providers"].clear()
    community.publish(_entry(body=newer, version="1.1.0", url=f"{REPO}/def456/providers/fjord/provider.py"), body=newer)
    row = next(r for r in admin_client.get("/api/v1/admin/metadata/community").get_json()["providers"] if r["id"] == "fjord")
    assert row["update_available"] and row["installed_version"] == "1.0.0" and row["version"] == "1.1.0"


def test_a_broken_community_file_never_stops_the_others(community):
    from cps import search_metadata
    community.folder.mkdir(parents=True, exist_ok=True)
    (community.folder / "crashy.py").write_text("raise RuntimeError('boom')\n")
    before = len([c for c in search_metadata.cl if not getattr(c, "community", None)])
    search_metadata.reload_providers()
    assert "crashy" not in _ids()
    assert len([c for c in search_metadata.cl if not getattr(c, "community", None)]) == before
    # a hand-dropped file still shows, as not from the list
    row = next(r for r in community.cp.overview()["providers"] if r["id"] == "crashy")
    assert row["installed"] and row["listed"] is False


def test_another_worker_catches_up(community):
    from cps import search_metadata
    from cps.services import generation
    community.folder.mkdir(parents=True, exist_ok=True)
    (community.folder / "fjord.py").write_bytes(PROVIDER)
    generation.bump(community.cp.GENERATION)
    # pretend this process had not seen the bump
    generation.mark_seen(community.cp.GENERATION, generation.current(community.cp.GENERATION) - 1)
    search_metadata.refresh_if_changed()
    assert "fjord" in _ids()


def test_readers_cannot_manage_providers(reader_client, community):
    assert reader_client.get("/api/v1/admin/metadata/community").status_code == 403
    assert reader_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"}).status_code == 403


def test_index_problems_are_reported_not_raised(admin_client, community, monkeypatch):
    def down(url, limit):
        raise OSError("offline")
    monkeypatch.setattr(community.cp, "_fetch", down)
    community.cp.forget_index()
    data = admin_client.get("/api/v1/admin/metadata/community").get_json()
    assert data["error"] and data["providers"] == []


def test_version_gate():
    from cps.services.community_providers import cwa_too_old
    assert cwa_too_old("5.1.0", "v5.0.2")
    assert not cwa_too_old("5.0.0", "v5.0.0")
    assert not cwa_too_old("9.0.0", "v0.0.0")  # dev build


def test_installed_provider_answers_searches(admin_client, community):
    community.publish(_entry())
    admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    resp = admin_client.post("/api/v1/metadata/search", json={"query": "Fjordland", "providers": ["fjord"]})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert "Found Fjordland" in resp.get_data(as_text=True)


def test_a_file_that_does_not_compile_is_refused(admin_client, community):
    bad = b"def broken(:\n"
    community.publish(_entry(body=bad), body=bad)
    resp = admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    assert resp.get_json()["error"]["code"] == "invalid_file"
    assert not (community.folder / "fjord.py").exists()


def test_plain_http_is_refused(admin_client, community, monkeypatch):
    monkeypatch.setenv("CWA_PROVIDER_INDEX_URL", "http://example.org/index.json")
    community.publish(_entry(url="http://example.org/fjord.py"))
    with pytest.raises(community.cp.ProviderError) as err:
        community.cp._check_url("http://example.org/fjord.py", "http://example.org/index.json")
    assert err.value.code == "bad_url"


def test_the_index_is_cached_until_refresh(community, monkeypatch):
    calls = []
    real = community.cp._fetch
    monkeypatch.setattr(community.cp, "_fetch", lambda url, limit: calls.append(url) or real(url, limit))
    community.cp.fetch_index()
    community.cp.fetch_index()
    assert calls.count(INDEX) == 1
    community.cp.fetch_index(force=True)
    assert calls.count(INDEX) == 2


def test_a_cold_start_shows_the_saved_index_without_waiting(admin_client, community, monkeypatch):
    community.publish(_entry())
    community.cp.fetch_index()  # a good fetch leaves a copy on disk
    community.cp._index_cache.clear()  # as after a restart
    started = threading.Event()
    release = threading.Event()
    real = community.cp._fetch

    def slow(url, limit):
        started.set()
        release.wait(5)
        return real(url, limit)
    monkeypatch.setattr(community.cp, "_fetch", slow)
    rows = admin_client.get("/api/v1/admin/metadata/community").get_json()["providers"]
    assert [r["id"] for r in rows] == ["fjord"]  # answered from the copy, GitHub still pending
    assert started.wait(5)  # and a fresh list is on its way
    release.set()


def test_the_saved_index_is_only_used_for_its_own_url(community, monkeypatch):
    community.publish(_entry())
    community.cp.fetch_index()
    community.cp._index_cache.clear()
    monkeypatch.setenv("CWA_PROVIDER_INDEX_URL", "https://example.org/other/index.json")
    assert community.cp._read_copy(community.cp.index_url()) is None


def test_a_hand_dropped_file_loads_when_the_page_opens(admin_client, community):
    community.folder.mkdir(parents=True, exist_ok=True)
    (community.folder / "fjord.py").write_bytes(PROVIDER)
    admin_client.get("/api/v1/admin/metadata/community")
    assert "fjord" in _ids()


# --- providers that moved out of CWA in 5.0 -------------------------------------------

def _moved_body(pid):
    cls = "M" + pid.title().replace("_", "")
    return PROVIDER.replace(b"class Fjord", f"class {cls}".encode()).replace(b'"fjord"', f'"{pid}"'.encode())


def test_moved_builtins_are_no_longer_built_in(community):
    ids = _ids()
    for pid in community.cp.MOVED_BUILTINS + ("googlescholar",):
        assert pid not in ids
    assert {"amazon_com", "google", "hardcover", "kobo", "ibdb", "comicvine", "itunes"} <= set(ids)


def test_moved_in_use_reads_order_user_switches_and_admin_off(community):
    used = community.cp.moved_builtins_in_use(
        {"metadata_provider_hierarchy": '["ibdb","google","dnb","bnf"]'},
        [{"metadata": {"douban": True, "litres": False}}, None, {}],
        {"bnf": False},
    )
    assert used == ["dnb", "douban"]  # bnf turned off for everyone, litres only switched off
    # A fresh install uses none of them.
    assert community.cp.moved_builtins_in_use({"metadata_provider_hierarchy": '["ibdb","google","hardcover"]'}, [], {}) == []


def test_upgrade_installs_moved_providers_once(community):
    for pid in ("dnb", "douban"):
        community.publish(_entry(pid, _moved_body(pid)), _moved_body(pid))
    usage = ({"metadata_provider_hierarchy": '["ibdb","google","dnb"]'}, [{"metadata": {"douban": True}}], {})

    result = community.cp.migrate_moved_builtins(*usage)

    assert result["installed"] == ["dnb", "douban"] and result["done"]
    assert {"dnb", "douban"} <= set(_ids())
    assert community.cp.migrate_moved_builtins(*usage) is None  # never again
    community.cp.remove("douban")
    assert community.cp.migrate_moved_builtins(*usage) is None  # a removal sticks


def test_upgrade_retries_when_offline(community, monkeypatch):
    usage = ({"metadata_provider_hierarchy": '["dnb"]'}, [], {})

    def offline(url, limit):
        raise OSError("no network")
    real = community.cp._fetch
    monkeypatch.setattr(community.cp, "_fetch", offline)
    community.cp.forget_index()
    first = community.cp.migrate_moved_builtins(*usage)
    assert first["pending"] == ["dnb"] and not first["done"]

    monkeypatch.setattr(community.cp, "_fetch", real)
    community.publish(_entry("dnb", _moved_body("dnb")), _moved_body("dnb"))
    second = community.cp.migrate_moved_builtins(*usage)
    assert second["installed"] == ["dnb"] and second["done"]


def test_retired_providers_are_hidden_unless_installed(admin_client, community):
    community.publish(_entry())
    admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "fjord"})
    community.publish(_entry(pid="other", body=PROVIDER.replace(b'"fjord"', b'"other"'),
                             retired="Now built into CWA."))
    community.index["providers"][0]["retired"] = "Fjord is built into CWA now; you can remove this one."
    community.cp.forget_index()
    rows = {r["id"]: r for r in admin_client.get("/api/v1/admin/metadata/community").get_json()["providers"]}
    assert "other" not in rows  # retired and not installed: nothing to offer
    assert rows["fjord"]["retired"].startswith("Fjord is built into CWA")
    assert rows["fjord"]["broken"] is False
    resp = admin_client.post("/api/v1/admin/metadata/community/install", json={"id": "other"})
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "retired"
    assert admin_client.post("/api/v1/admin/metadata/community/remove", json={"id": "fjord"}).status_code == 200
