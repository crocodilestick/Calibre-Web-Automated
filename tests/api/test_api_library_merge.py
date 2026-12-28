# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin/library-merge: looking into another Calibre library, starting and stopping the copy."""

import os
import shutil

import pytest

pytestmark = pytest.mark.unit
URL = "/api/v1/admin/library-merge"


@pytest.fixture
def other(api_app, tmp_path):
    """A copy of the test library: the same uuids, so every book is there already."""
    import cwa_jobs
    from cps import config
    folder = tmp_path / "other"
    folder.mkdir()
    shutil.copy(os.path.join(config.config_calibre_dir, "metadata.db"), folder)
    with cwa_jobs.JobStore() as store:
        store.con.execute("DELETE FROM cwa_jobs WHERE kind = 'library_merge'")
        yield folder, store
        store.con.execute("DELETE FROM cwa_jobs WHERE kind = 'library_merge'")


def test_admins_only(client, reader_client):
    for method, path in (("get", URL), ("post", URL), ("delete", URL), ("post", URL + "/check")):
        assert getattr(reader_client, method)(path).status_code == 403, path


def test_signed_out(client):
    assert client.get(URL).status_code == 401


def test_look_start_and_stop(admin_client, other):
    folder, store = other
    assert admin_client.get(URL).get_json() == {"job": None}
    found = admin_client.post(URL + "/check", json={"folder": f" {folder} "}).get_json()
    assert found["books"] == found["here"] > 0 and found["missing_files"] == found["books"]
    assert store.list(kind="library_merge") == []

    started = admin_client.post(URL, json={"folder": str(folder), "keep_both": True})
    assert started.status_code == 202 and started.get_json()["job"]["state"] == "queued"
    job = store.list(kind="library_merge")[0]
    assert job.lane == "story" and job.payload["keep_both"] is True and job.payload["columns"] is False
    assert job.payload["below"] >= found["books"] and job.payload["user_id"] and job.payload["libraries"] is None
    assert admin_client.post(URL, json={"folder": str(folder)}).status_code == 409   # one at a time
    assert admin_client.delete(URL).get_json()["job"]["state"] == "cancelled"
    assert admin_client.post(URL, json={"folder": str(folder)}).status_code == 202


def test_refusals(admin_client, other, tmp_path):
    from cps import config
    folder, _store = other
    for wrong in (config.config_calibre_dir, str(tmp_path), "", None, 5):
        for path in (URL, URL + "/check"):
            answer = admin_client.post(path, json={"folder": wrong})
            assert answer.status_code == 409 and answer.get_json()["error"]["message"], wrong
    assert admin_client.post(URL, json={"folder": str(folder), "keep_both": "yes"}).status_code == 400
    assert admin_client.post(URL, json={"folder": str(folder), "libraries": [999]}).status_code == 400
