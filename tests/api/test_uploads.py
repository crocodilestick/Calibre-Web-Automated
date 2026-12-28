# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""GET /api/v1/uploads: what became of each book an account uploaded (cps/services/uploads.py)."""

import os
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def jobs(api_app, tmp_path, monkeypatch):
    from cps import editbooks
    from cps.services import task_jobs
    import cwa_jobs  # not at the top: loaded before the app, the scripts get their own copy of cps.paths
    folder = tmp_path / "ingest"
    folder.mkdir()
    monkeypatch.setattr(editbooks, "get_ingest_dir", lambda: str(folder))
    store = cwa_jobs.JobStore(str(tmp_path / "jobs.db"))
    monkeypatch.setattr(task_jobs, "store", lambda: store)
    monkeypatch.setattr(task_jobs, "worker_alive", lambda: True)
    store.folder = folder
    yield store
    store.close()


@pytest.fixture
def record():
    """Rows of cwa_original_uploads, taken out again afterwards."""
    import original_uploads
    from cwa_db import CWA_DB
    CWA_DB(verbose=False)
    names = []

    def add(name, book_id):
        names.append(name)
        with original_uploads._cwa() as con:
            con.execute("INSERT INTO cwa_original_uploads (library_uuid, book_id, book_uuid, format, original_sha256, "
                        "original_size, filename) VALUES ('l', ?, ?, 'EPUB', '', 1, ?)", (book_id, name, name))
    yield add
    with original_uploads._cwa() as con:
        con.executemany("DELETE FROM cwa_original_uploads WHERE filename = ?", [(n,) for n in names])


def _name(title, user=1, ago=0):
    at = datetime.now(timezone.utc) - timedelta(seconds=ago)
    return f"new_{user}_{at.strftime('%Y%m%d_%H%M%S_%f')}_{title}"


def _job(store, name, result=None, error=None, state=None):
    store.enqueue("ingest_file", {"path": f"{store.folder}/{name}"}, lane="writer")
    if state == "queued":
        return
    job = store.claim("w", ["writer"])
    if error:
        store.fail(job.id, "w", error)
    elif state != "running":
        store.complete(job.id, "w", result)


def _rows(client):
    resp = client.get("/api/v1/uploads")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {r["name"]: r for r in resp.get_json()["items"]}


def test_each_stage_of_an_import(admin_client, jobs):
    _job(jobs, _name("good.epub"), {"book_id": 1})
    _job(jobs, _name("again.epub"), {"duplicate": True, "book_id": 1})
    _job(jobs, _name("again-unknown.pdf"), {"exit": 0, "duplicate": True, "book_id": None})
    _job(jobs, _name("bad.pdf"), {"exit": 0})
    _job(jobs, _name("crash.pdf"), error="ingest processor exited with 1")
    _job(jobs, _name("slow.pdf"), error="safety timeout after 2700 s; file moved to x")
    _job(jobs, _name("skip.txt"), {"exit": 0, "ignored": True})
    _job(jobs, _name("deleted.epub"), {"book_id": 99999})
    _job(jobs, _name("now.epub"), state="running")
    _job(jobs, _name("next.epub"), state="queued")
    rows = _rows(admin_client)
    assert {n: (r["state"], r["reason"]) for n, r in rows.items()} == {
        "good.epub": ("done", None), "again.epub": ("duplicate", None), "again-unknown.pdf": ("duplicate", None),
        "bad.pdf": ("failed", "error"), "crash.pdf": ("failed", "error"), "slow.pdf": ("failed", "timeout"),
        "skip.txt": ("failed", "ignored"), "deleted.epub": ("removed", None),
        "now.epub": ("importing", None), "next.epub": ("queued", None)}
    assert rows["good.epub"]["book"] == rows["again.epub"]["book"] == {"id": 1, "title": "Dune"}
    assert list(rows)[0] == "next.epub"  # newest first


def test_a_second_job_that_found_nothing_changes_nothing(admin_client, jobs):
    name = _name("good.epub")
    _job(jobs, name, {"book_id": 1})
    _job(jobs, name, {"skipped": "missing"})
    assert _rows(admin_client)["good.epub"]["state"] == "done"


def test_only_your_own_and_only_the_last_day(admin_client, jobs):
    _job(jobs, _name("theirs.epub", user=11), {"book_id": 1})
    _job(jobs, _name("old.epub", ago=2 * 86400), {"book_id": 1})
    (jobs.folder / _name("other.epub", user=2)).write_bytes(b"x")
    assert _rows(admin_client) == {}


def test_without_the_job_worker(admin_client, jobs, record, monkeypatch):
    """The legacy ingest service has no jobs: the ingest folder and the import record tell."""
    from cps.services import task_jobs
    monkeypatch.setattr(task_jobs, "worker_alive", lambda: False)
    waiting, done = _name("waiting.epub"), _name("done.epub")
    for name in (waiting, waiting + ".cwa.json", _name("half.epub") + ".uploading"):
        (jobs.folder / name).write_bytes(b"x")
    record(done, 1)
    assert {n: r["state"] for n, r in _rows(admin_client).items()} == {"waiting.epub": "queued", "done.epub": "done"}


def test_an_import_that_did_not_name_its_book(admin_client, jobs, record):
    name = _name("quiet.pdf")
    _job(jobs, name, {"exit": 0})
    record(name, 1)
    assert _rows(admin_client)["quiet.pdf"]["book"] == {"id": 1, "title": "Dune"}


def test_a_held_book_shows_no_title(admin_client, jobs):
    from cps import calibre_db, db, ub
    uuid = calibre_db.session.query(db.Books.uuid).filter(db.Books.id == 1).scalar()
    held = ub.BookReview(book_id=1, book_uuid=uuid, added_at="2026-12-24T10:00:00Z", source="upload", held=1)
    ub.session.add(held)
    ub.session.commit()
    try:
        _job(jobs, _name("good.epub"), {"book_id": 1})
        row = _rows(admin_client)["good.epub"]
        assert row["state"] == "held" and row["book"] is None
    finally:
        ub.session.delete(held)
        ub.session.commit()


def test_needs_the_upload_role(reader_client, client):
    assert reader_client.get("/api/v1/uploads").status_code == 403


def test_post_ids_match(admin_client, jobs):
    import io
    from cps import config
    saved = config.config_uploading, config.config_check_extensions
    config.config_uploading, config.config_check_extensions = 1, 0
    try:
        ids = admin_client.post("/api/v1/upload", data={"file": [(io.BytesIO(b"x"), "Größe 1.epub")]},
                                content_type="multipart/form-data").get_json()["ids"]
    finally:
        config.config_uploading, config.config_check_extensions = saved
    row = _rows(admin_client)["Größe 1.epub"]
    assert [row["id"]] == ids and row["state"] == "queued"
    assert os.path.exists(jobs.folder / ids[0])
